import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import open_database_pool
from services.osm_transport_corridor_service import refresh_osm_transport_snapshot


if __name__ == "__main__":
    open_database_pool()
    print(refresh_osm_transport_snapshot())
