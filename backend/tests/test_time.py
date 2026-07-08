"""Time formatting & bound tests (§5.3)."""
from app.services.events.time import format_ms, parse_hhmmssmmm, validate_time_bounds


def test_format_basic():
    assert format_ms(0) == "00:00:00.000"
    assert format_ms(123400) == "00:02:03.400"
    assert format_ms(3661500) == "01:01:01.500"


def test_format_none_is_empty():
    assert format_ms(None) == ""


def test_roundtrip():
    for ms in (0, 1000, 123400, 3661500):
        assert parse_hhmmssmmm(format_ms(ms)) == ms


def test_bounds_valid():
    assert validate_time_bounds(100, 200, 300)
    assert validate_time_bounds(200, 200, 200)  # instantaneous


def test_bounds_invalid_order():
    assert not validate_time_bounds(300, 200, 100)


def test_bounds_exceeds_duration():
    assert not validate_time_bounds(0, 0, 5000, video_duration_ms=1000)


def test_bounds_negative():
    assert not validate_time_bounds(-1, 0, 10)
