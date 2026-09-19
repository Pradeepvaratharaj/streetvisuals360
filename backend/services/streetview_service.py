import json
import math
import os
import socket
from datetime import datetime, timezone
from urllib import error, parse, request

import psycopg

from database import get_database_connection

STREETVIEW_METADATA_URL = "https://maps.googleapis.com/maps/api/streetview/metadata"
DEFAULT_SAMPLE_SPACING_M = 50.0
DEFAULT_SEARCH_RADIUS_M = 50
FALLBACK_SEARCH_RADIUS_M = 100
MAX_PANORAMA_ROAD_DISTANCE_M = 30.0
CLASSIFICATION_VERSION = "V2"
TURN_THRESHOLD_DEGREES = 20.0
CHECKPOINT_DEDUPLICATION_M = 8.0
LOCATION_CACHE_RADIUS_M = 10.0
MAX_SAMPLES_PER_ROAD = 100
REQUEST_TIMEOUT_SECONDS = 8

CHECKPOINT_CTE = """
    WITH components AS (
        SELECT
            road.id AS road_id,
            dump.path[1] AS component_index,
            dump.geom::geometry(LineString, 4326) AS geometry,
            ST_Length(dump.geom::geography) AS length_m
        FROM roads AS road
        CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
        WHERE (%s::integer IS NULL OR road.id = %s)
    ),
    vertex_rows AS (
        SELECT
            component.*,
            point.path[1] AS vertex_index,
            point.geom::geometry(Point, 4326) AS point,
            LAG(point.geom) OVER (
                PARTITION BY component.road_id, component.component_index
                ORDER BY point.path
            ) AS previous_point,
            LEAD(point.geom) OVER (
                PARTITION BY component.road_id, component.component_index
                ORDER BY point.path
            ) AS next_point
        FROM components AS component
        CROSS JOIN LATERAL ST_DumpPoints(component.geometry) AS point
    ),
    geometry_vertices AS (
        SELECT
            road_id,
            component_index,
            point,
            CASE
                WHEN previous_point IS NULL THEN 0.0
                WHEN next_point IS NULL THEN 1.0
                ELSE ST_LineLocatePoint(geometry, point)
            END AS measure_fraction,
            CASE
                WHEN previous_point IS NULL OR next_point IS NULL
                    THEN 'endpoint'
                ELSE 'bend'
            END AS checkpoint_kind,
            CASE
                WHEN previous_point IS NULL OR next_point IS NULL THEN 1
                ELSE 3
            END AS priority
        FROM vertex_rows
        WHERE previous_point IS NULL
           OR next_point IS NULL
           OR DEGREES(ABS(ATAN2(
                SIN(
                    ST_Azimuth(
                        ST_Transform(point, 32643),
                        ST_Transform(next_point, 32643)
                    ) - ST_Azimuth(
                        ST_Transform(previous_point, 32643),
                        ST_Transform(point, 32643)
                    )
                ),
                COS(
                    ST_Azimuth(
                        ST_Transform(point, 32643),
                        ST_Transform(next_point, 32643)
                    ) - ST_Azimuth(
                        ST_Transform(previous_point, 32643),
                        ST_Transform(point, 32643)
                    )
                )
           ))) >= %s
    ),
    interval_points AS (
        SELECT
            component.road_id,
            component.component_index,
            ST_LineInterpolatePoint(
                component.geometry,
                LEAST(
                    (step.i * %s) / NULLIF(component.length_m, 0),
                    1.0
                )
            ) AS point,
            LEAST(
                (step.i * %s) / NULLIF(component.length_m, 0),
                1.0
            )
                AS measure_fraction,
            'interval' AS checkpoint_kind,
            4 AS priority
        FROM components AS component
        CROSS JOIN LATERAL generate_series(
            0,
            GREATEST(CEIL(component.length_m / %s)::integer, 1)
        ) AS step(i)
    ),
    junction_points AS (
        SELECT
            component.road_id,
            component.component_index,
            intersection.geom::geometry(Point, 4326) AS point,
            ST_LineLocatePoint(component.geometry, intersection.geom)
                AS measure_fraction,
            'junction' AS checkpoint_kind,
            2 AS priority
        FROM components AS component
        JOIN roads AS other
          ON other.id <> component.road_id
         AND ST_Intersects(component.geometry, other.geometry)
        CROSS JOIN LATERAL ST_Dump(
            ST_CollectionExtract(
                ST_Intersection(component.geometry, other.geometry),
                1
            )
        ) AS intersection
    ),
    candidates AS (
        SELECT * FROM geometry_vertices
        UNION ALL
        SELECT * FROM interval_points
        UNION ALL
        SELECT * FROM junction_points
    ),
    clustered AS (
        SELECT
            candidate.*,
            ST_ClusterDBSCAN(
                ST_Transform(candidate.point, 32643),
                eps => %s,
                minpoints => 1
            ) OVER (
                PARTITION BY candidate.road_id, candidate.component_index
            ) AS cluster_id
        FROM candidates AS candidate
        WHERE candidate.checkpoint_kind <> 'endpoint'
    ),
    deduplicated AS (
        SELECT
            clustered.*,
            ROW_NUMBER() OVER (
                PARTITION BY road_id, component_index, cluster_id
                ORDER BY priority, measure_fraction
            ) AS cluster_rank
        FROM clustered
    ),
    selected_candidates AS (
        SELECT
            road_id,
            component_index,
            point,
            measure_fraction,
            checkpoint_kind
        FROM geometry_vertices
        WHERE checkpoint_kind = 'endpoint'
        UNION ALL
        SELECT
            candidate.road_id,
            candidate.component_index,
            candidate.point,
            candidate.measure_fraction,
            candidate.checkpoint_kind
        FROM deduplicated AS candidate
        WHERE candidate.cluster_rank = 1
          AND NOT EXISTS (
            SELECT 1
            FROM geometry_vertices AS endpoint
            WHERE endpoint.road_id = candidate.road_id
              AND endpoint.component_index = candidate.component_index
              AND endpoint.checkpoint_kind = 'endpoint'
              AND ST_DWithin(
                ST_Transform(endpoint.point, 32643),
                ST_Transform(candidate.point, 32643),
                %s
              )
          )
    ),
    checkpoints AS (
        SELECT
            road_id,
            component_index,
            point,
            measure_fraction,
            checkpoint_kind,
            ROW_NUMBER() OVER (
                PARTITION BY road_id
                ORDER BY component_index, measure_fraction
            ) - 1 AS sample_index
        FROM selected_candidates
    )
"""


