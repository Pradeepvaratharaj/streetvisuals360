"""Deterministic, bounded PostGIS operations for assistant spatial questions."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any
from uuid import uuid4

from database import get_database_connection
from services.building_footprint_comparison_service import compute_use_overlay


METRIC_SRID = 32643
MAX_FEATURES = 1000


def _feature(geometry: dict | None, properties: dict) -> dict | None:
    if not geometry:
        return None
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def _collection(features: list[dict | None]) -> dict:
    return {"type": "FeatureCollection", "features": [item for item in features if item]}


def _save_analysis(
    *, conversation_id: str, user_id: str, operation: str,
    request: dict, response: dict,
) -> dict:
    analysis_id, query_id = str(uuid4()), str(uuid4())
    response = {**response, "analysis_id": analysis_id, "query_id": query_id}
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO assistant_spatial_analyses (
                    analysis_id, query_id, conversation_id, user_id,
                    operation, request, response
                ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                """,
                (analysis_id, query_id, conversation_id, user_id, operation,
                 json.dumps(request), json.dumps(response)),
            )
    return response


def analyze_building_observations(
    *, conversation_id: str, user_id: str, street_id: str | None,
    building_use: str | None, minimum_floors: int,
    maximum_floor_confidence: float | None, property_comparison: bool,
    road_buffer_m: float | None = None,
) -> dict:
    filters = ["a.intelligence_type = 'building'"]
    parameters: list[Any] = []
    if street_id:
        filters.append("a.street_id = %s")
        parameters.append(street_id)
    if building_use:
        filters.append("b.building_use = %s")
        parameters.append(building_use)
    if minimum_floors:
        filters.append("b.visible_floors > %s")
        parameters.append(minimum_floors)
    if maximum_floor_confidence is not None:
        filters.append("b.floor_confidence <= %s")
        parameters.append(maximum_floor_confidence)
    if road_buffer_m is not None:
        if not street_id:
            raise ValueError("road_buffer_m requires a selected street")
        filters.append(f"""EXISTS (
            SELECT 1 FROM resolved_street_roads proximity_rsr
            JOIN roads proximity_road ON proximity_road.id = proximity_rsr.road_id
            WHERE proximity_rsr.street_id = %s
              AND ST_DWithin(ST_Transform(a.geom, {METRIC_SRID}),
                             ST_Transform(proximity_road.geometry, {METRIC_SRID}), %s)
        )""")
        parameters.extend([street_id, road_buffer_m])
    parameters.append(MAX_FEATURES)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT a.observation_id, a.street_id, s.display_name,
                       b.building_use, b.visible_floors, b.floor_confidence,
                       a.confidence, a.review_status,
                       ST_AsGeoJSON(a.geom)::jsonb
                FROM ai_observations a
                JOIN building_observations b USING (observation_id)
                LEFT JOIN resolved_streets s ON s.street_id = a.street_id
                WHERE {' AND '.join(filters)}
                ORDER BY COALESCE(b.floor_confidence, 1), a.observation_id
                LIMIT %s
                """,
                parameters,
            )
            rows = cursor.fetchall()
    records = [
        {
            "observation_id": row[0], "street_id": row[1],
            "street_name": row[2] or "Unassigned street",
            "building_use": row[3] or "Not available",
            "visible_floors": row[4], "floor_confidence": row[5],
            "observation_confidence": row[6], "review_status": row[7],
            "property_match_status": "not_available",
        }
        for row in rows
    ]
    counts = Counter((item["street_id"], item["street_name"]) for item in records)
    chart_rows = [
        {"street_id": key[0], "label": key[1], "value": count}
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0][1]))
    ]
    response = {
        "operation": "filter_building_observations",
        "data_sources": ["saved AI facade observations", "resolved street assignments"],
        "filters": {
            "street_id": street_id, "building_use": building_use,
            "minimum_visible_floors_exclusive": minimum_floors,
            "maximum_floor_confidence": maximum_floor_confidence,
            "road_buffer_m": road_buffer_m,
        },
        "counts": {"matching_observations": len(records)},
        "geojson": _collection([
            _feature(row[8], {
                "observation_id": row[0], "street_id": row[1],
                "evidence_type": "camera_or_observation_location",
            }) for row in rows
        ]),
        "map_actions": [{"type": "fit_bounds", "target": "analysis_geojson"}],
        "charts": [{
            "type": "bar", "title": (
                "Property-record comparison candidates by street"
                if property_comparison else "Matching facade observations by street"
            ), "rows": chart_rows, "click_action": "zoom_to_street",
        }],
        "tables": [{"title": "Observation candidates", "rows": records[:200]}],
        "records": records,
        "property_comparison": {
            "requested": property_comparison,
            "authoritative_records_available": False,
            "matched_count": None,
            "unmatched_count": None,
        },
        "limitations": [
            "Facade observations may repeat the same building and are not building footprints.",
            "Authoritative property records are not connected, so matched or unmatched property status cannot be determined.",
            "Map points represent observation evidence locations, not surveyed building locations.",
        ],
        "followups": ["Connect an authorized property register before calculating discrepancies."],
    }
    return _save_analysis(
        conversation_id=conversation_id, user_id=user_id,
        operation="filter_building_observations",
        request=response["filters"], response=response,
    )


def analyze_building_footprints(
    *, conversation_id: str, user_id: str, use_class: str,
    floor_operator: str = "any", floor_value: int | None = None,
    floor_max: int | None = None, maximum_floor_confidence: float | None = None,
    street_id: str | None = None, road_buffer_m: float | None = None,
    property_match_status: str = "any",
) -> dict:
    overlay = compute_use_overlay()
    features = list(overlay["features"])
    detailed_use_classes = {
        "industrial", "educational", "government", "institutional", "religious",
    }
    if use_class in detailed_use_classes:
        features = [
            feature for feature in features
            if feature.get("properties", {}).get("building_subtype") == use_class
        ]
    elif use_class != "all":
        features = [
            feature for feature in features
            if feature.get("properties", {}).get("use_class") == use_class
        ]
    if street_id:
        features = [
            feature for feature in features
            if feature.get("properties", {}).get("street_id") == street_id
        ]

    def floor_matches(value: Any) -> bool:
        if floor_operator == "any":
            return True
        if not isinstance(value, int) or floor_value is None:
            return False
        if floor_operator == "eq":
            return value == floor_value
        if floor_operator == "gt":
            return value > floor_value
        if floor_operator == "gte":
            return value >= floor_value
        if floor_operator == "lt":
            return value < floor_value
        if floor_operator == "lte":
            return value <= floor_value
        if floor_operator == "between":
            return floor_max is not None and floor_value <= value <= floor_max
        return False

    features = [
        feature for feature in features
        if floor_matches(feature.get("properties", {}).get("visible_floors"))
    ]
    if maximum_floor_confidence is not None:
        features = [
            feature for feature in features
            if isinstance(feature.get("properties", {}).get("floor_confidence"), (int, float))
            and feature["properties"]["floor_confidence"] <= maximum_floor_confidence
        ]
    buffer_feature = None
    if road_buffer_m is not None:
        if not street_id:
            raise ValueError("road_buffer_m requires a selected street")
        footprint_ids = [feature["properties"]["footprint_id"] for feature in features]
        if footprint_ids:
            with get_database_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT DISTINCT footprint.id::text
                        FROM open_building_footprints footprint
                        JOIN resolved_street_roads rsr ON rsr.street_id = %s
                        JOIN roads road ON road.id = rsr.road_id
                        WHERE footprint.id::text = ANY(%s)
                          AND ST_DWithin(
                            ST_Transform(footprint.geom, {METRIC_SRID}),
                            ST_Transform(road.geometry, {METRIC_SRID}), %s
                          )
                        """, (street_id, footprint_ids, road_buffer_m),
                    )
                    within_ids = {row[0] for row in cursor.fetchall()}
                    cursor.execute(
                        f"""
                        SELECT ST_AsGeoJSON(ST_Transform(ST_Buffer(
                            ST_UnaryUnion(ST_Collect(ST_Transform(road.geometry, {METRIC_SRID}))),
                            %s
                        ), 4326))::jsonb
                        FROM resolved_street_roads rsr
                        JOIN roads road ON road.id = rsr.road_id
                        WHERE rsr.street_id = %s
                        """, (road_buffer_m, street_id),
                    )
                    buffer_geometry = cursor.fetchone()[0]
                    if buffer_geometry:
                        buffer_feature = _feature(buffer_geometry, {
                            "feature_type": "spatial_buffer",
                            "style_class": "buffer",
                            "street_id": street_id,
                            "buffer_m": road_buffer_m,
                            "geometry_source": "PostGIS buffer of OSM road centerlines",
                        })
            features = [
                feature for feature in features
                if feature["properties"]["footprint_id"] in within_ids
            ]
    property_records_available = False
    if property_match_status != "any":
        features = []
    for feature in features:
        properties = feature["properties"]
        properties["style_class"] = (
            "low_confidence" if maximum_floor_confidence is not None
            else use_class if use_class in detailed_use_classes
            else properties.get("use_class", "unclassified")
        )
    filter_payload = {
        "use_class": use_class,
        "floor_operator": floor_operator,
        "floor_value": floor_value,
        "floor_max": floor_max,
        "maximum_floor_confidence": maximum_floor_confidence,
        "street_id": street_id,
        "road_buffer_m": road_buffer_m,
        "property_match_status": property_match_status,
        "scope": "selected street" if street_id else "official study area",
    }
    response = {
        "operation": "filter_classified_building_footprints",
        "data_sources": [
            "Open Buildings footprint geometry",
            "saved Street View facade observations",
        ],
        "filters": filter_payload,
        "counts": {
            "matching_footprints": len(features),
            "classified_footprints": sum(
                int(overlay.get("counts", {}).get(item, 0))
                for item in ("residential", "commercial", "mixed_use", "other")
            ),
        },
        "geojson": {
            "type": "FeatureCollection",
            "features": [*features, *([buffer_feature] if buffer_feature else [])],
        },
        "map_actions": [
            {"type": "set_building_use_filter", "value": use_class},
            {"type": "fit_bounds", "target": "analysis_geojson"},
        ],
        "charts": [],
        "tables": [{
            "title": f"{use_class.replace('_', ' ').title()} footprint results",
            "rows": [feature["properties"] for feature in features[:200]],
        }],
        "property_comparison": {
            "requested": property_match_status != "any",
            "authoritative_records_available": property_records_available,
        },
        "limitations": [
            "Polygons are Open Buildings footprint geometry, not surveyed property boundaries.",
            "Use classes are inferred from saved facade observations projected along view rays.",
            "Unclassified footprints are not evidence of a particular building use.",
        ] + ([
            "Authoritative property records are not connected, so unmatched status cannot be calculated."
        ] if property_match_status != "any" else []),
        "followups": ["Select a polygon to inspect its supporting observation."],
    }
    return _save_analysis(
        conversation_id=conversation_id, user_id=user_id,
        operation=response["operation"], request=response["filters"], response=response,
    )


