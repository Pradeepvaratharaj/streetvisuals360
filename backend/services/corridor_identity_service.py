import json
import os
from datetime import datetime, timedelta, timezone
from urllib import error, parse, request

from database import get_database_connection

GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"
GEOCODING_TIMEOUT_SECONDS = 8
GOOGLE_CACHE_DAYS = 30


def ensure_corridor_identity_schema() -> None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS corridor_identities (
                    corridor_id TEXT PRIMARY KEY,
                    logical_street_number INTEGER NOT NULL UNIQUE,
                    corridor_type TEXT NOT NULL
                        CHECK (corridor_type IN ('street', 'road', 'neutral')),
                    display_name TEXT NOT NULL,
                    name_source TEXT NOT NULL
                        CHECK (name_source IN ('osm', 'google_geocoding', 'unresolved')),
                    naming_confidence DOUBLE PRECISION NOT NULL
                        CHECK (naming_confidence BETWEEN 0 AND 1),
                    review_required BOOLEAN NOT NULL DEFAULT FALSE,
                    google_place_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                    google_route_name_cache TEXT,
                    google_cache_expires_at TIMESTAMPTZ,
                    representative_points JSONB NOT NULL DEFAULT '[]'::jsonb,
                    checked_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )


def _corridor_type(type_lengths: dict[str, float]) -> str:
    total = sum(type_lengths.values())
    major = {"motorway", "trunk", "primary", "secondary", "tertiary"}
    local = {"residential", "living_street"}
    if type_lengths and set(type_lengths) <= major:
        return "road"
    local_share = sum(length for kind, length in type_lengths.items() if kind in local)
    if total and local_share / total >= 0.7:
        return "street"
    return "neutral"


def _corridor_rows() -> list[dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    logical_street_number,
                    ARRAY_REMOVE(
                        ARRAY_AGG(DISTINCT NULLIF(BTRIM(street_name), '')),
                        NULL
                    ),
                    JSONB_OBJECT_AGG(road_type, type_length),
                    COUNT(*)
                FROM (
                    SELECT
                        logical_street_number,
                        street_name,
                        road_type,
                        SUM(ST_Length(geometry::geography)) OVER (
                            PARTITION BY logical_street_number, road_type
                        ) AS type_length
                    FROM roads
                    WHERE selected_for_analysis
                      AND logical_street_number IS NOT NULL
                ) AS grouped
                GROUP BY logical_street_number
                ORDER BY logical_street_number
                """
            )
            rows = cursor.fetchall()
    return [
        {
            "number": row[0],
            "osm_names": row[1],
            "type_lengths": {key: float(value) for key, value in row[2].items()},
            "road_count": row[3],
        }
        for row in rows
    ]


def _representative_points(logical_number: int, limit: int) -> list[dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH components AS (
                    SELECT
                        road.id AS road_id,
                        dump.geom::geometry(LineString, 4326) AS geometry,
                        ST_Length(dump.geom::geography) AS length_m
                    FROM roads AS road
                    CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
                    WHERE road.selected_for_analysis
                      AND road.logical_street_number = %s
                ),
                candidates AS (
                    SELECT
                        component.road_id,
                        fraction.value AS fraction,
                        ST_LineInterpolatePoint(
                            component.geometry,
                            fraction.value
                        ) AS point,
                        component.length_m
                    FROM components AS component
                    CROSS JOIN (VALUES (0.25), (0.50), (0.75)) AS fraction(value)
                ),
                ranked AS (
                    SELECT
                        candidate.*,
                        ROW_NUMBER() OVER (
                            PARTITION BY candidate.road_id
                            ORDER BY
                                CASE candidate.fraction
                                    WHEN 0.50 THEN 0 ELSE 1
                                END,
                                candidate.length_m DESC
                        ) AS road_rank
                    FROM candidates AS candidate
                )
                SELECT road_id, ST_Y(point), ST_X(point)
                FROM ranked
                WHERE road_rank = 1
                ORDER BY length_m DESC, road_id
                LIMIT %s
                """,
                (logical_number, limit),
            )
            rows = cursor.fetchall()
    return [
        {"road_id": row[0], "latitude": float(row[1]), "longitude": float(row[2])}
        for row in rows
    ]


def _api_key() -> str:
    key = (
        os.getenv("GOOGLE_GEOCODING_API_KEY", "").strip()
        or os.getenv("GOOGLE_STREETVIEW_API_KEY", "").strip()
    )
    if not key:
        raise ValueError("Google Geocoding API is not configured")
    return key


