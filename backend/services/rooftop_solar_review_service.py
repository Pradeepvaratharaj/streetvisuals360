from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from threading import Lock
from typing import Any

import psycopg

from database import get_database_connection


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "008_rooftop_solar_human_reviews.sql"
)
PILOT_SOLAR_STATUS_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "010_satellite_pilot_solar_status.sql"
)
LARGE_SOLAR_SCREENING_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "011_large_solar_candidate_screening.sql"
)
METRIC_SRID = 32643
MATCH_OVERLAP_RATIO = 0.5
# User-specified indicative domestic energy-charge range. Actual consumer bills
# depend on slab, subsidy, self-consumption and export credit.
TN_DOMESTIC_TARIFF_MIN_INR_PER_KWH = 4.70
TN_DOMESTIC_TARIFF_MAX_INR_PER_KWH = 11.55
TN_TARIFF_REFERENCE = "User-specified indicative tariff range; updated 2026-11-07"
_schema_ready = False
_schema_lock = Lock()


class RooftopSolarReviewError(RuntimeError):
    pass


class ReviewBuildingNotFoundError(RooftopSolarReviewError):
    pass


def solar_bill_value_range(generation_units: float) -> tuple[float, float]:
    """Indicative gross energy value, not an exact bill or export-credit forecast."""
    return (
        round(generation_units * TN_DOMESTIC_TARIFF_MIN_INR_PER_KWH, 2),
        round(generation_units * TN_DOMESTIC_TARIFF_MAX_INR_PER_KWH, 2),
    )


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        try:
            with get_database_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(MIGRATION_PATH.read_text(encoding="utf-8"))
                    cursor.execute(
                        PILOT_SOLAR_STATUS_MIGRATION_PATH.read_text(encoding="utf-8")
                    )
                    cursor.execute(
                        LARGE_SOLAR_SCREENING_MIGRATION_PATH.read_text(encoding="utf-8")
                    )
                    _synchronize_buildings(cursor)
        except psycopg.Error as error:
            raise RooftopSolarReviewError(
                "Rooftop and solar review storage is unavailable"
            ) from error
        _schema_ready = True


def _synchronize_buildings(cursor: Any) -> None:
    cursor.execute(
        """
        INSERT INTO satellite_review_buildings (
            building_key, source_dataset, source_identifier, original_dataset,
            approximate_area_m2, source_confidence, geom, updated_at
        )
        SELECT 'open_buildings:' || id::text, 'open_buildings', id::text,
               source_dataset,
               COALESCE(area_in_meters, ST_Area(ST_Transform(geom, %(srid)s))),
               confidence, geom, NOW()
        FROM open_building_footprints
        ON CONFLICT (building_key) DO UPDATE SET
            original_dataset = EXCLUDED.original_dataset,
            approximate_area_m2 = EXCLUDED.approximate_area_m2,
            source_confidence = EXCLUDED.source_confidence,
            geom = EXCLUDED.geom,
            updated_at = NOW()
        """,
        {"srid": METRIC_SRID},
    )
    cursor.execute(
        """
        INSERT INTO satellite_review_buildings (
            building_key, source_dataset, source_identifier, original_dataset,
            approximate_area_m2, geom, updated_at
        )
        SELECT 'osm:' || osm_id, 'osm', osm_id, 'OpenStreetMap',
               ST_Area(ST_Transform(geom, %(srid)s)), geom, NOW()
        FROM osm_building_footprint_snapshot
        ON CONFLICT (building_key) DO UPDATE SET
            approximate_area_m2 = EXCLUDED.approximate_area_m2,
            geom = EXCLUDED.geom,
            updated_at = NOW()
        """,
        {"srid": METRIC_SRID},
    )
    cursor.execute(
        """
        WITH matches AS (
            SELECT b.building_key,
                   EXISTS (
                       SELECT 1
                       FROM satellite_review_buildings other
                       WHERE other.source_dataset <> b.source_dataset
                         AND ST_Intersects(other.geom, b.geom)
                         AND ST_Area(ST_Intersection(
                               ST_Transform(other.geom, %(srid)s),
                               ST_Transform(b.geom, %(srid)s)
                             )) >= %(ratio)s * ST_Area(ST_Transform(b.geom, %(srid)s))
                   ) AS matched
            FROM satellite_review_buildings b
        )
        UPDATE satellite_review_buildings b
        SET reconciliation_status = CASE WHEN m.matched THEN 'matched' ELSE 'source_only' END
        FROM matches m WHERE m.building_key = b.building_key
        """,
        {"srid": METRIC_SRID, "ratio": MATCH_OVERLAP_RATIO},
    )
    cursor.execute(
        """
        WITH nearest AS (
            SELECT b.building_key, road.street_name, road.street_id
            FROM satellite_review_buildings b
            CROSS JOIN LATERAL (
                SELECT r.street_name,
                       (SELECT rsr.street_id
                        FROM resolved_street_roads rsr
                        WHERE rsr.road_id = r.id
                        ORDER BY rsr.match_score DESC LIMIT 1) AS street_id
                FROM roads r
                ORDER BY r.geometry <-> ST_PointOnSurface(b.geom)
                LIMIT 1
            ) road
        )
        UPDATE satellite_review_buildings b
        SET street_name = nearest.street_name,
            street_id = nearest.street_id,
            updated_at = NOW()
        FROM nearest
        WHERE nearest.building_key = b.building_key
          AND (b.street_name IS DISTINCT FROM nearest.street_name
            OR b.street_id IS DISTINCT FROM nearest.street_id)
        """
    )


