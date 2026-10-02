import atexit
import os
from contextlib import AbstractContextManager
from pathlib import Path
from threading import Lock

import psycopg
from psycopg_pool import ConnectionPool
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"))

REQUIRED_DATABASE_VARIABLES = (
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
)

_pool: ConnectionPool | None = None
_pool_lock = Lock()


def _get_database_config() -> dict[str, str]:
    config = {}
    for variable in REQUIRED_DATABASE_VARIABLES:
        value = os.getenv(variable)
        if not value:
            raise ValueError("Database configuration is incomplete")
        config[variable] = value

    return config


def open_database_pool() -> ConnectionPool:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is None:
            config = _get_database_config()
            pool = ConnectionPool(
                kwargs={
                    "host": config["DB_HOST"],
                    "port": config["DB_PORT"],
                    "dbname": config["DB_NAME"],
                    "user": config["DB_USER"],
                    "password": config["DB_PASSWORD"],
                    "connect_timeout": 3,
                },
                min_size=1,
                max_size=10,
                open=False,
                timeout=5,
                name="street-visuals-360",
            )
            pool.open(wait=True, timeout=5)
            _pool = pool
    return _pool


def close_database_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


atexit.register(close_database_pool)


def get_database_connection() -> AbstractContextManager[psycopg.Connection]:
    return open_database_pool().connection(timeout=5)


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
