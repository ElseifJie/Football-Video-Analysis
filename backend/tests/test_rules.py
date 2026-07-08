"""Event validation, dedup & relation tests (§5.4, §9.3.1)."""
from app.services.events.catalog import get_catalog
from app.services.events.rules import (
    deduplicate_events,
    is_formal_event,
    normalize_attributes,
    validate_attributes,
    validate_event,
    validate_relation,
    interval_iou,
)


CAT = get_catalog()


def _ev(code="SHOT", start=1000, key=1100, end=1200, conf=0.9, desc="x", **attrs):
    e = {
        "event_code": code,
        "start_time_ms": start,
        "key_moment_ms": key,
        "end_time_ms": end,
        "confidence": conf,
        "description": desc,
        "replay": False,
        "attributes": attrs or None,
    }
    return e


def test_validate_unknown_code():
    res = validate_event(_ev(code="BANANA"), None, CAT)
    assert not res.valid
    assert any("event_code" in e for e in res.errors)


def test_validate_bad_time_order():
    res = validate_event(_ev(start=2000, key=1500, end=1200), None, CAT)
    assert not res.valid


def test_validate_confidence_out_of_range():
    res = validate_event(_ev(conf=1.5), None, CAT)
    assert not res.valid


def test_validate_empty_description():
    res = validate_event(_ev(desc=""), None, CAT)
    assert not res.valid


def test_pass_missing_attributes_flagged():
    missing = validate_attributes("PASS", {}, CAT)
    assert set(missing) == {"distance", "direction", "outcome"}


def test_normalize_fills_unknown():
    norm = normalize_attributes("PASS", {}, CAT)
    assert norm["distance"] == "UNKNOWN"
    assert norm["direction"] == "UNKNOWN"
    assert norm["outcome"] == "UNKNOWN"


def test_substitution_completed_left_for_formal_filter():
    norm = normalize_attributes("SUBSTITUTION", {}, CAT)
    assert "completed" not in norm  # not filled with UNKNOWN


def test_interval_iou_overlap():
    # Intersection = [500, 1000] = 500ms; union = [0, 1500] = 1500ms → 1/3.
    assert interval_iou(0, 1000, 500, 1500) == 1 / 3


def test_interval_iou_disjoint():
    assert interval_iou(0, 1000, 2000, 3000) == 0.0


def test_dedup_merges_overlapping_same_code():
    # IoU = 700/1000 = 0.7 >= 0.6 threshold → merged.
    a = _ev("SHOT", start=0, end=1000, conf=0.7, desc="射门A")
    b = _ev("SHOT", start=300, end=1000, conf=0.95, desc="射门B更详细")
    res = deduplicate_events([a, b])
    assert len(res.kept) == 1
    assert len(res.dropped) == 1
    # higher confidence wins, longer description preferred
    assert res.kept[0]["confidence"] == 0.95


def test_dedup_keeps_different_codes():
    a = _ev("SHOT", start=0, end=2000)
    b = _ev("GOAL", start=1000, end=3000)
    res = deduplicate_events([a, b])
    assert len(res.kept) == 2


def test_dedup_instantaneous_within_window():
    a = _ev("CORNER", start=1000, key=1000, end=1000, conf=0.9)
    b = _ev("CORNER", start=1200, key=1200, end=1200, conf=0.8)
    res = deduplicate_events([a, b])
    assert len(res.kept) == 1


def test_dedup_instantaneous_far_apart_kept():
    a = _ev("CORNER", start=1000, key=1000, end=1000)
    b = _ev("CORNER", start=10000, key=10000, end=10000)
    res = deduplicate_events([a, b])
    assert len(res.kept) == 2


def test_formal_drops_replay():
    e = _ev()
    e["replay"] = True
    assert not is_formal_event(e, "SHOT")


def test_formal_drops_overturned_goal():
    e = _ev("GOAL")
    e["attributes"] = {"var_status": "OVERTURNED"}
    assert not is_formal_event(e, "GOAL")


def test_formal_drops_incomplete_substitution():
    e = _ev("SUBSTITUTION")
    e["attributes"] = {"completed": False}
    assert not is_formal_event(e, "SUBSTITUTION")
    e["attributes"] = {"completed": True}
    assert is_formal_event(e, "SUBSTITUTION")


def test_relation_assists_valid():
    assert validate_relation("ASSISTS", "ASSIST", "GOAL")


def test_relation_assists_wrong_target():
    assert not validate_relation("ASSISTS", "ASSIST", "SHOT")


def test_relation_shot_save():
    assert validate_relation("SHOT_SAVE", "SHOT", "SAVE")


def test_relation_foul_card_any_card():
    assert validate_relation("FOUL_CARD", "FOUL", "YELLOW_CARD")
    assert validate_relation("FOUL_CARD", "FOUL", "RED_CARD")
    assert not validate_relation("FOUL_CARD", "FOUL", "GOAL")
