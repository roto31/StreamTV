"""Stall handoff helpers (Lesson 41 / transition keepalive)."""

from __future__ import annotations

import os

from streamtv.streaming.channel_manager import (
    is_ffmpeg_stall_error,
    stall_handoff_sec,
    stall_resume_seek_seconds,
)


def test_is_ffmpeg_stall_error_matches_runtime_message() -> None:
    exc = RuntimeError(
        "FFmpeg stalled — no stdout for 90s after first chunk "
        "(STREAMTV_FFMPEG_STALL_SEC=90)"
    )
    assert is_ffmpeg_stall_error(exc) is True


def test_is_ffmpeg_stall_error_matches_recent_window() -> None:
    exc = RuntimeError(
        "FFmpeg stalled — no stdout for recent window (24000 B / 20s, floor=16384 B/s)"
    )
    assert is_ffmpeg_stall_error(exc) is True


def test_is_ffmpeg_stall_error_rejects_unrelated() -> None:
    assert is_ffmpeg_stall_error(RuntimeError("HTTP 403 Forbidden")) is False
    assert is_ffmpeg_stall_error(TimeoutError("timed out")) is False


def test_stall_resume_mid_item() -> None:
    assert stall_resume_seek_seconds(400.0, 1417.0) == 400.0


def test_stall_resume_near_eof_advances() -> None:
    assert stall_resume_seek_seconds(1300.0, 1417.0) is None


def test_stall_resume_unknown_duration_keeps_offset() -> None:
    assert stall_resume_seek_seconds(90.0, 0) == 90.0


def test_stall_handoff_sec_default_and_clamp(monkeypatch) -> None:
    monkeypatch.delenv("STREAMTV_STALL_HANDOFF_SEC", raising=False)
    assert stall_handoff_sec() == 20.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "8")
    assert stall_handoff_sec() == 8.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "1")
    assert stall_handoff_sec() == 5.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "999")
    assert stall_handoff_sec() == 120.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "nope")
    assert stall_handoff_sec() == 20.0


import asyncio
from types import SimpleNamespace
import pytest

from streamtv.database.models import StreamSource
from streamtv.streaming.channel_manager import ChannelStream


def _make_stream_stub(channel_number: str = "80") -> ChannelStream:
    cs = ChannelStream.__new__(ChannelStream)
    cs.channel_number = channel_number
    cs._is_running = True
    cs._abort_current_item_for_tune = False
    cs._abort_for_keepalive_recover = False
    cs._client_count = 1
    cs._client_queues = []
    cs._direct_stream_fallback = False
    cs._pending_archive_tune_seek_seconds = 0.0
    cs._last_item_eof_complete = False
    cs._broadcast_to_clients = lambda chunk: None
    return cs


def test_archive_cached_mid_item_stall_resumes_with_seek(monkeypatch) -> None:
    cs = _make_stream_stub("1988")
    seeks: list[float] = []
    calls = 0
    clock = [100.0]

    async def fake_stream_single_item(
        media_item, channel_number, *, allow_direct_archive=False, tune_priority=False, archive_tune_seek_seconds=0.0
    ):
        nonlocal calls
        calls += 1
        seeks.append(archive_tune_seek_seconds)
        if calls == 1:
            clock[0] = 300.0
            yield b"ts-chunk-1"
            raise RuntimeError("FFmpeg stalled — no stdout for 45s after first chunk")
        clock[0] = 310.0
        yield b"ts-chunk-2"

    cs.streamer = SimpleNamespace(_stream_single_item=fake_stream_single_item)
    import time as _t
    monkeypatch.setattr(_t, "monotonic", lambda: clock[0])

    item = SimpleNamespace(
        source=StreamSource.ARCHIVE_ORG,
        source_id=None,
        title="Calgary 1988 Mens Downhill",
        duration=1800,
    )
    sent, stall_failed, exc = asyncio.run(
        cs._stream_archive_with_stall_recovery(
            item,
            allow_direct_archive=False,
            tune_priority=True,
            archive_tune_seek_seconds=0.0,
            guide_aligned_tune=False,
            label="cached",
        )
    )
    assert sent is True
    assert stall_failed is False
    assert exc is None
    assert seeks == [0.0, 200.0]


def test_archive_eof_stall_marks_complete(monkeypatch) -> None:
    cs = _make_stream_stub("2002")
    clock = [0.0]

    async def fake_stream_single_item(
        media_item, channel_number, *, allow_direct_archive=False, tune_priority=False, archive_tune_seek_seconds=0.0
    ):
        clock[0] = 950.0
        yield b"ts-chunk"
        raise RuntimeError("FFmpeg stalled — no stdout for 45s after first chunk")

    cs.streamer = SimpleNamespace(_stream_single_item=fake_stream_single_item)
    import time as _t
    monkeypatch.setattr(_t, "monotonic", lambda: clock[0])

    item = SimpleNamespace(
        source=StreamSource.ARCHIVE_ORG,
        source_id=None,
        title="Salt Lake 2002 Curling",
        duration=1000,
    )
    sent, stall_failed, exc = asyncio.run(
        cs._stream_archive_with_stall_recovery(
            item,
            allow_direct_archive=True,
            tune_priority=True,
            archive_tune_seek_seconds=0.0,
            guide_aligned_tune=True,
            label="direct",
        )
    )
    assert sent is True
    assert stall_failed is False
    assert exc is None
    assert cs._last_item_eof_complete is True


def test_youtube_eof_stall_marks_complete_and_mid_stall_returns_false(monkeypatch) -> None:
    cs = _make_stream_stub("1987")
    monkeypatch.setattr("streamtv.cache.playback_mode.playback_mode", lambda: "direct")
    monkeypatch.setattr("streamtv.cache.playback_mode.tune_only_buffering", lambda: False)
    monkeypatch.setattr("streamtv.cache.playback_mode.direct_stream_first", lambda: True)

    clock = [0.0]
    target_elapsed = [190.0]

    async def fake_yt_stall(
        media_item,
        channel_number,
        *,
        allow_direct_archive=False,
        tune_priority=False,
        allow_youtube_cdn_fallback=False,
    ):
        clock[0] = target_elapsed[0]
        yield b"ts-yt"
        raise RuntimeError("FFmpeg stalled — no stdout for 45s after first chunk")

    cs.streamer = SimpleNamespace(_stream_single_item=fake_yt_stall)
    item = SimpleNamespace(
        source=StreamSource.YOUTUBE,
        source_id=None,
        title="1980s Pop Video",
        duration=200,
    )

    import time as _t
    monkeypatch.setattr(_t, "monotonic", lambda: clock[0])

    # Case 1: EOF stall (>=90%: 190/200)
    clock[0] = 0.0
    target_elapsed[0] = 190.0
    assert asyncio.run(cs._stream_item_to_clients(item)) is True
    assert cs._last_item_eof_complete is True

    # Case 2: Mid-item stall (50/200) -> returns False cleanly
    cs._last_item_eof_complete = False
    clock[0] = 0.0
    target_elapsed[0] = 50.0
    assert asyncio.run(cs._stream_item_to_clients(item)) is False
    assert cs._last_item_eof_complete is False
