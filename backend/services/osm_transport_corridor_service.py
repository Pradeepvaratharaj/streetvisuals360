"""Download and persist an official-boundary-clipped OSM transport snapshot."""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib import parse, request

from database import get_database_connection
from services.road_import_service import (
    DEFAULT_OVERPASS_API_URL,
    _get_study_area_bbox,
    _way_geometry,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "013_osm_transport_corridor_snapshot.sql"
)

RAILWAY_PATTERN = (
    "rail|light_rail|subway|tram|narrow_gauge|monorail|funicular|"
    "construction|disused|abandoned"
)


def _download_transport_ways(
    bbox: tuple[float, float, float, float],
) -> list[dict]:
    south, west, north, east = bbox
    query = f"""
        [out:json][timeout:90];
        (
          way["highway"]({south},{west},{north},{east});
          way["railway"~"^({RAILWAY_PATTERN})$"]({south},{west},{north},{east});
        );
        out tags geom;
    """
    endpoint = os.getenv("OVERPASS_API_URL", DEFAULT_OVERPASS_API_URL)
    body = parse.urlencode({"data": query}).encode("utf-8")
    overpass_request = request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "StreetVisuals360/open-space-transport-snapshot",
        },
        method="POST",
    )
    with request.urlopen(overpass_request, timeout=120) as response:
        document = json.load(response)
    elements = document.get("elements")
    if not isinstance(elements, list):
        raise ValueError("Overpass returned an unexpected transport response")
    return [element for element in elements if element.get("type") == "way"]


def refresh_osm_transport_snapshot() -> dict[str, int]:
    """Atomically replace the OSM highway/railway reference snapshot."""
    elements = _download_transport_ways(_get_study_area_bbox())
    records: list[tuple[int, str, str, str | None, str, str]] = []
    skipped = 0
    for element in elements:
        geometry = _way_geometry(element)
        tags = element.get("tags") or {}
        osm_id = element.get("id")
        corridor_type = "railway" if tags.get("railway") else "highway"
        corridor_class = tags.get(corridor_type)
        if geometry is None or osm_id is None or not corridor_class:
            skipped += 1
            continue
        records.append((
            int(osm_id), corridor_type, str(corridor_class), tags.get("name"),
            json.dumps(tags, separators=(",", ":")), json.dumps(geometry),
        ))

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(MIGRATION_PATH.read_text(encoding="utf-8"))
            cursor.execute("DELETE FROM osm_transport_corridor_snapshot")
            cursor.executemany(
                """
                WITH official_boundary AS (
                    SELECT ST_UnaryUnion(geometry) AS geometry
                    FROM study_areas
                    WHERE data_source = 'FARMWISEAI_PROVIDED'
                ), clipped AS (
                    SELECT ST_Multi(ST_CollectionExtract(ST_Intersection(
                        ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                        official_boundary.geometry
                    ), 2))::geometry(MultiLineString, 4326) AS geometry
                    FROM official_boundary
                )
                INSERT INTO osm_transport_corridor_snapshot
                    (osm_id, corridor_type, corridor_class, name, tags, geom)
                SELECT %s, %s, %s, %s, %s::jsonb, clipped.geometry
                FROM clipped
                WHERE NOT ST_IsEmpty(clipped.geometry)
                  AND ST_Length(clipped.geometry::geography) > 0
                """,
                [
                    (geometry, osm_id, corridor_type, corridor_class, name, tags)
                    for osm_id, corridor_type, corridor_class, name, tags, geometry
                    in records
                ],
            )
            cursor.execute(
                """
                SELECT count(*) FILTER (WHERE corridor_type='highway'),
                       count(*) FILTER (WHERE corridor_type='railway')
                FROM osm_transport_corridor_snapshot
                """
            )
            highway_count, railway_count = cursor.fetchone()
        connection.commit()
    return {
        "downloaded_ways": len(elements),
        "stored_highways": highway_count,
        "stored_railways": railway_count,
        "skipped_ways": skipped,
    }
