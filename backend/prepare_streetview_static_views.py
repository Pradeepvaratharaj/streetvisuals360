import argparse
import json

from schemas.streetview_static_preparation import StaticViewConfiguration
from services.streetview_static_preparation_service import prepare_static_view_dry_run


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Preview deterministic Street View Static API view specifications. "
            "This command makes no API requests and creates no scheduler jobs."
        )
    )
    parser.add_argument("--max-views-per-panorama", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=640)
    parser.add_argument("--pitch", type=float, default=0)
    parser.add_argument("--fov", type=float, default=90)
    parser.add_argument("--preview-limit", type=int, default=10)
    return parser.parse_args()


def main() -> None:
    args = _arguments()
    if args.preview_limit < 0:
        raise SystemExit("--preview-limit must be zero or greater")
    configuration = StaticViewConfiguration(
        width=args.width,
        height=args.height,
        pitch=args.pitch,
        field_of_view=args.fov,
        max_views_per_panorama=args.max_views_per_panorama,
        batch_size=args.batch_size,
    )
    report = prepare_static_view_dry_run(configuration=configuration)
    payload = report.model_dump(mode="json")
    payload["views"] = payload["views"][: args.preview_limit]
    payload["previewed_view_count"] = len(payload["views"])
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
