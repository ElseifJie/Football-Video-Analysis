"""TOS URI parsing tests (design doc §7.1, §15.2)."""
import pytest

from app.core.errors import InvalidTosUriError
from app.services.tos.uri import parse_tos_uri


def test_parse_standard_uri():
    uri = parse_tos_uri("tos://my-bucket/matches/match_20260703/")
    assert uri.bucket == "my-bucket"
    assert uri.prefix == "matches/match_20260703"


def test_parse_without_trailing_slash():
    uri = parse_tos_uri("tos://bucket/a/b")
    assert uri.prefix == "a/b"
    assert uri.object_uri("a/b/c.mp4") == "tos://bucket/a/b/c.mp4"


def test_reject_http_uri():
    with pytest.raises(InvalidTosUriError):
        parse_tos_uri("https://example.com/x")


def test_reject_empty_bucket():
    with pytest.raises(InvalidTosUriError):
        parse_tos_uri("tos:///prefix/")


def test_reject_traversal():
    with pytest.raises(InvalidTosUriError):
        parse_tos_uri("tos://bucket/../etc/passwd")


def test_reject_no_scheme():
    with pytest.raises(InvalidTosUriError):
        parse_tos_uri("bucket/prefix/")
