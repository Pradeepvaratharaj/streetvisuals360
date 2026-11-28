"""Grounded natural-language queries over saved field-area observations."""

from __future__ import annotations

import os
import re

from services.ai_observation_service import (
    list_building_observations,
    list_urban_asset_observations,
)
from services.nova_lite_inference_service import get_nova_lite_inference_service
from services.building_footprint_comparison_service import compute_use_overlay
from services.urban_asset_inference_service import (
    InferenceConfigurationError,
    UrbanAssetInferenceError,
)


PAGE_SIZE = 1000

_LOCAL_ASSET_ALIASES = {
    "road_sign": ("road sign", "traffic sign", "sign board", "signboard"),
    "electric_pole": ("electric pole", "electricity pole", "power pole", "utility pole"),
    "street_light": ("street light", "streetlight", "lamp post"),
    "transformer": ("transformer",),
    "dustbin": ("dustbin", "waste bin", "garbage bin", "trash bin"),
    "street_board": ("street board", "street name board", "name board"),
    "tree": ("tree",),
    "government_building": ("government building", "government office"),
}


def _contains_alias(query: str, alias: str) -> bool:
    return re.search(rf"\b{re.escape(alias)}s?\b", query) is not None


def _local_query_plan(query: str) -> dict | None:
    """Cover common saved-data requests when the configured NLU is unavailable."""
    normalized = " ".join(query.casefold().split())
    building_requested = bool(re.search(
        r"\b(buildings?|properties|facades?|houses?|homes?|footprints?|polygons?)\b",
        normalized,
    ))
    asset_type = next(
        (
            canonical
            for canonical, aliases in _LOCAL_ASSET_ALIASES.items()
            if any(_contains_alias(normalized, alias) for alias in aliases)
        ),
        None,
    )
    all_requested = bool(re.search(r"\b(all|every|everything)\b", normalized))
    asset_requested = asset_type is not None or bool(
        re.search(r"\b(assets?|infrastructure|observations?|detections?)\b", normalized)
    )
    if not building_requested and not asset_requested:
        return None
    domain = (
        "combined" if building_requested and asset_requested
        else "building" if building_requested
        else "urban"
    )
    range_match = re.search(
        r"\b(?:between|from)\s+(\d+)\s+(?:and|to)\s+(\d+)\s+(?:visible\s+)?floors?\b",
        normalized,
    )
    greater_match = re.search(r"\b(?:more than|over|greater than)\s+(\d+)\s+(?:visible\s+)?floors?\b", normalized)
    less_match = re.search(r"\b(?:fewer than|less than|under)\s+(\d+)\s+(?:visible\s+)?floors?\b", normalized)
    exact_match = re.search(r"\b(?:exactly\s+)?(\d+)\s+(?:visible\s+)?(?:floors?|storeys?|stories?)\b", normalized)
    if range_match:
        floor_operator, floor_value, floor_max = "between", int(range_match.group(1)), int(range_match.group(2))
    elif greater_match:
        floor_operator, floor_value, floor_max = "gt", int(greater_match.group(1)), None
    elif less_match:
        floor_operator, floor_value, floor_max = "lt", int(less_match.group(1)), None
    elif exact_match:
        floor_operator, floor_value, floor_max = "eq", int(exact_match.group(1)), None
    else:
        floor_operator, floor_value, floor_max = "any", None, None
    minimum_floors = floor_value + 1 if floor_operator == "gt" and floor_value is not None else -1
    return {
        "domain": domain,
        "operation": (
            "review_queue" if building_requested and "low confidence" in normalized
            else "count" if re.search(r"\b(count|how many)\b", normalized)
            else "show"
        ),
        "asset_type": asset_type or ("all" if asset_requested or all_requested else "unknown"),
        "building_use": (
            "commercial" if "commercial" in normalized
            else "residential" if (
                "residential" in normalized
                or re.search(r"\b(houses?|homes?)\b", normalized)
            )
            else "mixed_use" if re.search(r"\bmixed[ -]?use\b", normalized)
            else "all"
        ),
        "minimum_visible_floors": minimum_floors,
        "floor_operator": floor_operator,
        "floor_value": floor_value,
        "floor_max": floor_max,
        "maximum_floor_confidence": 0.69 if "low confidence" in normalized else 1,
        "property_match_status": (
            "unmatched" if "unmatched" in normalized
            else "matched" if "matched" in normalized
            else "any"
        ),
        "interval_m": 0,
        "search_terms": [],
    }


