from services.streetview_service import ensure_streetview_schema


if __name__ == "__main__":
    ensure_streetview_schema()
    print("Street View metadata schema is ready.")
