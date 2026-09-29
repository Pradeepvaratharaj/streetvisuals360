import hashlib
import json
import math
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib import error, parse, request

from database import get_database_connection

GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"
GEOCODING_TIMEOUT_SECONDS = 8
RESOLUTION_CACHE_DAYS = 30
RESOLUTION_CACHE_VERSION = "v7-individual-complete-street"
ROAD_MATCH_RADIUS_M = 75.0
CURRENT_STREET_MATCH_RADIUS_M = 12.0
ROAD_CLUSTER_DISTANCE_M = 35.0
INTERACTIVE_ROUTE_MATCH_VERSION = "v2-aligned-bounds"
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "001_pre_ai_street_resolution.sql"
)


class LocationResolutionError(ValueError):
    pass


def normalize_location_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = re.sub(r"[^\w\s\-'/]", " ", normalized, flags=re.UNICODE)
    normalized = re.sub(r"\s+", " ", normalized).strip().casefold()
    if len(normalized) < 2:
        raise LocationResolutionError("Location text is too short")
    if len(normalized) > 160:
        raise LocationResolutionError("Location text is too long")
    return normalized


def _road_alias_key(value: str) -> str:
    normalized = normalize_location_text(value)
    normalized = re.sub(r"^\d+[a-z]?\s+", "", normalized)
    normalized = re.sub(r"\brd\b", "road", normalized)
    normalized = re.sub(r"\bst\b", "street", normalized)
    return re.sub(r"[^a-z0-9]", "", normalized)


def ensure_location_resolution_schema() -> None:
    migration = MIGRATION_PATH.read_text(encoding="utf-8")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(migration)


def _query_key(normalized_query: str) -> str:
    value = f"{RESOLUTION_CACHE_VERSION}|{normalized_query}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _street_id(normalized_name: str, road_ids: list[int]) -> str:
    identity = f"{normalized_name}|{','.join(map(str, sorted(road_ids)))}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    return f"street-{digest}"


def _study_area_bounds() -> dict:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT ST_YMin(extent), ST_XMin(extent),
                       ST_YMax(extent), ST_XMax(extent)
                FROM (
                    SELECT ST_Extent(geometry) AS extent
                    FROM study_areas
                    WHERE data_source = 'FARMWISEAI_PROVIDED'
                ) AS boundary
                """
            )
            row = cursor.fetchone()
    if not row or any(value is None for value in row):
        raise LocationResolutionError("Official study area is unavailable")
    return {
        "south": float(row[0]),
        "west": float(row[1]),
        "north": float(row[2]),
        "east": float(row[3]),
    }


def _study_area_context() -> str:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT townname, state
                FROM study_areas
                WHERE data_source = 'FARMWISEAI_PROVIDED'
                ORDER BY id
                LIMIT 1
                """
            )
            row = cursor.fetchone()
    if not row:
        raise LocationResolutionError("Official study-area context is unavailable")
    return ", ".join(part for part in (*row, "India") if part)


def _point_in_study_area(latitude: float, longitude: float) -> bool:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM study_areas
                    WHERE data_source = 'FARMWISEAI_PROVIDED'
                      AND ST_Covers(
                          geometry,
                          ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                      )
                )
                """,
                (longitude, latitude),
            )
            return bool(cursor.fetchone()[0])


def _geometry_payload(row: tuple) -> dict:
    return {
        "display_name": row[0],
        "normalized_name": normalize_location_text(row[0]),
        "road_ids": list(row[1]),
        "geometry": json.loads(row[2]),
        "bounds": {
            "south": float(row[3]),
            "west": float(row[4]),
            "north": float(row[5]),
            "east": float(row[6]),
        },
        "center": {"lat": float(row[7]), "lng": float(row[8])},
    }


def _local_road_candidates(normalized_query: str) -> list[dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH matched AS (
                    SELECT id, street_name, geometry,
                           ST_ClusterDBSCAN(
                               ST_Transform(geometry, 32643),
                               eps => %s,
                               minpoints => 1
                           ) OVER () AS cluster_id
                    FROM roads
                    WHERE NULLIF(BTRIM(street_name), '') IS NOT NULL
                      AND LOWER(REGEXP_REPLACE(BTRIM(street_name), '\\s+', ' ', 'g')) = %s
                ),
                grouped AS (
                    SELECT MAX(street_name) AS display_name,
                           ARRAY_AGG(id ORDER BY id) AS road_ids,
                           ST_Multi(ST_CollectionExtract(
                               ST_UnaryUnion(ST_Collect(geometry)), 2
                           ))::geometry(MultiLineString, 4326) AS geometry
                    FROM matched
                    GROUP BY cluster_id
                )
                SELECT display_name, road_ids, ST_AsGeoJSON(geometry),
                       ST_YMin(ST_Extent(geometry)), ST_XMin(ST_Extent(geometry)),
                       ST_YMax(ST_Extent(geometry)), ST_XMax(ST_Extent(geometry)),
                       ST_Y(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry)),
                       ST_X(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry))
                FROM grouped
                GROUP BY display_name, road_ids, geometry
                ORDER BY road_ids
                """,
                (ROAD_CLUSTER_DISTANCE_M, normalized_query),
            )
            return [_geometry_payload(row) for row in cursor.fetchall()]


