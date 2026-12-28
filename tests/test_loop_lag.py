"""Loop-pause detector used to ignore stall trips caused by a frozen event loop."""

from __future__ import annotations

import asyncio
import time

import pytest

from streamtv.streaming.loop_lag import LoopLagMonitor, stall_rate_inputs
from streamtv.streaming.mpegts_streamer import (
    ARCHIVE_RECENT_WINDOW_SEC,
    midstream_stall_decision,
)


def test_regular_ticks_are_not_a_pause() -> None:
    mon = LoopLagMonitor(tick_sec=0.5, pause_threshold_sec=2.0)
    for i in range(10):
        mon.note_tick(100.0 + i * 0.5)
    assert mon.paused_within(105.0, 20.0) is False


def test_late_tick_marks_pause_within_window() -> None:
    mon = LoopLagMonitor(tick_sec=0.5, pause_threshold_sec=2.0)
    mon.note_tick(100.0)
    mon.note_tick(136.5)  # 36 s loop freeze
    assert mon.paused_within(137.0, 20.0) is True
    assert mon.paused_within(160.0, 20.0) is False


def test_small_jitter_below_threshold_ignored() -> None:
    mon = LoopLagMonitor(tick_sec=0.5, pause_threshold_sec=2.0)
    mon.note_tick(100.0)
    mon.note_tick(101.9)  # lag 1.4 s
    assert mon.paused_within(102.0, 20.0) is False


@pytest.mark.asyncio
async def test_ensure_started_is_idempotent_and_detects_blocking() -> None:
    mon = LoopLagMonitor(tick_sec=0.05, pause_threshold_sec=0.2)
    mon.ensure_started()
    first = mon._task
    mon.ensure_started()
    assert mon._task is first
    await asyncio.sleep(0.1)
    time.sleep(0.5)  # block the loop
    await asyncio.sleep(0.1)
    assert mon.paused_within(time.monotonic(), 5.0) is True
    assert first is not None
    first.cancel()


def test_stall_rate_inputs_passthrough_when_not_paused() -> None:
    assert stall_rate_inputs(False, 60.0, 100) == (60.0, 100)


def test_loop_pause_no_longer_trips_under_rate_abort() -> None:
    # 36 s freeze: one 8 KiB chunk in the last 20 s -> 410 B/s, far under the floor.
    args = {
        "overlay_active": False,
        "silence_sec": 0.0,
        "stall_limit_sec": 90.0,
        "bytes_yielded": 5_000_000,
        "first_silence_event": False,
    }
    assert (
        midstream_stall_decision(
            **args,
            elapsed_sec=300.0,
            recent_bytes=8192,
            recent_window_sec=ARCHIVE_RECENT_WINDOW_SEC,
        )
        == "abort"
    )
    elapsed, recent = stall_rate_inputs(True, 300.0, 8192)
    assert (
        midstream_stall_decision(
            **args,
            elapsed_sec=elapsed,
            recent_bytes=recent,
            recent_window_sec=ARCHIVE_RECENT_WINDOW_SEC,
        )
        == "continue"
    )


def test_real_hang_still_aborts_after_pause_window() -> None:
    elapsed, recent = stall_rate_inputs(False, 300.0, 0)
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=5_000_000,
            first_silence_event=False,
            elapsed_sec=elapsed,
            recent_bytes=recent,
            recent_window_sec=ARCHIVE_RECENT_WINDOW_SEC,
        )
        == "abort"
    )
