import heapq
import json
import math
from collections import defaultdict

from database import get_database_connection
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import nearest_points, substring, unary_union
from services.ai_observation_service import (
    SUPPORTED_URBAN_ASSET_TYPES,
    ensure_ai_observation_schema,
)
from services.road_service import get_road_report_labels, get_roads_collection
from services.streetview_service import get_streetview_coverage_collection

ASSET_CORRIDOR_M = 20
ENDPOINT_COVERAGE_TOLERANCE_M = 25
MIN_LINE_LENGTH_M = 1
ROUTE_COVERAGE_TOLERANCE_M = 1
NETWORK_NODE_PRECISION = 8


class StreetRangeOutsideCoverageError(ValueError):
    pass


class StreetRangeNoRouteError(ValueError):
    pass


def _line_parts(geometry):
    if geometry.geom_type == "LineString":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _line_parts(part)


def _haversine_distance_m(first, second):
    latitude_delta = math.radians(second[1] - first[1])
    longitude_delta = math.radians(second[0] - first[0])
    haversine = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(math.radians(first[1]))
        * math.cos(math.radians(second[1]))
        * math.sin(longitude_delta / 2) ** 2
    )
    return 6_371_000 * 2 * math.asin(
        math.sqrt(min(1.0, max(0.0, haversine)))
    )


def _polyline_length_m(coordinates):
    return sum(
        _haversine_distance_m(first, second)
        for first, second in zip(coordinates, coordinates[1:])
    )


def _network_node(coordinate):
    return (
        round(coordinate[0], NETWORK_NODE_PRECISION),
        round(coordinate[1], NETWORK_NODE_PRECISION),
    )


def _find_coverage_route(
    available_features,
    start,
    end,
    network_label="available Street View coverage",
):
    road_geometries = [
        shape(feature["geometry"])
        for feature in available_features
        if feature.get("geometry")
    ]
    if not road_geometries:
        raise StreetRangeOutsideCoverageError(
            f"No {network_label} roads were found"
        )

    network = unary_union(road_geometries)
    network_parts = list(_line_parts(network))
    if not network_parts:
        raise StreetRangeOutsideCoverageError(
            f"No {network_label} roads were found"
        )

    start_point = Point(start["longitude"], start["latitude"])
    end_point = Point(end["longitude"], end["latitude"])
    snapped_start = nearest_points(network, start_point)[0]
    snapped_end = nearest_points(network, end_point)[0]
    if _haversine_distance_m(start_point.coords[0], snapped_start.coords[0]) > ENDPOINT_COVERAGE_TOLERANCE_M:
        raise StreetRangeOutsideCoverageError(
            f"The start point must be within 25 metres of {network_label}"
        )
    if _haversine_distance_m(end_point.coords[0], snapped_end.coords[0]) > ENDPOINT_COVERAGE_TOLERANCE_M:
        raise StreetRangeOutsideCoverageError(
            f"The end point must be within 25 metres of {network_label}"
        )

    graph = defaultdict(list)
    for line in network_parts:
        line_length = line.length
        if line_length <= 0:
            continue
        cut_positions = [0.0, line_length]
        for snap_point in (snapped_start, snapped_end):
            if line.distance(snap_point) <= 1e-9:
                cut_positions.append(line.project(snap_point))
        cut_positions.sort()
        unique_positions = []
        for position in cut_positions:
            if not unique_positions or position - unique_positions[-1] > 1e-12:
                unique_positions.append(position)
        for lower, upper in zip(unique_positions, unique_positions[1:]):
            piece = substring(line, lower, upper)
            if piece.geom_type != "LineString" or piece.length <= 0:
                continue
            coordinates = tuple(
                (float(longitude), float(latitude))
                for longitude, latitude in piece.coords
            )
            start_node = _network_node(coordinates[0])
            end_node = _network_node(coordinates[-1])
            if start_node == end_node:
                continue
            length_m = _polyline_length_m(coordinates)
            graph[start_node].append((end_node, length_m, coordinates))
            graph[end_node].append((
                start_node,
                length_m,
                tuple(reversed(coordinates)),
            ))

    source = _network_node(snapped_start.coords[0])
    destination = _network_node(snapped_end.coords[0])
    if source == destination:
        raise StreetRangeNoRouteError(
            "Choose points on different parts of the covered street network"
        )

    distances = {source: 0.0}
    previous = {}
    pending = [(0.0, source)]
    while pending:
        distance, node = heapq.heappop(pending)
        if distance > distances[node]:
            continue
        if node == destination:
            break
        for next_node, edge_length, coordinates in graph[node]:
            next_distance = distance + edge_length
            if next_distance < distances.get(next_node, float("inf")):
                distances[next_node] = next_distance
                previous[next_node] = (node, coordinates)
                heapq.heappush(pending, (next_distance, next_node))

    if destination not in previous:
        raise StreetRangeNoRouteError(
            f"No continuous route through {network_label} connects these points"
        )

    route_edges = []
    node = destination
    while node != source:
        previous_node, coordinates = previous[node]
        route_edges.append(coordinates)
        node = previous_node
    route_coordinates = []
    for coordinates in reversed(route_edges):
        route_coordinates.extend(
            coordinates if not route_coordinates else coordinates[1:]
        )

    return (
        LineString(route_coordinates),
        snapped_start,
        snapped_end,
        distances[destination],
    )


