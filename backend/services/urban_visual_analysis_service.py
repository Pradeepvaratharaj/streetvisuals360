"""Evidence-limited visual assessments of street-level imagery."""

import hashlib
import time
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from database import get_database_connection
from services.nova_lite_inference_service import (
    NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
    NOVA_LITE_COMBINED_VISUAL_LEGACY_VERSION,
    NOVA_LITE_COMBINED_VISUAL_OLDER_VERSION,
    NOVA_LITE_COMBINED_VISUAL_PREVIOUS_VERSION, _validate_input_image,
)
from services.urban_asset_inference_service import (
    InferenceConfigurationError,
    UrbanAssetInferenceError,
)


URBAN_VISUAL_ANALYSIS_VERSION = "nova-lite-urban-visual-analysis-v3"
URBAN_VISUAL_MODEL_NAME = "nova-lite-urban-visual-analysis"
COMBINED_VISUAL_MODEL_NAME = "nova-lite-combined-urban-visual-analysis"

_CATEGORIES = {
    "road_condition": {"road_surface"},
    "road_features": {"road_marking", "speed_breaker", "divider"},
    "accessibility": {"footpath", "pedestrian_crossing"},
    "infrastructure_gap": {
        "road_sign", "electric_pole", "street_light", "transformer",
        "dustbin", "street_board", "tree",
    },
    "infrastructure_condition": {
        "road_sign", "electric_pole", "street_light", "transformer",
        "electrical_cabinet", "street_furniture", "street_board", "dustbin",
        "drain", "vegetation", "debris",
    },
}

_FINDING_VALIDATION_REASONS = {
    "Feature does not match the analysis category": "feature_category",
    "Status does not match the analysis category": "status_category",
    "A visible-evidence description is required": "missing_description",
    "A suggestion requires a recommendation": "missing_recommendation",
    "Recommendations must be marked as suggestions": "unexpected_recommendation",
    "A not-visible gap cannot claim an object box": "gap_box",
    "A visible finding requires a valid image box": "invalid_box",
}


def _finding_rejection_reason(error: ValidationError) -> str:
    errors = error.errors(include_input=False)
    if not errors:
        return "invalid_finding"
    first = errors[0]
    reason = _FINDING_VALIDATION_REASONS.get(str(first.get("ctx", {}).get("error")))
    if reason:
        return reason
    fields = {
        "category", "feature", "status", "description", "recommendation",
        "confidence", "bbox_1000",
    }
    for part in first["loc"]:
        if part in fields:
            return f"invalid_{part}"
    return "invalid_finding"


class VisualFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    category: Literal[
        "road_condition", "road_features", "accessibility", "infrastructure_gap",
        "infrastructure_condition",
    ]
    feature: Literal[
        "road_surface", "road_marking", "speed_breaker", "divider",
        "footpath", "pedestrian_crossing", "road_sign", "electric_pole",
        "street_light", "transformer", "dustbin", "street_board", "tree",
        "electrical_cabinet", "street_furniture", "drain", "vegetation", "debris",
    ]
    status: Literal[
        "visible", "damaged", "maintenance_required", "suggestion", "not_visible",
    ]
    description: str = Field(min_length=1, max_length=250)
    recommendation: str = Field(max_length=250)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    bbox_1000: list[int] = Field(min_length=0, max_length=4)

    @model_validator(mode="before")
    @classmethod
    def normalize_category(cls, value):
        if isinstance(value, dict):
            feature = value.get("feature")
            if isinstance(feature, str):
                category = value.get("category")
                if category in _CATEGORIES and feature in _CATEGORIES[category]:
                    return value
                for category, features in _CATEGORIES.items():
                    if feature in features:
                        return {**value, "category": category}
        return value

    @model_validator(mode="after")
    def validate_evidence(self):
        if self.feature not in _CATEGORIES[self.category]:
            raise ValueError("Feature does not match the analysis category")
        allowed_statuses = {
            "road_condition": {"visible", "damaged"},
            "road_features": {"visible", "suggestion"},
            "accessibility": {"visible", "suggestion"},
            "infrastructure_gap": {"visible", "not_visible", "suggestion"},
            "infrastructure_condition": {"damaged", "maintenance_required"},
        }
        if self.status not in allowed_statuses[self.category]:
            raise ValueError("Status does not match the analysis category")
        if not self.description.strip():
            raise ValueError("A visible-evidence description is required")
        if self.status == "suggestion" and not self.recommendation.strip():
            raise ValueError("A suggestion requires a recommendation")
        if self.status != "suggestion" and self.recommendation.strip():
            raise ValueError("Recommendations must be marked as suggestions")
        if self.status == "not_visible":
            if self.category != "infrastructure_gap" or self.bbox_1000:
                raise ValueError("A not-visible gap cannot claim an object box")
        elif (
            len(self.bbox_1000) != 4
            or not (0 <= self.bbox_1000[0] < self.bbox_1000[2] <= 1000)
            or not (0 <= self.bbox_1000[1] < self.bbox_1000[3] <= 1000)
        ):
            raise ValueError("A visible finding requires a valid image box")
        return self


class RoadAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: Literal["good", "damaged", "unknown"]
    material: Literal["asphalt", "cement", "paving_blocks", "red_earth", "other", "unknown"]
    evidence: str = Field(max_length=250)

    @model_validator(mode="after")
    def validate_evidence(self):
        if self.status != "unknown" and not self.evidence.strip():
            raise ValueError("Road status requires visible evidence")
        return self


class UrbanVisualPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    road: RoadAssessment
    findings: list[VisualFinding] = Field(max_length=60)

    @model_validator(mode="after")
    def reject_duplicate_findings(self):
        identities = [(item.feature, tuple(item.bbox_1000)) for item in self.findings]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate findings in one image")
        return self

    def validate_direction(self, road_forward: bool):
        if not road_forward and (
            self.road.status != "unknown"
            or self.road.material != "unknown"
            or any(item.category in {"road_condition", "road_features"} for item in self.findings)
        ):
            raise ValueError("Road assessments require the designated forward view")
        if self.road.status == "damaged" and not any(
            item.category == "road_condition" and item.status == "damaged"
            for item in self.findings
        ):
            raise ValueError("A damaged road requires a boxed damage observation")
        if self.road.status == "good" and any(
            item.category == "road_condition" and item.status == "damaged"
            for item in self.findings
        ):
            raise ValueError("A road with visible damage cannot be marked good")


def _tool_config():
    finding = {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": list(_CATEGORIES)},
            "feature": {
                "type": "string",
                "enum": sorted(set().union(*_CATEGORIES.values())),
            },
            "status": {
                "type": "string",
                "enum": ["visible", "damaged", "suggestion", "not_visible"],
            },
            "description": {"type": "string"},
            "recommendation": {"type": "string"},
            "confidence": {"type": "number"},
            "bbox_1000": {"type": "array", "items": {"type": "integer"}},
        },
        "required": [
            "category", "feature", "status", "description", "recommendation",
            "confidence", "bbox_1000",
        ],
    }
    return {
        "tools": [{
            "toolSpec": {
                "name": "report_urban_visual_analysis",
                "description": "Report only evidence visible in this image.",
                "inputSchema": {"json": {
                    "type": "object",
                    "properties": {
                        "road": {
                            "type": "object",
                            "properties": {
                                "status": {"type": "string", "enum": ["good", "damaged", "unknown"]},
                                "material": {"type": "string", "enum": [
                                    "asphalt", "cement", "paving_blocks", "red_earth", "other", "unknown",
                                ]},
                                "evidence": {
                                    "type": "string",
                                    "description": (
                                        "Required and non-empty for good or damaged; "
                                        "otherwise use unknown road status."
                                    ),
                                },
                            },
                            "required": ["status", "material", "evidence"],
                        },
                        "findings": {"type": "array", "items": finding},
                    },
                    "required": ["road", "findings"],
                }},
            },
        }],
        "toolChoice": {"tool": {"name": "report_urban_visual_analysis"}},
    }


