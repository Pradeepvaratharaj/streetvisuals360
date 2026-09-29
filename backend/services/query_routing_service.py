import re

from services.location_resolution_service import (
    get_complete_resolved_street,
    resolve_location,
)
from services.observation_service import filter_observations, get_mock_observations
from services.street_preparation_service import prepare_resolved_street

ASSET_SYNONYMS = {
    "streetlight": ("street lamps", "street lamp", "streetlights", "street lights", "streetlight"),
    "transformer": ("transformers", "transformer"),
    "electric_pole": ("electric poles", "electric pole", "utility poles", "utility pole", "poles", "pole"),
    "traffic_signal": ("traffic signals", "traffic signal", "traffic lights", "traffic light"),
    "traffic_sign": ("traffic signs", "traffic sign", "road signs", "road sign"),
    "dustbin": ("dustbins", "dustbin", "bins", "bin"),
    "utility_infrastructure": ("utility infrastructure", "utilities"),
    "road_condition": ("road condition observations", "road conditions", "road condition"),
}

SATELLITE_ENTITIES = {
    "solar_potential": ("solar potential", "solar"),
    "parking": ("parking areas", "parking area", "parking"),
    "rooftop": ("rooftops", "rooftop"),
    "open_space": ("open spaces", "open space", "land use", "land-use"),
    "satellite_observation": ("satellite intelligence", "satellite imagery", "satellite"),
}

CURRENT_LOCATION_TERMS = {
    "this street", "this road", "this area", "this location", "here"
}
INTELLIGENCE_CUES = re.compile(
    r"\b(how many|count|show|find|list|detect|identify|which|what|where)\b",
    re.I,
)


def _location_from_query(query: str) -> str | None:
    matches = list(re.finditer(r"\b(?:in|on|at)\s+(.+?)(?:[?.!]|$)", query, re.I))
    return matches[-1].group(1).strip() if matches else None


def _floor_threshold(query: str) -> int | None:
    match = re.search(
        r"(?:more than|greater than|over|>)\s*(\d+|one|two|three|four|five)\s+(?:visible\s+)?floors?",
        query,
        re.I,
    )
    if not match:
        return None
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
    raw = match.group(1).casefold()
    threshold = int(raw) if raw.isdigit() else words[raw]
    return threshold + 1


def _resolution_message(resolution: dict) -> str:
    messages = {
        "ambiguous": "Multiple matching locations were found. Please refine the location.",
        "outside_study_area": "Location is outside the official study area.",
        "no_road_match": "No matching OSM/PostGIS road was found for this location.",
        "api_error": "The location service is currently unavailable.",
        "unresolved": "Location could not be resolved.",
    }
    return messages.get(resolution["status"], "Location could not be resolved.")


def parse_query(query: str) -> dict:
    normalized = re.sub(r"\s+", " ", query or "").strip()
    lowered = normalized.casefold()
    errors = []
    extracted_location = _location_from_query(normalized)
    uses_current_location = bool(
        extracted_location
        and extracted_location.casefold() in CURRENT_LOCATION_TERMS
    )
    location = None if uses_current_location else extracted_location
    if not location and not uses_current_location:
        errors.append("A street or place after 'in', 'on', or 'at' is required")

    entity = None
    for canonical, aliases in ASSET_SYNONYMS.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", lowered) for alias in aliases):
            entity = canonical
            break
    for canonical, aliases in SATELLITE_ENTITIES.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", lowered) for alias in aliases):
            entity = canonical
            break
    if re.search(
        r"\b(buildings?|properties|property|floors?|floor[- ]count)\b",
        lowered,
    ):
        entity = "building"
    is_intelligence_query = bool(entity or INTELLIGENCE_CUES.search(normalized))
    if not is_intelligence_query:
        plain_context = lowered in CURRENT_LOCATION_TERMS
        return {
            "raw_query": normalized,
            "valid": bool(normalized),
            "errors": [] if normalized else ["A location is required"],
            "domain": "location",
            "intent": "location_search",
            "entity": None,
            "location_text": None if plain_context else normalized or None,
            "uses_current_location": plain_context,
            "usage": None,
            "min_visible_floors": None,
            "match_status": None,
            "max_confidence": None,
        }
    if not entity:
        errors.append("A supported asset or building target is required")

    satellite_requested = any(
        re.search(rf"\b{re.escape(alias)}\b", lowered)
        for aliases in SATELLITE_ENTITIES.values()
        for alias in aliases
    )
    domain = (
        "satellite_intelligence" if satellite_requested
        else "building_property" if entity == "building"
        else "urban_intelligence"
    )
    count_requested = bool(re.search(r"\bhow many\b|\bcount\b", lowered))
    unmatched = bool(re.search(r"\bunmatched\b|\bno matching\b", lowered))
    matched = bool(re.search(r"\bmatched\b|\bwith matching\b", lowered))
    if matched and unmatched:
        errors.append("Matched and unmatched filters cannot be combined")
    intent = (
        "count_asset" if count_requested and entity != "building"
        else "count_buildings" if count_requested
        else "find_unmatched_buildings" if entity == "building" and unmatched
        else "find_buildings" if entity == "building"
        else "find_assets"
    )
    return {
        "raw_query": normalized,
        "valid": not errors,
        "errors": errors,
        "domain": domain,
        "intent": intent,
        "entity": entity,
        "location_text": location,
        "uses_current_location": uses_current_location,
        "usage": (
            "commercial" if re.search(r"\bcommercial\b", lowered)
            else "residential" if re.search(r"\bresidential\b", lowered)
            else None
        ),
        "min_visible_floors": _floor_threshold(normalized),
        "match_status": "unmatched" if unmatched else "matched" if matched else None,
        "max_confidence": 0.69 if re.search(r"\blow[ -]confidence\b", lowered) else None,
    }


