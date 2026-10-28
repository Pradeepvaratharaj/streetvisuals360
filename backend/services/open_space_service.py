"""Open-space detection from Google Dynamic World land cover (Earth Engine, free, 10 m).

Open space = non-built, non-water land cover inside the official study area, with the
Open Buildings and OSM footprints removed. Only areas of at least MIN_AREA_M2 are kept.
The "likely use" is an inference from land cover class and context, not a surveyed land use.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

import psycopg
from shapely.geometry import mapping

from database import get_database_connection
from services.building_footprint_comparison_service import METRIC_SRID
from services.earth_engine_service import (
    EarthEngineConnectionError,
    _initialize_earth_engine,
    _load_earth_engine_module,
    get_rooftop_analysis_inputs,
)
from services.imagery_authorization_scope_service import load_official_study_area_geometry

MIN_AREA_M2 = 500
DYNAMIC_WORLD_ASSET = "GOOGLE/DYNAMICWORLD/V1"
# Dynamic World label values kept as open space (water=0, built=6 and snow=8 are excluded).
OPEN_SPACE_CLASSES = {
    1: "trees",
    2: "grass",
    3: "flooded_vegetation",
    4: "crops",
    5: "shrub_and_scrub",
    7: "bare",
}
_USE_BY_CLASS = {
    "trees": ("Green space / tree cover",
              "Dynamic World classifies this patch as predominantly trees, so it is most likely a park, "
              "avenue planting, garden or wooded plot."),
    "grass": ("Lawn / open ground",
              "Dynamic World classifies this patch as grass or managed vegetation, so it is most likely a "
              "lawn, playground or open recreational ground."),
    "flooded_vegetation": ("Wet vegetated ground",
                           "Dynamic World classifies this patch as flooded vegetation, so it is most likely "
                           "a seasonally wet or drainage-adjacent plot."),
    "crops": ("Cultivated plot",
              "Dynamic World classifies this patch as cropland-type vegetation, so it is most likely a "
              "cultivated or kitchen-garden plot."),
    "shrub_and_scrub": ("Unmanaged vacant land",
                        "Dynamic World classifies this patch as shrub and scrub, so it is most likely vacant "
                        "land with unmanaged vegetation."),
    "bare": ("Vacant / unpaved ground",
             "Dynamic World classifies this patch as bare ground, so it is most likely a vacant plot, "
             "unpaved yard or construction area."),
}


class OpenSpaceError(RuntimeError):
    pass


def describe_open_space(
    land_cover_class: str, area_m2: float, nearest_building_m: float | None
) -> tuple[str, str]:
    """Return (likely_use, reason). The wording marks this as an inference."""
    if land_cover_class not in _USE_BY_CLASS:
        raise ValueError(f"Unsupported land cover class: {land_cover_class}")
    likely_use, basis = _USE_BY_CLASS[land_cover_class]
    context = f" It covers about {round(area_m2):,} m² after removing building footprints"
    if nearest_building_m is not None:
        context += (
            f" and lies {round(nearest_building_m):,} m from the nearest mapped building."
            if nearest_building_m > 0 else " and adjoins mapped buildings."
        )
    else:
        context += "."
    return likely_use, f"{basis}{context} This is an inference from satellite land cover, not a land-use survey."


def extract_land_cover_vectors(*, ee_module=None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Vectorise open-space land cover over the official boundary (Earth Engine only)."""
    inputs = get_rooftop_analysis_inputs()
    ee = ee_module or _load_earth_engine_module()
    _initialize_earth_engine(ee)
    study_area = ee.Geometry(mapping(load_official_study_area_geometry()))
    collection = (
        ee.ImageCollection(DYNAMIC_WORLD_ASSET)
        .filterBounds(study_area)
        .filterDate(inputs["start_date"], inputs["end_date"])
    )
    image_count = int(collection.size().getInfo())
    if image_count == 0:
        raise EarthEngineConnectionError(
            "no_imagery", "No Dynamic World images exist for the study area and window."
        )
    label = collection.select("label").mode().clip(study_area)
    keep = ee.List(list(OPEN_SPACE_CLASSES))
    open_mask = label.remap(keep, ee.List.repeat(1, len(OPEN_SPACE_CLASSES)), 0)
    vectors = label.updateMask(open_mask).rename("cls").reduceToVectors(
        geometry=study_area,
        scale=10,
        geometryType="polygon",
        eightConnected=False,
        labelProperty="cls",
        reducer=ee.Reducer.countEvery(),
        maxPixels=1_000_000_000,
    )
    features = vectors.getInfo()["features"]
    metadata = {
        "data_source": DYNAMIC_WORLD_ASSET,
        "imagery_window": f"{inputs['start_date']} to {inputs['end_date']}",
        "image_count": image_count,
        "composite": "mode of label band",
        "nominal_pixel_size_m": 10,
    }
    return features, metadata


