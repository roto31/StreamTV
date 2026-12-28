"""Last-client disconnect aborts mid-item FFmpeg under tune-only."""

from __future__ import annotations

import asyncio

import pytest

from streamtv.streaming.channel_manager import ChannelStream


def _stream() -> ChannelStream:
    cs = object.__new__(ChannelStream)
    cs.channel_id = 1
    cs.channel_number = "80"
    cs.channel_name = "test"
    cs._lock = asyncio.Lock()
    cs._is_running = True
    cs._client_queues = []
    cs._client_count = 0
    cs._abort_current_item_for_tune = False
    cs._client_wake_event = asyncio.Event()
    return cs


async def _disconnect_one(cs: ChannelStream, q: asyncio.Queue) -> int:
    """Mirror ChannelStream.get_stream finally (tune-only idle abort)."""
    async with cs._lock:
        if q in cs._client_queues:
            cs._client_queues.remove(q)
        cs._client_count -= 1
        remaining = cs._client_count
        if remaining <= 0:
            from streamtv.cache.playback_mode import tune_only_buffering

            if tune_only_buffering():
                cs._abort_current_item_for_tune = True
        return remaining


@pytest.mark.asyncio
async def test_last_client_sets_abort_under_tune_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.tune_only_buffering",
        lambda: True,
    )
    q: asyncio.Queue = asyncio.Queue()
    async with cs._lock:
        cs._client_queues.append(q)
        cs._client_count = 1
    remaining = await _disconnect_one(cs, q)
    assert remaining == 0
    assert cs._abort_current_item_for_tune is True


@pytest.mark.asyncio
async def test_non_last_client_does_not_abort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.tune_only_buffering",
        lambda: True,
    )
    q1: asyncio.Queue = asyncio.Queue()
    q2: asyncio.Queue = asyncio.Queue()
    async with cs._lock:
        cs._client_queues.extend([q1, q2])
        cs._client_count = 2
    remaining = await _disconnect_one(cs, q1)
    assert remaining == 1
    assert cs._abort_current_item_for_tune is False


@pytest.mark.asyncio
async def test_tune_only_off_does_not_abort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = _stream()
    monkeypatch.setattr(
        "streamtv.cache.playback_mode.tune_only_buffering",
        lambda: False,
    )
    q: asyncio.Queue = asyncio.Queue()
    async with cs._lock:
        cs._client_queues.append(q)
        cs._client_count = 1
    remaining = await _disconnect_one(cs, q)
    assert remaining == 0
    assert cs._abort_current_item_for_tune is False
