"""Event catalog tests (§5, §9.3.1)."""
from app.services.events.catalog import get_catalog


def test_catalog_loads_with_version():
    c = get_catalog()
    assert c.version == "football-events-1.0"
    assert len(c.events) > 0


def test_p0_codes_present():
    c = get_catalog()
    expected = {"SHOT", "PENALTY", "CORNER", "FREE_KICK", "SAVE", "GOAL"}
    assert set(c.p0_codes) == expected


def test_cards_are_separate_codes():
    c = get_catalog()
    assert "YELLOW_CARD" in c.codes
    assert "RED_CARD" in c.codes


def test_summary_rows_fixed_order_p0_first():
    c = get_catalog()
    rows = c.ordered_summary_rows()
    p0_end = max(i for i, r in enumerate(rows) if r.priority == "P0")
    assert all(r.priority == "P0" for r in rows[: p0_end + 1])
    assert all(r.priority == "P1" for r in rows[p0_end + 1:])


def test_pass_required_attributes():
    c = get_catalog()
    attrs = c.by_code["PASS"].required_attributes
    assert set(attrs) == {"distance", "direction", "outcome"}
    assert "MEDIUM" in attrs["distance"]


def test_goal_var_status_enum():
    c = get_catalog()
    assert "OVERTURNED" in c.by_code["GOAL"].required_attributes["var_status"]