_BASE_SELECT = """
SELECT b.building_key, b.source_dataset, b.source_identifier, b.original_dataset,
       ROUND(b.approximate_area_m2::numeric, 1), b.source_confidence,
       b.reconciliation_status, b.street_id, b.street_name,
       ST_Y(ST_PointOnSurface(b.geom)), ST_X(ST_PointOnSurface(b.geom)),
       ST_AsGeoJSON(b.geom, 6),
       r.id, r.roof_shape, r.roof_material, r.review_status, r.reviewer_id,
       r.confidence, r.notes, r.observation_date, r.created_at,
       s.id, s.solar_status, s.approximate_panel_count,
       s.approximate_coverage_percent, s.review_status, s.reviewer_id,
       s.confidence, s.notes, s.observation_date, s.imagery_acquisition_date,
       s.created_at
FROM satellite_review_buildings b
LEFT JOIN rooftop_observations r ON r.building_key=b.building_key AND r.is_active
LEFT JOIN solar_observations s ON s.building_key=b.building_key AND s.is_active
"""


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _row_payload(row: tuple[Any, ...], *, include_geometry: bool = True) -> dict[str, Any]:
    payload = {
        "building_id": row[0],
        "source_dataset": row[1],
        "source_identifier": row[2],
        "original_dataset": row[3],
        "approximate_area_m2": float(row[4]) if row[4] is not None else None,
        "source_confidence": float(row[5]) if row[5] is not None else None,
        "reconciliation_status": row[6],
        "street_id": row[7],
        "street_name": row[8],
        "latitude": float(row[9]),
        "longitude": float(row[10]),
        "rooftop_observation": None,
        "solar_observation": None,
    }
    if include_geometry:
        payload["geometry"] = json.loads(row[11])
    if row[12] is not None:
        payload["rooftop_observation"] = {
            "id": row[12], "roof_shape": row[13], "roof_material": row[14],
            "review_status": row[15], "reviewer_id": row[16],
            "confidence": float(row[17]) if row[17] is not None else None,
            "notes": row[18], "observation_date": _iso(row[19]),
            "created_at": _iso(row[20]), "observation_source": "human_review",
        }
    if row[21] is not None:
        payload["solar_observation"] = {
            "id": row[21], "solar_status": row[22],
            "approximate_panel_count": row[23],
            "approximate_coverage_percent": (
                float(row[24]) if row[24] is not None else None
            ),
            "review_status": row[25], "reviewer_id": row[26],
            "confidence": float(row[27]) if row[27] is not None else None,
            "notes": row[28], "observation_date": _iso(row[29]),
            "imagery_acquisition_date": _iso(row[30]),
            "created_at": _iso(row[31]), "observation_source": "human_review",
        }
    return payload


