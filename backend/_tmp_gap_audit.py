import json

from database import get_database_connection
from services.streetview_service import get_streetview_coverage_collection


coverage = get_streetview_coverage_collection()

with get_database_connection() as connection:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH current_coverage AS (
                SELECT
                    (feature->'properties'->>'road_id')::integer AS road_id,
                    ST_UnaryUnion(ST_Collect(
                        ST_SetSRID(ST_GeomFromGeoJSON(feature->'geometry'), 4326)
                    )) AS geometry
                FROM jsonb_array_elements(%s::jsonb->'features') AS feature
                GROUP BY (feature->'properties'->>'road_id')::integer
            ),
            components AS (
                SELECT
                    road.id AS road_id,
                    road.logical_street_number,
                    dump.path[1] AS component_index,
                    dump.geom::geometry(LineString, 4326) AS geometry
                FROM roads AS road
                CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
                WHERE road.selected_for_analysis
                  AND road.logical_street_number IS NOT NULL
            ),
            latest_samples AS (
                SELECT DISTINCT ON (
                    sample.road_id,
                    COALESCE(sample.component_index, -1),
                    COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                    ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                    ROUND(ST_Y(sample.sample_geometry)::numeric, 6)
                )
                    sample.*,
                    CASE
                        WHEN sample.availability = 'available'
                         AND sample.status_detail = 'OK_ASSOCIATED_V3'
                         AND sample.panorama_geometry IS NOT NULL
                         AND ST_Distance(
                            sample.sample_geometry::geography,
                            sample.panorama_geometry::geography
                         ) <= 10
                            THEN 'available'
                        WHEN sample.availability = 'unavailable'
                         AND sample.status_detail IN (
                            'ZERO_RESULTS_V2', 'NOT_FOUND_V2',
                            'ZERO_RESULTS_V3', 'NOT_FOUND_V3',
                            'REJECTED_NEARBY_ROAD_V3'
                         )
                            THEN 'unavailable'
                        ELSE 'unresolved'
                    END AS coverage_status
                FROM streetview_samples AS sample
                JOIN roads AS road ON road.id = sample.road_id
                WHERE road.selected_for_analysis
                  AND road.logical_street_number IS NOT NULL
                ORDER BY
                    sample.road_id,
                    COALESCE(sample.component_index, -1),
                    COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                    ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                    ROUND(ST_Y(sample.sample_geometry)::numeric, 6),
                    sample.checked_at DESC
            ),
            located AS (
                SELECT
                    sample.road_id,
                    component.logical_street_number,
                    component.component_index,
                    component.geometry,
                    COALESCE(
                        sample.measure_fraction,
                        ST_LineLocatePoint(component.geometry, sample.sample_geometry)
                    ) AS measure_fraction,
                    sample.coverage_status
                FROM latest_samples AS sample
                CROSS JOIN LATERAL (
                    SELECT candidate.*
                    FROM components AS candidate
                    WHERE candidate.road_id = sample.road_id
                      AND (
                        sample.component_index IS NULL
                        OR candidate.component_index = sample.component_index
                      )
                    ORDER BY ST_Distance(
                        candidate.geometry::geography,
                        sample.sample_geometry::geography
                    )
                    LIMIT 1
                ) AS component
            ),
            ordered AS (
                SELECT
                    located.*,
                    LEAD(measure_fraction) OVER checkpoint_order AS next_fraction,
                    LEAD(coverage_status) OVER checkpoint_order AS next_status
                FROM located
                WINDOW checkpoint_order AS (
                    PARTITION BY road_id, component_index
                    ORDER BY measure_fraction
                )
            ),
            pairs AS (
                SELECT
                    road_id,
                    logical_street_number,
                    component_index,
                    measure_fraction,
                    next_fraction,
                    coverage_status,
                    next_status,
                    ST_LineSubstring(
                        geometry,
                        LEAST(measure_fraction, next_fraction),
                        GREATEST(measure_fraction, next_fraction)
                    ) AS geometry
                FROM ordered
                WHERE next_fraction IS NOT NULL
                  AND next_fraction - measure_fraction > 0.000000001
            ),
            measured AS (
                SELECT
                    pair.*,
                    ST_Length(pair.geometry::geography) AS length_m,
                    ST_Length(
                        ST_Difference(
                            ST_Transform(pair.geometry, 32643),
                            ST_Buffer(
                                ST_Transform(
                                    COALESCE(
                                        current.geometry,
                                        ST_GeomFromText('LINESTRING EMPTY', 4326)
                                    ),
                                    32643
                                ),
                                0.25
                            )
                        )
                    ) AS uncovered_m
                FROM pairs AS pair
                LEFT JOIN current_coverage AS current USING (road_id)
            )
            SELECT
                road_id,
                logical_street_number,
                component_index,
                measure_fraction,
                next_fraction,
                coverage_status,
                next_status,
                ROUND(length_m::numeric, 2),
                ROUND(uncovered_m::numeric, 2)
            FROM measured
            WHERE coverage_status = 'available'
              AND next_status = 'available'
              AND uncovered_m > 0.25
            ORDER BY logical_street_number, road_id, component_index, measure_fraction
            """,
            (json.dumps(coverage),),
        )
        suspicious = cursor.fetchall()

        cursor.execute(
            """
            WITH components AS (
                SELECT road.id AS road_id, road.logical_street_number,
                       dump.path[1] AS component_index,
                       dump.geom::geometry(LineString, 4326) AS geometry
                FROM roads AS road
                CROSS JOIN LATERAL ST_Dump(road.geometry) AS dump
                WHERE road.selected_for_analysis
                  AND road.logical_street_number IS NOT NULL
            ),
            latest AS (
                SELECT DISTINCT ON (
                    sample.road_id,
                    COALESCE(sample.component_index, -1),
                    COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                    ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                    ROUND(ST_Y(sample.sample_geometry)::numeric, 6)
                ) sample.*
                FROM streetview_samples AS sample
                JOIN roads AS road ON road.id = sample.road_id
                WHERE road.selected_for_analysis
                  AND road.logical_street_number IS NOT NULL
                ORDER BY sample.road_id,
                    COALESCE(sample.component_index, -1),
                    COALESCE(ROUND(sample.measure_fraction::numeric, 9), -1),
                    ROUND(ST_X(sample.sample_geometry)::numeric, 6),
                    ROUND(ST_Y(sample.sample_geometry)::numeric, 6),
                    sample.checked_at DESC
            )
            SELECT
                COUNT(*),
                COUNT(*) FILTER (
                    WHERE availability = 'available'
                      AND status_detail = 'OK_ASSOCIATED_V3'
                      AND panorama_geometry IS NOT NULL
                      AND ST_Distance(
                        sample_geometry::geography,
                        panorama_geometry::geography
                      ) <= 10
                ),
                COUNT(*) FILTER (
                    WHERE availability = 'unavailable'
                      AND status_detail IN (
                        'ZERO_RESULTS_V2', 'NOT_FOUND_V2',
                        'ZERO_RESULTS_V3', 'NOT_FOUND_V3',
                        'REJECTED_NEARBY_ROAD_V3'
                      )
                ),
                COUNT(*) FILTER (
                    WHERE NOT (
                        availability = 'available'
                        AND status_detail = 'OK_ASSOCIATED_V3'
                        AND panorama_geometry IS NOT NULL
                        AND ST_Distance(
                            sample_geometry::geography,
                            panorama_geometry::geography
                        ) <= 10
                    )
                    AND NOT (
                        availability = 'unavailable'
                        AND status_detail IN (
                            'ZERO_RESULTS_V2', 'NOT_FOUND_V2',
                            'ZERO_RESULTS_V3', 'NOT_FOUND_V3',
                            'REJECTED_NEARBY_ROAD_V3'
                        )
                    )
                )
            FROM latest
            """
        )
        counts = cursor.fetchone()

print(json.dumps({
    "current_feature_count": len(coverage["features"]),
    "current_length_m": round(sum(
        feature["properties"]["length_m"] for feature in coverage["features"]
    ), 2),
    "active_checkpoint_counts": {
        "total": counts[0],
        "available": counts[1],
        "unavailable": counts[2],
        "unresolved": counts[3],
    },
    "suspicious_pair_count": len(suspicious),
    "suspicious_uncovered_m": round(sum(float(row[8]) for row in suspicious), 2),
    "suspicious_pairs": [
        {
            "road_id": row[0],
            "corridor": f"LS-{row[1]:02d}",
            "component": row[2],
            "start_fraction": round(float(row[3]), 9),
            "end_fraction": round(float(row[4]), 9),
            "statuses": [row[5], row[6]],
            "pair_length_m": float(row[7]),
            "uncovered_m": float(row[8]),
        }
        for row in suspicious
    ],
}, indent=2))
