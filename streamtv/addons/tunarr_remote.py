"""Tunarr Remote Streams orchestrator for StreamTV channels.

Origin mode publishes each scheduled item with its Archive.org or YouTube URL.
Tunarr plays those items and writes the episode guide. Live mode remains
available for rollback. This module does not start StreamTV channel playout.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterable, List, Optional, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlparse, urlunparse
from urllib.request import Request, urlopen

import httpx
from fastapi import Request as FastAPIRequest
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from ..config import config
from ..database.models import (
    Channel,
    ChannelPlaybackPosition,
    MediaItem,
    StreamSource,
)
from ..database.session import SessionLocal
from ..ffmpeg.constants import youtube_stream_selector
from ..hdhomerun.urls import resolve_channel_logo_url
from ..scheduling.engine import ScheduleEngine, playout_shuffle_seed
from ..scheduling.parser import ScheduleParser
from ..scheduling.playout_timeline import item_duration
from ..streaming.archive_org_adapter import ArchiveOrgAdapter
from ..utils.clock import utc_now_naive
from .archive_relay import TLS_CONTEXT, relay_item_url

logger = logging.getLogger(__name__)

DEFAULT_TUNARR_URL = "http://127.0.0.1:8000"
DEFAULT_LIVE_DURATION_SEC = 1800
DEFAULT_MISSING_DURATION_SEC = 1800
LOOPBACK_BASE = "http://127.0.0.1:8410"
REQUEST_TIMEOUT_SEC = 30
# Large lineups can take longer than the status timeout to write.
PUBLISH_TIMEOUT_SEC = 180
PROBE_TIMEOUT_SEC = 15
SYNC_INTERVAL_SEC = 60
ALLOWED_SOURCES = {StreamSource.ARCHIVE_ORG, StreamSource.YOUTUBE}
TRANSCODE_SUFFIXES = {".avi", ".wmv", ".mpg", ".mpeg"}
STATE_PATH = Path("data") / "addons" / "tunarr_remote_state.json"
ACCESS_CACHE_PATH = Path("data") / "addons" / "tunarr_archive_access.json"
GATED_MAP_PATH = Path("data") / "addons" / "tunarr_gated_items.json"
RELAY_ITEMS_PATH = Path("data") / "addons" / "tunarr_relay_items.json"
RELAY_PORT = 8412
RELAY_PRIME_AHEAD_SEC = 2 * 3600
RELAY_AHEAD_STEP_SEC = 900
PREFERRED_TRANSCODE_CONFIG = os.environ.get("STREAMTV_TUNARR_PROFILE") or "StreamTV 1080p VideoToolbox"
DEFAULT_STREAM_MODE = "hls"
OWNED_GROUP_TITLE = "StreamTV"
FILE_CACHE_PATH = Path("data") / "addons" / "tunarr_archive_files.json"
VIDEO_SUFFIXES = (".mp4", ".m4v", ".mkv", ".avi", ".mov", ".webm", ".mpg", ".mpeg", ".wmv")
PASSTHROUGH_HEADERS = (
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "etag",
    "last-modified",
)
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

_archive_adapter: Optional[ArchiveOrgAdapter] = None
_access_lock = threading.Lock()
_publish_lock = threading.RLock()


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def lan_base_url() -> str:
    return (config.server.base_url or LOOPBACK_BASE).rstrip("/")


def loopback_base_url() -> str:
    port = int(getattr(config.server, "port", 8410) or 8410)
    return f"http://127.0.0.1:{port}"


def item_stream_url(media_item_id: int, base: Optional[str] = None) -> str:
    root = (base or loopback_base_url()).rstrip("/")
    return f"{root}/api/addons/tunarr-remote/item/{int(media_item_id)}"


def xmltv_url(base: Optional[str] = None) -> str:
    root = (base or loopback_base_url()).rstrip("/")
    return f"{root}/api/addons/tunarr-remote/xmltv.xml"


def tunarr_xmltv_channel_id(channel_number: float | int | str) -> str:
    """Match Tunarr getChannelId() so Plex can map the HDHR lineup to XMLTV."""
    raw = str(channel_number).strip()
    number = float(raw)
    remaining = number
    ident = 0.0
    while remaining != 0:
        ident += (remaining % 10) + 48
        remaining = float(int(remaining / 10))
    ident_text = str(int(ident)) if ident == int(ident) else str(ident)
    number_text = str(int(number)) if number == int(number) else raw
    return f"C{number_text}.{ident_text}.tunarr.com"


def source_name(media: MediaItem) -> str:
    source = media.source
    if isinstance(source, StreamSource):
        return source.name
    text = str(source or "")
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    return text.upper()


def item_duration_sec(media: MediaItem) -> Optional[int]:
    duration = getattr(media, "duration", None)
    if duration is None:
        return None
    try:
        seconds = int(duration)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def normalize_archive_url(url: str) -> str:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    path = parsed.path or ""
    if "/details/" in path:
        path = path.replace("/details/", "/download/", 1)
    parts = path.split("/")
    encoded = "/".join(quote(unquote(part), safe="") if part else "" for part in parts)
    if path.startswith("/") and not encoded.startswith("/"):
        encoded = "/" + encoded
    host = parsed.netloc or "archive.org"
    scheme = parsed.scheme or "https"
    return urlunparse((scheme, host, encoded, "", parsed.query, ""))


def youtube_watch_url(url: str) -> str:
    return (url or "").strip()


def load_file_cache() -> Dict[str, str]:
    if not FILE_CACHE_PATH.is_file():
        return {}
    try:
        payload = json.loads(FILE_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_file_cache(cache: Dict[str, str]) -> None:
    _atomic_write_json(FILE_CACHE_PATH, cache)


def pick_archive_video_file(files: Sequence[Dict[str, Any]]) -> Optional[str]:
    candidates: List[Dict[str, Any]] = []
    for info in files:
        name = str((info or {}).get("name") or "")
        lower = name.lower()
        if not lower.endswith(VIDEO_SUFFIXES):
            continue
        size_value = (info or {}).get("size") or 0
        try:
            size = int(size_value)
        except (TypeError, ValueError):
            size = 0
        fmt = str((info or {}).get("format") or "").lower()
        candidates.append(
            {
                "name": name,
                "size": size,
                "ia": lower.endswith(".ia.mp4"),
                "h264": "h264" in lower or "h.264" in fmt or "mpeg4" in fmt,
                "mp4": lower.endswith(".mp4") or lower.endswith(".m4v"),
            }
        )
    if not candidates:
        return None
    non_ia = [row for row in candidates if not row["ia"]]
    pool = non_ia or candidates
    pool.sort(key=lambda row: (not row["h264"], not row["mp4"], -row["size"], row["name"]))
    return str(pool[0]["name"])


def fetch_archive_metadata(identifier: str) -> Optional[Dict[str, Any]]:
    headers = {"Accept": "application/json"}
    cookie = archive_adapter().ffmpeg_cookie_header()
    if cookie:
        headers["Cookie"] = cookie
    req = Request(
        f"https://archive.org/metadata/{quote(identifier)}",
        headers=headers,
        method="GET",
    )
    try:
        with urlopen(req, timeout=PROBE_TIMEOUT_SEC, context=TLS_CONTEXT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def resolve_archive_origin_url(
    url: str,
    *,
    file_cache: Optional[Dict[str, str]] = None,
) -> str:
    normalized = normalize_archive_url(url)
    adapter = archive_adapter()
    identifier = adapter.extract_identifier(normalized) or adapter.extract_identifier(url)
    filename = adapter.extract_filename(normalized) or adapter.extract_filename(url)
    if filename:
        return normalized
    if not identifier:
        return normalized
    cache = file_cache if file_cache is not None else load_file_cache()
    cached = cache.get(identifier)
    if cached:
        return cached
    metadata = fetch_archive_metadata(identifier)
    files = (metadata or {}).get("files") if metadata else None
    if not isinstance(files, list) or not files:
        return normalized
    picked = pick_archive_video_file(files)
    if not picked:
        return normalized
    resolved = normalize_archive_url(f"https://archive.org/download/{identifier}/{picked}")
    cache[identifier] = resolved
    if file_cache is None:
        stored = load_file_cache()
        stored[identifier] = resolved
        save_file_cache(stored)
    return resolved


def media_suffix(url: str) -> str:
    path = unquote(urlparse(url).path or "")
    if "." not in path.rsplit("/", 1)[-1]:
        return ""
    return "." + path.rsplit(".", 1)[-1].lower()


def needs_transcode(url: str) -> bool:
    return media_suffix(url) in TRANSCODE_SUFFIXES


def live_program_payload(
    *,
    title: str,
    stream_url: str,
    thumbnail_url: str = "",
    duration_sec: int = DEFAULT_LIVE_DURATION_SEC,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "title": title,
        "streamUrl": stream_url,
        "provider": "raw",
        "durationBehavior": "live",
        "durationMs": int(duration_sec) * 1000,
    }
    if thumbnail_url:
        payload["thumbnailUrl"] = thumbnail_url
    return payload


def finite_program_payload(
    *,
    title: str,
    stream_url: str,
    duration_sec: int,
    provider: str,
    thumbnail_url: str = "",
    quality_preference: str = "",
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "title": title,
        "streamUrl": stream_url,
        "provider": provider,
        "durationBehavior": "finite",
        "durationMs": int(duration_sec) * 1000,
    }
    if thumbnail_url:
        payload["thumbnailUrl"] = thumbnail_url
    if quality_preference:
        payload["qualityPreference"] = quality_preference
    return payload


def _channel_sort_key(number: str) -> tuple:
    raw = str(number)
    head, _, tail = raw.partition(".")
    try:
        major = int(head)
    except ValueError:
        major = 10**9
    try:
        minor = int(tail) if tail else -1
    except ValueError:
        minor = 10**9
    return (major, minor, raw)


def _select_channels(
    channels: Iterable[Dict[str, Any]],
    channel_numbers: Optional[Sequence[str]],
) -> List[Dict[str, Any]]:
    rows = list(channels)
    if not channel_numbers:
        return rows
    wanted = {str(n).strip() for n in channel_numbers if str(n).strip()}
    return [row for row in rows if row["number"] in wanted]


def list_channel_entries(enabled_only: bool = True) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        query = db.query(Channel)
        if enabled_only:
            query = query.filter(Channel.enabled == True)  # noqa: E712
        entries = []
        for channel in query.all():
            number = str(channel.number)
            entries.append(
                {
                    "number": number,
                    "name": str(channel.name or number),
                    "group": getattr(channel, "group", None) or "",
                    "enabled": bool(channel.enabled),
                    "thumbnail_url": resolve_channel_logo_url(channel),
                    "tunarr_xmltv_channel_id": tunarr_xmltv_channel_id(number),
                    "remote_stream_url": f"{loopback_base_url()}/iptv/channel/{number}.ts",
                }
            )
    finally:
        db.close()
    entries.sort(key=lambda row: _channel_sort_key(row["number"]))
    return entries


def inventory(enabled_only: bool = True) -> Dict[str, Any]:
    channels = list_channel_entries(enabled_only=enabled_only)
    state = load_state()
    mapped = {
        str(item.get("streamtv_number")): item
        for item in state.get("mappings") or []
        if item.get("streamtv_number")
    }
    for row in channels:
        mapping = mapped.get(row["number"]) or {}
        row["archive_direct"] = mapping.get("archive_direct", 0)
        row["youtube"] = mapping.get("youtube", 0)
        row["via_streamtv"] = mapping.get("via_streamtv", 0)
        row["published"] = bool(mapping)
        row["last_sync"] = mapping.get("last_sync") or state.get("last_sync")
    return {
        "addon": "tunarr-remote",
        "mode": state.get("mode") or "origin",
        "lan_base_url": lan_base_url(),
        "loopback_base_url": loopback_base_url(),
        "xmltv_url": xmltv_url(),
        "tunarr_xmltv_url": f"{DEFAULT_TUNARR_URL}/api/xmltv.xml",
        "count": len(channels),
        "channels": channels,
        "mappings": state.get("mappings") or [],
        "last_sync": state.get("last_sync"),
    }


def _http_bytes(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
    timeout: float = REQUEST_TIMEOUT_SEC,
    accept: str = "application/json",
) -> bytes:
    data = None
    headers = {"Accept": accept}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout, context=TLS_CONTEXT) as resp:
            return resp.read()
    except HTTPError as exc:
        if method == "DELETE" and exc.code in (204, 404):
            return b""
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise HTTPError(exc.url, exc.code, f"{exc.reason}: {detail}", exc.headers, None) from exc


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
    timeout: float = REQUEST_TIMEOUT_SEC,
) -> Any:
    raw = _http_bytes(url, method=method, body=body, timeout=timeout).decode("utf-8")
    if not raw:
        return None
    return json.loads(raw)


def tunarr_status(tunarr_url: str = DEFAULT_TUNARR_URL) -> Dict[str, Any]:
    base = tunarr_url.rstrip("/")
    out: Dict[str, Any] = {
        "tunarr_url": base,
        "reachable": False,
        "version": None,
        "remote_program_count": None,
        "channel_count": None,
        "xmltv_url": xmltv_url(),
        "error": None,
    }
    try:
        version = _http_json(f"{base}/api/version")
        programs = _http_json(f"{base}/api/remote-programs?page=1&limit=1")
        channels = _http_json(f"{base}/api/channels")
        out["reachable"] = True
        if isinstance(version, dict):
            out["version"] = version.get("tunarr") or version.get("version")
        if isinstance(programs, dict):
            out["remote_program_count"] = programs.get("total")
        if isinstance(channels, list):
            out["channel_count"] = len(channels)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        out["error"] = str(exc)
        logger.info("tunarr-remote: Tunarr unreachable at %s: %s", base, exc)
    return out


def load_state() -> Dict[str, Any]:
    empty = {"mappings": [], "tunarr_url": DEFAULT_TUNARR_URL, "mode": "origin"}
    if not STATE_PATH.is_file():
        return empty
    try:
        payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("tunarr-remote: state read failed: %s", exc)
        return empty
    if not isinstance(payload, dict):
        return empty
    payload.setdefault("mappings", [])
    payload.setdefault("tunarr_url", DEFAULT_TUNARR_URL)
    payload.setdefault("mode", "origin")
    return payload


def save_state(state: Dict[str, Any]) -> None:
    _atomic_write_json(STATE_PATH, state)


def load_access_cache() -> Dict[str, str]:
    if not ACCESS_CACHE_PATH.is_file():
        return {}
    try:
        payload = json.loads(ACCESS_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_access_cache(cache: Dict[str, str]) -> None:
    _atomic_write_json(ACCESS_CACHE_PATH, cache)


def save_gated_map(mapping: Dict[str, int]) -> None:
    _atomic_write_json(GATED_MAP_PATH, mapping)


def load_gated_map() -> Dict[str, int]:
    if not GATED_MAP_PATH.is_file():
        return {}
    try:
        payload = json.loads(GATED_MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    out: Dict[str, int] = {}
    for key, value in payload.items():
        try:
            out[str(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return out


def probe_archive_access(url: str) -> str:
    req = Request(url, method="HEAD")
    try:
        with urlopen(req, timeout=PROBE_TIMEOUT_SEC, context=TLS_CONTEXT) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            if status in (200, 206):
                return "open"
            if status in (401, 403):
                return "gated"
    except HTTPError as exc:
        if exc.code in (401, 403):
            return "gated"
        if exc.code not in (405, 501):
            return "unknown"
    except (URLError, TimeoutError, OSError):
        return "unknown"
    req = Request(url, headers={"Range": "bytes=0-1"}, method="GET")
    try:
        with urlopen(req, timeout=PROBE_TIMEOUT_SEC, context=TLS_CONTEXT) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            resp.read(2)
            if status in (200, 206):
                return "open"
            if status in (401, 403):
                return "gated"
            return "unknown"
    except HTTPError as exc:
        if exc.code in (401, 403):
            return "gated"
        return "unknown"
    except (URLError, TimeoutError, OSError):
        return "unknown"


def archive_access(url: str, cache: Optional[Dict[str, str]] = None) -> str:
    store = cache if cache is not None else load_access_cache()
    cached = store.get(url)
    if cached in {"open", "gated"}:
        return cached
    result = probe_archive_access(url)
    if result in {"open", "gated"}:
        store[url] = result
        if cache is None:
            with _access_lock:
                current = load_access_cache()
                current[url] = result
                save_access_cache(current)
    return result


def relay_enabled() -> bool:
    """Archive items play through the relay service unless explicitly disabled."""
    return os.environ.get("STREAMTV_TUNARR_RELAY", "1").strip().lower() not in {"0", "false", "no"}


def classify_item(
    media: MediaItem,
    *,
    access_cache: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    name = source_name(media)
    if name == "YOUTUBE":
        url = youtube_watch_url(media.url or "")
        return {
            "kind": "youtube",
            "provider": "yt-dlp",
            "stream_url": url,
            "origin_url": url,
            "quality_preference": youtube_stream_selector(),
            "via_streamtv": False,
        }
    origin = resolve_archive_origin_url(media.url or "")
    access = archive_access(origin, access_cache)
    kind = "archive_gated" if access == "gated" else "archive_direct"
    if relay_enabled() and (kind == "archive_gated" or media_suffix(origin) in {".mp4", ".m4v"}):
        # The relay serves the index header from disk and streams the rest.
        return {
            "kind": kind,
            "provider": "raw",
            "stream_url": relay_item_url(int(media.id), RELAY_PORT),
            "origin_url": origin,
            "quality_preference": "",
            "via_streamtv": True,
        }
    if kind == "archive_gated":
        return {
            "kind": kind,
            "provider": "yt-dlp",
            "stream_url": origin,
            "origin_url": origin,
            "quality_preference": "",
            "via_streamtv": True,
        }
    return {
        "kind": kind,
        "provider": "raw",
        "stream_url": origin,
        "origin_url": origin,
        "quality_preference": "",
        "via_streamtv": False,
    }


def load_relay_items() -> Dict[str, Any]:
    if not RELAY_ITEMS_PATH.is_file():
        return {"items": {}}
    try:
        payload = json.loads(RELAY_ITEMS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"items": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), dict):
        return {"items": {}}
    return payload


def relay_rows_for_lineup(lineup: Dict[str, Any], now_ms: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
    """Relay item rows for one lineup, marking what is on air or starts within 2 hours."""
    rows: Dict[str, Dict[str, Any]] = {}
    try:
        anchor_ms = naive_utc_to_ms(datetime.fromisoformat(str(lineup.get("anchor"))))
    except ValueError:
        anchor_ms = 0
    total = int(lineup.get("total_duration_sec") or 0)
    now = int(time.time() * 1000) if now_ms is None else now_ms
    offset = ((now - anchor_ms) // 1000) % total if total > 0 and anchor_ms else 0
    start = 0
    for item in lineup.get("items") or []:
        duration = int(item.get("duration_sec") or 0)
        url = str(item.get("stream_url") or "")
        if str(item.get("kind") or "").startswith("archive") and url.startswith("http://127.0.0.1:"):
            end = start + duration
            # Distance from the play head to this slot, wrapping around the loop.
            ahead = (start - offset) % total if total else 0
            on_air = start <= offset < end
            key = str(item["media_item_id"])
            wait = 0 if on_air else int(ahead)
            if key in rows:
                wait = min(wait, int(rows[key]["ahead_sec"]))
            rows[key] = {
                "url": str(item.get("origin_url") or ""),
                "duration_sec": duration,
                "prime": wait <= RELAY_PRIME_AHEAD_SEC,
                "ahead_sec": -(-wait // RELAY_AHEAD_STEP_SEC) * RELAY_AHEAD_STEP_SEC,
                "channel": str(lineup.get("number") or ""),
            }
        start += duration
    return rows


def save_relay_items(rows: Dict[str, Dict[str, Any]], *, replace_channels: Iterable[str]) -> None:
    """Merge rows for the given channels into the relay item list."""
    current = load_relay_items()
    replaced = set(replace_channels)
    items = {
        key: row
        for key, row in (current.get("items") or {}).items()
        if str((row or {}).get("channel") or "") not in replaced
    }
    items.update(rows)
    if items == current.get("items"):
        return
    _atomic_write_json(RELAY_ITEMS_PATH, {"items": items, "updated": utc_now_naive().isoformat(timespec="seconds")})


def archive_adapter() -> ArchiveOrgAdapter:
    global _archive_adapter
    if _archive_adapter is not None:
        return _archive_adapter
    cookies = getattr(config.archive_org, "cookies_file", None)
    username = getattr(config.archive_org, "username", None)
    password = getattr(config.archive_org, "password", None)
    use_auth = bool(
        getattr(config.archive_org, "use_authentication", False) or cookies or (username and password)
    ) and bool(cookies or (username and password))
    _archive_adapter = ArchiveOrgAdapter(
        preferred_format=getattr(config.archive_org, "preferred_format", "h264"),
        username=username,
        password=password,
        use_authentication=use_auth,
        cookies_file=cookies,
    )
    return _archive_adapter


def _passthrough_headers(upstream: httpx.Headers) -> Dict[str, str]:
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}
    for name in PASSTHROUGH_HEADERS:
        value = upstream.get(name)
        if value:
            headers[name] = value
    return headers


def request_is_loopback(request: FastAPIRequest) -> bool:
    host = ""
    if request.client is not None:
        host = str(request.client.host or "")
    return host in LOOPBACK_HOSTS


async def proxy_archive_item(media: MediaItem, request: FastAPIRequest) -> Response:
    adapter = archive_adapter()
    origin = normalize_archive_url(media.url or "")
    identifier = adapter.extract_identifier(origin) or str(media.source_id or "")
    filename = adapter.extract_filename(origin)
    if not identifier:
        return Response(status_code=404, content="Archive identifier missing")
    try:
        stream_url = await adapter.get_stream_url(identifier, filename)
    except Exception as exc:  # noqa: BLE001
        logger.warning("tunarr-remote: Archive URL resolve failed for item %s: %s", media.id, exc)
        return Response(status_code=502, content="Archive URL resolve failed")

    client = await adapter._ensure_authenticated()
    upstream_headers: Dict[str, str] = {}
    range_header = request.headers.get("range")
    if range_header:
        upstream_headers["Range"] = range_header
    method = "HEAD" if request.method.upper() == "HEAD" else "GET"
    try:
        upstream = await client.send(
            client.build_request(method, stream_url, headers=upstream_headers),
            stream=True,
            follow_redirects=True,
        )
    except Exception as exc:  # noqa: BLE001
        await client.aclose()
        logger.warning("tunarr-remote: Archive proxy failed for item %s: %s", media.id, exc)
        return Response(status_code=502, content="Archive proxy failed")

    if upstream.status_code in (401, 403):
        logger.warning(
            "tunarr-remote: Archive upstream HTTP %s for item %s (%s); not marking dead",
            upstream.status_code,
            media.id,
            identifier,
        )
        await upstream.aclose()
        await client.aclose()
        return Response(status_code=502, content="Archive upstream refused the request")

    headers = _passthrough_headers(upstream.headers)
    if method == "HEAD":
        await upstream.aclose()
        await client.aclose()
        return Response(status_code=upstream.status_code, headers=headers)

    async def _body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        _body(),
        status_code=upstream.status_code,
        headers=headers,
        media_type=headers.get("content-type") or mimetypes.guess_type(filename or "")[0],
    )


async def serve_item(media_item_id: int, request: FastAPIRequest) -> Response:
    if not request_is_loopback(request):
        return Response(status_code=403, content="Item endpoint is limited to this Mac")
    db = SessionLocal()
    try:
        media = db.query(MediaItem).filter(MediaItem.id == int(media_item_id)).first()
        if media is None:
            return Response(status_code=404, content="Media item not found")
        if source_name(media) != "ARCHIVE_ORG":
            return Response(status_code=404, content="Item endpoint serves login-required Archive files")
        origin = normalize_archive_url(media.url or "")
        gated_ids = set(load_gated_map().values())
        if media.id not in gated_ids and archive_access(origin) != "gated":
            return Response(status_code=404, content="Item is not a login-required Archive file")
        logger.info(
            "tunarr-remote: gated item %s range=%s",
            media.id,
            request.headers.get("range") or "-",
        )
        return await proxy_archive_item(media, request)
    finally:
        db.close()


def _anchor_for_channel(db: Session, channel: Channel) -> datetime:
    row = (
        db.query(ChannelPlaybackPosition)
        .filter(ChannelPlaybackPosition.channel_id == channel.id)
        .first()
    )
    if row is not None and row.playout_start_time is not None:
        return row.playout_start_time
    return utc_now_naive()


def naive_utc_to_ms(anchor: datetime) -> int:
    if anchor.tzinfo is None:
        aware = anchor.replace(tzinfo=timezone.utc)
    else:
        aware = anchor.astimezone(timezone.utc)
    return int(aware.timestamp() * 1000)


def build_channel_lineup(
    db: Session,
    channel: Channel,
    *,
    access_cache: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    number = str(channel.number)
    anchor = _anchor_for_channel(db, channel)
    result: Dict[str, Any] = {
        "number": number,
        "name": str(channel.name or number),
        "anchor": anchor.isoformat(timespec="seconds"),
        "items": [],
        "missing_durations": [],
        "unsupported": [],
        "archive_direct": 0,
        "youtube": 0,
        "via_streamtv": 0,
        "needs_transcode": False,
        "ok": True,
        "errors": [],
    }
    schedule_file = ScheduleParser.find_schedule_file(number)
    if not schedule_file:
        result["ok"] = False
        result["errors"].append(f"No schedule file for channel {number}")
        return result
    parsed = ScheduleParser.parse_file(schedule_file, schedule_file.parent)
    engine = ScheduleEngine(db, seed=playout_shuffle_seed(number, anchor, 0))
    schedule_items = engine.generate_playlist_from_schedule(channel, parsed, max_items=None)
    pending_probe: List[str] = []
    prepared: List[Dict[str, Any]] = []
    file_cache = load_file_cache()
    file_cache_before = dict(file_cache)
    for schedule_item in schedule_items:
        media = schedule_item.get("media_item")
        if media is None:
            continue
        title = str(schedule_item.get("custom_title") or media.title or media.id)
        name = source_name(media)
        if name not in {"ARCHIVE_ORG", "YOUTUBE"}:
            result["unsupported"].append(
                {"media_item_id": media.id, "title": title, "source": name}
            )
            continue
        duration = item_duration_sec(media)
        slot: Dict[str, Any] = {
            "media_item_id": int(media.id),
            "title": title,
            "source": name,
            "media": media,
        }
        if duration is None:
            guide_duration = item_duration(schedule_item, default=DEFAULT_MISSING_DURATION_SEC)
            slot.update(
                {
                    "empty": True,
                    "duration_sec": int(guide_duration),
                    "kind": "empty",
                    "provider": "",
                    "stream_url": "",
                    "origin_url": resolve_archive_origin_url(media.url or "")
                    if name == "ARCHIVE_ORG"
                    else youtube_watch_url(media.url or ""),
                }
            )
            result["missing_durations"].append(
                {"media_item_id": media.id, "title": title, "source": name}
            )
            prepared.append(slot)
            continue
        slot["empty"] = False
        slot["duration_sec"] = duration
        if name == "ARCHIVE_ORG":
            resolved = resolve_archive_origin_url(
                media.url or "", file_cache=file_cache
            )
            slot["resolved_url"] = resolved
            pending_probe.append(resolved)
        prepared.append(slot)

    if file_cache != file_cache_before:
        save_file_cache(file_cache)

    cache = access_cache if access_cache is not None else load_access_cache()
    unknown = [url for url in pending_probe if cache.get(url) not in {"open", "gated"}]
    if unknown:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(probe_archive_access, url): url for url in set(unknown)}
            for fut in as_completed(futures):
                url = futures[fut]
                try:
                    cache[url] = fut.result()
                except Exception:  # noqa: BLE001
                    cache[url] = "unknown"
        if access_cache is None:
            with _access_lock:
                stored = load_access_cache()
                stored.update({k: v for k, v in cache.items() if v in {"open", "gated"}})
                save_access_cache(stored)

    gated_map: Dict[str, int] = {}
    for slot in prepared:
        if slot.get("empty"):
            result["items"].append({k: v for k, v in slot.items() if k != "media"})
            continue
        media = slot["media"]
        classified = classify_item(media, access_cache=cache)
        if slot.get("resolved_url"):
            classified["origin_url"] = slot["resolved_url"]
            # Keep the relay URL. The resolved Archive file is only the origin.
            relay_marker = f"127.0.0.1:{RELAY_PORT}/item/"
            if relay_marker not in str(classified.get("stream_url") or ""):
                classified["stream_url"] = slot["resolved_url"]
        slot.update(classified)
        if classified.get("kind", "").startswith("archive") and not archive_adapter().extract_filename(
            classified.get("origin_url") or ""
        ):
            result["ok"] = False
            result["errors"].append(
                f"Archive item {media.id} has no downloadable file URL"
            )
        if classified["kind"] == "youtube":
            result["youtube"] += 1
        elif classified.get("via_streamtv"):
            result["via_streamtv"] += 1
            if classified["kind"] == "archive_gated":
                gated_map[classified["origin_url"]] = int(media.id)
            if classified["kind"] == "archive_direct":
                result["archive_direct"] += 1
        else:
            result["archive_direct"] += 1
        if needs_transcode(classified.get("origin_url") or media.url or ""):
            result["needs_transcode"] = True
        result["items"].append({k: v for k, v in slot.items() if k != "media"})
    result["gated_updates"] = gated_map

    if result["unsupported"]:
        result["ok"] = False
        result["errors"].append(
            f"{len(result['unsupported'])} on-air items are not Archive or YouTube"
        )
    if not result["items"] and result["ok"]:
        result["ok"] = False
        result["errors"].append("Channel lineup is empty")
    result["item_count"] = len(result["items"])
    result["total_duration_sec"] = sum(int(item["duration_sec"]) for item in result["items"])
    result["fingerprint"] = lineup_fingerprint(result)
    return result


def lineup_fingerprint(lineup: Dict[str, Any]) -> str:
    parts = [str(lineup.get("anchor") or "")]
    for item in lineup.get("items") or []:
        parts.append(
            f"{item.get('media_item_id')}:{item.get('duration_sec')}:{item.get('stream_url')}:{int(bool(item.get('empty')))}"
        )
    return "|".join(parts)


def missing_duration_report(lineup: Dict[str, Any]) -> List[Dict[str, Any]]:
    return list(lineup.get("missing_durations") or [])


def _existing_remote_programs(tunarr_url: str) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    page = 1
    while True:
        payload = _http_json(
            f"{tunarr_url.rstrip('/')}/api/remote-programs?page={page}&limit=100",
            timeout=PUBLISH_TIMEOUT_SEC,
        )
        if not isinstance(payload, dict):
            break
        rows = payload.get("result") or []
        for row in rows:
            url = (row or {}).get("streamUrl")
            if url:
                found[str(url)] = row
        total = int(payload.get("total") or 0)
        if page * 100 >= total or not rows:
            break
        page += 1
    return found


def _default_transcode_config_id(tunarr_url: str) -> str:
    """Profile for NEW channels: the preferred one, else VideoToolbox, else Tunarr's default."""
    rows = _http_json(f"{tunarr_url.rstrip('/')}/api/transcode_configs")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Tunarr has no transcode configs")
    by_name = {str(row.get("name") or "").lower(): row for row in rows if row.get("id")}
    chosen = by_name.get(PREFERRED_TRANSCODE_CONFIG.lower())
    if chosen is None:
        chosen = next((row for row in rows if row.get("id") and row.get("hardwareAccelerationMode") == "videotoolbox"), None)
    chosen = chosen or by_name.get("default") or rows[0]
    return str(chosen["id"])


