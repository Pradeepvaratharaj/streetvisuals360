"""Open-space detection from Google Dynamic World land cover (Earth Engine, free, 10 m).

Open space = land classified as non-built and non-water in at least one Dynamic World
observation inside the official study area, with Open Buildings and OSM footprints removed.
A conservative geometry fallback also finds major spaces missed by the 10 m land-cover
pixels. Fallbacks must be clear of both building sources and mapped roads. The "likely
use" is an inference from available evidence, not a surveyed land use.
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

MIN_AREA_M2 = 1_000
FALLBACK_MIN_AREA_M2 = 1_000
BUILDING_CLEARANCE_M = 15
ROAD_CLEARANCE_M = 8
RAILWAY_CLEARANCE_M = 15
MIN_DIRECTION_CLEARANCE_M = 5
MIN_DIRECTION_GAP_M = 10
MIN_OPEN_OBSERVATIONS = 1
DYNAMIC_WORLD_ASSET = "GOOGLE/DYNAMICWORLD/V1"
CLEARANCE_DATA_SOURCE = "MAPPED_BUILDING_ROAD_AND_RAILWAY_CLEARANCE"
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
    "unclassified_open": (
        "Potential major open space",
        "This major gap is not reliably classified as open by Dynamic World, but it remains after "
        f"excluding Open Buildings and OSM building polygons with a {BUILDING_CLEARANCE_M} m "
        "clearance and excluding mapped road and railway corridors.",
    ),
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
    context = (
        f" It covers about {round(area_m2):,} m² after removing building footprints "
        "and mapped transport corridors"
    )
    if nearest_building_m is not None:
        context += (
            f" and lies {round(nearest_building_m):,} m from the nearest mapped building."
            if nearest_building_m > 0 else " and adjoins mapped buildings."
        )
    else:
        context += "."
    evidence = (
        "mapped clearance evidence"
        if land_cover_class == "unclassified_open"
        else "satellite land cover"
    )
    return likely_use, f"{basis}{context} This is an inference from {evidence}, not a land-use survey."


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
    keep = ee.List(list(OPEN_SPACE_CLASSES))
    open_votes = collection.map(
        lambda image: image.select("label").remap(
            keep, ee.List.repeat(1, len(OPEN_SPACE_CLASSES)), 0
        ).rename("open")
    )
    open_labels = collection.map(
        lambda image: image.select("label").updateMask(
            image.select("label").remap(
                keep, ee.List.repeat(1, len(OPEN_SPACE_CLASSES)), 0
            )
        ).rename("cls")
    )
    open_mask = open_votes.sum().clip(study_area).gte(MIN_OPEN_OBSERVATIONS)
    open_class = open_labels.mode().clip(study_area)
    # Vectorising the class label directly splits one physical open area whenever
    # neighbouring pixels have different non-built classes (for example trees next
    # to grass). Those fragments can then fall below MIN_AREA_M2 and disappear from
    # the map. Vectorise the binary open-space mask instead and use the modal source
    # label as the area's representative class.
    vector_image = (
        open_mask.selfMask().rename("open")
        .addBands(open_class)
    )
    vectors = vector_image.reduceToVectors(
        geometry=study_area,
        scale=10,
        geometryType="polygon",
        eightConnected=True,
        labelProperty="open",
        reducer=ee.Reducer.mode(),
        maxPixels=1_000_000_000,
    )
    features = vectors.getInfo()["features"]
    metadata = {
        "data_source": DYNAMIC_WORLD_ASSET,
        "imagery_window": f"{inputs['start_date']} to {inputs['end_date']}",
        "image_count": image_count,
        "composite": "large area classified as open in at least one observation",
        "nominal_pixel_size_m": 10,
        "minimum_open_observations": MIN_OPEN_OBSERVATIONS,
        "open_space_connectivity": 8,
        "representative_class": "modal land-cover class within each connected area",
    }
    return features, metadata


_SUBTRACT_SQL = """
WITH raw AS (
    SELECT COALESCE(
               e->'properties'->>'cls',
               e->'properties'->>'mode'
           )::int AS cls,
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
), mapped_roads AS (
    SELECT ST_UnaryUnion(ST_Collect(ST_Transform(geometry, %(srid)s))) AS g
    FROM roads
), osm_transport AS (
    SELECT
        ST_UnaryUnion(ST_Collect(ST_Transform(geom, %(srid)s))
            FILTER (WHERE corridor_type = 'highway')) AS highways,
        ST_UnaryUnion(ST_Collect(ST_Transform(geom, %(srid)s))
            FILTER (WHERE corridor_type = 'railway')) AS railways
    FROM osm_transport_corridor_snapshot
), pieces AS (
    SELECT r.cls,
           (ST_Dump(ST_Intersection(
               ST_Difference(
                   r.g,
                   COALESCE(ST_UnaryUnion(ST_Collect(ARRAY[
                       ST_Buffer(b.g, %(building_clearance)s + 0.1, 'quad_segs=16'),
                       ST_Buffer(mr.g, %(road_clearance)s + 0.1, 'quad_segs=16'),
                       ST_Buffer(transport.highways, %(road_clearance)s + 0.1, 'quad_segs=16'),
                       ST_Buffer(transport.railways, %(railway_clearance)s + 0.1, 'quad_segs=16')
                   ])),
                       ST_GeomFromText('POLYGON EMPTY', %(srid)s)
                   )
               ),
               bd.g
           ))).geom AS g,
           b.g AS buildings
    FROM raw r CROSS JOIN boundary bd CROSS JOIN buildings b
    CROSS JOIN mapped_roads mr CROSS JOIN osm_transport transport
), valid_pieces AS (
    SELECT cls,
           (ST_Dump(ST_CollectionExtract(ST_MakeValid(g), 3))).geom AS g,
           buildings
    FROM pieces
), final_pieces AS (
    SELECT cls, g, buildings,
           (
               SELECT repaired.geom
               FROM ST_Dump(ST_CollectionExtract(
                   ST_MakeValid(ST_Transform(g, 4326)), 3
               )) AS repaired
               ORDER BY ST_Area(repaired.geom) DESC
               LIMIT 1
           ) AS g4326
    FROM valid_pieces
)
SELECT cls,
       ST_AsGeoJSON(g4326, 15) AS geojson,
       ST_Area(g) AS area_m2,
       ST_Y(ST_Transform(ST_PointOnSurface(g), 4326)) AS latitude,
       ST_X(ST_Transform(ST_PointOnSurface(g), 4326)) AS longitude,
       CASE WHEN buildings IS NULL THEN NULL ELSE ST_Distance(g, buildings) END AS nearest_building_m
