"""TunarrRAM / cache-volume download gates (Issue 48).

`cache.max_size_gb` is a manifest cap, not `df`. Concurrent yt-dlp can fill a 2 Gi
RAM disk inside the healer interval. Pause new prefetch before the 55% heal,
and cap youtube_full_cache concurrency to 1.

On-air `download_now` is not gated here (caller still needs the current item).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Union

# Pause *before* healer STREAMTV_TUNARRAM_MAX_USED_PCT=55 / MIN_FREE_MB=300.
DEFAULT_PAUSE_USED_PCT = 50.0
DEFAULT_PAUSE_MIN_FREE_MB = 400.0
# Large SSD cache volumes (>> 2 GiB RAM disk) only pause near full or <10 GiB free.
SSD_LARGE_FREE_BYTES = 10 * 1024 * 1024 * 1024
SSD_PAUSE_USED_PCT = 92.0
# Prefetch pauses at SSD_PAUSE_USED_PCT. On-air / boundary-prime may continue
# on a large SSD while free space stays >= SSD_LARGE_FREE_BYTES.
SSD_PRIORITY_PAUSE_USED_PCT = 97.0

PathLike = Union[str, Path]


def should_pause_new_downloads(
    used_pct: float,
    free_bytes: int,
    *,
    max_used_pct: float = DEFAULT_PAUSE_USED_PCT,
    min_free_mb: float = DEFAULT_PAUSE_MIN_FREE_MB,
) -> bool:
    """True when a new prefetch download would race the cache volume."""
    free_int = int(free_bytes)
    if free_int >= SSD_LARGE_FREE_BYTES:
        return used_pct >= SSD_PAUSE_USED_PCT
    if used_pct >= max_used_pct:
        return True
    return free_int < int(min_free_mb * 1024 * 1024)


def should_pause_priority_downloads(
    used_pct: float,
    free_bytes: int,
    *,
    max_used_pct: float = DEFAULT_PAUSE_USED_PCT,
    min_free_mb: float = DEFAULT_PAUSE_MIN_FREE_MB,
) -> bool:
    """True when on-air or boundary-prime downloads must stop.

    Large SSDs keep a 10 GiB floor so first-click heads can still download
    after prefetch has paused at 92% used.
    """
    free_int = int(free_bytes)
    if free_int >= SSD_LARGE_FREE_BYTES:
        return used_pct >= SSD_PRIORITY_PAUSE_USED_PCT
    return should_pause_new_downloads(
        used_pct,
        free_bytes,
        max_used_pct=max_used_pct,
        min_free_mb=min_free_mb,
    )


def effective_download_concurrency(
    configured_max: int,
    *,
    youtube_full_cache: bool,
    large_ssd: bool = False,
) -> int:
    """Cap youtube_full_cache: 1 on a small RAM disk, 2 on a large SSD."""
    configured = max(0, int(configured_max))
    if youtube_full_cache:
        if configured == 0:
            return 0
        cap = 2 if large_ssd else 1
        return min(configured, cap)
    return configured


def download_dispatch_limit(
    *,
    configured_max: int,
    youtube_full_cache: bool,
    used_pct: float,
    free_bytes: int,
) -> int:
    if should_pause_new_downloads(used_pct, free_bytes):
        return 0
    return effective_download_concurrency(
        configured_max,
        youtube_full_cache=youtube_full_cache,
        large_ssd=int(free_bytes) >= SSD_LARGE_FREE_BYTES,
    )


def priority_download_dispatch_limit(
    *,
    configured_max: int,
    youtube_full_cache: bool,
    used_pct: float,
    free_bytes: int,
) -> int:
    if should_pause_priority_downloads(used_pct, free_bytes):
        return 0
    return effective_download_concurrency(
        configured_max,
        youtube_full_cache=youtube_full_cache,
        large_ssd=int(free_bytes) >= SSD_LARGE_FREE_BYTES,
    )


def can_start_download(
    *,
    in_flight_count: int,
    configured_max: int,
    youtube_full_cache: bool,
    used_pct: float,
    free_bytes: int,
) -> bool:
    limit = download_dispatch_limit(
        configured_max=configured_max,
        youtube_full_cache=youtube_full_cache,
        used_pct=used_pct,
        free_bytes=free_bytes,
    )
    return limit > 0 and int(in_flight_count) < limit


def cache_volume_pressure(cache_directory: PathLike) -> tuple[float, int]:
    """Return (used_pct, free_bytes). Missing/unreadable → no pressure."""
    path = Path(cache_directory)
    probe = path if path.exists() else path.parent
    try:
        st = os.statvfs(probe)
    except OSError:
        return 0.0, 10**18
    total = int(st.f_blocks * st.f_frsize)
    free = int(st.f_bavail * st.f_frsize)
    if total <= 0:
        return 0.0, free
    used_pct = 100.0 * (total - free) / total
    return used_pct, free
