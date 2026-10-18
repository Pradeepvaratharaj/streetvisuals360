"""Plan or execute a capped Nova Lite-only backfill for completed area views."""

import argparse
import json
import sys

from services.nova_lite_backfill_service import (
    DEFAULT_PANORAMAS,
    MAX_PANORAMAS,
    NovaLiteBackfillError,
    execute_nova_lite_backfill,
    plan_nova_lite_backfill,
    schedule_nova_lite_backfill,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run-id", type=int, required=True)
    parser.add_argument("--exclude-run-id", type=int, default=485)
    parser.add_argument("--max-panoramas", type=int, default=DEFAULT_PANORAMAS)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Schedule and run Nova-only inference; may make billable API calls",
    )
    args = parser.parse_args()
    if (
        args.source_run_id <= 0
        or args.exclude_run_id <= 0
        or args.exclude_run_id == args.source_run_id
        or not 1 <= args.max_panoramas <= MAX_PANORAMAS
    ):
        parser.error(f"source-run-id must be positive and max-panoramas must be 1-{MAX_PANORAMAS}")

    if not args.execute:
        plan = plan_nova_lite_backfill(
            args.source_run_id,
            args.max_panoramas,
            exclude_run_id=args.exclude_run_id,
        )
        print(json.dumps({key: value for key, value in plan.items() if not key.startswith("_")}))
        return

    scheduled = schedule_nova_lite_backfill(
        args.source_run_id,
        args.max_panoramas,
        exclude_run_id=args.exclude_run_id,
    )
    print(
        json.dumps(
            {
                "status": "scheduled",
                "run_id": scheduled["run_id"],
                **scheduled["plan"],
            }
        ),
        flush=True,
    )
    result = execute_nova_lite_backfill(scheduled["run_id"])
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (NovaLiteBackfillError, OSError, ValueError) as error:
        print(
            json.dumps({"status": "blocked", "error_type": type(error).__name__}),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
