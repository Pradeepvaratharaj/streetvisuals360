import math

from database import get_database_connection
from services.location_resolution_service import get_complete_resolved_street
from services.streetview_service import generate_road_sample_points

DEFAULT_STREET_CHECKPOINT_SPACING_M = 20.0
CONCLUSIVE_UNAVAILABLE = {
    "ZERO_RESULTS_V2",
    "NOT_FOUND_V2",
    "ZERO_RESULTS_V3",
    "NOT_FOUND_V3",
    "REJECTED_NEARBY_ROAD_V3",
}


def _distance_m(a: dict, b: dict) -> float:
    radius = 6371008.8
    lat_a = math.radians(a["latitude"])
    lat_b = math.radians(b["latitude"])
    delta_lat = math.radians(b["latitude"] - a["latitude"])
    delta_lng = math.radians(b["longitude"] - a["longitude"])
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lng / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def _cached_samples(road_ids: list[int]) -> list[dict]:
    if not road_ids:
        return []
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH latest AS (
                    SELECT DISTINCT ON (
                        sample.road_id,
                        COALESCE(sample.component_index, -1),
                        COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                        ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                        ROUND(ST_Y(sample.sample_geometry)::numeric, 6)
                    )
                        sample.*
                    FROM streetview_samples AS sample
                    WHERE sample.road_id = ANY(%s)
                    ORDER BY sample.road_id,
                        COALESCE(sample.component_index, -1),
                        COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                        ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                        ROUND(ST_Y(sample.sample_geometry)::numeric, 6),
                        sample.checked_at DESC
                ),
                components AS (
                    SELECT road.id AS road_id, dump.path[1] AS component_index,
                           dump.geom::geometry(LineString, 4326) AS geometry
                    FROM roads AS road
                    CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
                    WHERE road.id = ANY(%s)
                )
                SELECT sample.id, sample.road_id, sample.sample_index,
                       ST_Y(sample.sample_geometry), ST_X(sample.sample_geometry),
                       sample.component_index, sample.measure_fraction,
                       sample.checkpoint_kind, sample.panorama_id,
                       CASE WHEN sample.panorama_geometry IS NULL THEN NULL
                            ELSE ST_Y(sample.panorama_geometry) END,
                       CASE WHEN sample.panorama_geometry IS NULL THEN NULL
                            ELSE ST_X(sample.panorama_geometry) END,
                       sample.imagery_date, sample.availability,
                       sample.status_detail, sample.checked_at,
                       CASE
                         WHEN component.geometry IS NULL THEN NULL
                         ELSE DEGREES(ST_Azimuth(
                           ST_LineInterpolatePoint(
                             component.geometry,
                             GREATEST(COALESCE(sample.measure_fraction, 0.5) - 0.0005, 0)
                           ),
                           ST_LineInterpolatePoint(
                             component.geometry,
                             LEAST(COALESCE(sample.measure_fraction, 0.5) + 0.0005, 1)
                           )
                         ))
                       END AS heading,
                       CASE WHEN sample.panorama_geometry IS NULL THEN NULL
                            ELSE ST_Distance(
                              sample.panorama_geometry::geography,
                              road.geometry::geography
                            ) END AS panorama_road_distance_m
                FROM latest AS sample
                JOIN roads AS road ON road.id = sample.road_id
                LEFT JOIN components AS component
                  ON component.road_id = sample.road_id
                 AND component.component_index = sample.component_index
                ORDER BY sample.road_id, sample.sample_index, sample.id
                """,
                (road_ids, road_ids),
            )
            rows = cursor.fetchall()

    results = []
    for row in rows:
        available = (
            row[12] == "available"
            and row[13] == "OK_ASSOCIATED_V3"
            and row[8] is not None
            and row[9] is not None
            and row[10] is not None
            and row[16] is not None
            and float(row[16]) <= 30
        )
        unavailable = row[12] == "unavailable" and row[13] in CONCLUSIVE_UNAVAILABLE
        state = "available" if available else "unavailable" if unavailable else "unresolved"
        results.append(
            {
                "checkpoint_id": f"sv-sample-{row[0]}",
                "road_id": row[1],
                "sample_index": row[2],
                "checkpoint": {"latitude": float(row[3]), "longitude": float(row[4])},
                "component_index": row[5],
                "measure_fraction": float(row[6]) if row[6] is not None else None,
                "checkpoint_kind": row[7] or "legacy",
                "panorama_id": row[8] if available else None,
                "panorama_coordinates": (
                    {"latitude": float(row[9]), "longitude": float(row[10])}
                    if row[9] is not None and row[10] is not None else None
                ),
                "imagery_date": row[11],
                "validation_state": state,
                "status_detail": row[13],
                "checked_at": row[14].isoformat() if row[14] else None,
                "heading": round(float(row[15]), 2) if row[15] is not None else None,
                "panorama_road_distance_m": (
                    round(float(row[16]), 2) if row[16] is not None else None
                ),
            }
        )
    return results


def prepare_resolved_street(
    street_id: str,
    spacing_m: float = DEFAULT_STREET_CHECKPOINT_SPACING_M,
) -> dict | None:
    if not 5 <= spacing_m <= 500:
        raise ValueError("Checkpoint spacing must be between 5 and 500 metres")
    street = get_complete_resolved_street(street_id)
    if not street:
        return None
    street_id = street["street_id"]

    expected = []
    for road_id in street["road_ids"]:
        expected.extend(
            {**checkpoint, "road_id": road_id}
            for checkpoint in generate_road_sample_points(road_id, spacing_m)
        )
    cached = _cached_samples(street["road_ids"])

    cached_conclusive = [
        sample for sample in cached
        if sample["validation_state"] in ("available", "unavailable")
    ]
    unresolved_expected = 0
    for checkpoint in expected:
        nearest = min(
            (
                _distance_m(checkpoint, sample["checkpoint"])
                for sample in cached_conclusive
                if sample["road_id"] == checkpoint["road_id"]
            ),
            default=float("inf"),
        )
        if nearest > 1.0:
            unresolved_expected += 1

    panoramas = {}
    for sample in cached:
        panorama_id = sample["panorama_id"]
        if sample["validation_state"] == "available" and panorama_id:
            panoramas.setdefault(panorama_id, sample)

    unavailable_count = sum(
        sample["validation_state"] == "unavailable" for sample in cached
    )
    unresolved_count = sum(
        sample["validation_state"] == "unresolved" for sample in cached
    )
    return {
        "street_id": street_id,
        "display_name": street["display_name"],
        "road_ids": street["road_ids"],
        "geometry": street["geometry"],
        "bounds": street["bounds"],
        "spacing_m": spacing_m,
        "expected_checkpoint_count": len(expected),
        "cached_checkpoint_count": len(cached),
        "available_checkpoint_count": sum(
            sample["validation_state"] == "available" for sample in cached
        ),
        "unavailable_checkpoint_count": unavailable_count,
        "unresolved_cached_checkpoint_count": unresolved_count,
        "new_metadata_requests_required": unresolved_expected,
        "metadata_requests_made": 0,
        "unique_panorama_count": len(panoramas),
        "analysis_locations": list(panoramas.values()),
        "checkpoint_evidence": cached,
        "status": "ready" if panoramas else "no_street_view",
        "note": (
            "Preparation reuses conclusive cached metadata and makes no new Google "
            "requests. Request estimates must be approved before verification."
        ),
    }