def _result(structured: dict, status: str, message: str) -> dict:
    return {
        "status": status,
        "domain": structured["domain"],
        "structured_query": structured,
        "data_source": "SAVED_AI_OBSERVATIONS",
        "is_mock": False,
        "result_count": 0,
        "returned_count": 0,
        "truncated": False,
        "observations": [],
        "building_observations": [],
        "building_footprints": {"type": "FeatureCollection", "features": []},
        "unique_building_count": 0,
        "review_queue": [],
        "gap_locations": [],
        "property_records_available": False,
        "requires_confirmation": False,
        "inference_triggered": False,
        "message": message,
    }


def _maximum_results() -> int:
    try:
        value = int(os.getenv("FIELD_AREA_QUERY_MAX_RESULTS", "10000"))
    except ValueError:
        value = 10000
    return min(50000, max(PAGE_SIZE, value))


def _urban_pages(asset_type: str, search_terms: list[str]) -> tuple[list[dict], int, bool]:
    maximum = _maximum_results()
    first = list_urban_asset_observations(
        asset_type=None if asset_type == "all" else asset_type,
        search_terms=search_terms,
        limit=PAGE_SIZE,
        offset=0,
    )
    observations = list(first["observations"])
    total = int(first["total"])
    for offset in range(PAGE_SIZE, min(total, maximum), PAGE_SIZE):
        page = list_urban_asset_observations(
            asset_type=None if asset_type == "all" else asset_type,
            search_terms=search_terms,
            limit=min(PAGE_SIZE, maximum - offset),
            offset=offset,
            include_total=False,
        )
        observations.extend(page["observations"])
    return observations[:maximum], total, total > maximum


def _building_pages() -> tuple[list[dict], int, bool]:
    maximum = _maximum_results()
    first = list_building_observations(study_area=True, limit=PAGE_SIZE, offset=0)
    observations = list(first["observations"])
    total = int(first["total"])
    for offset in range(PAGE_SIZE, min(total, maximum), PAGE_SIZE):
        page = list_building_observations(
            study_area=True,
            limit=min(PAGE_SIZE, maximum - offset),
            offset=offset,
        )
        observations.extend(page["observations"])
    return observations[:maximum], total, total > maximum