class StreetViewConfigurationError(ValueError):
    pass


class StreetViewRoadError(ValueError):
    pass


def ensure_streetview_schema() -> None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                ALTER TABLE roads
                DROP CONSTRAINT IF EXISTS roads_streetview_status_check
                """
            )
            cursor.execute(
                """
                ALTER TABLE roads
                ADD CONSTRAINT roads_streetview_status_check
                CHECK (
                    streetview_status IN (
                        'unchecked', 'available', 'partial', 'unavailable', 'error'
                    )
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS streetview_samples (
                    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    road_id INTEGER NOT NULL REFERENCES roads(id) ON DELETE CASCADE,
                    sample_index INTEGER NOT NULL,
                    sample_geometry geometry(Point, 4326) NOT NULL,
                    panorama_id TEXT,
                    panorama_geometry geometry(Point, 4326),
                    imagery_date TEXT,
                    availability TEXT NOT NULL
                        CHECK (availability IN ('available', 'unavailable', 'error')),
                    status_detail TEXT NOT NULL,
                    checked_at TIMESTAMPTZ NOT NULL,
                    UNIQUE (road_id, sample_index)
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS streetview_samples_road_idx
                ON streetview_samples (road_id)
                """
            )
            cursor.execute(
                """
                ALTER TABLE streetview_samples
                    ADD COLUMN IF NOT EXISTS component_index INTEGER,
                    ADD COLUMN IF NOT EXISTS measure_fraction DOUBLE PRECISION,
                    ADD COLUMN IF NOT EXISTS checkpoint_kind TEXT
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS streetview_location_cache (
                    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    road_id INTEGER NOT NULL REFERENCES roads(id) ON DELETE CASCADE,
                    clicked_geometry geometry(Point, 4326) NOT NULL,
                    panorama_id TEXT,
                    panorama_geometry geometry(Point, 4326),
                    imagery_date TEXT,
                    availability TEXT NOT NULL CHECK (
                        availability IN ('available', 'unavailable', 'error')
                    ),
                    status_detail TEXT NOT NULL,
                    panorama_road_distance_m DOUBLE PRECISION,
                    panorama_click_distance_m DOUBLE PRECISION,
                    checked_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS streetview_location_cache_geometry_gix
                ON streetview_location_cache USING GIST (clicked_geometry)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS streetview_samples_geometry_gix
                ON streetview_samples USING GIST (sample_geometry)
                """
            )


def _validate_coordinate(latitude: float, longitude: float) -> None:
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180")


def _get_api_key() -> str:
    api_key = os.getenv("GOOGLE_STREETVIEW_API_KEY", "").strip()
    if not api_key:
        raise StreetViewConfigurationError(
            "Street View metadata service is not configured"
        )
    return api_key


def _metadata_result(document: object) -> dict:
    if not isinstance(document, dict):
        return {
            "availability": "error",
            "status_detail": "MALFORMED_RESPONSE",
        }

    status = document.get("status")
    if status in ("ZERO_RESULTS", "NOT_FOUND"):
        return {
            "availability": "unavailable",
            "status_detail": str(status),
        }

    if status != "OK":
        return {
            "availability": "error",
            "status_detail": str(status or "MALFORMED_RESPONSE"),
        }

    panorama_id = document.get("pano_id")
    location = document.get("location")
    if not isinstance(panorama_id, str) or not isinstance(location, dict):
        return {
            "availability": "error",
            "status_detail": "MALFORMED_RESPONSE",
        }

    latitude = location.get("lat")
    longitude = location.get("lng")
    if not isinstance(latitude, (int, float)) or not isinstance(
        longitude, (int, float)
    ):
        return {
            "availability": "error",
            "status_detail": "MALFORMED_RESPONSE",
        }

    try:
        _validate_coordinate(float(latitude), float(longitude))
    except ValueError:
        return {
            "availability": "error",
            "status_detail": "MALFORMED_RESPONSE",
        }

    imagery_date = document.get("date")
    return {
        "availability": "available",
        "status_detail": "OK",
        "panorama_id": panorama_id,
        "panorama_latitude": float(latitude),
        "panorama_longitude": float(longitude),
        "imagery_date": imagery_date if isinstance(imagery_date, str) else None,
    }


def check_streetview_metadata(
    latitude: float,
    longitude: float,
    radius_m: int = DEFAULT_SEARCH_RADIUS_M,
    max_attempts: int = 2,
) -> dict:
    _validate_coordinate(latitude, longitude)
    if not 10 <= radius_m <= 100:
        raise ValueError("Street View search radius must be between 10 and 100 metres")

    api_key = _get_api_key()
    query = parse.urlencode(
        {
            "location": f"{latitude:.7f},{longitude:.7f}",
            "radius": radius_m,
            "source": "outdoor",
            "key": api_key,
        }
    )
    metadata_request = request.Request(
        f"{STREETVIEW_METADATA_URL}?{query}",
        headers={"User-Agent": "StreetVisuals360/step-7-metadata"},
    )

    if not 1 <= max_attempts <= 2:
        raise ValueError("Metadata attempts must be between 1 and 2")

    for attempt in range(max_attempts):
        try:
            with request.urlopen(
                metadata_request,
                timeout=REQUEST_TIMEOUT_SECONDS,
            ) as response:
                return _metadata_result(json.load(response))
        except (error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError):
            if attempt + 1 < max_attempts:
                continue
            return {
                "availability": "error",
                "status_detail": "NETWORK_ERROR",
            }

    return {"availability": "error", "status_detail": "NETWORK_ERROR"}


def _panorama_road_distance_m(
    road_id: int,
    panorama_latitude: float,
    panorama_longitude: float,
) -> float:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT ST_Distance(
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    geometry::geography
                )
                FROM roads
                WHERE id = %s
                """,
                (panorama_longitude, panorama_latitude, road_id),
            )
            row = cursor.fetchone()

    if row is None:
        raise StreetViewRoadError("Road not found")
    return float(row[0])


def _associate_metadata_with_road(road_id: int, metadata: dict) -> dict:
    if metadata["availability"] != "available":
        return metadata

    road_distance_m = _panorama_road_distance_m(
        road_id,
        metadata["panorama_latitude"],
        metadata["panorama_longitude"],
    )
    associated = road_distance_m <= MAX_PANORAMA_ROAD_DISTANCE_M
    return {
        **metadata,
        "availability": "available" if associated else "error",
        "status_detail": (
            f"OK_ASSOCIATED_{CLASSIFICATION_VERSION}"
            if associated
            else f"UNASSOCIATED_PANORAMA_{CLASSIFICATION_VERSION}"
        ),
        "panorama_road_distance_m": round(road_distance_m, 2),
    }


def _coordinate_distance_m(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    earth_radius_m = 6371008.8
    latitude_a_rad = math.radians(latitude_a)
    latitude_b_rad = math.radians(latitude_b)
    latitude_delta = math.radians(latitude_b - latitude_a)
    longitude_delta = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude_a_rad)
        * math.cos(latitude_b_rad)
        * math.sin(longitude_delta / 2) ** 2
    )
    return earth_radius_m * 2 * math.atan2(
        math.sqrt(haversine),
        math.sqrt(1 - haversine),
    )


def check_clicked_location_streetview(
    road_id: int,
    latitude: float,
    longitude: float,
    radius_m: int = DEFAULT_SEARCH_RADIUS_M,
) -> dict:
    """Check one clicked map position, reusing nearby persistent results."""
    _validate_coordinate(latitude, longitude)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM roads WHERE id = %s", (road_id,))
            if cursor.fetchone() is None:
                raise StreetViewRoadError("Road not found")
            cursor.execute(
                """
                SELECT
                    ST_Y(clicked_geometry),
                    ST_X(clicked_geometry),
                    panorama_id,
                    CASE WHEN panorama_geometry IS NULL
                        THEN NULL ELSE ST_Y(panorama_geometry) END,
                    CASE WHEN panorama_geometry IS NULL
                        THEN NULL ELSE ST_X(panorama_geometry) END,
                    imagery_date,
                    availability,
                    status_detail,
                    panorama_road_distance_m,
                    checked_at,
                    ST_Distance(
                        clicked_geometry::geography,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
                    )
                FROM streetview_location_cache
                WHERE road_id = %s
                  AND availability IN ('available', 'unavailable')
                  AND ST_DWithin(
                    clicked_geometry::geography,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    %s
                  )
                ORDER BY clicked_geometry <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                LIMIT 1
                """,
                (
                    longitude,
                    latitude,
                    road_id,
                    longitude,
                    latitude,
                    LOCATION_CACHE_RADIUS_M,
                    longitude,
                    latitude,
                ),
            )
            cached = cursor.fetchone()

    if cached:
        panorama_click_distance_m = None
        if cached[3] is not None and cached[4] is not None:
            panorama_click_distance_m = _coordinate_distance_m(
                latitude,
                longitude,
                float(cached[3]),
                float(cached[4]),
            )
        return {
            "road_id": road_id,
            "clicked_latitude": latitude,
            "clicked_longitude": longitude,
            "cached": True,
            "cache_distance_m": round(float(cached[10]), 2),
            "metadata_requests": 0,
            "availability": cached[6],
            "status_detail": cached[7],
            "panorama_id": cached[2],
            "panorama_latitude": float(cached[3]) if cached[3] is not None else None,
            "panorama_longitude": float(cached[4]) if cached[4] is not None else None,
            "imagery_date": cached[5],
            "panorama_road_distance_m": (
                round(float(cached[8]), 2) if cached[8] is not None else None
            ),
            "panorama_click_distance_m": (
                round(panorama_click_distance_m, 2)
                if panorama_click_distance_m is not None
                else None
            ),
            "checked_at": cached[9].isoformat(),
        }

    metadata = check_streetview_metadata(
        latitude,
        longitude,
        radius_m,
        max_attempts=1,
    )
    metadata = _associate_metadata_with_road(road_id, metadata)
    if (
        metadata["availability"] == "error"
        and metadata["status_detail"] == f"UNASSOCIATED_PANORAMA_{CLASSIFICATION_VERSION}"
    ):
        metadata = {
            **metadata,
            "availability": "unavailable",
            "status_detail": "NO_ASSOCIATED_PANORAMA",
        }

    panorama_latitude = metadata.get("panorama_latitude")
    panorama_longitude = metadata.get("panorama_longitude")
    panorama_click_distance_m = None
    if panorama_latitude is not None and panorama_longitude is not None:
        panorama_click_distance_m = _coordinate_distance_m(
            latitude,
            longitude,
            panorama_latitude,
            panorama_longitude,
        )
    checked_at = datetime.now(timezone.utc)

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO streetview_location_cache (
                    road_id,
                    clicked_geometry,
                    panorama_id,
                    panorama_geometry,
                    imagery_date,
                    availability,
                    status_detail,
                    panorama_road_distance_m,
                    panorama_click_distance_m,
                    checked_at
                ) VALUES (
                    %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                    %s,
                    CASE
                        WHEN %s::double precision IS NULL
                          OR %s::double precision IS NULL THEN NULL
                        ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                    END,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    road_id,
                    longitude,
                    latitude,
                    metadata.get("panorama_id"),
                    panorama_longitude,
                    panorama_latitude,
                    panorama_longitude,
                    panorama_latitude,
                    metadata.get("imagery_date"),
                    metadata["availability"],
                    metadata["status_detail"],
                    metadata.get("panorama_road_distance_m"),
                    panorama_click_distance_m,
                    checked_at,
                ),
            )

    return {
        "road_id": road_id,
        "clicked_latitude": latitude,
        "clicked_longitude": longitude,
        "cached": False,
        "cache_distance_m": 0.0,
        "metadata_requests": 1,
        **metadata,
        "panorama_click_distance_m": (
            round(panorama_click_distance_m, 2)
            if panorama_click_distance_m is not None
            else None
        ),
        "checked_at": checked_at.isoformat(),
    }