def _reverse_geocode(point: dict) -> dict:
    query = parse.urlencode(
        {
            "latlng": f"{point['latitude']},{point['longitude']}",
            "result_type": "route",
            "key": _api_key(),
        }
    )
    try:
        with request.urlopen(
            f"{GEOCODING_URL}?{query}", timeout=GEOCODING_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Google Geocoding network request failed") from exc

    status = payload.get("status")
    if status not in ("OK", "ZERO_RESULTS"):
        raise RuntimeError(f"Google Geocoding returned {status or 'UNKNOWN_ERROR'}")
    if status == "ZERO_RESULTS":
        return {"route": None, "place_id": None}
    for result in payload.get("results", []):
        route = next(
            (
                component.get("long_name")
                for component in result.get("address_components", [])
                if "route" in component.get("types", [])
            ),
            None,
        )
        if route:
            return {"route": route.strip(), "place_id": result.get("place_id")}
    return {"route": None, "place_id": None}


def _persist(identity: dict) -> None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO corridor_identities (
                    corridor_id, logical_street_number, corridor_type,
                    display_name, name_source, naming_confidence,
                    review_required, google_place_ids,
                    google_route_name_cache, google_cache_expires_at,
                    representative_points, checked_at, updated_at
                ) VALUES (
                    %(corridor_id)s, %(logical_street_number)s,
                    %(corridor_type)s, %(display_name)s, %(name_source)s,
                    %(naming_confidence)s, %(review_required)s,
                    %(google_place_ids)s::jsonb, %(google_route_name_cache)s,
                    %(google_cache_expires_at)s,
                    %(representative_points)s::jsonb, %(checked_at)s, NOW()
                )
                ON CONFLICT (corridor_id) DO UPDATE SET
                    corridor_type = EXCLUDED.corridor_type,
                    display_name = EXCLUDED.display_name,
                    name_source = EXCLUDED.name_source,
                    naming_confidence = EXCLUDED.naming_confidence,
                    review_required = EXCLUDED.review_required,
                    google_place_ids = EXCLUDED.google_place_ids,
                    google_route_name_cache = EXCLUDED.google_route_name_cache,
                    google_cache_expires_at = EXCLUDED.google_cache_expires_at,
                    representative_points = EXCLUDED.representative_points,
                    checked_at = EXCLUDED.checked_at,
                    updated_at = NOW()
                """,
                {
                    **identity,
                    "google_place_ids": json.dumps(identity["google_place_ids"]),
                    "representative_points": json.dumps(
                        identity["representative_points"]
                    ),
                },
            )


def resolve_corridor_identities() -> dict:
    ensure_corridor_identity_schema()
    requests_made = 0
    identities = []
    now = datetime.now(timezone.utc)
    for corridor in _corridor_rows():
        number = corridor["number"]
        internal_id = f"LS-{number:02d}"
        corridor_type = _corridor_type(corridor["type_lengths"])
        if len(corridor["osm_names"]) == 1:
            identity = {
                "corridor_id": internal_id,
                "logical_street_number": number,
                "corridor_type": corridor_type,
                "display_name": corridor["osm_names"][0],
                "name_source": "osm",
                "naming_confidence": 1.0,
                "review_required": False,
                "google_place_ids": [],
                "google_route_name_cache": None,
                "google_cache_expires_at": None,
                "representative_points": [],
                "checked_at": now,
            }
        else:
            points = _representative_points(
                number, 2 if corridor["road_count"] > 1 else 1
            )
            results = []
            for point in points:
                results.append({**point, **_reverse_geocode(point)})
                requests_made += 1
            names = {
                result["route"].casefold(): result["route"]
                for result in results
                if result["route"]
            }
            resolved = len(names) == 1
            route_name = next(iter(names.values()), None) if resolved else None
            identity = {
                "corridor_id": internal_id,
                "logical_street_number": number,
                "corridor_type": corridor_type,
                "display_name": route_name or internal_id,
                "name_source": "google_geocoding" if resolved else "unresolved",
                "naming_confidence": 0.85 if resolved and len(results) > 1 else (0.7 if resolved else 0.0),
                "review_required": not resolved,
                "google_place_ids": sorted({result["place_id"] for result in results if result["place_id"]}),
                "google_route_name_cache": route_name,
                "google_cache_expires_at": now + timedelta(days=GOOGLE_CACHE_DAYS) if route_name else None,
                "representative_points": points,
                "checked_at": now,
            }
        _persist(identity)
        identities.append(identity)
    return {"identities": identities, "geocoding_requests": requests_made}


def get_corridor_identities() -> dict[int, dict]:
    ensure_corridor_identity_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT logical_street_number, corridor_id, corridor_type,
                       display_name, name_source, naming_confidence,
                       review_required, google_cache_expires_at
                FROM corridor_identities
                ORDER BY logical_street_number
                """
            )
            rows = cursor.fetchall()
    now = datetime.now(timezone.utc)
    return {
        row[0]: {
            "corridor_id": row[1],
            "corridor_type": row[2],
            "display_name": (
                row[3]
                if row[4] != "google_geocoding" or (row[7] and row[7] > now)
                else row[1]
            ),
            "name_source": (
                row[4]
                if row[4] != "google_geocoding" or (row[7] and row[7] > now)
                else "unresolved"
            ),
            "naming_confidence": row[5],
            "review_required": row[6],
        }
        for row in rows
    }
