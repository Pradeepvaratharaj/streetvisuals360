from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query

router = APIRouter()

OVERPASS_ENDPOINTS = (
    "https://ovp.dresel.systems/api-as/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
PUBLIC_AMENITIES = (
    "bus_station|clinic|college|community_centre|courthouse|doctors|fire_station|hospital|"
    "kindergarten|library|pharmacy|police|post_office|school|social_facility|townhall|university"
)


def build_overpass_query(bbox: str) -> str:
    return f"""
[out:json][timeout:35];
(
  nwr["office"="government"]({bbox});
  nwr["building"="government"]({bbox});
  nwr["amenity"~"^({PUBLIC_AMENITIES})$"]({bbox});
  node["highway"="bus_stop"]({bbox});
  nwr["public_transport"="platform"]["bus"="yes"]({bbox});
);
out center tags;
"""


def service_type(tags: dict[str, Any]) -> str:
    amenity = tags.get("amenity")
    if tags.get("highway") == "bus_stop" or amenity == "bus_station":
        return "bus_stop"
    if tags.get("public_transport") == "platform" and tags.get("bus") == "yes":
        return "bus_stop"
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
    timeout = httpx.Timeout(45.0, connect=10.0)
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


@router.get(
    "/public-services",
    summary="OpenStreetMap public-service reference points within a bounding box",
)
async def get_public_services(
    min_lat: float = Query(..., ge=-90, le=90),
    min_lon: float = Query(..., ge=-180, le=180),
    max_lat: float = Query(..., ge=-90, le=90),
    max_lon: float = Query(..., ge=-180, le=180),
):
    if min_lat >= max_lat or min_lon >= max_lon:
        raise HTTPException(status_code=422, detail="Bounding box coordinates are invalid")
    if max_lat - min_lat > 1 or max_lon - min_lon > 1:
        raise HTTPException(status_code=422, detail="Bounding box is too large")

    bbox = f"{min_lat},{min_lon},{max_lat},{max_lon}"
    data = await fetch_overpass(build_overpass_query(bbox))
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
        address = ", ".join(filter(None, (
            tags.get("addr:housenumber"), tags.get("addr:street"), tags.get("addr:suburb"),
        ))) or None
        features.append({
            "type": "Feature",
            "id": f"{element_kind}/{element_id}",
            "properties": {
                "name": tags.get("name") or tags.get("official_name"),
                "service_type": service_type(tags),
                "amenity": tags.get("amenity"),
                "government": tags.get("government"),
                "operator": tags.get("operator"),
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

    return {"type": "FeatureCollection", "features": features}
