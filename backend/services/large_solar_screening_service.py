"""Bounded Nova Lite screening for large rooftop solar-array candidates at 10 m."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from database import get_database_connection
from services.coarse_screening_batch_service import (
    create_bedrock_client,
    load_manifest_geometries,
    _default_crop_fetcher,
    _default_mosaic_builder,
)
from services.nova_lite_inference_service import NovaLiteSettings

MIGRATION_PATH = Path(__file__).resolve().parents[1] / "migrations" / "011_large_solar_candidate_screening.sql"
CLASSIFICATIONS = {"large_array_candidate", "no_large_array_evidence", "indeterminate"}
MAX_TOKENS = 300
PROMPT_VERSION = "large-solar-sentinel2-v1"
PROMPT = (
    "This is a masked Sentinel-2 median-composite crop for one registered building footprint, "
    "at approximately 10 metres per pixel. Screen only for a LARGE rooftop solar-array candidate "
    "that covers a substantial multi-pixel portion of the roof. Small arrays and individual panels "
    "are not observable. Shadows, dark roofing, water, vents, and compression artifacts are not "
    "solar evidence. Never claim that solar is installed and never estimate panel count or capacity. "
    "Return only JSON with: classification (exactly large_array_candidate, "
    "no_large_array_evidence, or indeterminate), confidence (0 to 1), and evidence (one short sentence). "
    "Use large_array_candidate only for a coherent, aligned, repeated dark/blue rectangular pattern "
    "spanning multiple pixels inside the footprint; otherwise prefer indeterminate."
)

SAFE_VALIDATION_ERRORS = {
    "missing_json",
    "invalid_classification",
    "invalid_confidence",
    "missing_evidence",
}


def ensure_schema() -> None:
    with get_database_connection() as connection:
        connection.execute(MIGRATION_PATH.read_text(encoding="utf-8"))


def _parse(raw: str) -> tuple[str, float, str]:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("missing_json")
    payload = json.loads(raw[start:end + 1])
    classification = str(payload.get("classification", "")).strip().lower()
    confidence = payload.get("confidence")
    evidence = str(payload.get("evidence", "")).strip()
    if classification not in CLASSIFICATIONS:
        raise ValueError("invalid_classification")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or not 0 <= confidence <= 1:
        raise ValueError("invalid_confidence")
    if not evidence:
        raise ValueError("missing_evidence")
    return classification, float(confidence), evidence[:500]


def _failure_diagnostic(error: Exception) -> str | None:
    """Return only an allowlisted validation code; never persist provider payloads."""
    if isinstance(error, ValueError) and str(error) in SAFE_VALIDATION_ERRORS:
        return str(error)
    return None


def run_manifest(manifest_id: str, *, confirm_billable: bool = False) -> dict[str, Any]:
    if not confirm_billable:
        raise ValueError("Explicit billable-request confirmation is required")
    ensure_schema()
    with get_database_connection() as connection:
        rows = connection.execute(
            "SELECT building_id, entry FROM coarse_screening_manifest WHERE manifest_id=%s ORDER BY building_id",
            (manifest_id,),
        ).fetchall()
        attempted = {row[0] for row in connection.execute(
            "SELECT building_id FROM large_solar_screening_logs WHERE building_id=ANY(%s)",
            ([row[0] for row in rows],),
        ).fetchall()}
    todo = [(building_id, entry) for building_id, entry in rows if building_id not in attempted]
    report = {"total": len(rows), "skipped": len(rows) - len(todo), "succeeded": 0, "failed": [], "nova_requests": 0}
    if not todo:
        return report
    entries = [entry for _, entry in todo]
    geometries = load_manifest_geometries(entries)
    image, imagery_meta = _default_mosaic_builder([geometries[e["canonical_building_id"]] for e in entries])
    settings = NovaLiteSettings.from_environment()
    client = create_bedrock_client()
    for building_id, entry in todo:
        with get_database_connection() as connection:
            log_id = connection.execute(
                "INSERT INTO large_solar_screening_logs(building_id,status,payload_metadata) VALUES(%s,'PENDING',%s::jsonb) RETURNING id",
                (building_id, json.dumps({"prompt_version": PROMPT_VERSION, "model_id": settings.model_id, "max_tokens": MAX_TOKENS})),
            ).fetchone()[0]
        try:
            png = _default_crop_fetcher(image, geometries[entry["canonical_building_id"]])
            report["nova_requests"] += 1
            response = client.converse(
                modelId=settings.model_id,
                messages=[{"role": "user", "content": [
                    {"image": {"format": "png", "source": {"bytes": png}}},
                    {"text": PROMPT},
                ]}],
                inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0},
            )
            raw = "".join(block.get("text", "") for block in response["output"]["message"]["content"])
            classification, confidence, evidence = _parse(raw)
            with get_database_connection() as connection:
                with connection.transaction():
                    connection.execute(
                        "INSERT INTO large_solar_screening_results(building_id,classification,confidence,evidence) VALUES(%s,%s,%s,%s)",
                        (building_id, classification, confidence, evidence),
                    )
                    connection.execute(
                        "UPDATE large_solar_screening_logs SET status='SUCCESS',completed_at=NOW(),payload_metadata=payload_metadata||%s::jsonb WHERE id=%s",
                        (json.dumps({"usage": response.get("usage", {}), "scene_count": len(imagery_meta.get("scene_system_ids") or [])}), log_id),
                    )
            report["succeeded"] += 1
        except Exception as error:  # noqa: BLE001
            category = type(error).__name__
            diagnostic = _failure_diagnostic(error)
            with get_database_connection() as connection:
                connection.execute(
                    "UPDATE large_solar_screening_logs SET status='FAILED',completed_at=NOW(),"
                    "error_category=%s,payload_metadata=payload_metadata||%s::jsonb WHERE id=%s",
                    (category, json.dumps({"validation_error": diagnostic}) if diagnostic else "{}", log_id),
                )
            failure = {"building_id": building_id, "category": category}
            if diagnostic:
                failure["validation_error"] = diagnostic
            report["failed"].append(failure)
            if report["nova_requests"] > report["succeeded"]:
                break
    return report

