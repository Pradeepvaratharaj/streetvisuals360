from services.road_import_service import import_osm_roads


if __name__ == "__main__":
    result = import_osm_roads()
    print("OpenStreetMap road import completed.")
    for key, value in result.items():
        print(f"{key}: {value}")
