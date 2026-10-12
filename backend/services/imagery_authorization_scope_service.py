"""Geographic scope checks for authorized imagery processing.

This module performs geometry validation only.  A structurally valid authorization
scope is not independent proof that the authorization record is genuine.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any



from shapely.errors import ShapelyError
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from schemas.urban_asset_analysis import CameraLocation, ImageryAuthorization
from services.authorized_imagery_service import ImageryAuthorizationError
from services.study_area_service import STUDY_AREA_PATH


SUPPORTED_GEOMETRY_TYPES = frozenset({"Polygon", "MultiPolygon"})
SUPPORTED_CRS_NAMES = frozenset(
    {
        "urn:ogc:def:crs:OGC:1.3:CRS84",
        "CRS84",
        "OGC:CRS84",
        "EPSG:4326",
        "urn:ogc:def:crs:EPSG::4326",
        "http://www.opengis.net/def/crs/EPSG/0/4326",
    }
)


class ImageryGeographicScopeError(ImageryAuthorizationError):
    """The camera or authorization geography is not permitted."""


class StudyAreaBoundaryError(ImageryAuthorizationError):
    """The authoritative study-area boundary is missing or invalid."""


@dataclass(frozen=True)
class ImageryScopeValidation:
    camera_longitude: float
    camera_latitude: float
    within_official_study_area: bool = True
    within_authorized_geography: bool = True


def _crs_name(document: dict[str, Any]) -> str | None:
    crs = document.get("crs")
    if crs is None:
        return None
    if not isinstance(crs, dict) or crs.get("type") != "name":
        raise ValueError("CRS must be a named CRS84 or EPSG:4326 definition")
    properties = crs.get("properties")
    if not isinstance(properties, dict):
        raise ValueError("CRS properties are missing")
    name = properties.get("name")
    if not isinstance(name, str) or name.strip() not in SUPPORTED_CRS_NAMES:
        raise ValueError("Geometry must use CRS84 or EPSG:4326")
    return name.strip()


def _validate_positions(value: Any) -> None:
    """Reject malformed, non-finite, or out-of-range longitude/latitude values."""
    if not isinstance(value, list) or not value:
        raise ValueError("GeoJSON coordinates must be a non-empty array")
    if all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
        if len(value) not in {2, 3}:
            raise ValueError("GeoJSON positions must contain longitude and latitude")
        longitude = float(value[0])
        latitude = float(value[1])
        if not math.isfinite(longitude) or not math.isfinite(latitude):
            raise ValueError("GeoJSON coordinates must be finite")
        if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
            raise ValueError("GeoJSON coordinates must use longitude-latitude bounds")
        if len(value) == 3 and (
            isinstance(value[2], bool)
            or not isinstance(value[2], (int, float))
            or not math.isfinite(float(value[2]))
        ):
            raise ValueError("GeoJSON altitude must be finite when provided")
        return
    for item in value:
        _validate_positions(item)


def _validated_area_geometry(
    geometry_document: Any,
    *,
    context: str,
) -> BaseGeometry:
    if not isinstance(geometry_document, dict):
        raise ValueError(f"{context} must be an explicit GeoJSON geometry object")
    geometry_type = geometry_document.get("type")
    if geometry_type not in SUPPORTED_GEOMETRY_TYPES:
        raise ValueError(f"{context} must be a GeoJSON Polygon or MultiPolygon")
    _crs_name(geometry_document)
    coordinates = geometry_document.get("coordinates")
    _validate_positions(coordinates)
    try:
        geometry = shape(geometry_document)
    except (ShapelyError, TypeError, ValueError, KeyError, IndexError) as error:
        raise ValueError(f"{context} is not valid GeoJSON geometry") from error
    if geometry.is_empty:
        raise ValueError(f"{context} geometry is empty")
    if geometry.geom_type not in SUPPORTED_GEOMETRY_TYPES:
        raise ValueError(f"{context} must be a Polygon or MultiPolygon")
    if not geometry.is_valid:
        raise ValueError(
            f"{context} geometry is invalid: {explain_validity(geometry)}"
        )
    return geometry


def load_official_study_area_geometry(
    path: Path = STUDY_AREA_PATH,
) -> BaseGeometry:
    """Load the unchanged authoritative boundary from its project GeoJSON file."""
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise StudyAreaBoundaryError(
            f"Official study-area boundary file is missing: {path}"
        ) from error
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise StudyAreaBoundaryError(
            "Official study-area boundary file is unreadable or invalid JSON"
        ) from error

    try:
        if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
            raise ValueError("Official study-area GeoJSON must be a FeatureCollection")
        if _crs_name(document) is None:
            raise ValueError(
                "Official study-area GeoJSON must explicitly declare CRS84 or EPSG:4326"
            )
        features = document.get("features")
        if not isinstance(features, list) or len(features) != 1:
            raise ValueError(
                "Official study-area GeoJSON must contain exactly one feature"
            )
        feature = features[0]
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError("Official study-area entry must be a GeoJSON Feature")
        return _validated_area_geometry(
            feature.get("geometry"), context="Official study-area"
        )
    except ValueError as error:
        raise StudyAreaBoundaryError(str(error)) from error


def load_authorized_geographic_scope(
    authorization: ImageryAuthorization,
) -> BaseGeometry:
    """Parse the explicit permitted geometry; this does not prove record authenticity."""
    if "geographical_scope" not in authorization.restrictions:
        raise ImageryGeographicScopeError(
            "Imagery authorization is missing geographical_scope"
        )
    scope = authorization.restrictions.get("geographical_scope")
    try:
        return _validated_area_geometry(
            scope, context="Imagery authorization geographical_scope"
        )
    except ValueError as error:
        raise ImageryGeographicScopeError(str(error)) from error


def validate_imagery_authorization_scope(
    camera_location: CameraLocation,
    authorization: ImageryAuthorization,
    *,
    study_area_path: Path = STUDY_AREA_PATH,
) -> ImageryScopeValidation:
    """Require the camera point to be covered by both exact permitted geometries."""
    longitude = camera_location.longitude
    latitude = camera_location.latitude
    if not math.isfinite(longitude) or not math.isfinite(latitude):
        raise ImageryGeographicScopeError("Camera coordinates must be finite")
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
        raise ImageryGeographicScopeError(
            "Camera coordinates must use EPSG:4326 longitude-latitude bounds"
        )

    official_geometry = load_official_study_area_geometry(study_area_path)
    authorized_geometry = load_authorized_geographic_scope(authorization)
    camera_point = Point(longitude, latitude)
    if not official_geometry.covers(camera_point):
        raise ImageryGeographicScopeError(
            "Camera location is outside the official FarmWiseAI study area"
        )
    if not authorized_geometry.covers(camera_point):
        raise ImageryGeographicScopeError(
            "Camera location is outside the authorized geographical scope"
        )
    return ImageryScopeValidation(
        camera_longitude=longitude,
        camera_latitude=latitude,
    )