FROM final_pieces
WHERE GeometryType(g) = 'POLYGON' AND ST_Area(g) > %(min_area)s
  AND (ST_MaximumInscribedCircle(g)).radius > %(min_direction_clearance)s
ORDER BY ST_Area(g) DESC
"""


_CLEARANCE_CANDIDATE_SQL = """
WITH boundary AS (
    SELECT ST_Transform(
        ST_SetSRID(ST_GeomFromGeoJSON(%(boundary)s), 4326), %(srid)s
    ) AS g
), buildings AS (
    SELECT ST_UnaryUnion(ST_Collect(g)) AS g FROM (
        SELECT ST_Transform(geom, %(srid)s) AS g FROM open_building_footprints
        UNION ALL
        SELECT ST_Transform(geom, %(srid)s) FROM osm_building_footprint_snapshot
    ) source_buildings
), mapped_roads AS (
    SELECT ST_UnaryUnion(ST_Collect(ST_Transform(geometry, %(srid)s))) AS g
    FROM roads
), osm_transport AS (
    SELECT
        ST_UnaryUnion(ST_Collect(ST_Transform(geom, %(srid)s))
            FILTER (WHERE corridor_type = 'highway')) AS highways,
        ST_UnaryUnion(ST_Collect(ST_Transform(geom, %(srid)s))
            FILTER (WHERE corridor_type = 'railway')) AS railways
    FROM osm_transport_corridor_snapshot
), detected AS (
    SELECT ST_UnaryUnion(ST_Collect(
        ST_Transform(
            ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(e), 4326)), %(srid)s
        )
    )) AS g
    FROM jsonb_array_elements(%(detected)s::jsonb) AS e
), available AS (
    SELECT ST_Difference(
        boundary.g,
        COALESCE(
            ST_UnaryUnion(ST_Collect(ARRAY[
                -- A 0.1 m guard avoids buffer arc approximation leaving points
                -- fractionally inside the advertised clearances.
                ST_Buffer(buildings.g, %(building_clearance)s + 0.1, 'quad_segs=16'),
                ST_Buffer(mapped_roads.g, %(road_clearance)s + 0.1, 'quad_segs=16'),
                ST_Buffer(osm_transport.highways, %(road_clearance)s + 0.1, 'quad_segs=16'),
                ST_Buffer(osm_transport.railways, %(railway_clearance)s + 0.1, 'quad_segs=16'),
                detected.g
            ])),
            ST_GeomFromText('POLYGON EMPTY', %(srid)s)
        )
    ) AS g,
    buildings.g AS buildings
    FROM boundary CROSS JOIN buildings CROSS JOIN mapped_roads
    CROSS JOIN osm_transport CROSS JOIN detected
), pieces AS (
    SELECT (ST_Dump(ST_CollectionExtract(ST_MakeValid(g), 3))).geom AS g,
           buildings
    FROM available
), final_pieces AS (
    SELECT g, buildings,
           (
               SELECT repaired.geom
               FROM ST_Dump(ST_CollectionExtract(
                   ST_MakeValid(ST_Transform(g, 4326)), 3
               )) AS repaired
               ORDER BY ST_Area(repaired.geom) DESC
               LIMIT 1
           ) AS g4326
    FROM pieces
)
SELECT ST_AsGeoJSON(g4326, 15) AS geojson,
       ST_Area(g) AS area_m2,
       ST_Y(ST_Transform(ST_PointOnSurface(g), 4326)) AS latitude,
       ST_X(ST_Transform(ST_PointOnSurface(g), 4326)) AS longitude,
       CASE WHEN buildings IS NULL THEN NULL ELSE ST_Distance(g, buildings) END AS nearest_building_m