def _check_sample_streetview(
    road_id: int,
    latitude: float,
    longitude: float,
    radius_m: int,
) -> tuple[dict, int]:
    primary = check_streetview_metadata(
        latitude,
        longitude,
        radius_m,
    )
    request_count = 1

    if primary["availability"] == "available":
        return _associate_metadata_with_road(road_id, primary), request_count
    if primary["availability"] == "error":
        return primary, request_count

    fallback_radius_m = max(radius_m, FALLBACK_SEARCH_RADIUS_M)
    if fallback_radius_m == radius_m:
        return {
            **primary,
            "status_detail": f"{primary['status_detail']}_{CLASSIFICATION_VERSION}",
        }, request_count

    fallback = check_streetview_metadata(
        latitude,
        longitude,
        fallback_radius_m,
    )
    request_count += 1
    if fallback["availability"] == "available":
        return _associate_metadata_with_road(road_id, fallback), request_count
    if fallback["availability"] == "unavailable":
        fallback = {
            **fallback,
            "status_detail": f"{fallback['status_detail']}_{CLASSIFICATION_VERSION}",
        }
    return fallback, request_count


def _checkpoint_query_parameters(
    road_id: int | None,
    spacing_m: float,
) -> tuple:
    return (
        road_id,
        road_id,
        TURN_THRESHOLD_DEGREES,
        spacing_m,
        spacing_m,
        spacing_m,
        CHECKPOINT_DEDUPLICATION_M,
        CHECKPOINT_DEDUPLICATION_M,
    )


