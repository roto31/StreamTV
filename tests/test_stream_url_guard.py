"""Template-like / unsafe user-supplied stream URL rejection."""

from __future__ import annotations

import pytest

from streamtv.validation.playout_guards import validate_stream_url_safety
from streamtv.validation.stream_url_guard import (
    ensure_stream_url_safe,
    stream_url_problem,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abcdefghijk",
        "http://archive.org/download/item/My%20File.mp4",
        "https://archive.org/download/item/Show (1990) - Ep 1.mp4",
        "plex://server/library/metadata/123",
        "/library/metadata/456",
    ],
)
def test_accepts_normal_urls(url: str) -> None:
    assert stream_url_problem(url) is None
    assert ensure_stream_url_safe(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/{{CMD}}",
        "https://example.com/${HOME}",
        "https://example.com/{% x %}",
        "https://example.com/v.mp4\nhttps://evil",
        "https://example.com/v.mp4\x00",
        "file:///etc/passwd",
        "concat:a.mp4|b.mp4",
        "subfile,,start,0:/x",
        "data:text/plain;base64,AAAA",
        "no-scheme-value",
        "",
        None,
        "https://example.com/" + "a" * 5000,
    ],
)
def test_rejects_unsafe_urls(url) -> None:
    assert stream_url_problem(url) is not None
    with pytest.raises(ValueError):
        ensure_stream_url_safe(url)


def test_unified_guard_reports_each_bad_stream() -> None:
    report = validate_stream_url_safety(
        [
            {"id": "ok", "url": "https://example.com/a.mp4"},
            {"id": "bad", "title": "Bad", "url": "https://x/{{T}}"},
            {"id": "blank", "url": ""},
        ],
        channel_label="ch",
    )
    assert len(report.errors) == 1 and "Bad" in report.errors[0]