def _road_id_candidates(display_name: str, road_ids: list[int]) -> list[dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH matched AS (
                    SELECT id, geometry
                    FROM roads
                    WHERE id = ANY(%s)
                ),
                grouped AS (
                    SELECT %s::text AS display_name,
                           ARRAY_AGG(id ORDER BY id) AS road_ids,
                           ST_Multi(ST_CollectionExtract(
                               ST_UnaryUnion(ST_Collect(geometry)), 2
                           ))::geometry(MultiLineString, 4326) AS geometry
                    FROM matched
                )
                SELECT display_name, road_ids, ST_AsGeoJSON(geometry),
                       ST_YMin(ST_Extent(geometry)), ST_XMin(ST_Extent(geometry)),
                       ST_YMax(ST_Extent(geometry)), ST_XMax(ST_Extent(geometry)),
                       ST_Y(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry)),
                       ST_X(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry))
                FROM grouped
                GROUP BY display_name, road_ids, geometry
                ORDER BY road_ids
                """,
                (road_ids, display_name),
            )
            return [_geometry_payload(row) for row in cursor.fetchall()]


def _road_id_groups(road_ids: list[int]) -> list[list[int]]:
    if not road_ids:
        return []
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH clustered AS (
                    SELECT id,
                           ST_ClusterDBSCAN(
                               ST_Transform(geometry, 32643),
                               eps => %s,
                               minpoints => 1
                           ) OVER () AS cluster_id
                    FROM roads
                    WHERE id = ANY(%s)
                )
                SELECT ARRAY_AGG(id ORDER BY id)
                FROM clustered
                GROUP BY cluster_id
                ORDER BY MIN(id)
                """,
                (ROAD_CLUSTER_DISTANCE_M, road_ids),
            )
            return [list(row[0]) for row in cursor.fetchall()]


def _local_road_alias_candidates(normalized_query: str) -> list[dict]:
    query_key = _road_alias_key(normalized_query)
    if len(query_key) < 8:
        return []
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT street_name
                FROM roads
                WHERE NULLIF(BTRIM(street_name), '') IS NOT NULL
                ORDER BY street_name
                """
            )
            names = [row[0] for row in cursor.fetchall()]
    matched_names = [
        name for name in names
        if query_key in _road_alias_key(name) or _road_alias_key(name) in query_key
    ]
    candidates = []
    for name in matched_names:
        candidates.extend(_local_road_candidates(normalize_location_text(name)))
    return candidates


def _nearest_road_candidate(
    latitude: float,
    longitude: float,
    preferred_name: str,
) -> dict | None:
    normalized_name = normalize_location_text(preferred_name)
    named_candidates = _local_road_candidates(normalized_name)
    if named_candidates:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                scored = []
                for candidate in named_candidates:
                    cursor.execute(
                        """
                        SELECT ST_Distance(
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                            ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)::geography
                        )
                        """,
                        (longitude, latitude, json.dumps(candidate["geometry"])),
                    )
                    scored.append((float(cursor.fetchone()[0]), candidate))
        distance_m, candidate = min(scored, key=lambda item: item[0])
        if distance_m > ROAD_MATCH_RADIUS_M:
            return None
        return {**candidate, "distance_m": distance_m}

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH point AS (
                    SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS geometry
                ),
                nearest AS (
                    SELECT road.id, road.street_name, road.geometry,
                           ST_Distance(road.geometry::geography, point.geometry::geography)
                               AS distance_m
                    FROM roads AS road
                    CROSS JOIN point
                    WHERE ST_DWithin(
                        road.geometry::geography,
                        point.geometry::geography,
                        %s
                    )
                    ORDER BY road.geometry <-> point.geometry, road.id
                    LIMIT 1
                )
                SELECT COALESCE(street_name, %s), ARRAY[id], ST_AsGeoJSON(geometry),
                       ST_YMin(ST_Extent(geometry)), ST_XMin(ST_Extent(geometry)),
                       ST_YMax(ST_Extent(geometry)), ST_XMax(ST_Extent(geometry)),
                       ST_Y(ST_LineInterpolatePoint(ST_GeometryN(geometry, 1), 0.5)),
                       ST_X(ST_LineInterpolatePoint(ST_GeometryN(geometry, 1), 0.5)),
                       distance_m
                FROM nearest
                GROUP BY id, street_name, geometry, distance_m
                """,
                (longitude, latitude, ROAD_MATCH_RADIUS_M, preferred_name),
            )
            row = cursor.fetchone()
    if not row:
        return None
    return {**_geometry_payload(row[:9]), "distance_m": float(row[9])}


