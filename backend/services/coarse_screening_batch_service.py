"""Manifest-bound, zero-retry coarse screening (Sentinel-2 via Earth Engine + Nova Lite).

Results here are AI-assisted, 10 m coarse-area indicators. They are stored in separate
tables and must never be presented as human-reviewed rooftop or solar observations.
"""

from __future__ import annotations

import hashlib
import json
import traceback
from pathlib import Path
from typing import Any, Callable, Protocol

DATA_SOURCE_TYPE = "SENTINEL_2_COARSE"
SUITABILITY_VALUES = ("HIGH", "MODERATE", "LOW")
MIN_MANIFEST_SIZE = 2
MAX_MANIFEST_SIZE = 100
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1] / "migrations" / "009_coarse_screening_batch.sql"
)

NOVA_PROMPT = (
    "Context: this crop is one rooftop footprint from an approved municipal pilot batch. Everything "
    "outside the footprint is masked black. The source is Sentinel-2 at roughly 10 m per "
    "pixel, so the footprint covers only a few pixels; judge only what is visible and say "
    "so when detail is insufficient. Do not estimate installed solar capacity or panel "
    "counts. Return only a JSON object, with no preamble, with keys: "
    '"material_guess" (short text such as "concrete", "metal sheet", "tile", or null if '
    'undeterminable), "structural_suitability" (exactly one of HIGH, MODERATE, LOW: HIGH '
    "= clean, wide, unshaded surface; MODERATE = usable but fragmented or mildly shaded; "
    'LOW = heavily obstructed or shadowed), and "evidence" (one sentence).'
)


class BatchExecutionError(RuntimeError):
    pass


class Ledger(Protocol):
    def register_manifest(self, manifest_id: str, entries: list[dict[str, Any]]) -> None: ...
    def has_nova_attempt(self, building_id: str) -> bool: ...
    def start(self, building_id: str, step: str, metadata: dict[str, Any]) -> int: ...
    def fail(self, log_id: int, error: str, metadata: dict[str, Any] | None = None) -> None: ...
    def succeed_extraction(self, log_id: int, metadata: dict[str, Any]) -> None: ...
    def record_inference_success(
        self,
        log_id: int,
        building_id: str,
        material_guess: str | None,
        suitability: str,
        raw_response: str,
        metadata: dict[str, Any],
    ) -> None: ...


