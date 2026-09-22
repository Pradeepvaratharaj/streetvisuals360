from copy import deepcopy
from datetime import datetime, timezone

from services.location_resolution_service import (
    get_resolved_street,
    list_resolved_streets,
)
from services.street_preparation_service import prepare_resolved_street

MOCK_DATA_SOURCE = "MOCK_PRE_AI"
REVIEW_STATUSES = {"pending_review", "approved", "rejected", "needs_review"}
_review_overrides: dict[str, dict] = {}

MOCK_TEMPLATES = [
    {
        "category": "asset", "object_type": "streetlight",
        "attributes": {"asset_type": "streetlight", "condition": "normal"},
        "confidence": 0.93,
    },
    {
        "category": "asset", "object_type": "streetlight",
        "attributes": {"asset_type": "streetlight", "condition": "normal"},
        "confidence": 0.89,
    },
    {
        "category": "asset", "object_type": "streetlight",
        "attributes": {"asset_type": "streetlight", "condition": "needs_review"},
        "confidence": 0.68, "review_status": "needs_review",
    },
    {
        "category": "asset", "object_type": "streetlight",
        "attributes": {"asset_type": "streetlight", "condition": "normal"},
        "confidence": 0.86,
    },
    {
        "category": "asset", "object_type": "transformer",
        "attributes": {"asset_type": "transformer", "condition": "normal"},
        "confidence": 0.91,
    },
    {
        "category": "asset", "object_type": "electric_pole",
        "attributes": {"asset_type": "electric_pole", "condition": "normal"},
        "confidence": 0.88,
    },
    {
        "category": "building", "object_type": "building",
        "attributes": {
            "building_usage": "commercial", "visible_floors": 4,
            "building_type": "mixed_frontage", "ocr_text": "MOCK SHOP",
            "match_status": "unmatched",
        },
        "confidence": 0.87,
    },
    {
        "category": "building", "object_type": "building",
        "attributes": {
            "building_usage": "commercial", "visible_floors": 2,
            "building_type": "shop", "ocr_text": "MOCK MARKET",
            "match_status": "matched",
        },
        "confidence": 0.92,
    },
    {
        "category": "building", "object_type": "building",
        "attributes": {
            "building_usage": "residential", "visible_floors": 3,
            "building_type": "residential", "ocr_text": None,
            "match_status": "matched",
        },
        "confidence": 0.9,
    },
    {
        "category": "building", "object_type": "building",
        "attributes": {
            "building_usage": "commercial", "visible_floors": 5,
            "building_type": "commercial", "ocr_text": "MOCK COMPLEX",
            "match_status": "review_needed",
        },
        "confidence": 0.64, "review_status": "needs_review",
    },
]


def _position_for(index: int, street: dict, preparation: dict) -> dict:
    locations = preparation.get("analysis_locations", [])
    if locations:
        sample = locations[index % len(locations)]
        coordinates = sample.get("panorama_coordinates") or sample["checkpoint"]
        return {
            "latitude": coordinates["latitude"],
            "longitude": coordinates["longitude"],
            "road_id": sample["road_id"],
            "checkpoint_id": sample["checkpoint_id"],
            "panorama_id": sample.get("panorama_id"),
            "imagery_date": sample.get("imagery_date"),
            "evidence_reference": sample.get("panorama_id") or sample["checkpoint_id"],
        }
    return {
        "latitude": street["center"]["lat"],
        "longitude": street["center"]["lng"],
        "road_id": street["road_ids"][index % len(street["road_ids"])],
        "checkpoint_id": None,
        "panorama_id": None,
        "imagery_date": None,
        "evidence_reference": None,
    }


def get_mock_observations(street_id: str) -> list[dict] | None:
    street = get_resolved_street(street_id)
    if not street:
        return None
    preparation = prepare_resolved_street(street_id)
    timestamp = datetime.now(timezone.utc).isoformat()
    observations = []
    for index, template in enumerate(MOCK_TEMPLATES):
        observation_id = f"mock-{street_id}-{index + 1:02d}"
        review = _review_overrides.get(observation_id, {})
        observation = {
            "observation_id": observation_id,
            "data_source": MOCK_DATA_SOURCE,
            "is_mock": True,
            "street_id": street_id,
            "street_name": street["display_name"],
            **_position_for(index, street, preparation or {}),
            "category": template["category"],
            "object_type": template["object_type"],
            "attributes": deepcopy(template["attributes"]),
            "confidence": template["confidence"],
            "analysis_timestamp": timestamp,
            "model_provider": "mock",
            "model_name": "pre-ai-contract-fixture",
            "model_version": "1.0",
            "review_status": template.get("review_status", "pending_review"),
            "reviewer_notes": None,
        }
        observation.update(review)
        observations.append(observation)
    return observations


