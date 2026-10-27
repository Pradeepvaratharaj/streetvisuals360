from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from shapely.geometry import Point, shape

from services.solar_potential_storage import (
    SolarPotentialStorageError,
    load_completed_solar_scan,
    persist_completed_solar_scan,
)


STUDY_AREA_PATH = Path(__file__).resolve().parents[1] / "data" / "Study_area.geojson"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
SOLAR_API_URL = "https://solar.googleapis.com/v1/buildingInsights:findClosest"
REQUEST_INTERVAL_SECONDS = 1.1
MAX_CONCURRENT_SOLAR_REQUESTS = 8
MAX_SOLAR_REQUEST_ATTEMPTS = 3
SOLAR_RATE_LIMIT_RETRY_SECONDS = 60
SOLAR_SCAN_TTL_SECONDS = 15 * 60
MAX_SOLAR_SCAN_BUILDINGS = 15
SOLAR_STUDY_AREA_KEY = "coimbatore-ward-29"
SOLAR_SAMPLING_STRATEGY = "spatial-farthest-point-v1"
SOLAR_SCAN_PROFILE_KEY = (
    f"{SOLAR_STUDY_AREA_KEY}:{SOLAR_SAMPLING_STRATEGY}:"
    f"{MAX_SOLAR_SCAN_BUILDINGS}:roof-segments-v1"
)
LOGGER = logging.getLogger(__name__)

RESIDENTIAL_BUILDING_TYPES = {
    "apartments",
    "bungalow",
    "cabin",
    "detached",
    "dormitory",
    "farm",
    "house",
    "residential",
    "semidetached_house",
    "terrace",
}
COMMERCIAL_BUILDING_TYPES = {
    "commercial",
    "industrial",
    "office",
    "retail",
    "warehouse",
}


@dataclass
class SolarPotentialScan:
    scan_id: str
    owner_session_id: str
    status: str = "loading_footprints"
    available_buildings: int = 0
    total_buildings: int = 0
    completed_buildings: int = 0
    potential_buildings: int = 0
    unavailable_buildings: int = 0
    failed_buildings: int = 0
    error: str | None = None
    failure_reasons: dict[str, int] = field(default_factory=dict)
    buildings: list[dict[str, Any]] = field(default_factory=list)
    updated_at: float = field(default_factory=time.monotonic)


_SCANS: dict[str, SolarPotentialScan] = {}
_SCAN_TASKS: dict[str, asyncio.Task[None]] = {}
_ACTIVE_SESSIONS: set[str] = set()


class SolarScanConfigurationError(ValueError):
    pass


class SolarScanConflictError(RuntimeError):
    pass


class SolarScanNotFoundError(LookupError):
    pass


