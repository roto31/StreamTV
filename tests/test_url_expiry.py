"""Signed-URL expiry rule for the YouTube resolved-URL cache."""

from __future__ import annotations

import time

from streamtv.utils.url_expiry import (
    URL_EXPIRY_MARGIN_SECONDS,
    earliest_expire_epoch,
    extract_expire_epoch,
    outlives,
)

_BASE = "https://rr3---sn-x.googlevideo.com/videoplayback?id=1&expire="


def test_extract_expire_epoch() -> None:
    assert extract_expire_epoch(f"{_BASE}1900000000&ip=1") == 1_900_000_000.0
    assert extract_expire_epoch(f"{_BASE}abc") is None
    assert extract_expire_epoch("https://example.com/v.mp4") is None
    assert extract_expire_epoch("") is None


def test_earliest_expire_across_video_audio_tuple() -> None:
    pair = (f"{_BASE}1900000500", f"{_BASE}1900000100")
    assert earliest_expire_epoch(pair) == 1_900_000_100.0
    assert earliest_expire_epoch(("https://a/v", "https://a/a")) is None


def test_outlives_requires_duration_plus_margin() -> None:
    now = 1_000.0
    margin = URL_EXPIRY_MARGIN_SECONDS
    assert outlives(None, 99999, now=now)
    assert outlives(now + 600 + margin, 600, now=now)
    assert not outlives(now + 600 + margin - 1, 600, now=now)
    assert not outlives(now + 10, 0, now=now)  # inside the safety margin


def test_adapter_cache_evicts_url_that_will_not_outlive_item() -> None:
    from streamtv.streaming.youtube_adapter import YouTubeAdapter

    adapter = YouTubeAdapter(request_delay=0)
    vid = "expirytest1"
    try:
        soon = f"{_BASE}{int(time.time()) + 300}"
        adapter._cached_url_set(vid, soon)
        assert adapter._cached_url_get(vid, 0) == soon  # outlives margin only
        assert adapter._cached_url_get(vid, 600) is None  # 10 min item, 5 min URL
        assert adapter._cached_url_get(vid, 0) is None  # evicted

        later = f"{_BASE}{int(time.time()) + 6 * 3600}"
        adapter._cached_url_set(vid, later)
        assert adapter._cached_url_get(vid, 3600) == later
        adapter._cached_url_set(vid, "https://example.com/no-expire")
        assert adapter._cached_url_get(vid, 99999) == "https://example.com/no-expire"
    finally:
        adapter._executor.shutdown(wait=False)
        adapter._tune_executor.shutdown(wait=False)
        YouTubeAdapter._shared_url_cache.pop(vid, None)
