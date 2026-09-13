import json

import psycopg
from fastapi import APIRouter, HTTPException

from database import get_database_connection

router = APIRouter()


@router.get("/parcels")
def get_parcels():
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        id,
                        parcel_id,
                        survey_number,
                        street_name,
                        locality,
                        ST_AsGeoJSON(geometry),
                        data_source
                    FROM parcels
                    ORDER BY id
                    """
                )
                rows = cursor.fetchall()
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Parcel data is unavailable",
        ) from error

    features = []
    for row in rows:
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(row[5]),
                "properties": {
                    "id": row[0],
                    "parcel_id": row[1],
                    "survey_number": row[2],
                    "street_name": row[3],
                    "locality": row[4],
                    "data_source": row[6],
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
    }