def _api_key() -> str:
    key = (
        os.getenv("GOOGLE_GEOCODING_API_KEY", "").strip()
        or os.getenv("GOOGLE_STREETVIEW_API_KEY", "").strip()
    )
    if not key:
        raise LocationResolutionError("Google Geocoding API is not configured")
    return key


def _google_candidates(location_text: str) -> list[dict]:
    bounds = _study_area_bounds()
    context = _study_area_context()
    contextual_address = (
        location_text
        if context.split(",", 1)[0].casefold() in location_text.casefold()
        else f"{location_text}, {context}"
    )
    query = parse.urlencode(
        {
            "address": contextual_address,
            "bounds": (
                f"{bounds['south']},{bounds['west']}|"
                f"{bounds['north']},{bounds['east']}"
            ),
            "region": "in",
            "components": "country:IN",
            "key": _api_key(),
        }
    )
    try:
        with request.urlopen(
            f"{GEOCODING_URL}?{query}", timeout=GEOCODING_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Google Geocoding network request failed") from exc
    status = payload.get("status")
    if status == "ZERO_RESULTS":
        return []
    if status != "OK":
        raise RuntimeError(f"Google Geocoding returned {status or 'UNKNOWN_ERROR'}")
    candidates = []
    for result in payload.get("results", []):
        location = result.get("geometry", {}).get("location", {})
        latitude = location.get("lat")
        longitude = location.get("lng")
        if not isinstance(latitude, (int, float)) or not isinstance(
            longitude, (int, float)
        ):
            continue
        route = next(
            (
                component.get("long_name")
                for component in result.get("address_components", [])
                if "route" in component.get("types", [])
            ),
            None,
        )
        candidates.append(
            {
                "display_name": route or result.get("formatted_address") or location_text,
                "latitude": float(latitude),
                "longitude": float(longitude),
                "place_id": result.get("place_id"),
                "provider_types": result.get("types", []),
                "provider_bounds": result.get("geometry", {}).get("bounds")
                or result.get("geometry", {}).get("viewport"),
            }
        )
    return candidates


def _persist_resolved(candidate: dict, source: str, metadata: dict) -> dict:
    road_ids = sorted(set(int(value) for value in candidate["road_ids"]))
    normalized_name = normalize_location_text(candidate["display_name"])
    street_id = _street_id(normalized_name, road_ids)
    expires_at = datetime.now(timezone.utc) + timedelta(days=RESOLUTION_CACHE_DAYS)
    point = metadata.get("point") or candidate["center"]
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO resolved_streets (
                    street_id, display_name, normalized_name, entity_type,
                    resolution_source, provider_place_id, resolved_point,
                    provider_bounds, within_study_area, resolution_confidence,
                    metadata, cache_expires_at, updated_at
                ) VALUES (
                    %s, %s, %s, 'street', %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                    %s::jsonb, TRUE, %s, %s::jsonb, %s, NOW()
                )
                ON CONFLICT (street_id) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    normalized_name = EXCLUDED.normalized_name,
                    resolution_source = EXCLUDED.resolution_source,
                    provider_place_id = EXCLUDED.provider_place_id,
                    resolved_point = EXCLUDED.resolved_point,
                    provider_bounds = EXCLUDED.provider_bounds,
                    resolution_confidence = EXCLUDED.resolution_confidence,
                    metadata = EXCLUDED.metadata,
                    cache_expires_at = EXCLUDED.cache_expires_at,
                    updated_at = NOW()
                """,
                (
                    street_id,
                    candidate["display_name"],
                    normalized_name,
                    source,
                    metadata.get("place_id"),
                    point["lng"],
                    point["lat"],
                    json.dumps(metadata.get("provider_bounds")),
                    metadata.get("confidence", 1.0 if source == "osm" else 0.8),
                    json.dumps(metadata),
                    expires_at,
                ),
            )
            cursor.execute(
                "DELETE FROM resolved_street_roads WHERE street_id = %s",
                (street_id,),
            )
            cursor.executemany(
                """
                INSERT INTO resolved_street_roads (
                    street_id, road_id, match_method, match_score, review_required
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (
                        street_id,
                        road_id,
                        metadata.get("match_method", "osm_name"),
                        metadata.get("confidence", 1.0 if source == "osm" else 0.8),
                        metadata.get("review_required", False),
                    )
                    for road_id in road_ids
                ],
            )
    return get_resolved_street(street_id)


