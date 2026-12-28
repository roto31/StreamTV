"""Client-visible keepalive-only recovery + playlist hygiene helpers."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from streamtv.database.models import StreamSource
from streamtv.scheduling.playlist_hygiene import (
    HygieneItem,
    cap_source_flips,
    filter_uncached_shorts,
    is_blender_channel,
    is_short_spot,
    short_run_prime_count,
    short_spot_stats,
)
from streamtv.streaming.mpegts_keepalive import is_keepalive_chunk, keepalive_chunk
from streamtv.streaming import channel_manager as cm_mod
from streamtv.streaming.channel_manager import ChannelStream


def test_is_keepalive_chunk_matches_helper() -> None:
    assert is_keepalive_chunk(keepalive_chunk()) is True
    # Non-null PID sample (video PID 0x0100)
    fake = bytes([0x47, 0x01, 0x00, 0x10] + [0x11] * 184)
    assert is_keepalive_chunk(fake) is False
    assert is_keepalive_chunk(b"") is False


def test_short_spot_and_blender_stats() -> None:
    items = [
        HygieneItem("a", "ARCHIVE_ORG", 30),
        HygieneItem("b", "YOUTUBE", 25),
        HygieneItem("c", "ARCHIVE_ORG", 1200),
    ]
    assert is_short_spot(30) is True
    assert is_short_spot(120) is False
    stats = short_spot_stats(items)
    assert stats["short_lt_threshold"] == 2
    assert stats["short_pct"] > 40
    assert is_blender_channel(items) is True


def test_filter_uncached_shorts_keeps_cached() -> None:
    items = [
        HygieneItem("a", "ARCHIVE_ORG", 30, cached=False),
        HygieneItem("b", "ARCHIVE_ORG", 30, cached=True),
        HygieneItem("c", "ARCHIVE_ORG", 600, cached=False),
    ]
    out = filter_uncached_shorts(items)
    assert [i.source_id for i in out] == ["b", "c"]


def test_cap_source_flips_skips_excess_hops() -> None:
    items = []
    for i in range(10):
        src = "YOUTUBE" if i % 2 else "ARCHIVE_ORG"
        items.append(HygieneItem(f"id{i}", src, 60))
    capped = cap_source_flips(items, window_sec=600.0, max_flips=2)
    # Far fewer than 10 when flips are capped.
    assert len(capped) < len(items)
    assert len(capped) >= 3


def test_short_run_prime_count_stops_at_long() -> None:
    upcoming = [
        HygieneItem("s0", "ARCHIVE_ORG", 30),
        HygieneItem("s1", "ARCHIVE_ORG", 30),
        HygieneItem("long", "ARCHIVE_ORG", 600),
        HygieneItem("s2", "ARCHIVE_ORG", 30),
    ]
    assert short_run_prime_count(upcoming, max_items=4) == 2


def _stream() -> ChannelStream:
    ch = SimpleNamespace(id=1, number="1998", name="test")
    cs = object.__new__(ChannelStream)
    cs.channel_id = 1
    cs.channel_number = "1998"
    cs.channel_name = "test"
    cs._client_queues = []
    cs._client_count = 1
    cs._is_running = True
    cs._keepalive_recovering = False
    cs._abort_for_keepalive_recover = False
    cs._abort_current_item_for_tune = False
    cs._keepalive_recover_task = None
    cs._last_payload_mono = 0.0
    cs._item_stream_started_mono = 0.0
    cs._playout_keepalive_since = 0.0
    cs._keepalive_resume_requested = False
    cs._keepalive_resume_seek = 0.0
    cs._item_payload_seen = True
    cs._keepalive_cooldown_until = 0.0
    cs._last_played_media = SimpleNamespace(
        title="Olympics feature",
        source=StreamSource.ARCHIVE_ORG,
        source_id="arch1",
        duration=3600,
    )
    cs._schedule_items = []
    cs._current_item_index = 0
    cs._direct_stream_fallback = True
    return cs


@pytest.mark.asyncio
async def test_broadcast_payload_resets_watchdog_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    cs = _stream()
    monkeypatch.setattr(cm_mod, "keepalive_only_recover_sec", lambda: 25.0)
    q: asyncio.Queue = asyncio.Queue()
    cs._client_queues = [q]
    fake_payload = bytes([0x47, 0x01, 0x00, 0x10] + [0x22] * 184)
    cs._broadcast_to_clients(fake_payload)
    assert cs._last_payload_mono > 0
    assert q.qsize() == 1


@pytest.mark.asyncio
async def test_keepalive_watchdog_schedules_recover_once(monkeypatch: pytest.MonkeyPatch) -> None:
    cs = _stream()
    monkeypatch.setattr(cm_mod, "keepalive_only_recover_sec", lambda: 1.0)
    called = {"n": 0}

    async def fake_recover() -> bool:
        called["n"] += 1
        cs._keepalive_recovering = True
        await asyncio.sleep(0.1)
        cs._keepalive_recovering = False
        return False

    cs._recover_keepalive_only = fake_recover  # type: ignore[method-assign]
    cs._last_payload_mono = 0.0
    cs._broadcast_to_clients(keepalive_chunk())
    await asyncio.sleep(0.02)
    assert called["n"] == 1
    # Second KA while recovery task still running must not double-schedule.
    cs._broadcast_to_clients(keepalive_chunk())
    await asyncio.sleep(0.02)
    assert called["n"] == 1
    await asyncio.sleep(0.12)


@pytest.mark.asyncio
async def test_recover_primes_ring_when_buffer_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    cs = _stream()
    monkeypatch.setattr(cm_mod, "keepalive_only_recover_sec", lambda: 1.0)

    dq = SimpleNamespace(ensure_ring_buffer=AsyncMock())
    cm = SimpleNamespace(
        get_cached_path=lambda _sid: None,
        get_buffer_path=lambda _sid, _n: MagicMock(),
    )

    def fake_runtime():
        return cm, dq

    monkeypatch.setattr(
        "streamtv.cache.get_runtime",
        fake_runtime,
    )
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )
    cs._last_payload_mono = 0.0
    ok = await cs._recover_keepalive_only()
    assert ok is True
    dq.ensure_ring_buffer.assert_awaited()
    assert cs._direct_stream_fallback is False


@pytest.mark.asyncio
async def test_grace_suppresses_recover(monkeypatch: pytest.MonkeyPatch) -> None:
    cs = _stream()
    monkeypatch.setattr(cm_mod, "keepalive_only_recover_sec", lambda: 1.0)
    monkeypatch.setattr(cm_mod, "keepalive_recover_grace_sec", lambda: 45.0)
    import time as _time

    now = _time.monotonic()
    cs._item_stream_started_mono = now
    cs._playout_keepalive_since = now - 30
    cs._last_payload_mono = now - 30
    called = {"n": 0}

    async def fake_recover() -> bool:
        called["n"] += 1
        return False

    cs._recover_keepalive_only = fake_recover  # type: ignore[method-assign]
    cs._broadcast_to_clients(keepalive_chunk())
    await asyncio.sleep(0.02)
    assert called["n"] == 0


@pytest.mark.asyncio
async def test_recover_does_not_abort_when_local_bytes_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    dq = SimpleNamespace(ensure_ring_buffer=AsyncMock())
    cm = SimpleNamespace(
        get_cached_path=lambda _sid: "/tmp/cached.mp4",
        get_buffer_path=lambda _sid, _n: None,
    )
    monkeypatch.setattr("streamtv.cache.get_runtime", lambda: (cm, dq))
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )
    cs._item_stream_started_mono = 0.0
    ok = await cs._recover_keepalive_only()
    assert ok is True
    assert cs._abort_for_keepalive_recover is False
    assert cs._abort_current_item_for_tune is False
    assert cs._keepalive_resume_requested is True


@pytest.mark.asyncio
async def test_recover_archive_no_local_bytes_does_not_abort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Archive mid-item: defer to FFmpeg stall; never abort (ship gate)."""
    cs = _stream()
    dq = SimpleNamespace(ensure_ring_buffer=AsyncMock())
    cm = SimpleNamespace(
        get_cached_path=lambda _sid: None,
        get_buffer_path=lambda _sid, _n: None,
    )
    monkeypatch.setattr("streamtv.cache.get_runtime", lambda: (cm, dq))
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )
    ok = await cs._recover_keepalive_only()
    assert ok is False
    assert cs._abort_for_keepalive_recover is False
    assert cs._abort_current_item_for_tune is False


