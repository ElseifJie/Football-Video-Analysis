"""Model output parsing tests (§9.3, §9.4)."""
import json

from app.services.ark.parse import parse_model_output, strip_code_fences

CAT = None  # use default catalog inside parse


def _valid_output():
    return {
        "video_filename": "m_part_001.mp4",
        "events": [
            {
                "event_ref": "evt-1",
                "event_code": "SHOT",
                "start_time_ms": 1000,
                "key_moment_ms": 1100,
                "end_time_ms": 1500,
                "confidence": 0.9,
                "description": "禁区弧右脚射门被扑出",
                "replay": False,
                "attributes": {"outcome": "SAVED"},
                "relations": [],
            }
        ],
    }


def test_strip_code_fences_json():
    raw = "```json\n{\"a\":1}\n```"
    assert strip_code_fences(raw) == '{"a":1}'


def test_parse_valid_output():
    text = json.dumps(_valid_output())
    res = parse_model_output(text, "m_part_001.mp4")
    assert res.ok
    assert res.output is not None
    assert len(res.output.events) == 1


def test_parse_output_wrapped_in_fences():
    text = "```json\n" + json.dumps(_valid_output()) + "\n```"
    res = parse_model_output(text, "m_part_001.mp4")
    assert res.ok


def test_parse_invalid_json():
    res = parse_model_output("not json at all", "m_part_001.mp4")
    assert not res.ok
    assert res.needs_repair
    assert any("JSON" in e or "json" in e for e in res.errors)


def test_parse_invalid_event_code_needs_repair():
    payload = _valid_output()
    payload["events"][0]["event_code"] = "BANANA"
    res = parse_model_output(json.dumps(payload), "m_part_001.mp4")
    assert not res.ok
    assert res.needs_repair


def test_parse_missing_required_attr_does_not_hard_fail():
    """PASS without attributes: schema is valid, semantic warning surfaces as
    missing attrs -> we still normalize to UNKNOWN rather than hard-fail."""
    payload = {
        "video_filename": "m_part_001.mp4",
        "events": [
            {
                "event_code": "PASS",
                "start_time_ms": 0,
                "key_moment_ms": 0,
                "end_time_ms": 100,
                "confidence": 0.8,
                "description": "中场短传",
            }
        ],
    }
    res = parse_model_output(json.dumps(payload), "m_part_001.mp4")
    assert res.ok  # normalized to UNKNOWN, not rejected
    assert res.output.events[0].attributes["distance"] == "UNKNOWN"


def test_parse_empty_events_array_ok():
    res = parse_model_output(json.dumps({"video_filename": "x.mp4", "events": []}), "x.mp4")
    assert res.ok
    assert res.output.events == []


def test_parse_fills_filename_when_missing():
    payload = _valid_output()
    payload["video_filename"] = ""
    res = parse_model_output(json.dumps(payload), "m_part_001.mp4")
    assert res.ok
    assert res.output.video_filename == "m_part_001.mp4"