def get_resolved_street(street_id: str) -> dict | None:
    ensure_location_resolution_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH street_roads AS (
                    SELECT street.street_id, street.display_name,
                           street.normalized_name, street.entity_type,
                           street.resolution_source, street.provider_place_id,
                           street.resolution_confidence, street.metadata,
                           ARRAY_AGG(road.id ORDER BY road.id) AS road_ids,
                           ST_Multi(ST_CollectionExtract(
                               ST_UnaryUnion(ST_Collect(road.geometry)), 2
                           ))::geometry(MultiLineString, 4326) AS geometry
                    FROM resolved_streets AS street
                    JOIN resolved_street_roads AS membership
                      ON membership.street_id = street.street_id
                    JOIN roads AS road ON road.id = membership.road_id
                    WHERE street.street_id = %s
                    GROUP BY street.street_id
                )
                SELECT street_id, display_name, normalized_name, entity_type,
                       resolution_source, provider_place_id,
                       resolution_confidence, metadata, road_ids,
                       ST_AsGeoJSON(geometry),
                       ST_YMin(ST_Extent(geometry)), ST_XMin(ST_Extent(geometry)),
                       ST_YMax(ST_Extent(geometry)), ST_XMax(ST_Extent(geometry)),
                       ST_Y(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry)),
                       ST_X(ST_PointOnSurface(ST_Buffer(geometry::geography, 1)::geometry))
                FROM street_roads
                GROUP BY street_id, display_name, normalized_name, entity_type,
                         resolution_source, provider_place_id,
                         resolution_confidence, metadata, road_ids, geometry
                """,
                (street_id,),
            )
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "street_id": row[0],
        "display_name": row[1],
        "normalized_name": row[2],
        "entity_type": row[3],
        "source": row[4],
        "provider_place_id": row[5],
        "resolution_confidence": float(row[6]),
        "metadata": row[7],
        "road_ids": list(row[8]),
        "geometry": json.loads(row[9]),
        "bounds": {
            "south": float(row[10]), "west": float(row[11]),
            "north": float(row[12]), "east": float(row[13]),
        },
        "center": {"lat": float(row[14]), "lng": float(row[15])},
        "within_study_area": True,
    }


def list_resolved_streets() -> list[dict]:
    ensure_location_resolution_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT street_id FROM resolved_streets ORDER BY display_name")
            ids = [row[0] for row in cursor.fetchall()]
    return [street for street_id in ids if (street := get_resolved_street(street_id))]


def _persisted_street_candidates(normalized_query: str) -> list[dict]:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT street_id
                FROM resolved_streets
                WHERE normalized_name = %s
                  AND within_study_area = TRUE
                  AND cache_expires_at > NOW()
                ORDER BY updated_at DESC
                """,
                (normalized_query,),
            )
            street_ids = [row[0] for row in cursor.fetchall()]
    return [
        street for street_id in street_ids
        if (street := get_resolved_street(street_id))
    ]