@pytest.mark.asyncio
async def test_recover_non_archive_aborts_when_no_local_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    cs._last_played_media = SimpleNamespace(
        title="yt clip",
        source=StreamSource.YOUTUBE,
        source_id="yt1",
        duration=600,
    )
    dq = SimpleNamespace(ensure_ring_buffer=AsyncMock())
    cm = SimpleNamespace(
        get_cached_path=lambda _sid: None,
        get_buffer_path=lambda _sid, _n: None,
    )
    monkeypatch.setattr("streamtv.cache.get_runtime", lambda: (cm, dq))
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )
    ok = await cs._recover_keepalive_only()
    assert ok is False
    assert cs._abort_for_keepalive_recover is True


@pytest.mark.asyncio
async def test_cold_start_without_payload_does_not_recover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    monkeypatch.setattr(cm_mod, "keepalive_only_recover_sec", lambda: 1.0)
    monkeypatch.setattr(cm_mod, "keepalive_recover_grace_sec", lambda: 0.0)
    cs._item_payload_seen = False
    cs._item_stream_started_mono = 0.0
    cs._playout_keepalive_since = 0.0
    cs._last_payload_mono = 0.0
    called = {"n": 0}

    async def fake_recover() -> bool:
        called["n"] += 1
        return False

    cs._recover_keepalive_only = fake_recover  # type: ignore[method-assign]
    cs._broadcast_to_clients(keepalive_chunk())
    await asyncio.sleep(0.02)
    assert called["n"] == 0