def _generate_checkpoint_rows(
    road_id: int | None,
    spacing_m: float,
) -> list[tuple]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                CHECKPOINT_CTE
                + """
                SELECT
                    road_id,
                    sample_index,
                    component_index,
                    measure_fraction,
                    checkpoint_kind,
                    ST_Y(point),
                    ST_X(point)
                FROM checkpoints
                ORDER BY road_id, sample_index
                """,
                _checkpoint_query_parameters(road_id, spacing_m),
            )
            return cursor.fetchall()


def generate_road_sample_points(road_id: int, spacing_m: float) -> list[dict]:
    if not 25 <= spacing_m <= 500:
        raise ValueError("Sample spacing must be between 25 and 500 metres")

    rows = _generate_checkpoint_rows(road_id, spacing_m)
    if not rows:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM roads WHERE id = %s", (road_id,))
                if cursor.fetchone() is None:
                    raise StreetViewRoadError("Road not found")

    if len(rows) > MAX_SAMPLES_PER_ROAD:
        raise ValueError(
            f"Road requires {len(rows)} samples; maximum is {MAX_SAMPLES_PER_ROAD}"
        )

    return [
        {
            "sample_index": row[1],
            "component_index": row[2],
            "measure_fraction": float(row[3]),
            "checkpoint_kind": row[4],
            "latitude": float(row[5]),
            "longitude": float(row[6]),
        }
        for row in rows
    ]


def preview_road_samples(road_id: int, spacing_m: float) -> dict:
    samples = generate_road_sample_points(road_id, spacing_m)
    cached_by_location = _get_cached_samples(road_id)
    locations = {
        (
            round(sample["latitude"], 6),
            round(sample["longitude"], 6),
        )
        for sample in samples
    }
    cached_count = sum(location in cached_by_location for location in locations)
    uncached_count = len(locations) - cached_count
    return {
        "road_id": road_id,
        "spacing_m": spacing_m,
        "sample_count": len(samples),
        "cached_sample_count": cached_count,
        "minimum_new_metadata_requests": uncached_count,
        "estimated_metadata_requests": uncached_count * 2,
        "maximum_new_metadata_requests": uncached_count * 2,
        "samples": samples,
    }


