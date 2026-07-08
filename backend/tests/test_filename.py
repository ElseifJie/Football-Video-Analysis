"""Filename parsing & sequence validation tests (§4.1)."""
import pytest

from app.services.video.filename import (
    parse_filename,
    validate_file_set,
)


def _p(name):
    return parse_filename(name)


def test_parse_standard_name():
    p = _p("match_20260703_part_001.mp4")
    assert p is not None
    assert p.match_id == "match_20260703"
    assert p.sequence == 1
    assert p.extension == "mp4"


def test_parse_case_insensitive_avi():
    p = _p("MatchX_part_007.AVI")
    assert p is not None
    assert p.sequence == 7
    assert p.extension == "avi"


def test_reject_non_video_extension():
    assert _p("match_part_001.mov") is None


def test_reject_missing_part_token():
    assert _p("match_001.mp4") is None


def test_valid_contiguous_sequence():
    parsed = [_p(f"m_part_{i:03d}.mp4") for i in (1, 2, 3)]
    res = validate_file_set(parsed)
    assert res.valid
    assert res.match_id == "m"
    assert [p.sequence for p in res.files] == [1, 2, 3]


def test_detect_duplicate_sequence():
    parsed = [_p("m_part_001.mp4"), _p("m_part_001.avi")]
    res = validate_file_set(parsed)
    assert not res.valid
    assert any("duplicate" in e for e in res.errors)


def test_detect_sequence_gap():
    parsed = [_p(f"m_part_{i:03d}.mp4") for i in (1, 3)]
    res = validate_file_set(parsed)
    assert not res.valid
    assert any("gap" in e for e in res.errors)


def test_detect_multiple_match_ids():
    parsed = [_p("m1_part_001.mp4"), _p("m2_part_002.mp4")]
    res = validate_file_set(parsed)
    assert not res.valid
    assert any("match_id" in e for e in res.errors)


def test_sequence_not_starting_at_one_is_warning():
    parsed = [_p(f"m_part_{i:03d}.mp4") for i in (2, 3)]
    res = validate_file_set(parsed)
    assert res.valid  # only a warning
    assert any("start" in w for w in res.warnings)