def list_buildings(
    *,
    source_dataset: str | None = None,
    roof_shape: str | None = None,
    solar_status: str | None = None,
    reviewed: bool | None = None,
    street_id: str | None = None,
    limit: int = 10000,
    offset: int = 0,
) -> dict[str, Any]:
    ensure_schema()
    conditions = ["TRUE"]
    parameters: dict[str, Any] = {"limit": limit, "offset": offset}
    if source_dataset:
        conditions.append("b.source_dataset=%(source_dataset)s")
        parameters["source_dataset"] = source_dataset
    if roof_shape:
        conditions.append("r.roof_shape=%(roof_shape)s")
        parameters["roof_shape"] = roof_shape
    if solar_status:
        conditions.append("COALESCE(s.solar_status, 'not_analyzed')=%(solar_status)s")
        parameters["solar_status"] = solar_status
    if reviewed is True:
        conditions.append("(r.id IS NOT NULL OR s.id IS NOT NULL)")
    elif reviewed is False:
        conditions.append("r.id IS NULL AND s.id IS NULL")
    if street_id:
        conditions.append("b.street_id=%(street_id)s")
        parameters["street_id"] = street_id
    where = " AND ".join(conditions)
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM ({_BASE_SELECT} WHERE {where}) q", parameters)
                total = int(cursor.fetchone()[0])
                cursor.execute(
                    f"{_BASE_SELECT} WHERE {where} ORDER BY b.building_key LIMIT %(limit)s OFFSET %(offset)s",
                    parameters,
                )
                items = [_row_payload(row) for row in cursor.fetchall()]
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Rooftop observations are unavailable") from error
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_building(building_key: str) -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"{_BASE_SELECT} WHERE b.building_key=%s", (building_key,))
                row = cursor.fetchone()
                if row is None:
                    raise ReviewBuildingNotFoundError("Building footprint was not found")
                payload = _row_payload(row)
                cursor.execute(
                    """
                    SELECT observation_type, observation_id, reviewer_id, action,
                           review_status, notes, created_at
                    FROM satellite_review_events WHERE building_key=%s
                    ORDER BY created_at DESC, id DESC
                    """,
                    (building_key,),
                )
                payload["review_history"] = [
                    {
                        "observation_type": item[0], "observation_id": item[1],
                        "reviewer_id": item[2], "action": item[3],
                        "review_status": item[4], "notes": item[5],
                        "created_at": _iso(item[6]),
                    }
                    for item in cursor.fetchall()
                ]
                return payload
    except ReviewBuildingNotFoundError:
        raise
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Building review details are unavailable") from error


def _provenance_values(payload: dict[str, Any]) -> tuple[str, str | None, date | None, str, str]:
    return (
        payload.get("imagery_provider", "google_maps_human_view"),
        payload.get("imagery_reference"),
        payload.get("imagery_acquisition_date"),
        payload.get("authorization_basis", "human_visual_review_only"),
        json.dumps(payload.get("provenance_metadata") or {}),
    )


