"""Stream-filter the Open Buildings CSV (gzip) to footprints intersecting the study area.

Rows are read one at a time, so memory stays bounded by the number of matches.
Writes GeoJSON and GeoPackage (EPSG:4326). Requires shapely, numpy and pyogrio.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
from pathlib import Path

from shapely import wkt
from shapely.geometry import mapping, shape
from shapely.prepared import prep

csv.field_size_limit(sys.maxsize)
DEFAULT_STUDY_AREA = Path(__file__).resolve().parents[1] / "data" / "Study_area.geojson"
PRE_FILTER_MARGIN_DEGREES = 0.002
FIELD_NAMES = ["plus_code", "latitude", "longitude", "area_in_meters", "confidence"]


def load_study_area(path: Path):
    collection = json.loads(path.read_text(encoding="utf-8"))
    geometry = shape(collection["features"][0]["geometry"])
    for feature in collection["features"][1:]:
        geometry = geometry.union(shape(feature["geometry"]))
    return geometry


def filter_buildings(source: Path, study_area):
    west, south, east, north = study_area.bounds
    prepared = prep(study_area)
    scanned = 0
    with gzip.open(source, "rt", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            scanned += 1
            if scanned % 5_000_000 == 0:
                print(f"scanned {scanned:,} rows", file=sys.stderr, flush=True)
            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
            except (TypeError, ValueError):
                continue
            margin = PRE_FILTER_MARGIN_DEGREES
            if not (south - margin <= latitude <= north + margin
                    and west - margin <= longitude <= east + margin):
                continue
            try:
                polygon = wkt.loads(row["geometry"])
            except Exception:
                continue
            if polygon.is_empty or not prepared.intersects(polygon):
                continue
            yield {
                "plus_code": row.get("full_plus_code") or None,
                "latitude": latitude,
                "longitude": longitude,
                "area_in_meters": float(row["area_in_meters"]),
                "confidence": float(row["confidence"]),
                "geometry": polygon,
            }
    print(f"scanned {scanned:,} rows (done)", file=sys.stderr, flush=True)


def write_geojson(path: Path, records: list[dict]) -> None:
    features = [
        {
            "type": "Feature",
            "geometry": mapping(record["geometry"]),
            "properties": {name: record[name] for name in FIELD_NAMES},
        }
        for record in records
    ]
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}),
        encoding="utf-8",
    )


def write_geopackage(path: Path, records: list[dict]) -> None:
    import numpy as np
    import pyogrio.raw
    import shapely

    if path.exists():
        path.unlink()
    geometries = np.array([record["geometry"] for record in records], dtype=object)
    pyogrio.raw.write(
        str(path),
        geometry=shapely.to_wkb(geometries),
        field_data=[np.array([record[name] for record in records]) for name in FIELD_NAMES],
        fields=FIELD_NAMES,
        layer="open_buildings",
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:4326",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--study-area", type=Path, default=DEFAULT_STUDY_AREA)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    records = list(filter_buildings(args.source, load_study_area(args.study_area)))
    print(f"{len(records):,} footprints intersect the study area")
    write_geojson(args.out_dir / "study_area_buildings.geojson", records)
    write_geopackage(args.out_dir / "study_area_buildings.gpkg", records)
    print(f"wrote GeoJSON and GeoPackage to {args.out_dir}")


if __name__ == "__main__":
    main()
