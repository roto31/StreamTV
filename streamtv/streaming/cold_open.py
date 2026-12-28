"""Limit simultaneous cold FFmpeg starts so held tuners keep the event loop.

Sweep and other short tunes acquire a small semaphore and wait out a recent
event-loop pause. A channel that has held a client long enough bypasses the
cap (ContextVar set by ChannelStream).
"""

from __future__ import annotations

import asyncio
import contextvars
import os
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from streamtv.streaming.loop_lag import loop_lag_monitor

cold_open_priority: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "cold_open_priority",
    default=False,
)

_HELD_PRIORITY_SEC = 45.0
_LAG_DEFER_WINDOW_SEC = 8.0
_LAG_DEFER_MAX_SEC = 15.0
_semaphore: asyncio.Semaphore | None = None
_semaphore_limit: int | None = None


def held_client_priority_sec() -> float:
    return _HELD_PRIORITY_SEC


def cold_open_slot_limit() -> int:
    try:
        raw = int(os.environ.get("STREAMTV_COLD_OPEN_SLOTS", "3"))
    except ValueError:
        raw = 3
    return max(1, min(raw, 8))


def cold_open_semaphore() -> asyncio.Semaphore:
    global _semaphore, _semaphore_limit
    limit = cold_open_slot_limit()
    if _semaphore is None or _semaphore_limit != limit:
        _semaphore = asyncio.Semaphore(limit)
        _semaphore_limit = limit
    return _semaphore


def reset_cold_open_semaphore() -> None:
    """Test hook: drop the cached semaphore so a new limit applies."""
    global _semaphore, _semaphore_limit
    _semaphore = None
    _semaphore_limit = None


@asynccontextmanager
async def open_ffmpeg_start_slot() -> AsyncIterator[None]:
    """Acquire a cold-start slot unless this task is a long-held tuner."""
    if cold_open_priority.get():
        yield
        return
    waited = 0.0
    while (
        loop_lag_monitor.paused_within(time.monotonic(), _LAG_DEFER_WINDOW_SEC)
        and waited < _LAG_DEFER_MAX_SEC
    ):
        await asyncio.sleep(0.25)
        waited += 0.25
    sem = cold_open_semaphore()
    await sem.acquire()
    try:
        yield
    finally:
        sem.release()
