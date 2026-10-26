import json

from database import get_database_connection
from services.corridor_identity_service import get_corridor_identities
from services.location_resolution_service import ensure_location_resolution_schema
from services.streetview_service import get_streetview_coverage_collection

MINIMUM_TARGET_KM = 3.0
MINIMUM_MEANINGFUL_VERIFIED_CORRIDOR_M = 100.0

ROAD_SELECT = """
    SELECT
        id,
        source_id,
        street_name,
        road_type,
        ST_AsGeoJSON(geometry),
        length_m,
        selected_for_analysis,
        area_character,
        streetview_status,
        analysis_status,
        data_source,
        source_name
    FROM roads
"""


def _road_feature(row: tuple) -> dict:
    return {
        "type": "Feature",
        "id": row[0],
        "geometry": json.loads(row[4]),
        "properties": {
            "id": row[0],
            "source_id": row[1],
            "street_name": row[2],
            "road_type": row[3],
            "length_m": round(float(row[5]), 2),
            "selected_for_analysis": row[6],
            "area_character": row[7],
            "streetview_status": row[8],
            "analysis_status": row[9],
            "data_source": row[10],
            "source_name": row[11],
        },
    }


def get_roads_collection(selected_only: bool = False) -> dict:
    query = ROAD_SELECT
    if selected_only:
        query += " WHERE selected_for_analysis"
    query += " ORDER BY id"

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()

    return {
        "type": "FeatureCollection",
        "features": [_road_feature(row) for row in rows],
    }