def _channel_number_value(number: str) -> float | int:
    value = float(number)
    return int(value) if value == int(value) else value


def _find_tunarr_channel(
    channels: Sequence[Dict[str, Any]],
    number: str,
    tunarr_channel_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Saved Tunarr ID first (a channel may have been renumbered), then number."""
    if tunarr_channel_id:
        for row in channels:
            if str(row.get("id") or "") == str(tunarr_channel_id):
                return row
    wanted = float(number)
    for row in channels:
        try:
            if float(row.get("number")) == wanted:
                return row
        except (TypeError, ValueError):
            continue
    return None


def channel_is_owned(channel: Optional[Dict[str, Any]], mapping: Optional[Dict[str, Any]]) -> bool:
    """Only channels this add-on created (or already maps) may be modified."""
    if not channel:
        return True
    if mapping and str(mapping.get("tunarr_channel_id") or "") == str(channel.get("id") or ""):
        return True
    return str(channel.get("groupTitle") or "") == OWNED_GROUP_TITLE


def _stream_mode_for(lineup: Optional[Dict[str, Any]], live: bool) -> str:
    if live:
        return "hls_direct_v2"
    return DEFAULT_STREAM_MODE


def _new_channel_body(
    *,
    number: str,
    name: str,
    thumbnail_url: str,
    transcode_config_id: str,
    start_time_ms: int,
    stream_mode: str,
    channel_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "type": "new",
        "channel": {
            "disableFillerOverlay": False,
            "duration": 0,
            "fillerCollections": [],
            "fillerRepeatCooldown": 300000,
            "groupTitle": "StreamTV",
            "guideMinimumDuration": 30000,
            "icon": {
                "path": thumbnail_url or "",
                "width": 0,
                "duration": 0,
                "position": "bottom-right",
            },
            "id": channel_id or str(uuid.uuid4()),
            "name": f"StreamTV {number} {name}".strip(),
            "number": _channel_number_value(number),
            "offline": {"picture": "", "soundtrack": "", "mode": "pic"},
            "startTime": start_time_ms,
            "stealth": False,
            "watermark": {
                "url": "",
                "enabled": False,
                "position": "bottom-right",
                "width": 10,
                "verticalMargin": 0,
                "horizontalMargin": 0,
                "duration": 0,
                "fixedSize": False,
            },
            "streamMode": stream_mode,
            "transcodeConfigId": transcode_config_id,
            "subtitlesEnabled": False,
            "useEtvNext": True,
        },
    }


def _channel_put_body(
    existing: Dict[str, Any], start_time_ms: int, stream_mode: Optional[str] = None
) -> Dict[str, Any]:
    return {
        "disableFillerOverlay": existing.get("disableFillerOverlay", False),
        "duration": existing.get("duration", 0),
        "fillerCollections": existing.get("fillerCollections") or [],
        "fillerRepeatCooldown": existing.get("fillerRepeatCooldown", 300000),
        "groupTitle": existing.get("groupTitle") or "StreamTV",
        "guideMinimumDuration": existing.get("guideMinimumDuration", 30000),
        "icon": existing.get("icon")
        or {"path": "", "width": 0, "duration": 0, "position": "bottom-right"},
        "id": existing["id"],
        "name": existing.get("name") or "",
        "number": existing.get("number"),
        "offline": existing.get("offline") or {"picture": "", "soundtrack": "", "mode": "pic"},
        "startTime": start_time_ms,
        "stealth": existing.get("stealth", False),
        "watermark": existing.get("watermark")
        or {
            "url": "",
            "enabled": False,
            "position": "bottom-right",
            "width": 10,
            "verticalMargin": 0,
            "horizontalMargin": 0,
            "duration": 0,
            "fixedSize": False,
        },
        "streamMode": stream_mode or existing.get("streamMode") or DEFAULT_STREAM_MODE,
        "transcodeConfigId": existing.get("transcodeConfigId"),
        "subtitlesEnabled": existing.get("subtitlesEnabled", False),
        "useEtvNext": True,
    }


def _ensure_remote_program(
    *,
    tunarr_url: str,
    existing: Dict[str, Dict[str, Any]],
    payload: Dict[str, Any],
    dry_run: bool,
    known_id: Optional[str] = None,
) -> Dict[str, Any]:
    stream_url = str(payload["streamUrl"])
    current = existing.get(stream_url)
    if (not current or not current.get("id")) and known_id:
        by_id = next((row for row in existing.values() if str(row.get("id")) == str(known_id)), None)
        if by_id is not None:
            # Same item, new URL: update the program Tunarr already has.
            if dry_run:
                return {"id": known_id, "action": "update"}
            updated = _http_json(
                f"{tunarr_url.rstrip('/')}/api/remote-programs/{known_id}",
                method="PUT",
                body=payload,
                timeout=PUBLISH_TIMEOUT_SEC,
            )
            existing.pop(str(by_id.get("streamUrl") or ""), None)
            existing[stream_url] = updated or {**by_id, **payload}
            return {"id": known_id, "action": "updated"}
    if current and current.get("id"):
        same = (
            current.get("durationBehavior") == payload.get("durationBehavior")
            and str(current.get("provider") or "") == str(payload.get("provider") or "")
            and int(current.get("durationMs") or 0) == int(payload.get("durationMs") or 0)
            and str(current.get("title") or "") == str(payload.get("title") or "")
        )
        if same or dry_run:
            return {"id": current.get("id"), "action": "skipped" if same else "update"}
        updated = _http_json(
            f"{tunarr_url.rstrip('/')}/api/remote-programs/{current['id']}",
            method="PUT",
            body=payload,
            timeout=PUBLISH_TIMEOUT_SEC,
        )
        existing[stream_url] = updated or {**current, **payload}
        return {"id": current.get("id"), "action": "updated"}
    if dry_run:
        return {"id": None, "action": "create"}
    created = _http_json(
        urljoin(tunarr_url.rstrip("/") + "/", "api/remote-programs"),
        method="POST",
        body=payload,
        timeout=PUBLISH_TIMEOUT_SEC,
    )
    existing[stream_url] = created or payload
    return {"id": (created or {}).get("id"), "action": "created"}


def _delete_remote_program(tunarr_url: str, program_id: str) -> None:
    _http_json(
        f"{tunarr_url.rstrip('/')}/api/remote-programs/{program_id}",
        method="DELETE",
    )


def _channel_busy(channel: Optional[Dict[str, Any]]) -> bool:
    if not channel:
        return False
    sessions = channel.get("sessions") or []
    return bool(sessions)


def publish_live_channels(
    *,
    tunarr_url: str = DEFAULT_TUNARR_URL,
    channel_numbers: Optional[Sequence[str]] = None,
    dry_run: bool = True,
    use_lan_url: bool = False,
) -> Dict[str, Any]:
    inv = inventory(enabled_only=True)
    selected = _select_channels(inv["channels"], channel_numbers)
    status = tunarr_status(tunarr_url)
    result: Dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "mode": "live",
        "tunarr": status,
        "requested": [row["number"] for row in selected],
        "channels": [],
        "errors": [],
    }
    if not selected:
        result["ok"] = False
        result["errors"].append("No matching enabled channels")
        return result
    if not dry_run and not status.get("reachable"):
        result["ok"] = False
        result["errors"].append(status.get("error") or "Tunarr is unreachable")
        return result
    existing: Dict[str, Dict[str, Any]] = {}
    tunarr_channels: List[Dict[str, Any]] = []
    transcode_id = ""
    if status.get("reachable"):
        existing = _existing_remote_programs(tunarr_url)
        listed = _http_json(f"{tunarr_url.rstrip('/')}/api/channels")
        tunarr_channels = listed if isinstance(listed, list) else []
        if not dry_run:
            transcode_id = _default_transcode_config_id(tunarr_url)
    state = load_state()
    mappings = {
        str(item.get("streamtv_number")): item
        for item in state.get("mappings") or []
        if item.get("streamtv_number")
    }
    for row in selected:
        stream_url = (
            f"{lan_base_url()}/iptv/channel/{row['number']}.ts"
            if use_lan_url
            else row["remote_stream_url"]
        )
        summary: Dict[str, Any] = {
            "number": row["number"],
            "name": row["name"],
            "streamUrl": stream_url,
            "durationBehavior": "live",
            "provider": "raw",
        }
        try:
            payload = live_program_payload(
                title=f"StreamTV {row['number']} {row['name']}".strip(),
                stream_url=stream_url,
                thumbnail_url=row.get("thumbnail_url") or "",
            )
            ensured = _ensure_remote_program(
                tunarr_url=tunarr_url,
                existing=existing,
                payload=payload,
                dry_run=dry_run,
            )
            summary["remote_program_id"] = ensured.get("id")
            if dry_run:
                summary["dry_run"] = True
                result["channels"].append(summary)
                continue
            remote_id = ensured.get("id")
            if not remote_id:
                raise RuntimeError("remote program id missing")
            mapping = mappings.get(row["number"]) or {}
            existing_channel = _find_tunarr_channel(tunarr_channels, row["number"], mapping.get("tunarr_channel_id"))
            if not channel_is_owned(existing_channel, mapping):
                raise RuntimeError("Tunarr channel was not created by StreamTV; left unchanged")
            start_ms = int(time.time() * 1000)
            if existing_channel is None:
                created = _http_json(
                    f"{tunarr_url.rstrip('/')}/api/channels",
                    method="POST",
                    body=_new_channel_body(
                        number=row["number"],
                        name=row["name"],
                        thumbnail_url=row.get("thumbnail_url") or "",
                        transcode_config_id=transcode_id,
                        start_time_ms=start_ms,
                        stream_mode="hls_direct_v2",
                    ),
                )
                channel_id = (created or {}).get("id")
            else:
                channel_id = existing_channel.get("id")
            if not channel_id:
                raise RuntimeError("Tunarr channel id missing")
            _http_json(
                f"{tunarr_url.rstrip('/')}/api/channels/{channel_id}/programming",
                method="POST",
                body={
                    "type": "manual",
                    "lineup": [
                        {
                            "type": "content",
                            "id": remote_id,
                            "duration": DEFAULT_LIVE_DURATION_SEC * 1000,
                        }
                    ],
                },
            )
            mappings[row["number"]] = {
                "streamtv_number": row["number"],
                "streamtv_name": row["name"],
                "mode": "live",
                "tunarr_channel_id": channel_id,
                "tunarr_xmltv_channel_id": tunarr_xmltv_channel_id(row["number"]),
                "remote_program_id": remote_id,
                "stream_url": stream_url,
            }
            summary["published"] = True
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError, RuntimeError) as exc:
            result["ok"] = False
            result["errors"].append(f"{row['number']}: {exc}")
            summary["published"] = False
        result["channels"].append(summary)
    if not dry_run:
        state["mappings"] = [mappings[key] for key in sorted(mappings, key=_channel_sort_key)]
        state["tunarr_url"] = tunarr_url.rstrip("/")
        state["mode"] = "live"
        save_state(state)
    return result


def publish_origin_channels(
    *,
    tunarr_url: str = DEFAULT_TUNARR_URL,
    channel_numbers: Optional[Sequence[str]] = None,
    dry_run: bool = True,
    skip_busy: bool = False,
) -> Dict[str, Any]:
    inv = inventory(enabled_only=True)
    selected = _select_channels(inv["channels"], channel_numbers)
    status = tunarr_status(tunarr_url)
    result: Dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "mode": "origin",
        "tunarr": status,
        "requested": [row["number"] for row in selected],
        "channels": [],
        "errors": [],
        "skipped_busy": [],
    }
    if not selected:
        result["ok"] = False
        result["errors"].append("No matching enabled channels")
        return result
    if not dry_run and not status.get("reachable"):
        result["ok"] = False
        result["errors"].append(status.get("error") or "Tunarr is unreachable")
        return result

    db = SessionLocal()
    lineups: Dict[str, Dict[str, Any]] = {}
    access_cache = load_access_cache()
    try:
        for row in selected:
            channel = db.query(Channel).filter(Channel.number == row["number"]).first()
            if channel is None:
                result["ok"] = False
                result["errors"].append(f"{row['number']}: channel missing")
                continue
            lineup = build_channel_lineup(db, channel, access_cache=access_cache)
            lineup["inputs_key"] = lineup_inputs_key(db, channel)
            save_access_cache({k: v for k, v in access_cache.items() if v in {"open", "gated"}})
            lineups[row["number"]] = lineup
            summary = {
                "number": row["number"],
                "name": row["name"],
                "item_count": lineup["item_count"],
                "archive_direct": lineup["archive_direct"],
                "youtube": lineup["youtube"],
                "via_streamtv": lineup["via_streamtv"],
                "missing_durations": lineup["missing_durations"],
                "unsupported": lineup["unsupported"],
                "anchor": lineup["anchor"],
                "needs_transcode": lineup["needs_transcode"],
                "ok": lineup["ok"],
                "errors": lineup["errors"],
            }
            result["channels"].append(summary)
            if not lineup["ok"]:
                result["ok"] = False
                result["errors"].extend(f"{row['number']}: {err}" for err in lineup["errors"])
    finally:
        db.close()
        save_access_cache({k: v for k, v in access_cache.items() if v in {"open", "gated"}})

    if dry_run:
        return result

    tunarr_channels = _http_json(f"{tunarr_url.rstrip('/')}/api/channels")
    if not isinstance(tunarr_channels, list):
        result["ok"] = False
        result["errors"].append("Tunarr channel list was not an array")
        return result
    remotes = _existing_remote_programs(tunarr_url)
    transcode_id = _default_transcode_config_id(tunarr_url)
    state = load_state()
    mappings = {
        str(item.get("streamtv_number")): item
        for item in state.get("mappings") or []
        if item.get("streamtv_number")
    }
    selected_by_number = {row["number"]: row for row in selected}
    now_iso = utc_now_naive().isoformat(timespec="seconds")
    gated_map = load_gated_map()
    relay_rows: Dict[str, Dict[str, Any]] = {}
    published_numbers: List[str] = []

    for summary in result["channels"]:
        number = summary["number"]
        lineup = lineups.get(number)
        if lineup is None or not lineup.get("ok"):
            summary["published"] = False
            continue
        row = selected_by_number[number]
        existing_channel = _find_tunarr_channel(
            tunarr_channels, number, (mappings.get(number) or {}).get("tunarr_channel_id")
        )
        if not channel_is_owned(existing_channel, mappings.get(number)):
            result["ok"] = False
            result["errors"].append(
                f"{number}: Tunarr channel {existing_channel.get('id')} was not created by StreamTV; left unchanged"
            )
            summary["published"] = False
            continue
        if skip_busy and _channel_busy(existing_channel):
            summary["skipped_busy"] = True
            result["skipped_busy"].append(number)
            continue
        start_ms = naive_utc_to_ms(datetime.fromisoformat(lineup["anchor"]))
        stream_mode = _stream_mode_for(lineup, live=False)
        known_programs = {
            int(entry.get("media_item_id")): str(entry.get("program_id"))
            for entry in (mappings.get(number) or {}).get("items") or []
            if entry.get("media_item_id") is not None and entry.get("program_id")
        }
        try:
            live_url = f"{loopback_base_url()}/iptv/channel/{number}.ts"
            live_remote = remotes.get(live_url)
            program_ids: Dict[int, str] = {}
            lineup_body: List[Dict[str, Any]] = []
            for item in lineup["items"]:
                if item.get("empty"):
                    lineup_body.append(
                        {"type": "flex", "duration": int(item["duration_sec"]) * 1000}
                    )
                    continue
                payload = finite_program_payload(
                    title=item["title"],
                    stream_url=item["stream_url"],
                    duration_sec=item["duration_sec"],
                    provider=item["provider"],
                    thumbnail_url=row.get("thumbnail_url") or "",
                    quality_preference=item.get("quality_preference") or "",
                )
                ensured = _ensure_remote_program(
                    tunarr_url=tunarr_url,
                    existing=remotes,
                    payload=payload,
                    dry_run=False,
                    known_id=known_programs.get(int(item["media_item_id"])),
                )
                remote_id = ensured.get("id")
                if not remote_id:
                    raise RuntimeError(f"remote program missing for item {item['media_item_id']}")
                program_ids[item["media_item_id"]] = str(remote_id)
                lineup_body.append(
                    {
                        "type": "content",
                        "id": remote_id,
                        "duration": int(item["duration_sec"]) * 1000,
                    }
                )
            if existing_channel is None:
                created = _http_json(
                    f"{tunarr_url.rstrip('/')}/api/channels",
                    method="POST",
                    body=_new_channel_body(
                        number=number,
                        name=row["name"],
                        thumbnail_url=row.get("thumbnail_url") or "",
                        transcode_config_id=transcode_id,
                        start_time_ms=start_ms,
                        stream_mode=stream_mode,
                    ),
                )
                channel_id = (created or {}).get("id")
                if not channel_id:
                    tunarr_channels = _http_json(f"{tunarr_url.rstrip('/')}/api/channels") or []
                    existing_channel = _find_tunarr_channel(tunarr_channels, number)
                    channel_id = (existing_channel or {}).get("id")
                else:
                    tunarr_channels.append(created)
            else:
                channel_id = existing_channel.get("id")
                detail = _http_json(f"{tunarr_url.rstrip('/')}/api/channels/{channel_id}")
                if isinstance(detail, dict):
                    # Keep the operator's stream mode and quality profile.
                    _http_json(
                        f"{tunarr_url.rstrip('/')}/api/channels/{channel_id}",
                        method="PUT",
                        body=_channel_put_body(detail, start_ms),
                    )
            if not channel_id:
                raise RuntimeError("Tunarr channel id missing")
            _http_json(
                f"{tunarr_url.rstrip('/')}/api/channels/{channel_id}/programming",
                method="POST",
                body={"type": "manual", "lineup": lineup_body},
                timeout=PUBLISH_TIMEOUT_SEC,
            )
            if live_remote and live_remote.get("id"):
                _delete_remote_program(tunarr_url, str(live_remote["id"]))
                remotes.pop(live_url, None)
            mappings[number] = {
                "streamtv_number": number,
                "streamtv_name": row["name"],
                "mode": "origin",
                "tunarr_number": number,
                "tunarr_channel_id": channel_id,
                "tunarr_xmltv_channel_id": tunarr_xmltv_channel_id(number),
                "anchor": lineup["anchor"],
                "fingerprint": lineup["fingerprint"],
                "inputs_key": lineup.get("inputs_key"),
                "archive_direct": lineup["archive_direct"],
                "youtube": lineup["youtube"],
                "via_streamtv": lineup["via_streamtv"],
                "last_sync": now_iso,
                "items": [
                    {
                        "media_item_id": item["media_item_id"],
                        "title": item["title"],
                        "duration_sec": item["duration_sec"],
                        "stream_url": item.get("stream_url") or "",
                        "origin_url": item.get("origin_url") or "",
                        "kind": item.get("kind"),
                        "empty": bool(item.get("empty")),
                        "program_id": program_ids.get(item["media_item_id"]),
                    }
                    for item in lineup["items"]
                ],
            }
            gated_map.update(lineup.get("gated_updates") or {})
            relay_rows.update(relay_rows_for_lineup(lineup))
            published_numbers.append(number)
            summary["tunarr_channel_id"] = channel_id
            summary["published"] = True
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError, RuntimeError) as exc:
            result["ok"] = False
            result["errors"].append(f"{number}: {exc}")
            summary["published"] = False

    state["mappings"] = [mappings[key] for key in sorted(mappings, key=_channel_sort_key)]
    state["tunarr_url"] = tunarr_url.rstrip("/")
    state["mode"] = "origin"
    state["last_sync"] = now_iso
    save_state(state)
    save_gated_map(gated_map)
    if published_numbers:
        save_relay_items(relay_rows, replace_channels=published_numbers)
    prefetch_next_youtube(state.get("mappings") or [], tunarr_url)
    return result


def publish_channels(
    *,
    tunarr_url: str = DEFAULT_TUNARR_URL,
    channel_numbers: Optional[Sequence[str]] = None,
    dry_run: bool = True,
    use_lan_url: bool = False,
    mode: str = "origin",
    skip_busy: bool = False,
) -> Dict[str, Any]:
    with _publish_lock:
        if mode == "live":
            return publish_live_channels(
                tunarr_url=tunarr_url,
                channel_numbers=channel_numbers,
                dry_run=dry_run,
                use_lan_url=use_lan_url,
            )
        return publish_origin_channels(
            tunarr_url=tunarr_url,
            channel_numbers=channel_numbers,
            dry_run=dry_run,
            skip_busy=skip_busy,
        )


def sync_remote_programs(
    *,
    tunarr_url: str = DEFAULT_TUNARR_URL,
    channel_numbers: Optional[Sequence[str]] = None,
    dry_run: bool = True,
    use_lan_url: bool = False,
    mode: str = "origin",
) -> Dict[str, Any]:
    return publish_channels(
        tunarr_url=tunarr_url,
        channel_numbers=channel_numbers,
        dry_run=dry_run,
        use_lan_url=use_lan_url,
        mode=mode,
    )


def lineup_inputs_key(db: Session, channel: Channel) -> str:
    """Cheap signature of everything a lineup depends on, without rebuilding it.

    Covers the schedule file, the playout anchor, this channel's playlist rows
    and the media rows they point at. Collection edits are caught by the
    periodic full rebuild instead (see FULL_REBUILD_SEC).
    """
    from ..database.models import Playlist, PlaylistItem

    number = str(channel.number)
    schedule_file = ScheduleParser.find_schedule_file(number)
    try:
        sched = schedule_file.stat().st_mtime_ns if schedule_file else 0
    except OSError:
        sched = 0
    anchor = _anchor_for_channel(db, channel).isoformat(timespec="seconds")
    playlist_ids = [row[0] for row in db.query(Playlist.id).filter(Playlist.channel_id == channel.id).all()]
    rows: List[Any] = []
    if playlist_ids:
        rows = (
            db.query(PlaylistItem.id, MediaItem.id, MediaItem.duration, MediaItem.url)
            .join(MediaItem, MediaItem.id == PlaylistItem.media_item_id)
            .filter(PlaylistItem.playlist_id.in_(playlist_ids))
            .all()
        )
    digest = hashlib.sha1(repr(sorted(tuple(r) for r in rows)).encode()).hexdigest()[:16]
    return f"{sched}|{anchor}|{len(rows)}|{digest}"


YOUTUBE_PREFETCH_AHEAD_SEC = 15 * 60
YOUTUBE_PREFETCH_RETRY_SEC = 10 * 60
YOUTUBE_PREFETCH_TIMEOUT_SEC = 120
_YOUTUBE_ID = re.compile(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})")
PREFETCH_STATE_PATH = Path("data/addons/tunarr_youtube_prefetch.json")


def youtube_cache_dir() -> Path:
    return Path(config.cache.cache_directory).expanduser() / "youtube"


def next_uncached_youtube_url(
    mappings: Iterable[Dict[str, Any]],
    cache_dir: Path,
    now_ms: Optional[int] = None,
    skip: Iterable[str] = (),
) -> Optional[str]:
    """Watch URL of the soonest uncached YouTube item on air or starting within 15 minutes."""
    skipped = set(skip)
    now = int(time.time() * 1000) if now_ms is None else now_ms
    best: Optional[tuple[int, str]] = None
    for mapping in mappings:
        items = mapping.get("items") or []
        total = sum(int(item.get("duration_sec") or 0) for item in items)
        try:
            anchor_ms = naive_utc_to_ms(datetime.fromisoformat(str(mapping.get("anchor"))))
        except ValueError:
            continue
        if total <= 0 or not anchor_ms:
            continue
        offset = ((now - anchor_ms) // 1000) % total
        start = 0
        for item in items:
            duration = int(item.get("duration_sec") or 0)
            if str(item.get("kind") or "") == "youtube" and not item.get("empty"):
                url = str(item.get("origin_url") or item.get("stream_url") or "")
                match = _YOUTUBE_ID.search(url)
                video_id = match.group(1) if match else ""
                cached = bool(video_id) and (cache_dir / f"{video_id}.mp4").is_file()
                end = start + duration
                on_air = start <= offset < end
                ahead = 0 if on_air else ((start - offset) % total)
                if video_id and not cached and video_id not in skipped and ahead <= YOUTUBE_PREFETCH_AHEAD_SEC:
                    if best is None or ahead < best[0]:
                        best = (ahead, url)
            start += duration
    return best[1] if best else None


def watched_mappings(mappings: Iterable[Dict[str, Any]], tunarr_url: str) -> List[Dict[str, Any]]:
    """Mappings whose Tunarr channel has an open session."""
    try:
        sessions = _http_json(f"{tunarr_url.rstrip('/')}/api/sessions", timeout=PROBE_TIMEOUT_SEC)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.info("tunarr-remote: cannot list Tunarr sessions: %s", exc)
        return []
    if not isinstance(sessions, dict):
        return []
    return [m for m in mappings if sessions.get(str(m.get("tunarr_channel_id") or ""))]


def _prefetch_wrapper() -> Optional[Path]:
    override = os.environ.get("STREAMTV_TUNARR_YTDLP")
    candidates = [
        Path(override) if override else None,
        Path(__file__).resolve().parents[2] / "scripts" / "tunarr_yt_dlp.py",
        Path.home() / "bin" / "tunarr-yt-dlp",
    ]
    for path in candidates:
        if path is not None and path.is_file():
            return path
    return None


def prefetch_next_youtube(mappings: Iterable[Dict[str, Any]], tunarr_url: str = DEFAULT_TUNARR_URL) -> None:
    """Resolve the next uncached YouTube item on a watched channel shortly before it airs."""
    from ..youtube.request_budget import youtube_budget

    try:
        # Unwatched channels would spend the hourly allowance for nobody.
        mappings = watched_mappings(mappings, tunarr_url)
        if not mappings or not youtube_budget().background_available():
            return
        tried: Dict[str, float] = {}
        if PREFETCH_STATE_PATH.is_file():
            try:
                loaded = json.loads(PREFETCH_STATE_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    tried = {str(k): float(v) for k, v in (loaded.get("tried") or {}).items()}
            except (OSError, ValueError, AttributeError) as exc:
                logger.warning("YouTube prefetch state unreadable: %s", exc)
        now = time.time()
        tried = {k: v for k, v in tried.items() if now - v < YOUTUBE_PREFETCH_RETRY_SEC}
        url = next_uncached_youtube_url(list(mappings), youtube_cache_dir(), skip=tried)
        if not url:
            return
        match = _YOUTUBE_ID.search(url)
        video_id = match.group(1) if match else url
        wrapper = _prefetch_wrapper()
        if wrapper is None:
            return
        tried[video_id] = now
        _atomic_write_json(PREFETCH_STATE_PATH, {"id": video_id, "t": now, "url": url, "tried": tried})
        command = (
            [sys.executable, str(wrapper), "-g", "--", url]
            if wrapper.suffix == ".py"
            else [str(wrapper), "-g", "--", url]
        )
        # Resolving can take a minute; do not hold the publish lock meanwhile.
        threading.Thread(target=_run_prefetch, args=(command,), daemon=True).start()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        logger.warning("YouTube prefetch skipped: %s", exc)


def _run_prefetch(command: List[str]) -> None:
    try:
        subprocess.run(command, timeout=YOUTUBE_PREFETCH_TIMEOUT_SEC, capture_output=True, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("YouTube prefetch failed: %s", exc)


def relay_rows_for_mapping(
    mapping: Dict[str, Any], existing: Optional[Dict[str, Any]] = None
) -> Dict[str, Dict[str, Any]]:
    lineup = {
        "number": mapping.get("streamtv_number"),
        "anchor": mapping.get("anchor"),
        "items": mapping.get("items") or [],
        "total_duration_sec": sum(int(i.get("duration_sec") or 0) for i in mapping.get("items") or []),
    }
    # Mapping items do not store origin URLs; reuse the relay list already written.
    existing = load_relay_items().get("items") or {} if existing is None else existing
    rows = {}
    fresh = relay_rows_for_lineup(lineup)
    for key, row in fresh.items():
        prior = existing.get(key) or {}
        if prior.get("url"):
            row["url"] = prior["url"]
            rows[key] = row
    return rows


def full_sync_check(*, tunarr_url: Optional[str] = None) -> Dict[str, Any]:
    """Rebuild every lineup and republish only those whose fingerprint changed."""
    with _publish_lock:
        state = load_state()
        if (state.get("mode") or "origin") != "origin":
            return {"ok": True, "skipped": "live mode"}
        mappings = [row for row in state.get("mappings") or [] if row.get("mode") == "origin"]
        base = (tunarr_url or state.get("tunarr_url") or DEFAULT_TUNARR_URL).rstrip("/")
        db = SessionLocal()
        changed: List[str] = []
        try:
            for mapping in mappings:
                number = str(mapping.get("streamtv_number") or "")
                channel = db.query(Channel).filter(Channel.number == number).first()
                if channel is None:
                    continue
                lineup = build_channel_lineup(db, channel)
                if lineup.get("fingerprint") != mapping.get("fingerprint"):
                    changed.append(number)
        finally:
            db.close()
        if not changed:
            prefetch_next_youtube(mappings, base)
            return {"ok": True, "changed": [], "full": True}
    result = publish_channels(tunarr_url=base, channel_numbers=changed, dry_run=False, skip_busy=True)
    result["changed"] = changed
    result["full"] = True
    return result


def sync_changed_channels(*, tunarr_url: Optional[str] = None) -> Dict[str, Any]:
    with _publish_lock:
        state = load_state()
        if (state.get("mode") or "origin") != "origin":
            return {"ok": True, "skipped": "live mode"}
        mappings = [row for row in state.get("mappings") or [] if row.get("mode") == "origin"]
        if not mappings:
            return {"ok": True, "changed": []}
        base = (tunarr_url or state.get("tunarr_url") or DEFAULT_TUNARR_URL).rstrip("/")
        db = SessionLocal()
        changed: List[str] = []
        relay_rows: Dict[str, Dict[str, Any]] = {}
        existing_relay = load_relay_items().get("items") or {}
        state_dirty = False
        try:
            for mapping in mappings:
                number = str(mapping.get("streamtv_number") or "")
                channel = db.query(Channel).filter(Channel.number == number).first()
                if channel is None:
                    continue
                if lineup_inputs_key(db, channel) == mapping.get("inputs_key") and mapping.get("inputs_key"):
                    relay_rows.update(relay_rows_for_mapping(mapping, existing_relay))
                    continue
                lineup = build_channel_lineup(db, channel)
                if lineup.get("fingerprint") != mapping.get("fingerprint"):
                    changed.append(number)
                else:
                    mapping["inputs_key"] = lineup_inputs_key(db, channel)
                    state_dirty = True
                    relay_rows.update(relay_rows_for_lineup(lineup))
        finally:
            db.close()
        unchanged = [str(m.get("streamtv_number")) for m in mappings if str(m.get("streamtv_number")) not in changed]
        if relay_rows:
            save_relay_items(relay_rows, replace_channels=unchanged)
        prefetch_next_youtube(mappings, base)
        if not changed:
            if state_dirty:
                save_state(state)
            return {"ok": True, "changed": []}
        result = publish_origin_channels(
            tunarr_url=base,
            channel_numbers=changed,
            dry_run=False,
            skip_busy=True,
        )
        result["changed"] = changed
        return result


_DECIMAL_XMLTV_ID = re.compile(rb'"(C(\d+\.\d+)\.\d+(?:\.\d+)?\.tunarr\.com)"')


def rewrite_decimal_xmltv_ids(raw: bytes) -> bytes:
    """Give decimal channels an XMLTV id distinct from their integer parent."""
    def digit_checksum(number: str) -> int:
        return sum(ord(ch) for ch in number if ch.isdigit())

    def swap(match: "Any") -> bytes:
        number = match.group(2).decode()
        return b'"C' + number.encode() + b"." + str(digit_checksum(number)).encode() + b'.tunarr.com"'

    return _DECIMAL_XMLTV_ID.sub(swap, raw)


def addon_xmltv(*, tunarr_url: Optional[str] = None) -> str:
    state = load_state()
    base = (tunarr_url or state.get("tunarr_url") or DEFAULT_TUNARR_URL).rstrip("/")
    raw = _http_bytes(
        f"{base}/api/xmltv.xml",
        timeout=60,
        accept="application/xml,text/xml,*/*",
    )
    return rewrite_decimal_xmltv_ids(raw).decode("utf-8")


FULL_REBUILD_SEC = 900


async def schedule_sync_loop() -> None:
    import asyncio

    last_full = time.monotonic()
    while True:
        await asyncio.sleep(SYNC_INTERVAL_SEC)
        try:
            if time.monotonic() - last_full >= FULL_REBUILD_SEC:
                last_full = time.monotonic()
                await asyncio.to_thread(full_sync_check)
            else:
                await asyncio.to_thread(sync_changed_channels)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tunarr-remote: schedule sync failed: %s", exc)
