from services.ai_observation_service import list_urban_asset_observations
from services.location_resolution_service import get_complete_resolved_street
from services.nova_lite_inference_service import get_nova_lite_inference_service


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
