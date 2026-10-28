import pytest

from services.open_space_service import MIN_AREA_M2, OPEN_SPACE_CLASSES, describe_open_space


def test_minimum_area_is_500_square_metres():
    assert MIN_AREA_M2 == 500


def test_built_water_and_snow_are_not_open_space():
    assert not {0, 6, 8} & set(OPEN_SPACE_CLASSES)


def test_reason_states_class_area_and_inference():
    use, reason = describe_open_space("trees", 1658.8, 12.4)
    assert use == "Green space / tree cover"
    assert "trees" in reason and "1,659 m²" in reason and "12 m" in reason
    assert "not a land-use survey" in reason


def test_reason_when_adjoining_buildings():
    assert "adjoins mapped buildings" in describe_open_space("bare", 800, 0)[1]


def test_unknown_class_is_rejected():
    with pytest.raises(ValueError):
        describe_open_space("built", 900, 1)
