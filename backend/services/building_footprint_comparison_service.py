from pathlib import Path
import json
from threading import Lock
from typing import Any

import psycopg

from database import get_database_connection

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "006_building_footprint_comparison.sql"
)
# A footprint counts as matched when overlap covers at least this share of its own area.
MATCH_OVERLAP_RATIO = 0.5
# UTM zone 43N: metric area and overlap for the Coimbatore study area.
METRIC_SRID = 32643

_schema_ready = False
_schema_lock = Lock()


class BuildingFootprintComparisonError(RuntimeError):
    pass


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        migration = MIGRATION_PATH.read_text(encoding="utf-8")
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(migration)
        _schema_ready = True


_MATCH_CTES = """
WITH open_fp AS (
    SELECT id, ST_Transform(geom, %(srid)s) AS g FROM open_building_footprints
), osm_fp AS (
    SELECT osm_id, ST_Transform(geom, %(srid)s) AS g FROM osm_building_footprint_snapshot
), open_match AS (
    SELECT o.id,
           COALESCE(bool_or(
               ST_Area(ST_Intersection(o.g, m.g)) >= %(ratio)s * ST_Area(o.g)
           ), FALSE) AS matched
    FROM open_fp o
    LEFT JOIN osm_fp m ON ST_Intersects(o.g, m.g)
    GROUP BY o.id
), osm_match AS (
    SELECT m.osm_id,
           COALESCE(bool_or(
               ST_Area(ST_Intersection(o.g, m.g)) >= %(ratio)s * ST_Area(m.g)
           ), FALSE) AS matched
    FROM osm_fp m
    LEFT JOIN open_fp o ON ST_Intersects(o.g, m.g)
    GROUP BY m.osm_id
)
"""

_COMPARISON_SQL = _MATCH_CTES + """
SELECT
    (SELECT COUNT(*) FROM open_match),
    (SELECT COUNT(*) FROM open_match WHERE matched),
    (SELECT COUNT(*) FROM osm_match),
    (SELECT COUNT(*) FROM osm_match WHERE matched),
    (SELECT COALESCE(SUM(ST_Area(g)), 0) FROM open_fp),
    (SELECT COALESCE(SUM(ST_Area(g)), 0) FROM osm_fp)
"""

_OVERLAY_SQL = _MATCH_CTES + """
SELECT 'open_buildings' AS source, om.id::text AS footprint_id, om.matched,
       f.area_in_meters, f.confidence, ST_AsGeoJSON(f.geom, 6) AS geometry
FROM open_match om
JOIN open_building_footprints f ON f.id = om.id
UNION ALL
SELECT 'osm', sm.osm_id, sm.matched,
       ST_Area(ST_Transform(s.geom, %(srid)s)), NULL, ST_AsGeoJSON(s.geom, 6)
FROM osm_match sm
JOIN osm_building_footprint_snapshot s ON s.osm_id = sm.osm_id
"""


