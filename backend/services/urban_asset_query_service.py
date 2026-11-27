from math import asin, cos, radians, sin, sqrt

from services.ai_observation_service import (
    list_building_observations,
    list_urban_asset_observations,
)
from services.location_resolution_service import get_complete_resolved_street
from services.nova_lite_inference_service import get_nova_lite_inference_service
from services.streetview_service import generate_roads_sample_points


_ASSET_LABELS = {
    "road_sign": "road sign",
    "electric_pole": "electric pole",
    "street_light": "street light",
    "transformer": "transformer",
    "dustbin": "dustbin",
    "street_board": "street board",
}
_ASSET_CLASS_TERMS = {
    "road_sign": {"road sign", "road signs", "traffic sign", "traffic signs"},
    "electric_pole": {
        "electric pole", "electric poles", "utility pole", "utility poles",
    },
    "street_light": {
        "street light", "street lights", "streetlight", "streetlights",
    },
    "transformer": {"transformer", "transformers"},
    "dustbin": {
        "dustbin", "dustbins", "trash bin", "trash bins", "garbage bin",
        "garbage bins", "waste bin", "waste bins",
    },
    "street_board": {"street board", "street boards", "signboard", "signboards"},
}


class UrbanAssetQueryStreetNotFound(ValueError):
    pass


def _distance_m(first: tuple[float, float], second: tuple[float, float]) -> float:
    lat1, lon1 = map(radians, first)
    lat2, lon2 = map(radians, second)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 6371000 * 2 * asin(sqrt(value))


def _point(geometry: object) -> tuple[float, float] | None:
    if not isinstance(geometry, dict) or geometry.get("type") != "Point":
        return None
    coordinates = geometry.get("coordinates")
    if (not isinstance(coordinates, list) or len(coordinates) < 2
            or not all(isinstance(value, (int, float)) for value in coordinates[:2])):
        return None
    return float(coordinates[1]), float(coordinates[0])


def _base_result(structured_query: dict, *, status: str, message: str) -> dict:
    return {
        "status": status,
        "domain": structured_query["domain"],
        "structured_query": structured_query,
        "data_source": "SAVED_AI_OBSERVATIONS",
        "is_mock": False,
        "inference_triggered": False,
        "result_count": 0,
        "returned_count": 0,
        "truncated": False,
        "observations": [],
        "building_observations": [],
        "review_queue": [],
        "gap_locations": [],
        "property_records_available": False,
        "requires_confirmation": False,
        "message": message,
    }


def query_street_intelligence(
    query: str,
    street_id: str,
    model_provider: str | None = None,
) -> dict:
    street = get_complete_resolved_street(street_id)
    if not street:
        raise UrbanAssetQueryStreetNotFound("Selected Analysis Street was not found")
    structured = get_nova_lite_inference_service().interpret_intelligence_query(query)

    if structured["operation"] == "analyze":
        result = _base_result(
            structured, status="confirmation_required",
            message=(
                "This request needs a new Google Street View analysis. Review the selected street "
                "and start the existing analysis action to approve imagery and model usage. No new "
                "imagery or inference was started by this text query."
            ),
        )
        result["requires_confirmation"] = True
        return result

    if structured["domain"] in {"satellite", "other"}:
        return _base_result(
            structured, status="domain_unavailable",
            message="This query is not a saved street-level urban or building observation request.",
        )

    if structured["domain"] in {"building", "combined"}:
        building_result = list_building_observations(street["street_id"], limit=1000)
        buildings = building_result["observations"]
        use_filter = structured["building_use"]
        if use_filter not in {"all", "unknown"}:
            buildings = [item for item in buildings if item.get("building_use") == use_filter]
        minimum_floors = structured["minimum_visible_floors"]
        if minimum_floors >= 0:
            buildings = [item for item in buildings
                         if isinstance(item.get("visible_floors"), int)
                         and item["visible_floors"] >= minimum_floors]
        if structured["operation"] == "review_queue":
            ceiling = float(structured["maximum_floor_confidence"])
            buildings = [item for item in buildings
                         if isinstance(item.get("floor_confidence"), (int, float))
                         and item["floor_confidence"] <= ceiling]
        if structured["property_match_status"] != "any":
            return _base_result(
                structured, status="property_records_unavailable",
                message=(
                    "Authoritative property-record matching is Not available for this study area. "
                    "The app will not label saved building observations as matched or unmatched "
                    "until an official property dataset and match key are connected."
                ),
            )
        message = (
            f"Found {len(buildings)} saved building observation"
            f"{'s' if len(buildings) != 1 else ''} on {street['display_name']}."
        )
        result = _base_result(
            structured, status="success" if buildings else "no_observations", message=message,
        )
        result["building_observations"] = buildings
        result["review_queue"] = buildings if structured["operation"] == "review_queue" else []
        result["result_count"] = len(buildings)
        result["returned_count"] = len(buildings)
        if structured["operation"] == "review_queue":
            result["message"] += " These low-confidence floor counts are ready for human review; no review status was changed automatically."
        if structured["domain"] == "building":
            return result
    else:
        result = _base_result(structured, status="no_observations", message="")

    asset_type = structured["asset_type"]
    if asset_type == "unknown":
        return _base_result(
            structured, status="unsupported_query",
            message="The requested saved urban-asset class is not supported.",
        )
    urban = list_urban_asset_observations(
        street_id=street["street_id"], road_ids=street["road_ids"],
        asset_type=None if asset_type == "all" else asset_type,
        model_provider=model_provider, search_terms=structured["search_terms"],
        limit=1000, offset=0,
    )
    observations = urban["observations"]
    if structured["operation"] == "gap":
        interval = structured["interval_m"] or 50
        interval = min(500, max(5, interval))
        samples = generate_roads_sample_points(street["road_ids"], interval)
        observed_points = [point for item in observations
                           if (point := _point(item.get("observation_location"))) is not None]
        gaps = [{
            "road_id": sample["road_id"],
            "sample_index": sample["sample_index"],
            "interval_m": interval,
            "location": {"type": "Point", "coordinates": [sample["longitude"], sample["latitude"]]},
        } for sample in samples if not any(
            _distance_m((sample["latitude"], sample["longitude"]), observed) <= interval
            for observed in observed_points
        )]
        result["gap_locations"] = gaps
        result["result_count"] = len(gaps)
        result["returned_count"] = len(gaps)
        result["status"] = "success" if gaps else "no_observations"
        result["message"] = (
            f"Found {len(gaps)} sampled location{'s' if len(gaps) != 1 else ''} on "
            f"{street['display_name']} without a saved {asset_type.replace('_', ' ')} observation "
            f"within {interval} m. These are evidence gaps, not confirmed missing assets."
        )
        return result

    combined_observations = result["observations"] + observations
    result["observations"] = combined_observations
    result["result_count"] += len(observations)
    result["returned_count"] += len(observations)
    result["status"] = "success" if result["result_count"] else "no_observations"
    result["message"] = (
        f"Found {result['result_count']} saved observation"
        f"{'s' if result['result_count'] != 1 else ''} on {street['display_name']}."
    )
    return result


