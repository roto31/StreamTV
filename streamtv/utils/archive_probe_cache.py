"""Persistent Archive.org ffprobe results (Lesson 41c).

Non-faststart multi-GB Archive MP4s (moov at the tail) can take ~40s to probe
over HTTP, so live tunes miss the probe budget and fall back to Issue 23
force-libx264. Codec info for an Archive file is immutable, so a real past
ffprobe success is safe to reuse. Never store inferred (unprobed) results.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from streamtv.config import config

logger = logging.getLogger(__name__)

PROBE_CACHE_TTL_SEC = 30 * 24 * 3600
# Live-tune geometry fill: 1980 Day 10 Pt. 3 probed in 5.7s with cookies.
ARCHIVE_GEOMETRY_PROBE_TIMEOUT_SEC = 15.0
FFPROBE_SOCKET_TIMEOUT_US = "3000000"
FFPROBE_PROBESIZE = "500000"
FFPROBE_ANALYZEDURATION = "500000"
FFPROBE_USER_AGENT = "Mozilla/5.0 (compatible; StreamTV/1.0)"
SIDECAR_SUFFIX = ".probe.json"
# Separate from archive_org/: Archive cache lookups scan that tree by filename
# token (e.g. "*h264*") and must never pick up a sidecar as media.
SIDECAR_DIRNAME = "archive_probe"
_STORED_KEYS = (
    "video_codec",
    "audio_codec",
    "container_format",
    "container",
    "can_copy_video",
    "can_copy_audio",
    "needs_annexb_filter",
    "needs_annexb",
    "subtitle_streams",
    "audio_language",
    # Video geometry: warm script or live ensure_video_geometry(); read by
    # tuners/video_hold to pick a hold asset that matches the program SPS.
    "width",
    "height",
    "profile",
)


def video_geometry(codec_info: Optional[dict[str, Any]]) -> Optional[tuple[int, int]]:
    """Return (width, height) from sidecar codec info, or None if absent/invalid."""
    if not codec_info:
        return None
    try:
        width = int(codec_info.get("width") or 0)
        height = int(codec_info.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def archive_item_key(stream_url: str) -> Optional[tuple[str, str]]:
    """Return (identifier, filename) for archive.org /download/ or /items/ URLs."""
    parsed = urlparse(stream_url)
    path = unquote(parsed.path or "")
    parts = [p for p in path.strip("/").split("/") if p]
    for marker in ("download", "items"):
        if marker in parts:
            i = parts.index(marker)
            if len(parts) > i + 2:
                return parts[i + 1], "/".join(parts[i + 2 :])
    return None


def sidecar_path(identifier: str, filename: str) -> Path:
    safe_name = filename.replace("/", "__")
    return (
        Path(config.cache.cache_directory).expanduser()
        / SIDECAR_DIRNAME
        / identifier
        / f"{safe_name}{SIDECAR_SUFFIX}"
    )


def load(stream_url: str, *, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Return cached codec info for this Archive URL, or None if missing/expired."""
    key = archive_item_key(stream_url)
    if key is None:
        return None
    path = sidecar_path(*key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Archive probe cache unreadable %s: %s", path, exc)
        return None
    probed_at = float(payload.get("probed_at") or 0)
    current = time.time() if now is None else now
    if current - probed_at > PROBE_CACHE_TTL_SEC:
        return None
    info = payload.get("codec_info")
    if not isinstance(info, dict) or not info.get("video_codec"):
        return None
    # Geometry-only sidecars (WxH/profile) are valid for hold picking, but
    # mpegts_streamer requires audio_codec/copy flags. Treat them as a miss.
    if "audio_codec" not in info:
        return None
    return info


def save(stream_url: str, codec_info: dict[str, Any]) -> bool:
    """Persist a real ffprobe result. Returns False for inferred or non-Archive input."""
    if codec_info.get("probe_inferred"):
        return False
    if not codec_info.get("video_codec") or codec_info.get("video_codec") == "unknown":
        return False
    key = archive_item_key(stream_url)
    if key is None:
        return False
    path = sidecar_path(*key)
    existing: dict[str, Any] = {}
    try:
        prior = json.loads(path.read_text(encoding="utf-8"))
        prior_info = prior.get("codec_info")
        if isinstance(prior_info, dict):
            existing = prior_info
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        existing = {}
    merged_info = dict(existing)
    merged_info.update({k: codec_info[k] for k in _STORED_KEYS if k in codec_info})
    payload = {
        "identifier": key[0],
        "filename": key[1],
        "probed_at": time.time(),
        "codec_info": {k: merged_info[k] for k in _STORED_KEYS if k in merged_info},
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp, path)
    except OSError as exc:
        logger.warning("Archive probe cache write failed %s: %s", path, exc)
        return False
    return True


def _archive_cookie_header() -> Optional[str]:
    """Archive.org login cookies for gated items (Issue 75)."""
    try:
        from streamtv.streaming.stream_manager import StreamManager

        adapter = StreamManager().archive_org_adapter
        return adapter.ffmpeg_cookie_header() if adapter else None
    except Exception as exc:
        logger.info("Archive probe cookies unavailable: %s", exc)
        return None


def probe_video_geometry_fields(
    stream_url: str,
    *,
    timeout: float = ARCHIVE_GEOMETRY_PROBE_TIMEOUT_SEC,
) -> Optional[dict[str, Any]]:
    """Return real ffprobe video_codec/width/height/profile, or None on failure."""
    if archive_item_key(stream_url) is None:
        return None
    cmd = [
        str(getattr(config.ffmpeg, "ffprobe_path", "") or "ffprobe"),
        "-v",
        "error",
        "-print_format",
        "json",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,profile",
        "-timeout",
        FFPROBE_SOCKET_TIMEOUT_US,
        "-probesize",
        FFPROBE_PROBESIZE,
        "-analyzeduration",
        FFPROBE_ANALYZEDURATION,
        "-user_agent",
        FFPROBE_USER_AGENT,
    ]
    cookie_header = _archive_cookie_header()
    if cookie_header:
        cmd.extend(["-headers", f"Cookie: {cookie_header}\r\n"])
    cmd.append(stream_url)
    try:
        raw = subprocess.check_output(
            cmd,
            timeout=timeout,
            stderr=subprocess.DEVNULL,
        )
        payload = json.loads(raw.decode("utf-8") or "{}")
    except Exception as exc:
        logger.info("Archive geometry probe failed for %s: %s", stream_url, exc)
        return None
    streams = payload.get("streams") or []
    if not streams or not isinstance(streams[0], dict):
        return None
    stream = streams[0]
    codec = str(stream.get("codec_name") or "").strip()
    try:
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if not codec or codec == "unknown" or width <= 0 or height <= 0:
        return None
    fields: dict[str, Any] = {
        "video_codec": codec,
        "width": width,
        "height": height,
    }
    if stream.get("profile"):
        fields["profile"] = str(stream["profile"])
    return fields



def _sidecar_codec_info(stream_url: str) -> Optional[dict[str, Any]]:
    """Return sidecar codec_info even when it is geometry-only."""
    key = archive_item_key(stream_url)
    if key is None:
        return None
    path = sidecar_path(*key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None
    info = payload.get("codec_info")
    return info if isinstance(info, dict) else None


def ensure_video_geometry(stream_url: str) -> Optional[tuple[int, int]]:
    """Return sidecar WxH, probing and persisting when an older sidecar omitted it."""
    info = load(stream_url)
    geometry = video_geometry(info)
    if geometry is not None:
        return geometry
    raw = _sidecar_codec_info(stream_url)
    geometry = video_geometry(raw)
    if geometry is not None:
        return geometry
    probed = probe_video_geometry_fields(stream_url)
    if not probed:
        return None
    merged = dict(raw or {})
    merged.update(probed)
    save(stream_url, merged)
    return video_geometry(merged)