def _persisted_alias_names(normalized_query: str) -> list[str]:
    query_key = _road_alias_key(normalized_query)
    if len(query_key) < 4:
        return []
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT normalized_name
                FROM resolved_streets
                WHERE within_study_area = TRUE
                  AND cache_expires_at > NOW()
                ORDER BY normalized_name
                """
            )
            names = [row[0] for row in cursor.fetchall()]
    return [name for name in names if _road_alias_key(name) == query_key]


def _complete_persisted_street(
    normalized_query: str,
    seed_street: dict | None = None,
) -> dict | None:
    """Return the canonical street containing every persisted matching road.

    Google can resolve different points on one logical street to different OSM
    rows. Older cache entries therefore sometimes retain only one of those
    rows. Consolidating the persisted matches here keeps query-based and
    current-location analysis on the same complete road-id set.
    """
    persisted_by_id = {}
    for name in dict.fromkeys([
        normalized_query,
        *_persisted_alias_names(normalized_query),
    ]):
        for street in _persisted_street_candidates(name):
            persisted_by_id[street["street_id"]] = street
    persisted = list(persisted_by_id.values())
    candidates = ([seed_street] if seed_street else []) + persisted
    if not candidates:
        return None

    validated_routes = [
        street
        for street in candidates
        if (street.get("metadata") or {}).get("query_match")
        == "interactive_street_view_route"
        and (street.get("metadata") or {}).get("route_match_version")
        == INTERACTIVE_ROUTE_MATCH_VERSION
    ]
    if seed_street:
        seed_ids = set(seed_street["road_ids"])
        matching_routes = [
            street
            for street in validated_routes
            if seed_ids.intersection(street["road_ids"])
        ]
        if matching_routes:
            return max(matching_routes, key=lambda street: len(street["road_ids"]))
        if validated_routes:
            validated_ids = {
                road_id
                for street in validated_routes
                for road_id in street["road_ids"]
            }
            candidates = [
                street
                for street in candidates
                if street is seed_street
                or not validated_ids.intersection(street["road_ids"])
            ]
    elif validated_routes:
        return max(validated_routes, key=lambda street: len(street["road_ids"]))

    all_road_ids = sorted({
        road_id
        for street in candidates
        for road_id in street["road_ids"]
    })
    groups = _road_id_groups(all_road_ids)
    road_ids = all_road_ids
    if len(groups) > 1:
        seed_ids = set(seed_street["road_ids"]) if seed_street else set()
        matching_groups = [group for group in groups if seed_ids.intersection(group)]
        if len(matching_groups) == 1:
            road_ids = matching_groups[0]
        elif not seed_street:
            route_ids = {
                road_id
                for street in candidates
                if "route" in (street.get("metadata") or {}).get("provider_types", [])
                for road_id in street["road_ids"]
            }
            route_groups = [group for group in groups if route_ids.intersection(group)]
            if len(route_groups) != 1:
                return None
            road_ids = route_groups[0]
        else:
            return seed_street

    complete = next(
        (
            street for street in candidates
            if sorted(street["road_ids"]) == road_ids
        ),
        None,
    )
    if complete:
        return complete

    display_name = (
        seed_street["display_name"] if seed_street
        else candidates[0]["display_name"]
    )
    combined = _road_id_candidates(display_name, road_ids)
    if not combined:
        return seed_street or candidates[0]

    source = (
        "osm"
        if all(street["source"] == "osm" for street in candidates)
        else "google_geocoding"
    )
    return _persist_resolved(
        combined[0],
        source,
        {
            "confidence": min(
                street["resolution_confidence"] for street in candidates
            ),
            "match_method": "osm_name" if source == "osm" else "geocoded_route",
            "review_required": False,
        },
    )


def get_complete_resolved_street(street_id: str) -> dict | None:
    """Expand an existing street ID to its complete persisted street identity."""
    street = get_resolved_street(street_id)
    if not street:
        return None
    if (
        (street.get("metadata") or {}).get("query_match")
        == "interactive_street_view_route"
        and (street.get("metadata") or {}).get("route_match_version")
        == INTERACTIVE_ROUTE_MATCH_VERSION
    ):
        return street
    return _complete_persisted_street(street["normalized_name"], street)


def _cache_result(
    location_text: str,
    normalized_query: str,
    status: str,
    street_id: str | None,
    candidates: list[dict],
    error_code: str | None = None,
) -> None:
    expires_at = datetime.now(timezone.utc) + timedelta(days=RESOLUTION_CACHE_DAYS)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO location_resolution_cache (
                    query_key, original_query, normalized_query, status,
                    street_id, candidates, error_code, cache_expires_at, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, NOW())
                ON CONFLICT (query_key) DO UPDATE SET
                    original_query = EXCLUDED.original_query,
                    normalized_query = EXCLUDED.normalized_query,
                    status = EXCLUDED.status,
                    street_id = EXCLUDED.street_id,
                    candidates = EXCLUDED.candidates,
                    error_code = EXCLUDED.error_code,
                    cache_expires_at = EXCLUDED.cache_expires_at,
                    updated_at = NOW()
                """,
                (
                    _query_key(normalized_query), location_text, normalized_query,
                    status, street_id, json.dumps(candidates), error_code, expires_at,
                ),
            )