_SUBTRACT_SQL = """
WITH raw AS (
    SELECT (e->'properties'->>'cls')::int AS cls,
           ST_Transform(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(e->'geometry'), 4326)), %(srid)s) AS g
    FROM jsonb_array_elements(%(features)s::jsonb) AS e
), boundary AS (
    SELECT ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%(boundary)s), 4326), %(srid)s) AS g
), buildings AS (
    SELECT ST_Union(g) AS g FROM (
        SELECT ST_Transform(geom, %(srid)s) AS g FROM open_building_footprints
        UNION ALL
        SELECT ST_Transform(geom, %(srid)s) FROM osm_building_footprint_snapshot
    ) b
), pieces AS (
    SELECT r.cls,
           (ST_Dump(ST_Intersection(
               ST_Difference(r.g, COALESCE(b.g, ST_GeomFromText('POLYGON EMPTY', %(srid)s))), bd.g
           ))).geom AS g,
           b.g AS buildings
    FROM raw r CROSS JOIN boundary bd CROSS JOIN buildings b
)
SELECT cls,
       ST_AsGeoJSON(ST_Transform(g, 4326)) AS geojson,
       ST_Area(g) AS area_m2,
       ST_Y(ST_Transform(ST_PointOnSurface(g), 4326)) AS latitude,
       ST_X(ST_Transform(ST_PointOnSurface(g), 4326)) AS longitude,
       CASE WHEN buildings IS NULL THEN NULL ELSE ST_Distance(g, buildings) END AS nearest_building_m
FROM pieces
WHERE GeometryType(g) = 'POLYGON' AND ST_Area(g) >= %(min_area)s
ORDER BY ST_Area(g) DESC
"""


def detect_open_space(*, ee_module=None, features: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run detection and replace the stored open-space areas. Returns a run summary."""
    if features is None:
        features, metadata = extract_land_cover_vectors(ee_module=ee_module)
    else:
        metadata = {"data_source": DYNAMIC_WORLD_ASSET, "imagery_window": "provided"}
    boundary_json = json.dumps(mapping(load_official_study_area_geometry()), separators=(",", ":"))
    run_id = uuid.uuid4().hex
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(_SUBTRACT_SQL, {
                    "srid": METRIC_SRID,
                    "features": json.dumps(features),
                    "boundary": boundary_json,
                    "min_area": MIN_AREA_M2,
                })
                rows = cursor.fetchall()
                records = []
                for cls, geojson, area, lat, lng, nearest in rows:
                    name = OPEN_SPACE_CLASSES.get(int(cls))
                    if name is None:
                        continue
                    likely_use, reason = describe_open_space(
                        name, float(area), float(nearest) if nearest is not None else None
                    )
                    records.append((
                        run_id, name, round(float(area), 1), lat, lng,
                        round(float(nearest), 1) if nearest is not None else None,
                        likely_use, reason, metadata["data_source"], metadata["imagery_window"], geojson,
                    ))
                cursor.execute("DELETE FROM open_space_areas")
                cursor.executemany(
                    """
                    INSERT INTO open_space_areas
                        (run_id, land_cover_class, area_m2, latitude, longitude, nearest_building_m,
                         likely_use, reason, data_source, imagery_window, geom)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
                    """,
                    records,
                )
            connection.commit()
    except psycopg.Error as error:
        raise OpenSpaceError("Open-space areas could not be stored") from error
    return {"run_id": run_id, "areas": len(records), **metadata}


def list_open_space_areas() -> dict[str, Any]:
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, land_cover_class, area_m2, latitude, longitude, nearest_building_m,
                           likely_use, reason, data_source, imagery_window, ST_AsGeoJSON(geom), created_at
                    FROM open_space_areas ORDER BY area_m2 DESC
                    """
                )
                rows = cursor.fetchall()
    except psycopg.Error as error:
        raise OpenSpaceError("Open-space areas are unavailable") from error
    items = [
        {
            "id": f"OS-{row[0]:04d}",
            "land_cover_class": row[1],
            "area_m2": float(row[2]),
            "latitude": row[3],
            "longitude": row[4],
            "nearest_building_m": float(row[5]) if row[5] is not None else None,
            "likely_use": row[6],
            "reason": row[7],
            "data_source": row[8],
            "imagery_window": row[9],
            "geometry": json.loads(row[10]),
            "detected_at": row[11].isoformat(),
        }
        for row in rows
    ]
    return {
        "items": items,
        "total": len(items),
        "min_area_m2": MIN_AREA_M2,
        "label": "Satellite-derived land cover (Google Dynamic World, 10 m)",
        "limitations": (
            "Open space is non-built land cover outside mapped building footprints. Likely use is inferred "
            "from land cover and is not a land-use survey; parks, parking or plots need human confirmation."
        ),
    }


if __name__ == "__main__":
    from database import open_database_pool

    open_database_pool()
    print(json.dumps(detect_open_space(), indent=2))
