import json

from database import get_database_connection
from services.streetview_service import get_streetview_coverage_collection

MINIMUM_TARGET_KM = 3.0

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
    """Build narrow, study-area-clipped outlines for selected logical corridors."""
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH named_clusters AS (
                    SELECT
                        BTRIM(street_name) AS street_name,
                        UNNEST(ST_ClusterWithin(
                            ST_Transform(geometry, 32643),
                            5
                        )) AS geometry
                    FROM roads
                    WHERE selected_for_analysis
                      AND NULLIF(BTRIM(street_name), '') IS NOT NULL
                    GROUP BY BTRIM(street_name)
                ),
                unnamed_clusters AS (
                    SELECT
                        NULL::text AS street_name,
                        UNNEST(ST_ClusterWithin(
                            ST_Transform(geometry, 32643),
                            5
                        )) AS geometry
                    FROM roads
                    WHERE selected_for_analysis
                      AND NULLIF(BTRIM(street_name), '') IS NULL
                ),
                clusters AS (
                    SELECT * FROM named_clusters
                    UNION ALL
                    SELECT * FROM unnamed_clusters
                ),
                numbered AS (
                    SELECT
                        ROW_NUMBER() OVER (
                            ORDER BY street_name NULLS LAST, ST_XMin(geometry), ST_YMin(geometry)
                        ) AS corridor_id,
                        street_name,
                        geometry
                    FROM clusters
                ),
                official_boundary AS (
                    SELECT ST_Transform(ST_UnaryUnion(ST_Collect(geometry)), 32643)
                        AS geometry
                    FROM study_areas
                    WHERE data_source = 'FARMWISEAI_PROVIDED'
                )
                SELECT
                    corridor_id,
                    street_name,
                    ST_AsGeoJSON(ST_Transform(
                        ST_Multi(ST_CollectionExtract(
                            ST_Intersection(
                                ST_Buffer(numbered.geometry, 7, 'endcap=flat join=round'),
                                official_boundary.geometry
                            ),
                            3
                        )),
                        4326
                    ))
                FROM numbered
                CROSS JOIN official_boundary
                ORDER BY corridor_id
                """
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
                    "corridor_id": f"corridor-{row[0]}",
                    "street_name": row[1],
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
