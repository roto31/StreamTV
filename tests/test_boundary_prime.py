"""Boundary priming: local-first handoff (deeper, prioritized prime + short URL reuse)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from streamtv.cache import download_queue as dq_mod
from streamtv.cache import playback_mode
from streamtv.cache.download_queue import BOUNDARY_PRIME_EXTRA_SLOTS, DownloadQueue
from streamtv.database.models import StreamSource
from streamtv.ffmpeg import constants as ffmpeg_constants
from streamtv.streaming import channel_manager as cm_mod
from streamtv.streaming.channel_manager import ChannelStream

MAX_SIGNED_URL_REUSE_SECONDS = 120


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> DownloadQueue:
    q = object.__new__(DownloadQueue)
    q._in_flight = set()
    q._on_air = set()
    q.cache_manager = SimpleNamespace(
        over_cap=lambda: False,
        queue_for_download=lambda item: None,
        get_cached_path=lambda sid: None,
    )
    monkeypatch.setattr(dq_mod, "cache_volume_pressure", lambda _d: (10.0, 10**12))
    monkeypatch.setattr(
        dq_mod.config.cache.download_strategy, "max_concurrent_downloads", 2
    )
    monkeypatch.setattr(playback_mode, "youtube_full_cache_enabled", lambda: False)
    monkeypatch.setattr(playback_mode, "source_downloads_enabled", lambda _s: True)
    return q


def _item(source_id: str, source: StreamSource, duration: int = 100) -> SimpleNamespace:
    return SimpleNamespace(source=source, source_id=source_id, duration=duration)


def test_signed_url_reuse_is_short() -> None:
    assert ffmpeg_constants.YOUTUBE_URL_TTL_VOD_SECONDS <= MAX_SIGNED_URL_REUSE_SECONDS


async def test_boundary_prime_ignores_on_air_and_cap_without_marking_on_air(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue._in_flight = {"p1", "p2"}  # at the prefetch cap
    queue.mark_on_air("live")  # an on-air download would block plain prefetch
    started: list[str] = []

    async def fake_download(source_id: str, _item: object) -> None:
        started.append(source_id)
        assert source_id not in queue._on_air

    monkeypatch.setattr(queue, "_download_one", fake_download)

    await queue.ensure_download_started(_item("a", StreamSource.ARCHIVE_ORG))
    await asyncio.sleep(0.01)
    assert started == []  # plain prefetch stays deferred

    await queue.ensure_download_started(
        _item("a", StreamSource.ARCHIVE_ORG), boundary_prime=True
    )
    await asyncio.sleep(0.01)
    assert started == ["a"]
    assert queue._on_air == {"live"}


async def test_boundary_prime_respects_extra_slot_cap(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue._in_flight = {f"p{i}" for i in range(2 + BOUNDARY_PRIME_EXTRA_SLOTS)}
    started: list[str] = []

    async def fake_download(source_id: str, _item: object) -> None:
        started.append(source_id)

    monkeypatch.setattr(queue, "_download_one", fake_download)
    await queue.ensure_download_started(
        _item("a", StreamSource.ARCHIVE_ORG), boundary_prime=True
    )
    await asyncio.sleep(0.01)
    assert started == []


async def test_boundary_prime_still_honors_volume_pressure(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dq_mod, "cache_volume_pressure", lambda _d: (99.0, 10**12))
    started: list[str] = []

    async def fake_download(source_id: str, _item: object) -> None:
        started.append(source_id)

    monkeypatch.setattr(queue, "_download_one", fake_download)
    await queue.ensure_download_started(
        _item("a", StreamSource.ARCHIVE_ORG), boundary_prime=True
    )
    await asyncio.sleep(0.01)
    assert started == []


def _stream(items: list[SimpleNamespace], clients: int) -> ChannelStream:
    cs = object.__new__(ChannelStream)
    cs._schedule_items = [{"media_item": m} for m in items]
    cs._client_count = clients
    cs.channel_number = "1998"
    return cs


def _runtime(
    monkeypatch: pytest.MonkeyPatch,
    cached: set[str],
    *,
    tune_only: bool = False,
    buffered: set[str] | None = None,
) -> AsyncMock:
    dq = SimpleNamespace(
        ensure_download_started=AsyncMock(),
        prioritize=AsyncMock(),
        ensure_ring_buffer=AsyncMock(),
    )
    buffered = buffered or set()
    cache_manager = SimpleNamespace(
        over_cap=lambda: False,
        get_cached_path=lambda sid: "/tmp/x.mp4" if sid in cached else None,
        get_buffer_path=lambda sid, _n: "/tmp/x.part" if sid in buffered else None,
    )
    import streamtv.cache as cache_pkg

    monkeypatch.setattr(cache_pkg, "get_runtime", lambda: (cache_manager, dq))
    monkeypatch.setattr(playback_mode, "tune_only_buffering", lambda: tune_only)
    monkeypatch.setattr(playback_mode, "ring_buffer_max_bytes", lambda: 48 * 1024 * 1024)
    return dq


async def test_prime_archive_next_uses_boundary_prime_and_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dq = _runtime(monkeypatch, cached=set(), tune_only=False)
    nxt = _item("arch", StreamSource.ARCHIVE_ORG, duration=5000)
    cs = _stream([_item("cur", StreamSource.YOUTUBE), nxt], clients=1)
    await cs._prime_upcoming_item(0)
    dq.ensure_download_started.assert_awaited_once_with(nxt, boundary_prime=True)
    dq.prioritize.assert_awaited_once_with(nxt)
    dq.ensure_ring_buffer.assert_not_called()


async def test_prime_archive_tune_only_uses_ring_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """buffer+tune_only: Archive full downloads are disabled — ring-prime instead."""
    dq = _runtime(monkeypatch, cached=set(), tune_only=True)
    nxt = _item("arch", StreamSource.ARCHIVE_ORG, duration=5000)
    cs = _stream([_item("cur", StreamSource.YOUTUBE), nxt], clients=1)
    await cs._prime_upcoming_item(0)
    dq.ensure_ring_buffer.assert_awaited_once()
    assert dq.ensure_ring_buffer.await_args.args[0].source_id == "arch"
    assert dq.ensure_ring_buffer.await_args.args[1] == 48 * 1024 * 1024
    dq.ensure_download_started.assert_not_called()


async def test_prime_without_tuner_does_not_use_boundary_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dq = _runtime(monkeypatch, cached=set(), tune_only=False)
    nxt = _item("arch", StreamSource.ARCHIVE_ORG, duration=5000)
    cs = _stream([_item("cur", StreamSource.YOUTUBE), nxt], clients=0)
    await cs._prime_upcoming_item(0)
    dq.ensure_download_started.assert_awaited_once_with(nxt, boundary_prime=False)


async def test_prime_looks_ahead_past_short_items_until_lead_covered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dq = _runtime(monkeypatch, cached={"c1"})
    shorts = [_item(f"s{i}", StreamSource.YOUTUBE, duration=20) for i in range(6)]
    cached = _item("c1", StreamSource.YOUTUBE, duration=20)
    cs = _stream([_item("cur", StreamSource.YOUTUBE), cached] + shorts, clients=1)
    await cs._prime_upcoming_item(0)
    primed = [c.args[0].source_id for c in dq.ensure_download_started.await_args_list]
    assert primed == ["s0", "s1", "s2"]  # cached skipped, capped by _PRIME_MAX_ITEMS
    assert cm_mod._PRIME_MAX_ITEMS == 4


async def test_prime_stops_once_lead_seconds_covered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dq = _runtime(monkeypatch, cached=set(), tune_only=False)
    long_item = _item("long", StreamSource.ARCHIVE_ORG, duration=int(cm_mod._PRIME_LEAD_SECONDS) + 1)
    after = _item("after", StreamSource.YOUTUBE, duration=30)
    cs = _stream([_item("cur", StreamSource.YOUTUBE), long_item, after], clients=1)
    await cs._prime_upcoming_item(0)
    primed = [c.args[0].source_id for c in dq.ensure_download_started.await_args_list]
    assert primed == ["long"]