def get_logical_corridors_collection() -> dict:
    """Build project corridors from persisted, verified Street View portions."""
    coverage = get_streetview_coverage_collection()
    identities = get_corridor_identities()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH verified_portions AS (
                    SELECT
                        (feature -> 'properties' ->> 'road_id')::integer AS road_id,
                        ST_SetSRID(
                            ST_GeomFromGeoJSON(feature ->> 'geometry'),
                            4326
                        ) AS geometry
                    FROM JSONB_ARRAY_ELEMENTS(%s::jsonb -> 'features') AS feature
                    WHERE feature -> 'properties' ->> 'availability' = 'available'
                ),
                original_corridors AS (
                    SELECT
                        logical_street_number AS corridor_id,
                        CASE WHEN COUNT(DISTINCT NULLIF(BTRIM(street_name), '')) = 1
                            THEN MAX(NULLIF(BTRIM(street_name), ''))
                            ELSE NULL END AS display_name,
                        SUM(ST_Length(geometry::geography)) AS original_length_m,
                        ARRAY_AGG(id ORDER BY id) AS road_ids
                    FROM roads
                    WHERE selected_for_analysis
                      AND logical_street_number IS NOT NULL
                    GROUP BY logical_street_number
                ),
                verified_corridors AS (
                    SELECT
                        road.logical_street_number AS corridor_id,
                        ST_Multi(ST_CollectionExtract(ST_UnaryUnion(
                            ST_Collect(ST_Transform(portion.geometry, 32643))
                        ), 2)) AS verified_geometry
                    FROM verified_portions AS portion
                    JOIN roads AS road ON road.id = portion.road_id
                    WHERE road.selected_for_analysis
                      AND road.logical_street_number IS NOT NULL
                    GROUP BY road.logical_street_number
                ),
                verified_metrics AS (
                    SELECT
                        verified.*,
                        ST_Length(
                            ST_Transform(verified.verified_geometry, 4326)::geography
                        ) AS verified_length_m,
                        (
                            SELECT MAX(ST_Length(
                                ST_Transform(part.geom, 4326)::geography
                            ))
                            FROM ST_Dump(
                                ST_LineMerge(verified.verified_geometry)
                            ) AS part
                        ) AS maximum_continuous_length_m
                    FROM verified_corridors AS verified
                ),
                official_boundary AS (
                    SELECT ST_Transform(ST_UnaryUnion(ST_Collect(geometry)), 32643)
                        AS geometry
                    FROM study_areas
                    WHERE data_source = 'FARMWISEAI_PROVIDED'
                )
                SELECT
                    original.corridor_id,
                    original.display_name,
                    ST_AsGeoJSON(ST_Transform(
                        ST_Multi(ST_CollectionExtract(
                            ST_Intersection(
                                ST_Buffer(
                                    verified.verified_geometry,
                                    7,
                                    'endcap=flat join=round'
                                ),
                                official_boundary.geometry
                            ),
                            3
                        )),
                        4326
                    )),
                    ST_AsGeoJSON(ST_Transform(verified.verified_geometry, 4326)),
                    verified.verified_length_m,
                    original.original_length_m,
                    CASE
                        WHEN verified.verified_length_m >= original.original_length_m - 1
                            THEN 'verified'
                        ELSE 'partial'
                    END,
                    original.road_ids,
                    ST_Y(ST_Transform(
                        ST_PointOnSurface(ST_Buffer(verified.verified_geometry, 7)),
                        4326
                    )),
                    ST_X(ST_Transform(
                        ST_PointOnSurface(ST_Buffer(verified.verified_geometry, 7)),
                        4326
                    )),
                    verified.maximum_continuous_length_m
                FROM verified_metrics AS verified
                JOIN original_corridors AS original
                  ON original.corridor_id = verified.corridor_id
                CROSS JOIN official_boundary
                WHERE NOT ST_IsEmpty(verified.verified_geometry)
                  AND verified.maximum_continuous_length_m >= %s
                ORDER BY original.corridor_id
                """,
                (json.dumps(coverage), MINIMUM_MEANINGFUL_VERIFIED_CORRIDOR_M),
            )
            rows = cursor.fetchall()

    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": row[0],
                "geometry": json.loads(row[2]),
                "properties": {
                    "corridor_id": identities.get(row[0], {}).get(
                        "corridor_id", f"LS-{row[0]:02d}"
                    ),
                    "street_name": row[1],
                    "logical_street_id": f"LS-{row[0]:02d}",
                    "display_name": identities.get(row[0], {}).get(
                        "display_name", row[1] or f"LS-{row[0]:02d}"
                    ),
                    "corridor_type": identities.get(row[0], {}).get(
                        "corridor_type", "neutral"
                    ),
                    "name_source": identities.get(row[0], {}).get(
                        "name_source", "osm" if row[1] else "unresolved"
                    ),
                    "naming_confidence": identities.get(row[0], {}).get(
                        "naming_confidence", 1.0 if row[1] else 0.0
                    ),
                    "review_required": identities.get(row[0], {}).get(
                        "review_required", not bool(row[1])
                    ),
                    "verified_length_m": round(float(row[4]), 2),
                    "total_original_length_m": round(float(row[5]), 2),
                    "coverage_status": row[6],
                    "road_ids": row[7],
                    "verified_coverage_geometry": json.loads(row[3]),
                    "label_position": {
                        "lat": float(row[8]),
                        "lng": float(row[9]),
                    },
                    "maximum_continuous_verified_length_m": round(float(row[10]), 2),
                },
            }
            for row in rows
            if row[2]
        ],
    }


def get_road(road_id: int) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(ROAD_SELECT + " WHERE id = %s", (road_id,))
            row = cursor.fetchone()

    return _road_feature(row) if row else None


def get_analysis_street_summary() -> dict:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE selected_for_analysis),
                    COALESCE(SUM(length_m) FILTER (WHERE selected_for_analysis), 0),
                    COUNT(*),
                    COALESCE(SUM(length_m), 0),
                    COALESCE(SUM(length_m) FILTER (
                        WHERE streetview_status = 'available'
                    ), 0),
                    COALESCE(SUM(length_m) FILTER (
                        WHERE streetview_status = 'unavailable'
                    ), 0),
                    COALESCE(SUM(length_m) FILTER (
                        WHERE streetview_status = 'partial'
                    ), 0),
                    COALESCE(SUM(length_m) FILTER (
                        WHERE streetview_status = 'unchecked'
                    ), 0),
                    COALESCE(SUM(length_m) FILTER (
                        WHERE streetview_status = 'error'
                    ), 0),
                    COUNT(*) FILTER (WHERE streetview_status <> 'unchecked'),
                    COUNT(*) FILTER (WHERE streetview_status = 'unchecked'),
                    COUNT(*) FILTER (
                        WHERE streetview_status IN ('available', 'partial', 'unavailable')
                    ),
                    COUNT(*) FILTER (WHERE streetview_status = 'error'),
                    COUNT(DISTINCT NULLIF(BTRIM(street_name), '')) FILTER (
                        WHERE selected_for_analysis
                    ),
                    COUNT(*) FILTER (
                        WHERE selected_for_analysis
                          AND NULLIF(BTRIM(street_name), '') IS NULL
                    )
                FROM roads
                """
            )
            row = cursor.fetchone()

            cursor.execute(
                """
                SELECT COALESCE(
                    cardinality(
                        ST_ClusterWithin(ST_Transform(geometry, 32643), 5)
                    ),
                    0
                )
                FROM roads
                WHERE selected_for_analysis
                  AND NULLIF(BTRIM(street_name), '') IS NULL
                """
            )
            unnamed_corridors = cursor.fetchone()[0]

    coverage = get_streetview_coverage_collection()
    available_length_m = sum(
        feature["properties"]["length_m"]
        for feature in coverage["features"]
        if feature["properties"]["availability"] == "available"
    )
    unavailable_length_m = sum(
        feature["properties"]["length_m"]
        for feature in coverage["features"]
        if feature["properties"]["availability"] == "unavailable"
    )

    selected_streets = row[0]
    selected_length_m = round(float(row[1]), 2)
    selected_length_km = round(selected_length_m / 1000, 3)
    total_road_length_m = round(float(row[3]), 2)

    def kilometres(value: object) -> float:
        return round(float(value) / 1000, 3)

    def percentage(value: object) -> float:
        if total_road_length_m <= 0:
            return 0.0
        return round(float(value) / total_road_length_m * 100, 1)

    named_corridors = row[13]
    return {
        # Existing fields are retained for current clients.
        "selected_streets": selected_streets,
        "total_length_m": selected_length_m,
        "total_length_km": selected_length_km,
        "minimum_target_km": MINIMUM_TARGET_KM,
        "coverage_target_met": selected_length_km >= MINIMUM_TARGET_KM,
        "selected_length_km": selected_length_km,
        "total_road_count": row[2],
        "total_road_length_km": kilometres(row[3]),
        "streetview_available_length_km": kilometres(available_length_m),
        "streetview_unavailable_length_km": kilometres(unavailable_length_m),
        "streetview_partial_length_km": kilometres(row[6]),
        "streetview_unchecked_length_km": kilometres(row[7]),
        "streetview_error_length_km": kilometres(row[8]),
        "streetview_available_percentage": percentage(available_length_m),
        "streetview_unavailable_percentage": percentage(unavailable_length_m),
        "streetview_partial_percentage": percentage(row[6]),
        "streetview_unchecked_percentage": percentage(row[7]),
        "streetview_error_percentage": percentage(row[8]),
        "checked_road_count": row[9],
        "unchecked_road_count": row[10],
        "verified_road_count": row[11],
        "error_road_count": row[12],
        "selected_named_corridor_count": named_corridors,
        "selected_unnamed_segment_count": row[14],
        "selected_unnamed_corridor_count": unnamed_corridors,
        "selected_logical_corridor_count": named_corridors + unnamed_corridors,
        "coverage_method": (
            "Lengths are calculated from conclusive checkpoint-to-checkpoint "
            "road portions; unfinished or error portions are not colored."
        ),
    }