def analyze_asset_intervals(
    *, conversation_id: str, user_id: str, street_id: str,
    asset_type: str, threshold_m: float,
) -> dict:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH road_lines AS (
                    SELECT r.id AS road_id,
                           ST_LineMerge(ST_UnaryUnion(r.geometry)) AS geom
                    FROM resolved_street_roads rsr
                    JOIN roads r ON r.id = rsr.road_id
                    WHERE rsr.street_id = %s
                ), verified AS (
                    SELECT DISTINCT ON (a.canonical_object_id)
                           a.observation_id, a.road_id, a.canonical_object_id,
                           c.geom AS asset_geom, rl.geom AS road_geom
                    FROM ai_observations a
                    JOIN urban_observations u USING (observation_id)
                    JOIN canonical_objects c USING (canonical_object_id)
                    JOIN road_lines rl ON rl.road_id = a.road_id
                    WHERE a.street_id = %s AND u.asset_type = %s
                      AND c.metadata @> '{"location_verified": true}'::jsonb
                      AND GeometryType(c.geom) = 'POINT'
                    ORDER BY a.canonical_object_id, a.confidence DESC, a.observation_id
                ), located AS (
                    SELECT *, ST_LineLocatePoint(road_geom, asset_geom) AS fraction
                    FROM verified WHERE GeometryType(road_geom) = 'LINESTRING'
                ), sequenced AS (
                    SELECT *, LAG(fraction) OVER (PARTITION BY road_id ORDER BY fraction) AS previous_fraction
                    FROM located
                )
                SELECT observation_id, road_id, canonical_object_id, fraction,
                       CASE WHEN previous_fraction IS NULL THEN NULL ELSE
                           ST_Length(ST_LineSubstring(ST_Transform(road_geom, %s), previous_fraction, fraction))
                       END AS interval_m,
                       ST_AsGeoJSON(asset_geom)::jsonb,
                       CASE WHEN previous_fraction IS NULL THEN NULL ELSE
                           ST_AsGeoJSON(ST_Transform(ST_LineSubstring(
                               ST_Transform(road_geom, %s), previous_fraction, fraction
                           ), 4326))::jsonb
                       END AS interval_geometry
                FROM sequenced ORDER BY road_id, fraction
                """,
                (street_id, street_id, asset_type, METRIC_SRID, METRIC_SRID),
            )
            rows = cursor.fetchall()
            cursor.execute(
                """
                SELECT COUNT(*) FROM ai_observations a
                JOIN urban_observations u USING (observation_id)
                WHERE a.street_id = %s AND u.asset_type = %s
                """, (street_id, asset_type),
            )
            observed_count = int(cursor.fetchone()[0])
    intervals = [
        {"road_id": row[1], "from_sequence": index, "interval_m": round(float(row[4]), 1),
         "exceeds_threshold": float(row[4]) > threshold_m}
        for index, row in enumerate(rows) if row[4] is not None
    ]
    gaps = [item for item in intervals if item["exceeds_threshold"]]
    response = {
        "operation": "analyze_asset_intervals",
        "data_sources": ["saved urban observations", "human-verified canonical coordinates", "OSM road geometry"],
        "filters": {"street_id": street_id, "asset_type": asset_type, "threshold_m": threshold_m},
        "counts": {
            "saved_observations": observed_count,
            "verified_unique_positions": len(rows),
            "measured_intervals": len(intervals),
            "intervals_over_threshold": len(gaps),
        },
        "geojson": _collection([
            _feature(row[5], {"observation_id": row[0], "asset_type": asset_type,
                              "location_basis": "human_verified_canonical"})
            for row in rows
        ] + [
            _feature(row[6], {"road_id": row[1], "interval_m": round(float(row[4]), 1),
                              "classification": "measured_interval_over_threshold"})
            for row in rows if row[4] is not None and float(row[4]) > threshold_m
        ]),
        "map_actions": [{"type": "fit_bounds", "target": "analysis_geojson"}],
        "charts": [{"type": "bar", "title": "Measured intervals", "rows": [
            {"label": f"Road {item['road_id']} interval {index + 1}", "value": item["interval_m"]}
            for index, item in enumerate(intervals)
        ]}],
        "tables": [{"title": "Intervals over threshold", "rows": gaps}],
        "intervals": intervals,
        "limitations": [
            "Only human-verified canonical asset coordinates are used for spacing.",
            "An interval over the threshold is a review candidate, not proof that an asset is absent.",
            "Street endpoints and unobserved coverage cannot be classified as gaps from saved detections alone.",
        ],
        "evidence_status": "sufficient_for_interval_review" if len(rows) >= 2 else "insufficient_verified_positions",
        "followups": ["Review Street View coverage before planning a field verification visit."],
    }
    return _save_analysis(
        conversation_id=conversation_id, user_id=user_id,
        operation="analyze_asset_intervals", request=response["filters"], response=response,
    )


def create_floor_review_queue(
    *, conversation_id: str, user_id: str, maximum_confidence: float,
    street_id: str | None,
) -> dict:
    analysis = analyze_building_observations(
        conversation_id=conversation_id, user_id=user_id, street_id=street_id,
        building_use=None, minimum_floors=0,
        maximum_floor_confidence=maximum_confidence, property_comparison=False,
        road_buffer_m=None,
    )
    records = analysis["records"]
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            for record in records:
                cursor.execute(
                    """
                    INSERT INTO assistant_review_tasks (
                        task_type, observation_id, source_analysis_id,
                        predicted_value, confidence, evidence, created_by
                    ) VALUES ('building_floor_prediction', %s, %s, %s::jsonb, %s, %s::jsonb, %s)
                    ON CONFLICT (task_type, observation_id) DO UPDATE SET
                        source_analysis_id = EXCLUDED.source_analysis_id,
                        predicted_value = EXCLUDED.predicted_value,
                        confidence = EXCLUDED.confidence,
                        evidence = EXCLUDED.evidence,
                        updated_at = NOW()
                    """,
                    (record["observation_id"], analysis["analysis_id"],
                     json.dumps({"visible_floors": record["visible_floors"]}),
                     record["floor_confidence"],
                     json.dumps({"street_id": record["street_id"]}), user_id),
                )
            cursor.execute(
                """
                SELECT review_task_id, observation_id, status, predicted_value,
                       confidence, evidence, created_at
                FROM assistant_review_tasks
                WHERE task_type = 'building_floor_prediction'
                  AND observation_id = ANY(%s)
                ORDER BY confidence NULLS FIRST, review_task_id
                """, ([item["observation_id"] for item in records] or [0],),
            )
            tasks = cursor.fetchall()
    queue = [{
        "review_task_id": row[0], "observation_id": row[1], "status": row[2],
        "predicted_value": row[3], "confidence": row[4], "evidence": row[5],
        "created_at": row[6].isoformat(),
    } for row in tasks]
    analysis["operation"] = "create_floor_review_queue"
    analysis["review_queue"] = {"task_type": "building_floor_prediction", "count": len(queue), "tasks": queue}
    analysis["counts"]["review_tasks"] = len(queue)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE assistant_spatial_analyses
                SET operation = 'create_floor_review_queue', response = %s::jsonb,
                    updated_at = NOW()
                WHERE analysis_id = %s AND user_id = %s
                """, (json.dumps(analysis), analysis["analysis_id"], user_id),
            )
    return analysis