def query_urban_asset_inventory(
    query: str,
    street_id: str,
    model_provider: str | None = None,
) -> dict:
    street = get_complete_resolved_street(street_id)
    if not street:
        raise UrbanAssetQueryStreetNotFound("Selected Analysis Street was not found")

    structured_query = get_nova_lite_inference_service().interpret_urban_asset_query(
        query
    )
    domain = structured_query["domain"]
    if domain != "urban":
        return {
            "status": "domain_unavailable",
            "domain": domain,
            "structured_query": structured_query,
            "data_source": "SAVED_AI_OBSERVATIONS",
            "is_mock": False,
            "result_count": 0,
            "returned_count": 0,
            "truncated": False,
            "observations": [],
            "message": (
                "For now, the query box searches saved urban asset observations "
                "on the selected Analysis Street. Building and satellite queries "
                "will be connected in a later step."
            ),
        }

    asset_type = structured_query["asset_type"]
    if asset_type == "unknown":
        return {
            "status": "unsupported_query",
            "domain": domain,
            "structured_query": structured_query,
            "data_source": "SAVED_AI_OBSERVATIONS",
            "is_mock": False,
            "result_count": 0,
            "returned_count": 0,
            "truncated": False,
            "observations": [],
            "message": (
                "I can currently search saved road signs, electric poles, street "
                "lights, transformers, dustbins, and street boards."
            ),
        }

    terms = [
        term for term in structured_query["search_terms"]
        if " ".join(term.casefold().split())
        not in _ASSET_CLASS_TERMS.get(asset_type, set())
    ]
    structured_query = {**structured_query, "search_terms": terms}
    result = list_urban_asset_observations(
        street_id=street["street_id"],
        road_ids=street["road_ids"],
        asset_type=None if asset_type == "all" else asset_type,
        model_provider=model_provider,
        search_terms=structured_query["search_terms"],
        limit=1000,
        offset=0,
    )
    count = result["total"]
    returned_count = len(result["observations"])
    label = (
        "urban asset"
        if asset_type == "all"
        else _ASSET_LABELS[asset_type]
    )
    qualifier = f" matching {' '.join(terms)!r}" if terms else ""
    if structured_query["intent"] == "count":
        message = (
            f"There {'is' if count == 1 else 'are'} {count} saved {label} "
            f"observation{'s' if count != 1 else ''}{qualifier} on "
            f"{street['display_name']}."
        )
    elif count:
        message = (
            f"Found {count} saved {label} observation"
            f"{'s' if count != 1 else ''}{qualifier} on {street['display_name']}. "
            "Matching observations are shown on the map."
        )
    elif terms:
        message = (
            f"No saved {label} observations matching {', '.join(terms)!r} were "
            f"found on {street['display_name']}."
        )
    else:
        message = f"No saved {label} observations were found on {street['display_name']}."

    if count > returned_count:
        message += f" Showing the first {returned_count} map markers."

    return {
        "status": "success" if count else "no_observations",
        "domain": domain,
        "structured_query": structured_query,
        "data_source": result["data_source"],
        "is_mock": result["is_mock"],
        "result_count": count,
        "returned_count": returned_count,
        "truncated": count > returned_count,
        "observations": result["observations"],
        "message": message,
    }
