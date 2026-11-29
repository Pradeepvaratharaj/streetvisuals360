"""Bedrock Converse orchestration for the Field Area Assistant."""

from __future__ import annotations

import ast
import json
import math
import operator
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from database import get_database_connection
from services.ai_observation_service import (
    list_building_observations,
    list_urban_asset_observations,
)
from services.context_service import (
    append_conversation_message,
    get_or_create_conversation,
    load_conversation_context,
    load_conversation_history,
)
from services.intent_service import build_assistant_system_prompt
from services.location_resolution_service import (
    get_complete_resolved_street,
    list_resolved_streets,
    resolve_location,
)
from services.rooftop_solar_review_service import list_buildings as list_satellite_reviews
from services.streetview_service import get_streetview_summary
from services.spatial_analysis_service import (
    analyze_asset_intervals,
    analyze_building_footprints,
    analyze_building_observations,
    create_floor_review_queue,
    measure_spatial_object,
)


ASSET_TYPES = {
    "road_sign", "electric_pole", "street_light", "transformer",
    "dustbin", "street_board", "tree", "government_building",
}
URBAN_ANALYSIS_TYPES = {
    "road", "road-condition", "trees", "accessibility",
    "infrastructure-condition", "gap-analysis", "maintenance",
    "field-verification",
}
DOMAINS = {
    "location", "urban_intelligence", "building_property",
    "satellite_intelligence",
}


class AssistantConfigurationError(RuntimeError):
    pass


class AssistantModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class AssistantSettings:
    region: str
    profile: str | None
    model_id: str
    max_tokens: int
    max_tool_rounds: int
    history_messages: int
    timeout_seconds: int

    @classmethod
    def from_environment(cls) -> "AssistantSettings":
        model_id = (
            os.getenv("ASSISTANT_MODEL_ID")
            or os.getenv("NOVA_LITE_MODEL_ID")
            or ""
        ).strip()
        if not model_id:
            raise AssistantConfigurationError(
                "ASSISTANT_MODEL_ID is not configured"
            )
        try:
            max_tokens = int(os.getenv("ASSISTANT_MAX_TOKENS", "1200"))
            max_rounds = int(os.getenv("ASSISTANT_MAX_TOOL_ROUNDS", "4"))
            history = int(os.getenv("ASSISTANT_HISTORY_MESSAGES", "24"))
            timeout = int(os.getenv("ASSISTANT_TIMEOUT_SECONDS", "45"))
        except ValueError as error:
            raise AssistantConfigurationError(
                "Assistant numeric settings must be integers"
            ) from error
        if not 128 <= max_tokens <= 4096:
            raise AssistantConfigurationError(
                "ASSISTANT_MAX_TOKENS must be between 128 and 4096"
            )
        if not 1 <= max_rounds <= 10 or not 2 <= history <= 50:
            raise AssistantConfigurationError("Assistant limits are invalid")
        if not 10 <= timeout <= 120:
            raise AssistantConfigurationError(
                "ASSISTANT_TIMEOUT_SECONDS must be between 10 and 120"
            )
        return cls(
            region=(
                os.getenv("ASSISTANT_AWS_REGION")
                or os.getenv("NOVA_LITE_AWS_REGION")
                or os.getenv("AWS_REGION")
                or "ap-south-1"
            ).strip(),
            profile=(
                os.getenv("ASSISTANT_AWS_PROFILE")
                or os.getenv("NOVA_LITE_AWS_PROFILE")
                or os.getenv("AWS_PROFILE")
                or None
            ),
            model_id=model_id,
            max_tokens=max_tokens,
            max_tool_rounds=max_rounds,
            history_messages=history,
            timeout_seconds=timeout,
        )


