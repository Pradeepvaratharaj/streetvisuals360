from pathlib import Path

from database import get_database_connection


MIGRATION_PATH = (
    Path(__file__).resolve().parent
    / "migrations"
    / "003_urban_asset_analysis_jobs.sql"
)


def apply_urban_asset_analysis_migration() -> None:
    migration = MIGRATION_PATH.read_text(encoding="utf-8")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(migration)


if __name__ == "__main__":
    apply_urban_asset_analysis_migration()
    print("Urban asset analysis scheduler schema is ready. No jobs or inference were run.")