FROM final_pieces
WHERE GeometryType(g) = 'POLYGON'
  AND g4326 IS NOT NULL
  AND ST_Area(g) > %(fallback_min_area)s
  AND (ST_MaximumInscribedCircle(g)).radius > %(min_direction_clearance)s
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
                    "building_clearance": BUILDING_CLEARANCE_M,
                    "road_clearance": ROAD_CLEARANCE_M,
                    "railway_clearance": RAILWAY_CLEARANCE_M,
                    "min_direction_clearance": MIN_DIRECTION_CLEARANCE_M,
                })
                rows = cursor.fetchall()
                records = []
                detected_geometries = []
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
                    detected_geometries.append(json.loads(geojson))
                cursor.execute(_CLEARANCE_CANDIDATE_SQL, {
                    "srid": METRIC_SRID,
                    "boundary": boundary_json,
                    "detected": json.dumps(detected_geometries),
                    "building_clearance": BUILDING_CLEARANCE_M,
                    "road_clearance": ROAD_CLEARANCE_M,
                    "railway_clearance": RAILWAY_CLEARANCE_M,
                    "fallback_min_area": FALLBACK_MIN_AREA_M2,
                    "min_direction_clearance": MIN_DIRECTION_CLEARANCE_M,
                })
                for geojson, area, lat, lng, nearest in cursor.fetchall():
                    nearest_value = float(nearest) if nearest is not None else None
                    likely_use, reason = describe_open_space(
                        "unclassified_open", float(area), nearest_value
                    )
                    records.append((
                        run_id, "unclassified_open", round(float(area), 1), lat, lng,
                        round(nearest_value, 1) if nearest_value is not None else None,
                        likely_use, reason, CLEARANCE_DATA_SOURCE,
                        "current mapped building footprints and roads", geojson,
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
    return {
        "run_id": run_id,
        "areas": len(records),
        "dynamic_world_areas": len(records) - sum(
            record[1] == "unclassified_open" for record in records
        ),
        "clearance_fallback_areas": sum(
            record[1] == "unclassified_open" for record in records
        ),
        **metadata,
    }


def list_open_space_areas() -> dict[str, Any]:
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    WITH measured AS (
                        SELECT area.*,
                               circle.center AS clearance_center,
                               circle.radius AS clearance_radius_m
                        FROM open_space_areas area
                        CROSS JOIN LATERAL ST_MaximumInscribedCircle(
                            ST_Transform(area.geom, %(srid)s)
                        ) AS circle
                    ), points AS (
                        SELECT measured.*,
                               ST_Translate(clearance_center, -clearance_radius_m, 0) AS point_left,
                               ST_Translate(clearance_center, clearance_radius_m, 0) AS point_right,
                               ST_Translate(clearance_center, 0, clearance_radius_m) AS point_up,
                               ST_Translate(clearance_center, 0, -clearance_radius_m) AS point_down
                        FROM measured
                    )
                    SELECT id, land_cover_class, area_m2, latitude, longitude, nearest_building_m,
                           likely_use, reason, data_source, imagery_window, ST_AsGeoJSON(geom), created_at,
                           clearance_radius_m,
                           ST_AsGeoJSON(ST_Transform(clearance_center, 4326)),
                           ST_AsGeoJSON(ST_Transform(ST_Multi(ST_Collect(ARRAY[
                               ST_MakeLine(clearance_center, point_left),
                               ST_MakeLine(clearance_center, point_right),
                               ST_MakeLine(clearance_center, point_up),
                               ST_MakeLine(clearance_center, point_down)
                           ])), 4326)),
                           ST_AsGeoJSON(ST_Transform(ST_MakePolygon(ST_MakeLine(ARRAY[
                               point_left, point_up, point_right, point_down, point_left
                           ])), 4326))
                    FROM points ORDER BY area_m2 DESC
                    """
                    , {"srid": METRIC_SRID}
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
            "direction_clearance_m": float(row[12]),
            "direction_center": json.loads(row[13]),
            "direction_lines": json.loads(row[14]),
            "direction_outline": json.loads(row[15]),
        }
        for row in rows
    ]
    return {
        "items": items,
        "total": len(items),
        "min_area_m2": MIN_AREA_M2,
        "fallback_min_area_m2": FALLBACK_MIN_AREA_M2,
        "building_clearance_m": BUILDING_CLEARANCE_M,
        "road_clearance_m": ROAD_CLEARANCE_M,
        "railway_clearance_m": RAILWAY_CLEARANCE_M,
        "min_direction_clearance_m": MIN_DIRECTION_CLEARANCE_M,
        "min_direction_gap_m": MIN_DIRECTION_GAP_M,
        "label": "Open-space candidates (satellite land cover plus mapped-clearance fallback)",
        "limitations": (
            "Open-space candidates are large areas classified as non-built land cover in at least one "
            "Dynamic World observation during the imagery window. Major areas missed by that 10 m data "
            f"are also included only when more than {FALLBACK_MIN_AREA_M2:,} m² remains after a "
            f"{BUILDING_CLEARANCE_M} m exclusion around both Open Buildings and OSM footprints and a "
            f"{ROAD_CLEARANCE_M} m exclusion around mapped roads plus a {RAILWAY_CLEARANCE_M} m "
            "exclusion around OSM railway tracks. Every retained polygon also has a four-direction "
            f"clearance centre with more than {MIN_DIRECTION_CLEARANCE_M} m available in each cardinal "
            f"direction and more than {MIN_DIRECTION_GAP_M} m across. They may still contain unmapped "
            "structures or have changed. Every candidate requires current human confirmation."
        ),
    }


if __name__ == "__main__":
    from database import open_database_pool

    open_database_pool()
    print(json.dumps(detect_open_space(), indent=2))