def measure_spatial_object(*, conversation_id: str, user_id: str, street_id: str) -> dict:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.display_name, COUNT(r.id),
                       ST_Length(ST_UnaryUnion(ST_Collect(ST_Transform(r.geometry, %s)))) AS length_m,
                       ST_AsGeoJSON(ST_UnaryUnion(ST_Collect(r.geometry)))::jsonb
                FROM resolved_streets s
                JOIN resolved_street_roads rsr ON rsr.street_id = s.street_id
                JOIN roads r ON r.id = rsr.road_id
                WHERE s.street_id = %s GROUP BY s.display_name
                """, (METRIC_SRID, street_id),
            )
            row = cursor.fetchone()
    if not row:
        raise ValueError("street_id was not found")
    response = {
        "operation": "measure_street_length", "data_sources": ["OSM road geometry"],
        "filters": {"street_id": street_id},
        "counts": {"road_segments": row[1]},
        "measurements": {"length_m": round(float(row[2]), 1)},
        "geojson": _collection([_feature(row[3], {"street_id": street_id, "display_name": row[0]})]),
        "map_actions": [{"type": "fit_bounds", "target": "analysis_geojson"}],
        "charts": [], "tables": [],
        "limitations": ["Length follows stored OSM centerline geometry and is not a cadastral survey."],
        "followups": [],
    }
    return _save_analysis(conversation_id=conversation_id, user_id=user_id,
                          operation="measure_street_length", request=response["filters"], response=response)


def list_floor_review_tasks(*, user_id: str, status: str | None = None, limit: int = 200) -> list[dict]:
    filters = ["created_by = %s", "task_type = 'building_floor_prediction'"]
    parameters: list[Any] = [user_id]
    if status:
        filters.append("status = %s")
        parameters.append(status)
    parameters.append(limit)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT review_task_id, observation_id, status, predicted_value,
                       confidence, evidence, decision, created_at, reviewed_at
                FROM assistant_review_tasks
                WHERE {' AND '.join(filters)}
                ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END,
                         confidence NULLS FIRST, review_task_id
                LIMIT %s
                """, parameters,
            )
            rows = cursor.fetchall()
    return [{
        "review_task_id": row[0], "observation_id": row[1], "status": row[2],
        "predicted_value": row[3], "confidence": row[4], "evidence": row[5],
        "decision": row[6], "created_at": row[7].isoformat(),
        "reviewed_at": row[8].isoformat() if row[8] else None,
    } for row in rows]


def decide_floor_review_task(
    *, user_id: str, review_task_id: int, status: str,
    corrected_visible_floors: int | None, notes: str,
) -> dict:
    if status == "corrected" and corrected_visible_floors is None:
        raise ValueError("corrected_visible_floors is required for a corrected decision")
    decision = {"notes": notes}
    if corrected_visible_floors is not None:
        decision["corrected_visible_floors"] = corrected_visible_floors
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE assistant_review_tasks
                SET status = %s, decision = %s::jsonb, reviewed_by = %s,
                    reviewed_at = NOW(), updated_at = NOW()
                WHERE review_task_id = %s AND created_by = %s
                  AND task_type = 'building_floor_prediction'
                RETURNING review_task_id, observation_id, status, predicted_value,
                          confidence, decision, reviewed_at
                """,
                (status, json.dumps(decision), user_id, review_task_id, user_id),
            )
            row = cursor.fetchone()
    if not row:
        raise ValueError("Review task was not found")
    return {
        "review_task_id": row[0], "observation_id": row[1], "status": row[2],
        "predicted_value": row[3], "confidence": row[4], "decision": row[5],
        "reviewed_at": row[6].isoformat(),
    }