def compute_manifest_id(entries: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def load_manifest(source: dict[str, Any] | str | Path) -> dict[str, Any]:
    """Load and verify an approved manifest; the hash must match its entries."""
    if not isinstance(source, dict):
        source = json.loads(Path(source).read_text(encoding="utf-8"))
    manifest = source.get("manifest", source)
    entries = manifest.get("entries")
    manifest_id = manifest.get("manifest_id")
    if not isinstance(entries, list) or not MIN_MANIFEST_SIZE <= len(entries) <= MAX_MANIFEST_SIZE:
        raise BatchExecutionError(
            f"Manifest must contain between {MIN_MANIFEST_SIZE} and {MAX_MANIFEST_SIZE} entries"
        )
    ids = [entry["canonical_building_id"] for entry in entries]
    if len(set(ids)) != len(ids):
        raise BatchExecutionError("Manifest contains duplicate canonical building IDs")
    assigned_ids = [entry.get("building_id") for entry in entries]
    if any(assigned_ids):
        if not all(
            isinstance(building_id, str)
            and building_id.startswith("CBE-ROOF-")
            and building_id.removeprefix("CBE-ROOF-").isdigit()
            for building_id in assigned_ids
        ) or len(set(assigned_ids)) != len(assigned_ids):
            raise BatchExecutionError("Manifest contains invalid or duplicate building IDs")
    if compute_manifest_id(entries) != manifest_id:
        raise BatchExecutionError("Manifest hash does not match its entries")
    return {"manifest_id": manifest_id, "entries": entries}


def stable_building_ids(entries: list[dict[str, Any]]) -> dict[str, str]:
    if all(entry.get("building_id") for entry in entries):
        return {
            entry["canonical_building_id"]: entry["building_id"]
            for entry in entries
        }
    ordered = sorted(entry["canonical_building_id"] for entry in entries)
    return {canonical: f"CBE-ROOF-{index:03d}" for index, canonical in enumerate(ordered, 1)}


def parse_model_response(raw: str) -> tuple[str | None, str]:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Model response did not contain a JSON object")
    payload = json.loads(raw[start : end + 1])
    suitability = str(payload.get("structural_suitability", "")).strip().upper()
    if suitability not in SUITABILITY_VALUES:
        raise ValueError("Model response had an invalid structural_suitability")
    material = payload.get("material_guess")
    material = str(material).strip()[:64] if material else None
    return material or None, suitability


class PostgresLedger:
    def __init__(self, connection_factory: Callable[[], Any] | None = None):
        if connection_factory is None:
            from database import get_database_connection

            connection_factory = get_database_connection
        self._connect = connection_factory

    def ensure_schema(self) -> None:
        with self._connect() as connection:
            connection.execute(MIGRATION_PATH.read_text(encoding="utf-8"))

    def register_manifest(self, manifest_id: str, entries: list[dict[str, Any]]) -> None:
        ids = stable_building_ids(entries)
        with self._connect() as connection:
            for entry in entries:
                canonical = entry["canonical_building_id"]
                connection.execute(
                    "INSERT INTO coarse_screening_manifest (building_id, manifest_id, "
                    "canonical_building_id, source, original_source_id, entry) "
                    "VALUES (%s, %s, %s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING",
                    (
                        ids[canonical],
                        manifest_id,
                        canonical,
                        entry["source"],
                        str(entry["original_source_id"]),
                        json.dumps(entry),
                    ),
                )

    def has_nova_attempt(self, building_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM gee_nova_request_logs WHERE building_id = %s "
                "AND step = 'NOVA_INFERENCE'",
                (building_id,),
            ).fetchone()
        return row is not None

    def start(self, building_id: str, step: str, metadata: dict[str, Any]) -> int:
        with self._connect() as connection:
            return connection.execute(
                "INSERT INTO gee_nova_request_logs (building_id, step, status, payload_metadata) "
                "VALUES (%s, %s, 'PENDING', %s::jsonb) RETURNING id",
                (building_id, step, json.dumps(metadata, default=str)),
            ).fetchone()[0]

    def fail(self, log_id: int, error: str, metadata: dict[str, Any] | None = None) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gee_nova_request_logs SET status = 'FAILED', error_details = %s, "
                "payload_metadata = payload_metadata || %s::jsonb WHERE id = %s",
                (error, json.dumps(metadata or {}, default=str), log_id),
            )

    def succeed_extraction(self, log_id: int, metadata: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gee_nova_request_logs SET status = 'SUCCESS', "
                "payload_metadata = payload_metadata || %s::jsonb WHERE id = %s",
                (json.dumps(metadata, default=str), log_id),
            )

    def record_inference_success(
        self,
        log_id: int,
        building_id: str,
        material_guess: str | None,
        suitability: str,
        raw_response: str,
        metadata: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            with connection.transaction():
                connection.execute(
                    "INSERT INTO coarse_screening_results (building_id, data_source_type, "
                    "material_guess, structural_suitability, raw_model_response) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (building_id, DATA_SOURCE_TYPE, material_guess, suitability, raw_response),
                )
                connection.execute(
                    "UPDATE gee_nova_request_logs SET status = 'SUCCESS', "
                    "payload_metadata = payload_metadata || %s::jsonb WHERE id = %s",
                    (json.dumps(metadata, default=str), log_id),
                )


def load_manifest_geometries(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Read-only lookup of original footprint geometries; source records are not modified."""
    from database import get_database_connection

    sql = {
        "open_buildings": (
            "SELECT id::text, ST_AsGeoJSON(geom)::json FROM open_building_footprints "
            "WHERE id::text = ANY(%s)"
        ),
        "osm": (
            "SELECT osm_id::text, ST_AsGeoJSON(geom)::json "
            "FROM osm_building_footprint_snapshot WHERE osm_id::text = ANY(%s)"
        ),
    }
    geometries: dict[str, dict[str, Any]] = {}
    with get_database_connection() as connection:
        for source, query in sql.items():
            wanted = {
                str(e["original_source_id"]): e["canonical_building_id"]
                for e in entries
                if e["source"] == source
            }
            if not wanted:
                continue
            for source_id, geometry in connection.execute(query, (list(wanted),)).fetchall():
                geometries[wanted[source_id]] = geometry
    missing = {e["canonical_building_id"] for e in entries} - set(geometries)
    if missing:
        raise BatchExecutionError(f"Footprint geometry missing for {sorted(missing)}")
    return geometries


def create_bedrock_client():
    """Bedrock Runtime client with SDK retries disabled (zero-retry on billable calls)."""
    import boto3
    from botocore.config import Config

    from services.nova_lite_inference_service import NovaLiteSettings

    settings = NovaLiteSettings.from_environment()
    session = boto3.Session(profile_name=settings.profile, region_name=settings.region)
    return session.client(
        "bedrock-runtime",
        config=Config(
            connect_timeout=10,
            read_timeout=120,
            retries={"max_attempts": 1, "mode": "standard"},
        ),
    )


class BatchExecutor:
    def __init__(
        self,
        ledger: Ledger,
        *,
        bedrock_client: Any | None = None,
        model_id: str | None = None,
        max_tokens: int | None = None,
        geometry_loader: Callable[[list[dict[str, Any]]], dict[str, dict[str, Any]]] = (
            load_manifest_geometries
        ),
        mosaic_builder: Callable[[list[dict[str, Any]]], tuple[Any, dict[str, Any]]] | None = None,
        crop_fetcher: Callable[[Any, dict[str, Any]], bytes] | None = None,
    ):
        self.ledger = ledger
        self._client = bedrock_client
        self._model_id = model_id
        self._max_tokens = max_tokens
        self._geometry_loader = geometry_loader
        self._mosaic_builder = mosaic_builder
        self._crop_fetcher = crop_fetcher

    def _settings(self) -> tuple[str, int]:
        if self._model_id and self._max_tokens:
            return self._model_id, self._max_tokens
        from services.nova_lite_inference_service import NovaLiteSettings

        settings = NovaLiteSettings.from_environment()
        return self._model_id or settings.model_id, self._max_tokens or settings.max_tokens

    def run(self, manifest_source: Any, *, confirm_billable: bool = False) -> dict[str, Any]:
        if not confirm_billable:
            raise BatchExecutionError("Explicit billable-request confirmation is required")
        manifest = load_manifest(manifest_source)
        entries = manifest["entries"]
        ids = stable_building_ids(entries)
        self.ledger.register_manifest(manifest["manifest_id"], entries)

        todo = [e for e in entries if not self.ledger.has_nova_attempt(ids[e["canonical_building_id"]])]
        report: dict[str, Any] = {
            "manifest_id": manifest["manifest_id"],
            "label": "AI-assisted coarse screening (Sentinel-2, 10 m); not human-reviewed",
            "skipped_existing_attempt": len(entries) - len(todo),
            "succeeded": [],
            "failed": [],
            "stopped_early": False,
            "gee_requests": 0,
            "nova_requests": 0,
        }
        if not todo:
            return report

        geometries = self._geometry_loader(todo)
        extraction_logs = {
            e["canonical_building_id"]: self.ledger.start(
                ids[e["canonical_building_id"]], "GEE_EXTRACTION", {"manifest_id": manifest["manifest_id"]}
            )
            for e in todo
        }
        try:
            mosaic_builder = self._mosaic_builder or _default_mosaic_builder
            image, imagery_meta = mosaic_builder([geometries[e["canonical_building_id"]] for e in todo])
            report["gee_requests"] += 1
        except Exception:  # noqa: BLE001
            details = traceback.format_exc()
            for log_id in extraction_logs.values():
                self.ledger.fail(log_id, details)
            report["failed"].append({"step": "GEE_EXTRACTION", "scope": "all"})
            report["stopped_early"] = True
            return report

        crop_fetcher = self._crop_fetcher or _default_crop_fetcher
        for entry in todo:
            canonical = entry["canonical_building_id"]
            building_id = ids[canonical]
            try:
                png = crop_fetcher(image, geometries[canonical])
                report["gee_requests"] += 1
                self.ledger.succeed_extraction(
                    extraction_logs[canonical], {**imagery_meta, "crop_bytes": len(png)}
                )
            except Exception:  # noqa: BLE001
                self.ledger.fail(extraction_logs[canonical], traceback.format_exc())
                report["failed"].append({"building_id": building_id, "step": "GEE_EXTRACTION"})
                continue

            if not self._infer(building_id, png, imagery_meta, report):
                report["stopped_early"] = True
                break
        return report

    def _infer(self, building_id: str, png: bytes, imagery_meta: dict[str, Any], report: dict) -> bool:
        model_id, max_tokens = self._settings()
        log_id = self.ledger.start(
            building_id,
            "NOVA_INFERENCE",
            {
                "model_id": model_id,
                "scene_system_ids": imagery_meta.get("scene_system_ids"),
                "acquisition_first_ms": imagery_meta.get("acquisition_first_ms"),
                "acquisition_last_ms": imagery_meta.get("acquisition_last_ms"),
                "image_bytes": len(png),
                "max_tokens": max_tokens,
            },
        )
        raw = ""
        try:
            client = self._client or create_bedrock_client()
            self._client = client
            report["nova_requests"] += 1
            response = client.converse(
                modelId=model_id,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"image": {"format": "png", "source": {"bytes": png}}},
                            {"text": NOVA_PROMPT},
                        ],
                    }
                ],
                inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
            )
            raw = "".join(
                block.get("text", "")
                for block in response["output"]["message"]["content"]
            )
            material, suitability = parse_model_response(raw)
            self.ledger.record_inference_success(
                log_id,
                building_id,
                material,
                suitability,
                raw,
                {"usage": response.get("usage", {}), "stop_reason": response.get("stopReason")},
            )
        except Exception:  # noqa: BLE001
            self.ledger.fail(log_id, traceback.format_exc(), {"raw_response": raw} if raw else None)
            report["failed"].append({"building_id": building_id, "step": "NOVA_INFERENCE"})
            return False
        report["succeeded"].append(building_id)
        return True


def _default_mosaic_builder(geometries):
    from services.earth_engine_service import build_masked_building_mosaic

    return build_masked_building_mosaic(geometries)


def _default_crop_fetcher(image, geometry):
    from services.earth_engine_service import fetch_masked_crop_png

    return fetch_masked_crop_png(image, geometry)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="Path to an approved 2-100 building manifest JSON")
    parser.add_argument("--confirm-billable", action="store_true")
    args = parser.parse_args(argv)
    ledger = PostgresLedger()
    ledger.ensure_schema()
    print(json.dumps(BatchExecutor(ledger).run(args.manifest, confirm_billable=args.confirm_billable), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
