import asyncio
import time
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query

router = APIRouter()

OVERPASS_ENDPOINTS = (
    "https://ovp.dresel.systems/api-as/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
PUBLIC_AMENITIES = "bus_station|fire_station|hospital|police|post_office"
DISPLAY_SERVICE_TYPES = {
    "bus_stop",
    "post_office",
    "healthcare",
    "fire_station",
    "police_station",
}
COIMBATORE_CITY_BBOX = "10.8418115,76.8028425,11.1618115,77.1228425"
CITY_CACHE_SECONDS = 30 * 60
_city_cache: tuple[float, dict[str, Any]] | None = None
_city_cache_lock = asyncio.Lock()


def build_overpass_query(bbox: str) -> str:
    return f"""
[out:json][timeout:35];
(
  nwr["amenity"~"^({PUBLIC_AMENITIES})$"]({bbox});
  nwr["healthcare"="hospital"]({bbox});
  node["highway"="bus_stop"]({bbox});
  nwr["public_transport"="platform"]["bus"="yes"]({bbox});
);
out center tags;
"""


def build_city_overpass_query() -> str:
    """Return requested services inside the OSM Coimbatore city extent."""
    return build_overpass_query(COIMBATORE_CITY_BBOX)


def service_type(tags: dict[str, Any]) -> str:
    amenity = tags.get("amenity")
    if tags.get("highway") == "bus_stop" or amenity == "bus_station":
        return "bus_stop"
    if tags.get("public_transport") == "platform" and tags.get("bus") == "yes":
        return "bus_stop"
    if tags.get("healthcare") == "hospital":
        return "healthcare"
    specific_type = {
        "police": "police_station",
        "fire_station": "fire_station",
        "post_office": "post_office",
        "hospital": "healthcare",
        "clinic": "healthcare",
        "doctors": "healthcare",
        "pharmacy": "healthcare",
        "school": "education",
        "kindergarten": "education",
        "college": "education",
        "university": "education",
        "library": "library",
        "community_centre": "community_service",
        "social_facility": "community_service",
    }.get(amenity)
    if specific_type:
        return specific_type
    if (
        tags.get("office") == "government"
        or tags.get("building") == "government"
        or amenity in {"townhall", "courthouse"}
    ):
        return "government_building"
    return "other"


def element_coordinates(element: dict[str, Any]) -> tuple[float, float] | None:
    if isinstance(element.get("lon"), (int, float)) and isinstance(element.get("lat"), (int, float)):
        return float(element["lon"]), float(element["lat"])
    center = element.get("center")
    if isinstance(center, dict) and isinstance(center.get("lon"), (int, float)) \
            and isinstance(center.get("lat"), (int, float)):
        return float(center["lon"]), float(center["lat"])
    return None


async def fetch_overpass(query: str) -> dict[str, Any]:
    last_error: Exception | None = None
    timeout = httpx.Timeout(105.0, connect=10.0)
    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": "StreetVisuals360/1.0 public-service-map"},
    ) as client:
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                response = await client.post(endpoint, data={"data": query})
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and isinstance(payload.get("elements"), list):
                    return payload
                last_error = ValueError("Overpass returned an unexpected response")
            except (httpx.HTTPError, ValueError) as error:
                last_error = error
    raise HTTPException(
        status_code=503,
        detail="OpenStreetMap public-service reference data is temporarily unavailable",
    ) from last_error


async def fetch_coimbatore_city() -> dict[str, Any]:
    global _city_cache
    now = time.monotonic()
    if _city_cache and now - _city_cache[0] < CITY_CACHE_SECONDS:
        return _city_cache[1]
    async with _city_cache_lock:
        now = time.monotonic()
        if _city_cache and now - _city_cache[0] < CITY_CACHE_SECONDS:
            return _city_cache[1]
        payload = await fetch_overpass(build_city_overpass_query())
        _city_cache = (time.monotonic(), payload)
        return payload


@router.get(
    "/public-services",
    summary="OpenStreetMap public-service reference points by map or Coimbatore city scope",
)
async def get_public_services(
    scope: Literal["bbox", "coimbatore_city"] = Query("bbox"),
    min_lat: float | None = Query(None, ge=-90, le=90),
    min_lon: float | None = Query(None, ge=-180, le=180),
    max_lat: float | None = Query(None, ge=-90, le=90),
    max_lon: float | None = Query(None, ge=-180, le=180),
):
    if scope == "coimbatore_city":
        data = await fetch_coimbatore_city()
        scope_name = "Coimbatore City"
    else:
        coordinates = (min_lat, min_lon, max_lat, max_lon)
        if any(value is None for value in coordinates):
            raise HTTPException(status_code=422, detail="Bounding box coordinates are required")
        assert min_lat is not None and min_lon is not None and max_lat is not None and max_lon is not None
        if min_lat >= max_lat or min_lon >= max_lon:
            raise HTTPException(status_code=422, detail="Bounding box coordinates are invalid")
        if max_lat - min_lat > 1 or max_lon - min_lon > 1:
            raise HTTPException(status_code=422, detail="Bounding box is too large")
        bbox = f"{min_lat},{min_lon},{max_lat},{max_lon}"
        data = await fetch_overpass(build_overpass_query(bbox))
        scope_name = "Requested map area"
    features: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for element in data.get("elements", []):
        coordinates = element_coordinates(element)
        element_id = element.get("id")
        element_kind = element.get("type")
        if coordinates is None or not isinstance(element_id, int) or element_kind not in {"node", "way", "relation"}:
            continue
        key = (element_kind, element_id)
        if key in seen:
            continue
        seen.add(key)
        tags = element.get("tags") if isinstance(element.get("tags"), dict) else {}
        display_type = service_type(tags)
        if display_type not in DISPLAY_SERVICE_TYPES:
            continue
        address = ", ".join(filter(None, (
            tags.get("addr:housenumber"), tags.get("addr:street"), tags.get("addr:suburb"),
        ))) or None
        features.append({
            "type": "Feature",
            "id": f"{element_kind}/{element_id}",
            "properties": {
                "name": tags.get("name") or tags.get("official_name"),
                "service_type": display_type,
                "amenity": tags.get("amenity"),
                "government": tags.get("government"),
                "operator": tags.get("operator"),
                "operator_type": tags.get("operator:type"),
                "ownership": tags.get("ownership"),
                "address": address,
                "phone": tags.get("contact:phone") or tags.get("phone"),
                "website": tags.get("contact:website") or tags.get("website"),
                "opening_hours": tags.get("opening_hours"),
                "wheelchair": tags.get("wheelchair"),
                "route_ref": tags.get("route_ref"),
                "shelter": tags.get("shelter"),
                "osm_element_type": element_kind,
                "osm_element_id": element_id,
                "source": "OpenStreetMap",
                "source_url": f"https://www.openstreetmap.org/{element_kind}/{element_id}",
                "provenance": "INDEPENDENT_REFERENCE",
            },
            "geometry": {"type": "Point", "coordinates": list(coordinates)},
        })

    return {
        "type": "FeatureCollection",
        "features": features,
        "scope": scope,
        "scope_name": scope_name,
        "source": "OpenStreetMap contributors",
        "license": "ODbL",
        "coverage_notice": (
            "Community-mapped reference locations; coverage and government ownership tags may be incomplete."
        ),
    }
