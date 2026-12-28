"""Event-loop pause detector.

A long synchronous call on the event loop (XMLTV generation, large DB scans) freezes
every stream's reads at once. Stall detectors that compare wall-clock gaps then see
"no bytes for N seconds" even though FFmpeg is healthy. This monitor records when the
loop itself was paused so those detectors can ignore trips caused by it.
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional

LOOP_TICK_SEC = 0.5
# A tick that arrives this much later than scheduled counts as a loop pause.
LOOP_PAUSE_THRESHOLD_SEC = 2.0


class LoopLagMonitor:
    def __init__(
        self,
        tick_sec: float = LOOP_TICK_SEC,
        pause_threshold_sec: float = LOOP_PAUSE_THRESHOLD_SEC,
    ) -> None:
        self._tick_sec = tick_sec
        self._pause_threshold_sec = pause_threshold_sec
        self._last_tick: Optional[float] = None
        self._last_pause_end: Optional[float] = None
        self._task: Optional[asyncio.Task[None]] = None

    def note_tick(self, now: float) -> None:
        """Record a heartbeat; mark a pause if it arrived much later than scheduled."""
        if self._last_tick is not None:
            lag = now - self._last_tick - self._tick_sec
            if lag >= self._pause_threshold_sec:
                self._last_pause_end = now
        self._last_tick = now

    def paused_within(self, now: float, window_sec: float) -> bool:
        """True if a loop pause ended within the last ``window_sec`` seconds."""
        if self._last_pause_end is None:
            return False
        return now - self._last_pause_end <= window_sec

    def ensure_started(self) -> None:
        """Start the heartbeat task on the running loop (idempotent)."""
        if self._task is not None and not self._task.done():
            return
        self._last_tick = time.monotonic()
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._tick_sec)
            self.note_tick(time.monotonic())


loop_lag_monitor = LoopLagMonitor()


def stall_rate_inputs(
    paused: bool,
    elapsed_sec: float,
    recent_bytes: Optional[int],
) -> tuple[float, Optional[int]]:
    """Rate-window inputs for the stall decision.

    After a loop pause the lifetime and recent-window averages are diluted by time the
    loop could not read, so skip the under-rate checks (elapsed 0, no recent bytes).
    """
    if paused:
        return 0.0, None
    return elapsed_sec, recent_bytes
