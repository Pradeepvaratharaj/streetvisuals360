from __future__ import annotations

import hashlib
import json
from typing import Any

import psycopg
from shapely.geometry import mapping

from database import get_database_connection
from services.building_footprint_comparison_service import (
    BuildingFootprintComparisonError,
    METRIC_SRID,
    ensure_schema,
)
from services.imagery_authorization_scope_service import (
    StudyAreaBoundaryError,
    load_official_study_area_geometry,
)


OVERLAP_RATIO = 0.5


class RooftopInferenceBatchError(RuntimeError):
    pass


def select_spatially_distributed(
    candidates: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    if limit <= 0 or not candidates:
        return []
    ordered = sorted(
        candidates,
        key=lambda item: (item["latitude"], item["longitude"], item["canonical_id"]),
    )
    if len(ordered) <= limit:
        return ordered
    min_lat = min(item["latitude"] for item in ordered)
    max_lat = max(item["latitude"] for item in ordered)
    min_lng = min(item["longitude"] for item in ordered)
    max_lng = max(item["longitude"] for item in ordered)
    lat_span = max_lat - min_lat
    lng_span = max_lng - min_lng
    positions = [
        (
            (item["latitude"] - min_lat) / lat_span if lat_span else 0.5,
            (item["longitude"] - min_lng) / lng_span if lng_span else 0.5,
        )
        for item in ordered
    ]
    selected: list[int] = []
    remaining = set(range(len(ordered)))
    nearest = [float("inf")] * len(ordered)
    next_index = min(
        remaining,
        key=lambda index: (
            (positions[index][0] - 0.5) ** 2 + (positions[index][1] - 0.5) ** 2,
            index,
        ),
    )
    while remaining and len(selected) < limit:
        selected.append(next_index)
        remaining.remove(next_index)
        latitude, longitude = positions[next_index]
        for index in remaining:
            other_latitude, other_longitude = positions[index]
            distance = (
                (latitude - other_latitude) ** 2
                + (longitude - other_longitude) ** 2
            )
            nearest[index] = min(nearest[index], distance)
        if remaining:
            next_index = max(remaining, key=lambda index: (nearest[index], -index))
    return [ordered[index] for index in selected]


_CANDIDATE_SQL = """
WITH official_boundary AS (
    SELECT ST_SetSRID(
               ST_GeomFromGeoJSON(%(boundary_geojson)s),
               4326
           ) AS geom
), open_fp AS (
    SELECT id, source_dataset, confidence,
           ST_Transform(geom, %(srid)s) AS metric_geom, geom
    FROM open_building_footprints
), osm_fp AS (
    SELECT osm_id, ST_Transform(geom, %(srid)s) AS metric_geom, geom
    FROM osm_building_footprint_snapshot
), overlap_links AS (
    SELECT o.id AS open_id, m.osm_id
    FROM open_fp o
    JOIN osm_fp m ON ST_Intersects(o.metric_geom, m.metric_geom)
    WHERE ST_Area(ST_Intersection(o.metric_geom, m.metric_geom))
          >= %(ratio)s * LEAST(ST_Area(o.metric_geom), ST_Area(m.metric_geom))
), canonical AS (
    SELECT 'open_buildings:' || o.id::text AS canonical_id,
           'open_buildings' AS primary_source,
           o.id::text AS primary_source_id,
           o.source_dataset AS original_dataset,
           ST_Y(ST_Transform(ST_Centroid(o.metric_geom), 4326)) AS latitude,
           ST_X(ST_Transform(ST_Centroid(o.metric_geom), 4326)) AS longitude,
           ST_Area(o.metric_geom) AS area_m2,
           o.confidence,
           COALESCE(
               array_agg(DISTINCT x.osm_id)
                   FILTER (WHERE x.osm_id IS NOT NULL),
               ARRAY[]::text[]
           ) AS linked_osm_ids,
           o.geom
    FROM open_fp o
    LEFT JOIN overlap_links x ON x.open_id=o.id
    GROUP BY o.id, o.source_dataset, o.geom, o.metric_geom, o.confidence
    UNION ALL
    SELECT 'osm:' || m.osm_id, 'osm', m.osm_id, 'OpenStreetMap',
           ST_Y(ST_Transform(ST_Centroid(m.metric_geom), 4326)),
           ST_X(ST_Transform(ST_Centroid(m.metric_geom), 4326)),
           ST_Area(m.metric_geom), NULL, ARRAY[]::text[], m.geom
    FROM osm_fp m
    WHERE NOT EXISTS (SELECT 1 FROM overlap_links x WHERE x.osm_id=m.osm_id)
)
SELECT canonical_id, primary_source, primary_source_id, original_dataset,
       latitude, longitude, area_m2, confidence, linked_osm_ids
FROM canonical c
CROSS JOIN official_boundary b
WHERE ST_Covers(b.geom, c.geom)
ORDER BY canonical_id
"""


def _candidate(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "canonical_id": row[0],
        "primary_source": row[1],
        "primary_source_id": row[2],
        "original_dataset": row[3],
        "latitude": float(row[4]),
        "longitude": float(row[5]),
        "approximate_area_m2": round(float(row[6]), 1),
        "source_confidence": float(row[7]) if row[7] is not None else None,
        "linked_osm_ids": list(row[8] or []),
        "reconciliation_status": "matched" if row[8] else "source_only",
        "inside_official_study_area": True,
        "inference_status": "not_started",
    }


def preview_rooftop_inference_batch(limit: int = 25) -> dict[str, Any]:
    if not 2 <= limit <= 100:
        raise ValueError("Rooftop inference preview limit must be between 2 and 100")
    try:
        boundary = load_official_study_area_geometry()
        boundary_geojson = json.dumps(mapping(boundary), separators=(",", ":"))
        ensure_schema()
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    _CANDIDATE_SQL,
                    {
                        "srid": METRIC_SRID,
                        "ratio": OVERLAP_RATIO,
                        "boundary_geojson": boundary_geojson,
                    },
                )
                candidates = [_candidate(row) for row in cursor.fetchall()]
    except (BuildingFootprintComparisonError, StudyAreaBoundaryError, psycopg.Error) as error:
        raise RooftopInferenceBatchError(
            "Unique in-boundary rooftop inference candidates are unavailable"
        ) from error

    open_pool = [item for item in candidates if item["primary_source"] == "open_buildings"]
    osm_pool = [item for item in candidates if item["primary_source"] == "osm"]
    osm_target = limit // 2
    open_target = limit - osm_target
    selected = [
        *select_spatially_distributed(open_pool, open_target),
        *select_spatially_distributed(osm_pool, osm_target),
    ]
    if len(selected) < limit:
        selected_ids = {item["canonical_id"] for item in selected}
        remainder = [item for item in candidates if item["canonical_id"] not in selected_ids]
        selected.extend(select_spatially_distributed(remainder, limit - len(selected)))
    selected.sort(key=lambda item: item["canonical_id"])
    manifest = [
        {
            "canonical_building_id": item["canonical_id"],
            "source": item["primary_source"],
            "original_source_id": item["primary_source_id"],
            "original_dataset": item["original_dataset"],
            "matched_reconciled_source_ids": {
                "open_buildings": (
                    [item["primary_source_id"]]
                    if item["primary_source"] == "open_buildings"
                    else []
                ),
                "osm": (
                    item["linked_osm_ids"]
                    if item["primary_source"] == "open_buildings"
                    else [item["primary_source_id"]]
                ),
            },
            "centroid": {
                "latitude": item["latitude"],
                "longitude": item["longitude"],
            },
            "footprint_area_m2": item["approximate_area_m2"],
            "overlap_deduplication_status": item["reconciliation_status"],
            "inside_official_study_area": item["inside_official_study_area"],
        }
        for item in selected
    ]
    manifest_id = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    source_counts = {
        "open_buildings": sum(item["primary_source"] == "open_buildings" for item in selected),
        "osm_only": sum(item["primary_source"] == "osm" for item in selected),
    }
    return {
        "status": "preview",
        "requested_buildings": limit,
        "selected_buildings": len(selected),
        "available_canonical_buildings": len(candidates),
        "source_counts": source_counts,
        "candidates": selected,
        "manifest": {
            "manifest_id": manifest_id,
            "entries": manifest,
        },
        "deduplication": {
            "rule": "overlap_at_least_50_percent_of_smaller_footprint",
            "open_buildings_precedence": True,
            "matched_osm_inferred_separately": False,
        },
        "estimated_nova_requests": len(selected),
        "estimated_imagery_inputs": len(selected),
        "can_start": False,
        "start_blockers": [
            "authorized non-Google imagery is required for every candidate",
            "explicit approval of the imagery and Nova request budget is required",
        ],
        "inference_triggered": False,
    }
