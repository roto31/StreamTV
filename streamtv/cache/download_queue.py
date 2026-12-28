"""Async download queue: drives CacheManager + source-specific downloaders.

The DownloadQueue is the single orchestrator for all downloads.
It:
  1. Polls the database for QUEUED items.
  2. Dispatches to the correct downloader (ArchiveOrgDownloader or YouTubeDownloader).
  3. Updates CacheManager on success/failure.
  4. Enforces per-source concurrency limits.
"""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy.orm import Session

from ..config import config
from ..database.models import CachedMedia, CacheStatus, MediaItem, StreamSource
from ..utils.clock import utc_now_naive
from ..utils.mp4_layout import read_media_start_offset, read_mp4_head_layout
from .cache_manager import CacheManager
from .archive_org_downloader import ArchiveOrgDownloader
from .archive_org_http_downloader import ArchiveOrgHttpDownloader
from .youtube_downloader import YouTubeDownloader
from .volume_guard import (
    cache_volume_pressure,
    can_start_download,
    download_dispatch_limit,
    priority_download_dispatch_limit,
)

logger = logging.getLogger(__name__)


def _archive_source_url(media_item: MediaItem) -> str:
    """Byte-source URL for an Archive item: the verified derivative when one is
    pinned (STREAMTV_ARCHIVE_DERIVATIVE), else the canonical url. Identity when off."""
    if media_item.source != StreamSource.ARCHIVE_ORG:
        return media_item.url
    from ..utils import archive_derivative

    return archive_derivative.resolve(media_item.url, getattr(media_item, "source_id", None))

# Boundary-prime downloads may exceed the prefetch cap by this many slots so the
# next items on a tuned channel start early without being gated on-air.
BOUNDARY_PRIME_EXTRA_SLOTS = 2


@dataclass(frozen=True)
class RingHead:
    """Finished Archive ring partial FFmpeg can open locally, then continue from origin."""

    path: Path
    origin_url: str
    size: int


