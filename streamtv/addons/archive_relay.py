"""Archive and cached-YouTube relay for Tunarr.

Runs as its own process (LaunchAgent ``com.streamtv.archive-relay``) on a
loopback port, separate from the StreamTV server. It reads its item list from
``data/addons/tunarr_relay_items.json``, which the Tunarr add-on writes, so a
StreamTV restart does not interrupt playback.

For each Archive item the relay:
- picks one byte source (the original, or a verified ``.ia.mp4``) and keeps it,
- caches the MP4 index header (``moov``) on disk and serves it locally,
- streams everything else from Archive, resuming from the same byte if the
  Archive connection drops,
- serves a cleaned local copy instead when one exists (short clips whose
  caption data breaks the hardware encoder).

A failed fetch never marks an item dead. Cookies go only to archive.org hosts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from ..utils.ca_bundle import ensure_ca_bundle, tls_context

logger = logging.getLogger("archive_relay")

DEFAULT_PORT = 8412
LISTEN_HOST = "127.0.0.1"
ITEMS_FILE = "tunarr_relay_items.json"
CHUNK_BYTES = 256 * 1024
UPSTREAM_TIMEOUT_SEC = 20
# Some Archive servers cap each connection near 100 KiB/s; several ranges in
# parallel add up to a playable rate.
PARALLEL_READS = 16
PARALLEL_CHUNK_BYTES = 512 * 1024
FIRST_CHUNK_BYTES = 64 * 1024
SLOW_SAMPLE_SEC = 0.5
MIN_STREAM_RATE = 1024 * 1024
STREAM_RATE_HEADROOM = 3
SLOW_HOST_TTL_SEC = 1800
RATE_SAMPLE_BYTES = 2 * 1024 * 1024
RESUME_ATTEMPTS = 4
HEADER_PROBE_BYTES = 64 * 1024
# Media bytes players read while probing a file.
PROBE_FRONT_BYTES = 4 * 1024 * 1024
PROBE_TAIL_BYTES = 512 * 1024
# Largest real indexes seen are ~40 MB; anything far above that is a malformed file.
MAX_HEADER_BYTES = 128 * 1024 * 1024
HEADER_ATOMS = {b"ftyp", b"moov", b"free", b"skip", b"wide", b"uuid", b"pdin", b"meta"}
RESOLVE_TTL_SEC = 1800
MAX_ATOM_WALK = 64
PRIME_INTERVAL_SEC = 300
PRIME_WORKERS = 2
PRIME_YIELD_SEC = 30
LONG_ITEM_SEC = 7200
CLEAN_MAX_DURATION_SEC = 300
CLEAN_RETRY_SEC = 6 * 3600
CLEAN_CAP_BYTES = 2 * 1024**3
CLEAN_HOLD_SEC = 600
SOURCE_RECHECK_SEC = 7 * 24 * 3600
SAME_SIZE_TOLERANCE = 0.01
DURATION_TOLERANCE_SEC = 0.5
EVICT_LOW_WATER = 0.9
# Players open a file several times per tune; keep recent headers off the disk.
HEADER_MEMORY_BYTES = 512 * 1024 * 1024
TOUCH_INTERVAL_SEC = 300
COOKIE_TTL_SEC = 60
ITEMS_CHECK_SEC = 5
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
ARCHIVE_HOST_SUFFIXES = (".archive.org",)
YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
PASSTHROUGH_HEADERS = ("ETag", "Last-Modified")


def relay_base_url(port: int = DEFAULT_PORT) -> str:
    return f"http://{LISTEN_HOST}:{int(port)}"


def relay_item_url(media_item_id: int, port: int = DEFAULT_PORT) -> str:
    return f"{relay_base_url(port)}/item/{int(media_item_id)}"


def relay_youtube_url(video_id: str, port: int = DEFAULT_PORT) -> str:
    return f"{relay_base_url(port)}/youtube/{video_id}.mp4"


def is_archive_host(host: str) -> bool:
    host = (host or "").lower().split(":", 1)[0]
    return host == "archive.org" or host.endswith(ARCHIVE_HOST_SUFFIXES)


# --------------------------------------------------------------------- items


@dataclass
class RelayItem:
    media_item_id: int
    url: str
    duration_sec: int = 0
    prime: bool = False
    ahead_sec: int = 0

    @property
    def key(self) -> str:
        return hashlib.sha1(self.url.encode("utf-8")).hexdigest()[:20]


class ItemStore:
    """Item list written by the add-on; reloaded when the file changes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._mtime = -1.0
        self._checked = 0.0
        self._items: Dict[int, RelayItem] = {}

    def _reload(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self._mtime:
            return
        items: Dict[int, RelayItem] = {}
        if mtime:
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("relay: item list unreadable: %s", exc)
                return
            for raw_id, row in (payload.get("items") or {}).items():
                try:
                    item_id = int(raw_id)
                    url = str(row["url"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not is_archive_host(urlparse(url).hostname or ""):
                    continue
                items[item_id] = RelayItem(
                    media_item_id=item_id,
                    url=url,
                    duration_sec=int(row.get("duration_sec") or 0),
                    prime=bool(row.get("prime")),
                    ahead_sec=int(row.get("ahead_sec") or 0),
                )
        self._items = items
        self._mtime = mtime

    def get(self, media_item_id: int) -> Optional[RelayItem]:
        with self._lock:
            now = time.monotonic()
            if int(media_item_id) not in self._items or now - self._checked >= ITEMS_CHECK_SEC:
                self._reload()
                self._checked = now
            return self._items.get(int(media_item_id))

    def all(self) -> List[RelayItem]:
        with self._lock:
            self._reload()
            return list(self._items.values())


# ------------------------------------------------------------------ upstream


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


@dataclass
class UpstreamInfo:
    final_url: str
    size: int
    headers: Dict[str, str] = field(default_factory=dict)


TLS_CONTEXT = tls_context()


class ArchiveFetcher:
    """Range reads from Archive with cookies sent only to archive.org hosts."""

    def __init__(self, cookie_header: Optional[Callable[[], Optional[str]]] = None) -> None:
        self._cookie_header = cookie_header
        self._opener = build_opener(_NoRedirect, HTTPSHandler(context=TLS_CONTEXT))

    def _headers(self, url: str, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {"User-Agent": "StreamTV-archive-relay/1.0"}
        if extra:
            headers.update(extra)
        if self._cookie_header and is_archive_host(urlparse(url).hostname or ""):
            cookie = self._cookie_header()
            if cookie:
                headers["Cookie"] = cookie
        return headers

    def resolve(self, url: str) -> UpstreamInfo:
        """Follow Archive redirects by hand so cookies never reach other hosts."""
        current = url
        for _ in range(8):
            req = Request(current, headers=self._headers(current, {"Range": "bytes=0-0"}))
            try:
                resp = self._opener.open(req, timeout=UPSTREAM_TIMEOUT_SEC)
            except HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location")
                    if not location:
                        raise
                    current = _join(current, location)
                    continue
                raise
            with resp:
                status = getattr(resp, "status", 200)
                if status in (301, 302, 303, 307, 308):
                    current = _join(current, resp.headers.get("Location") or "")
                    continue
                size = _size_from_headers(resp.headers)
                kept = {h: resp.headers.get(h) for h in PASSTHROUGH_HEADERS if resp.headers.get(h)}
                return UpstreamInfo(final_url=current, size=size, headers=kept)
        raise URLError("too many Archive redirects")

    def open_url(self, url: str):
        return self._opener.open(
            Request(url, headers=self._headers(url)), timeout=UPSTREAM_TIMEOUT_SEC
        )

    def open_range(self, url: str, start: int, end: Optional[int]):
        spec = f"bytes={start}-" + ("" if end is None else str(end))
        req = Request(url, headers=self._headers(url, {"Range": spec}))
        resp = self._opener.open(req, timeout=UPSTREAM_TIMEOUT_SEC)
        if start > 0 and getattr(resp, "status", 206) != 206:
            resp.close()
            raise OSError("Archive ignored the byte range")
        return resp

    def read_range(self, url: str, start: int, end: int) -> bytes:
        with self.open_range(url, start, end) as resp:
            return resp.read(end - start + 1)


def _join(base: str, location: str) -> str:
    from urllib.parse import urljoin

    return urljoin(base, location)


def _size_from_headers(headers: Any) -> int:
    content_range = headers.get("Content-Range") or ""
    if "/" in content_range:
        total = content_range.rsplit("/", 1)[-1]
        if total.isdigit():
            return int(total)
    length = headers.get("Content-Length")
    return int(length) if length and str(length).isdigit() else 0


# ---------------------------------------------------------------- mp4 layout


@dataclass
class Mp4Layout:
    size: int
    spans: List[Tuple[int, int]]  # byte ranges (inclusive) cached on disk: header atoms
    upstream: Optional[str] = None  # resolved Archive server, reused across restarts


def walk_mp4_header(read: Callable[[int, int], bytes], size: int) -> List[Tuple[int, int]]:
    """Byte spans a player needs before media: the known top-level header atoms.

    ``read(start, end)`` returns those bytes. Works for index-at-front and
    index-at-end files alike.
    """
    spans: List[Tuple[int, int]] = []
    offset = 0
    for _ in range(MAX_ATOM_WALK):
        if offset + 8 > size:
            break
        head = read(offset, min(offset + 15, size - 1))
        if len(head) < 8:
            break
        atom_size, atom_type = struct.unpack(">I4s", head[:8])
        header_len = 8
        if atom_size == 1:
            if len(head) < 16:
                break
            atom_size = struct.unpack(">Q", head[8:16])[0]
            header_len = 16
        elif atom_size == 0:
            atom_size = size - offset
        if atom_size < header_len or (atom_type != b"mdat" and atom_type not in HEADER_ATOMS):
            break
        if atom_type != b"mdat":
            end = min(offset + atom_size, size) - 1
            if spans and spans[-1][1] + 1 == offset:
                spans[-1] = (spans[-1][0], end)
            else:
                spans.append((offset, end))
        offset += atom_size
    if sum(b - a + 1 for a, b in spans) > MAX_HEADER_BYTES:
        return []
    return spans


def with_probe_bytes(spans: List[Tuple[int, int]], size: int, front: int = PROBE_FRONT_BYTES) -> List[Tuple[int, int]]:
    """Add the media bytes players read while probing, so probes stay on disk.

    Files that are not MP4 (some uploads are MPEG-TS named ``.mp4``) also get
    their tail, which players read to find the duration.
    """
    if size <= 0:
        return spans
    front_end = spans[0][1] if spans and spans[0][0] == 0 else -1
    wanted = [*spans, (0, min(size - 1, front_end + front))]
    if not spans and front == PROBE_FRONT_BYTES:
        wanted.append((max(0, size - PROBE_TAIL_BYTES), size - 1))
    merged: List[Tuple[int, int]] = []
    for a, b in sorted(wanted):
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def has_probe_bytes(layout: Mp4Layout) -> bool:
    return bool(layout.spans) and layout.spans[0][0] == 0 and layout.spans[0][1] >= min(layout.size, PROBE_FRONT_BYTES) - 1


class BufferedReader:
    """Reads Archive ranges in large blocks so the atom walk needs few requests."""

    def __init__(self, read: Callable[[int, int], bytes], size: int) -> None:
        self._read = read
        self._size = size
        self._blocks: List[Tuple[int, bytes]] = []

    def __call__(self, start: int, end: int) -> bytes:
        for base, block in self._blocks:
            if base <= start and end < base + len(block):
                return block[start - base : end - base + 1]
        stop = min(self._size - 1, max(end, start + HEADER_PROBE_BYTES - 1))
        block = self._read(start, stop)
        self._blocks.append((start, block))
        return block[: end - start + 1]


# --------------------------------------------------------------- header cache


class HeaderCache:
    """On-disk copies of MP4 header atoms, capped in size with LRU eviction."""

    def __init__(self, root: Path, cap_bytes: int) -> None:
        self.root = root
        self.cap_bytes = int(cap_bytes)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._memory: "OrderedDict[str, Tuple[Mp4Layout, bytes]]" = OrderedDict()
        self._memory_lock = threading.Lock()
        self._total: Optional[int] = None

    def _paths(self, key: str) -> Tuple[Path, Path]:
        return self.root / f"{key}.json", self.root / f"{key}.bin"

    def _remember(self, key: str, entry: Tuple[Mp4Layout, bytes]) -> None:
        with self._memory_lock:
            self._memory[key] = entry
            self._memory.move_to_end(key)
            total = sum(len(data) for _, data in self._memory.values())
            while total > HEADER_MEMORY_BYTES and len(self._memory) > 1:
                _, (_, dropped) = self._memory.popitem(last=False)
                total -= len(dropped)

    def load(self, key: str, remember: bool = True) -> Optional[Tuple[Mp4Layout, bytes]]:
        with self._memory_lock:
            hit = self._memory.get(key)
            if hit is not None:
                self._memory.move_to_end(key)
                return hit
        meta_path, data_path = self._paths(key)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if data_path.stat().st_size > MAX_HEADER_BYTES + PROBE_FRONT_BYTES + PROBE_TAIL_BYTES:
                meta_path.unlink()
                data_path.unlink()
                return None
            data = data_path.read_bytes()
            spans = [(int(a), int(b)) for a, b in meta.get("spans") or []]
            if sum(b - a + 1 for a, b in spans) != len(data):
                return None
            if time.time() - meta_path.stat().st_mtime > TOUCH_INTERVAL_SEC:
                os.utime(meta_path, None)
        except (OSError, ValueError):
            return None
        entry = (Mp4Layout(size=int(meta["size"]), spans=spans, upstream=meta.get("upstream")), data)
        if remember:
            self._remember(key, entry)
        return entry

    def store(self, key: str, layout: Mp4Layout, data: bytes, remember: bool = True) -> None:
        meta_path, data_path = self._paths(key)
        try:
            previous = data_path.stat().st_size
        except OSError:
            previous = 0
        tmp = data_path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(data_path)
        with self._lock:
            if self._total is not None:
                self._total += len(data) - previous
        self.write_meta(key, layout)
        if remember or key in self._memory:
            self._remember(key, (layout, data))
        self.evict_if_needed()

    def write_meta(self, key: str, layout: Mp4Layout) -> None:
        meta_path, _ = self._paths(key)
        meta = {"size": layout.size, "spans": layout.spans, "upstream": layout.upstream}
        tmp = meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(meta) + "\n", encoding="utf-8")
        tmp.replace(meta_path)

    def size_bytes(self) -> int:
        with self._lock:
            if self._total is None:
                self._total = self._scan_bytes()
            return self._total

    def _scan_bytes(self) -> int:
        total = 0
        for path in self.root.glob("*.bin"):
            try:
                total += path.stat().st_size
            except OSError:
                continue
        return total

    def evict_if_needed(self) -> int:
        if self.size_bytes() <= self.cap_bytes:
            return 0
        with self._lock:
            entries = []
            total = 0
            for meta in self.root.glob("*.json"):
                data = meta.with_suffix(".bin")
                try:
                    size = data.stat().st_size
                    entries.append((meta.stat().st_mtime, meta, data, size))
                except OSError:
                    continue
                total += size
            if total <= self.cap_bytes:
                self._total = total
                return 0
            removed = 0
            target = int(self.cap_bytes * EVICT_LOW_WATER)
            for _, meta, data, size in sorted(entries):
                if total <= target:
                    break
                for path in (meta, data):
                    try:
                        path.unlink()
                    except OSError:
                        pass
                with self._memory_lock:
                    self._memory.pop(meta.stem, None)
                total -= size
                removed += 1
            self._total = total
            return removed


def span_slice(layout: Mp4Layout, data: bytes, start: int, end: int) -> Optional[bytes]:
    """Cached bytes for [start, end] when one cached span covers it fully."""
    cursor = 0
    for a, b in layout.spans:
        length = b - a + 1
        if a <= start and end <= b:
            offset = cursor + (start - a)
            return data[offset : offset + (end - start + 1)]
        cursor += length
    return None


# ------------------------------------------------------------------- sources


def _archive_key(url: str) -> Optional[Tuple[str, str]]:
    parts = [p for p in unquote(urlparse(url).path or "").strip("/").split("/") if p]
    for marker in ("download", "items"):
        if marker in parts:
            i = parts.index(marker)
            if len(parts) > i + 2:
                return parts[i + 1], "/".join(parts[i + 2 :])
    return None


def _derivative_name(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0] if "." in filename.rsplit("/", 1)[-1] else filename
    return f"{stem}.ia.mp4"


def _codec_family(row: Dict[str, Any]) -> str:
    text = f"{row.get('format') or ''} {row.get('name') or ''}".lower()
    for family in ("h.264", "h264", "mpeg4", "hevc", "h.265", "vp9"):
        if family in text:
            return "h264" if family in ("h.264", "h264") else family
    return ""


def _derivative_url(url: str, derivative: str) -> str:
    parsed = urlparse(url)
    segments = parsed.path.split("/")
    tail = len((_archive_key(url) or ("", ""))[1].split("/"))
    rebuilt = "/".join(segments[:-tail] + [quote(p, safe="") for p in derivative.split("/")])
    return parsed._replace(path=rebuilt).geturl()


def _num(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def choose_source(
    url: str,
    files: Dict[str, Dict[str, Any]],
    verified: Optional[Callable[[str], bool]] = None,
) -> Tuple[str, str]:
    """Pick the original or the ``.ia.mp4`` for ``url`` from Archive metadata.

    Same-size derivatives with the same resolution and duration are used even
    for HD originals, because they only move the index to the front. Smaller
    derivatives are used only when the existing verified selector approved them.
    """
    key = _archive_key(url)
    if key is None or key[1].lower().endswith(".ia.mp4"):
        return url, "original"
    filename = key[1]
    lower = {name.lower(): row for name, row in files.items()}
    orig = files.get(filename) or lower.get(filename.lower())
    der = files.get(_derivative_name(filename)) or lower.get(_derivative_name(filename).lower())
    if orig is None or der is None:
        return url, "original"
    o_len, d_len = _num(orig.get("length")), _num(der.get("length"))
    if o_len is None or d_len is None or abs(o_len - d_len) > DURATION_TOLERANCE_SEC:
        return url, "original"
    o_size, d_size = _num(orig.get("size")), _num(der.get("size"))
    same_picture = (
        str(orig.get("width") or "") == str(der.get("width") or "")
        and str(orig.get("height") or "") == str(der.get("height") or "")
        and bool(orig.get("height"))
        and _codec_family(orig) == _codec_family(der)
        and bool(_codec_family(orig))
    )
    same_size = (
        o_size is not None
        and d_size is not None
        and o_size > 0
        and abs(d_size - o_size) <= o_size * SAME_SIZE_TOLERANCE
    )
    if not ((same_size and same_picture) or (verified is not None and verified(url))):
        return url, "original"
    return _derivative_url(url, str(der.get("name"))), "derivative"


class SourceChooser:
    """Remembers the chosen byte source per item so playback never switches mid-file."""

    def __init__(
        self,
        state_path: Path,
        metadata_fetch: Callable[[str], Optional[Dict[str, Dict[str, Any]]]],
        verified: Optional[Callable[[str], bool]] = None,
    ) -> None:
        self.state_path = state_path
        self._fetch = metadata_fetch
        self._verified = verified
        self._lock = threading.Lock()
        self._state: Dict[str, Dict[str, Any]] = {}
        try:
            payload = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                self._state = payload
        except (OSError, json.JSONDecodeError):
            pass

    def source_for(self, item: RelayItem) -> str:
        now = time.time()
        with self._lock:
            row = self._state.get(item.key)
            if row and now - float(row.get("decided_at") or 0) < SOURCE_RECHECK_SEC:
                return str(row["url"])
        key = _archive_key(item.url)
        chosen, reason = item.url, "original"
        if key is not None:
            files = self._fetch(key[0])
            if files is None:
                # Metadata uncertain: keep the original and decide again later.
                return item.url
            chosen, reason = choose_source(item.url, files, self._verified)
        with self._lock:
            self._state[item.key] = {"url": chosen, "reason": reason, "decided_at": now}
            self._save()
        return chosen

    def fall_back(self, item: RelayItem) -> str:
        with self._lock:
            self._state[item.key] = {"url": item.url, "reason": "fallback", "decided_at": time.time()}
            self._save()
        return item.url

    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._state, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            logger.warning("relay: cannot save source choices: %s", exc)


# -------------------------------------------------------------- clip cleaning


class ClipCleaner:
    """Stream-copies short clips with malformed caption SEI removed.

    The copy keeps the source codecs, so Tunarr sees the same streams. Output
    goes to ``clean_dir``; failures are retried after ``CLEAN_RETRY_SEC``.
    """

    def __init__(self, clean_dir: Path, ffmpeg: str, bsf: str) -> None:
        self.clean_dir = clean_dir
        self.ffmpeg = ffmpeg
        self.bsf = bsf
        self.clean_dir.mkdir(parents=True, exist_ok=True)
        self._failed: Dict[str, float] = {}
        self._streamed: Dict[str, float] = {}
        self._lock = threading.Lock()

    def for_playback(self, item: RelayItem) -> Optional[Path]:
        """Cleaned copy for a request, never swapping files under a running stream."""
        now = time.time()
        with self._lock:
            last = self._streamed.get(item.key)
            if last is not None and now - last < CLEAN_HOLD_SEC:
                self._streamed[item.key] = now
                return None
            path = self.ready(item)
            if path is None:
                self._streamed[item.key] = now
            return path

    def clean_path(self, item: RelayItem) -> Path:
        return self.clean_dir / f"{item.key}.mp4"

    def ready(self, item: RelayItem) -> Optional[Path]:
        if not 0 < item.duration_sec <= CLEAN_MAX_DURATION_SEC:
            return None
        path = self.clean_path(item)
        try:
            return path if path.stat().st_size > 0 else None
        except OSError:
            return None

    def _trim(self) -> None:
        """Drop the oldest cleaned copies once the folder passes its cap."""
        files = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in self.clean_dir.glob("*.mp4") if not p.name.startswith("."))
        total = sum(size for _, size, _ in files)
        for _, size, path in files:
            if total <= CLEAN_CAP_BYTES:
                break
            path.unlink(missing_ok=True)
            total -= size

    def ensure(self, item: RelayItem, source_url: str, fetch_to: Callable[[str, Path], bool]) -> None:
        if self.ready(item) is not None or not 0 < item.duration_sec <= CLEAN_MAX_DURATION_SEC:
            return
        with self._lock:
            last = self._failed.get(item.key, 0.0)
            if time.time() - last < CLEAN_RETRY_SEC:
                return
        self._trim()
        raw = self.clean_dir / f".{item.key}.src"
        out = self.clean_dir / f".{item.key}.tmp.mp4"
        ok = False
        try:
            if fetch_to(source_url, raw):
                cmd = [
                    self.ffmpeg, "-nostdin", "-y", "-loglevel", "error",
                    "-i", str(raw), "-map", "0", "-c", "copy",
                    "-bsf:v", self.bsf, "-movflags", "+faststart", str(out),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
                ok = proc.returncode == 0 and out.is_file() and out.stat().st_size > 0
                if ok:
                    out.replace(self.clean_path(item))
                else:
                    logger.warning("relay: clip clean failed for item %s: %s", item.media_item_id, proc.stderr[-300:])
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("relay: clip clean error for item %s: %s", item.media_item_id, exc)
        finally:
            for path in (raw, out):
                try:
                    path.unlink()
                except OSError:
                    pass
            if not ok:
                with self._lock:
                    self._failed[item.key] = time.time()


# --------------------------------------------------------------------- relay


class Relay:
    def __init__(
        self,
        *,
        items: ItemStore,
        cache: HeaderCache,
        fetcher: ArchiveFetcher,
        chooser: SourceChooser,
        youtube_dir: Path,
        cleaner: Optional[ClipCleaner] = None,
    ) -> None:
        self.items = items
        self.cache = cache
        self.fetcher = fetcher
        self.chooser = chooser
        self.youtube_dir = youtube_dir
        self.cleaner = cleaner
        self._resolved: Dict[str, Tuple[str, UpstreamInfo, float]] = {}
        self._locks: Dict[str, threading.Lock] = {}
        self._slow_hosts: Dict[str, float] = {}
        self._sampled: set[str] = set()
        self.last_request = 0.0
        self._guard = threading.Lock()

    def is_slow(self, url: str) -> bool:
        return time.time() - self._slow_hosts.get(urlparse(url).netloc, 0.0) < SLOW_HOST_TTL_SEC

    def mark_slow(self, url: str) -> None:
        host = urlparse(url).netloc
        if not self.is_slow(url):
            logger.info("relay: %s is slow; reading in parallel", host)
        self._slow_hosts[host] = time.time()

    def sample_rate(self, item: RelayItem, info: UpstreamInfo) -> None:
        """Notice a slow Archive server before anyone tunes to it."""
        host = urlparse(info.final_url).netloc
        if host in self._sampled or info.size <= RATE_SAMPLE_BYTES:
            return
        self._sampled.add(host)
        start = info.size // 2
        began = time.monotonic()
        try:
            with self.fetcher.open_range(info.final_url, start, start + RATE_SAMPLE_BYTES - 1) as resp:
                began = time.monotonic()
                got = 0
                while time.monotonic() - began < SLOW_SAMPLE_SEC * 2:
                    chunk = resp.read1(CHUNK_BYTES)
                    if not chunk:
                        break
                    got += len(chunk)
        except (OSError, HTTPException) as exc:
            logger.debug("relay: rate sample failed for %s: %s", host, exc)
            return
        took = time.monotonic() - began
        if took >= SLOW_SAMPLE_SEC and got / took < stream_rate_needed(item, info.size):
            self.mark_slow(info.final_url)

    def read_parallel(self, url: str, start: int, end: int) -> bytes:
        """Read [start, end] as several ranges at once."""
        pieces = [(a, min(end, a + PARALLEL_CHUNK_BYTES - 1)) for a in range(start, end + 1, PARALLEL_CHUNK_BYTES)]
        if len(pieces) == 1:
            return self.fetcher.read_range(url, start, end)
        with ThreadPoolExecutor(max_workers=PARALLEL_READS // 2) as pool:
            return b"".join(pool.map(lambda piece: self.fetcher.read_range(url, *piece), pieces))

    def _item_lock(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def resolve(self, item: RelayItem, source_url: str) -> UpstreamInfo:
        cached = self._resolved.get(item.key)
        if cached and cached[0] == source_url and time.time() - cached[2] < RESOLVE_TTL_SEC:
            return cached[1]
        info = self.fetcher.resolve(source_url)
        self._resolved[item.key] = (source_url, info, time.time())
        return info

    def header(self, item: RelayItem, remember: bool = True) -> Optional[Tuple[str, UpstreamInfo, Mp4Layout, bytes]]:
        """Return (source_url, upstream, layout, header bytes), priming the cache if needed."""
        source_url = self.chooser.source_for(item)
        cache_key = item.key + ("d" if source_url != item.url else "")
        loaded = self.cache.load(cache_key, remember)
        if loaded and loaded[0].upstream:
            # Serve the index from disk now; the media read refreshes a stale server.
            known = self._resolved.get(item.key)
            if known and known[0] == source_url:
                info = known[1]
            else:
                info = UpstreamInfo(final_url=loaded[0].upstream, size=loaded[0].size)
                self._resolved[item.key] = (source_url, info, time.time())
            if info.size == loaded[0].size:
                return source_url, info, loaded[0], loaded[1]
        for attempt in range(2):
            try:
                info = self.resolve(item, source_url)
                break
            except (HTTPError, URLError, OSError) as exc:
                logger.warning("relay: resolve failed for item %s (%s): %s", item.media_item_id, source_url, exc)
                if attempt == 0 and source_url != item.url:
                    source_url = self.chooser.fall_back(item)
                    continue
                return None
        loaded = self.cache.load(item.key + ("d" if source_url != item.url else ""), remember)
        cache_key = item.key + ("d" if source_url != item.url else "")
        if loaded and loaded[0].size == info.size:
            if not loaded[0].upstream:
                loaded[0].upstream = info.final_url
                self.cache.write_meta(cache_key, loaded[0])
            return source_url, info, loaded[0], loaded[1]
        with self._item_lock(item.key):
            loaded = self.cache.load(cache_key, remember)
            if loaded and loaded[0].size == info.size:
                return source_url, info, loaded[0], loaded[1]
            reader = BufferedReader(lambda a, b: self.fetcher.read_range(info.final_url, a, b), info.size)
            try:
                walked = walk_mp4_header(reader, info.size)
                # Only a little extra here; the primer adds the full probe window.
                spans = with_probe_bytes(walked, info.size, HEADER_PROBE_BYTES)
                data = b"".join(
                    self.read_parallel(info.final_url, a, b) if b - a >= PARALLEL_CHUNK_BYTES else reader(a, b)
                    for a, b in spans
                )
            except (HTTPError, URLError, OSError, HTTPException) as exc:
                logger.warning("relay: header read failed for item %s: %s", item.media_item_id, exc)
                return source_url, info, Mp4Layout(size=info.size, spans=[]), b""
            if len(data) != sum(b - a + 1 for a, b in spans):
                logger.warning("relay: short header read for item %s", item.media_item_id)
                return source_url, info, Mp4Layout(size=info.size, spans=[]), b""
            layout = Mp4Layout(size=info.size, spans=spans, upstream=info.final_url)
            if spans:
                self.cache.store(cache_key, layout, data, remember)
            return source_url, info, layout, data

    def add_probe_bytes(self, item: RelayItem, source_url: str, info: UpstreamInfo, layout: Mp4Layout, data: bytes) -> None:
        """Extend an older cache entry with the bytes players probe."""
        if not layout.spans or has_probe_bytes(layout):
            return
        spans = with_probe_bytes(layout.spans, layout.size)
        if layout.spans == [(0, HEADER_PROBE_BYTES - 1)]:
            spans = with_probe_bytes([], layout.size)
        out = bytearray()
        for a, b in spans:
            pos = a
            while pos <= b:
                cached = span_slice(layout, data, pos, min(b, _span_end(layout, pos)))
                if cached:
                    out += cached
                    pos += len(cached)
                    continue
                stop = min(b, _next_span_start(layout, pos) - 1)
                out += self.read_parallel(info.final_url, pos, stop)
                pos = stop + 1
        if len(out) == sum(b - a + 1 for a, b in spans):
            cache_key = item.key + ("d" if source_url != item.url else "")
            self.cache.store(
                cache_key, Mp4Layout(size=layout.size, spans=spans, upstream=info.final_url), bytes(out), item.ahead_sec <= 0
            )

    def reresolve(self, item: RelayItem, info: UpstreamInfo) -> None:
        """Point ``info`` at a freshly resolved Archive server for the same file."""
        known = self._resolved.get(item.key)
        if not known:
            return
        self._resolved.pop(item.key, None)
        fresh = self.resolve(item, known[0])
        if fresh.size == info.size:
            info.final_url = fresh.final_url
            self._resolved[item.key] = (known[0], info, time.time())

    def download_to(self, url: str, dest: Path) -> bool:
        try:
            info = self.fetcher.resolve(url)
            with self.fetcher.open_range(info.final_url, 0, None) as resp, open(dest, "wb") as fh:
                shutil.copyfileobj(resp, fh, CHUNK_BYTES)
            return dest.stat().st_size == info.size or info.size == 0
        except (HTTPError, URLError, OSError) as exc:
            logger.warning("relay: download failed %s: %s", url, exc)
            return False


def parse_range(header: Optional[str], size: int) -> Optional[Tuple[int, int]]:
    """Return inclusive (start, end); None for no/invalid range; (-1, -1) if unsatisfiable."""
    if not header:
        return None
    match = RANGE_RE.match(header.strip())
    if not match:
        return None
    first, last = match.group(1), match.group(2)
    if not first and not last:
        return None
    if not first:
        length = int(last)
        if length <= 0:
            return (-1, -1)
        return (max(0, size - length), size - 1)
    start = int(first)
    end = int(last) if last else size - 1
    if start >= size or end < start:
        return (-1, -1)
    return (start, min(end, size - 1))


class RelayHandler(BaseHTTPRequestHandler):
    relay: Relay
    protocol_version = "HTTP/1.1"
    server_version = "StreamTVArchiveRelay/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.debug("relay: " + fmt, *args)

    def _loopback(self) -> bool:
        return (self.client_address[0] if self.client_address else "") in LOOPBACK_HOSTS

    def do_HEAD(self) -> None:  # noqa: N802
        self._route(head_only=True)

    def do_GET(self) -> None:  # noqa: N802
        self._route(head_only=False)

    def _route(self, *, head_only: bool) -> None:
        if not self._loopback():
            self._plain(403, b"loopback only")
            return
        path = self.path.split("?", 1)[0]
        if path == "/health":
            body = json.dumps(
                {
                    "ok": True,
                    "items": len(self.relay.items.all()),
                    "header_cache_bytes": self.relay.cache.size_bytes(),
                }
            ).encode()
            self._plain(200, body, "application/json")
            return
        if path.startswith("/item/"):
            self._serve_item(path[len("/item/") :], head_only)
            return
        if path.startswith("/youtube/") and path.endswith(".mp4"):
            video_id = path[len("/youtube/") : -4]
            if YOUTUBE_ID_RE.match(video_id):
                self._serve_file(self.relay.youtube_dir / f"{video_id}.mp4", head_only)
                return
        self._plain(404, b"not found")

    def _plain(self, status: int, body: bytes, content_type: str = "text/plain") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_file(self, path: Path, head_only: bool) -> None:
        try:
            size = path.stat().st_size
            fh = open(path, "rb")
        except OSError:
            self._plain(404, b"not cached")
            return
        with fh:
            rng = parse_range(self.headers.get("Range"), size)
            if rng == (-1, -1):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = rng if rng else (0, size - 1)
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head_only:
                return
            fh.seek(start)
            remaining = end - start + 1
            try:
                while remaining > 0:
                    chunk = fh.read(min(CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return

    def _serve_item(self, raw_id: str, head_only: bool) -> None:
        if not raw_id.isdigit():
            self._plain(404, b"bad item id")
            return
        item = self.relay.items.get(int(raw_id))
        if item is None:
            self._plain(404, b"unknown item")
            return
        self.relay.last_request = time.monotonic()
        clean = self.relay.cleaner.for_playback(item) if self.relay.cleaner else None
        if clean is not None:
            self._serve_file(clean, head_only)
            return
        primed = self.relay.header(item)
        if primed is None:
            self._plain(502, b"archive unavailable")
            return
        source_url, info, layout, data = primed
        size = info.size
        rng = parse_range(self.headers.get("Range"), size)
        if rng == (-1, -1):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end = rng if rng else (0, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        for name, value in info.headers.items():
            self.send_header(name, value)
        self.end_headers()
        if head_only:
            return
        self._stream(item, info, layout, data, start, end)

    def _stream(
        self,
        item: RelayItem,
        info: UpstreamInfo,
        layout: Mp4Layout,
        data: bytes,
        start: int,
        end: int,
    ) -> None:
        pos = start
        attempts = 0
        upstream = None
        needed = stream_rate_needed(item, info.size)
        read_bytes, read_sec = 0, 0.0
        try:
            while pos <= end:
                cached = span_slice(layout, data, pos, min(end, _span_end(layout, pos)))
                if cached:
                    self.wfile.write(cached)
                    pos += len(cached)
                    continue
                gap_end = min(end, _next_span_start(layout, pos) - 1)
                if self.relay.is_slow(info.final_url) and gap_end - pos >= PARALLEL_CHUNK_BYTES:
                    if upstream is not None:
                        upstream.close()
                        upstream = None
                    pos = self._stream_parallel(item, info, pos, gap_end)
                    if pos <= gap_end:
                        return
                    continue
                try:
                    if upstream is None:
                        upstream = self.relay.fetcher.open_range(info.final_url, pos, None)
                        read_bytes, read_sec = 0, 0.0
                    want = min(CHUNK_BYTES, gap_end - pos + 1)
                    began = time.monotonic()
                    chunk = upstream.read1(want)
                    read_sec += time.monotonic() - began
                    read_bytes += len(chunk)
                except (OSError, HTTPException):
                    chunk = b""
                if not chunk:
                    if upstream is not None:
                        upstream.close()
                    upstream = None
                    attempts += 1
                    if attempts > RESUME_ATTEMPTS:
                        logger.warning("relay: giving up on item %s at byte %s", item.media_item_id, pos)
                        return
                    time.sleep(min(2.0, 0.25 * attempts))
                    try:
                        self.relay.reresolve(item, info)
                    except (OSError, HTTPException) as exc:
                        logger.warning("relay: re-resolve failed for item %s: %s", item.media_item_id, exc)
                    continue
                attempts = 0
                self.wfile.write(chunk)
                pos += len(chunk)
                if read_sec >= SLOW_SAMPLE_SEC and read_bytes / read_sec < needed:
                    self.relay.mark_slow(info.final_url)
                if pos > gap_end and upstream is not None:
                    upstream.close()
                    upstream = None
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            if upstream is not None:
                upstream.close()

    def _fetch_piece(self, item: RelayItem, info: UpstreamInfo, start: int, end: int) -> bytes:
        out = b""
        for attempt in range(RESUME_ATTEMPTS + 1):
            try:
                out += self.relay.fetcher.read_range(info.final_url, start + len(out), end)
            except (OSError, HTTPException) as exc:
                logger.debug("relay: range read failed for item %s: %s", item.media_item_id, exc)
            if len(out) >= end - start + 1:
                return out[: end - start + 1]
            time.sleep(min(2.0, 0.25 * (attempt + 1)))
            try:
                self.relay.reresolve(item, info)
            except (OSError, HTTPException) as exc:
                logger.warning("relay: re-resolve failed for item %s: %s", item.media_item_id, exc)
        return b""

    def _stream_parallel(self, item: RelayItem, info: UpstreamInfo, pos: int, end: int) -> int:
        """Send [pos, end] using several upstream ranges; returns the next unsent byte."""
        pool = ThreadPoolExecutor(max_workers=PARALLEL_READS)
        pending: "deque[Future[bytes]]" = deque()
        queued, count = pos, 0
        try:
            while pos <= end:
                while queued <= end and len(pending) < PARALLEL_READS:
                    # Short early ranges get the first bytes out sooner.
                    size = min(PARALLEL_CHUNK_BYTES, FIRST_CHUNK_BYTES << min(count // 4, 4))
                    count += 1
                    stop = min(end, queued + size - 1)
                    pending.append(pool.submit(self._fetch_piece, item, info, queued, stop))
                    queued = stop + 1
                chunk = pending.popleft().result()
                if not chunk:
                    logger.warning("relay: giving up on item %s at byte %s", item.media_item_id, pos)
                    return pos
                self.wfile.write(chunk)
                pos += len(chunk)
            return pos
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


class RelayServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Players drop connections whenever they seek.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


def stream_rate_needed(item: RelayItem, size: int) -> int:
    """Bytes per second a single connection should deliver for this file."""
    if item.duration_sec <= 0:
        return MIN_STREAM_RATE
    return max(MIN_STREAM_RATE, STREAM_RATE_HEADROOM * size // item.duration_sec)


def _span_end(layout: Mp4Layout, pos: int) -> int:
    for a, b in layout.spans:
        if a <= pos <= b:
            return b
    return pos


def _next_span_start(layout: Mp4Layout, pos: int) -> int:
    starts = [a for a, _ in layout.spans if a > pos]
    return min(starts) if starts else (1 << 62)


# -------------------------------------------------------------------- primer


def prime_once(relay: Relay) -> int:
    # Only what is on air or airs soon; the whole library would thrash the cache.
    items = [it for it in relay.items.all() if it.prime]
    # On-air items first, then the soonest; long items carry the largest indexes.
    items.sort(key=lambda it: (it.ahead_sec > 0, it.duration_sec < LONG_ITEM_SEC, it.ahead_sec))
    done = 0
    relay._sampled.clear()

    def work(item: RelayItem) -> None:
        nonlocal done
        try:
            prime_item(item)
        except Exception as exc:  # noqa: BLE001 - one bad item must not stop the pass
            logger.warning("relay: prime failed for item %s: %s", item.media_item_id, exc)

    def prime_item(item: RelayItem) -> None:
        nonlocal done
        # Leave the disk and the network to a tune that is starting.
        while relay.last_request and time.monotonic() - relay.last_request < PRIME_YIELD_SEC:
            time.sleep(1)
        primed = relay.header(item, remember=item.ahead_sec <= 0)
        if primed is None:
            return
        source_url = primed[0]
        relay.add_probe_bytes(item, *primed)
        if item.ahead_sec <= 0:
            relay.sample_rate(item, primed[1])
        if relay.cleaner is not None:
            relay.cleaner.ensure(item, source_url, relay.download_to)
        done += 1

    with ThreadPoolExecutor(max_workers=PRIME_WORKERS) as pool:
        list(pool.map(work, items))
    relay.cache.evict_if_needed()
    return done


def primer_loop(relay: Relay, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            count = prime_once(relay)
            logger.info("relay: primed %s item(s)", count)
        except Exception as exc:  # noqa: BLE001
            logger.warning("relay: primer pass failed: %s", exc)
        stop.wait(PRIME_INTERVAL_SEC)


# ---------------------------------------------------------------------- main


def _load_config_paths(tree: Path) -> Dict[str, Any]:
    import yaml

    cfg = yaml.safe_load((tree / "config.yaml").read_text(encoding="utf-8")) or {}
    cache_dir = tree / Path(((cfg.get("cache") or {}).get("cache_directory")) or "cache").expanduser()
    cookies = (cfg.get("archive_org") or {}).get("cookies_file")
    ffmpeg = (cfg.get("ffmpeg") or {}).get("ffmpeg_path") or shutil.which("ffmpeg") or "ffmpeg"
    return {
        "cache_dir": cache_dir,
        "cookies_file": str(tree / Path(cookies).expanduser()) if cookies else None,
        "ffmpeg": ffmpeg,
    }


def cookie_header_from_file(path: Optional[str]) -> Optional[str]:
    """Netscape cookie file -> ``Cookie`` header value for archive.org."""
    if not path or not Path(path).is_file():
        return None
    pairs = []
    try:
        for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_") :]
            elif not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) >= 7 and "archive.org" in cols[0]:
                pairs.append(f"{cols[5]}={cols[6]}")
    except OSError:
        return None
    return "; ".join(pairs) or None


def metadata_files(cookie: Callable[[], Optional[str]]) -> Callable[[str], Optional[Dict[str, Dict[str, Any]]]]:
    fetcher = ArchiveFetcher(cookie)

    def fetch(identifier: str) -> Optional[Dict[str, Dict[str, Any]]]:
        url = f"https://archive.org/metadata/{quote(identifier)}"
        try:
            with fetcher.open_url(url) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (HTTPError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        rows = payload.get("files") if isinstance(payload, dict) else None
        # A failed or empty metadata read is UNCERTAIN, never "no files" (Issue 75).
        if not isinstance(rows, list) or not rows:
            return None
        return {str(r.get("name")): r for r in rows if isinstance(r, dict) and r.get("name")}

    return fetch


def verified_derivative(url: str) -> bool:
    try:
        from streamtv.utils import archive_derivative
    except ImportError:
        return False
    decision = archive_derivative.load(url)
    return bool(decision is not None and decision.use_derivative)


def build_relay(tree: Path, cap_gb: float) -> Relay:
    paths = _load_config_paths(tree)
    cache_dir: Path = paths["cache_dir"]
    cookie_cache: Dict[str, Any] = {"at": 0.0, "value": None}

    def cookie() -> Optional[str]:
        if time.time() - cookie_cache["at"] > COOKIE_TTL_SEC:
            cookie_cache["value"] = cookie_header_from_file(paths["cookies_file"])
            cookie_cache["at"] = time.time()
        return cookie_cache["value"]

    from streamtv.ffmpeg.constants import BSF_H264_DROP_CAPTION_SEI

    return Relay(
        items=ItemStore(tree / "data" / "addons" / ITEMS_FILE),
        cache=HeaderCache(cache_dir / "archive_headers", int(cap_gb * 1024**3)),
        fetcher=ArchiveFetcher(cookie),
        chooser=SourceChooser(
            tree / "data" / "addons" / "tunarr_relay_sources.json",
            metadata_files(cookie),
            verified_derivative,
        ),
        youtube_dir=cache_dir / "youtube",
        cleaner=ClipCleaner(cache_dir / "archive_clean", paths["ffmpeg"], BSF_H264_DROP_CAPTION_SEI),
    )


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="StreamTV Archive relay for Tunarr")
    parser.add_argument("--tree", default=os.environ.get("STREAMTV_TREE") or os.getcwd())
    parser.add_argument("--port", type=int, default=int(os.environ.get("STREAMTV_RELAY_PORT") or DEFAULT_PORT))
    parser.add_argument("--cap-gb", type=float, default=float(os.environ.get("STREAMTV_RELAY_CAP_GB") or 10))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ca = ensure_ca_bundle()
    if not ca.ok:
        logger.error("relay: %s", ca.detail)
    tree = Path(args.tree).resolve()
    relay = build_relay(tree, args.cap_gb)
    RelayHandler.relay = relay
    stop = threading.Event()
    threading.Thread(target=primer_loop, args=(relay, stop), daemon=True).start()
    server = RelayServer((LISTEN_HOST, args.port), RelayHandler)
    server.daemon_threads = True
    logger.info("relay: listening on %s", relay_base_url(args.port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