@dataclass
class ToolExecution:
    result: dict[str, Any]
    ui: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    schema: dict[str, Any]
    handler: Callable[[dict[str, Any], dict[str, Any]], ToolExecution]

    def bedrock_spec(self) -> dict:
        return {
            "toolSpec": {
                "name": self.name,
                "description": self.description,
                "inputSchema": {"json": self.schema},
            }
        }


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Decimal):
        return float(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _string(value: Any, name: str, *, maximum: int = 160) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    normalized = " ".join(value.split())
    if len(normalized) > maximum:
        raise ValueError(f"{name} is too long")
    return normalized


def _integer(value: Any, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _selected_street(arguments: dict, context: dict) -> str | None:
    value = arguments.get("street_id") or context.get("selected_street_id")
    if value is None:
        return None
    return _string(value, "street_id", maximum=120)


def _resolve_location_tool(arguments: dict, _: dict) -> ToolExecution:
    location_text = _string(arguments.get("location_text"), "location_text")
    result = resolve_location(location_text, allow_google=False)
    street = result.get("street")
    ui = {"domain": "location"}
    if street:
        ui["street"] = street
    return ToolExecution(
        result={
            "status": result.get("status"),
            "query": result.get("query"),
            "street": street,
            "candidates": result.get("candidates", [])[:10],
            "external_lookup_used": False,
        },
        ui=ui,
    )


def _search_streets_tool(arguments: dict, _: dict) -> ToolExecution:
    query = arguments.get("query", "")
    if not isinstance(query, str):
        raise ValueError("query must be a string")
    query = " ".join(query.casefold().split())[:160]
    limit = _integer(arguments.get("limit", 10), "limit", 1, 25)
    streets = list_resolved_streets()
    if query:
        streets = [
            street for street in streets
            if query in str(street.get("display_name", "")).casefold()
        ]
    compact = [
        {
            "street_id": street["street_id"],
            "display_name": street["display_name"],
            "road_ids": street["road_ids"],
            "center": street.get("center"),
            "source": street.get("source"),
        }
        for street in streets[:limit]
    ]
    return ToolExecution({"count": len(compact), "streets": compact})


def _urban_assets_tool(arguments: dict, context: dict) -> ToolExecution:
    street_id = _selected_street(arguments, context)
    asset_type = arguments.get("asset_type")
    if asset_type in {None, "all"}:
        asset_type = None
    elif asset_type not in ASSET_TYPES:
        raise ValueError("asset_type is not supported")
    limit = _integer(arguments.get("limit", 200), "limit", 1, 500)
    model_provider = arguments.get("model_provider")
    if model_provider is not None:
        model_provider = _string(model_provider, "model_provider", maximum=80)
    road_ids = None
    street = None
    if street_id:
        street = get_complete_resolved_street(street_id)
        if not street:
            raise ValueError("street_id was not found")
        road_ids = street["road_ids"]
    result = list_urban_asset_observations(
        street_id=street_id,
        road_ids=road_ids,
        asset_type=asset_type,
        model_provider=model_provider,
        limit=limit,
        offset=0,
    )
    observations = result["observations"]
    items = [
        {
            "observation_id": item.get("observation_id"),
            "asset_type": item.get("asset_type"),
            "confidence": item.get("confidence"),
            "street_id": item.get("street_id"),
            "road_id": item.get("road_id"),
            "review_status": item.get("review_status"),
        }
        for item in observations[:100]
    ]
    return ToolExecution(
        result={
            "data_source": result["data_source"],
            "scope": street["display_name"] if street else "official study area",
            "asset_type": asset_type or "all",
            "total": result["total"],
            "returned": len(observations),
            "truncated": result["total"] > len(observations),
            "items": items,
            "evidence_note": "Saved AI observations are not confirmed unique assets.",
        },
        ui={
            "domain": "urban_intelligence",
            "asset_type": asset_type,
            "street": street,
            "urban_observations": observations,
        },
    )


def _building_observations_tool(arguments: dict, context: dict) -> ToolExecution:
    street_id = _selected_street(arguments, context)
    limit = _integer(arguments.get("limit", 500), "limit", 1, 1000)
    street = None
    if street_id:
        street = get_complete_resolved_street(street_id)
        if not street:
            raise ValueError("street_id was not found")
        result = list_building_observations(street_id=street_id, limit=limit)
    else:
        result = list_building_observations(study_area=True, limit=limit)
    use = arguments.get("building_use", "all")
    if use not in {
        "all", "residential", "commercial", "mixed_use", "industrial",
        "educational", "government", "institutional", "religious", "unknown",
    }:
        raise ValueError("building_use is not supported")
    minimum_floors = _integer(
        arguments.get("minimum_visible_floors", 0),
        "minimum_visible_floors", 0, 100,
    )
    buildings = result["observations"]
    if use != "all":
        buildings = [item for item in buildings if item.get("building_use") == use]
    if minimum_floors:
        buildings = [
            item for item in buildings
            if isinstance(item.get("visible_floors"), int)
            and item["visible_floors"] >= minimum_floors
        ]
    items = [
        {
            "observation_id": item.get("observation_id"),
            "building_use": item.get("building_use"),
            "visible_floors": item.get("visible_floors"),
            "confidence": item.get("confidence"),
            "floor_confidence": item.get("floor_confidence"),
            "review_status": item.get("review_status"),
        }
        for item in buildings[:100]
    ]
    footprint_analysis = None
    if use in {
        "residential", "commercial", "mixed_use", "industrial",
        "educational", "government", "institutional", "religious",
    }:
        conversation_id, user_id = _spatial_context(context)
        footprint_analysis = analyze_building_footprints(
            conversation_id=conversation_id,
            user_id=user_id,
            use_class=use,
            floor_operator="gte" if minimum_floors > 0 else "any",
            floor_value=minimum_floors if minimum_floors > 0 else None,
            street_id=street_id,
        )
    result_payload = {
        "data_source": "SAVED_AI_OBSERVATIONS",
        "scope": street["display_name"] if street else "official study area",
        "filters": {
            "building_use": use,
            "minimum_visible_floors": minimum_floors,
        },
        "matching_count": len(buildings),
        "source_total": result["total"],
        "returned": len(buildings),
        "items": items,
        "evidence_note": (
            "These are facade/camera observations, not confirmed unique buildings "
            "or property records."
        ),
    }
    ui_payload: dict[str, Any] = {
        "domain": "building_property",
        "street": street,
        "building_observations": buildings,
    }
    if footprint_analysis:
        result_payload["footprint_geometry"] = _spatial_model_result(footprint_analysis)
        result_payload["map_geometry_note"] = (
            "The map polygon layer uses classified Open Buildings footprints; "
            "the observation records remain supporting facade evidence."
        )
        ui_payload.update({
            "building_use": use,
            "building_observations": None,
            "spatial_analysis": footprint_analysis,
        })
    return ToolExecution(
        result=result_payload,
        ui=ui_payload,
    )


def _building_footprints_tool(arguments: dict, context: dict) -> ToolExecution:
    conversation_id, user_id = _spatial_context(context)
    use_class = arguments.get("use_class", "all")
    if use_class not in {
        "all", "residential", "commercial", "mixed_use", "other", "unclassified",
        "industrial", "educational", "government", "institutional", "religious",
    }:
        raise ValueError("use_class is not supported")
    floor_operator = arguments.get("floor_operator", "any")
    if floor_operator not in {"any", "eq", "gt", "gte", "lt", "lte", "between"}:
        raise ValueError("floor_operator is not supported")
    floor_value = arguments.get("floor_value")
    floor_max = arguments.get("floor_max")
    for value, name in ((floor_value, "floor_value"), (floor_max, "floor_max")):
        if value is not None:
            _integer(value, name, 0, 100)
    if floor_operator != "any" and floor_value is None:
        raise ValueError("floor_value is required for the selected floor_operator")
    if floor_operator == "between" and (floor_max is None or floor_max < floor_value):
        raise ValueError("floor_max must be at least floor_value for a range")
    maximum_confidence = arguments.get("maximum_floor_confidence")
    if maximum_confidence is not None:
        if isinstance(maximum_confidence, bool) or not isinstance(maximum_confidence, (int, float)):
            raise ValueError("maximum_floor_confidence must be a number")
        maximum_confidence = float(maximum_confidence)
        if not 0 <= maximum_confidence <= 1:
            raise ValueError("maximum_floor_confidence must be between 0 and 1")
    road_buffer_m = arguments.get("road_buffer_m")
    if road_buffer_m is not None:
        if isinstance(road_buffer_m, bool) or not isinstance(road_buffer_m, (int, float)):
            raise ValueError("road_buffer_m must be a number")
        road_buffer_m = float(road_buffer_m)
        if not 1 <= road_buffer_m <= 5000:
            raise ValueError("road_buffer_m must be between 1 and 5000")
    property_status = arguments.get("property_match_status", "any")
    if property_status not in {"any", "potentially_unmatched"}:
        raise ValueError("property_match_status is not supported")
    street_id = _selected_street(arguments, context)
    result = analyze_building_footprints(
        conversation_id=conversation_id, user_id=user_id, use_class=use_class,
        floor_operator=floor_operator, floor_value=floor_value, floor_max=floor_max,
        maximum_floor_confidence=maximum_confidence, street_id=street_id,
        road_buffer_m=road_buffer_m, property_match_status=property_status,
    )
    return ToolExecution(result=_spatial_model_result(result), ui={
        "domain": "building_property",
        "building_use": use_class if use_class != "all" else None,
        "spatial_analysis": result,
    })


def _parcel_tool(arguments: dict, _: dict) -> ToolExecution:
    survey_number = arguments.get("survey_number")
    parcel_id = arguments.get("parcel_id")
    if not survey_number and not parcel_id:
        raise ValueError("survey_number or parcel_id is required")
    clauses = []
    parameters: list[Any] = []
    if survey_number:
        clauses.append("LOWER(survey_number)=LOWER(%s)")
        parameters.append(_string(survey_number, "survey_number", maximum=100))
    if parcel_id:
        clauses.append("LOWER(parcel_id)=LOWER(%s)")
        parameters.append(_string(parcel_id, "parcel_id", maximum=100))
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT parcel_id, survey_number, street_name, locality, data_source,
                       ST_AsGeoJSON(geometry)::jsonb
                FROM parcels WHERE """ + " AND ".join(clauses) + " LIMIT 20",
                parameters,
            )
            records = [
                {
                    "parcel_id": row[0], "survey_number": row[1],
                    "street_name": row[2], "locality": row[3],
                    "data_source": row[4], "geometry": row[5],
                }
                for row in cursor.fetchall()
            ]
    return ToolExecution({
        "count": len(records),
        "records": records,
        "authoritative_property_records_available": False,
        "warning": "Repository parcel records are mock UI scaffolding, not official records.",
    })


def _streetview_tool(_: dict, __: dict) -> ToolExecution:
    summary = get_streetview_summary()
    allowed = {
        key: value for key, value in summary.items()
        if key not in {"roads", "features", "geometry"}
    }
    return ToolExecution({
        "summary": allowed,
        "meaning": (
            "Street View coverage is provider availability evidence and is not "
            "analytical road geometry."
        ),
    })


def _satellite_reviews_tool(arguments: dict, context: dict) -> ToolExecution:
    street_id = _selected_street(arguments, context)
    roof_shape = arguments.get("roof_shape")
    solar_status = arguments.get("solar_status")
    reviewed = arguments.get("reviewed")
    if roof_shape not in {None, "flat", "sloped", "complex", "unknown"}:
        raise ValueError("roof_shape is not supported")
    if solar_status not in {
        None, "visible", "not_visible", "uncertain", "not_analyzed",
    }:
        raise ValueError("solar_status is not supported")
    if reviewed is not None and not isinstance(reviewed, bool):
        raise ValueError("reviewed must be true or false")
    limit = _integer(arguments.get("limit", 500), "limit", 1, 1000)
    result = list_satellite_reviews(
        roof_shape=roof_shape,
        solar_status=solar_status,
        reviewed=reviewed,
        street_id=street_id,
        limit=limit,
        offset=0,
    )
    items = result["items"]
    compact = [
        {
            "building_id": item.get("building_id"),
            "street_name": item.get("street_name"),
            "approximate_area_m2": item.get("approximate_area_m2"),
            "rooftop_observation": item.get("rooftop_observation"),
            "solar_observation": item.get("solar_observation"),
        }
        for item in items[:100]
    ]
    return ToolExecution(
        result={
            "total": result["total"],
            "returned": len(items),
            "items": compact,
            "observation_label": "Human-reviewed visual observations",
        },
        ui={
            "domain": "satellite_intelligence",
            "satellite_analysis": "solar-detection" if solar_status is not None else "rooftop",
            "satellite_building_ids": [item["building_id"] for item in items],
        },
    )


_BINARY_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 10:
            raise ValueError("Exponent is too large")
        return float(_BINARY_OPERATORS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return float(_UNARY_OPERATORS[type(node.op)](_evaluate(node.operand)))
    raise ValueError("Expression contains an unsupported operation")


def _calculation_tool(arguments: dict, _: dict) -> ToolExecution:
    expression = _string(arguments.get("expression"), "expression", maximum=200)
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 50:
        raise ValueError("Expression is too complex")
    result = _evaluate(tree)
    if not math.isfinite(result) or abs(result) > 1e100:
        raise ValueError("Calculation result is outside the supported range")
    return ToolExecution({"expression": expression, "result": result})


def _project_knowledge_tool(arguments: dict, _: dict) -> ToolExecution:
    topic = _string(arguments.get("topic"), "topic", maximum=200)
    return ToolExecution({
        "topic": topic,
        "facts": [
            "Street Visuals 360 covers the FarmwiseAI study area in Ward 29, Coimbatore.",
            "The app uses React/Vite, FastAPI, PostgreSQL/PostGIS, Google Maps and Street View, and AWS Bedrock.",
            "AI observations are derived evidence and must not be treated as legal property facts.",
            "Authoritative cadastral or property records are not currently connected.",
            "The native Street View coverage layer is visual availability guidance only.",
        ],
        "scope": "curated project knowledge",
    })


def _map_view_tool(arguments: dict, context: dict) -> ToolExecution:
    domain = arguments.get("domain")
    if domain not in DOMAINS:
        raise ValueError("domain is not supported")
    street_id = _selected_street(arguments, context)
    street = get_complete_resolved_street(street_id) if street_id else None
    if street_id and not street:
        raise ValueError("street_id was not found")
    asset_type = arguments.get("asset_type")
    if asset_type not in {None, "all"} and asset_type not in ASSET_TYPES:
        raise ValueError("asset_type is not supported")
    urban_analysis = arguments.get("urban_analysis")
    if urban_analysis is not None and urban_analysis not in URBAN_ANALYSIS_TYPES:
        raise ValueError("urban_analysis is not supported")
    return ToolExecution(
        {"status": "prepared", "domain": domain, "street": street,
         "asset_type": asset_type, "urban_analysis": urban_analysis},
        ui={
            "domain": domain,
            "street": street,
            "asset_type": asset_type,
            "urban_analysis": urban_analysis,
        },
    )


def _spatial_context(context: dict) -> tuple[str, str]:
    conversation_id = context.get("_conversation_id")
    user_id = context.get("_user_id")
    if not isinstance(conversation_id, str) or not isinstance(user_id, str):
        raise ValueError("Assistant spatial context is unavailable")
    return conversation_id, user_id


def _spatial_model_result(result: dict) -> dict:
    """Keep Bedrock tool results bounded while the full UI payload stays client-side."""
    keys = (
        "analysis_id", "query_id", "operation", "data_sources", "filters",
        "counts", "property_comparison", "evidence_status", "measurements",
        "limitations", "followups",
    )
    compact = {key: result[key] for key in keys if key in result}
    if result.get("review_queue"):
        compact["review_queue"] = {
            "task_type": result["review_queue"]["task_type"],
            "count": result["review_queue"]["count"],
        }
    return compact


def _analyze_buildings_tool(arguments: dict, context: dict) -> ToolExecution:
    conversation_id, user_id = _spatial_context(context)
    street_id = _selected_street(arguments, context)
    building_use = arguments.get("building_use")
    if building_use in {None, "all"}:
        building_use = None
    elif building_use not in {
        "residential", "commercial", "mixed_use", "industrial",
        "educational", "government", "institutional", "religious", "unknown",
    }:
        raise ValueError("building_use is not supported")
    minimum_floors = _integer(arguments.get("more_than_visible_floors", 0),
                              "more_than_visible_floors", 0, 100)
    maximum_confidence = arguments.get("maximum_floor_confidence")
    if maximum_confidence is not None:
        if isinstance(maximum_confidence, bool) or not isinstance(maximum_confidence, (int, float)):
            raise ValueError("maximum_floor_confidence must be a number")
        maximum_confidence = float(maximum_confidence)
        if not 0 <= maximum_confidence <= 1:
            raise ValueError("maximum_floor_confidence must be between 0 and 1")
    property_comparison = arguments.get("compare_property_records", False)
    if not isinstance(property_comparison, bool):
        raise ValueError("compare_property_records must be true or false")
    road_buffer_m = arguments.get("road_buffer_m")
    if road_buffer_m is not None:
        if isinstance(road_buffer_m, bool) or not isinstance(road_buffer_m, (int, float)):
            raise ValueError("road_buffer_m must be a number")
        road_buffer_m = float(road_buffer_m)
        if not 1 <= road_buffer_m <= 5000:
            raise ValueError("road_buffer_m must be between 1 and 5000")
    result = analyze_building_observations(
        conversation_id=conversation_id, user_id=user_id, street_id=street_id,
        building_use=building_use, minimum_floors=minimum_floors,
        maximum_floor_confidence=maximum_confidence,
        property_comparison=property_comparison,
        road_buffer_m=road_buffer_m,
    )
    footprint_result = analyze_building_footprints(
        conversation_id=conversation_id, user_id=user_id,
        use_class=building_use or "all",
        floor_operator="gt" if minimum_floors > 0 else "any",
        floor_value=minimum_floors if minimum_floors > 0 else None,
        maximum_floor_confidence=maximum_confidence,
        street_id=street_id, road_buffer_m=road_buffer_m,
        property_match_status="potentially_unmatched" if property_comparison else "any",
    )
    compact = _spatial_model_result(footprint_result)
    compact["observation_screening"] = _spatial_model_result(result)
    return ToolExecution(result=compact, ui={
        "domain": "building_property",
        "building_use": building_use,
        "spatial_analysis": footprint_result,
    })


def _asset_intervals_tool(arguments: dict, context: dict) -> ToolExecution:
    conversation_id, user_id = _spatial_context(context)
    street_id = _selected_street(arguments, context)
    if not street_id:
        raise ValueError("Select or specify a street before measuring intervals")
    asset_type = arguments.get("asset_type")
    if asset_type not in ASSET_TYPES:
        raise ValueError("asset_type is not supported")
    threshold = arguments.get("threshold_m")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("threshold_m must be a number")
    threshold = float(threshold)
    if not 1 <= threshold <= 5000:
        raise ValueError("threshold_m must be between 1 and 5000")
    result = analyze_asset_intervals(
        conversation_id=conversation_id, user_id=user_id, street_id=street_id,
        asset_type=asset_type, threshold_m=threshold,
    )
    return ToolExecution(result=_spatial_model_result(result), ui={
        "domain": "urban_intelligence", "asset_type": asset_type,
        "spatial_analysis": result,
    })


def _floor_review_queue_tool(arguments: dict, context: dict) -> ToolExecution:
    conversation_id, user_id = _spatial_context(context)
    threshold = arguments.get("maximum_floor_confidence", 0.6)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("maximum_floor_confidence must be a number")
    threshold = float(threshold)
    if not 0 <= threshold <= 1:
        raise ValueError("maximum_floor_confidence must be between 0 and 1")
    street_id = _selected_street(arguments, context)
    result = create_floor_review_queue(
        conversation_id=conversation_id, user_id=user_id,
        maximum_confidence=threshold, street_id=street_id,
    )
    footprint_result = analyze_building_footprints(
        conversation_id=conversation_id, user_id=user_id, use_class="all",
        maximum_floor_confidence=threshold, street_id=street_id,
    )
    footprint_result["review_queue"] = result.get("review_queue")
    footprint_result["counts"]["review_tasks"] = result.get("counts", {}).get("review_tasks", 0)
    return ToolExecution(result=_spatial_model_result(footprint_result), ui={
        "domain": "building_property", "spatial_analysis": footprint_result,
    })


def _measure_street_tool(arguments: dict, context: dict) -> ToolExecution:
    conversation_id, user_id = _spatial_context(context)
    street_id = _selected_street(arguments, context)
    if not street_id:
        raise ValueError("Select or specify a street before measuring it")
    result = measure_spatial_object(
        conversation_id=conversation_id, user_id=user_id, street_id=street_id,
    )
    return ToolExecution(result=_spatial_model_result(result), ui={"street": get_complete_resolved_street(street_id),
                                            "spatial_analysis": result})


def _object_schema(properties: dict, required: list[str] | None = None) -> dict:
    value: dict[str, Any] = {
        "type": "object", "properties": properties, "additionalProperties": False,
    }
    if required:
        value["required"] = required
    return value


TOOLS = {
    tool.name: tool for tool in [
        ToolDefinition(
            "resolve_location",
            "Resolve a named street already available inside the official study area. Does not call external geocoding.",
            _object_schema({"location_text": {"type": "string"}}, ["location_text"]),
            _resolve_location_tool,
        ),
        ToolDefinition(
            "search_streets",
            "Search previously resolved study-area streets by name.",
            _object_schema({
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25},
            }),
            _search_streets_tool,
        ),
        ToolDefinition(
            "get_urban_assets",
            "Retrieve saved urban-asset observations for a street or the field area.",
            _object_schema({
                "street_id": {"type": "string"},
                "asset_type": {"type": "string", "enum": ["all", *sorted(ASSET_TYPES)]},
                "model_provider": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            }),
            _urban_assets_tool,
        ),
        ToolDefinition(
            "get_building_information",
            "Retrieve and filter saved building facade observations. Returns observation evidence, not building polygons or footprint geometry.",
            _object_schema({
                "street_id": {"type": "string"},
                "building_use": {"type": "string"},
                "minimum_visible_floors": {"type": "integer", "minimum": 0, "maximum": 100},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            }),
            _building_observations_tool,
        ),
        ToolDefinition(
            "get_building_footprints",
            "Retrieve actual deduplicated Open Buildings Polygon or MultiPolygon geometry matched to saved facade evidence. Use for every map request about buildings, houses, building use, visible floors, confidence, road proximity, or building polygons.",
            _object_schema({
                "use_class": {"type": "string", "enum": [
                    "all", "residential", "commercial", "mixed_use", "other", "unclassified",
                    "industrial", "educational", "government", "institutional", "religious",
                ]},
                "floor_operator": {"type": "string", "enum": [
                    "any", "eq", "gt", "gte", "lt", "lte", "between",
                ]},
                "floor_value": {"type": "integer", "minimum": 0, "maximum": 100},
                "floor_max": {"type": "integer", "minimum": 0, "maximum": 100},
                "maximum_floor_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "street_id": {"type": "string"},
                "road_buffer_m": {"type": "number", "minimum": 1, "maximum": 5000},
                "property_match_status": {"type": "string", "enum": [
                    "any", "potentially_unmatched",
                ]},
            }),
            _building_footprints_tool,
        ),
        ToolDefinition(
            "get_parcel_details",
            "Look up repository parcel scaffolding by survey or parcel identifier. Results are not authoritative.",
            _object_schema({
                "survey_number": {"type": "string"},
                "parcel_id": {"type": "string"},
            }),
            _parcel_tool,
        ),
        ToolDefinition(
            "get_street_view_coverage",
            "Get the saved Street View coverage summary for the study area.",
            _object_schema({}),
            _streetview_tool,
        ),
        ToolDefinition(
            "get_satellite_reviews",
            "Retrieve saved human rooftop and solar reviews without starting new inference.",
            _object_schema({
                "street_id": {"type": "string"},
                "roof_shape": {"type": "string", "enum": ["flat", "sloped", "complex", "unknown"]},
                "solar_status": {"type": "string", "enum": ["visible", "not_visible", "uncertain", "not_analyzed"]},
                "reviewed": {"type": "boolean"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            }),
            _satellite_reviews_tool,
        ),
        ToolDefinition(
            "perform_calculation",
            "Evaluate a bounded arithmetic expression without executing code.",
            _object_schema({"expression": {"type": "string"}}, ["expression"]),
            _calculation_tool,
        ),
        ToolDefinition(
            "search_project_knowledge",
            "Retrieve curated facts about Street Visuals 360 and its evidence boundaries.",
            _object_schema({"topic": {"type": "string"}}, ["topic"]),
            _project_knowledge_tool,
        ),
        ToolDefinition(
            "update_map_view",
            "Prepare a validated dashboard domain, street focus, urban-asset category, or urban-analysis dashboard for the client UI. Use urban_analysis when the user asks to open, show, inspect, or analyze road features, road condition, trees, accessibility, infrastructure condition, infrastructure gaps, maintenance, or field verification.",
            _object_schema({
                "domain": {"type": "string", "enum": sorted(DOMAINS)},
                "street_id": {"type": "string"},
                "asset_type": {"type": "string", "enum": ["all", *sorted(ASSET_TYPES)]},
                "urban_analysis": {"type": "string", "enum": sorted(URBAN_ANALYSIS_TYPES)},
            }, ["domain"]),
            _map_view_tool,
        ),
        ToolDefinition(
            "analyze_building_observations",
            "Filter saved building facade observations, aggregate them by street, and prepare map/chart/table output. Use compare_property_records when the user asks for property-record discrepancies; the tool will preserve the unavailable-record boundary.",
            _object_schema({
                "street_id": {"type": "string"},
                "building_use": {"type": "string"},
                "more_than_visible_floors": {"type": "integer", "minimum": 0, "maximum": 100},
                "maximum_floor_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "compare_property_records": {"type": "boolean"},
                "road_buffer_m": {"type": "number", "minimum": 1, "maximum": 5000},
            }),
            _analyze_buildings_tool,
        ),
        ToolDefinition(
            "analyze_asset_intervals",
            "Measure intervals along stored road geometry between deduplicated, human-verified canonical urban-asset coordinates. Never treats missing detections as proof of absence.",
            _object_schema({
                "street_id": {"type": "string"},
                "asset_type": {"type": "string", "enum": sorted(ASSET_TYPES)},
                "threshold_m": {"type": "number", "minimum": 1, "maximum": 5000},
            }, ["asset_type", "threshold_m"]),
            _asset_intervals_tool,
        ),
        ToolDefinition(
            "create_floor_review_queue",
            "Find low-confidence visible-floor predictions and persist a deduplicated human-review queue.",
            _object_schema({
                "street_id": {"type": "string"},
                "maximum_floor_confidence": {"type": "number", "minimum": 0, "maximum": 1},
            }),
            _floor_review_queue_tool,
        ),
        ToolDefinition(
            "measure_street",
            "Calculate deterministic street centerline length from stored PostGIS road geometry.",
            _object_schema({"street_id": {"type": "string"}}),
            _measure_street_tool,
        ),
    ]
}


def _make_client(settings: AssistantSettings):
    try:
        import boto3
    except ImportError as error:
        raise AssistantConfigurationError("boto3 is required for the assistant") from error
    session = boto3.Session(
        profile_name=settings.profile,
        region_name=settings.region,
    )
    return session.client(
        "bedrock-runtime",
        config=Config(
            retries={"total_max_attempts": 3, "mode": "adaptive"},
            connect_timeout=5,
            read_timeout=settings.timeout_seconds,
            user_agent_appid="street-visuals-360-assistant",
        ),
    )


def _tool_execution(tool_use: dict, context: dict) -> tuple[dict, dict, dict]:
    started = time.monotonic()
    name = str(tool_use.get("name", ""))
    tool = TOOLS.get(name)
    status = "success"
    ui: dict[str, Any] = {}
    try:
        if not tool:
            raise ValueError("Tool is not available")
        arguments = tool_use.get("input", {})
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")
        execution = tool.handler(arguments, context)
        content = _json_safe(execution.result)
        ui = _json_safe(execution.ui)
    except (ValueError, TypeError) as error:
        status = "error"
        content = {"error": str(error)}
    except Exception:
        status = "error"
        content = {"error": "The requested project data tool is unavailable."}
    duration_ms = int((time.monotonic() - started) * 1000)
    result_block = {
        "toolResult": {
            "toolUseId": str(tool_use.get("toolUseId", "")),
            "content": [{"json": content}],
            "status": status,
        }
    }
    audit = {"name": name or "unknown", "status": status, "duration_ms": duration_ms}
    return result_block, audit, ui


def _merge_ui(current: dict, update: dict) -> None:
    for key, value in update.items():
        if value is not None:
            current[key] = value


def _answer_text(message: dict) -> str:
    text = "".join(
        block.get("text", "")
        for block in message.get("content", [])
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    ).strip()
    text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"</?thinking>", "", text, flags=re.IGNORECASE)
    return text.strip()


def _response_language(context: dict, message: str) -> str:
    if context.get("language") == "ta" or re.search(r"[\u0b80-\u0bff]", message):
        return "ta"
    return "en"


def _local_response(
    *,
    conversation_id: str,
    settings: AssistantSettings,
    text: str,
    ui: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    response_mode: str = "LOCAL_VALIDATED_RESPONSE",
) -> dict[str, Any]:
    ui = ui or {}
    tools = tools or []
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    message_id = append_conversation_message(
        conversation_id,
        "assistant",
        text,
        tool_calls=tools,
        metadata={
            "model_id": settings.model_id,
            "usage": usage,
            "ui": ui,
            "response_mode": response_mode,
        },
    )
    spatial_analysis = ui.get("spatial_analysis")
    return {
        "conversation_id": conversation_id,
        "message_id": message_id,
        "message": text,
        "spoken_message": text,
        "query_id": spatial_analysis.get("query_id") if isinstance(spatial_analysis, dict) else None,
        "analysis_id": spatial_analysis.get("analysis_id") if isinstance(spatial_analysis, dict) else None,
        "ui": ui,
        "tools": tools,
        "model_id": settings.model_id,
        "usage": usage,
    }


def _direct_building_footprint_arguments(message: str) -> dict[str, Any] | None:
    """Recognize explicit map-display requests that must return footprint UI data.

    The conversational model still handles open-ended interpretation. This narrow
    guard prevents a valid Building Properties request from degrading into a text-
    only reply when the model omits the required map tool on a follow-up turn.
    """
    normalized = re.sub(r"\s+", " ", message.casefold()).strip()
    if re.search(
        r"\b(solar|panels?|rooftops?|roof shape|open space)\b|சோலார்|சூரிய|பேனல்|கூரை|திறந்த வெளி",
        normalized,
    ):
        return None
    subject = re.search(
        r"\b(buildings?|houses?|homes?|residential|commercial|industrial|industries|educational|schools?|government|institutional|religious|worship|temples?|church(?:es)?|mosques?|mixed[ -]?use|floors?|footprints?|polygons?)\b",
        normalized,
    ) or re.search(
        r"(கட்டிட|பில்டிங்|வீடு|குடியிருப்பு|ரெசிடென்ஷியல்|ரெசிடென்சியல்|வணிக|கமர்ஷியல்|காமர்ஷியல்|கடை|தொழிற்சாலை|தொழில்துறை|இன்டஸ்ட்ரியல்|கல்வி|எஜுகேஷனல்|பள்ளி|அரசு|கவர்ன்மெண்ட்|நிறுவன|மத|ரிலிஜியஸ்|வழிபாட்டு|கோவில்|தேவாலயம்|பள்ளிவாசல்|கலப்பு|மிக்ஸ்டு|மாடி|தளம்|ஃப்ளோர்|ப்ளோர்|பல்கோணம்)",
        normalized,
    )
    action = re.search(
        r"\b(s?how|shwo|display|map|highlight|find|list|plot|draw|view|see|which|where|polygons?|footprints?)\b",
        normalized,
    ) or re.search(
        r"(காட்டு|காட்டவும்|காண்பி|காண்பிக்க|வரைபட|அடையாளப்படுத்து|தேடு|பட்டியல்|எங்கே)",
        normalized,
    )
    bare_building_filter = re.fullmatch(
        r"(?:the\s+)?(?:residential|commercial|industrial|educational|government|institutional|religious|mixed[ -]?use)\s+(?:buildings?|houses?|homes?|places?|polygons?|footprints?)",
        normalized,
    ) or re.fullmatch(
        r"(?:குடியிருப்பு|ரெசிடென்ஷியல்|ரெசிடென்சியல்|வணிக|கமர்ஷியல்|காமர்ஷியல்|தொழில்துறை|இன்டஸ்ட்ரியல்|கல்வி|எஜுகேஷனல்|அரசு|கவர்ன்மெண்ட்|நிறுவன|மத|ரிலிஜியஸ்|கலப்பு|மிக்ஸ்டு)(?:ப்|க்|த்)?\s*(?:கட்டிடங்கள்?|பில்டிங்ஸ்?|வீடுகள்?|இடங்கள்?|பல்கோணங்கள்?)",
        normalized,
    )
    if not subject or (not action and not bare_building_filter):
        return None

    arguments: dict[str, Any] = {"use_class": "all", "floor_operator": "any"}
    if re.search(r"\bmixed[ -]?use\b|\bresidential\s*(?:and|&|\+)\s*commercial\b|கலப்பு|மிக்ஸ்டு|குடியிருப்பு.*வணிக|ரெசிடென்ஷியல்.*கமர்ஷியல்", normalized):
        arguments["use_class"] = "mixed_use"
    elif re.search(r"\breligious\b|\bplaces? of worship\b|\btemples?\b|\bchurch(?:es)?\b|\bmosques?\b|மத|ரிலிஜியஸ்|வழிபாட்டு|கோவில்|தேவாலயம்|பள்ளிவாசல்", normalized):
        arguments["use_class"] = "religious"
    elif re.search(r"\bindustr(?:y|ies|ial)\b|தொழிற்சாலை|தொழில்துறை|இன்டஸ்ட்ரியல்", normalized):
        arguments["use_class"] = "industrial"
    elif re.search(r"\beducational\b|\bschools?\b|கல்வி|எஜுகேஷனல்|பள்ளி", normalized):
        arguments["use_class"] = "educational"
    elif re.search(r"\bgovernment\b|அரசு|கவர்ன்மெண்ட்", normalized):
        arguments["use_class"] = "government"
    elif re.search(r"\binstitutional\b|நிறுவன", normalized):
        arguments["use_class"] = "institutional"
    elif re.search(r"\bcommercial\b|\bshops?\b|\bbusiness(?:es)?\b|வணிக|கமர்ஷியல்|காமர்ஷியல்|கடை", normalized):
        arguments["use_class"] = "commercial"
    elif re.search(r"\bresidential\b|\bhouses?\b|\bhomes?\b|குடியிருப்பு|ரெசிடென்ஷியல்|ரெசிடென்சியல்|வீடு", normalized):
        arguments["use_class"] = "residential"

    range_match = re.search(r"\bbetween\s+(\d+)\s+(?:and|to)\s+(\d+)\s+(?:visible\s+)?floors?\b", normalized)
    comparisons = (
        ("gt", r"\b(?:more than|over|above)\s+(\d+)\s+(?:visible\s+)?floors?\b"),
        ("gte", r"\b(?:at least|minimum(?: of)?)\s+(\d+)\s+(?:visible\s+)?floors?\b"),
        ("lt", r"\b(?:fewer than|less than|under|below)\s+(\d+)\s+(?:visible\s+)?floors?\b"),
        ("lte", r"\b(?:at most|no more than|maximum(?: of)?)\s+(\d+)\s+(?:visible\s+)?floors?\b"),
        ("eq", r"\b(?:exactly\s+)?(\d+)\s+(?:visible\s+)?floors?\b"),
    )
    if range_match:
        arguments.update({
            "floor_operator": "between",
            "floor_value": int(range_match.group(1)),
            "floor_max": int(range_match.group(2)),
        })
    else:
        for operator_name, pattern in comparisons:
            match = re.search(pattern, normalized)
            if match:
                arguments.update({
                    "floor_operator": operator_name,
                    "floor_value": int(match.group(1)),
                })
                break
    if arguments["floor_operator"] == "any" and re.search(r"\b(?:visible\s+)?floors?\b|மாடி|தளம்|ஃப்ளோர்|ப்ளோர்", normalized):
        arguments.update({"floor_operator": "gte", "floor_value": 1})
    return arguments


def _direct_urban_asset_arguments(message: str) -> dict[str, Any] | None:
    normalized = re.sub(r"\s+", " ", message.casefold()).strip()
    action = re.search(
        r"\b(s?how|shwo|display|map|highlight|find|list|count|how many|where|view)\b",
        normalized,
    ) or re.search(r"(காட்டு|காண்பி|வரைபட|தேடு|பட்டியல்|எத்தனை|எங்கே)", normalized)
    aliases = (
        (
            "dustbin",
            r"\b(dust[\s-]*bins?|garbage bins?|waste bins?)\b"
            r"|குப்பைத்தொட்டி|குப்பை தொட்டி|டஸ்ட்பின்",
        ),
        ("street_light", r"\bstreet ?lights?\b|தெருவிளக்கு|தெரு விளக்கு"),
        ("electric_pole", r"\b(electric|electricity|power) poles?\b|மின்கம்பம்|மின் கம்பம்"),
        ("transformer", r"\btransformers?\b|மின்மாற்றி"),
        ("road_sign", r"\broad signs?\b|சாலை அடையாளம்|சாலை குறியீடு"),
        ("street_board", r"\b(street|road) (name )?boards?\b|தெரு பெயர் பலகை"),
        ("tree", r"\btrees?\b|மரங்கள்?|மரம்"),
    )
    for asset_type, pattern in aliases:
        if re.search(pattern, normalized) and action:
            return {"asset_type": asset_type, "limit": 500}
    return None


def _direct_satellite_request(message: str) -> tuple[dict[str, Any] | None, str] | None:
    normalized = re.sub(r"\s+", " ", message.casefold()).strip()
    action = re.search(
        r"\b(s?how|shwo|display|map|highlight|find|list|view|see|which|where)\b",
        normalized,
    ) or re.search(r"(காட்டு|காண்பி|வரைபட|தேடு|பட்டியல்|எங்கே)", normalized)
    short_roof_followup = re.fullmatch(
        r"(?:with\s+)?(?:flat|slop(?:e|ed|ing)?|complex|unknown)(?:\s+roofs?|\s+rooftops?)?",
        normalized,
    )
    if not action and not short_roof_followup:
        return None
    if re.search(r"\bsolar potential\b|\bsolar capacity\b|\bsolar generation\b|சூரிய ஆற்றல் திறன்|சோலார் திறன்", normalized):
        return None, "solar"
    if re.search(r"\bopen spaces?\b|\bland use\b|திறந்த வெளி|நில பயன்பாடு", normalized):
        return None, "open-space"
    if re.search(r"\bsolar\b|\bpanels?\b|சோலார்|சூரிய|பேனல்", normalized):
        solar_status = "visible"
        if re.search(r"\b(no|without|not visible|absent)\s+(?:solar\s+)?panels?\b", normalized):
            solar_status = "not_visible"
        elif re.search(r"\buncertain\b", normalized):
            solar_status = "uncertain"
        elif re.search(r"\bnot analyzed\b|\bunanalyzed\b", normalized):
            solar_status = "not_analyzed"
        return {"solar_status": solar_status}, "solar-detection"
    if short_roof_followup or re.search(r"\brooftops?\b|\broof(?:s| shape)?\b|கூரை|மேற்கூரை", normalized):
        arguments: dict[str, Any] = {}
        detected_shapes = []
        if re.search(r"\bflat\b|தட்டையான", normalized):
            detected_shapes.append("flat")
        if re.search(r"\bslop(?:e|ed|ing)?\b|சாய்வான", normalized):
            detected_shapes.append("sloped")
        if re.search(r"\bcomplex\b|சிக்கலான", normalized):
            detected_shapes.append("complex")
        if re.search(r"\bunknown\b|தெரியாத", normalized):
            detected_shapes.append("unknown")
        if len(detected_shapes) == 1:
            arguments["roof_shape"] = detected_shapes[0]
        return arguments, "rooftop"
    return None


def run_assistant_query(
    *,
    message: str,
    conversation_id: str | None,
    user_id: str,
    context: dict,
    client: Any | None = None,
    settings: AssistantSettings | None = None,
) -> dict:
    settings = settings or AssistantSettings.from_environment()
    conversation_id = get_or_create_conversation(
        conversation_id, user_id, context,
    )
    context = load_conversation_context(conversation_id, user_id)
    tool_context = {**context, "_conversation_id": conversation_id, "_user_id": user_id}
    history = load_conversation_history(
        conversation_id, user_id, settings.history_messages,
    )
    append_conversation_message(conversation_id, "user", message)
    response_language = _response_language(context, message)
    direct_satellite = _direct_satellite_request(message)
    if direct_satellite is not None:
        satellite_arguments, satellite_analysis = direct_satellite
        direct_ui: dict[str, Any] = {
            "domain": "satellite_intelligence",
            "satellite_analysis": satellite_analysis,
            "satellite_building_ids": [],
        }
        direct_tool_audit: list[dict[str, Any]] = []
        if satellite_arguments is None:
            final_text = (
                f"சேமிக்கப்பட்ட செயற்கைக்கோள் நுண்ணறிவின் {satellite_analysis.replace('-', ' ')} காட்சி வரைபடத்தில் காட்டப்படுகிறது."
                if response_language == "ta"
                else "Showing the saved Satellite Intelligence "
                     f"{satellite_analysis.replace('-', ' ')} view on the map."
            )
        else:
            _, audit, tool_ui = _tool_execution({
                "toolUseId": "direct-satellite-map",
                "name": "get_satellite_reviews",
                "input": satellite_arguments,
            }, tool_context)
            direct_tool_audit.append(audit)
            if audit["status"] == "success":
                _merge_ui(direct_ui, tool_ui)
                count = len(direct_ui.get("satellite_building_ids", []))
                final_text = (
                    f"சேமிக்கப்பட்ட {count} செயற்கைக்கோள் நுண்ணறிவு முடிவுகள் வரைபடத்தில் காட்டப்படுகின்றன."
                    if response_language == "ta"
                    else f"Showing {count} saved Satellite Intelligence results on the map "
                         f"in {satellite_analysis.replace('-', ' ')} view."
                )
            else:
                final_text = (
                    "சேமிக்கப்பட்ட செயற்கைக்கோள் நுண்ணறிவு முடிவுகள் தற்போது கிடைக்கவில்லை."
                    if response_language == "ta"
                    else "The saved Satellite Intelligence results are temporarily unavailable."
                )
        return _local_response(
            conversation_id=conversation_id, settings=settings, text=final_text,
            ui=direct_ui, tools=direct_tool_audit,
        )

    direct_building_arguments = _direct_building_footprint_arguments(message)
    if direct_building_arguments is not None:
        _, audit, direct_ui = _tool_execution({
            "toolUseId": "direct-building-map",
            "name": "get_building_footprints",
            "input": direct_building_arguments,
        }, tool_context)
        if audit["status"] == "success":
            spatial_analysis = direct_ui.get("spatial_analysis", {})
            count = spatial_analysis.get("counts", {}).get("matching_footprints", 0)
            use_label = direct_building_arguments["use_class"].replace("_", " ")
            final_text = (
                f"தேர்ந்தெடுத்த வடிகட்டலுக்கு பொருந்தும் {count} சேமிக்கப்பட்ட கட்டிட பலகோணங்கள் வரைபடத்தில் காட்டப்படுகின்றன. "
                "பல்கோணத்தைத் தொட்டால் அதனுடன் இணைக்கப்பட்ட கண்காணிப்பு விவரம் திறக்கும்."
                if response_language == "ta"
                else f"Showing {count} saved {use_label if use_label != 'all' else 'building'} "
                     "footprints on the map. Touch a polygon to open its linked observation details."
            )
        else:
            final_text = (
                "சேமிக்கப்பட்ட கட்டிட பலகோணங்களை தற்போது ஏற்ற முடியவில்லை."
                if response_language == "ta"
                else "The saved building footprints could not be loaded right now."
            )
        return _local_response(
            conversation_id=conversation_id, settings=settings, text=final_text,
            ui=direct_ui, tools=[audit],
        )

    direct_asset_arguments = _direct_urban_asset_arguments(message)
    if direct_asset_arguments is not None:
        result_block, audit, direct_ui = _tool_execution({
            "toolUseId": "direct-urban-assets",
            "name": "get_urban_assets",
            "input": direct_asset_arguments,
        }, tool_context)
        result_json = result_block["toolResult"]["content"][0]["json"]
        count = result_json.get("returned", 0) if isinstance(result_json, dict) else 0
        asset_label = direct_asset_arguments["asset_type"].replace("_", " ")
        final_text = (
            f"சேமிக்கப்பட்ட {count} {asset_label} கண்காணிப்புகள் வரைபடத்தில் காட்டப்படுகின்றன. "
            "இவை AI கண்காணிப்புகள்; உறுதிப்படுத்தப்பட்ட தனித்த சொத்துகள் அல்ல."
            if response_language == "ta"
            else f"Showing {count} saved {asset_label} observations on the map. "
                 "These are AI observations, not confirmed unique assets."
        ) if audit["status"] == "success" else (
            "சேமிக்கப்பட்ட நகர்ப்புற சொத்து கண்காணிப்புகளை தற்போது ஏற்ற முடியவில்லை."
            if response_language == "ta"
            else "The saved urban-asset observations could not be loaded right now."
        )
        return _local_response(
            conversation_id=conversation_id, settings=settings, text=final_text,
            ui=direct_ui, tools=[audit],
        )

    messages = [*history, {"role": "user", "content": [{"text": message}]}]
    tool_config = {"tools": [tool.bedrock_spec() for tool in TOOLS.values()]}
    ui: dict[str, Any] = {}
    tool_audit: list[dict] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    final_text = ""
    deadline = time.monotonic() + settings.timeout_seconds

    try:
        bedrock = client or _make_client(settings)
        for _ in range(settings.max_tool_rounds + 1):
            if time.monotonic() >= deadline:
                raise AssistantModelError("Assistant execution time limit was reached")
            response = bedrock.converse(
                modelId=settings.model_id,
                system=[{"text": build_assistant_system_prompt(context)}],
                messages=messages,
                inferenceConfig={
                    "maxTokens": settings.max_tokens,
                    "temperature": 0.35,
                    "topP": 0.9,
                },
                toolConfig=tool_config,
                requestMetadata={"application": "street-visuals-360-assistant"},
            )
            model_usage = response.get("usage", {})
            if time.monotonic() >= deadline:
                raise AssistantModelError("Assistant execution time limit was reached")
            usage["input_tokens"] += int(model_usage.get("inputTokens", 0))
            usage["output_tokens"] += int(model_usage.get("outputTokens", 0))
            usage["total_tokens"] += int(model_usage.get("totalTokens", 0))
            assistant_message = response.get("output", {}).get("message")
            if not isinstance(assistant_message, dict):
                raise AssistantModelError("Bedrock returned no assistant message")
            messages.append(assistant_message)
            tool_uses = [
                block["toolUse"]
                for block in assistant_message.get("content", [])
                if isinstance(block, dict) and "toolUse" in block
            ]
            if not tool_uses:
                final_text = _answer_text(assistant_message)
                break
            with ThreadPoolExecutor(max_workers=min(4, len(tool_uses))) as executor:
                executions = list(executor.map(
                    lambda item: _tool_execution(item, tool_context), tool_uses,
                ))
            result_blocks = []
            for result_block, audit, ui_update in executions:
                result_blocks.append(result_block)
                tool_audit.append(audit)
                _merge_ui(ui, ui_update)
            messages.append({"role": "user", "content": result_blocks})
        else:
            raise AssistantModelError("Assistant tool limit was reached")
    except (BotoCoreError, ClientError):
        fallback_text = (
            "நேரடி உரையாடல் சேவை தற்போது கிடைக்கவில்லை. சேமிக்கப்பட்ட திட்டத் தரவுடன் நான் இன்னும் உதவ முடியும். "
            "உதாரணமாக: ‘குடியிருப்பு கட்டிடங்களைக் காட்டு’, ‘குப்பைத்தொட்டிகளைக் காட்டு’, ‘சோலார் பேனல்கள் உள்ள கட்டிடங்களைக் காட்டு’."
            if response_language == "ta"
            else "The live conversational service is currently offline, but I can still use saved project data. "
                 "Try: ‘show residential buildings’, ‘show dustbins’, or ‘show buildings with solar panels’."
        )
        return _local_response(
            conversation_id=conversation_id,
            settings=settings,
            text=fallback_text,
            response_mode="LOCAL_MODEL_UNAVAILABLE_FALLBACK",
        )

    direct_building_arguments = _direct_building_footprint_arguments(message)
    spatial_analysis = ui.get("spatial_analysis")
    if (
        direct_building_arguments is not None
        and (
            not isinstance(spatial_analysis, dict)
            or spatial_analysis.get("operation") != "filter_classified_building_footprints"
        )
    ):
        _, audit, forced_ui = _tool_execution({
            "toolUseId": "required-building-map",
            "name": "get_building_footprints",
            "input": direct_building_arguments,
        }, tool_context)
        tool_audit.append(audit)
        if audit["status"] == "success":
            _merge_ui(ui, forced_ui)
            spatial_analysis = forced_ui.get("spatial_analysis", {})
            count = spatial_analysis.get("counts", {}).get("matching_footprints", 0)
            use_label = direct_building_arguments["use_class"].replace("_", " ")
            scope_label = "building" if use_label == "all" else use_label
            final_text = (
                f"Showing {count} saved {scope_label} building footprints on the map. "
                "The colors and interactions match Building Properties Intelligence."
            )

    if not final_text:
        final_text = "I could not complete that response. Please rephrase the request."
    message_id = append_conversation_message(
        conversation_id,
        "assistant",
        final_text,
        tool_calls=tool_audit,
        metadata={"model_id": settings.model_id, "usage": usage, "ui": ui},
    )
    return {
        "conversation_id": conversation_id,
        "message_id": message_id,
        "message": final_text,
        "spoken_message": final_text,
        "query_id": ui.get("spatial_analysis", {}).get("query_id"),
        "analysis_id": ui.get("spatial_analysis", {}).get("analysis_id"),
        "ui": ui,
        "tools": tool_audit,
        "model_id": settings.model_id,
        "usage": usage,
    }