def preview_coverage_samples(spacing_m: float) -> dict:
    """Estimate whole-area sampling without contacting Google."""
    if not 25 <= spacing_m <= 500:
        raise ValueError("Sample spacing must be between 25 and 500 metres")

    rows = _generate_checkpoint_rows(None, spacing_m)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    sample.road_id,
                    ROUND(ST_Y(sample.sample_geometry)::numeric, 6),
                    ROUND(ST_X(sample.sample_geometry)::numeric, 6)
                FROM streetview_samples AS sample
                JOIN roads AS road ON road.id = sample.road_id
                WHERE (
                    sample.availability = 'available'
                    AND sample.panorama_geometry IS NOT NULL
                    AND ST_DWithin(
                        sample.panorama_geometry::geography,
                        road.geometry::geography,
                        %s
                    )
                ) OR (
                    sample.availability = 'unavailable'
                    AND sample.status_detail IN ('ZERO_RESULTS_V2', 'NOT_FOUND_V2')
                )
                """,
                (MAX_PANORAMA_ROAD_DISTANCE_M,),
            )
            cached_locations = {
                (row[0], float(row[1]), float(row[2]))
                for row in cursor.fetchall()
            }

    cached_samples = sum(
        (row[0], round(float(row[5]), 6), round(float(row[6]), 6))
        in cached_locations
        for row in rows
    )
    uncached_locations = {
        (row[0], round(float(row[5]), 6), round(float(row[6]), 6))
        for row in rows
        if (row[0], round(float(row[5]), 6), round(float(row[6]), 6))
        not in cached_locations
    }
    per_road: dict[int, int] = {}
    checkpoint_kinds: dict[str, int] = {}
    for row in rows:
        per_road[row[0]] = per_road.get(row[0], 0) + 1
        checkpoint_kinds[row[4]] = checkpoint_kinds.get(row[4], 0) + 1
    uncached_samples = len(uncached_locations)
    return {
        "total_road_count": len(per_road),
        "spacing_m": spacing_m,
        "turn_threshold_degrees": TURN_THRESHOLD_DEGREES,
        "deduplication_distance_m": CHECKPOINT_DEDUPLICATION_M,
        "estimated_sample_count": len(rows),
        "checkpoint_kinds": checkpoint_kinds,
        "cached_sample_count": cached_samples,
        "minimum_new_metadata_requests": uncached_samples,
        "estimated_new_metadata_requests": uncached_samples * 2,
        "maximum_new_metadata_requests": uncached_samples * 2,
        "request_estimate_note": (
            "Each uncached sample uses one 50 m request and only uses a second "
            "100 m request after a conclusive zero-result."
        ),
        "maximum_samples_for_one_road": max(per_road.values(), default=0),
        "roads_exceeding_per_road_limit": sum(
            count > MAX_SAMPLES_PER_ROAD for count in per_road.values()
        ),
        "per_road_request_limit": MAX_SAMPLES_PER_ROAD,
        "requests_made": 0,
    }


def _get_cached_samples(road_id: int) -> dict[tuple[float, float], dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    ST_Y(sample_geometry),
                    ST_X(sample_geometry),
                    panorama_id,
                    CASE WHEN panorama_geometry IS NULL
                        THEN NULL ELSE ST_Y(panorama_geometry) END,
                    CASE WHEN panorama_geometry IS NULL
                        THEN NULL ELSE ST_X(panorama_geometry) END,
                    imagery_date,
                    availability,
                    status_detail,
                    checked_at,
                    CASE
                        WHEN panorama_geometry IS NULL THEN NULL
                        ELSE ST_Distance(
                            panorama_geometry::geography,
                            road.geometry::geography
                        )
                    END
                FROM streetview_samples AS sample
                JOIN roads AS road ON road.id = sample.road_id
                WHERE sample.road_id = %s
                  AND (
                      (
                          sample.availability = 'available'
                          AND sample.panorama_geometry IS NOT NULL
                          AND ST_DWithin(
                              sample.panorama_geometry::geography,
                              road.geometry::geography,
                              %s
                          )
                      )
                      OR (
                          sample.availability = 'unavailable'
                          AND sample.status_detail IN ('ZERO_RESULTS_V2', 'NOT_FOUND_V2')
                      )
                  )
                """,
                (
                    road_id,
                    MAX_PANORAMA_ROAD_DISTANCE_M,
                ),
            )
            rows = cursor.fetchall()

    return {
        (round(float(row[0]), 6), round(float(row[1]), 6)): {
            "latitude": float(row[0]),
            "longitude": float(row[1]),
            "panorama_id": row[2],
            "panorama_latitude": (
                float(row[3]) if row[3] is not None else None
            ),
            "panorama_longitude": (
                float(row[4]) if row[4] is not None else None
            ),
            "imagery_date": row[5],
            "availability": row[6],
            "status_detail": row[7],
            "checked_at": row[8],
            "panorama_road_distance_m": (
                round(float(row[9]), 2) if row[9] is not None else None
            ),
            "cached": True,
        }
        for row in rows
    }


def _derive_road_status(results: list[dict]) -> str:
    availability = [result["availability"] for result in results]
    if "available" in availability:
        return "available"
    if availability and all(status == "unavailable" for status in availability):
        return "unavailable"
    return "error"