def _cached_result(normalized_query: str) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT status, street_id, candidates, error_code
                FROM location_resolution_cache
                WHERE query_key = %s AND cache_expires_at > NOW()
                """,
                (_query_key(normalized_query),),
            )
            row = cursor.fetchone()
    if not row:
        return None
    street = get_resolved_street(row[1]) if row[1] else None
    return {
        "status": row[0], "query": normalized_query, "cached": True,
        "google_requests": 0, "street": street,
        "candidates": row[2], "error_code": row[3],
    }


def _anchored_street(
    location_text: str,
    normalized_query: str,
    road_id: int,
) -> dict | None:
    alias_names = _persisted_alias_names(normalized_query)
    persisted_names = [normalized_query, *alias_names]
    persisted = [
        street
        for name in dict.fromkeys(persisted_names)
        for street in _persisted_street_candidates(name)
    ]
    matching_seeds = [
        street for street in persisted if road_id in street["road_ids"]
    ]
    route_seed = next(
        (
            street for street in matching_seeds
            if (street.get("metadata") or {}).get("query_match")
            == "interactive_street_view_route"
            and (street.get("metadata") or {}).get("route_match_version")
            == INTERACTIVE_ROUTE_MATCH_VERSION
        ),
        None,
    )
    if route_seed:
        return route_seed
    legacy_route_seed = any(
        (street.get("metadata") or {}).get("query_match")
        == "interactive_street_view_route"
        for street in matching_seeds
    )
    seed = (
        min(matching_seeds, key=lambda street: len(street["road_ids"]))
        if matching_seeds and not legacy_route_seed
        else None
    )
    if seed:
        return _complete_persisted_street(seed["normalized_name"], seed)

    local = _local_road_candidates(normalized_query)
    if not local:
        local = _local_road_alias_candidates(normalized_query)
    candidate = next(
        (item for item in local if road_id in item["road_ids"]),
        None,
    )
    if candidate:
        return _persist_resolved(
            candidate,
            "osm",
            {
                "confidence": 1.0,
                "match_method": "osm_name",
                "query_match": "interactive_street_view_name",
                "review_required": False,
            },
        )

    expanded = _route_bounds_candidate(
        location_text,
        normalized_query,
        road_id,
        persisted,
    )
    if expanded:
        return _persist_resolved(
            expanded,
            "google_geocoding",
            {
                "confidence": 0.9,
                "match_method": "geocoded_route",
                "query_match": "interactive_street_view_route",
                "route_match_version": INTERACTIVE_ROUTE_MATCH_VERSION,
                "review_required": False,
            },
        )

    road = _road_id_candidates(location_text, [road_id])
    if not road:
        return None
    seed = _persist_resolved(
        road[0],
        "google_geocoding",
        {
            "confidence": 0.9,
            "match_method": "geocoded_route",
            "query_match": "interactive_street_view_name",
            "review_required": False,
        },
    )
    return _complete_persisted_street(seed["normalized_name"], seed)


def _route_bounds_candidate(
    display_name: str,
    normalized_query: str,
    anchor_road_id: int,
    persisted: list[dict],
) -> dict | None:
    route_streets = [
        street
        for street in persisted
        if "route" in (street.get("metadata") or {}).get("provider_types", [])
        and (street.get("metadata") or {}).get("provider_bounds")
    ]
    if not route_streets:
        return None

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ST_YMin(ST_Extent(geometry)), ST_XMin(ST_Extent(geometry)), "
                "ST_YMax(ST_Extent(geometry)), ST_XMax(ST_Extent(geometry)) "
                "FROM roads WHERE id = %s",
                (anchor_road_id,),
            )
            anchor_bounds = cursor.fetchone()
    if not anchor_bounds or any(value is None for value in anchor_bounds):
        return None
    anchor_center = {
        "lat": (float(anchor_bounds[0]) + float(anchor_bounds[2])) / 2,
        "lng": (float(anchor_bounds[1]) + float(anchor_bounds[3])) / 2,
    }

    def bounds_distance(street: dict) -> float:
        bounds = street["metadata"]["provider_bounds"]
        northeast = bounds["northeast"]
        southwest = bounds["southwest"]
        lat = min(max(anchor_center["lat"], southwest["lat"]), northeast["lat"])
        lng = min(max(anchor_center["lng"], southwest["lng"]), northeast["lng"])
        return (anchor_center["lat"] - lat) ** 2 + (anchor_center["lng"] - lng) ** 2

    route = min(route_streets, key=bounds_distance)
    bounds = route["metadata"]["provider_bounds"]
    northeast = bounds.get("northeast") or {}
    southwest = bounds.get("southwest") or {}
    try:
        north, east = float(northeast["lat"]), float(northeast["lng"])
        south, west = float(southwest["lat"]), float(southwest["lng"])
    except (KeyError, TypeError, ValueError):
        return None

    mean_latitude = (north + south) / 2
    height_m = abs(north - south) * 111320
    width_m = abs(east - west) * 111320 * math.cos(math.radians(mean_latitude))
    if min(height_m, width_m) <= 0 or max(height_m, width_m) / min(height_m, width_m) < 1.8:
        return None
    axis_bearing = 0.0 if height_m > width_m else 90.0

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH route_bounds AS (
                    SELECT ST_MakeEnvelope(%s, %s, %s, %s, 4326) AS geometry
                ), candidates AS (
                    SELECT road.id, road.geometry,
                           DEGREES(ST_Azimuth(
                               ST_StartPoint(ST_GeometryN(road.geometry, 1)),
                               ST_EndPoint(ST_GeometryN(road.geometry, 1))
                           )) AS bearing,
                           ST_Length(
                               ST_Intersection(road.geometry, bounds.geometry)::geography
                           ) / NULLIF(ST_Length(road.geometry::geography), 0)
                               AS inside_fraction
                    FROM roads AS road
                    CROSS JOIN route_bounds AS bounds
                    WHERE ST_Intersects(road.geometry, bounds.geometry)
                )
                SELECT id, bearing, inside_fraction
                FROM candidates
                """,
                (west, south, east, north),
            )
            rows = cursor.fetchall()

    eligible = set(route["road_ids"])
    for road_id, bearing, inside_fraction in rows:
        if bearing is None or inside_fraction is None or float(inside_fraction) < 0.5:
            continue
        difference = abs((float(bearing) - axis_bearing + 90) % 180 - 90)
        if difference <= 35:
            eligible.add(int(road_id))
    if anchor_road_id not in eligible:
        return None

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT first.id, second.id
                FROM roads AS first
                JOIN roads AS second ON first.id < second.id
                WHERE first.id = ANY(%s)
                  AND second.id = ANY(%s)
                  AND ST_DWithin(
                      first.geometry::geography,
                      second.geometry::geography,
                      3
                  )
                """,
                (list(eligible), list(eligible)),
            )
            edges = cursor.fetchall()

    adjacency = {road_id: set() for road_id in eligible}
    for first, second in edges:
        adjacency[int(first)].add(int(second))
        adjacency[int(second)].add(int(first))
    connected = {anchor_road_id}
    pending = [anchor_road_id]
    while pending:
        current = pending.pop()
        for neighbor in adjacency.get(current, ()):
            if neighbor not in connected:
                connected.add(neighbor)
                pending.append(neighbor)
    if not connected.intersection(route["road_ids"]):
        return None
    candidates = _road_id_candidates(display_name, sorted(connected))
    return candidates[0] if candidates else None


def _road_id_at_location(
    normalized_query: str,
    latitude: float,
    longitude: float,
    fallback_road_id: int | None,
) -> int | None:
    alias_names = _persisted_alias_names(normalized_query)
    candidate_names = [normalized_query, *alias_names]
    candidate_ids = {
        road_id
        for name in dict.fromkeys(candidate_names)
        for street in _persisted_street_candidates(name)
        for road_id in street["road_ids"]
    }
    local = _local_road_candidates(normalized_query)
    if not local:
        local = _local_road_alias_candidates(normalized_query)
    candidate_ids.update(
        road_id for candidate in local for road_id in candidate["road_ids"]
    )

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            if candidate_ids:
                cursor.execute(
                    """
                    SELECT id
                    FROM roads
                    WHERE id = ANY(%s)
                      AND ST_DWithin(
                          geometry::geography,
                          ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                          %s
                      )
                    ORDER BY geometry <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326), id
                    LIMIT 1
                    """,
                    (
                        list(candidate_ids),
                        longitude,
                        latitude,
                        CURRENT_STREET_MATCH_RADIUS_M,
                        longitude,
                        latitude,
                    ),
                )
                row = cursor.fetchone()
                if row:
                    return int(row[0])
            cursor.execute(
                """
                SELECT id
                FROM roads
                WHERE ST_DWithin(
                    geometry::geography,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    %s
                )
                ORDER BY geometry <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326), id
                LIMIT 1
                """,
                (
                    longitude,
                    latitude,
                    ROAD_MATCH_RADIUS_M,
                    longitude,
                    latitude,
                ),
            )
            row = cursor.fetchone()
            if row:
                return int(row[0])
            if fallback_road_id is not None:
                cursor.execute(
                    "SELECT id FROM roads WHERE id = %s",
                    (fallback_road_id,),
                )
                row = cursor.fetchone()
                if row:
                    return int(row[0])
            return None


def resolve_location(
    location_text: str,
    allow_google: bool = True,
    preferred_road_id: int | None = None,
    preferred_latitude: float | None = None,
    preferred_longitude: float | None = None,
) -> dict:
    ensure_location_resolution_schema()
    normalized_query = normalize_location_text(location_text)
    if preferred_latitude is not None and preferred_longitude is not None:
        preferred_road_id = _road_id_at_location(
            normalized_query,
            preferred_latitude,
            preferred_longitude,
            preferred_road_id,
        )
    if preferred_road_id is not None:
        street = _anchored_street(
            location_text,
            normalized_query,
            preferred_road_id,
        )
        if street:
            return {
                "status": "resolved", "query": location_text, "cached": True,
                "google_requests": 0, "street": street, "candidates": [],
                "error_code": None,
            }
        return {
            "status": "no_road_match", "query": location_text, "cached": False,
            "google_requests": 0, "street": None, "candidates": [],
            "error_code": "CLICKED_ROAD_NOT_FOUND",
        }

    cached = _cached_result(normalized_query)
    if cached:
        if cached["status"] == "resolved" and cached.get("street"):
            complete = _complete_persisted_street(
                normalized_query,
                cached["street"],
            )
            if complete and complete["street_id"] != cached["street"]["street_id"]:
                _cache_result(
                    location_text,
                    normalized_query,
                    "resolved",
                    complete["street_id"],
                    [],
                )
                cached["street"] = complete
        return cached

    local = _local_road_candidates(normalized_query)
    alias_match = False
    if not local:
        local = _local_road_alias_candidates(normalized_query)
        alias_match = bool(local)
    if len(local) == 1:
        street = _persist_resolved(
            local[0], "osm",
            {
                "confidence": 0.9 if alias_match else 1.0,
                "match_method": "osm_name",
                "query_match": "address_alias" if alias_match else "exact_name",
                "review_required": False,
            },
        )
        _cache_result(location_text, normalized_query, "resolved", street["street_id"], [])
        return {
            "status": "resolved", "query": location_text, "cached": False,
            "google_requests": 0, "street": street, "candidates": [],
            "error_code": None,
        }
    if len(local) > 1:
        candidates = [
            {
                "display_name": item["display_name"], "road_ids": item["road_ids"],
                "bounds": item["bounds"], "center": item["center"], "source": "osm",
            }
            for item in local
        ]
        _cache_result(location_text, normalized_query, "ambiguous", None, candidates)
        return {
            "status": "ambiguous", "query": location_text, "cached": False,
            "google_requests": 0, "street": None, "candidates": candidates,
            "error_code": "MULTIPLE_OSM_MATCHES",
        }

    street = _complete_persisted_street(normalized_query)
    if street:
        _cache_result(
            location_text, normalized_query, "resolved", street["street_id"], []
        )
        return {
            "status": "resolved", "query": location_text, "cached": True,
            "google_requests": 0, "street": street, "candidates": [],
            "error_code": None,
        }
    persisted_aliases = _persisted_alias_names(normalized_query)
    if len(persisted_aliases) == 1:
        street = _complete_persisted_street(persisted_aliases[0])
        if street:
            _cache_result(
                location_text, normalized_query, "resolved", street["street_id"], []
            )
            return {
                "status": "resolved", "query": location_text, "cached": True,
                "google_requests": 0, "street": street, "candidates": [],
                "error_code": None,
            }
    if not allow_google:
        return {
            "status": "unresolved", "query": location_text, "cached": False,
            "google_requests": 0, "street": None, "candidates": [],
            "error_code": "GOOGLE_LOOKUP_REQUIRED",
        }

    try:
        google = _google_candidates(location_text)
    except (LocationResolutionError, RuntimeError) as exc:
        return {
            "status": "api_error", "query": location_text, "cached": False,
            "google_requests": 1, "street": None, "candidates": [],
            "error_code": str(exc),
        }
    if not google:
        _cache_result(location_text, normalized_query, "unresolved", None, [])
        return {
            "status": "unresolved", "query": location_text, "cached": False,
            "google_requests": 1, "street": None, "candidates": [],
            "error_code": "ZERO_RESULTS",
        }

    outside = 0
    resolved = []
    for candidate in google:
        if not _point_in_study_area(candidate["latitude"], candidate["longitude"]):
            outside += 1
            continue
        road = _nearest_road_candidate(
            candidate["latitude"], candidate["longitude"], candidate["display_name"]
        )
        if not road:
            continue
        metadata = {
            "place_id": candidate["place_id"],
            "provider_bounds": candidate["provider_bounds"],
            "provider_types": candidate["provider_types"],
            "point": {"lat": candidate["latitude"], "lng": candidate["longitude"]},
            "confidence": 0.85 if road["normalized_name"] == normalize_location_text(candidate["display_name"]) else 0.65,
            "match_method": "geocoded_route" if road["normalized_name"] == normalize_location_text(candidate["display_name"]) else "spatial_nearest",
            "review_required": road["normalized_name"] != normalize_location_text(candidate["display_name"]),
        }
        resolved.append(_persist_resolved(road, "google_geocoding", metadata))

    unique = {street["street_id"]: street for street in resolved}
    if len(unique) == 1:
        street = next(iter(unique.values()))
        _cache_result(location_text, normalized_query, "resolved", street["street_id"], [])
        return {
            "status": "resolved", "query": location_text, "cached": False,
            "google_requests": 1, "street": street, "candidates": [],
            "error_code": None,
        }
    if len(unique) > 1:
        candidates = [
            {
                "street_id": street["street_id"],
                "display_name": street["display_name"],
                "road_ids": street["road_ids"],
                "bounds": street["bounds"],
                "center": street["center"],
                "source": street["source"],
            }
            for street in unique.values()
        ]
        _cache_result(location_text, normalized_query, "ambiguous", None, candidates)
        return {
            "status": "ambiguous", "query": location_text, "cached": False,
            "google_requests": 1, "street": None, "candidates": candidates,
            "error_code": "MULTIPLE_IN_BOUNDARY_MATCHES",
        }
    status = "outside_study_area" if outside else "no_road_match"
    error_code = "OUTSIDE_STUDY_AREA" if outside else "NO_OSM_ROAD_MATCH"
    _cache_result(location_text, normalized_query, status, None, [], error_code)
    return {
        "status": status, "query": location_text, "cached": False,
        "google_requests": 1, "street": None, "candidates": [],
        "error_code": error_code,
    }
