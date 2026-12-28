"""On-air downloads take priority over prefetch in DownloadQueue."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from streamtv.cache import download_queue as dq_mod
from streamtv.cache import playback_mode
from streamtv.cache.download_queue import DownloadQueue
from streamtv.database.models import StreamSource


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


def _item(source_id: str = "a") -> SimpleNamespace:
    return SimpleNamespace(source=StreamSource.ARCHIVE_ORG, source_id=source_id)


def test_prefetch_yields_while_on_air_active(queue: DownloadQueue) -> None:
    assert queue._prefetch_can_start() is True
    assert queue._prefetch_slot_count() == 2
    queue.mark_on_air("x")
    assert queue._prefetch_can_start() is False
    assert queue._prefetch_slot_count() == 0
    queue.clear_on_air("x")
    assert queue._prefetch_can_start() is True


async def test_on_air_start_ignores_saturated_prefetch_slots(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue._in_flight = {"p1", "p2"}  # prefetch already at the concurrency cap
    seen_on_air: list[bool] = []

    async def fake_download(source_id: str, _item: object) -> None:
        seen_on_air.append(source_id in queue._on_air)

    monkeypatch.setattr(queue, "_download_one", fake_download)

    await queue.ensure_download_started(_item("a"))  # prefetch: deferred
    await asyncio.sleep(0)
    assert seen_on_air == []

    await queue.ensure_download_started(_item("a"), on_air=True)
    await asyncio.sleep(0.01)
    assert seen_on_air == [True]
    assert "a" not in queue._on_air
    assert "a" not in queue._in_flight


async def test_on_air_start_still_honors_volume_pressure(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dq_mod, "cache_volume_pressure", lambda _d: (99.0, 10**12))
    started: list[str] = []

    async def fake_download(source_id: str, _item: object) -> None:
        started.append(source_id)

    monkeypatch.setattr(queue, "_download_one", fake_download)
    await queue.ensure_download_started(_item("a"), on_air=True)
    await asyncio.sleep(0.01)
    assert started == []
    assert queue._on_air == set()


async def test_prioritize_starts_with_boundary_prime(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_enqueue(_item: object) -> None:
        return None

    async def fake_start(media_item: object, **kwargs: object) -> None:
        seen["source_id"] = getattr(media_item, "source_id", None)
        seen.update(kwargs)

    monkeypatch.setattr(queue, "enqueue", fake_enqueue)
    monkeypatch.setattr(queue, "ensure_download_started", fake_start)
    queue.db_session_factory = lambda: SimpleNamespace(
        query=lambda *_a, **_k: SimpleNamespace(
            filter=lambda *_a, **_k: SimpleNamespace(first=lambda: None)
        ),
        close=lambda: None,
    )
    await queue.prioritize(_item("warm"))
    assert seen.get("source_id") == "warm"
    assert seen.get("boundary_prime") is True


async def test_boundary_prime_starts_when_large_ssd_prefetch_paused(
    queue: DownloadQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    free = 17 * 1024 * 1024 * 1024
    monkeypatch.setattr(dq_mod, "cache_volume_pressure", lambda _d: (92.7, free))
    started: list[str] = []

    async def fake_download(source_id: str, _item: object) -> None:
        started.append(source_id)

    monkeypatch.setattr(queue, "_download_one", fake_download)
    await queue.ensure_download_started(_item("head"), boundary_prime=True)
    await asyncio.sleep(0.01)
    assert started == ["head"]
    assert queue._prefetch_can_start() is False
