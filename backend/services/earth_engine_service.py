import importlib
import os
from datetime import date
from pathlib import Path
from typing import Any


class EarthEngineConnectionError(RuntimeError):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


def _load_earth_engine_module():
    try:
        return importlib.import_module("ee")
    except ImportError as error:
        raise EarthEngineConnectionError(
            "dependency_unavailable",
            "The Google Earth Engine Python API is not installed.",
        ) from error


def configured_project_id() -> str | None:
    value = os.getenv("GEE_PROJECT_ID", "").strip()
    return value or None


DEFAULT_BUILDINGS_ASSET = "GOOGLE/Research/open-buildings/v3/polygons"
DEFAULT_IMAGERY_ASSET = "COPERNICUS/S2_SR_HARMONIZED"
DEFAULT_IMAGERY_START = "2025-01-01"
DEFAULT_IMAGERY_END = "2026-03-01"


def get_rooftop_analysis_inputs() -> dict[str, Any]:
    """Resolve the explicit asset and date-window settings; no Earth Engine call is made."""
    start = os.getenv("GEE_IMAGERY_START_DATE", DEFAULT_IMAGERY_START).strip()
    end = os.getenv("GEE_IMAGERY_END_DATE", DEFAULT_IMAGERY_END).strip()
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as error:
        raise ValueError("GEE imagery dates must use YYYY-MM-DD") from error
    if start_date >= end_date:
        raise ValueError("GEE imagery start date must precede the end date")
    return {
        "buildings_asset": os.getenv("GEE_BUILDINGS_ASSET", DEFAULT_BUILDINGS_ASSET).strip(),
        "imagery_asset": os.getenv("GEE_IMAGERY_ASSET", DEFAULT_IMAGERY_ASSET).strip(),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "area_of_interest": "official_study_area_geojson",
        "nominal_pixel_size_m": 10 if "S2" in os.getenv(
            "GEE_IMAGERY_ASSET", DEFAULT_IMAGERY_ASSET
        ) else None,
    }


def earth_engine_credentials_present() -> bool:
    explicit = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if explicit and Path(explicit).expanduser().is_file():
        return True

    home = Path.home()
    earth_engine_credentials = home / ".config" / "earthengine" / "credentials"
    if earth_engine_credentials.is_file():
        return True

    app_data = os.getenv("APPDATA", "").strip()
    if app_data:
        adc_credentials = Path(app_data) / "gcloud" / "application_default_credentials.json"
        if adc_credentials.is_file():
            return True
    return False


def _safe_connection_error(error: Exception) -> EarthEngineConnectionError:
    detail = str(error).lower()
    if "not registered" in detail or "register" in detail and "earth engine" in detail:
        return EarthEngineConnectionError(
            "project_not_registered",
            "The configured Google Cloud project is not registered for Earth Engine.",
        )
    if "has not been used" in detail or "api" in detail and "disabled" in detail:
        return EarthEngineConnectionError(
            "api_disabled",
            "The Earth Engine API is not enabled for the configured project.",
        )
    if "permission" in detail or "forbidden" in detail or "403" in detail:
        return EarthEngineConnectionError(
            "permission_denied",
            "The active Google credentials cannot use Earth Engine with this project.",
        )
    if "quota" in detail or "429" in detail or "resource_exhausted" in detail:
        return EarthEngineConnectionError(
            "quota_limited",
            "Earth Engine is currently refusing requests because a quota was reached.",
        )
    if "credential" in detail or "auth" in detail or "401" in detail:
        return EarthEngineConnectionError(
            "authentication_required",
            "Google Earth Engine authentication is required or has expired.",
        )
    return EarthEngineConnectionError(
        "connection_failed",
        "Google Earth Engine could not be reached with the current configuration.",
    )