_INSTRUCTIONS = (
    "Analyze only what this single street-level image visibly supports. "
    "Report road surface condition and material, road markings, speed breakers, "
    "dividers, footpaths, pedestrian crossings, possible infrastructure gaps, "
    "and visibly damaged or maintenance-required infrastructure. "
    "Use category road_condition for road_surface; road_features for road_marking, "
    "speed_breaker or divider; accessibility for footpath or pedestrian_crossing; "
    "infrastructure_gap for road_sign, electric_pole, street_light, transformer, "
    "dustbin, street_board or tree; infrastructure_condition for damaged or "
    "maintenance-required road signs, poles, streetlights, transformers, electrical "
    "cabinets, street furniture, street boards, dustbins, drains, vegetation or debris. "
    "Use only these exact category and feature identifiers. "
    "For road_condition use status visible or damaged; for road_features and "
    "accessibility use visible or suggestion; for infrastructure_gap use visible, "
    "not_visible or suggestion; for infrastructure_condition use damaged only for "
    "clear visible damage or maintenance_required for a visible condition needing "
    "attention, such as a leaning pole, overflowing bin, blocked drain, or debris. "
    "Do not infer maintenance needs from age, ownership or appearance alone. "
    "Boxes must be four integers with x1 < x2 and "
    "y1 < y2, within 0 to 1000; use [] only for not_visible. "
    "Road good means only that the clearly visible road surface has no apparent "
    "damage; use unknown whenever visibility is insufficient. Report damage "
    "with a tight image box. Never claim anything about hidden or unseen areas. "
    "Use bbox_1000 [x1,y1,x2,y2] in 0-1000 image coordinates for visible "
    "findings. For gaps, not_visible means only not visible in this image, "
    "not absent from the street; use an empty box and describe the visible "
    "extent, and only when that extent has a clear line of sight. Do not report "
    "not_visible when the relevant area is obscured or out of frame. "
    "Suggest a missing feature only when the image shows a specific "
    "reason it may be needed; supply a boxed relevant location, visible evidence "
    "and recommendation. Otherwise do not suggest it. Do not infer safety, "
    "legal compliance, exact geographic positions, or asset absence from a "
    "single image. Return each distinct visible finding once. Use an empty "
    "recommendation unless status is suggestion. For road status good or "
    "damaged, provide non-empty visible evidence; otherwise use unknown. "
    "Do not infer road condition from an unclear or obstructed surface."
)


def analyze_urban_visual_image(
    nova_service, image_bytes: bytes, content_type: str, *, road_forward: bool,
) -> dict:
    """Make one Bedrock call and validate all returned image-scoped evidence."""
    image_format, width, height = _validate_input_image(image_bytes, content_type, 0.25)
    instruction = (
        "This is the designated forward road view; assess the road."
        if road_forward else
        "This is not the designated forward road view. Set road status and "
        "material to unknown and return no road_condition or road_features findings."
    )
    try:
        from botocore.exceptions import (
            BotoCoreError, ClientError, SSOTokenLoadError, UnauthorizedSSOTokenError,
        )
    except ImportError as error:
        raise InferenceConfigurationError("boto3 is required for Nova Lite inference") from error
    started = time.perf_counter()
    try:
        response = nova_service._get_client().converse(
            modelId=nova_service.settings.model_id,
            system=[{"text": _INSTRUCTIONS}],
            messages=[{"role": "user", "content": [
                {"text": instruction},
                {"image": {"format": image_format.lower(), "source": {"bytes": image_bytes}}},
            ]}],
            toolConfig=_tool_config(),
            inferenceConfig={"maxTokens": 3000, "temperature": 0},
            additionalModelRequestFields={"inferenceConfig": {"topK": 1}},
        )
    except (SSOTokenLoadError, UnauthorizedSSOTokenError) as error:
        raise InferenceConfigurationError("The AWS SSO session for Nova Lite has expired") from error
    except (BotoCoreError, ClientError) as error:
        raise UrbanAssetInferenceError("Nova Lite urban visual analysis failed") from error
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    calls = [block["toolUse"] for block in blocks if "toolUse" in block]
    if (
        response.get("stopReason") != "tool_use"
        or len(calls) != 1
        or calls[0].get("name") != "report_urban_visual_analysis"
    ):
        raise UrbanAssetInferenceError("Nova Lite returned no valid urban visual analysis")
    return parse_urban_visual_payload(
        calls[0].get("input"), image_bytes=image_bytes, width=width, height=height,
        road_forward=road_forward, model_id=nova_service.settings.model_id,
        response=response, started=started,
    )