def _find_street_range_route(coverage_features, start, end, road_features=None):
    try:
        route = _find_coverage_route(coverage_features, start, end)
        return (*route, "street_view_coverage")
    except (StreetRangeNoRouteError, StreetRangeOutsideCoverageError):
        fallback_roads = (
            road_features
            if road_features is not None
            else get_roads_collection()["features"]
        )
        route = _find_coverage_route(
            fallback_roads,
            start,
            end,
            network_label="road network",
        )
        return (*route, "road_network_fallback")


def count_saved_street_range_assets(
    *,
    domain: str,
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
) -> dict:
    if domain not in {"urban", "building"}:
        raise ValueError("Street range counts support urban and building assets")

    line_length_m = _haversine_distance_m(
        (start_longitude, start_latitude),
        (end_longitude, end_latitude),
    )
    if line_length_m < MIN_LINE_LENGTH_M:
        raise ValueError("Choose two distinct points at least 1 metre apart")

    ensure_ai_observation_schema()
    coverage = get_streetview_coverage_collection()
    available_features = [
        feature
        for feature in coverage["features"]
        if feature["properties"]["availability"] == "available"
    ]
    start = {"latitude": start_latitude, "longitude": start_longitude}
    end = {"latitude": end_latitude, "longitude": end_longitude}
    (
        route,
        snapped_start,
        snapped_end,
        route_length_m,
        route_source,
    ) = _find_street_range_route(available_features, start, end)
    route_json = json.dumps(mapping(route))
    coverage_json = json.dumps({
        "features": [
            {
                "geometry": feature["geometry"],
                "properties": {
                    "road_id": feature["properties"]["road_id"],
                    "availability": feature["properties"]["availability"],
                },
            }
            for feature in available_features
        ],
    })

    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH route AS (
                    SELECT ST_SetSRID(
                        ST_GeomFromGeoJSON(%s),
                        4326
                    ) AS line
                ),
                available_segments AS (
                    SELECT
                        (feature->'properties'->>'road_id')::integer AS road_id,
                        ST_SetSRID(
                            ST_GeomFromGeoJSON(feature->>'geometry'),
                            4326
                        ) AS geometry
                    FROM jsonb_array_elements((%s::jsonb)->'features') AS entry(feature)
                    WHERE feature->'properties'->>'availability' = 'available'
                ),
                route_roads AS (
                    SELECT DISTINCT segment.road_id
                    FROM available_segments AS segment
                    CROSS JOIN route
                    WHERE ST_DWithin(
                        segment.geometry::geography,
                        route.line::geography,
                        %s
                    )
                )
                SELECT COALESCE(
                    ARRAY(
                        SELECT road_id
                        FROM route_roads
                        ORDER BY road_id
                    ),
                    ARRAY[]::integer[]
                )
                """,
                (route_json, coverage_json, ROUTE_COVERAGE_TOLERANCE_M),
            )
            road_ids = list(cursor.fetchone()[0])
            counts: dict[str, int] = (
                {asset_type: 0 for asset_type in SUPPORTED_URBAN_ASSET_TYPES}
                if domain == "urban"
                else {}
            )
            building_observation_ids: list[int] = []
            if road_ids and domain == "urban":
                cursor.execute(
                    """
                    WITH selection AS (
                        SELECT ST_SetSRID(
                            ST_GeomFromGeoJSON(%s),
                            4326
                        ) AS line
                    ),
                    available_segments AS (
                        SELECT
                            (feature->'properties'->>'road_id')::integer AS road_id,
                            ST_SetSRID(
                                ST_GeomFromGeoJSON(feature->>'geometry'),
                                4326
                            ) AS geometry
                        FROM jsonb_array_elements((%s::jsonb)->'features') AS entry(feature)
                        WHERE feature->'properties'->>'availability' = 'available'
                    )
                    SELECT urban.asset_type, COUNT(*)::integer
                    FROM ai_observations AS observation
                    JOIN urban_observations AS urban
                      ON urban.observation_id = observation.observation_id
                    CROSS JOIN selection
                    WHERE observation.intelligence_type = 'urban'
                      AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                      AND observation.road_id = ANY(%s)
                      AND urban.asset_type = ANY(%s)
                      AND (
                          urban.asset_type <> 'dustbin'
                          OR observation.confidence > 0.90
                      )
                      AND ST_DWithin(
                          observation.geom::geography,
                          selection.line::geography,
                          %s
                      )
                      AND EXISTS (
                          SELECT 1
                          FROM available_segments AS segment
                          WHERE segment.road_id = observation.road_id
                            AND ST_DWithin(
                                observation.geom::geography,
                                segment.geometry::geography,
                                %s
                            )
                      )
                    GROUP BY urban.asset_type
                    """,
                    (
                        route_json,
                        coverage_json,
                        road_ids,
                        list(SUPPORTED_URBAN_ASSET_TYPES),
                        ASSET_CORRIDOR_M,
                        ENDPOINT_COVERAGE_TOLERANCE_M,
                    ),
                )
                counts.update({
                    asset_type: count
                    for asset_type, count in cursor.fetchall()
                })
            elif road_ids:
                cursor.execute(
                    """
                    WITH selection AS (
                        SELECT ST_SetSRID(
                            ST_GeomFromGeoJSON(%s),
                            4326
                        ) AS line
                    ),
                    available_segments AS (
                        SELECT
                            (feature->'properties'->>'road_id')::integer AS road_id,
                            ST_SetSRID(
                                ST_GeomFromGeoJSON(feature->>'geometry'),
                                4326
                            ) AS geometry
                        FROM jsonb_array_elements((%s::jsonb)->'features') AS entry(feature)
                        WHERE feature->'properties'->>'availability' = 'available'
                    )
                    SELECT
                        COALESCE(
                            NULLIF(BTRIM(observation.object_subtype), ''),
                            'unclassified'
                        ),
                        COUNT(*)::integer,
                        ARRAY_AGG(
                            observation.observation_id
                            ORDER BY observation.observation_id
                        )
                    FROM ai_observations AS observation
                    CROSS JOIN selection
                    WHERE observation.intelligence_type = 'building'
                      AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                      AND observation.road_id = ANY(%s)
                      AND NOT COALESCE(
                          observation.metadata @> '{"retired": true}'::jsonb,
                          FALSE
                      )
                      AND ST_DWithin(
                          observation.geom::geography,
                          selection.line::geography,
                          %s
                      )
                      AND EXISTS (
                          SELECT 1
                          FROM available_segments AS segment
                          WHERE segment.road_id = observation.road_id
                            AND ST_DWithin(
                                observation.geom::geography,
                                segment.geometry::geography,
                                %s
                            )
                      )
                    GROUP BY 1
                    ORDER BY 1
                    """,
                    (
                        route_json,
                        coverage_json,
                        road_ids,
                        ASSET_CORRIDOR_M,
                        ENDPOINT_COVERAGE_TOLERANCE_M,
                    ),
                )
                for asset_type, count, observation_ids in cursor.fetchall():
                    counts[str(asset_type)] = count
                    building_observation_ids.extend(observation_ids)

    labels = get_road_report_labels(road_ids)
    streets = sorted({
        " - ".join(part for part in (label["street_name"], label["locality"]) if part)
        for label in labels
        if label["street_name"] or label["locality"]
    })
    return {
        "domain": domain,
        "asset_counts": counts,
        "total_assets": sum(counts.values()),
        "road_ids": road_ids,
        "street_names": streets,
        "asset_corridor_m": ASSET_CORRIDOR_M,
        "route_coordinates": [
            {"latitude": latitude, "longitude": longitude}
            for longitude, latitude in route.coords
        ],
        "snapped_start": {
            "latitude": snapped_start.y,
            "longitude": snapped_start.x,
        },
        "snapped_end": {
            "latitude": snapped_end.y,
            "longitude": snapped_end.x,
        },
        "route_length_m": round(route_length_m, 1),
        "route_source": route_source,
        "building_observation_ids": building_observation_ids,
    }