def filter_observations(observations: list[dict], structured_query: dict) -> list[dict]:
    entity = structured_query.get("entity")
    usage = structured_query.get("usage")
    minimum_floors = structured_query.get("min_visible_floors")
    match_status = structured_query.get("match_status")
    max_confidence = structured_query.get("max_confidence")
    filtered = []
    for observation in observations:
        attributes = observation["attributes"]
        if entity and entity != "building" and observation["object_type"] != entity:
            continue
        if entity == "building" and observation["category"] != "building":
            continue
        if usage and attributes.get("building_usage") != usage:
            continue
        if minimum_floors is not None and (
            attributes.get("visible_floors") is None
            or attributes["visible_floors"] < minimum_floors
        ):
            continue
        if match_status and attributes.get("match_status") != match_status:
            continue
        if max_confidence is not None and observation["confidence"] > max_confidence:
            continue
        filtered.append(observation)
    return filtered


def update_mock_review(
    observation_id: str,
    review_status: str,
    reviewer_notes: str | None,
) -> dict | None:
    if review_status not in REVIEW_STATUSES:
        raise ValueError("Unsupported review status")
    parts = observation_id.rsplit("-", 1)
    if len(parts) != 2 or not parts[0].startswith("mock-street-"):
        return None
    street_id = parts[0].removeprefix("mock-")
    observations = get_mock_observations(street_id)
    if not observations or not any(
        item["observation_id"] == observation_id for item in observations
    ):
        return None
    _review_overrides[observation_id] = {
        "review_status": review_status,
        "reviewer_notes": reviewer_notes,
    }
    return next(
        item for item in get_mock_observations(street_id)
        if item["observation_id"] == observation_id
    )


def mock_analytics(street_id: str | None = None) -> dict:
    streets = [get_resolved_street(street_id)] if street_id else list_resolved_streets()
    streets = [street for street in streets if street]
    observations = [
        observation
        for street in streets
        for observation in (get_mock_observations(street["street_id"]) or [])
    ]
    buildings = [item for item in observations if item["category"] == "building"]
    assets = [item for item in observations if item["category"] == "asset"]
    unmatched = [
        item for item in buildings
        if item["attributes"].get("match_status") == "unmatched"
    ]
    task_five = [
        item for item in unmatched
        if item["attributes"].get("building_usage") == "commercial"
        and (item["attributes"].get("visible_floors") or 0) > 2
    ]
    by_street = []
    for street in streets:
        street_items = [item for item in observations if item["street_id"] == street["street_id"]]
        street_buildings = [item for item in street_items if item["category"] == "building"]
        street_unmatched = [
            item for item in street_buildings
            if item["attributes"].get("match_status") == "unmatched"
        ]
        by_street.append(
            {
                "street_id": street["street_id"],
                "street_name": street["display_name"],
                "bounds": street["bounds"],
                "center": street["center"],
                "asset_count": sum(item["category"] == "asset" for item in street_items),
                "building_count": len(street_buildings),
                "unmatched_building_count": len(street_unmatched),
                "task_five_count": sum(
                    item["attributes"].get("building_usage") == "commercial"
                    and (item["attributes"].get("visible_floors") or 0) > 2
                    for item in street_unmatched
                ),
            }
        )
    return {
        "data_source": MOCK_DATA_SOURCE,
        "is_mock": True,
        "kpis": {
            "observation_count": len(observations),
            "asset_count": len(assets),
            "building_count": len(buildings),
            "commercial_building_count": sum(
                item["attributes"].get("building_usage") == "commercial"
                for item in buildings
            ),
            "matched_building_count": sum(
                item["attributes"].get("match_status") == "matched"
                for item in buildings
            ),
            "unmatched_building_count": len(unmatched),
            "task_five_count": len(task_five),
            "review_count": sum(
                item["review_status"] in ("pending_review", "needs_review")
                for item in observations
            ),
        },
        "by_street": by_street,
        "observations": observations,
    }