_USE_OVERLAY_SQL = """
WITH sightings AS (
    SELECT DISTINCT ON (a.observation_id)
           a.observation_id, a.geom,
           b.building_use, COALESCE(b.use_confidence, 1.0) AS weight,
           b.visible_floors, COALESCE(b.floor_confidence, 0.0) AS floor_weight,
           b.frontage_type, b.commercial_activity, b.attributes,
           e.heading
             + degrees(atan(
                 (((b.attributes #>> '{bbox_normalized,x1}')::float
                   + (b.attributes #>> '{bbox_normalized,x2}')::float) / 2 - 0.5)
                 * 2 * tan(radians(COALESCE(e.field_of_view, 90) / 2))
               )) AS bearing
    FROM ai_observations a
    JOIN building_observations b ON b.observation_id = a.observation_id
    JOIN observation_evidence e ON e.observation_id = a.observation_id
    WHERE a.intelligence_type = 'building'
      AND a.metadata->>'observation_set' IS DISTINCT FROM 'old'
      AND ((b.building_use IS NOT NULL AND b.building_use <> 'unknown')
           OR b.visible_floors IS NOT NULL)
      AND e.heading IS NOT NULL
      AND b.attributes #>> '{bbox_normalized,x1}' IS NOT NULL
      AND b.attributes #>> '{bbox_normalized,x2}' IS NOT NULL
    ORDER BY a.observation_id, e.evidence_id
), votes AS (
    SELECT n.id, s.observation_id,
           CASE
             WHEN s.building_use = 'mixed_use'
               OR (s.building_use = 'residential' AND (
                 s.frontage_type IN ('ground_floor_shop', 'mixed')
                 OR s.commercial_activity IN ('shopfront', 'restaurant')
                 OR COALESCE(s.attributes->>'signage_text', '') <> ''
               )) THEN 'mixed_use'
             WHEN s.building_use IN ('residential', 'commercial') THEN s.building_use
             WHEN s.building_use IS NOT NULL AND s.building_use <> 'unknown' THEN 'other'
             ELSE NULL
           END AS use_class,
           s.building_use AS building_subtype,
           s.weight, s.visible_floors, s.floor_weight
    FROM sightings s
    CROSS JOIN LATERAL (
        SELECT f.id FROM open_building_footprints f
        WHERE ST_Intersects(f.geom, ST_MakeLine(
                  s.geom,
                  ST_Project(s.geom::geography, %(reach)s, radians(s.bearing))::geometry))
        ORDER BY ST_Distance(f.geom, s.geom)
        LIMIT 1
    ) n
), scored AS (
    SELECT id,
           SUM(weight) FILTER (WHERE use_class = 'residential') AS res,
           SUM(weight) FILTER (WHERE use_class = 'commercial') AS com,
           SUM(weight) FILTER (WHERE use_class = 'mixed_use') AS mix,
           SUM(weight) FILTER (WHERE use_class = 'other') AS oth,
           COUNT(*) AS observations,
           (ARRAY_AGG(observation_id ORDER BY weight DESC, observation_id)
               FILTER (WHERE use_class = 'residential'))[1] AS residential_evidence_id,
           (ARRAY_AGG(observation_id ORDER BY weight DESC, observation_id)
               FILTER (WHERE use_class = 'commercial'))[1] AS commercial_evidence_id,
           (ARRAY_AGG(observation_id ORDER BY weight DESC, observation_id)
               FILTER (WHERE use_class = 'mixed_use'))[1] AS mixed_use_evidence_id,
           (ARRAY_AGG(observation_id ORDER BY weight DESC, observation_id)
               FILTER (WHERE use_class = 'other'))[1] AS other_evidence_id,
           (ARRAY_AGG(building_subtype ORDER BY weight DESC, observation_id)
               FILTER (WHERE use_class = 'other'))[1] AS other_subtype,
           (ARRAY_AGG(visible_floors ORDER BY floor_weight DESC, weight DESC, observation_id)
               FILTER (WHERE visible_floors IS NOT NULL AND visible_floors > 0))[1] AS visible_floors,
           (ARRAY_AGG(observation_id ORDER BY floor_weight DESC, weight DESC, observation_id)
               FILTER (WHERE visible_floors IS NOT NULL AND visible_floors > 0))[1] AS floor_evidence_id
    FROM votes GROUP BY id
)
SELECT f.id::text, f.area_in_meters, f.confidence, ST_AsGeoJSON(f.geom, 6),
       COALESCE(s.res, 0), COALESCE(s.com, 0), COALESCE(s.mix, 0), COALESCE(s.oth, 0),
       COALESCE(s.observations, 0), s.residential_evidence_id,
       s.commercial_evidence_id, s.mixed_use_evidence_id, s.other_evidence_id,
       s.visible_floors, s.floor_evidence_id, s.other_subtype
FROM open_building_footprints f
LEFT JOIN scored s ON s.id = f.id
WHERE ST_IsValid(f.geom)
  AND GeometryType(f.geom) IN ('POLYGON', 'MULTIPOLYGON')
"""

# Max distance a sighting's view ray travels to find the building it looked at.
USE_RAY_REACH_METERS = 40


def classify_use(
    residential: float, commercial: float, other: float, mixed_use: float = 0
) -> str:
    if residential == 0 and commercial == 0 and other == 0 and mixed_use == 0:
        return "unclassified"
    if mixed_use > 0 and mixed_use >= max(residential, commercial, other):
        return "mixed_use"
    if commercial >= residential and commercial >= other:
        return "commercial"
    if residential >= other:
        return "residential"
    return "other"


