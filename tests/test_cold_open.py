"""Cold FFmpeg start cap: held tuners bypass; cold opens queue and defer on lag."""

from __future__ import annotations

import asyncio
import time

import pytest

from streamtv.streaming import cold_open
from streamtv.streaming.loop_lag import loop_lag_monitor


@pytest.fixture(autouse=True)
def _reset_sem() -> None:
    cold_open.reset_cold_open_semaphore()
    loop_lag_monitor._last_pause_end = None
    yield
    cold_open.reset_cold_open_semaphore()
    loop_lag_monitor._last_pause_end = None


@pytest.mark.asyncio
async def test_cold_opens_serialize_to_slot_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMTV_COLD_OPEN_SLOTS", "1")
    cold_open.reset_cold_open_semaphore()
    order: list[str] = []

    async def _one(name: str) -> None:
        async with cold_open.open_ffmpeg_start_slot():
            order.append(f"in-{name}")
            await asyncio.sleep(0.05)
            order.append(f"out-{name}")

    await asyncio.gather(_one("a"), _one("b"))
    assert order.index("out-a") < order.index("in-b") or order.index("out-b") < order.index("in-a")


@pytest.mark.asyncio
async def test_priority_bypasses_semaphore(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMTV_COLD_OPEN_SLOTS", "1")
    cold_open.reset_cold_open_semaphore()
    sem = cold_open.cold_open_semaphore()
    await sem.acquire()
    started = asyncio.Event()

    async def _priority() -> None:
        token = cold_open.cold_open_priority.set(True)
        try:
            async with cold_open.open_ffmpeg_start_slot():
                started.set()
        finally:
            cold_open.cold_open_priority.reset(token)

    task = asyncio.create_task(_priority())
    await asyncio.wait_for(started.wait(), timeout=1.0)
    task.cancel()
    sem.release()


@pytest.mark.asyncio
async def test_cold_open_defers_while_loop_paused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMTV_COLD_OPEN_SLOTS", "2")
    cold_open.reset_cold_open_semaphore()
    loop_lag_monitor._last_pause_end = time.monotonic()
    entered = asyncio.Event()

    async def _clear_pause() -> None:
        await asyncio.sleep(0.35)
        loop_lag_monitor._last_pause_end = None

    async def _open() -> None:
        async with cold_open.open_ffmpeg_start_slot():
            entered.set()

    clearer = asyncio.create_task(_clear_pause())
    started = time.monotonic()
    await asyncio.wait_for(_open(), timeout=2.0)
    elapsed = time.monotonic() - started
    await clearer
    assert entered.is_set()
    assert elapsed >= 0.3
