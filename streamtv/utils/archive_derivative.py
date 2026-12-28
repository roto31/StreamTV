"""Verified Archive.org derivative (``.ia.mp4``) playback-source selection.

Mini-Dev. YAML, the DB, the guide and the schedule always keep the canonical
original ``.mp4`` (Issue 24 guards stay in force). Only the *byte source* used
to play an item may be its faststart H.264/AAC derivative, and only when the
decision below passes.

Safety properties enforced here (and covered by tests):

* **No network on the tune path.** ``resolve()`` reads decision sidecars and
  in-memory pins only. ``compute()`` / ``verify_reachable()`` are for prime-time
  and the warm script.
* **Cold or uncertain means original.** No sidecar, stale sidecar, failed or
  gated (401) metadata fetch, or any rule miss -> the original URL, unchanged.
* **Pinned per item.** The first ``resolve()`` for an item pins its URL until
  ``release()``. A later decision can never switch sources mid-item. The only
  allowed change is the one-way ``fall_back_to_original()`` after a derivative
  failure.
* **Never a downgrade.** HD originals (>= 720 lines), shorter-than-original
  derivatives (> ``MAX_DURATION_DELTA_SEC``) and derivatives smaller than the
  original are rejected.
* **Hold geometry follows the chosen file.** ``program_geometry()`` returns the
  chosen file's width/height for the video-hold picker.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import quote, unquote, urlparse

from streamtv.config import config
from streamtv.ffmpeg.constants import SCALE_720_MIN_SOURCE_HEIGHT

logger = logging.getLogger(__name__)

ENV_DERIVATIVE = "STREAMTV_ARCHIVE_DERIVATIVE"
DERIVATIVE_FORMAT = "h.264 IA"
DERIVATIVE_SUFFIX = ".ia.mp4"
MAX_DURATION_DELTA_SEC = 0.5
DECISION_TTL_SEC = 7 * 24 * 3600
UNCERTAIN_TTL_SEC = 15 * 60
FAILED_TTL_SEC = 6 * 3600
PIN_MAX_AGE_SEC = 12 * 3600
SIDECAR_DIRNAME = "archive_derivative"
SIDECAR_SUFFIX = ".derivative.json"
# Filesystem name limit is 255 bytes; long Archive filenames get a hashed name.
MAX_SIDECAR_STEM = 120
METADATA_URL = "https://archive.org/metadata/{identifier}"
HTTP_TIMEOUT_SEC = 20.0
USER_AGENT = "Mozilla/5.0 (compatible; StreamTV/1.0)"
_PATH_MARKERS = ("download", "items", "details")

REASON_USE = "use_derivative"
REASON_NO_DERIVATIVE = "no_derivative"
REASON_HD_ORIGINAL = "original_hd"
REASON_UNKNOWN_HEIGHT = "unknown_original_height"
REASON_DURATION = "duration_mismatch"
REASON_SMALLER = "derivative_smaller"
REASON_UNCERTAIN = "metadata_uncertain"
REASON_UNREACHABLE = "derivative_unreachable"
REASON_FAILED = "derivative_failed"
REASON_ORIGINAL_MISSING = "original_not_in_metadata"


@dataclass(frozen=True)
class Decision:
    identifier: str
    filename: str
    use_derivative: bool
    reason: str
    derivative: Optional[str] = None
    original_wh: Optional[tuple[int, int]] = None
    derivative_wh: Optional[tuple[int, int]] = None
    delta_sec: Optional[float] = None
    decided_at: float = 0.0
    ttl_sec: float = DECISION_TTL_SEC

    @property
    def program_wh(self) -> Optional[tuple[int, int]]:
        """Geometry of the file that will actually be played."""
        return self.derivative_wh if self.use_derivative else self.original_wh

    def fresh(self, now: Optional[float] = None) -> bool:
        current = time.time() if now is None else now
        return (current - self.decided_at) <= self.ttl_sec

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Decision":
        def wh(v: Any) -> Optional[tuple[int, int]]:
            return (int(v[0]), int(v[1])) if v else None

        return cls(
            identifier=str(data["identifier"]),
            filename=str(data["filename"]),
            use_derivative=bool(data["use_derivative"]),
            reason=str(data["reason"]),
            derivative=data.get("derivative"),
            original_wh=wh(data.get("original_wh")),
            derivative_wh=wh(data.get("derivative_wh")),
            delta_sec=data.get("delta_sec"),
            decided_at=float(data.get("decided_at") or 0.0),
            ttl_sec=float(data.get("ttl_sec") or DECISION_TTL_SEC),
        )


def enabled() -> bool:
    return os.environ.get(ENV_DERIVATIVE, "").strip().lower() in {"1", "true", "yes", "on"}


# --------------------------------------------------------------------------- URLs


def item_key(url: str) -> Optional[tuple[str, str]]:
    """(identifier, filename) for download/details/items Archive URLs, else None."""
    path = unquote(urlparse(url).path or "")
    parts = [p for p in path.strip("/").split("/") if p]
    for marker in _PATH_MARKERS:
        if marker in parts:
            i = parts.index(marker)
            if len(parts) > i + 2:
                return parts[i + 1], "/".join(parts[i + 2 :])
    return None


def derivative_url(url: str, derivative_name: str) -> Optional[str]:
    """Same URL with the filename segment(s) replaced by ``derivative_name``."""
    key = item_key(url)
    if key is None:
        return None
    parsed = urlparse(url)
    segments = parsed.path.split("/")
    tail = len(key[1].split("/"))
    new_tail = [quote(p, safe="") for p in derivative_name.split("/")]
    rebuilt = "/".join(segments[:-tail] + new_tail)
    return parsed._replace(path=rebuilt).geturl()


# ------------------------------------------------------------------------ decision


def _dim(f: Mapping[str, Any]) -> Optional[tuple[int, int]]:
    try:
        w, h = int(f.get("width") or 0), int(f.get("height") or 0)
    except (TypeError, ValueError):
        return None
    return (w, h) if w > 0 and h > 0 else None


def find_derivative(files: Mapping[str, Mapping[str, Any]], filename: str) -> Optional[Mapping[str, Any]]:
    """The ``h.264 IA`` derivative whose ``original`` is ``filename`` (or ``<stem>.ia.mp4``)."""
    stem = filename.rsplit(".", 1)[0]
    for name, f in files.items():
        if f.get("source") != "derivative" or f.get("format") != DERIVATIVE_FORMAT:
            continue
        if f.get("original") == filename or name == stem + DERIVATIVE_SUFFIX:
            return f
    return None


def decide_from_metadata(
    identifier: str,
    filename: str,
    files: Mapping[str, Mapping[str, Any]],
    *,
    now: Optional[float] = None,
) -> Decision:
    """Pure rule evaluation on successfully fetched metadata ``files`` (name -> entry)."""
    ts = time.time() if now is None else now
    orig = files.get(filename) or next((f for n, f in files.items() if n.lower() == filename.lower()), None)
    base = dict(identifier=identifier, filename=filename, decided_at=ts)
    if orig is None:
        return Decision(use_derivative=False, reason=REASON_ORIGINAL_MISSING, **base)
    filename = str(orig.get("name") or filename)
    base["filename"] = filename
    owh = _dim(orig)
    der = find_derivative(files, filename)
    if der is None:
        return Decision(use_derivative=False, reason=REASON_NO_DERIVATIVE, original_wh=owh, **base)
    dwh = _dim(der)
    try:
        delta = float(der["length"]) - float(orig["length"])
    except (KeyError, TypeError, ValueError):
        delta = None
    common = dict(derivative=str(der["name"]), original_wh=owh, derivative_wh=dwh, delta_sec=delta, **base)
    if owh is None:
        return Decision(use_derivative=False, reason=REASON_UNKNOWN_HEIGHT, **common)
    if owh[1] >= SCALE_720_MIN_SOURCE_HEIGHT:
        return Decision(use_derivative=False, reason=REASON_HD_ORIGINAL, **common)
    if delta is None or abs(delta) > MAX_DURATION_DELTA_SEC:
        return Decision(use_derivative=False, reason=REASON_DURATION, **common)
    if dwh is None or dwh[1] < owh[1]:
        return Decision(use_derivative=False, reason=REASON_SMALLER, **common)
    return Decision(use_derivative=True, reason=REASON_USE, **common)


# ----------------------------------------------------------------------- sidecars


def sidecar_path(identifier: str, filename: str) -> Path:
    stem = filename.replace("/", "__")
    if len(stem.encode("utf-8")) > MAX_SIDECAR_STEM:
        digest = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:16]
        stem = f"{stem.encode('utf-8')[:80].decode('utf-8', 'ignore')}-{digest}"
    return Path(config.cache.cache_directory).expanduser() / SIDECAR_DIRNAME / identifier / f"{stem}{SIDECAR_SUFFIX}"


def store(decision: Decision) -> bool:
    path = sidecar_path(decision.identifier, decision.filename)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(decision.to_json(), fh)
        os.replace(tmp, path)
    except OSError as exc:
        logger.warning("Archive derivative sidecar write failed %s: %s", path, exc)
        return False
    return True


def load(url: str, *, now: Optional[float] = None) -> Optional[Decision]:
    """Fresh stored decision for this item, or None. Disk read only; no network."""
    key = item_key(url)
    if key is None:
        return None
    path = sidecar_path(*key)
    try:
        decision = Decision.from_json(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Archive derivative sidecar unreadable %s: %s", path, exc)
        return None
    return decision if decision.fresh(now) else None


# ---------------------------------------------------------- compute (not tune path)


def _cookie_header() -> Optional[str]:
    try:
        from streamtv.utils.archive_probe_cache import _archive_cookie_header

        return _archive_cookie_header()
    except Exception as exc:  # noqa: BLE001 - cookies are optional here
        logger.info("Archive derivative: cookies unavailable: %s", exc)
        return None


def fetch_files(identifier: str) -> dict[str, dict[str, Any]]:
    """Archive.org metadata ``files`` keyed by name. Raises on any failure."""
    req = urllib.request.Request(
        METADATA_URL.format(identifier=quote(identifier)), headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:  # noqa: S310 - fixed https host
        payload = json.load(resp)
    files = payload.get("files")
    if not isinstance(files, list):
        raise ValueError("metadata has no files list")
    return {str(f["name"]): f for f in files if "name" in f}


def verify_reachable(url: str) -> bool:
    """Range GET of 2 bytes with Archive cookies; True on 200/206."""
    headers = {"Range": "bytes=0-1", "User-Agent": USER_AGENT}
    cookie = _cookie_header()
    if cookie:
        headers["Cookie"] = cookie
    try:
        with urllib.request.urlopen(  # noqa: S310 - caller passes Archive URLs only
            urllib.request.Request(url, headers=headers), timeout=HTTP_TIMEOUT_SEC
        ) as resp:
            return resp.status in (200, 206)
    except Exception as exc:  # noqa: BLE001 - any failure keeps the original
        logger.info("Archive derivative unreachable %s: %s", url, exc)
        return False


def compute(
    url: str,
    *,
    fetch: Callable[[str], Mapping[str, Mapping[str, Any]]] = fetch_files,
    reachable: Callable[[str], bool] = verify_reachable,
    persist: bool = True,
    now: Optional[float] = None,
) -> Optional[Decision]:
    """Network decision for prime-time / warm script. Never raises; failure -> original."""
    key = item_key(url)
    if key is None:
        return None
    ts = time.time() if now is None else now
    try:
        files = fetch(key[0])
    except Exception as exc:  # noqa: BLE001 - UNCERTAIN, never "absent" (Issue 75)
        logger.info("Archive derivative metadata uncertain %s: %s", key[0], exc)
        decision = Decision(
            identifier=key[0], filename=key[1], use_derivative=False,
            reason=REASON_UNCERTAIN, decided_at=ts, ttl_sec=UNCERTAIN_TTL_SEC,
        )
    else:
        decision = decide_from_metadata(key[0], key[1], files, now=ts)
        if decision.use_derivative:
            durl = derivative_url(url, decision.derivative or "")
            if not durl or not reachable(durl):
                decision = replace(
                    decision, use_derivative=False, reason=REASON_UNREACHABLE, ttl_sec=UNCERTAIN_TTL_SEC
                )
    if persist:
        store(decision)
    return decision


# --------------------------------------------------------------- tune-path surface

_PINS: dict[str, tuple[str, float]] = {}
_VERIFIED: dict[tuple[str, str], float] = {}
_EMPTY: dict[str, int] = {}
_PIN_LOCK = threading.Lock()
EMPTY_RUNS_BEFORE_FAILED = 2


def _pin_key(url: str, source_id: Optional[str] = None) -> str:
    """Pins are keyed by canonical (identifier, filename) so prime, tune and hold agree.

    ``source_id`` is accepted for call-site compatibility and intentionally unused.
    """
    key = item_key(url)
    return f"{key[0]}/{key[1]}" if key else url


def _purge_pins(now: float) -> None:
    for k in [k for k, (_, ts) in _PINS.items() if now - ts > PIN_MAX_AGE_SEC]:
        del _PINS[k]
    for vk in [vk for vk, ts in _VERIFIED.items() if now - ts > PIN_MAX_AGE_SEC]:
        del _VERIFIED[vk]


def _is_derivative_name(url: str) -> bool:
    key = item_key(url)
    return bool(key and key[1].lower().endswith(DERIVATIVE_SUFFIX))


def resolve(url: str, source_id: Optional[str] = None, *, now: Optional[float] = None) -> str:
    """Playback URL for this item. Local reads only; pins the answer until ``release``.

    Identity (and no state) when the flag is off, the URL is not an Archive item,
    or the URL is already a derivative: the flag-off path is unchanged.
    """
    if not enabled() or item_key(url) is None or _is_derivative_name(url):
        return url
    ts = time.time() if now is None else now
    pk = _pin_key(url)
    with _PIN_LOCK:
        _purge_pins(ts)
        pinned = _PINS.get(pk)
        if pinned is not None:
            return pinned[0]
        chosen = url
        decision = load(url, now=ts)
        if decision is not None and decision.use_derivative and decision.derivative:
            chosen = derivative_url(url, decision.derivative) or url
            if chosen != url:
                _VERIFIED[(decision.identifier, decision.derivative.replace("/", "__"))] = ts
        _PINS[pk] = (chosen, ts)
        return chosen


def release(url: str, source_id: Optional[str] = None) -> None:
    """Item finished (or aborted): let the next play re-decide."""
    with _PIN_LOCK:
        pinned = _PINS.pop(_pin_key(url), None)
        if pinned is not None and _is_derivative_name(pinned[0]):
            ident, name = item_key(pinned[0])  # type: ignore[misc]
            _VERIFIED.pop((ident, name.replace("/", "__")), None)


def fall_back_once(url: str, *, now: Optional[float] = None) -> str:
    """Pin the original for this play only (no persisted failure record)."""
    ts = time.time() if now is None else now
    with _PIN_LOCK:
        _PINS[_pin_key(url)] = (url, ts)
    return url


def note_empty(url: str) -> int:
    """Count consecutive plays that produced no bytes on the derivative."""
    with _PIN_LOCK:
        _EMPTY[_pin_key(url)] = _EMPTY.get(_pin_key(url), 0) + 1
        return _EMPTY[_pin_key(url)]


def clear_empty(url: str) -> None:
    """The derivative produced bytes: reset its empty-run counter."""
    with _PIN_LOCK:
        _EMPTY.pop(_pin_key(url), None)


def fall_back_to_original(url: str, source_id: Optional[str] = None, *, now: Optional[float] = None) -> str:
    """One-way downgrade after a derivative failure: pin the original and block retries."""
    ts = time.time() if now is None else now
    key = item_key(url)
    if key is not None:
        existing = load(url, now=ts)
        store(Decision(
            identifier=key[0], filename=key[1], use_derivative=False, reason=REASON_FAILED,
            derivative=existing.derivative if existing else None,
            original_wh=existing.original_wh if existing else None,
            derivative_wh=existing.derivative_wh if existing else None,
            decided_at=ts, ttl_sec=FAILED_TTL_SEC,
        ))
    return fall_back_once(url, now=ts)


def is_verified_ref(ref: str) -> bool:
    """True when ``ref`` (URL or local cache path) is a derivative this module chose.

    Lets the streamer skip the blanket ``.ia.mp4`` forced-transcode stub for
    verified derivatives only; any other ``.ia.mp4`` keeps the old behavior.
    """
    if not enabled() or not ref:
        return False
    key = item_key(ref) if ref.startswith("http") else None
    if key is not None:
        ident, name = key[0], key[1].replace("/", "__")
    else:
        parts = [p for p in unquote(urlparse(ref).path or ref).split("/") if p]
        if len(parts) < 2:
            return False
        ident, name = parts[-2], parts[-1]
    if name.endswith(".part"):
        name = name[: -len(".part")]
    with _PIN_LOCK:
        return (ident, name) in _VERIFIED


class PlaybackView:
    """Read-through proxy of a MediaItem whose ``url`` is the verified derivative.

    Never written back to the DB: attribute writes are refused so the canonical
    original URL in the row can not be changed by playback code.
    """

    def __init__(self, item: Any, url: str) -> None:
        object.__setattr__(self, "_item", item)
        object.__setattr__(self, "url", url)
        object.__setattr__(self, "derivative_original_url", item.url)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_item"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"PlaybackView is read-only ({name})")


def playback_view(media_item: Any) -> Optional[PlaybackView]:
    """View with the derivative URL, or None when the original should be used."""
    source = getattr(media_item, "source", None)
    if not enabled() or str(getattr(source, "value", source)).lower() != "archive_org":
        return None
    chosen = resolve(media_item.url, getattr(media_item, "source_id", None))
    return PlaybackView(media_item, chosen) if chosen != media_item.url else None


def program_geometry(
    url: str, source_id: Optional[str] = None, *, now: Optional[float] = None
) -> Optional[tuple[int, int]]:
    """Metadata geometry of the verified derivative that is being served, else None.

    None means "use the existing probe path" (the original file's real ffprobe
    sidecar); metadata dimensions are only trusted for a derivative this module
    chose. Follows the pin, so a decision that arrives after a cold (original)
    pin can not make the hold disagree with the program. No network.
    """
    if not enabled():
        return None
    decision = load(url, now=now)
    if decision is None or not decision.use_derivative:
        return None
    with _PIN_LOCK:
        pinned = _PINS.get(_pin_key(url))
    if pinned is not None and pinned[0] == url:
        return None
    return decision.derivative_wh


def pinned_urls() -> dict[str, str]:
    with _PIN_LOCK:
        return {k: v[0] for k, v in _PINS.items()}
