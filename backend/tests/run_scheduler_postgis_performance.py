import json
import time
from concurrent.futures import ThreadPoolExecutor

from schemas.urban_asset_analysis import UrbanAssetJobCreate
from services.urban_asset_analysis_service import (
    claim_next_analysis_job,
    create_or_get_analysis_job,
)
from tests.scheduler_postgis_harness import (
    apply_scheduler_test_schema,
    clear_scheduler_test_data,
    scheduler_test_connection,
)


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"
PANORAMA_COUNT = 1240
VIEWS_PER_PANORAMA = 2
WORKERS = 8


def seed_foundation() -> tuple[int, str, int, int, int]:
    with scheduler_test_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO study_areas (
                    townname, ward_lgd_name, state, zone, geometry, data_source
                ) VALUES (
                    'Performance Town', 'Performance Ward', 'Test State', 'Test Zone',
                    ST_Multi(ST_MakeEnvelope(76.9, 10.9, 77.1, 11.1, 4326)),
                    'FARMWISEAI_PROVIDED'
                )
                """
            )
            cursor.execute(
                """
                INSERT INTO roads (source_id, name, highway, geometry)
                VALUES (
                    9001, 'Performance Road', 'residential',
                    ST_GeomFromText('LINESTRING(76.98 11.03, 76.99 11.03)', 4326)
                ) RETURNING id
                """
            )
            road_id = cursor.fetchone()[0]
            street_id = "performance-street"
            cursor.execute(
                """
                INSERT INTO resolved_streets (
                    street_id, display_name, normalized_name,
                    resolution_source, resolution_confidence
                ) VALUES (%s, 'Performance Road', 'performance road', 'osm', 1)
                """,
                (street_id,),
            )
            cursor.execute(
                """
                INSERT INTO resolved_street_roads (
                    street_id, road_id, match_method, match_score
                ) VALUES (%s, %s, 'osm_name', 1)
                """,
                (street_id, road_id),
            )
            cursor.execute(
                """
                INSERT INTO streetview_samples (
                    road_id, sample_index, sample_geometry, panorama_id,
                    panorama_geometry, availability, status_detail
                ) VALUES (
                    %s, 0, ST_SetSRID(ST_MakePoint(76.985, 11.03), 4326),
                    'performance-pano',
                    ST_SetSRID(ST_MakePoint(76.985, 11.03), 4326),
                    'available', 'OK_ASSOCIATED_V3'
                ) RETURNING id
                """,
                (road_id,),
            )
            checkpoint_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO ai_models (
                    model_name, model_version, provider, model_type, metadata
                ) VALUES (
                    'yolo11m-urban-assets', 'yolo11m_v1', 'performance-fixture',
                    'object_detection', %s::jsonb
                ) RETURNING model_id
                """,
                (json.dumps({"artifact_sha256": MODEL_SHA}),),
            )
            model_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO analysis_runs (
                    intelligence_type, target_type, target_reference, status,
                    processing_metadata
                ) VALUES (
                    'urban', 'study_area', 'scheduler-performance', 'running',
                    '{"isolated_performance_test":true}'::jsonb
                ) RETURNING run_id
                """
            )
            run_id = cursor.fetchone()[0]
    return road_id, street_id, checkpoint_id, model_id, run_id


def main() -> None:
    apply_scheduler_test_schema()
    clear_scheduler_test_data()
    road_id, street_id, checkpoint_id, model_id, run_id = seed_foundation()
    payloads = []
    for panorama_index in range(PANORAMA_COUNT):
        for heading in (0.0, 180.0):
            payloads.append(
                UrbanAssetJobCreate(
                    analysis_run_id=run_id,
                    model_id=model_id,
                    checkpoint_sample_id=checkpoint_id,
                    source_provider="synthetic-performance-provider",
                    source_image_identifier=f"synthetic-pano-{panorama_index:04d}",
                    view_identifier=f"heading-{int(heading)}",
                    camera_location={"latitude": 11.03, "longitude": 76.985},
                    heading=heading,
                    pitch=0,
                    field_of_view=90,
                    model_version="yolo11m_v1",
                    model_sha256=MODEL_SHA,
                    inference_config_version="performance-v1",
                    confidence_threshold=0.25,
                    road_id=road_id,
                    street_id=street_id,
                    source_authorization_reference="SYNTHETIC-PERFORMANCE-AUTH",
                    source_metadata={"synthetic": True},
                )
            )

    def create(payload):
        return create_or_get_analysis_job(
            payload, connection_factory=scheduler_test_connection
        )[1]

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        first_results = list(executor.map(create, payloads))
    insert_seconds = time.perf_counter() - started

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        duplicate_results = list(executor.map(create, payloads))
    duplicate_seconds = time.perf_counter() - started

    with scheduler_test_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                EXPLAIN (FORMAT JSON)
                SELECT job_id FROM urban_asset_analysis_jobs
                WHERE status='pending'
                ORDER BY job_id LIMIT 1
                """
            )
            query_plan = cursor.fetchone()[0][0]["Plan"]

    def plan_indexes(node):
        indexes = []
        if node.get("Index Name"):
            indexes.append(node["Index Name"])
        for child in node.get("Plans", []):
            indexes.extend(plan_indexes(child))
        return indexes

    def claim_worker(worker_number):
        count = 0
        while True:
            claim = claim_next_analysis_job(
                f"performance-worker-{worker_number}",
                lease_seconds=300,
                connection_factory=scheduler_test_connection,
            )
            if claim is None:
                return count
            count += 1

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        claimed_per_worker = list(executor.map(claim_worker, range(WORKERS)))
    claim_seconds = time.perf_counter() - started

    with scheduler_test_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status, COUNT(*) FROM urban_asset_analysis_jobs GROUP BY status"
            )
            statuses = dict(cursor.fetchall())

    report = {
        "isolated_synthetic_test": True,
        "panorama_count": PANORAMA_COUNT,
        "views_per_panorama": VIEWS_PER_PANORAMA,
        "job_count": len(payloads),
        "workers": WORKERS,
        "inserted_jobs": sum(first_results),
        "duplicate_jobs_inserted": sum(duplicate_results),
        "insert_seconds": round(insert_seconds, 3),
        "insert_jobs_per_second": round(len(payloads) / insert_seconds, 2),
        "duplicate_check_seconds": round(duplicate_seconds, 3),
        "claimed_jobs": sum(claimed_per_worker),
        "claim_seconds": round(claim_seconds, 3),
        "claim_jobs_per_second": round(len(payloads) / claim_seconds, 2),
        "claimed_per_worker": claimed_per_worker,
        "final_status_counts": statuses,
        "explain_top_node": query_plan["Node Type"],
        "explain_indexes": plan_indexes(query_plan),
        "api_requests": 0,
        "inference_runs": 0,
    }
    print(json.dumps(report, indent=2))
    clear_scheduler_test_data()


if __name__ == "__main__":
    main()
