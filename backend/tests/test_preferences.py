"""Supplemental boundary tests for the hiking planner's Preferences model."""

import pytest
from pydantic import ValidationError

from app.domain.planner import Preferences


BASE = {
    "region": "武汉东湖",
    "date": "2028-02-29",
    "days": 2,
    "mode": "light",
    "unit": "km",
    "limit": 8,
}


@pytest.mark.parametrize(
    "field, value, unit, valid",
    [
        pytest.param("days", 0, "km", False, id="days-below-min"),
        pytest.param("days", 1, "km", True, id="days-min"),
        pytest.param("days", 7, "km", True, id="days-max"),
        pytest.param("days", 8, "km", False, id="days-above-max"),
        pytest.param("limit", 0.49, "km", False, id="km-below-min"),
        pytest.param("limit", 0.5, "km", True, id="km-min"),
        pytest.param("limit", 100, "km", True, id="km-max"),
        pytest.param("limit", 100.01, "km", False, id="km-above-max"),
        pytest.param("limit", 0.49, "hours", False, id="hours-below-min"),
        pytest.param("limit", 0.5, "hours", True, id="hours-min"),
        pytest.param("limit", 24, "hours", True, id="hours-max"),
        pytest.param("limit", 24.01, "hours", False, id="hours-above-max"),
    ],
)
def test_preferences_boundaries(field, value, unit, valid):
    payload = {**BASE, "unit": unit, field: value}
    if valid:
        preferences = Preferences.model_validate(payload)
        assert preferences.unit == unit
        assert getattr(preferences, field) == value
        return

    with pytest.raises(ValidationError) as rejected:
        Preferences.model_validate(payload)
    errors = rejected.value.errors()
    assert len(errors) == 1
    if field == "days":
        assert errors[0]["loc"] == ("days",)
        assert errors[0]["type"] in {"greater_than_equal", "less_than_equal"}
    else:
        assert errors[0]["type"] == "value_error"
        allowed_range = "0.5–24 小时" if unit == "hours" else "0.5–100 公里"
        assert allowed_range in errors[0]["msg"]
