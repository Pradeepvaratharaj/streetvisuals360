import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"))

REQUIRED_DATABASE_VARIABLES = (
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
)


def _get_database_config() -> dict[str, str]:
    config = {}
    for variable in REQUIRED_DATABASE_VARIABLES:
        value = os.getenv(variable)
        if not value:
            raise ValueError("Database configuration is incomplete")
        config[variable] = value

    return config


def get_database_connection() -> psycopg.Connection:
    config = _get_database_config()
    return psycopg.connect(
        host=config["DB_HOST"],
        port=config["DB_PORT"],
        dbname=config["DB_NAME"],
        user=config["DB_USER"],
        password=config["DB_PASSWORD"],
        connect_timeout=3,
    )


def check_database_health() -> dict[str, str]:
    try:
        config = _get_database_config()
    except ValueError:
        return {"database": "not_configured", "postgis": "unknown"}

    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                if cursor.fetchone() != (1,):
                    return {"database": "unavailable", "postgis": "unknown"}

                cursor.execute(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_extension WHERE extname = 'postgis'"
                    ")"
                )
                postgis_enabled = bool(cursor.fetchone()[0])
    except (psycopg.Error, OSError, ValueError):
        return {"database": "unavailable", "postgis": "unknown"}

    return {
        "database": "connected",
        "postgis": "enabled" if postgis_enabled else "not_enabled",
    }