def _select_spatially_distributed_buildings(
    buildings: list[dict[str, Any]],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    if limit is None:
        limit = MAX_SOLAR_SCAN_BUILDINGS
    if len(buildings) <= limit:
        return buildings

    ordered = sorted(
        buildings,
        key=lambda building: (
            building["latitude"],
            building["longitude"],
            building["id"],
        ),
    )
    latitudes = [building["latitude"] for building in ordered]
    longitudes = [building["longitude"] for building in ordered]
    min_latitude, max_latitude = min(latitudes), max(latitudes)
    min_longitude, max_longitude = min(longitudes), max(longitudes)
    latitude_span = max_latitude - min_latitude
    longitude_span = max_longitude - min_longitude
    positions = [
        (
            (building["latitude"] - min_latitude) / latitude_span
            if latitude_span
            else 0.5,
            (building["longitude"] - min_longitude) / longitude_span
            if longitude_span
            else 0.5,
        )
        for building in ordered
    ]

    selected: list[int] = []
    remaining = set(range(len(ordered)))
    nearest_distances = [float("inf")] * len(ordered)
    next_index = min(
        range(len(ordered)),
        key=lambda index: (
            (positions[index][0] - 0.5) ** 2
            + (positions[index][1] - 0.5) ** 2,
            index,
        ),
    )
    while len(selected) < limit:
        selected.append(next_index)
        remaining.remove(next_index)
        latitude, longitude = positions[next_index]
        for index in remaining:
            other_latitude, other_longitude = positions[index]
            distance = (
                (latitude - other_latitude) ** 2
                + (longitude - other_longitude) ** 2
            )
            nearest_distances[index] = min(nearest_distances[index], distance)
        if not remaining:
            break
        next_index = max(
            remaining,
            key=lambda index: (nearest_distances[index], -index),
        )

    return [ordered[index] for index in selected]


def classify_building(tags: dict[str, Any]) -> str:
    use_value = tags.get("building:use")
    building_value = tags.get("building")
    use = use_value.strip().lower() if isinstance(use_value, str) else ""
    building = building_value.strip().lower() if isinstance(building_value, str) else ""
    if use in RESIDENTIAL_BUILDING_TYPES or building in RESIDENTIAL_BUILDING_TYPES:
        return "residential"
    if use in COMMERCIAL_BUILDING_TYPES or building in COMMERCIAL_BUILDING_TYPES:
        return "commercial"
    if any(
        isinstance(tags.get(key), str) and tags[key].strip()
        for key in ("shop", "office", "industrial", "craft")
    ):
        return "commercial"
    return "unknown"


def _study_area() -> tuple[dict[str, Any], Any]:
    with STUDY_AREA_PATH.open(encoding="utf-8") as source:
        collection = json.load(source)
    feature = next(
        (
            item
            for item in collection.get("features", [])
            if item.get("geometry", {}).get("type") in {"Polygon", "MultiPolygon"}
        ),
        None,
    )
    if feature is None:
        raise ValueError("The official study-area polygon is unavailable")
    return feature["geometry"], shape(feature["geometry"])


def _overpass_query(geometry: dict[str, Any]) -> str:
    if geometry.get("type") == "Polygon":
        polygons = [geometry["coordinates"]]
    elif geometry.get("type") == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise ValueError("The official study-area polygon has an unsupported geometry")
    positions = [
        position
        for polygon in polygons
        for ring in polygon
        for position in ring
    ]
    if not positions:
        raise ValueError("The official study-area polygon is empty")
    west = min(position[0] for position in positions)
    east = max(position[0] for position in positions)
    south = min(position[1] for position in positions)
    north = max(position[1] for position in positions)
    return (
        f'[out:json][timeout:60];'
        f'(way["building"]({south},{west},{north},{east});'
        f'relation["building"]({south},{west},{north},{east}););'
        "out center tags;"
    )


async def _load_osm_buildings(
    client: httpx.AsyncClient,
    geometry: dict[str, Any],
    study_area: Any,
) -> list[dict[str, Any]]:
    query = _overpass_query(geometry)
    last_error: httpx.HTTPError | ValueError | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            response = await client.post(
                endpoint,
                data={"data": query},
                headers={"User-Agent": "StreetVisuals360/1.0"},
                timeout=75,
            )
            response.raise_for_status()
            payload = response.json()
            elements = payload.get("elements")
            if not isinstance(elements, list):
                raise ValueError("OpenStreetMap returned an invalid building-footprint list")

            buildings: list[dict[str, Any]] = []
            seen: set[tuple[str, int]] = set()
            for element in elements:
                if not isinstance(element, dict):
                    continue
                center = element.get("center")
                if not isinstance(center, dict):
                    continue
                latitude = center.get("lat")
                longitude = center.get("lon")
                if not isinstance(latitude, (int, float)) or not isinstance(
                    longitude, (int, float)
                ):
                    continue
                point = Point(float(longitude), float(latitude))
                if not study_area.covers(point):
                    continue
                osm_type = element.get("type")
                osm_id = element.get("id")
                if not isinstance(osm_type, str) or not isinstance(osm_id, int):
                    continue
                key = (osm_type, osm_id)
                if key in seen:
                    continue
                seen.add(key)
                tags = element.get("tags")
                if not isinstance(tags, dict):
                    tags = {}
                buildings.append({
                    "id": f"{osm_type}/{osm_id}",
                    "latitude": float(latitude),
                    "longitude": float(longitude),
                    "building_type": classify_building(tags),
                })
            return buildings
        except (httpx.HTTPError, ValueError) as error:
            last_error = error

    raise SolarScanConfigurationError(
        "OpenStreetMap building footprints are unavailable. Try again later."
    ) from last_error


def _solar_capacity(
    payload: dict[str, Any],
    location: dict[str, float],
    building: dict[str, Any],
) -> dict[str, Any] | None:
    solar_potential = payload.get("solarPotential")
    if not isinstance(solar_potential, dict):
        return None
    panel_watts = solar_potential.get("panelCapacityWatts")
    configurations = solar_potential.get("solarPanelConfigs")
    if not isinstance(panel_watts, (int, float)) or panel_watts <= 0:
        return None
    if not isinstance(configurations, list):
        return None
    usable = [
        configuration
        for configuration in configurations
        if isinstance(configuration, dict)
        and isinstance(configuration.get("panelsCount"), (int, float))
        and configuration["panelsCount"] > 0
        and isinstance(configuration.get("yearlyEnergyDcKwh"), (int, float))
        and configuration["yearlyEnergyDcKwh"] > 0
    ]
    if not usable:
        return None
    configuration = max(usable, key=lambda item: item["panelsCount"])
    panel_count = int(configuration["panelsCount"])
    annual_energy = float(configuration["yearlyEnergyDcKwh"])
    roof_segments = []
    for index, segment in enumerate(solar_potential.get("roofSegmentStats", [])):
        if not isinstance(segment, dict):
            continue
        stats = segment.get("stats")
        area_m2 = stats.get("areaMeters2") if isinstance(stats, dict) else None
        if not isinstance(area_m2, (int, float)) or area_m2 <= 0:
            continue
        roof_segment = {
            "segment_index": index,
            "area_m2": round(float(area_m2), 2),
        }
        for source_key, target_key in (
            ("pitchDegrees", "pitch_degrees"),
            ("azimuthDegrees", "azimuth_degrees"),
            ("planeHeightAtCenterMeters", "height_at_center_m"),
        ):
            value = segment.get(source_key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                roof_segment[target_key] = round(float(value), 2)
        center = segment.get("center")
        if isinstance(center, dict):
            latitude = center.get("latitude")
            longitude = center.get("longitude")
            if (
                isinstance(latitude, (int, float))
                and isinstance(longitude, (int, float))
                and not isinstance(latitude, bool)
                and not isinstance(longitude, bool)
            ):
                roof_segment["center"] = {
                    "latitude": float(latitude),
                    "longitude": float(longitude),
                }
        roof_segments.append(roof_segment)
    return {
        **building,
        "solar_center": (
            location.get("latitude"),
            location.get("longitude"),
        ),
        "panels_count": panel_count,
        "estimated_capacity_kw": round(panel_count * float(panel_watts) / 1000, 2),
        "estimated_monthly_generation_kwh": round(annual_energy / 12, 1),
        "imagery_quality": payload.get("imageryQuality", "unknown"),
        "solar_status": "potential",
        "roof_segment_count": len(roof_segments),
        "roof_area_m2": round(
            sum(segment["area_m2"] for segment in roof_segments), 2
        ),
        "roof_segments": roof_segments,
    }


async def _fetch_building_solar_data(
    client: httpx.AsyncClient,
    building: dict[str, Any],
    api_key: str,
    semaphore: asyncio.Semaphore,
    rate_lock: asyncio.Lock,
    next_request_time: list[float],
) -> tuple[str, dict[str, Any] | None]:
    async with semaphore:
        for attempt in range(MAX_SOLAR_REQUEST_ATTEMPTS):
            async with rate_lock:
                delay = next_request_time[0] - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                next_request_time[0] = time.monotonic() + REQUEST_INTERVAL_SECONDS
            try:
                response = await client.get(
                    SOLAR_API_URL,
                    params={
                        "location.latitude": building["latitude"],
                        "location.longitude": building["longitude"],
                        "requiredQuality": "BASE",
                        "key": api_key,
                    },
                )
            except httpx.TimeoutException:
                if attempt + 1 < MAX_SOLAR_REQUEST_ATTEMPTS:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return "failed_network", None
            except httpx.RequestError:
                if attempt + 1 < MAX_SOLAR_REQUEST_ATTEMPTS:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return "failed_network", None

            if response.status_code == 404:
                return "unavailable", None
            if response.status_code == 429:
                if attempt + 1 < MAX_SOLAR_REQUEST_ATTEMPTS:
                    retry_after = response.headers.get("Retry-After")
                    try:
                        retry_delay = max(
                            1,
                            int(retry_after) if retry_after is not None
                            else SOLAR_RATE_LIMIT_RETRY_SECONDS,
                        )
                    except ValueError:
                        retry_delay = SOLAR_RATE_LIMIT_RETRY_SECONDS
                    await asyncio.sleep(retry_delay)
                    continue
                return "failed_rate_limited", None
            if response.status_code >= 500:
                if attempt + 1 < MAX_SOLAR_REQUEST_ATTEMPTS:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return "failed_upstream", None
            if response.status_code in {401, 403}:
                return "failed_authorization", None
            if response.is_error:
                return "failed_upstream", None
            try:
                payload = response.json()
            except ValueError:
                return "failed_invalid_response", None
            if not isinstance(payload, dict):
                return "failed_invalid_response", None
            solar_location = payload.get("center")
            if not isinstance(solar_location, dict):
                solar_location = {}
            result = _solar_capacity(payload, solar_location, building)
            return ("potential", result) if result else ("unavailable", None)
        return "failed_upstream", None


def _prune_expired_scans() -> None:
    now = time.monotonic()
    for scan_id, scan in list(_SCANS.items()):
        if now - scan.updated_at <= SOLAR_SCAN_TTL_SECONDS:
            continue
        _SCANS.pop(scan_id, None)
        _SCAN_TASKS.pop(scan_id, None)
        _ACTIVE_SESSIONS.discard(scan.owner_session_id)


def _persist_completed_scan(scan: SolarPotentialScan) -> None:
    persist_completed_solar_scan(
        SOLAR_SCAN_PROFILE_KEY,
        {
            "scan_id": scan.scan_id,
            "study_area_key": SOLAR_STUDY_AREA_KEY,
            "sampling_strategy": SOLAR_SAMPLING_STRATEGY,
            "sample_limit": MAX_SOLAR_SCAN_BUILDINGS,
            "available_buildings": scan.available_buildings,
            "total_buildings": scan.total_buildings,
            "completed_buildings": scan.completed_buildings,
            "potential_buildings": scan.potential_buildings,
            "unavailable_buildings": scan.unavailable_buildings,
            "failed_buildings": scan.failed_buildings,
            "failure_reasons": scan.failure_reasons,
            "error": scan.error,
            "buildings": scan.buildings,
        },
    )


async def _run_scan(scan: SolarPotentialScan) -> None:
    scan.status = "loading_footprints"
    scan.updated_at = time.monotonic()
    try:
        geometry, study_area = _study_area()
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20, connect=10),
            follow_redirects=True,
        ) as client:
            buildings = await _load_osm_buildings(client, geometry, study_area)
            scan.available_buildings = len(buildings)
            buildings = _select_spatially_distributed_buildings(buildings)
            scan.total_buildings = len(buildings)
            scan.updated_at = time.monotonic()
            if not buildings:
                scan.status = "completed"
                _persist_completed_scan(scan)
                return

            api_key = os.getenv("GOOGLE_STREETVIEW_API_KEY", "").strip()
            if not api_key:
                scan.status = "failed"
                scan.error = "The backend Google Solar API key is not configured."
                return

            scan.status = "running"
            semaphore = asyncio.Semaphore(MAX_CONCURRENT_SOLAR_REQUESTS)
            rate_lock = asyncio.Lock()
            next_request_time = [0.0]
            tasks = [
                asyncio.create_task(
                    _fetch_building_solar_data(
                        client,
                        building,
                        api_key,
                        semaphore,
                        rate_lock,
                        next_request_time,
                    )
                )
                for building in buildings
            ]
            seen_solar_buildings: set[tuple[int, int] | tuple[str, str]] = set()
            for task in asyncio.as_completed(tasks):
                result_type, result = await task
                scan.completed_buildings += 1
                if result_type == "potential" and result:
                    center_key: tuple[int, int] | tuple[str, str]
                    center = result.pop("solar_center", None)
                    if isinstance(center, tuple) and all(
                        isinstance(value, (int, float)) for value in center
                    ):
                        center_key = (round(center[0], 6), round(center[1], 6))
                    else:
                        center_key = (result["id"], "")
                    if center_key not in seen_solar_buildings:
                        seen_solar_buildings.add(center_key)
                        scan.buildings.append(result)
                        scan.potential_buildings += 1
                elif result_type == "unavailable":
                    scan.unavailable_buildings += 1
                else:
                    scan.failed_buildings += 1
                    reason = result_type.removeprefix("failed_")
                    scan.failure_reasons[reason] = (
                        scan.failure_reasons.get(reason, 0) + 1
                    )
                scan.updated_at = time.monotonic()
            if scan.failed_buildings == scan.total_buildings:
                scan.status = "failed"
                if scan.failure_reasons.get("authorization", 0) == scan.total_buildings:
                    scan.error = (
                        "Google rejected the configured backend key. Check its Solar API "
                        "authorization, billing status, and API restrictions."
                    )
                elif scan.failure_reasons.get("rate_limited", 0) > 0:
                    scan.error = (
                        "Google Solar API quota remained exhausted after retries. "
                        "Wait for the quota window to reset or raise the project quota."
                    )
                else:
                    scan.error = "All Google Solar API building lookups failed after retries."
            else:
                scan.status = "completed"
                _persist_completed_scan(scan)
    except (httpx.HTTPError, SolarScanConfigurationError, ValueError) as error:
        scan.status = "failed"
        scan.error = str(error) if isinstance(error, SolarScanConfigurationError) else (
            "The study-area solar scan failed while loading building footprints."
        )
    except SolarPotentialStorageError as error:
        LOGGER.exception("Unable to persist completed Solar Potential scan")
        scan.status = "failed"
        scan.error = str(error)
    finally:
        scan.updated_at = time.monotonic()
        _ACTIVE_SESSIONS.discard(scan.owner_session_id)