def save_rooftop_review(building_key: str, reviewer_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT 1 FROM satellite_review_buildings WHERE building_key=%s FOR UPDATE",
                    (building_key,),
                )
                if cursor.fetchone() is None:
                    raise ReviewBuildingNotFoundError("Building footprint was not found")
                cursor.execute(
                    "SELECT id FROM rooftop_observations WHERE building_key=%s AND is_active FOR UPDATE",
                    (building_key,),
                )
                previous = cursor.fetchone()
                if previous:
                    cursor.execute(
                        "UPDATE rooftop_observations SET is_active=FALSE, updated_at=NOW() WHERE id=%s",
                        (previous[0],),
                    )
                    cursor.execute(
                        """INSERT INTO satellite_review_events
                           (building_key, observation_type, observation_id, reviewer_id,
                            action, review_status, notes)
                           SELECT building_key, 'rooftop', id, %s, 'superseded', review_status, notes
                           FROM rooftop_observations WHERE id=%s""",
                        (reviewer_id, previous[0]),
                    )
                cursor.execute(
                    """
                    INSERT INTO rooftop_observations (
                        building_key, roof_shape, roof_material, review_status,
                        reviewer_id, confidence, notes, observation_date, supersedes_id
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                    """,
                    (
                        building_key, payload["roof_shape"], payload["roof_material"],
                        payload["review_status"], reviewer_id, payload.get("confidence"),
                        payload.get("notes"), payload.get("observation_date"),
                        previous[0] if previous else None,
                    ),
                )
                observation_id = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO satellite_review_events
                       (building_key, observation_type, observation_id, reviewer_id,
                        action, review_status, notes)
                       VALUES (%s,'rooftop',%s,%s,'created',%s,%s)""",
                    (building_key, observation_id, reviewer_id, payload["review_status"], payload.get("notes")),
                )
                provider, reference, imagery_date, basis, metadata = _provenance_values(payload)
                cursor.execute(
                    """INSERT INTO satellite_observation_provenance
                       (building_key, rooftop_observation_id, imagery_provider,
                        imagery_reference, imagery_acquisition_date, authorization_basis, metadata)
                       VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                    (building_key, observation_id, provider, reference, imagery_date, basis, metadata),
                )
    except ReviewBuildingNotFoundError:
        raise
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Rooftop review could not be saved") from error
    return get_building(building_key)


def save_solar_review(building_key: str, reviewer_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT 1 FROM satellite_review_buildings WHERE building_key=%s FOR UPDATE",
                    (building_key,),
                )
                if cursor.fetchone() is None:
                    raise ReviewBuildingNotFoundError("Building footprint was not found")
                cursor.execute(
                    "SELECT id FROM solar_observations WHERE building_key=%s AND is_active FOR UPDATE",
                    (building_key,),
                )
                previous = cursor.fetchone()
                if previous:
                    cursor.execute(
                        "UPDATE solar_observations SET is_active=FALSE, updated_at=NOW() WHERE id=%s",
                        (previous[0],),
                    )
                    cursor.execute(
                        """INSERT INTO satellite_review_events
                           (building_key, observation_type, observation_id, reviewer_id,
                            action, review_status, notes)
                           SELECT building_key, 'solar', id, %s, 'superseded', review_status, notes
                           FROM solar_observations WHERE id=%s""",
                        (reviewer_id, previous[0]),
                    )
                cursor.execute(
                    """
                    INSERT INTO solar_observations (
                        building_key, solar_status, approximate_panel_count,
                        approximate_coverage_percent, review_status, reviewer_id,
                        confidence, notes, observation_date, imagery_acquisition_date,
                        supersedes_id
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                    """,
                    (
                        building_key, payload["solar_status"],
                        payload.get("approximate_panel_count"),
                        payload.get("approximate_coverage_percent"), payload["review_status"],
                        reviewer_id, payload.get("confidence"), payload.get("notes"),
                        payload.get("observation_date"), payload.get("imagery_acquisition_date"),
                        previous[0] if previous else None,
                    ),
                )
                observation_id = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO satellite_review_events
                       (building_key, observation_type, observation_id, reviewer_id,
                        action, review_status, notes)
                       VALUES (%s,'solar',%s,%s,'created',%s,%s)""",
                    (building_key, observation_id, reviewer_id, payload["review_status"], payload.get("notes")),
                )
                provider, reference, imagery_date, basis, metadata = _provenance_values(payload)
                cursor.execute(
                    """INSERT INTO satellite_observation_provenance
                       (building_key, solar_observation_id, imagery_provider,
                        imagery_reference, imagery_acquisition_date, authorization_basis, metadata)
                       VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                    (building_key, observation_id, provider, reference, imagery_date, basis, metadata),
                )
    except ReviewBuildingNotFoundError:
        raise
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Solar review could not be saved") from error
    return get_building(building_key)


