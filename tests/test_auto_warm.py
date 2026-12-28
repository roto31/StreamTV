"""Idle source auto-warm selection + cadence."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from streamtv.cache.auto_warm import (
    auto_warm_enabled,
    select_cacheable_warm_items,
    select_youtube_warm_items,
    warm_idle_youtube_window,
)
from streamtv.database.models import StreamSource


def _yt(sid: str) -> SimpleNamespace:
    return SimpleNamespace(source=StreamSource.YOUTUBE, source_id=sid, id=1)


def _arc(sid: str) -> SimpleNamespace:
    return SimpleNamespace(source=StreamSource.ARCHIVE_ORG, source_id=sid, id=2)


def test_select_youtube_warm_items_skips_archive_and_bounds() -> None:
    schedule = [
        {"media_item": _arc("a1")},
        {"media_item": _yt("y1")},
        {"media_item": _yt("y2")},
        {"media_item": _arc("a2")},
    ]
    assert [m.source_id for m in select_youtube_warm_items(schedule, 0, 2)] == ["y1"]
    assert [m.source_id for m in select_youtube_warm_items(schedule, 1, 3)] == [
        "y1",
        "y2",
    ]
    assert select_youtube_warm_items(schedule, 99, 2) == []
    assert select_youtube_warm_items([], 0, 2) == []


def test_select_cacheable_warm_items_includes_archive_and_youtube() -> None:
    schedule = [
        {"media_item": _arc("a1")},
        {"media_item": _yt("y1")},
        {"media_item": SimpleNamespace(source=StreamSource.PBS, source_id="p1", id=3)},
        {"media_item": _arc("a2")},
    ]
    assert [m.source_id for m in select_cacheable_warm_items(schedule, 0, 4)] == [
        "a1",
        "y1",
        "a2",
    ]


def test_auto_warm_requires_youtube_full_cache_or_tune_only_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg
    from streamtv.cache import playback_mode

    monkeypatch.setattr(cfg.config.cache, "enabled", True)
    monkeypatch.setattr(cfg.config.cache, "auto_warm_enabled", True)
    monkeypatch.setattr(playback_mode, "youtube_full_cache_enabled", lambda: False)
    monkeypatch.setattr(playback_mode, "tune_only_buffering", lambda: False)
    assert auto_warm_enabled() is False

    monkeypatch.setattr(playback_mode, "tune_only_buffering", lambda: True)
    assert auto_warm_enabled() is True


@pytest.mark.asyncio
async def test_warm_idle_youtube_window_cadence_and_prioritize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg
    from streamtv.cache import auto_warm as aw

    monkeypatch.setattr(aw, "auto_warm_enabled", lambda: True)
    monkeypatch.setattr(aw, "auto_warm_interval_seconds", lambda: 60.0)
    monkeypatch.setattr(cfg.config.cache, "prefetch_count", 2)
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.source_downloads_enabled",
        lambda source: source == StreamSource.YOUTUBE,
    )
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )

    queue = AsyncMock()
    queue.cache_manager = SimpleNamespace(
        over_cap=lambda: False,
        set_pin_group=lambda _k, _v: None,
        get_cached_path=lambda _sid: None,
        get_buffer_path=lambda _sid, _min_bytes: None,
    )
    schedule = [
        {"media_item": _yt("open")},
        {"media_item": _yt("next")},
    ]

    first = await warm_idle_youtube_window(
        channel_number="2026",
        schedule_items=schedule,
        guide_index=0,
        download_queue=queue,
        last_warm_mono=0.0,
        now_mono=100.0,
    )
    assert first == 100.0
    assert queue.enqueue.await_count == 2
    assert queue.ensure_download_started.await_count == 2  # current and next
    assert queue.ensure_download_started.await_args.kwargs.get("boundary_prime") is True
    queue.prioritize.assert_awaited_once()
    queue.ensure_ring_buffer.assert_not_called()

    second = await warm_idle_youtube_window(
        channel_number="2026",
        schedule_items=schedule,
        guide_index=0,
        download_queue=queue,
        last_warm_mono=first,
        now_mono=130.0,
    )
    assert second == first
    assert queue.enqueue.await_count == 2


@pytest.mark.asyncio
async def test_warm_idle_youtube_window_advances_to_next_uncached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path
    from streamtv import config as cfg
    from streamtv.cache import auto_warm as aw

    monkeypatch.setattr(aw, "auto_warm_enabled", lambda: True)
    monkeypatch.setattr(aw, "auto_warm_interval_seconds", lambda: 60.0)
    monkeypatch.setattr(cfg.config.cache, "prefetch_count", 2)
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.source_downloads_enabled",
        lambda source: source == StreamSource.YOUTUBE,
    )
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )

    queue = AsyncMock()
    queue.cache_manager = SimpleNamespace(
        over_cap=lambda: False,
        set_pin_group=lambda _k, _v: None,
        get_cached_path=lambda sid: Path("/tmp/open.mp4") if sid == "open" else None,
        get_buffer_path=lambda _sid, _min_bytes: None,
    )
    schedule = [
        {"media_item": _arc("open")},
        {"media_item": _yt("next")},
    ]

    await warm_idle_youtube_window(
        channel_number="1998",
        schedule_items=schedule,
        guide_index=0,
        download_queue=queue,
        last_warm_mono=0.0,
        now_mono=200.0,
    )
    assert queue.enqueue.await_count == 1
    assert queue.prioritize.await_args.args[0].source_id == "next"


@pytest.mark.asyncio
async def test_warm_idle_youtube_window_starts_archive_ring_buffer_when_cold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg
    from streamtv.cache import auto_warm as aw

    monkeypatch.setattr(aw, "auto_warm_enabled", lambda: True)
    monkeypatch.setattr(aw, "auto_warm_interval_seconds", lambda: 60.0)
    monkeypatch.setattr(cfg.config.cache, "prefetch_count", 2)
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.source_downloads_enabled",
        lambda source: source == StreamSource.YOUTUBE,
    )
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.ring_buffer_max_bytes",
        lambda: 48 * 1024 * 1024,
    )

    queue = AsyncMock()
    queue.cache_manager = SimpleNamespace(
        over_cap=lambda: False,
        set_pin_group=lambda _k, _v: None,
        get_cached_path=lambda _sid: None,
        get_buffer_path=lambda _sid, _min_bytes: None,
    )
    schedule = [
        {"media_item": _arc("arch-head")},
        {"media_item": _yt("yt-next")},
    ]

    await warm_idle_youtube_window(
        channel_number="101",
        schedule_items=schedule,
        guide_index=0,
        download_queue=queue,
        last_warm_mono=0.0,
        now_mono=300.0,
    )
    assert [call.args[0].source_id for call in queue.enqueue.await_args_list] == ["yt-next"]
    queue.ensure_download_started.assert_not_called()
    queue.prioritize.assert_not_called()
    queue.ensure_ring_buffer.assert_awaited_once()
    assert queue.ensure_ring_buffer.await_args.args[0].source_id == "arch-head"
    assert queue.ensure_ring_buffer.await_args.args[1] == 48 * 1024 * 1024
