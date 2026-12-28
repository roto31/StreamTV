"""Idle-channel source auto-warm.

With ``tune_only_buffer`` + ``playback_mode=buffer``, continuous ChannelStreams
sleep on a 15s idle loop and never re-enter boundary prefetch. That leaves the
wall-clock on-air window cold until a Plex zap. This module periodically warms
cacheable on-air + lookahead items so first tunes hit local buffer/cache more
often without waiting for a live tuner.
"""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence

from streamtv.database.models import MediaItem, StreamSource

logger = logging.getLogger(__name__)

_CACHEABLE_WARM_SOURCES = (StreamSource.YOUTUBE, StreamSource.ARCHIVE_ORG)


def auto_warm_enabled() -> bool:
    """True when idle auto-warm can help at least one supported source path."""
    from streamtv.config import config
    from streamtv.cache.playback_mode import tune_only_buffering, youtube_full_cache_enabled

    if not bool(getattr(config.cache, "auto_warm_enabled", True)):
        return False
    return youtube_full_cache_enabled() or tune_only_buffering()


def auto_warm_interval_seconds() -> float:
    from streamtv.config import config

    raw = float(getattr(config.cache, "auto_warm_interval_seconds", 60.0) or 60.0)
    return max(15.0, raw)


def select_cacheable_warm_items(
    schedule_items: Sequence[Dict[str, Any]],
    start_index: int,
    count: int,
) -> List[MediaItem]:
    """Return cacheable MediaItems in ``[start_index, start_index + count)``."""
    if count <= 0 or not schedule_items:
        return []
    if start_index < 0 or start_index >= len(schedule_items):
        return []
    end = min(start_index + count, len(schedule_items))
    out: List[MediaItem] = []
    for item in schedule_items[start_index:end]:
        media = item.get("media_item") if isinstance(item, dict) else None
        if media is None:
            continue
        source = getattr(media, "source", None)
        if source not in _CACHEABLE_WARM_SOURCES:
            continue
        if not getattr(media, "source_id", None):
            continue
        out.append(media)
    return out


def select_youtube_warm_items(
    schedule_items: Sequence[Dict[str, Any]],
    start_index: int,
    count: int,
) -> List[MediaItem]:
    """Backward-compatible YouTube-only selector used by focused tests."""
    if count <= 0 or not schedule_items:
        return []
    if start_index < 0 or start_index >= len(schedule_items):
        return []
    end = min(start_index + count, len(schedule_items))
    out: List[MediaItem] = []
    for item in schedule_items[start_index:end]:
        media = item.get("media_item") if isinstance(item, dict) else None
        if media is None:
            continue
        if getattr(media, "source", None) != StreamSource.YOUTUBE:
            continue
        if not getattr(media, "source_id", None):
            continue
        out.append(media)
    return out


async def warm_idle_youtube_window(
    *,
    channel_number: str,
    schedule_items: Sequence[Dict[str, Any]],
    guide_index: int,
    download_queue: Any,
    last_warm_mono: float,
    now_mono: Optional[float] = None,
    prefetch_count: Optional[int] = None,
) -> float:
    """Warm the cacheable on-air window when due.

    YouTube items use the existing full-download queue. Archive.org items use a
    tune-only ring buffer so first tune can hand off to a local partial file.
    Returns the updated ``last_warm_mono`` (unchanged when skipped).
    """
    if download_queue is None or not auto_warm_enabled():
        return last_warm_mono

    now = time.monotonic() if now_mono is None else now_mono
    interval = auto_warm_interval_seconds()
    if last_warm_mono > 0 and (now - last_warm_mono) < interval:
        return last_warm_mono

    from streamtv.config import config
    from streamtv.cache.playback_mode import ring_buffer_max_bytes, source_downloads_enabled

    count = (
        prefetch_count
        if prefetch_count is not None
        else int(getattr(config.cache, "prefetch_count", 3) or 3)
    )
    count = max(1, count)
    items = select_cacheable_warm_items(schedule_items, guide_index, count)
    if not items:
        return now

    pin_ids = {
        str(getattr(m, "source_id", "") or "")
        for m in items
        if getattr(m, "source_id", None)
    }
    cache_manager = getattr(download_queue, "cache_manager", None)
    if cache_manager is not None and pin_ids:
        cache_manager.set_pin_group(f"warm_window:{channel_number}", pin_ids)

    ring_max_bytes = ring_buffer_max_bytes()

    def _is_ready(media: MediaItem) -> bool:
        if cache_manager is None:
            return False
        sid = getattr(media, "source_id", "")
        getter = getattr(cache_manager, "get_cached_path", None)
        if callable(getter) and isinstance(getter(sid), (str, Path)):
            return True
        if getattr(media, "source", None) == StreamSource.ARCHIVE_ORG:
            settled = getattr(download_queue, "ring_warm_settled", None)
            if callable(settled):
                # A .part past ring_max can still stop inside moov; only a
                # finished ring (playable or known-unplayable) is warm.
                return settled(sid) is True
            buf_getter = getattr(cache_manager, "get_buffer_path", None)
            if callable(buf_getter) and isinstance(buf_getter(sid, ring_max_bytes), (str, Path)):
                return True
        return False

    uncached = [m for m in items if not _is_ready(m)]
    if uncached and any(
        getattr(m, "source", None) == StreamSource.YOUTUBE for m in uncached
    ):
        from streamtv.youtube.request_budget import youtube_budget

        budget = youtube_budget()
        if not budget.background_available():
            logger.info(
                "Channel %s: auto-warm skipped YouTube items (request budget %s)",
                channel_number,
                budget.snapshot(),
            )
            uncached = [
                m for m in uncached if getattr(m, "source", None) != StreamSource.YOUTUBE
            ]
    if not uncached:
        return now

    from streamtv.cache.playback_mode import paced_save_enabled

    def _may_save(media: MediaItem) -> bool:
        if source_downloads_enabled(media.source):
            return True
        return paced_save_enabled() and getattr(media, "source", None) == StreamSource.YOUTUBE

    cache_manager_for_cap = getattr(download_queue, "cache_manager", None)
    if cache_manager_for_cap is not None and cache_manager_for_cap.over_cap():
        cache_manager_for_cap.evict_unpinned_ready()

    for media in uncached:
        if _may_save(media):
            await download_queue.enqueue(media)

    head = uncached[0]
    action = "none"
    if _may_save(head):
        await download_queue.ensure_download_started(head, boundary_prime=True)
        await download_queue.prioritize(head)
        action = "download"
        # Current and next only: start the following uncached item if the head is already going.
        if len(uncached) > 1 and _may_save(uncached[1]):
            await download_queue.ensure_download_started(uncached[1], boundary_prime=True)
    elif getattr(head, "source", None) == StreamSource.ARCHIVE_ORG:
        await download_queue.ensure_ring_buffer(head, ring_max_bytes)
        action = "ring_buffer"

    logger.info(
        "Channel %s: auto-warm source window idx=%s count=%s uncached=%s head=%s pinned=%s source=%s action=%s",
        channel_number,
        guide_index,
        len(items),
        len(uncached),
        getattr(head, "source_id", "?"),
        len(pin_ids),
        getattr(getattr(head, "source", None), "value", getattr(head, "source", "?")),
        action,
    )
    return now
