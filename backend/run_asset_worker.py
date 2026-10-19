"""Explicit local worker for an existing batch. Inspection is the default."""
import argparse
import json
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Callable

from database import get_database_connection
from services.authorized_imagery_service import GoogleStreetViewStaticApiAdapter
from services.urban_asset_analysis_service import UrbanAssetBatchWorker


def run_bounded_jobs(
    job_ids: list[int],
    *,
    max_jobs: int,
    concurrency: int,
    continue_on_failure: bool,
    worker_factory: Callable[[int], UrbanAssetBatchWorker],
    on_result: Callable[[object], None],
) -> list[object]:
    if max_jobs <= 0 or not 1 <= concurrency <= min(max_jobs, 16):
        raise ValueError("concurrency must be between 1 and min(max_jobs, 16)")
    results = []
    launched = 0
    stop_scheduling = False
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        pending: dict[Future, int] = {}

        def submit() -> None:
            nonlocal launched
            worker_index = launched
            launched += 1
            worker = worker_factory(worker_index)
            pending[executor.submit(worker.run_one, job_ids=job_ids)] = worker_index

        for _ in range(min(concurrency, max_jobs)):
            submit()
        while pending:
            current = list(pending)
            for future in as_completed(current):
                pending.pop(future)
                result = future.result()
                results.append(result)
                on_result(result)
                if result.status == "idle":
                    stop_scheduling = True
                elif result.status != "completed" and not continue_on_failure:
                    stop_scheduling = True
                if not stop_scheduling and launched < max_jobs:
                    submit()
    return results


def batch_jobs(run_id, intelligence_type):
    with get_database_connection() as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        row = connection.execute(
            "SELECT intelligence_type,target_type,processing_metadata FROM analysis_runs WHERE run_id=%s",
            (run_id,),
        ).fetchone()
        if not row or row[0] != intelligence_type or row[1] != 'street':
            raise ValueError('Select an existing street batch; area batches use the area worker')
        linked = row[2].get('street_job_ids', [])
        return connection.execute(
            'SELECT job_id,status FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s OR job_id=ANY(%s) ORDER BY job_id',
            (run_id, linked),
        ).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', type=int, required=True)
    parser.add_argument(
        '--intelligence-type',
        choices=('urban', 'building'),
        default='urban',
        help='Street analysis domain (default: urban)',
    )
    parser.add_argument('--max-jobs', type=int, default=1)
    parser.add_argument('--concurrency', type=int, default=1)
    parser.add_argument(
        '--continue-on-failure', action='store_true',
        help='Continue claiming other capped jobs after an individual failure',
    )
    parser.add_argument(
        '--include-paused-run', action='store_true',
        help='Explicitly claim only this run even while its global pause remains set',
    )
    parser.add_argument('--execute', action='store_true', help='Explicitly process jobs; may make billable image requests')
    args = parser.parse_args()
    if args.run_id <= 0 or args.max_jobs <= 0:
        parser.error('run-id and max-jobs must be positive')
    if not 1 <= args.concurrency <= min(args.max_jobs, 16):
        parser.error('concurrency must be between 1 and min(max-jobs, 16)')
    jobs = batch_jobs(args.run_id, args.intelligence_type)
    print(json.dumps({'run_id': args.run_id, 'statuses': dict(Counter(status for _, status in jobs)),
                      'mode': 'execute' if args.execute else 'read_only'}))
    if not args.execute:
        return
    # Uses all existing configuration, authorization, scope and quota gates.
    # Validate the model before the worker can request paid imagery.
    from services.street_batch_analysis_service import load_configured_google_authorization
    load_configured_google_authorization()
    if args.intelligence_type == 'urban':
        from routers.area_analysis import require_live_configuration
        require_live_configuration()
    else:
        from services.nova_lite_inference_service import get_nova_lite_inference_service
        get_nova_lite_inference_service().validate_configuration()
    ids = [job_id for job_id, _ in jobs]
    def emit(result):
        print(json.dumps({'job_id': result.job_id, 'status': result.status,
                          'reason_code': result.reason_code,
                          'observations' if args.intelligence_type == 'building' else 'detections':
                              result.detection_count}))

    run_bounded_jobs(
        ids,
        max_jobs=args.max_jobs,
        concurrency=args.concurrency,
        continue_on_failure=args.continue_on_failure,
        worker_factory=lambda worker_index: UrbanAssetBatchWorker(
            f'local-street-{args.run_id}-{worker_index}',
            GoogleStreetViewStaticApiAdapter(),
            allow_paused_run_id=args.run_id if args.include_paused_run else None,
        ),
        on_result=emit,
    )


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Never print exception URLs, credentials, or image contents.
        print(json.dumps({'status': 'blocked', 'error_type': type(error).__name__}))
        raise SystemExit(1) from None
