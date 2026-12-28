"""Shared YouTube budget, limit messages, daily retry, URL reuse."""

from __future__ import annotations

import importlib.util
import json
import time
from datetime import timedelta
from pathlib import Path

from streamtv.utils.clock import utc_now_naive
from streamtv.utils.download_errors import classify_download_error, may_auto_requeue
from streamtv.youtube.request_budget import (
    YouTubeRequestBudget,
    looks_bot_check,
    looks_rate_limited,
)

ROOT = Path(__file__).resolve().parents[1]


def test_request_128_is_refused_with_shared_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    a = YouTubeRequestBudget(127, 0.5, ledger_path=ledger)
    b = YouTubeRequestBudget(127, 0.5, ledger_path=ledger)
    for i in range(127):
        assert (a if i % 2 else b).try_acquire("on_air")
    assert not a.try_acquire("on_air")
    assert not b.try_acquire("background")
    assert len(ledger.read_text().splitlines()) == 127


def test_shared_ledger_keeps_background_share(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    a = YouTubeRequestBudget(4, 0.5, ledger_path=ledger)
    b = YouTubeRequestBudget(4, 0.5, ledger_path=ledger)
    assert a.acquire_shared("background")
    assert b.acquire_shared("background")
    assert not a.acquire_shared("background")
    assert b.acquire_shared("on_air")


def test_every_limit_message_is_recognised() -> None:
    for text in (
        "HTTP Error 429: Too Many Requests",
        "This content isn't available, try again later",
        "The account is rate-limited",
    ):
        assert looks_rate_limited(text), text
    assert not looks_rate_limited("Video unavailable")
    assert not looks_rate_limited("Sign in to confirm your age")
    assert not looks_rate_limited("Sign in to confirm you're not a bot")
    assert looks_bot_check("Sign in to confirm you're not a bot")
    assert looks_bot_check("Sign in to confirm you\u2019re not a bot")
    assert not looks_bot_check("HTTP Error 429: Too Many Requests")


def test_downloader_bot_check_is_transient_without_fleet_pause() -> None:
    from streamtv.youtube.request_budget import youtube_budget

    c = classify_download_error("Sign in to confirm you\u2019re not a bot", source="youtube")
    assert c.failure_class == "transient"
    assert c.retry_after is not None
    assert timedelta(seconds=250) < c.retry_after - utc_now_naive() < timedelta(seconds=360)
    assert youtube_budget().cooldown_remaining() == 0
    limited = classify_download_error("HTTP Error 429: Too Many Requests", source="youtube")
    assert limited.failure_class == "rate_limited"
    assert youtube_budget().cooldown_remaining() > 0


def test_embed_blocked_retries_once_a_day() -> None:
    c = classify_download_error(
        "ERROR: [youtube] x: Video unavailable. Playback on other websites has been disabled by the video owner"
    )
    assert c.failure_class == "transient"
    assert c.retry_after is not None
    assert c.retry_after - utc_now_naive() > timedelta(hours=23)
    assert not may_auto_requeue(c.failure_class, c.retry_after)
    assert may_auto_requeue(c.failure_class, c.retry_after, now=c.retry_after + timedelta(seconds=1))
    private = classify_download_error("ERROR: Private video")
    assert private.retry_after is None


def _wrapper():
    spec = importlib.util.spec_from_file_location("tunarr_yt_dlp", ROOT / "scripts" / "tunarr_yt_dlp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wrapper_reuses_only_unexpired_urls(tmp_path: Path, monkeypatch) -> None:
    w = _wrapper()
    cache = tmp_path / "urls.json"
    monkeypatch.setitem(w.S, "url_cache", cache)
    monkeypatch.setattr(w, "_url_answers", lambda url: True)
    fresh = f"https://r1.googlevideo.com/videoplayback?expire={int(time.time()) + 7200}"
    stale = f"https://r1.googlevideo.com/videoplayback?expire={int(time.time()) + 60}"
    cache.write_text(json.dumps({"aaaaaaaaaaa": {"urls": [fresh], "expires": 0}, "bbbbbbbbbbb": {"urls": [stale], "expires": 0}}))
    assert w._reused_urls("aaaaaaaaaaa") == [fresh]
    assert w._reused_urls("bbbbbbbbbbb") == []
    manifest = (
        "https://manifest.googlevideo.com/api/manifest/hls_playlist/"
        f"expire/{int(time.time()) + 7200}/id/abc"
    )
    cache.write_text(json.dumps({"ccccccccccc": {"urls": [manifest], "expires": 0}}))
    assert w._expire_epoch(manifest) is not None
    assert w._reused_urls("ccccccccccc") == [manifest]


def test_wrapper_limit_counts_other_processes(tmp_path: Path, monkeypatch) -> None:
    w = _wrapper()
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setitem(w.S, "ledger", ledger)
    monkeypatch.setitem(w.S, "max_per_hour", 2)
    ledger.write_text(json.dumps({"t": time.time(), "k": "background"}) + "\n")
    assert w._take_slot()
    assert not w._take_slot()


def test_wrapper_falls_back_to_streamtv_for_unlisted_items(tmp_path: Path, monkeypatch) -> None:
    w = _wrapper()
    items = tmp_path / "relay_items.json"
    items.write_text(json.dumps({"items": {"7": {"url": "https://archive.org/download/a/b.mp4"}}}))
    monkeypatch.setitem(w.S, "relay_items", items)
    assert w._item_endpoint("7").endswith("/item/7")
    assert w._item_endpoint("8").endswith("/api/addons/tunarr-remote/item/8")


def test_wrapper_bot_check_does_not_write_cooldown(tmp_path: Path, monkeypatch) -> None:
    w = _wrapper()
    cooldown = tmp_path / "youtube_rate_limit_until"
    monkeypatch.setitem(w.S, "cooldown", cooldown)
    assert not w._looks_rate_limited("Sign in to confirm you're not a bot")
    assert w._looks_rate_limited("HTTP Error 429: Too Many Requests")
    assert not cooldown.exists()