class DownloadQueue:
    """Background worker that drains the QUEUED items from the cache manifest."""

    def __init__(
        self,
        cache_manager: CacheManager,
        db_session_factory: Callable[[], Session],
    ):
        self.cache_manager = cache_manager
        self.db_session_factory = db_session_factory
        from ..streaming.stream_manager import StreamManager

        stream_manager = StreamManager()
        if stream_manager.archive_org_adapter:
            self._archive_dl = ArchiveOrgHttpDownloader(
                cache_manager.cache_dir,
                stream_manager.archive_org_adapter,
            )
            logger.info("Archive.org cache: using authenticated HTTP downloader")
            self._archive_cli_fallback = None
        else:
            self._archive_dl = None
            self._archive_cli_fallback = ArchiveOrgDownloader(cache_manager.cache_dir)
            if self._archive_cli_fallback._ia_path:
                logger.info("Archive.org cache: using ia CLI fallback downloader")
            else:
                logger.error(
                    "Archive.org cache: no HTTP adapter and ia CLI not found. "
                    "Restricted-item downloads will fail until internetarchive "
                    "is installed or ArchiveOrgAdapter is enabled. "
                    "Install: pip install internetarchive"
                )
                self._archive_cli_fallback = None
        self._youtube_dl = YouTubeDownloader(cache_manager.cache_dir)
        self._running = False
        self._task: asyncio.Task | None = None
        self._poll_interval = config.cache.queue_poll_interval_seconds
        self._in_flight: set[str] = set()
        # source_ids of items a live channel is waiting on; prefetch yields to them.
        self._on_air: set[str] = set()
        self._ring_pending: set[str] = set()
        self._ring_heads: dict[str, RingHead] = {}
        self._ring_unplayable: set[str] = set()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the background polling loop."""
        if self._running:
            return
        from streamtv.cache.playback_mode import (
            background_downloads_enabled,
            youtube_full_cache_enabled,
        )

        if not background_downloads_enabled() and not youtube_full_cache_enabled():
            cleared = self.cache_manager.suspend_queued_downloads()
            if cleared:
                logger.info(
                    f"DownloadQueue: suspended {cleared} stale QUEUED item(s) "
                    f"(playback_mode={config.cache.playback_mode})"
                )
        elif youtube_full_cache_enabled():
            logger.info(
                "DownloadQueue: youtube_full_cache enabled — YouTube VOD downloads to RAM/disk"
            )
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("DownloadQueue started.")

    async def stop(self) -> None:
        """Stop the background polling loop gracefully."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        logger.info("DownloadQueue stopped.")

    # ------------------------------------------------------------------
    # On-demand enqueue (called from CacheFirstStreamManager on cache miss)
    # ------------------------------------------------------------------

    async def enqueue(self, media_item: MediaItem) -> None:
        """Queue a media item for background download (idempotent)."""
        from streamtv.cache.playback_mode import (
            paced_save_enabled,
            source_downloads_enabled,
            youtube_full_cache_enabled,
        )

        paced_youtube = paced_save_enabled() and media_item.source == StreamSource.YOUTUBE
        if not source_downloads_enabled(media_item.source) and not paced_youtube:
            return
        self.cache_manager.queue_for_download(media_item)
        # Boundary/idle prefetch re-enqueue renews accessed_at so READY
        # window items stay inside the LRU grace period.
        if (
            media_item.source == StreamSource.YOUTUBE
            and youtube_full_cache_enabled()
            and media_item.source_id
        ):
            self.cache_manager.get_cached_path(media_item.source_id)

    async def download_now(self, media_item: MediaItem) -> Optional[Path]:
        """Download a single item immediately (used for cache-first Archive.org playback)."""
        if media_item.source not in (StreamSource.ARCHIVE_ORG, StreamSource.YOUTUBE):
            return None
        await self.enqueue(media_item)
        await self._download_one(media_item.source_id, media_item)
        return self.cache_manager.get_cached_path(media_item.source_id)

    async def ensure_ring_buffer(self, media_item: MediaItem, max_bytes: int) -> None:
        """Start a capped partial download for tune-time streaming buffer."""
        if media_item.source not in (StreamSource.ARCHIVE_ORG, StreamSource.YOUTUBE):
            return
        # YouTube has no ring-buffer downloader; live tunes use CDN-first yt-dlp only.
        if media_item.source == StreamSource.YOUTUBE:
            return
        source_id = media_item.source_id
        if source_id in self._in_flight:
            return
        self._in_flight.add(source_id)
        self._ring_pending.add(source_id)

        async def _run() -> None:
            try:
                await self._download_ring_buffer_one(source_id, media_item, max_bytes)
            finally:
                self._in_flight.discard(source_id)
                self._ring_pending.discard(source_id)

        asyncio.create_task(_run())

    def ring_head_pending(self, source_id: str) -> bool:
        """True while a ring-buffer (warm head) download for ``source_id`` runs."""
        return source_id in self._ring_pending

    def ring_head(self, source_id: str) -> Optional[RingHead]:
        """Finished, locally playable ring head for ``source_id`` (None if gone)."""
        head = self._ring_heads.get(source_id)
        if head is None:
            return None
        try:
            size = head.path.stat().st_size
        except OSError:
            size = 0
        if size < head.size:
            self._ring_heads.pop(source_id, None)
            return None
        return head

    def ring_warm_settled(self, source_id: str) -> bool:
        """Ring finished: either a playable head or known not to open locally."""
        return source_id in self._ring_unplayable or self.ring_head(source_id) is not None

    def ring_head_for_path(self, path: Path) -> Optional[RingHead]:
        """Ring head whose .part file is ``path`` (cache file route lookup)."""
        target = path.resolve()
        for source_id, head in list(self._ring_heads.items()):
            if head.path.resolve() == target:
                return self.ring_head(source_id)
        return None

    def _record_ring_head(self, source_id: str, media_item: MediaItem, part_path: Path) -> None:
        """Register ``part_path`` only when its bytes can open without the origin."""
        self._ring_heads.pop(source_id, None)
        layout = read_mp4_head_layout(part_path)
        size = part_path.stat().st_size
        if layout is None or layout.faststart is False:
            logger.info(
                "Ring head not locally playable (moov at tail or unknown): %s", source_id
            )
            self._ring_unplayable.add(source_id)
            return
        if layout.faststart and size < layout.moov_end:
            logger.info(
                "Ring head stops inside moov (%d < %d bytes): %s",
                size,
                layout.moov_end,
                source_id,
            )
            self._ring_unplayable.add(source_id)
            return
        media_start = read_media_start_offset(part_path, layout)
        if media_start is not None and media_start >= size:
            logger.info(
                "Ring head ends before first A/V sample (%d >= %d bytes; "
                "audio/video not interleaved): %s",
                media_start,
                size,
                source_id,
            )
            self._ring_unplayable.add(source_id)
            return
        self._ring_unplayable.discard(source_id)
        self._ring_heads[source_id] = RingHead(
            path=part_path, origin_url=_archive_source_url(media_item), size=size
        )

    async def _download_ring_buffer_one(
        self, source_id: str, media_item: MediaItem, max_bytes: int
    ) -> None:
        """Pull only ``max_bytes`` into a .part file; never marks READY."""
        from streamtv.cache.playback_mode import tune_only_buffering

        if not tune_only_buffering():
            return

        logger.info(
            f"Ring buffer dispatch: {source_id} "
            f"(cap {max_bytes / 1024 / 1024:.1f} MB)"
        )
        dest_path = self._dest_path(media_item)
        self.cache_manager.register_download_start(
            media_item, dest_path, ring_buffer=True
        )
        self.cache_manager.evict_lru_to_fit(max_bytes)

        part_path: Optional[Path] = None
        try:
            if media_item.source == StreamSource.ARCHIVE_ORG:
                downloader = self._archive_dl
                if downloader:
                    part_path = await downloader.download_ring_buffer(
                        _archive_source_url(media_item),
                        max_bytes,
                        config.cache.download_strategy.format_preference,
                    )
        except Exception as exc:
            logger.warning(f"Ring buffer failed for {source_id}: {exc}")

        if not part_path or not part_path.exists():
            self._ring_heads.pop(source_id, None)
            self.cache_manager.release_ring_buffer(source_id)
            return
        self._record_ring_head(source_id, media_item, part_path)

    def discard_ring(self, source_id: str) -> None:
        """Forget and delete a ring head (derivative fallback): next play re-buffers."""
        self._ring_heads.pop(source_id, None)
        self._ring_unplayable.discard(source_id)
        self.cache_manager.release_ring_buffer(source_id)

    def mark_on_air(self, source_id: str) -> None:
        self._on_air.add(source_id)

    def clear_on_air(self, source_id: str) -> None:
        self._on_air.discard(source_id)

    def _on_air_can_start(self) -> bool:
        """On-air gate: ignores prefetch concurrency, still honors volume pressure."""
        from streamtv.cache.playback_mode import youtube_full_cache_enabled

        used_pct, free_bytes = cache_volume_pressure(config.cache.cache_directory)
        limit = priority_download_dispatch_limit(
            configured_max=config.cache.download_strategy.max_concurrent_downloads,
            youtube_full_cache=youtube_full_cache_enabled(),
            used_pct=used_pct,
            free_bytes=free_bytes,
        )
        return limit > 0

    def _boundary_prime_can_start(self) -> bool:
        """Boundary-prime gate: honors volume pressure, ignores on-air starvation.

        Allows a small overshoot of the prefetch cap and never marks the item
        on-air, so it does not stall other channels' prefetch.
        """
        from streamtv.cache.playback_mode import youtube_full_cache_enabled

        used_pct, free_bytes = cache_volume_pressure(config.cache.cache_directory)
        limit = priority_download_dispatch_limit(
            configured_max=config.cache.download_strategy.max_concurrent_downloads,
            youtube_full_cache=youtube_full_cache_enabled(),
            used_pct=used_pct,
            free_bytes=free_bytes,
        )
        return limit > 0 and len(self._in_flight) < limit + BOUNDARY_PRIME_EXTRA_SLOTS

    def _prefetch_can_start(self) -> bool:
        from streamtv.cache.playback_mode import youtube_full_cache_enabled

        # On-air downloads get the bandwidth: do not start new prefetch meanwhile.
        if self._on_air:
            return False
        used_pct, free_bytes = cache_volume_pressure(config.cache.cache_directory)
        return can_start_download(
            in_flight_count=len(self._in_flight),
            configured_max=config.cache.download_strategy.max_concurrent_downloads,
            youtube_full_cache=youtube_full_cache_enabled(),
            used_pct=used_pct,
            free_bytes=free_bytes,
        )

    def _prefetch_slot_count(self) -> int:
        from streamtv.cache.playback_mode import youtube_full_cache_enabled

        if self._on_air:
            return 0
        used_pct, free_bytes = cache_volume_pressure(config.cache.cache_directory)
        limit = download_dispatch_limit(
            configured_max=config.cache.download_strategy.max_concurrent_downloads,
            youtube_full_cache=youtube_full_cache_enabled(),
            used_pct=used_pct,
            free_bytes=free_bytes,
        )
        return max(0, limit - len(self._in_flight))

    def _priority_slot_count(self) -> int:
        from streamtv.cache.playback_mode import youtube_full_cache_enabled

        used_pct, free_bytes = cache_volume_pressure(config.cache.cache_directory)
        limit = priority_download_dispatch_limit(
            configured_max=config.cache.download_strategy.max_concurrent_downloads,
            youtube_full_cache=youtube_full_cache_enabled(),
            used_pct=used_pct,
            free_bytes=free_bytes,
        )
        if limit <= 0:
            return 0
        return max(0, limit + BOUNDARY_PRIME_EXTRA_SLOTS - len(self._in_flight))

    async def ensure_download_started(
        self,
        media_item: MediaItem,
        *,
        on_air: bool = False,
        boundary_prime: bool = False,
    ) -> None:
        """Queue and kick off a background download without blocking the caller.

        ``on_air`` marks the item a live channel is waiting on: it skips the
        prefetch concurrency gate and makes prefetch yield until it finishes. ``boundary_prime`` marks an upcoming
        item on a tuned channel: it may exceed the prefetch cap slightly and is
        not gated by on-air downloads, but it never blocks other prefetch.
        """
        from streamtv.cache.playback_mode import paced_save_enabled, source_downloads_enabled

        paced_youtube = paced_save_enabled() and media_item.source == StreamSource.YOUTUBE
        if not source_downloads_enabled(media_item.source) and not paced_youtube:
            return
        source_id = media_item.source_id
        if isinstance(self.cache_manager.get_cached_path(source_id), (str, Path)):
            return
        await self.enqueue(media_item)
        if source_id in self._in_flight:
            return
        if on_air:
            can_start = self._on_air_can_start()
        elif boundary_prime:
            can_start = self._boundary_prime_can_start()
        else:
            can_start = self._prefetch_can_start()
        if not can_start:
            logger.info(
                "DownloadQueue: defer prefetch %s (volume or concurrency)",
                source_id,
            )
            return
        if self.cache_manager.over_cap():
            self.cache_manager.evict_unpinned_ready()
        if self.cache_manager.over_cap():
            logger.info(
                "DownloadQueue: defer save %s (cache at %.1f GB cap)",
                source_id,
                config.cache.max_size_gb,
            )
            return
        self._in_flight.add(source_id)
        if on_air:
            self.mark_on_air(source_id)

        async def _run() -> None:
            try:
                await self._download_one(source_id, media_item)
            finally:
                self._in_flight.discard(source_id)
                self.clear_on_air(source_id)

        asyncio.create_task(_run())

    async def prioritize(self, media_item: MediaItem) -> None:
        """Move a queued item to the front of the download batch."""
        from datetime import timedelta

        await self.enqueue(media_item)
        db = self.db_session_factory()
        try:
            row = (
                db.query(CachedMedia)
                .filter(CachedMedia.source_id == media_item.source_id)
                .first()
            )
            if row and row.status == CacheStatus.QUEUED:
                row.created_at = utc_now_naive() - timedelta(days=3650)
                db.commit()
        finally:
            db.close()
        await self.ensure_download_started(media_item, boundary_prime=True)

    # ------------------------------------------------------------------
    # Internal loop
    # ------------------------------------------------------------------

    async def _poll_loop(self) -> None:
        """Continuously check for QUEUED items and dispatch downloads."""
        logger.info(
            f"DownloadQueue polling every {self._poll_interval}s"
        )
        while self._running:
            try:
                await self._process_next_batch()
            except Exception as exc:
                logger.error(f"DownloadQueue poll error: {exc}", exc_info=True)
            await asyncio.sleep(self._poll_interval)

    async def _process_next_batch(self) -> None:
        """Fetch QUEUED items and download them sequentially (or concurrently)."""
        from streamtv.cache.playback_mode import (
            background_downloads_enabled,
            youtube_full_cache_enabled,
        )

        yt_only = youtube_full_cache_enabled() and not background_downloads_enabled()
        if not background_downloads_enabled() and not youtube_full_cache_enabled():
            return
        slots = self._prefetch_slot_count()
        priority_only = False
        if slots <= 0:
            slots = self._priority_slot_count()
            priority_only = slots > 0
        if slots <= 0:
            return
        pinned: set[str] = set()
        getter = getattr(self.cache_manager, "pinned_source_ids", None)
        if callable(getter):
            pinned = set(getter() or [])
        if priority_only and not pinned:
            return
        db = self.db_session_factory()
        try:
            queued_q = (
                db.query(CachedMedia)
                .filter(CachedMedia.status == CacheStatus.QUEUED)
                .filter(
                    (CachedMedia.error_message.is_(None))
                    | (CachedMedia.error_message != "ring_buffer")
                )
            )
            if priority_only:
                queued_q = queued_q.filter(CachedMedia.source_id.in_(list(pinned)))
            queued = (
                queued_q.order_by(CachedMedia.created_at.asc())
                .limit(max(slots * 8, 32))
                .all()
            )
            if not queued:
                return

            # Fetch related MediaItems while session is open
            items: list[tuple[str, MediaItem | None]] = []
            for row in queued:
                media_item = (
                    db.query(MediaItem)
                    .filter(MediaItem.id == row.media_item_id)
                    .first()
                )
                if yt_only and (
                    media_item is None
                    or media_item.source != StreamSource.YOUTUBE
                ):
                    continue
                items.append((row.source_id, media_item))
        finally:
            db.close()

        if priority_only:
            items = [pair for pair in items if pair[0] in pinned]
        items.sort(key=lambda pair: (0 if pair[0] in pinned else 1))
        items = items[:slots]

        # Dispatch downloads (concurrently up to volume/concurrency slots)
        tasks = []
        for source_id, media_item in items:
            if media_item is None or source_id in self._in_flight:
                continue
            if priority_only:
                if not self._boundary_prime_can_start():
                    break
            elif not self._prefetch_can_start():
                break
            self._in_flight.add(source_id)
            tasks.append(self._download_one_tracked(source_id, media_item))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _download_one_tracked(
        self, source_id: str, media_item: MediaItem
    ) -> None:
        try:
            await self._download_one(source_id, media_item)
        finally:
            self._in_flight.discard(source_id)

    async def _download_one(
        self, source_id: str, media_item: MediaItem
    ) -> None:
        """Download a single media item, update the manifest, evict if needed."""
        logger.info(
            f"DownloadQueue dispatching: {source_id} "
            f"(source={media_item.source.value})"
        )

        # Mark as DOWNLOADING in manifest
        dest_path = self._dest_path(media_item)
        self.cache_manager.register_download_start(media_item, dest_path)

        # Evict LRU if needed (estimate 500 MB per item as safety margin)
        self.cache_manager.evict_lru_to_fit(500 * 1024 * 1024)

        result: Path | None = None
        error: str | None = None
        failure_class: str | None = None
        retry_after = None

        try:
            if media_item.source == StreamSource.ARCHIVE_ORG:
                downloader = self._archive_dl or self._archive_cli_fallback
                if downloader is None:
                    error = (
                        "No Archive.org downloader available "
                        "(HTTP adapter disabled and ia CLI missing)"
                    )
                    from streamtv.utils.download_errors import classify_download_error

                    classified = classify_download_error(error, source="archive_org")
                    failure_class = classified.failure_class
                    retry_after = classified.retry_after
                    logger.error(error)
                else:
                    result = await downloader.download_item(
                        _archive_source_url(media_item),
                        config.cache.download_strategy.format_preference,
                    )
            elif media_item.source == StreamSource.YOUTUBE:
                result = await self._youtube_dl.download_video(
                    media_item.url,
                    config.cache.download_strategy.format_preference,
                    on_air=source_id in self._on_air,
                )
            else:
                error = f"Unsupported source for caching: {media_item.source}"
                logger.warning(error)
                from streamtv.utils.download_errors import classify_download_error

                classified = classify_download_error(error)
                failure_class = classified.failure_class
                retry_after = classified.retry_after

        except Exception as exc:
            from streamtv.utils.download_errors import (
                DownloadFailure,
                classify_download_error,
            )

            if isinstance(exc, DownloadFailure):
                error = exc.classified.message
                failure_class = exc.classified.failure_class
                retry_after = exc.classified.retry_after
            else:
                classified = classify_download_error(
                    str(exc),
                    source=(
                        media_item.source.value
                        if hasattr(media_item.source, "value")
                        else None
                    ),
                )
                error = classified.message
                failure_class = classified.failure_class
                retry_after = classified.retry_after
            logger.error(
                f"Download failed for {source_id}: {exc}", exc_info=True
            )

        if result and result.exists():
            self.cache_manager.register_download_complete(source_id, result)
        else:
            if failure_class is None:
                from streamtv.utils.download_errors import classify_download_error

                classified = classify_download_error(
                    error or "Download returned no file",
                    source=(
                        media_item.source.value
                        if hasattr(media_item.source, "value")
                        else None
                    ),
                )
                failure_class = classified.failure_class
                retry_after = classified.retry_after
                error = classified.message
            self.cache_manager.register_download_failed(
                source_id,
                error or "Download returned no file",
                failure_class=failure_class,
                retry_after=retry_after,
            )

    def _dest_path(self, media_item: MediaItem) -> Path:
        """Compute expected destination path for a media item."""
        if media_item.source == StreamSource.ARCHIVE_ORG:
            from ..streaming.stream_manager import StreamManager

            adapter = StreamManager().archive_org_adapter
            identifier = (
                adapter.extract_identifier(_archive_source_url(media_item))
                if adapter
                else None
            )
            filename = (
                adapter.extract_filename(_archive_source_url(media_item)) if adapter else None
            )
            base = (
                self.cache_manager.cache_dir
                / "archive_org"
                / (identifier or "unknown")
            )
            if filename:
                return base / filename.replace("/", "__")
            return base
        if media_item.source == StreamSource.YOUTUBE:
            return (
                self.cache_manager.cache_dir
                / "youtube"
                / f"{media_item.source_id}.mp4"
            )
        return self.cache_manager.cache_dir / media_item.source_id