def statistics() -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(*), COUNT(r.id),
                           COUNT(*) FILTER (WHERE r.roof_shape='flat'),
                           COUNT(*) FILTER (WHERE r.roof_shape='sloped'),
                           COUNT(*) FILTER (WHERE r.roof_shape='complex'),
                           COUNT(*) FILTER (WHERE r.roof_shape='unknown'),
                           COUNT(s.id),
                           COUNT(*) FILTER (WHERE s.solar_status='visible'),
                           COUNT(*) FILTER (WHERE s.solar_status='not_visible'),
                           COUNT(*) FILTER (WHERE s.solar_status='uncertain'),
                           COUNT(*) FILTER (WHERE s.id IS NULL OR s.solar_status='not_analyzed')
                    FROM satellite_review_buildings b
                    LEFT JOIN rooftop_observations r ON r.building_key=b.building_key AND r.is_active
                    LEFT JOIN solar_observations s ON s.building_key=b.building_key AND s.is_active
                    """
                )
                row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT COALESCE(b.street_id, ''), COALESCE(b.street_name, 'Unassigned'),
                           COUNT(*), COUNT(r.id), COUNT(s.id),
                           COUNT(*) FILTER (WHERE s.solar_status='visible'),
                           COUNT(*) FILTER (WHERE s.solar_status='not_visible'),
                           COUNT(*) FILTER (WHERE s.solar_status='uncertain')
                    FROM satellite_review_buildings b
                    LEFT JOIN rooftop_observations r ON r.building_key=b.building_key AND r.is_active
                    LEFT JOIN solar_observations s ON s.building_key=b.building_key AND s.is_active
                    GROUP BY b.street_id, b.street_name ORDER BY COUNT(*) DESC, b.street_name
                    """
                )
                streets = [
                    {
                        "street_id": item[0] or None, "street_name": item[1],
                        "total_mapped_buildings": item[2], "rooftops_reviewed": item[3],
                        "solar_reviewed": item[4], "solar_visible": item[5],
                        "solar_not_visible": item[6], "solar_uncertain": item[7],
                    }
                    for item in cursor.fetchall()
                ]
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Rooftop statistics are unavailable") from error
    return {
        "rooftop": {
            "total_mapped_buildings": row[0], "buildings_reviewed": row[1],
            "flat": row[2], "sloped": row[3], "complex": row[4], "unknown": row[5],
        },
        "solar": {
            "buildings_reviewed": row[6], "visible": row[7],
            "not_visible": row[8], "uncertain": row[9], "not_analyzed": row[10],
        },
        "streets": streets,
        "observation_label": "Human-reviewed visual observations",
    }


