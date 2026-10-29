import json
from pathlib import Path
from threading import Lock
from typing import Any

import psycopg

from database import get_database_connection


MIGRATION_PATHS = (
    Path(__file__).resolve().parents[1] / "migrations" / "005_solar_potential_observations.sql",
    Path(__file__).resolve().parents[1] / "migrations" / "007_rooftop_satellite_detections.sql",
)
_schema_ready = False
_schema_lock = Lock()


class SolarPotentialStorageError(RuntimeError):
    pass


def ensure_solar_potential_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                for migration_path in MIGRATION_PATHS:
                    cursor.execute(migration_path.read_text(encoding="utf-8"))
        _schema_ready = True


def _row_dict(cursor, row: tuple | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        description.name: value
        for description, value in zip(cursor.description, row, strict=True)
    }


def load_completed_solar_scan(profile_key: str) -> dict[str, Any] | None:
    ensure_solar_potential_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT profile_key, scan_id, study_area_key, sampling_strategy,
                        sample_limit, available_buildings, total_buildings,
                        completed_buildings, potential_buildings,
                        unavailable_buildings, failed_buildings, failure_reasons,
                        error, status
                    FROM solar_potential_scans
                    WHERE profile_key = %s AND status = 'completed'
                      AND (expires_at IS NULL OR expires_at > NOW())
                    """,
                    (profile_key,),
                )
                scan = _row_dict(cursor, cursor.fetchone())
                if scan is None:
                    return None
                cursor.execute(
                    """
                    SELECT building_id AS id, latitude, longitude, building_type,
                        panels_count, estimated_capacity_kw,
                        estimated_monthly_generation_kwh, imagery_quality,
                        solar_status, roof_segment_count, roof_area_m2,
                        roof_segments
                    FROM solar_potential_observations
                    WHERE scan_id = %s
                    ORDER BY building_id
                    """,
                    (scan["scan_id"],),
                )
                scan["buildings"] = [
                    _row_dict(cursor, row)
                    for row in cursor.fetchall()
                ]
                return scan
    except (psycopg.Error, OSError, ValueError) as error:
        raise SolarPotentialStorageError(
            "Saved Solar Potential results could not be loaded from the database."
        ) from error


def persist_completed_solar_scan(
    profile_key: str,
    scan: dict[str, Any],
) -> None:
    ensure_solar_potential_schema()
    try:
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO solar_potential_scans (
                        profile_key, scan_id, study_area_key, sampling_strategy,
                        sample_limit, available_buildings, total_buildings,
                        completed_buildings, potential_buildings,
                        unavailable_buildings, failed_buildings, failure_reasons,
                        error, status
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb,
                        %s, 'completed'
                    )
                    ON CONFLICT (profile_key) DO UPDATE SET
                        scan_id = EXCLUDED.scan_id,
                        study_area_key = EXCLUDED.study_area_key,
                        sampling_strategy = EXCLUDED.sampling_strategy,
                        sample_limit = EXCLUDED.sample_limit,
                        available_buildings = EXCLUDED.available_buildings,
                        total_buildings = EXCLUDED.total_buildings,
                        completed_buildings = EXCLUDED.completed_buildings,
                        potential_buildings = EXCLUDED.potential_buildings,
                        unavailable_buildings = EXCLUDED.unavailable_buildings,
                        failed_buildings = EXCLUDED.failed_buildings,
                        failure_reasons = EXCLUDED.failure_reasons,
                        error = EXCLUDED.error,
                        status = EXCLUDED.status,
                        completed_at = NOW(),
                        expires_at = NOW() + INTERVAL '30 days'
                    RETURNING scan_id
                    """,
                    (
                        profile_key, scan["scan_id"], scan["study_area_key"],
                        scan["sampling_strategy"], scan["sample_limit"],
                        scan["available_buildings"], scan["total_buildings"],
                        scan["completed_buildings"], scan["potential_buildings"],
                        scan["unavailable_buildings"], scan["failed_buildings"],
                        json.dumps(scan["failure_reasons"]), scan["error"],
                    ),
                )
                persisted_scan_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    DELETE FROM solar_potential_observations
                    WHERE scan_id = %s
                    """,
                    (persisted_scan_id,),
                )
                cursor.executemany(
                    """
                    INSERT INTO solar_potential_observations (
                        scan_id, building_id, latitude, longitude, building_type,
                        panels_count, estimated_capacity_kw,
                        estimated_monthly_generation_kwh, imagery_quality,
                        solar_status, roof_segment_count, roof_area_m2,
                        roof_segments
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s::jsonb
                    )
                    """,
                    [
                        (
                            persisted_scan_id, building["id"], building["latitude"],
                            building["longitude"], building["building_type"],
                            building["panels_count"], building["estimated_capacity_kw"],
                            building["estimated_monthly_generation_kwh"],
                            building["imagery_quality"], building["solar_status"],
                            building.get("roof_segment_count", 0),
                            building.get("roof_area_m2", 0),
                            json.dumps(building.get("roof_segments", [])),
                        )
                        for building in scan["buildings"]
                    ],
                )
    except (psycopg.Error, OSError, ValueError) as error:
        raise SolarPotentialStorageError(
            "Solar Potential results could not be saved to the database."
        ) from error
