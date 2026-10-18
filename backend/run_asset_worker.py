"""Explicit local worker for an existing batch. Inspection is the default."""
import argparse
import json
from collections import Counter

from database import get_database_connection
from services.authorized_imagery_service import GoogleStreetViewStaticApiAdapter
from services.urban_asset_analysis_service import UrbanAssetBatchWorker


def batch_jobs(run_id):
    with get_database_connection() as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        row = connection.execute(
            "SELECT target_type,processing_metadata FROM analysis_runs WHERE run_id=%s AND intelligence_type='urban'",
            (run_id,),
        ).fetchone()
        if not row or row[0] != 'street':
            raise ValueError('Select an existing street batch; area batches use the area worker')
        linked = row[1].get('street_job_ids', [])
        return connection.execute(
            'SELECT job_id,status FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s OR job_id=ANY(%s) ORDER BY job_id',
            (run_id, linked),
        ).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', type=int, required=True)
    parser.add_argument('--max-jobs', type=int, default=1)
    parser.add_argument('--execute', action='store_true', help='Explicitly process jobs; may make billable image requests')
    args = parser.parse_args()
    if args.run_id <= 0 or args.max_jobs <= 0:
        parser.error('run-id and max-jobs must be positive')
    jobs = batch_jobs(args.run_id)
    print(json.dumps({'run_id': args.run_id, 'statuses': dict(Counter(status for _, status in jobs)),
                      'mode': 'execute' if args.execute else 'read_only'}))
    if not args.execute:
        return
    # Uses all existing configuration, authorization, scope and quota gates.
    # Validate the model before the worker can request paid imagery.
    from routers.area_analysis import require_live_configuration
    from services.street_batch_analysis_service import load_configured_google_authorization
    require_live_configuration()
    load_configured_google_authorization()
    worker = UrbanAssetBatchWorker(f'local-street-{args.run_id}', GoogleStreetViewStaticApiAdapter())
    ids = [job_id for job_id, _ in jobs]
    for _ in range(args.max_jobs):
        result = worker.run_one(job_ids=ids)
        print(json.dumps({'job_id': result.job_id, 'status': result.status,
                          'reason_code': result.reason_code, 'detections': result.detection_count}))
        if result.status != 'completed':
            break


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Never print exception URLs, credentials, or image contents.
        print(json.dumps({'status': 'blocked', 'error_type': type(error).__name__}))
        raise SystemExit(1) from None