def parse_urban_visual_payload(
    raw, *, image_bytes, width, height, road_forward, model_id, response, started,
) -> dict:
    """Validate visual evidence from either standalone or combined inference."""
    try:
        if not isinstance(raw, dict) or set(raw) != {"road", "findings"}:
            raise ValueError("Invalid visual analysis payload")
        if not isinstance(raw["findings"], list) or len(raw["findings"]) > 60:
            raise ValueError("Invalid findings list")
        road_assessment_rejection_reason = None
        try:
            road = RoadAssessment.model_validate(raw["road"])
        except ValidationError as error:
            road = RoadAssessment(status="unknown", material="unknown", evidence="")
            missing_evidence = any(
                str(item.get("ctx", {}).get("error"))
                == "Road status requires visible evidence"
                for item in error.errors(include_input=False)
            )
            road_assessment_rejection_reason = (
                "missing_road_evidence" if missing_evidence
                else "invalid_road_assessment"
            )
        findings = []
        identities = set()
        rejected = 0
        rejection_reasons = Counter()
        uncertain_road = False
        for item in raw["findings"]:
            try:
                finding = VisualFinding.model_validate(item)
            except ValidationError as error:
                rejected += 1
                rejection_reasons[_finding_rejection_reason(error)] += 1
                # An invalid finding might describe damage, so a good-road
                # conclusion is unsafe unless all road evidence is valid.
                uncertain_road = True
                continue
            if not road_forward and finding.category in {"road_condition", "road_features"}:
                rejected += 1
                rejection_reasons["wrong_direction"] += 1
                continue
            identity = (finding.feature, tuple(finding.bbox_1000))
            if identity in identities:
                rejected += 1
                rejection_reasons["duplicate"] += 1
                continue
            identities.add(identity)
            findings.append(finding)
        damage = any(item.category == "road_condition" and item.status == "damaged" for item in findings)
        if road_assessment_rejection_reason is None:
            if not road_forward and (
                road.status != "unknown" or road.material != "unknown"
            ):
                road_assessment_rejection_reason = "wrong_direction"
            elif road.status == "damaged" and not damage:
                road_assessment_rejection_reason = "missing_damage_finding"
            elif road.status == "good" and damage:
                road_assessment_rejection_reason = "conflicting_damage_finding"
            elif road.status == "good" and uncertain_road:
                road_assessment_rejection_reason = "uncertain_road_findings"
        rejected_road = road_assessment_rejection_reason is not None
        if rejected_road:
            road = RoadAssessment(status="unknown", material="unknown", evidence="")
        payload = UrbanVisualPayload(road=road, findings=findings)
        payload.validate_direction(road_forward)
    except (ValidationError, ValueError) as error:
        raise UrbanAssetInferenceError("Nova Lite returned invalid urban visual evidence") from error
    return {
        "analysis": payload.model_dump(),
        "rejected_findings_count": rejected,
        "rejected_finding_reasons": dict(rejection_reasons),
        "road_assessment_rejected": rejected_road,
        "road_assessment_rejection_reason": road_assessment_rejection_reason,
        "image_sha256": hashlib.sha256(image_bytes).hexdigest(),
        "image_width": width,
        "image_height": height,
        "road_forward": road_forward,
        "model_id": model_id,
        "config_version": URBAN_VISUAL_ANALYSIS_VERSION,
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "usage": response.get("usage", {}),
    }


