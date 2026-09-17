import json

from database import get_database_connection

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
                    COALESCE(SUM(length_m) FILTER (WHERE selected_for_analysis), 0)
                FROM roads
                """
            )
            selected_streets, total_length_m = cursor.fetchone()

    total_length_m = round(float(total_length_m), 2)
    total_length_km = round(total_length_m / 1000, 3)
    return {
        "selected_streets": selected_streets,
        "total_length_m": total_length_m,
        "total_length_km": total_length_km,
        "minimum_target_km": MINIMUM_TARGET_KM,
        "coverage_target_met": total_length_km >= MINIMUM_TARGET_KM,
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