def list_coarse_screening_results() -> dict[str, Any]:
    """Saved Sentinel-2 AI-assisted screening rows joined to the approved manifest."""
    ensure_schema()
    try:
        with get_database_connection() as connection:
            rows = connection.execute(
                """
                SELECT m.building_id, m.canonical_building_id, m.source,
                       m.original_source_id, m.entry, r.material_guess,
                       r.structural_suitability, r.raw_model_response,
                       r.analyzed_at, r.data_source_type,
                       (SELECT l.payload_metadata FROM gee_nova_request_logs l
                         WHERE l.building_id = m.building_id
                           AND l.step = 'NOVA_INFERENCE' LIMIT 1),
                       potential.building_id, potential.panels_count,
                       potential.estimated_capacity_kw,
                       potential.estimated_monthly_generation_kwh,
                       potential.imagery_quality,
                       roof.id, roof.roof_shape, roof.roof_material,
                       roof.review_status,
                       solar.id, solar.solar_status,
                       solar.approximate_panel_count, solar.review_status,
                       solar.observation_date,
                       pilot.status, pilot.checked_at, pilot.expires_at,
                       detection.status,
                       (SELECT l.status FROM gee_nova_request_logs l
                         WHERE l.building_id=m.building_id
                           AND l.step='GEE_EXTRACTION' LIMIT 1),
                       (SELECT l.status FROM gee_nova_request_logs l
                         WHERE l.building_id=m.building_id
                           AND l.step='NOVA_INFERENCE' LIMIT 1),
                       large_solar.classification, large_solar.confidence,
                       large_solar.evidence, large_solar.analyzed_at,
                       potential.roof_area_m2, potential.roof_segment_count,
                       potential.roof_segments,
                       COALESCE(pilot.details->>'reason', '')
                FROM coarse_screening_manifest m
                LEFT JOIN coarse_screening_results r USING (building_id)
                LEFT JOIN rooftop_observations roof
                  ON roof.building_key=m.canonical_building_id AND roof.is_active
                LEFT JOIN solar_observations solar
                  ON solar.building_key=m.canonical_building_id AND solar.is_active
                LEFT JOIN satellite_pilot_solar_potential_status pilot
                  ON pilot.building_id=m.building_id AND pilot.expires_at > NOW()
                LEFT JOIN satellite_pilot_solar_detection_status detection
                  ON detection.building_id=m.building_id
                LEFT JOIN large_solar_screening_results large_solar
                  ON large_solar.building_id=m.building_id
                LEFT JOIN LATERAL (
                    SELECT observation.building_id, observation.panels_count,
                           observation.estimated_capacity_kw,
                           observation.estimated_monthly_generation_kwh,
                           observation.imagery_quality,
                           observation.roof_area_m2,
                           observation.roof_segment_count,
                           observation.roof_segments
                    FROM solar_potential_observations observation
                    JOIN solar_potential_scans scan
                      ON scan.scan_id=observation.scan_id
                    WHERE observation.building_id=m.canonical_building_id
                       OR (m.source='osm'
                           AND observation.building_id=m.original_source_id)
                       OR (m.source='open_buildings'
                           AND COALESCE(
                               m.entry->'matched_reconciled_source_ids'->'osm',
                               '[]'::jsonb
                           ) ? observation.building_id)
                    ORDER BY scan.completed_at DESC
                    LIMIT 1
                ) potential ON TRUE
                ORDER BY m.building_id
                """
            ).fetchall()
    except psycopg.Error as error:
        raise RooftopSolarReviewError("Coarse screening results are unavailable") from error
    items = []
    for row in rows:
        evidence = None
        raw = row[7] or ""
        try:
            evidence = json.loads(raw[raw.find("{"): raw.rfind("}") + 1]).get("evidence")
        except ValueError:
            pass
        entry = row[4] or {}
        log = row[10] or {}
        solar_detection_status = row[21] or row[28] or "not_analyzed"
        solar_potential_status = (
            "modeled" if row[11] is not None else row[25] or "not_analyzed"
        )
        rooftop_status = (
            "human_reviewed" if row[16] is not None
            else "coarse_screened" if row[6] is not None
            else "extraction_failed" if row[29] == "FAILED"
            else "inference_failed" if row[30] == "FAILED"
            else "not_analyzed"
        )
        monthly_generation = float(row[14]) if row[14] is not None else None
        bimonthly_generation = (
            round(monthly_generation * 2, 1)
            if monthly_generation is not None
            else None
        )
        monthly_savings_range = (
            solar_bill_value_range(float(row[14]))
            if row[11] is not None and row[14] is not None
            else None
        )
        bimonthly_savings_range = (
            solar_bill_value_range(bimonthly_generation)
            if row[11] is not None and bimonthly_generation is not None
            else None
        )
        items.append({
            "screening_id": row[0],
            "building_id": row[1],
            "source_dataset": row[2],
            "source_identifier": row[3],
            "latitude": (entry.get("centroid") or {}).get("latitude"),
            "longitude": (entry.get("centroid") or {}).get("longitude"),
            "footprint_area_m2": entry.get("footprint_area_m2"),
            "material_guess": row[5],
            "structural_suitability": row[6],
            "evidence": evidence,
            "analyzed_at": row[8].isoformat() if row[8] else None,
            "data_source_type": row[9] or "SENTINEL_2_COARSE",
            "model_id": log.get("model_id"),
            "imagery_scene_count": len(log.get("scene_system_ids") or []),
            "rooftop_analysis": {
                "status": rooftop_status,
                "roof_shape": row[17],
                "roof_material": row[18],
                "review_status": row[19],
            },
            "solar_potential": (
                {
                    "status": "modeled",
                    "panels_modeled": row[12],
                    "estimated_capacity_kw": row[13],
                    "estimated_monthly_generation_kwh": row[14],
                    "imagery_quality": row[15],
                    "roof_area_m2": row[35],
                    "roof_segment_count": row[36],
                    "roof_segments": row[37] or [],
                    "estimated_monthly_bill_savings_min_inr": monthly_savings_range[0],
                    "estimated_monthly_bill_savings_max_inr": monthly_savings_range[1],
                    "estimated_bimonthly_generation_units": bimonthly_generation,
                    "estimated_bimonthly_bill_savings_min_inr": bimonthly_savings_range[0],
                    "estimated_bimonthly_bill_savings_max_inr": bimonthly_savings_range[1],
                    "tariff_min_inr_per_kwh": TN_DOMESTIC_TARIFF_MIN_INR_PER_KWH,
                    "tariff_max_inr_per_kwh": TN_DOMESTIC_TARIFF_MAX_INR_PER_KWH,
                    "tariff_reference": TN_TARIFF_REFERENCE,
                }
                if row[11] is not None
                else {
                    "status": solar_potential_status,
                    "checked_at": row[26].isoformat() if row[26] else None,
                    "expires_at": row[27].isoformat() if row[27] else None,
                    "shared_google_building": row[38] == "duplicate_google_building",
                }
            ),
            "solar_detection": {
                "status": solar_detection_status,
                "message": (
                    "Solar is already installed"
                    if solar_detection_status == "visible"
                    else "No solar panels visible in reviewed imagery"
                    if solar_detection_status == "not_visible"
                    else "Solar installation is uncertain"
                    if solar_detection_status == "uncertain"
                    else "Installed-solar detection coverage unavailable"
                    if solar_detection_status == "coverage_unavailable"
                    else "Not analyzed for installed solar"
                ),
                "approximate_panel_count": row[22],
                "review_status": row[23],
                "observation_date": row[24].isoformat() if row[24] else None,
            },
            "large_solar_screening": {
                "status": row[31] or "not_analyzed",
                "confidence": row[32],
                "evidence": row[33],
                "analyzed_at": row[34].isoformat() if row[34] else None,
                "label": "Coarse Sentinel-2 candidate; requires higher-resolution or field verification",
            },
        })
    rooftop_completed = sum(
        item["rooftop_analysis"]["status"] in {"coarse_screened", "human_reviewed"}
        for item in items
    )
    potential_completed = sum(
        item["solar_potential"]["status"] != "not_analyzed" for item in items
    )
    potential_modeled = sum(
        item["solar_potential"]["status"] == "modeled" for item in items
    )
    detection_completed = sum(
        item["solar_detection"]["status"] != "not_analyzed" for item in items
    )
    return {
        "items": items,
        "total": len(items),
        "use_case_progress": {
            "rooftop": {"completed": rooftop_completed, "total": len(items)},
            "solar_potential": {
                "completed": potential_completed,
                "modeled": potential_modeled,
                "total": len(items),
            },
            "solar_detection": {"completed": detection_completed, "total": len(items)},
        },
        "label": "AI-assisted coarse screening (Sentinel-2, ~10 m). Not human-reviewed.",
        "limitations": (
            "Footprints cover only a few 10 m pixels; values are low-confidence indicators. "
            "No solar panel or capacity claim is made."
        ),
    }
