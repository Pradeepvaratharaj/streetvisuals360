from unittest.mock import MagicMock

import pytest
from shapely.geometry import Polygon

from services import open_space_service
from services.open_space_service import (
    BUILDING_CLEARANCE_M,
    FALLBACK_MIN_AREA_M2,
    MIN_AREA_M2,
    MIN_OPEN_OBSERVATIONS,
    MIN_DIRECTION_CLEARANCE_M,
    MIN_DIRECTION_GAP_M,
    OPEN_SPACE_CLASSES,
    RAILWAY_CLEARANCE_M,
    ROAD_CLEARANCE_M,
    describe_open_space,
    extract_land_cover_vectors,
)


def test_minimum_area_keeps_only_large_open_space_candidates():
    assert MIN_AREA_M2 == 1_000
    assert FALLBACK_MIN_AREA_M2 == 1_000
    assert BUILDING_CLEARANCE_M == 15
    assert ROAD_CLEARANCE_M == 8
    assert RAILWAY_CLEARANCE_M == 15
    assert MIN_DIRECTION_CLEARANCE_M == 5
    assert MIN_DIRECTION_GAP_M == 10
    assert MIN_OPEN_OBSERVATIONS == 1


def test_built_water_and_snow_are_not_open_space():
    assert not {0, 6, 8} & set(OPEN_SPACE_CLASSES)


def test_reason_states_class_area_and_inference():
    use, reason = describe_open_space("trees", 1658.8, 12.4)
    assert use == "Green space / tree cover"
    assert "trees" in reason and "1,659 m²" in reason and "12 m" in reason
    assert "not a land-use survey" in reason


def test_reason_when_adjoining_buildings():
    assert "adjoins mapped buildings" in describe_open_space("bare", 800, 0)[1]


def test_clearance_fallback_reason_is_explicit_and_requires_review():
    use, reason = describe_open_space("unclassified_open", 9_000, 5)
    assert use == "Potential major open space"
    assert "Open Buildings and OSM" in reason
    assert "15 m clearance" in reason
    assert "not a land-use survey" in reason


def test_dynamic_world_sql_uses_the_same_building_clearance():
    assert "%(building_clearance)s + 0.1" in open_space_service._SUBTRACT_SQL
    assert "%(road_clearance)s + 0.1" in open_space_service._SUBTRACT_SQL
    assert "%(railway_clearance)s + 0.1" in open_space_service._SUBTRACT_SQL
    assert "ST_MaximumInscribedCircle" in open_space_service._SUBTRACT_SQL


def test_unknown_class_is_rejected():
    with pytest.raises(ValueError):
        describe_open_space("built", 900, 1)


def test_vectorisation_joins_adjacent_open_classes(monkeypatch):
    collection = MagicMock()
    collection.filterBounds.return_value = collection
    collection.filterDate.return_value = collection
    collection.size.return_value.getInfo.return_value = 1
    vote_collection = MagicMock()
    class_collection = MagicMock()
    collection.map.side_effect = [vote_collection, class_collection]

    open_mask = MagicMock()
    vote_collection.sum.return_value.clip.return_value.gte.return_value = open_mask
    open_class = class_collection.mode.return_value.clip.return_value
    connected_mask = open_mask.selfMask.return_value.rename.return_value
    vector_image = connected_mask.addBands.return_value
    vector_image.reduceToVectors.return_value.getInfo.return_value = {"features": []}

    ee = MagicMock()
    ee.ImageCollection.return_value = collection
    ee.Geometry.side_effect = lambda geometry: geometry
    ee.List.side_effect = lambda value: value
    ee.List.repeat.side_effect = lambda value, count: [value] * count
    mode_reducer = object()
    ee.Reducer.mode.return_value = mode_reducer

    monkeypatch.setattr(open_space_service, "_initialize_earth_engine", lambda _ee: None)
    monkeypatch.setattr(
        open_space_service,
        "get_rooftop_analysis_inputs",
        lambda: {"start_date": "2026-01-01", "end_date": "2026-12-31"},
    )
    monkeypatch.setattr(
        open_space_service,
        "load_official_study_area_geometry",
        lambda: Polygon([(76.9, 11.0), (77.0, 11.0), (77.0, 11.1), (76.9, 11.0)]),
    )

    _, metadata = extract_land_cover_vectors(ee_module=ee)

    kwargs = vector_image.reduceToVectors.call_args.kwargs
    assert kwargs["eightConnected"] is True
    assert kwargs["labelProperty"] == "open"
    assert kwargs["reducer"] is mode_reducer
    assert metadata["open_space_connectivity"] == 8
    assert metadata["minimum_open_observations"] == 1
    connected_mask.addBands.assert_called_once_with(open_class)
