"""Import Open Buildings and OSM footprints into the new comparison tables.

Only open_building_footprints and osm_building_footprint_snapshot are written;
the rows previously imported from the same source are replaced in one transaction.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx
from shapely.geometry import Polygon, shape
from shapely import wkb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import get_database_connection  # noqa: E402
from services.building_footprint_comparison_service import ensure_schema  # noqa: E402
from services.solar_potential_service import OVERPASS_ENDPOINTS  # noqa: E402

STUDY_AREA_PATH = Path(__file__).resolve().parents[1] / "data" / "Study_area.geojson"


def import_open_buildings(geojson_path: Path, source_dataset: str) -> int:
    collection = json.loads(geojson_path.read_text(encoding="utf-8"))
    rows = []
    for feature in collection["features"]:
        properties = feature["properties"]
        geometry = shape(feature["geometry"])
        if geometry.is_empty:
            continue
        rows.append((
            source_dataset,
            properties.get("plus_code"),
            properties.get("confidence"),
            properties.get("area_in_meters"),
            wkb.dumps(geometry, srid=4326),
        ))
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM open_building_footprints WHERE source_dataset = %s",
                (source_dataset,),
            )
            cursor.executemany(
                """
                INSERT INTO open_building_footprints
                    (source_dataset, plus_code, confidence, area_in_meters, geom)
                VALUES (%s, %s, %s, %s, ST_GeomFromEWKB(%s))
                """,
                rows,
            )
    return len(rows)


def fetch_osm_buildings() -> list[tuple[str, str | None, bytes]]:
    study_area = json.loads(STUDY_AREA_PATH.read_text(encoding="utf-8"))
    union = None
    for feature in study_area["features"]:
        geometry = shape(feature["geometry"])
        union = geometry if union is None else union.union(geometry)
    west, south, east, north = union.bounds
    query = (
        f'[out:json][timeout:120];way["building"]({south},{west},{north},{east});out geom tags;'
    )
    last_error: Exception | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            response = httpx.post(
                endpoint,
                data={"data": query},
                headers={"User-Agent": "StreetVisuals360/1.0"},
                timeout=150,
            )
            response.raise_for_status()
            elements = response.json()["elements"]
            break
        except (httpx.HTTPError, ValueError, KeyError) as error:
            last_error = error
    else:
        raise RuntimeError("OpenStreetMap footprints are unavailable") from last_error

    buildings = []
    for element in elements:
        points = [(node["lon"], node["lat"]) for node in element.get("geometry", [])]
        if len(points) < 4 or points[0] != points[-1]:
            continue
        polygon = Polygon(points)
        if not polygon.is_valid or polygon.is_empty or not union.intersects(polygon):
            continue
        buildings.append((
            f"way/{element['id']}",
            (element.get("tags") or {}).get("building"),
            wkb.dumps(polygon, srid=4326),
        ))
    return buildings


def import_osm_snapshot() -> int:
    buildings = fetch_osm_buildings()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM osm_building_footprint_snapshot")
            cursor.executemany(
                """
                INSERT INTO osm_building_footprint_snapshot (osm_id, building_tag, geom)
                VALUES (%s, %s, ST_GeomFromEWKB(%s))
                ON CONFLICT (osm_id) DO NOTHING
                """,
                buildings,
            )
    return len(buildings)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--geojson", type=Path, required=True)
    parser.add_argument("--source-dataset", default="open-buildings-3bb")
    parser.add_argument("--skip-osm", action="store_true")
    args = parser.parse_args()
    ensure_schema()
    print(f"open buildings imported: {import_open_buildings(args.geojson, args.source_dataset):,}")
    if not args.skip_osm:
        print(f"OSM footprints snapshotted: {import_osm_snapshot():,}")


if __name__ == "__main__":
    main()