def query_field_area_observations(query: str) -> dict:
    interpretation = "AWS_BEDROCK_NOVA_LITE"
    try:
        structured = get_nova_lite_inference_service().interpret_intelligence_query(
            query,
            scope="field_area",
        )
    except (InferenceConfigurationError, UrbanAssetInferenceError):
        structured = _local_query_plan(query)
        if structured is None:
            raise
        interpretation = "LOCAL_VALIDATED_FALLBACK"
    if structured["operation"] == "analyze":
        result = _result(
            structured,
            "confirmation_required",
            "This request asks for new analysis. No imagery or model analysis was started.",
        )
        result["requires_confirmation"] = True
        return result
    if structured["operation"] == "gap":
        return _result(
            structured,
            "domain_unavailable",
            "Field-area evidence-gap routing requires a selected street or road range.",
        )
    if structured["domain"] in {"satellite", "other"}:
        return _result(
            structured,
            "domain_unavailable",
            "This request is not a saved field-area urban or building observation query.",
        )
    if structured["property_match_status"] != "any":
        return _result(
            structured,
            "property_records_unavailable",
            "Authoritative property-record matching is Not available for this study area.",
        )

    result = _result(structured, "no_observations", "")
    result["query_interpretation"] = interpretation
    truncated = False
    source_total = 0
    if structured["domain"] in {"urban", "combined"}:
        asset_type = structured["asset_type"]
        if asset_type == "unknown":
            return _result(
                structured,
                "unsupported_query",
                "The requested saved urban-asset class is not supported.",
            )
        observations, total, was_truncated = _urban_pages(
            asset_type,
            structured["search_terms"],
        )
        result["observations"] = observations
        source_total += total
        truncated = truncated or was_truncated

    if structured["domain"] in {"building", "combined"}:
        buildings, total, was_truncated = _building_pages()
        use_filter = structured["building_use"]
        if use_filter not in {"all", "unknown"}:
            buildings = [item for item in buildings if item.get("building_use") == use_filter]
        floor_operator = structured.get("floor_operator", "any")
        floor_value = structured.get("floor_value")
        floor_max = structured.get("floor_max")
        minimum_floors = structured["minimum_visible_floors"]
        if floor_operator != "any" and floor_value is not None:
            def matches_floor(item: dict) -> bool:
                value = item.get("visible_floors")
                if not isinstance(value, int):
                    return False
                if floor_operator == "eq": return value == floor_value
                if floor_operator == "gt": return value > floor_value
                if floor_operator == "lt": return value < floor_value
                if floor_operator == "between": return floor_max is not None and floor_value <= value <= floor_max
                return True
            buildings = [item for item in buildings if matches_floor(item)]
        elif minimum_floors >= 0:
            buildings = [
                item for item in buildings
                if isinstance(item.get("visible_floors"), int)
                and item["visible_floors"] >= minimum_floors
            ]
        if structured["operation"] == "review_queue":
            ceiling = float(structured["maximum_floor_confidence"])
            buildings = [
                item for item in buildings
                if isinstance(item.get("floor_confidence"), (int, float))
                and item["floor_confidence"] <= ceiling
            ]
            result["review_queue"] = buildings
        result["building_observations"] = buildings
        overlay = compute_use_overlay()
        footprint_features = list(overlay["features"])
        if use_filter not in {"all", "unknown"}:
            footprint_features = [
                feature for feature in footprint_features
                if feature.get("properties", {}).get("use_class") == use_filter
            ]
        if floor_operator != "any" and floor_value is not None:
            footprint_features = [
                feature for feature in footprint_features
                if matches_floor(feature.get("properties", {}))
            ]
        elif minimum_floors >= 0:
            footprint_features = [
                feature for feature in footprint_features
                if isinstance(feature.get("properties", {}).get("visible_floors"), int)
                and feature["properties"]["visible_floors"] >= minimum_floors
            ]
        if structured["operation"] == "review_queue":
            ceiling = float(structured["maximum_floor_confidence"])
            footprint_features = [
                feature for feature in footprint_features
                if isinstance(feature.get("properties", {}).get("floor_confidence"), (int, float))
                and feature["properties"]["floor_confidence"] <= ceiling
            ]
            for feature in footprint_features:
                feature["properties"]["style_class"] = "low_confidence"
        result["building_footprints"] = {
            "type": "FeatureCollection", "features": footprint_features,
        }
        result["unique_building_count"] = len(footprint_features)
        source_total += total
        truncated = truncated or was_truncated

    returned = len(result["observations"]) + (
        result["unique_building_count"]
        if structured["domain"] == "building"
        else len(result["building_observations"])
    )
    result["result_count"] = returned
    result["returned_count"] = returned
    result["truncated"] = truncated
    result["status"] = "success" if returned else "no_observations"
    label = "observation" if returned == 1 else "observations"
    result["message"] = (
        f"Showing {returned} saved field-area {label}."
        if returned
        else "No saved observations matched this field-area query. This is not proof of absence."
    )
    if truncated:
        result["message"] += f" The response is limited; {source_total} source records matched."
    return result
