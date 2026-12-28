"""Serve cached media files with safe handling for in-progress .part downloads."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
from pathlib import Path
from typing import AsyncIterator, Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["cache"])

_cache_root: Optional[Path] = None

_CHUNK_BYTES = 1024 * 1024
# Open the origin continuation this many bytes before the local head runs out
# (~13s at 2.5 Mbps) so FFmpeg under -re never waits on a cold CDN connect.
_ORIGIN_PREOPEN_REMAINING_BYTES = 4 * 1024 * 1024
_ORIGIN_QUEUE_CHUNKS = 8
# Archive CDN nodes drop long/slow reads mid-body; reopen at the current offset.
_ORIGIN_MAX_RESUMES = 3
_ORIGIN_RESUME_BACKOFF_SEC = 1.0

OriginReader = Callable[[int], AsyncIterator[bytes]]


def configure_cache_serving(cache_dir: Path) -> None:
    """Bind the cache directory used by /cache/files routes."""
    global _cache_root
    _cache_root = cache_dir.expanduser().resolve()
    logger.info("Cache file routes configured → %s", _cache_root)


def _resolve_cache_path(file_path: str) -> Path:
    if _cache_root is None:
        raise HTTPException(status_code=503, detail="Cache serving not configured")
    candidate = (_cache_root / file_path).resolve()
    if not str(candidate).startswith(str(_cache_root)):
        raise HTTPException(status_code=403, detail="Invalid cache path")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Cache file not found")
    return candidate


def _is_partial_download(path: Path) -> bool:
    return path.suffix == ".part" or path.name.endswith(".part")


def _guess_media_type(path: Path) -> str:
    if _is_partial_download(path):
        base = path.name
        if base.endswith(".part"):
            base = base[:-5]
        guessed, _ = mimetypes.guess_type(base)
        return guessed or "application/octet-stream"
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


async def _stream_file_chunks(path: Path, chunk_size: int = 1024 * 1024):
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            yield chunk


async def _close_reader(reader: AsyncIterator[bytes]) -> None:
    aclose = getattr(reader, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except RuntimeError as exc:
        logger.debug("Ring head origin reader already closing: %s", exc)


async def _stream_head_then_origin(
    path: Path, head_size: int, origin: OriginReader
) -> AsyncIterator[bytes]:
    """Yield ``head_size`` local bytes, then the origin file from that offset."""
    queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue(maxsize=_ORIGIN_QUEUE_CHUNKS)
    pump: Optional[asyncio.Task[None]] = None

    async def _pump() -> None:
        offset = head_size
        failures = 0
        while True:
            reader = origin(offset)
            try:
                async for chunk in reader:
                    offset += len(chunk)
                    failures = 0
                    await queue.put(chunk)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures += 1
                logger.warning(
                    "Ring head origin continuation dropped at byte %d for %s "
                    "(attempt %d/%d): %s",
                    offset,
                    path.name,
                    failures,
                    _ORIGIN_MAX_RESUMES,
                    exc,
                )
                if failures >= _ORIGIN_MAX_RESUMES:
                    break
                await asyncio.sleep(_ORIGIN_RESUME_BACKOFF_SEC)
            finally:
                # Close the origin generator ourselves so the loop never finalizes
                # it while a cancelled read is still unwinding (aclose-while-running).
                await _close_reader(reader)
        await queue.put(None)

    sent = 0
    try:
        with path.open("rb") as handle:
            while sent < head_size:
                chunk = handle.read(min(_CHUNK_BYTES, head_size - sent))
                if not chunk:
                    break
                sent += len(chunk)
                if pump is None and head_size - sent <= _ORIGIN_PREOPEN_REMAINING_BYTES:
                    pump = asyncio.create_task(_pump())
                yield chunk
        if sent < head_size:
            logger.warning(
                "Ring head %s shrank during playback (%d < %d bytes); ending stream",
                path.name,
                sent,
                head_size,
            )
            return
        if pump is None:
            pump = asyncio.create_task(_pump())
        while True:
            chunk = await queue.get()
            if chunk is None:
                return
            yield chunk
    finally:
        if pump is not None:
            if not pump.done():
                pump.cancel()
            # Await the cancelled pump so its origin stream is closed before we exit.
            await asyncio.gather(pump, return_exceptions=True)


def _ring_head_origin(path: Path) -> Optional[tuple[int, OriginReader]]:
    """(head_size, origin reader) when ``path`` is a registered Archive ring head."""
    from streamtv.cache import get_runtime

    _cache_manager, download_queue = get_runtime()
    if download_queue is None:
        return None
    head = download_queue.ring_head_for_path(path)
    downloader = getattr(download_queue, "_archive_dl", None)
    if head is None or downloader is None:
        return None

    def _origin(offset: int) -> AsyncIterator[bytes]:
        return downloader.iter_from_offset(head.origin_url, offset)

    return head.size, _origin


async def _serve_cache_file_impl(file_path: str, request: Request):
    """Serve cached files; partial .part downloads use chunked encoding (no Content-Length)."""
    path = _resolve_cache_path(file_path)
    media_type = _guess_media_type(path)

    ring = _ring_head_origin(path) if _is_partial_download(path) else None
    if ring is not None and request.method != "HEAD":
        head_size, origin = ring
        logger.info(
            "Serving ring head %s (%.1f MB local, then origin)",
            path.name,
            head_size / 1024 / 1024,
        )
        return StreamingResponse(
            _stream_head_then_origin(path, head_size, origin),
            media_type=media_type,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Accept-Ranges": "none",
                "Transfer-Encoding": "chunked",
            },
        )

    if request.method == "HEAD":
        headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "no-cache" if _is_partial_download(path) else "public, max-age=3600",
        }
        if not _is_partial_download(path):
            headers["Content-Length"] = str(path.stat().st_size)
        return Response(status_code=200, media_type=media_type, headers=headers)

    if _is_partial_download(path):
        return StreamingResponse(
            _stream_file_chunks(path),
            media_type=media_type,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Accept-Ranges": "none",
                "Transfer-Encoding": "chunked",
            },
        )

    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/cache/files/{file_path:path}", operation_id="serve_cache_file_get")
async def serve_cache_file_get(file_path: str, request: Request):
    return await _serve_cache_file_impl(file_path, request)


@router.head("/cache/files/{file_path:path}", operation_id="serve_cache_file_head")
async def serve_cache_file_head(file_path: str, request: Request):
    return await _serve_cache_file_impl(file_path, request)