def list_urban_visual_analysis(*, connection_factory=get_database_connection) -> dict:
    """Return saved camera-based findings; this never retrieves new imagery."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT run.run_id FROM analysis_runs run
                WHERE run.intelligence_type='urban'
                  AND (run.processing_metadata->>'visual_refetch_authorized'='true'
                       OR run.processing_metadata->>'combined_visual_version'=ANY(%s))
                  AND run.processing_metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND EXISTS (
                      SELECT 1 FROM urban_asset_analysis_jobs job
                      WHERE job.analysis_run_id=run.run_id AND job.status='completed'
                  )
                ORDER BY run.run_id DESC
            """, ([NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
                   NOVA_LITE_COMBINED_VISUAL_PREVIOUS_VERSION,
                   NOVA_LITE_COMBINED_VISUAL_LEGACY_VERSION,
                   NOVA_LITE_COMBINED_VISUAL_OLDER_VERSION,
                   "nova-lite-combined-urban-building-visual-v3",
                   "nova-lite-combined-urban-building-visual-v2"],))
            run_ids = [row[0] for row in cursor.fetchall()]
            if not run_ids:
                return {"run_id": None, "views": []}
            run_id = run_ids[0]
            cursor.execute("""
                SELECT job.job_id,job.source_image_identifier,job.heading,job.pitch,
                       job.field_of_view,ST_Y(job.camera_geometry),ST_X(job.camera_geometry),
                       job.result_metadata->'analysis'->'road',
                       job.result_metadata->>'image_width',
                       job.result_metadata->>'image_height',
                       COALESCE((job.result_metadata->>'rejected_findings_count')::int, 0),
                       COALESCE((job.result_metadata->>'road_assessment_rejected')::boolean, false),
                       job.road_id,
                       COALESCE(
                           NULLIF(BTRIM(job_street.display_name), ''),
                           NULLIF(BTRIM(road.street_name), ''),
                           NULLIF(BTRIM(corridor_street.street_name), ''),
                           NULLIF(BTRIM(mapped_street.display_name), '')
                       )
                FROM urban_asset_analysis_jobs job
                LEFT JOIN roads road ON road.id=job.road_id
                LEFT JOIN resolved_streets job_street
                  ON job_street.street_id=job.street_id
                 AND job_street.entity_type IN ('street', 'road')
                 AND LOWER(BTRIM(job_street.display_name)) <> 'coimbatore'
                LEFT JOIN LATERAL (
                    SELECT CASE
                      WHEN COUNT(DISTINCT NULLIF(BTRIM(peer.street_name), '')) = 1
                        THEN MAX(NULLIF(BTRIM(peer.street_name), ''))
                      ELSE NULL
                    END AS street_name
                    FROM roads peer
                    WHERE road.logical_street_number IS NOT NULL
                      AND peer.logical_street_number=road.logical_street_number
                      AND NULLIF(BTRIM(peer.street_name), '') IS NOT NULL
                ) corridor_street ON TRUE
                LEFT JOIN LATERAL (
                    SELECT street.display_name
                    FROM resolved_street_roads membership
                    JOIN resolved_streets street ON street.street_id=membership.street_id
                    WHERE membership.road_id=job.road_id
                      AND street.entity_type IN ('street', 'road')
                      AND LOWER(BTRIM(street.display_name)) <> 'coimbatore'
                    ORDER BY
                      ST_DistanceSphere(street.resolved_point, job.camera_geometry) NULLS LAST,
                      membership.match_score DESC,
                      street.resolution_confidence DESC,
                      street.updated_at DESC,
                      street.street_id
                    LIMIT 1
                ) mapped_street ON TRUE
                WHERE job.analysis_run_id=ANY(%s) AND job.status='completed'
                ORDER BY job.job_id
            """, (run_ids,))
            views = [{
                "job_id": row[0], "panorama_id": row[1], "heading": row[2],
                "pitch": row[3], "field_of_view": row[4],
                "latitude": row[5], "longitude": row[6], "road": row[7],
                "image_width": int(row[8]), "image_height": int(row[9]),
                "rejected_findings_count": row[10], "road_assessment_rejected": row[11],
                "road_id": row[12], "street_name": row[13],
                "findings": [],
            } for row in cursor.fetchall()]
            by_job = {view["job_id"]: view for view in views}
            cursor.execute("""
                SELECT observation.run_id, observation.observation_id,
                       observation.metadata->>'analysis_job_id',urban.attributes,
                       COALESCE(maintenance.status, 'open'),
                       COALESCE(maintenance.notes, ''), maintenance.updated_at
                FROM ai_observations observation
                JOIN urban_observations urban ON urban.observation_id=observation.observation_id
                LEFT JOIN urban_visual_maintenance maintenance
                  ON maintenance.observation_id=observation.observation_id
                WHERE observation.run_id=ANY(%s) AND observation.object_type='urban_visual_analysis'
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND observation.review_status <> 'human_rejected'
                  AND urban.attributes->>'feature' <> 'government_building'
                ORDER BY observation.observation_id
            """, (run_ids,))
            for observation_run_id, observation_id, job_id, attributes, maintenance_status, maintenance_notes, maintenance_updated_at in cursor.fetchall():
                view = by_job.get(int(job_id))
                if view is not None:
                    view["findings"].append({
                        "run_id": observation_run_id,
                        "observation_id": observation_id,
                        **attributes,
                        "maintenance_status": maintenance_status,
                        "maintenance_notes": maintenance_notes,
                        "maintenance_updated_at": maintenance_updated_at,
                    })
    return {"run_id": run_id, "views": views}