def update_road_selection(road_id: int, selected: bool) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE roads
                SET selected_for_analysis = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (selected, road_id),
            )
            if cursor.rowcount == 0:
                return None

    return get_road(road_id)


def get_nearby_parcels(road_id: int, distance_m: float) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM roads WHERE id = %s", (road_id,))
            if cursor.fetchone() is None:
                return None

            cursor.execute(
                """
                SELECT
                    parcel.id,
                    parcel.parcel_id,
                    parcel.survey_number,
                    parcel.street_name,
                    parcel.locality,
                    ST_AsGeoJSON(parcel.geometry),
                    parcel.data_source,
                    ST_Distance(parcel.geometry::geography, road.geometry::geography)
                FROM parcels AS parcel
                CROSS JOIN roads AS road
                WHERE road.id = %s
                  AND ST_DWithin(
                      parcel.geometry::geography,
                      road.geometry::geography,
                      %s
                  )
                ORDER BY ST_Distance(
                    parcel.geometry::geography,
                    road.geometry::geography
                )
                """,
                (road_id, distance_m),
            )
            rows = cursor.fetchall()

    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": row[0],
                "geometry": json.loads(row[5]),
                "properties": {
                    "id": row[0],
                    "parcel_id": row[1],
                    "survey_number": row[2],
                    "street_name": row[3],
                    "locality": row[4],
                    "data_source": row[6],
                    "distance_m": round(float(row[7]), 2),
                },
            }
            for row in rows
        ],
        "proximity_m": distance_m,
    }


