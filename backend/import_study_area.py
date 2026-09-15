from services.study_area_service import import_official_study_area


if __name__ == "__main__":
    study_area_id = import_official_study_area()
    print(f"Official study area imported successfully (id={study_area_id}).")