def update_urban_visual_maintenance(
    run_id: int,
    observation_id: int,
    status: str,
    notes: str,
    updated_by: str,
    *,
    connection_factory=get_database_connection,
) -> dict:
    allowed_statuses = {"open", "in_progress", "rectified"}
    if status not in allowed_statuses:
        raise ValueError("Unsupported maintenance status")
    if not isinstance(notes, str) or len(notes) > 1000:
        raise ValueError("Maintenance notes must be at most 1000 characters")
    if not isinstance(updated_by, str) or not updated_by.strip():
        raise ValueError("An authenticated reviewer is required")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO urban_visual_maintenance (
                    observation_id, status, notes, updated_by
                )
                SELECT observation.observation_id, %s, %s, %s
                FROM ai_observations observation
                JOIN urban_observations urban
                  ON urban.observation_id=observation.observation_id
                WHERE observation.observation_id=%s
                  AND observation.run_id=%s
                  AND observation.object_type='urban_visual_analysis'
                  AND urban.attributes->>'category'='infrastructure_condition'
                  AND urban.attributes->>'status' IN ('damaged', 'maintenance_required')
                ON CONFLICT (observation_id) DO UPDATE
                SET status=EXCLUDED.status,
                    notes=EXCLUDED.notes,
                    updated_by=EXCLUDED.updated_by,
                    updated_at=NOW()
                RETURNING observation_id, status, notes, updated_at
                """,
                (status, notes.strip(), updated_by.strip(), observation_id, run_id),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError("Maintenance finding not found in this run")
            return {
                "observation_id": row[0],
                "maintenance_status": row[1],
                "maintenance_notes": row[2],
                "maintenance_updated_at": row[3],
            }