def route_query(
    query: str,
    allow_google: bool = True,
    context_street_id: str | None = None,
) -> dict:
    structured = parse_query(query)
    if context_street_id and not structured["location_text"]:
        structured["errors"] = [
            message for message in structured["errors"]
            if not message.startswith("A street or place after")
        ]
        structured["uses_current_location"] = True
        structured["valid"] = not structured["errors"]
    if not structured["valid"]:
        return {
            "status": "validation_error", "structured_query": structured,
            "resolution": None, "streetview_preparation": None,
            "observations": [], "result_count": 0,
            "message": "; ".join(structured["errors"]),
        }
    if structured["uses_current_location"]:
        street = (
            get_complete_resolved_street(context_street_id)
            if context_street_id else None
        )
        if not street:
            return {
                "status": "location_context_required", "structured_query": structured,
                "resolution": None, "streetview_preparation": None,
                "observations": [], "result_count": 0,
                "message": "Select or query a named street before using the current street.",
            }
        resolution = {
            "status": "resolved", "query": street["display_name"], "cached": True,
            "google_requests": 0, "street": street, "candidates": [], "error_code": None,
        }
    else:
        resolution = resolve_location(structured["location_text"], allow_google)
    if resolution["status"] != "resolved" or not resolution.get("street"):
        return {
            "status": resolution["status"], "structured_query": structured,
            "resolution": resolution, "streetview_preparation": None,
            "observations": [], "result_count": 0,
            "message": _resolution_message(resolution),
        }
    street = resolution["street"]
    preparation = prepare_resolved_street(street["street_id"])
    if structured["domain"] == "location":
        return {
            "status": "success", "structured_query": structured,
            "resolution": resolution, "streetview_preparation": preparation,
            "observations": [], "result_count": 0,
            "message": f"{street['display_name']} is selected as the Analysis Street.",
        }
    if structured["domain"] == "satellite_intelligence":
        return {
            "status": "domain_unavailable", "structured_query": structured,
            "resolution": resolution, "streetview_preparation": preparation,
            "observations": [], "result_count": 0,
            "message": "Satellite intelligence is not connected yet for this Analysis Street.",
        }
    if not preparation or preparation["status"] != "ready":
        return {
            "status": "no_street_view", "structured_query": structured,
            "resolution": resolution, "streetview_preparation": preparation,
            "observations": [], "result_count": 0,
            "message": "No validated Street View preparation is available for this street",
        }
    observations = filter_observations(
        get_mock_observations(street["street_id"]) or [], structured
    )
    count = len(observations)
    return {
        "status": "success" if count else "no_observations",
        "structured_query": structured,
        "resolution": resolution,
        "streetview_preparation": preparation,
        "observations": observations,
        "result_count": count,
        "message": (
            f"{count} observation{'s' if count != 1 else ''} found on "
            f"{street['display_name']}."
            if count else "No matching observations were found."
        ),
        "data_source": "MOCK_PRE_AI",
        "is_mock": True,
    }
