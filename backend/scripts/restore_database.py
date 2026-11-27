"""Restore a PostgreSQL custom-format backup into an empty deployment database.

This script is intended for an explicitly started one-off ECS task. It refuses
to restore over an existing application schema and never prints credentials.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import boto3
import psycopg


REQUIRED_ENV = (
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DATABASE_BACKUP_BUCKET",
    "DATABASE_BACKUP_KEY",
)


def required_environment() -> dict[str, str]:
    values = {name: os.getenv(name, "").strip() for name in REQUIRED_ENV}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")
    return values


def assert_empty_database(config: dict[str, str]) -> None:
    with psycopg.connect(
        host=config["DB_HOST"],
        port=config["DB_PORT"],
        dbname=config["DB_NAME"],
        user=config["DB_USER"],
        password=config["DB_PASSWORD"],
        connect_timeout=10,
    ) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        row = connection.execute(
            """
            SELECT COUNT(*)
            FROM pg_catalog.pg_tables
            WHERE schemaname = 'public'
              AND tablename <> 'spatial_ref_sys'
            """
        ).fetchone()
        if row and row[0]:
            raise RuntimeError("Refusing to restore into a non-empty database")


def main() -> None:
    config = required_environment()
    assert_empty_database(config)
    with tempfile.TemporaryDirectory(prefix="sv360-restore-") as temp_dir:
        backup_path = Path(temp_dir) / "database.dump"
        boto3.client("s3").download_file(
            config["DATABASE_BACKUP_BUCKET"],
            config["DATABASE_BACKUP_KEY"],
            str(backup_path),
        )
        environment = os.environ.copy()
        environment["PGPASSWORD"] = config["DB_PASSWORD"]
        subprocess.run(
            [
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "--host",
                config["DB_HOST"],
                "--port",
                config["DB_PORT"],
                "--username",
                config["DB_USER"],
                "--dbname",
                config["DB_NAME"],
                str(backup_path),
            ],
            check=True,
            env=environment,
        )
    print("Database restore completed successfully")


if __name__ == "__main__":
    main()
