"""Per-channel record of recent stream-resolution failures.

``channel_manager`` / ``mpegts_streamer`` note a failure when an item cannot be
resolved or streamed and clear it once an item streams. ``tuners.video_hold``
reads it to show an "unavailable" slate instead of the black hold. A single
failure is ignored: the playout loop retries, and a one-off miss should not
flash the slate.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

# Consecutive failures before the slate is shown (first miss is retried).
SLATE_MIN_CONSECUTIVE_FAILURES = 2
# A failure older than this no longer counts (channel moved on / idle).
FAILURE_TTL_SECONDS = 120.0


@dataclass
class _Failure:
    count: int
    last_mono: float
    title: Optional[str]


_failures: dict[str, _Failure] = {}
_lock = threading.Lock()


def note_resolve_failure(channel_number: object, title: Optional[str] = None) -> None:
    key = str(channel_number)
    now = time.monotonic()
    with _lock:
        prev = _failures.get(key)
        count = prev.count + 1 if prev and now - prev.last_mono <= FAILURE_TTL_SECONDS else 1
        _failures[key] = _Failure(count=count, last_mono=now, title=title)


def clear_resolve_failure(channel_number: object) -> None:
    with _lock:
        _failures.pop(str(channel_number), None)


def has_recent_resolve_failure(
    channel_number: object,
    *,
    min_failures: int = SLATE_MIN_CONSECUTIVE_FAILURES,
    ttl_seconds: float = FAILURE_TTL_SECONDS,
) -> bool:
    with _lock:
        failure = _failures.get(str(channel_number))
    if failure is None:
        return False
    return failure.count >= min_failures and time.monotonic() - failure.last_mono <= ttl_seconds