def compute_use_overlay() -> dict[str, Any]:
    ensure_schema()
    evidence_by_id: dict[int, dict[str, Any]] = {}
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(_USE_OVERLAY_SQL, {"reach": USE_RAY_REACH_METERS})
                rows = cursor.fetchall()
                evidence_ids = sorted({
                    int(value)
                    for row in rows
                    for value in (*row[9:13], row[14])
                    if value is not None
                })
                if evidence_ids:
                    cursor.execute(
                        """
                        SELECT a.observation_id, a.street_id, s.display_name,
                               a.confidence, a.review_status,
                               b.use_confidence, b.floor_confidence
                        FROM ai_observations a
                        JOIN building_observations b USING (observation_id)
                        LEFT JOIN resolved_streets s ON s.street_id = a.street_id
                        WHERE a.observation_id = ANY(%s)
                        """, (evidence_ids,),
                    )
                    evidence_by_id = {
                        int(row[0]): {
                            "observation_id": int(row[0]),
                            "street_id": row[1],
                            "street_name": row[2],
                            "building_detection_confidence": row[3],
                            "verification_status": row[4],
                            "use_confidence": row[5],
                            "floor_confidence": row[6],
                        }
                        for row in cursor.fetchall()
                    }
    except psycopg.Error as error:
        raise BuildingFootprintComparisonError(
            "Building use overlay is unavailable"
        ) from error
    features = []
    counts = {
        "residential": 0, "commercial": 0, "mixed_use": 0,
        "other": 0, "unclassified": 0,
    }
    for (
        fid, area, confidence, geometry, res, com, mix, oth, observations,
        residential_evidence_id, commercial_evidence_id, mixed_use_evidence_id,
        other_evidence_id, visible_floors, floor_evidence_id, other_subtype,
    ) in rows:
        use_class = classify_use(float(res), float(com), float(oth), float(mix))
        evidence_observation_id = {
            "residential": residential_evidence_id,
            "commercial": commercial_evidence_id,
            "mixed_use": mixed_use_evidence_id,
            "other": other_evidence_id,
        }.get(use_class)
        use_evidence = evidence_by_id.get(int(evidence_observation_id)) if evidence_observation_id else None
        floor_evidence = evidence_by_id.get(int(floor_evidence_id)) if floor_evidence_id else None
        counts[use_class] += 1
        features.append({
            "type": "Feature",
            "geometry": json.loads(geometry),
            "properties": {
                "source": "open_buildings",
                "footprint_id": fid,
                "building_id": f"open_buildings:{fid}",
                "use_class": use_class,
                "building_use": use_class,
                "building_subtype": other_subtype if use_class == "other" else use_class,
                "observations": int(observations),
                "area_m2": round(float(area), 1) if area is not None else None,
                "confidence": confidence,
                "evidence_observation_id": evidence_observation_id,
                "observation_id": evidence_observation_id,
                "visible_floors": visible_floors,
                "floor_evidence_observation_id": floor_evidence_id,
                "street_id": (use_evidence or floor_evidence or {}).get("street_id"),
                "street_name": (use_evidence or floor_evidence or {}).get("street_name"),
                "building_detection_confidence": (use_evidence or {}).get(
                    "building_detection_confidence"
                ),
                "use_confidence": (use_evidence or {}).get("use_confidence"),
                "floor_confidence": (floor_evidence or {}).get("floor_confidence"),
                "verification_status": (use_evidence or floor_evidence or {}).get(
                    "verification_status"
                ),
                "parcel_id": None,
                "property_matching_status": "not_available",
                "geometry_source": "Open Buildings",
            },
        })
    return {"type": "FeatureCollection", "features": features, "counts": counts}


def compute_overlay() -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    _OVERLAY_SQL,
                    {"srid": METRIC_SRID, "ratio": MATCH_OVERLAP_RATIO},
                )
                rows = cursor.fetchall()
    except psycopg.Error as error:
        raise BuildingFootprintComparisonError(
            "Building footprint overlay is unavailable"
        ) from error
    features = []
    for source, footprint_id, matched, area, confidence, geometry in rows:
        if source == "open_buildings":
            status = "open_matched" if matched else "open_only"
        else:
            status = "osm_matched" if matched else "osm_only"
        features.append({
            "type": "Feature",
            "geometry": json.loads(geometry),
            "properties": {
                "source": source,
                "footprint_id": footprint_id,
                "status": status,
                "area_m2": round(float(area), 1) if area is not None else None,
                "confidence": confidence,
            },
        })
    return {"type": "FeatureCollection", "features": features}


def compute_comparison() -> dict[str, Any]:
    ensure_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    _COMPARISON_SQL,
                    {"srid": METRIC_SRID, "ratio": MATCH_OVERLAP_RATIO},
                )
                row = cursor.fetchone()
                cursor.execute("SELECT MAX(snapshot_at) FROM osm_building_footprint_snapshot")
                snapshot_at = cursor.fetchone()[0]
    except psycopg.Error as error:
        raise BuildingFootprintComparisonError(
            "Building footprint comparison is unavailable"
        ) from error
    open_total, open_matched, osm_total, osm_matched, open_area, osm_area = row
    return {
        "open_buildings_total": int(open_total),
        "open_buildings_matched_to_osm": int(open_matched),
        "open_buildings_not_in_osm": int(open_total - open_matched),
        "osm_buildings_total": int(osm_total),
        "osm_buildings_matched_to_open_buildings": int(osm_matched),
        "osm_buildings_not_in_open_buildings": int(osm_total - osm_matched),
        "open_buildings_area_m2": round(float(open_area), 1),
        "osm_buildings_area_m2": round(float(osm_area), 1),
        "match_rule": (
            f"A footprint is matched when overlap covers at least "
            f"{int(MATCH_OVERLAP_RATIO * 100)}% of its own area."
        ),
        "osm_snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
        "attribution": (
            "Source: Open Buildings footprints (dataset license to be confirmed) "
            "and OpenStreetMap contributors. Footprints only; no rooftop or "
            "solar-panel detections."
        ),
    }