def check_road_streetview(
    road_id: int,
    spacing_m: float = DEFAULT_SAMPLE_SPACING_M,
    radius_m: int = DEFAULT_SEARCH_RADIUS_M,
    refresh: bool = False,
) -> dict:
    samples = generate_road_sample_points(road_id, spacing_m)
    checked_at = datetime.now(timezone.utc)
    cached_by_location = {} if refresh else _get_cached_samples(road_id)
    results = []
    new_results = []
    metadata_request_count = 0

    for sample in samples:
        cache_key = (
            round(sample["latitude"], 6),
            round(sample["longitude"], 6),
        )
        cached = cached_by_location.get(cache_key)
        if cached:
            results.append({**sample, **cached})
            continue

        metadata, request_count = _check_sample_streetview(
            road_id,
            sample["latitude"],
            sample["longitude"],
            radius_m,
        )
        metadata_request_count += request_count
        result = {
            **sample,
            **metadata,
            "checked_at": checked_at,
            "cached": False,
        }
        results.append(result)
        new_results.append(result)
        cached_by_location[cache_key] = {
            **metadata,
            "checked_at": checked_at,
            "cached": True,
        }

    road_status = _derive_road_status(results)

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            for result in results:
                panorama_longitude = result.get("panorama_longitude")
                panorama_latitude = result.get("panorama_latitude")
                cursor.execute(
                    """
                    INSERT INTO streetview_samples (
                        road_id,
                        sample_index,
                        sample_geometry,
                        component_index,
                        measure_fraction,
                        checkpoint_kind,
                        panorama_id,
                        panorama_geometry,
                        imagery_date,
                        availability,
                        status_detail,
                        checked_at
                    )
                    VALUES (
                        %s,
                        %s,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                        %s,
                        %s,
                        %s,
                        %s,
                        CASE
                            WHEN %s::double precision IS NULL
                              OR %s::double precision IS NULL THEN NULL
                            ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                        END,
                        %s,
                        %s,
                        %s,
                        %s
                    )
                    ON CONFLICT (road_id, sample_index)
                    DO UPDATE SET
                        sample_geometry = EXCLUDED.sample_geometry,
                        component_index = EXCLUDED.component_index,
                        measure_fraction = EXCLUDED.measure_fraction,
                        checkpoint_kind = EXCLUDED.checkpoint_kind,
                        panorama_id = EXCLUDED.panorama_id,
                        panorama_geometry = EXCLUDED.panorama_geometry,
                        imagery_date = EXCLUDED.imagery_date,
                        availability = EXCLUDED.availability,
                        status_detail = EXCLUDED.status_detail,
                        checked_at = EXCLUDED.checked_at
                    """,
                    (
                        road_id,
                        result["sample_index"],
                        result["longitude"],
                        result["latitude"],
                        result["component_index"],
                        result["measure_fraction"],
                        result["checkpoint_kind"],
                        result.get("panorama_id"),
                        panorama_longitude,
                        panorama_latitude,
                        panorama_longitude,
                        panorama_latitude,
                        result.get("imagery_date"),
                        result["availability"],
                        result["status_detail"],
                        result["checked_at"],
                    ),
                )

            cursor.execute(
                """
                DELETE FROM streetview_samples
                WHERE road_id = %s AND sample_index >= %s
                """,
                (road_id, len(results)),
            )

            cursor.execute(
                """
                UPDATE roads
                SET streetview_status = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (road_status, road_id),
            )

    panorama_ids = sorted(
        {
            result["panorama_id"]
            for result in results
            if result.get("panorama_id")
            and result["availability"] == "available"
        }
    )
    available_samples = sum(
        result["availability"] == "available" for result in results
    )
    unavailable_samples = sum(
        result["availability"] == "unavailable" for result in results
    )
    error_samples = sum(result["availability"] == "error" for result in results)
    latest_check = max(
        (result["checked_at"] for result in results if result.get("checked_at")),
        default=checked_at,
    )
    return {
        "road_id": road_id,
        "streetview_status": road_status,
        "spacing_m": spacing_m,
        "search_radius_m": radius_m,
        "fallback_search_radius_m": max(radius_m, FALLBACK_SEARCH_RADIUS_M),
        "maximum_panorama_road_distance_m": MAX_PANORAMA_ROAD_DISTANCE_M,
        "refresh_requested": refresh,
        "sample_count": len(samples),
        "metadata_requests": metadata_request_count,
        "cached_sample_count": len(samples) - len(new_results),
        "available_sample_count": available_samples,
        "unavailable_sample_count": unavailable_samples,
        "error_sample_count": error_samples,
        "unique_panorama_count": len(panorama_ids),
        "panorama_ids": panorama_ids,
        "checked_at": latest_check.isoformat(),
        "samples": results,
        "coverage_note": "Status is based on representative metadata samples, not complete Google coverage.",
    }


def get_road_streetview(road_id: int) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, streetview_status
                FROM roads
                WHERE id = %s
                """,
                (road_id,),
            )
            road = cursor.fetchone()
            if road is None:
                return None

            cursor.execute(
                """
                SELECT
                    sample.sample_index,
                    ST_Y(sample.sample_geometry),
                    ST_X(sample.sample_geometry),
                    sample.panorama_id,
                    CASE WHEN sample.panorama_geometry IS NULL
                        THEN NULL ELSE ST_Y(sample.panorama_geometry) END,
                    CASE WHEN sample.panorama_geometry IS NULL
                        THEN NULL ELSE ST_X(sample.panorama_geometry) END,
                    sample.imagery_date,
                    sample.availability,
                    sample.status_detail,
                    sample.checked_at,
                    CASE
                        WHEN sample.panorama_geometry IS NULL THEN NULL
                        ELSE ST_Distance(
                            sample.panorama_geometry::geography,
                            road.geometry::geography
                        )
                    END
                FROM streetview_samples AS sample
                JOIN roads AS road ON road.id = sample.road_id
                WHERE sample.road_id = %s
                ORDER BY sample.sample_index
                """,
                (road_id,),
            )
            rows = cursor.fetchall()

    panorama_ids = sorted(
        {row[3] for row in rows if row[3] and row[7] == "available"}
    )
    available_samples = sum(row[7] == "available" for row in rows)
    unavailable_samples = sum(row[7] == "unavailable" for row in rows)
    error_samples = sum(row[7] == "error" for row in rows)
    return {
        "road_id": road[0],
        "streetview_status": road[1],
        "sample_count": len(rows),
        "cached_sample_count": len(rows),
        "available_sample_count": available_samples,
        "unavailable_sample_count": unavailable_samples,
        "error_sample_count": error_samples,
        "unique_panorama_count": len(panorama_ids),
        "panorama_ids": panorama_ids,
        "checked_at": max((row[9] for row in rows), default=None),
        "samples": [
            {
                "sample_index": row[0],
                "latitude": float(row[1]),
                "longitude": float(row[2]),
                "panorama_id": row[3],
                "panorama_latitude": float(row[4]) if row[4] is not None else None,
                "panorama_longitude": float(row[5]) if row[5] is not None else None,
                "imagery_date": row[6],
                "availability": row[7],
                "status_detail": row[8],
                "checked_at": row[9].isoformat(),
                "panorama_road_distance_m": (
                    round(float(row[10]), 2) if row[10] is not None else None
                ),
            }
            for row in rows
        ],
        "coverage_note": "Status is based on representative metadata samples, not complete Google coverage.",
    }


