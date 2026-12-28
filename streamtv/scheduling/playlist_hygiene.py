"""Playlist / schedule hygiene for short-spot thrash (blender channels).

Pure helpers — unit-tested without the streaming stack. Call from playlist
materialization / repair tooling and optionally from playout item gates.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence


def short_spot_sec() -> float:
    try:
        return max(5.0, float(os.environ.get("STREAMTV_SHORT_SPOT_SEC", "60")))
    except ValueError:
        return 60.0


def max_source_flips_per_10m() -> int:
    try:
        return max(1, int(os.environ.get("STREAMTV_MAX_SOURCE_FLIPS_PER_10M", "6")))
    except ValueError:
        return 6


def blender_short_pct_threshold() -> float:
    try:
        return float(os.environ.get("STREAMTV_BLENDER_SHORT_PCT", "40"))
    except ValueError:
        return 40.0


@dataclass(frozen=True)
class HygieneItem:
    source_id: str
    source: str  # e.g. ARCHIVE_ORG / YOUTUBE
    duration: float
    cached: bool = False


def is_short_spot(duration: float, threshold_sec: Optional[float] = None) -> bool:
    limit = short_spot_sec() if threshold_sec is None else threshold_sec
    return duration > 0 and duration < limit


def short_spot_stats(items: Sequence[HygieneItem]) -> dict[str, float | int]:
    durs = [i.duration for i in items if i.duration and i.duration > 0]
    shorts = [d for d in durs if is_short_spot(d)]
    n = len(durs)
    return {
        "n": n,
        "short_lt_threshold": len(shorts),
        "short_pct": (100.0 * len(shorts) / n) if n else 0.0,
    }


def is_blender_channel(items: Sequence[HygieneItem]) -> bool:
    stats = short_spot_stats(items)
    return float(stats["short_pct"]) > blender_short_pct_threshold()


def filter_uncached_shorts(
    items: Sequence[HygieneItem],
    *,
    threshold_sec: Optional[float] = None,
) -> list[HygieneItem]:
    """Drop short spots that are not already local/cached (R1)."""
    out: list[HygieneItem] = []
    for item in items:
        if is_short_spot(item.duration, threshold_sec) and not item.cached:
            continue
        out.append(item)
    return out


def _norm_source(source: str) -> str:
    return (source or "").strip().upper()


def count_source_flips(sources: Iterable[str]) -> int:
    flips = 0
    prev: Optional[str] = None
    for raw in sources:
        src = _norm_source(raw)
        if not src:
            continue
        if prev is not None and src != prev:
            flips += 1
        prev = src
    return flips


def cap_source_flips(
    items: Sequence[HygieneItem],
    *,
    window_sec: float = 600.0,
    max_flips: Optional[int] = None,
) -> list[HygieneItem]:
    """Prefer same-source continuity when hop rate would exceed the cap (R2).

    Walks the list in order. When accepting the next item would exceed
    ``max_flips`` inside the trailing ``window_sec`` of *accepted* airtime,
    skip cross-source items until a same-source (or empty) candidate appears.
    """
    limit = max_source_flips_per_10m() if max_flips is None else max_flips
    accepted: list[HygieneItem] = []
    # (end_airtime_sec, source)
    flip_events: list[tuple[float, str]] = []
    air = 0.0
    last_src: Optional[str] = None

    for item in items:
        src = _norm_source(item.source)
        dur = max(float(item.duration or 0), 0.0)
        would_flip = last_src is not None and src and src != last_src
        if would_flip:
            # Flips in trailing window of accepted airtime.
            window_start = air - window_sec
            recent = sum(1 for t, _ in flip_events if t > window_start)
            if recent >= limit:
                # Skip this cross-source hop; try later items.
                continue
        accepted.append(item)
        air += dur
        if would_flip:
            flip_events.append((air, src))
        if src:
            last_src = src
    return accepted


def short_run_prime_count(
    upcoming: Sequence[HygieneItem],
    *,
    max_items: int = 4,
    threshold_sec: Optional[float] = None,
) -> int:
    """How many leading short spots should be primed before air (count assist)."""
    n = 0
    for item in upcoming[:max_items]:
        if not is_short_spot(item.duration, threshold_sec):
            break
        n += 1
    return n