def get_earth_engine_status(*, probe: bool = False) -> dict[str, Any]:
    project_id = configured_project_id()
    credentials_present = earth_engine_credentials_present()
    base = {
        "configured": project_id is not None,
        "project_id": project_id,
        "credentials_present": credentials_present,
        "probe_performed": False,
        "connected": False,
    }

    try:
        ee = _load_earth_engine_module()
    except EarthEngineConnectionError as error:
        return {**base, "status": error.status, "message": str(error)}

    if project_id is None:
        return {
            **base,
            "status": "not_configured",
            "message": "Set GEE_PROJECT_ID to a Google Cloud project registered for Earth Engine.",
        }
    if not credentials_present:
        return {
            **base,
            "status": "authentication_required",
            "message": "Authenticate Earth Engine before requesting a connection probe.",
        }
    if not probe:
        return {
            **base,
            "status": "ready_to_probe",
            "message": "Configuration and credentials are present; request an explicit probe to verify access.",
        }

    try:
        ee.Initialize(project=project_id)
        # This minimal evaluation verifies authenticated backend access without
        # starting an export, asset write, or long-running analysis task.
        probe_value = ee.Number(1).getInfo()
        if probe_value != 1:
            raise RuntimeError("Unexpected Earth Engine probe response")
    except Exception as error:
        safe_error = _safe_connection_error(error)
        return {
            **base,
            "probe_performed": True,
            "status": safe_error.status,
            "message": str(safe_error),
        }

    return {
        **base,
        "probe_performed": True,
        "connected": True,
        "status": "connected",
        "message": "Google Earth Engine is authenticated and available.",
    }

MAX_CLOUDY_PIXEL_PERCENTAGE = 5
VISUALIZATION_RANGE = {"min": 0, "max": 3000}


def _initialize_earth_engine(ee) -> None:
    project_id = configured_project_id()
    if project_id is None:
        raise EarthEngineConnectionError(
            "not_configured", "Set GEE_PROJECT_ID before requesting imagery."
        )
    try:
        ee.Initialize(project=project_id)
    except Exception as error:  # noqa: BLE001 - mapped to a safe error
        raise _safe_connection_error(error) from error


def build_masked_building_mosaic(
    building_geometries: list[dict[str, Any]], *, ee_module=None
) -> tuple[Any, dict[str, Any]]:
    """Cloud-filtered Sentinel-2 median RGB mosaic masked to the supplied footprints.

    The collection is filtered to the official study-area polygon (not a bounding box).
    Returns the 8-bit visualised image (black outside the footprints) and audit metadata.
    """
    from services.imagery_authorization_scope_service import load_official_study_area_geometry
    from shapely.geometry import mapping

    if not building_geometries:
        raise ValueError("At least one building geometry is required")
    inputs = get_rooftop_analysis_inputs()
    ee = ee_module or _load_earth_engine_module()
    _initialize_earth_engine(ee)

    study_area = ee.Geometry(mapping(load_official_study_area_geometry()))
    collection = (
        ee.ImageCollection(inputs["imagery_asset"])
        .filterBounds(study_area)
        .filterDate(inputs["start_date"], inputs["end_date"])
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", MAX_CLOUDY_PIXEL_PERCENTAGE))
    )
    scene_count = int(collection.size().getInfo())
    if scene_count == 0:
        raise EarthEngineConnectionError(
            "no_imagery",
            "No Sentinel-2 scenes below the cloud threshold exist for the study area and window.",
        )
    system_ids = collection.aggregate_array("system:id").getInfo()
    first_ms = collection.aggregate_min("system:time_start").getInfo()
    last_ms = collection.aggregate_max("system:time_start").getInfo()

    footprints = ee.FeatureCollection(
        [ee.Feature(ee.Geometry(geometry)) for geometry in building_geometries]
    )
    visual = (
        collection.median()
        .select(["B4", "B3", "B2"])
        .clip(footprints)
        .visualize(**VISUALIZATION_RANGE)
        .unmask(0)
    )
    metadata = {
        "imagery_asset": inputs["imagery_asset"],
        "window": [inputs["start_date"], inputs["end_date"]],
        "cloudy_pixel_percentage_lt": MAX_CLOUDY_PIXEL_PERCENTAGE,
        "scene_count": scene_count,
        "scene_system_ids": system_ids,
        "acquisition_first_ms": first_ms,
        "acquisition_last_ms": last_ms,
        "composite": "median",
        "bands": ["B4", "B3", "B2"],
        "visualization": VISUALIZATION_RANGE,
        "nominal_pixel_size_m": 10,
        "building_count": len(building_geometries),
    }
    return visual, metadata


def fetch_masked_crop_png(
    image, geometry: dict[str, Any], *, ee_module=None, buffer_m: float = 30, dimensions: int = 256
) -> bytes:
    """Download one PNG crop of the masked mosaic around a footprint (Earth Engine only)."""
    import urllib.request

    ee = ee_module or _load_earth_engine_module()
    region = ee.Geometry(geometry).buffer(buffer_m).bounds()
    url = image.getThumbURL({"region": region, "dimensions": dimensions, "format": "png"})
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - Earth Engine URL
        return response.read()