def get_road_report_labels(road_ids: list[int]) -> list[dict]:
    if not road_ids:
        return []

    ensure_location_resolution_schema()
    identities = get_corridor_identities()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    road.id,
                    COALESCE(
                        NULLIF(BTRIM(road.street_name), ''),
                        corridor_name.street_name,
                        resolved_street.display_name
                    ),
                    locality.locality,
                    road.logical_street_number
                FROM roads AS road
                LEFT JOIN LATERAL (
                    SELECT CASE
                        WHEN COUNT(DISTINCT NULLIF(BTRIM(peer.street_name), '')) = 1
                            THEN MAX(NULLIF(BTRIM(peer.street_name), ''))
                        ELSE NULL
                    END AS street_name
                    FROM roads AS peer
                    WHERE road.logical_street_number IS NOT NULL
                      AND peer.logical_street_number = road.logical_street_number
                      AND NULLIF(BTRIM(peer.street_name), '') IS NOT NULL
                ) AS corridor_name ON TRUE
                LEFT JOIN LATERAL (
                    SELECT street.display_name
                    FROM resolved_street_roads AS membership
                    JOIN resolved_streets AS street
                      ON street.street_id = membership.street_id
                    WHERE membership.road_id = road.id
                      AND street.within_study_area
                      AND (
                          street.cache_expires_at IS NULL
                          OR street.cache_expires_at > NOW()
                      )
                    ORDER BY
                        membership.match_score DESC,
                        street.resolution_confidence DESC,
                        street.display_name
                    LIMIT 1
                ) AS resolved_street ON TRUE
                LEFT JOIN LATERAL (
                    SELECT NULLIF(BTRIM(parcel.locality), '') AS locality
                    FROM parcels AS parcel
                    CROSS JOIN LATERAL (
                        SELECT ST_PointOnSurface(road.geometry) AS location
                    ) AS midpoint
                    WHERE NULLIF(BTRIM(parcel.locality), '') IS NOT NULL
                      AND ST_DWithin(
                          parcel.geometry::geography,
                          midpoint.location::geography,
                          1000
                      )
                    ORDER BY
                        ST_Distance(
                            parcel.geometry::geography,
                            midpoint.location::geography
                        ),
                        parcel.id
                    LIMIT 1
                ) AS locality ON TRUE
                WHERE road.id = ANY(%s)
                ORDER BY road.id
                """,
                (road_ids,),
            )
            rows = cursor.fetchall()

    return [
        {
            "road_id": row[0],
            "street_name": row[1] or (
                identities.get(row[3], {}).get("display_name")
                if identities.get(row[3], {}).get("name_source") in ("osm", "google_geocoding")
                else None
            ),
            "locality": row[2],
        }
        for row in rows
    ]


def get_road_report_solar_counts(
    road_ids: list[int],
    solar_buildings: list[dict],
) -> list[dict]:
    if not road_ids or not solar_buildings:
        return []

    longitudes = [float(building["longitude"]) for building in solar_buildings]
    latitudes = [float(building["latitude"]) for building in solar_buildings]
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH solar_points AS (
                    SELECT
                        point_index,
                        ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography
                            AS location
                    FROM unnest(
                        %s::double precision[],
                        %s::double precision[]
                    ) WITH ORDINALITY AS point(longitude, latitude, point_index)
                ),
                road_assignments AS (
                    SELECT solar_points.point_index, nearest.road_id
                    FROM solar_points
                    CROSS JOIN LATERAL (
                        SELECT road.id AS road_id
                        FROM roads AS road
                        WHERE road.id = ANY(%s)
                          AND ST_DWithin(
                              road.geometry::geography,
                              solar_points.location,
                              50
                          )
                        ORDER BY ST_Distance(
                            road.geometry::geography,
                            solar_points.location
                        ), road.id
                        LIMIT 1
                    ) AS nearest
                )
                SELECT road_id, COUNT(*)
                FROM road_assignments
                GROUP BY road_id
                ORDER BY road_id
                """,
                (longitudes, latitudes, road_ids),
            )
            rows = cursor.fetchall()

    return [
        {"road_id": row[0], "solar_potential_buildings": row[1]}
        for row in rows
    ]