def _get_atomic_streetview_coverage_collection() -> dict:
    """Return only conclusively classified road portions as GeoJSON."""
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH components AS (
                    SELECT
                        road.id AS road_id,
                        dump.path[1] AS component_index,
                        dump.geom::geometry(LineString, 4326) AS geometry
                    FROM roads AS road
                    CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
                ),
                latest_samples AS (
                    SELECT DISTINCT ON (
                        sample.road_id,
                        COALESCE(sample.component_index, -1),
                        COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                        ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                        ROUND(ST_Y(sample.sample_geometry)::numeric, 6)
                    )
                        sample.*,
                        CASE
                            WHEN sample.availability = 'available'
                             AND sample.panorama_geometry IS NOT NULL
                             AND ST_DWithin(
                                sample.panorama_geometry::geography,
                                road.geometry::geography,
                                %s
                             ) THEN 'available'
                            WHEN sample.availability = 'unavailable'
                             AND sample.status_detail IN (
                                'ZERO_RESULTS_V2',
                                'NOT_FOUND_V2'
                             )
                                THEN 'unavailable'
                            ELSE NULL
                        END AS coverage_status
                    FROM streetview_samples AS sample
                    JOIN roads AS road ON road.id = sample.road_id
                    ORDER BY
                        sample.road_id,
                        COALESCE(sample.component_index, -1),
                        COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                        ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                        ROUND(ST_Y(sample.sample_geometry)::numeric, 6),
                        sample.checked_at DESC
                ),
                located_raw AS (
                    SELECT
                        sample.road_id,
                        component.component_index,
                        component.geometry,
                        sample.measure_fraction,
                        ST_LineLocatePoint(
                            component.geometry,
                            sample.sample_geometry
                        ) AS located_fraction,
                        sample.coverage_status,
                        sample.panorama_id,
                        CASE WHEN sample.panorama_geometry IS NULL
                            THEN NULL ELSE ST_Y(sample.panorama_geometry) END
                            AS panorama_latitude,
                        CASE WHEN sample.panorama_geometry IS NULL
                            THEN NULL ELSE ST_X(sample.panorama_geometry) END
                            AS panorama_longitude,
                        sample.imagery_date,
                        sample.checked_at,
                        CASE WHEN sample.panorama_geometry IS NULL THEN NULL
                            ELSE ST_Distance(
                                sample.panorama_geometry::geography,
                                component.geometry::geography
                            )
                        END AS panorama_road_distance_m
                    FROM latest_samples AS sample
                    CROSS JOIN LATERAL (
                        SELECT candidate.component_index, candidate.geometry
                        FROM components AS candidate
                        WHERE candidate.road_id = sample.road_id
                          AND (
                            sample.component_index IS NULL
                            OR candidate.component_index = sample.component_index
                          )
                        ORDER BY ST_Distance(
                            candidate.geometry::geography,
                            sample.sample_geometry::geography
                        )
                        LIMIT 1
                    ) AS component
                ),
                located AS (
                    SELECT
                        road_id,
                        component_index,
                        geometry,
                        COALESCE(measure_fraction, located_fraction)
                            AS measure_fraction,
                        coverage_status,
                        panorama_id,
                        panorama_latitude,
                        panorama_longitude,
                        imagery_date,
                        checked_at,
                        panorama_road_distance_m
                    FROM located_raw
                    UNION ALL
                    SELECT
                        road_id,
                        component_index,
                        geometry,
                        1.0 AS measure_fraction,
                        coverage_status,
                        panorama_id,
                        panorama_latitude,
                        panorama_longitude,
                        imagery_date,
                        checked_at,
                        panorama_road_distance_m
                    FROM located_raw
                    WHERE measure_fraction IS NULL
                      AND ST_IsClosed(geometry)
                      AND located_fraction <= 0.000000001
                ),
                context AS (
                    SELECT
                        located.*,
                        LAG(coverage_status) OVER sample_order AS previous_status,
                        LEAD(coverage_status) OVER sample_order AS next_status,
                        LAG(panorama_id) OVER sample_order AS previous_panorama_id,
                        LEAD(panorama_id) OVER sample_order AS next_panorama_id,
                        LAG(panorama_latitude) OVER sample_order
                            AS previous_panorama_latitude,
                        LEAD(panorama_latitude) OVER sample_order
                            AS next_panorama_latitude,
                        LAG(panorama_longitude) OVER sample_order
                            AS previous_panorama_longitude,
                        LEAD(panorama_longitude) OVER sample_order
                            AS next_panorama_longitude,
                        LAG(imagery_date) OVER sample_order AS previous_imagery_date,
                        LEAD(imagery_date) OVER sample_order AS next_imagery_date,
                        LAG(panorama_road_distance_m) OVER sample_order
                            AS previous_road_distance_m,
                        LEAD(panorama_road_distance_m) OVER sample_order
                            AS next_road_distance_m
                    FROM located
                    WINDOW sample_order AS (
                        PARTITION BY road_id, component_index
                        ORDER BY measure_fraction
                    )
                ),
                smoothed AS (
                    SELECT
                        road_id,
                        component_index,
                        geometry,
                        measure_fraction,
                        CASE
                            WHEN coverage_status = 'unavailable'
                             AND previous_status = 'available'
                             AND next_status = 'available'
                                THEN 'available'
                            ELSE coverage_status
                        END AS coverage_status,
                        CASE WHEN coverage_status = 'unavailable'
                                  AND previous_status = 'available'
                                  AND next_status = 'available'
                            THEN COALESCE(previous_panorama_id, next_panorama_id)
                            ELSE panorama_id END AS panorama_id,
                        CASE WHEN coverage_status = 'unavailable'
                                  AND previous_status = 'available'
                                  AND next_status = 'available'
                            THEN COALESCE(
                                previous_panorama_latitude,
                                next_panorama_latitude
                            ) ELSE panorama_latitude END AS panorama_latitude,
                        CASE WHEN coverage_status = 'unavailable'
                                  AND previous_status = 'available'
                                  AND next_status = 'available'
                            THEN COALESCE(
                                previous_panorama_longitude,
                                next_panorama_longitude
                            ) ELSE panorama_longitude END AS panorama_longitude,
                        CASE WHEN coverage_status = 'unavailable'
                                  AND previous_status = 'available'
                                  AND next_status = 'available'
                            THEN COALESCE(previous_imagery_date, next_imagery_date)
                            ELSE imagery_date END AS imagery_date,
                        checked_at,
                        CASE WHEN coverage_status = 'unavailable'
                                  AND previous_status = 'available'
                                  AND next_status = 'available'
                            THEN COALESCE(
                                previous_road_distance_m,
                                next_road_distance_m
                            ) ELSE panorama_road_distance_m
                        END AS panorama_road_distance_m
                    FROM context
                ),
                paired AS (
                    SELECT
                        smoothed.*,
                        LEAD(measure_fraction) OVER sample_order AS next_fraction,
                        LEAD(coverage_status) OVER sample_order AS next_status,
                        LEAD(panorama_id) OVER sample_order AS next_panorama_id,
                        LEAD(panorama_latitude) OVER sample_order
                            AS next_panorama_latitude,
                        LEAD(panorama_longitude) OVER sample_order
                            AS next_panorama_longitude,
                        LEAD(imagery_date) OVER sample_order AS next_imagery_date,
                        LEAD(checked_at) OVER sample_order AS next_checked_at,
                        LEAD(panorama_road_distance_m) OVER sample_order
                            AS next_road_distance_m
                    FROM smoothed
                    WINDOW sample_order AS (
                        PARTITION BY road_id, component_index
                        ORDER BY measure_fraction
                    )
                ),
                portions AS (
                    SELECT
                        paired.road_id,
                        paired.component_index,
                        part.start_fraction,
                        part.end_fraction,
                        part.availability,
                        part.panorama_id,
                        part.panorama_latitude,
                        part.panorama_longitude,
                        part.imagery_date,
                        part.checked_at,
                        part.panorama_road_distance_m,
                        ST_LineSubstring(
                            paired.geometry,
                            part.start_fraction,
                            part.end_fraction
                        ) AS geometry
                    FROM paired
                    CROSS JOIN LATERAL (
                        SELECT
                            paired.coverage_status AS availability,
                            paired.panorama_id,
                            paired.panorama_latitude,
                            paired.panorama_longitude,
                            paired.imagery_date,
                            paired.checked_at,
                            paired.panorama_road_distance_m,
                            paired.measure_fraction AS start_fraction,
                            CASE
                                WHEN paired.coverage_status = paired.next_status
                                    THEN paired.next_fraction
                                ELSE (paired.measure_fraction + paired.next_fraction) / 2
                            END AS end_fraction
                        UNION ALL
                        SELECT
                            paired.next_status,
                            paired.next_panorama_id,
                            paired.next_panorama_latitude,
                            paired.next_panorama_longitude,
                            paired.next_imagery_date,
                            paired.next_checked_at,
                            paired.next_road_distance_m,
                            (paired.measure_fraction + paired.next_fraction) / 2,
                            paired.next_fraction
                        WHERE paired.coverage_status <> paired.next_status
                    ) AS part
                    WHERE paired.next_fraction IS NOT NULL
                      AND paired.coverage_status IN ('available', 'unavailable')
                      AND paired.next_status IN ('available', 'unavailable')
                )
                SELECT
                    ROW_NUMBER() OVER (
                        ORDER BY road_id, component_index, start_fraction
                    ),
                    road_id,
                    component_index,
                    start_fraction,
                    end_fraction,
                    availability,
                    panorama_id,
                    panorama_latitude,
                    panorama_longitude,
                    imagery_date,
                    checked_at,
                    panorama_road_distance_m,
                    ST_Length(geometry::geography),
                    ST_AsGeoJSON(geometry)
                FROM portions
                WHERE NOT ST_IsEmpty(geometry)
                  AND ST_NPoints(geometry) >= 2
                """,
                (MAX_PANORAMA_ROAD_DISTANCE_M,),
            )
            rows = cursor.fetchall()

    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": row[0],
                "geometry": json.loads(row[13]),
                "properties": {
                    "road_id": row[1],
                    "component_index": row[2],
                    "start_fraction": float(row[3]),
                    "end_fraction": float(row[4]),
                    "availability": row[5],
                    "panorama_id": row[6],
                    "panorama_latitude": (
                        float(row[7]) if row[7] is not None else None
                    ),
                    "panorama_longitude": (
                        float(row[8]) if row[8] is not None else None
                    ),
                    "imagery_date": row[9],
                    "checked_at": row[10].isoformat() if row[10] else None,
                    "panorama_road_distance_m": (
                        round(float(row[11]), 2) if row[11] is not None else None
                    ),
                    "length_m": round(float(row[12]), 2),
                },
            }
            for row in rows
        ],
    }


def get_streetview_coverage_collection() -> dict:
    """Return conclusively classified road portions for map rendering."""
    atomic = _get_atomic_streetview_coverage_collection()
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": feature["id"],
                "geometry": feature["geometry"],
                "properties": {
                    "road_id": feature["properties"]["road_id"],
                    "availability": feature["properties"]["availability"],
                    "length_m": feature["properties"]["length_m"],
                },
            }
            for feature in atomic["features"]
        ],
    }


def get_streetview_summary() -> dict:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*),
                    COUNT(*) FILTER (WHERE selected_for_analysis),
                    COALESCE(SUM(length_m), 0),
                    COALESCE(SUM(length_m) FILTER (WHERE selected_for_analysis), 0),
                    COUNT(*) FILTER (WHERE streetview_status = 'unchecked'),
                    COUNT(*) FILTER (WHERE streetview_status = 'available'),
                    COUNT(*) FILTER (WHERE streetview_status = 'partial'),
                    COUNT(*) FILTER (WHERE streetview_status = 'unavailable'),
                    COUNT(*) FILTER (WHERE streetview_status = 'error')
                FROM roads
                """
            )
            row = cursor.fetchone()
            cursor.execute(
                """
                SELECT
                    COUNT(*),
                    COUNT(DISTINCT panorama_id) FILTER (
                        WHERE availability = 'available'
                    )
                FROM streetview_samples
                """
            )
            sample_count, unique_panoramas = cursor.fetchone()

    return {
        "total_road_segments": row[0],
        "selected_segments": row[1],
        "total_road_length_km": round(float(row[2]) / 1000, 3),
        "selected_length_km": round(float(row[3]) / 1000, 3),
        "streetview_unchecked": row[4],
        "streetview_available": row[5],
        "streetview_partial": row[6],
        "streetview_unavailable": row[7],
        "streetview_errors": row[8],
        "stored_samples": sample_count,
        "unique_panoramas": unique_panoramas,
    }