def start_solar_potential_scan(owner_session_id: str) -> SolarPotentialScan:
    _prune_expired_scans()
    if owner_session_id in _ACTIVE_SESSIONS:
        active_scan = next(
            (
                scan for scan in _SCANS.values()
                if scan.owner_session_id == owner_session_id
                and scan.status in {"queued", "loading_footprints", "running"}
            ),
            None,
        )
        if active_scan is not None:
            return active_scan
        raise SolarScanConflictError("A Solar Potential scan is already running")
    cached = load_completed_solar_scan(SOLAR_SCAN_PROFILE_KEY)
    if cached is not None:
        scan = SolarPotentialScan(
            scan_id=cached["scan_id"],
            owner_session_id=owner_session_id,
            status="completed",
            available_buildings=cached["available_buildings"],
            total_buildings=cached["total_buildings"],
            completed_buildings=cached["completed_buildings"],
            potential_buildings=cached["potential_buildings"],
            unavailable_buildings=cached["unavailable_buildings"],
            failed_buildings=cached["failed_buildings"],
            error=cached["error"],
            failure_reasons=cached["failure_reasons"],
            buildings=cached["buildings"],
        )
        _SCANS[scan.scan_id] = scan
        return scan

    api_key = os.getenv("GOOGLE_STREETVIEW_API_KEY", "").strip()
    if not api_key:
        raise SolarScanConfigurationError(
            "The backend Google Solar API key is not configured."
        )
    scan = SolarPotentialScan(
        scan_id=uuid.uuid4().hex,
        owner_session_id=owner_session_id,
        status="queued",
    )
    _SCANS[scan.scan_id] = scan
    _ACTIVE_SESSIONS.add(owner_session_id)
    task = asyncio.create_task(_run_scan(scan))
    _SCAN_TASKS[scan.scan_id] = task
    return scan


def get_solar_potential_scan(
    scan_id: str,
    owner_session_id: str,
) -> SolarPotentialScan:
    _prune_expired_scans()
    scan = _SCANS.get(scan_id)
    if scan is None or scan.owner_session_id != owner_session_id:
        raise SolarScanNotFoundError("Solar Potential scan was not found")
    return scan


def serialize_solar_potential_scan(scan: SolarPotentialScan) -> dict[str, Any]:
    return {
        "scan_id": scan.scan_id,
        "status": scan.status,
        "available_buildings": scan.available_buildings,
        "total_buildings": scan.total_buildings,
        "completed_buildings": scan.completed_buildings,
        "potential_buildings": scan.potential_buildings,
        "unavailable_buildings": scan.unavailable_buildings,
        "failed_buildings": scan.failed_buildings,
        "failure_reasons": scan.failure_reasons,
        "error": scan.error,
        "buildings": scan.buildings if scan.status == "completed" else [],
        "attribution": "Source: Includes solar data from Google. OpenStreetMap contributors.",
    }
