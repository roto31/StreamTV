"""Process-wide YouTube request budget.

YouTube rate-limits the signed-in account for up to an hour once the hourly
request count gets too high. Every yt-dlp extraction (stream resolve, cache
download) must take a slot here first, so background work (auto-warm,
prefetch) can never spend the budget a live tune needs, and a rate-limit seen
by one path pauses every path.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

WINDOW_SEC = 3600.0
# 85% of yt-dlp's ~300 videos/hour guest estimate, split across the Macs that
# share one YouTube account. Tune via youtube.max_requests_per_hour.
DEFAULT_MAX_REQUESTS_PER_HOUR = 127
# Share of the hourly budget background work may use; the rest is reserved for tunes.
DEFAULT_BACKGROUND_SHARE = 0.5
# Messages that mean YouTube is throttling this account.
RATE_LIMIT_MARKERS = (
    "http error 429",
    "too many requests",
    "rate-limited",
    "rate limited",
    "rate-limit",
    "rate limit",
    "this content isn't available, try again later",
)
# Per-item challenge. Must not start the fleet cool-down (Issue 83).
BOT_CHECK_MARKERS = ("not a bot",)
# Warn once the window reaches this fraction of the budget.
WARN_FRACTION = 0.8
SUMMARY_INTERVAL_SEC = 600.0
# Relative to the server working directory (the repo); survives kickstarts.
COOLDOWN_STATE_PATH = Path("data") / "youtube_rate_limit_until"
# Requests other processes made with the same YouTube account (Tunarr via
# ~/bin/tunarr-yt-dlp). One JSON object per line: {"t": epoch, "k": kind}.
EXTERNAL_LEDGER_PATH = Path("data") / "youtube_external_requests.jsonl"
LEDGER_COMPACT_BYTES = 256 * 1024
ON_AIR = "on_air"
BACKGROUND = "background"
# Shared pause between YouTube downloads / Tunarr resolves.
DOWNLOAD_GAP_SEC = 12.0
LAST_DOWNLOAD_PATH = Path("data") / "youtube_last_download"


class YouTubeRequestBudget:
    """Sliding one-hour window of yt-dlp requests plus a shared cool-down."""

    def __init__(
        self,
        max_per_hour: int = DEFAULT_MAX_REQUESTS_PER_HOUR,
        background_share: float = DEFAULT_BACKGROUND_SHARE,
        *,
        clock: Optional[Callable[[], float]] = None,
        state_path: Optional[Path] = None,
        ledger_path: Optional[Path] = None,
    ) -> None:
        self.max_per_hour = max(1, int(max_per_hour))
        self.background_share = min(1.0, max(0.0, float(background_share)))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._stamps: deque[tuple[float, str]] = deque()
        self._state_path = state_path
        self._ledger_path = ledger_path
        self._ledger_seen = 0
        self._cooldown_until = self._clock() + self._load_persisted_remaining()
        self._denied = {ON_AIR: 0, BACKGROUND: 0}
        self._warned = False
        self._last_summary = self._clock()

    def _load_persisted_remaining(self) -> float:
        """Seconds left on a cool-down recorded before a restart (0 when none)."""
        if self._state_path is None or not self._state_path.exists():
            return 0.0
        try:
            until_epoch = float(self._state_path.read_text().strip())
        except (OSError, ValueError) as exc:
            logger.warning("YouTube budget: unreadable cool-down file %s: %s", self._state_path, exc)
            return 0.0
        remaining = until_epoch - time.time()
        if remaining > 0:
            if self._adopt_fallback_for_cooldown(remaining):
                return 0.0
            logger.warning(
                "YouTube budget: resuming rate-limit cool-down from before restart (%.0fs left)",
                remaining,
            )
        return max(0.0, remaining)

    def _adopt_fallback_for_cooldown(self, remaining: float) -> bool:
        from streamtv.youtube.accounts import adopt_fallback_if_primary_paused

        if not adopt_fallback_if_primary_paused(remaining):
            return False
        self._clear_persisted()
        logger.warning(
            "YouTube budget: leftover cool-down cleared after switching to the fallback account"
        )
        return True

    def _clear_persisted(self) -> None:
        if self._state_path is None:
            return
        try:
            self._state_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("YouTube budget: could not clear cool-down file %s: %s", self._state_path, exc)

    def _persist(self, until_epoch: float) -> None:
        if self._state_path is None:
            return
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(f"{until_epoch:.0f}\n")
        except OSError as exc:
            logger.warning("YouTube budget: could not save cool-down to %s: %s", self._state_path, exc)

    @property
    def background_limit(self) -> int:
        return int(self.max_per_hour * self.background_share)

    def _prune(self, now: float) -> None:
        while self._stamps and now - self._stamps[0][0] >= WINDOW_SEC:
            self._stamps.popleft()

    def _refresh_shared_state(self) -> None:
        """Pick up a cool-down or requests another process recorded since the last check."""
        if self._state_path is not None:
            try:
                until_epoch = float(self._state_path.read_text().strip())
            except (OSError, ValueError):
                until_epoch = 0.0
            remaining = until_epoch - time.time()
            if remaining > 0:
                until = self._clock() + remaining
                if until > self._cooldown_until + 1.0:
                    self._cooldown_until = until
                    logger.warning(
                        "YouTube budget: cool-down recorded by another process (%.0fs left)",
                        remaining,
                    )
        if self._ledger_path is None:
            return
        try:
            lines = self._ledger_path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return
        except OSError as exc:
            logger.warning("YouTube budget: cannot read %s: %s", self._ledger_path, exc)
            return
        if len(lines) < self._ledger_seen:
            self._ledger_seen = 0
        fresh = lines[self._ledger_seen :]
        self._ledger_seen = len(lines)
        if not fresh:
            return
        now = self._clock()
        wall = time.time()
        added = 0
        for line in fresh:
            age = _ledger_age(line, wall)
            if age is not None and age < WINDOW_SEC:
                self._stamps.append((now - age, _ledger_kind(line)))
                added += 1
        if added:
            ordered = sorted(self._stamps, key=lambda item: item[0])
            self._stamps.clear()
            self._stamps.extend(ordered)

    def _counts(self) -> tuple[int, int]:
        background = sum(1 for _, kind in self._stamps if kind == BACKGROUND)
        return len(self._stamps), background

    def cooldown_remaining(self) -> float:
        with self._lock:
            self._refresh_shared_state()
            remaining = max(0.0, self._cooldown_until - self._clock())
            if remaining > 0 and self._adopt_fallback_for_cooldown(remaining):
                self._cooldown_until = self._clock()
                return 0.0
            return remaining

    def note_rate_limited(self, seconds: float) -> bool:
        """YouTube said the account is rate-limited.

        Switch to the other cookie file when it is free. Pause every path only
        when no account remains. Returns True when everything is paused.
        """
        from streamtv.youtube.accounts import pause_remaining, switch_after_rate_limit

        if switch_after_rate_limit(seconds):
            return False
        pause_for = pause_remaining() or max(0.0, float(seconds))
        with self._lock:
            until = self._clock() + pause_for
            if until > self._cooldown_until:
                self._cooldown_until = until
                self._persist(time.time() + pause_for)
                total, background = self._counts()
                logger.warning(
                    "YouTube budget: rate-limit reported; all YouTube requests paused %.0fs "
                    "(window total=%d background=%d max=%d)",
                    pause_for,
                    total,
                    background,
                    self.max_per_hour,
                )
        return True

    def try_acquire(self, kind: str) -> bool:
        """Take one request slot. False means the caller must not call YouTube now.

        With a shared ledger, the recount and the append happen under a file
        lock so StreamTV and the Tunarr wrapper cannot both take the last slot.
        """
        if self._ledger_path is None:
            return self._try_acquire_locked(kind)
        try:
            self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
            with open(str(self._ledger_path) + ".lock", "a+") as lock_fh:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                try:
                    _compact_ledger(self._ledger_path)
                    with self._lock:
                        # Rebuild the window from the ledger: it holds every
                        # request this process and the wrapper have recorded.
                        self._stamps.clear()
                        self._ledger_seen = 0
                    return self._try_acquire_locked(kind)
                finally:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        except OSError as exc:
            logger.warning("YouTube budget: ledger lock failed, using local count: %s", exc)
            return self._try_acquire_locked(kind)

    def _try_acquire_locked(self, kind: str) -> bool:
        with self._lock:
            self._refresh_shared_state()
            now = self._clock()
            self._prune(now)
            total, background = self._counts()
            allowed = now >= self._cooldown_until and total < self.max_per_hour
            if allowed and kind == BACKGROUND:
                allowed = background < self.background_limit
            if allowed:
                self._stamps.append((now, kind))
                total += 1
                self._append_ledger(kind)
            else:
                self._denied[kind] = self._denied.get(kind, 0) + 1
            self._maybe_log(now, total)
            return allowed

    def _append_ledger(self, kind: str) -> None:
        """Record this request where other processes (Tunarr wrapper) count it."""
        if self._ledger_path is None:
            return
        try:
            _append_ledger_line(self._ledger_path, kind)
            self._ledger_seen += 1
        except OSError as exc:
            logger.warning("YouTube budget: cannot write %s: %s", self._ledger_path, exc)

    def acquire_shared(self, kind: str) -> bool:
        """Alias kept for callers outside this module."""
        return self.try_acquire(kind)

    def background_wait_sec(self) -> float:
        """Seconds until a background slot could free up (0 when one is free now)."""
        with self._lock:
            self._refresh_shared_state()
            now = self._clock()
            self._prune(now)
            wait = max(0.0, self._cooldown_until - now)
            total, background = self._counts()
            if total >= self.max_per_hour and self._stamps:
                wait = max(wait, WINDOW_SEC - (now - self._stamps[0][0]))
            if background >= self.background_limit:
                oldest_bg = next((t for t, k in self._stamps if k == BACKGROUND), None)
                if oldest_bg is not None:
                    wait = max(wait, WINDOW_SEC - (now - oldest_bg))
            return wait

    def background_available(self) -> bool:
        return self.background_wait_sec() <= 0.0

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            self._refresh_shared_state()
            now = self._clock()
            self._prune(now)
            total, background = self._counts()
            return {
                "window_total": total,
                "window_background": background,
                "max_per_hour": self.max_per_hour,
                "background_limit": self.background_limit,
                "cooldown_remaining_sec": max(0.0, self._cooldown_until - now),
                "denied_on_air": self._denied.get(ON_AIR, 0),
                "denied_background": self._denied.get(BACKGROUND, 0),
            }

    def _maybe_log(self, now: float, total: int) -> None:
        if total >= self.max_per_hour * WARN_FRACTION:
            if not self._warned:
                self._warned = True
                logger.warning(
                    "YouTube budget: %d/%d requests in the last hour; background work is throttled",
                    total,
                    self.max_per_hour,
                )
        else:
            self._warned = False
        if now - self._last_summary >= SUMMARY_INTERVAL_SEC:
            self._last_summary = now
            _, background = self._counts()
            logger.info(
                "YouTube budget: window total=%d background=%d max=%d denied on_air=%d background=%d",
                total,
                background,
                self.max_per_hour,
                self._denied.get(ON_AIR, 0),
                self._denied.get(BACKGROUND, 0),
            )


_BUDGET: Optional[YouTubeRequestBudget] = None
_BUDGET_GUARD = threading.Lock()


def youtube_budget() -> YouTubeRequestBudget:
    """Shared budget built from config.youtube (max_requests_per_hour, background_request_share)."""
    global _BUDGET
    with _BUDGET_GUARD:
        if _BUDGET is None:
            try:
                from streamtv.config import config

                yt = config.youtube
                max_per_hour = int(
                    getattr(yt, "max_requests_per_hour", DEFAULT_MAX_REQUESTS_PER_HOUR)
                    or DEFAULT_MAX_REQUESTS_PER_HOUR
                )
                share = float(
                    getattr(yt, "background_request_share", DEFAULT_BACKGROUND_SHARE)
                )
            except Exception as exc:
                logger.warning("YouTube budget: config unavailable, using defaults: %s", exc)
                max_per_hour, share = DEFAULT_MAX_REQUESTS_PER_HOUR, DEFAULT_BACKGROUND_SHARE
            _BUDGET = YouTubeRequestBudget(
                max_per_hour,
                share,
                state_path=COOLDOWN_STATE_PATH,
                ledger_path=EXTERNAL_LEDGER_PATH,
            )
        return _BUDGET


def _compact_ledger(path: Path) -> None:
    """Drop expired lines once the ledger grows; caller holds the ledger lock."""
    try:
        if path.stat().st_size < LEDGER_COMPACT_BYTES:
            return
        wall = time.time()
        keep = [ln for ln in path.read_text(encoding="utf-8").splitlines() if _ledger_stamp(ln, wall)]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(ln + "\n" for ln in keep), encoding="utf-8")
        tmp.replace(path)
    except FileNotFoundError:
        return


def _ledger_stamp(line: str, wall: float) -> Optional[float]:
    try:
        stamp = float(json.loads(line)["t"])
    except (ValueError, KeyError, TypeError):
        return None
    return stamp if wall - stamp < WINDOW_SEC else None


def _ledger_kind(line: str) -> str:
    return BACKGROUND if json.loads(line).get("k") == BACKGROUND else ON_AIR


def _ledger_age(line: str, wall: float) -> Optional[float]:
    stamp = _ledger_stamp(line, wall)
    return None if stamp is None else max(0.0, wall - stamp)


def _append_ledger_line(path: Path, kind: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": round(time.time(), 3), "k": kind}) + "\n")


def looks_rate_limited(text: str) -> bool:
    lowered = (text or "").lower().replace("\u2019", "'")
    return any(marker in lowered for marker in RATE_LIMIT_MARKERS)


def looks_bot_check(text: str) -> bool:
    lowered = (text or "").lower().replace("\u2019", "'")
    return any(marker in lowered for marker in BOT_CHECK_MARKERS)


def record_external_request(kind: str = "tunarr") -> None:
    """Append one request another process made with the shared YouTube account."""
    try:
        _append_ledger_line(EXTERNAL_LEDGER_PATH, kind)
    except OSError as exc:
        logger.warning("YouTube budget: cannot record external request: %s", exc)


def wait_youtube_download_gap(
    gap: Optional[float] = None, path: Optional[Path] = None
) -> None:
    """Sleep until at least ``gap`` seconds have passed since the last YouTube download."""
    gap = DOWNLOAD_GAP_SEC if gap is None else gap
    path = LAST_DOWNLOAD_PATH if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(path) + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            last = 0.0
            try:
                last = float(path.read_text(encoding="utf-8").strip() or 0.0)
            except (OSError, ValueError):
                last = 0.0
            wait = max(0.0, float(gap) - (time.time() - last))
            if wait > 0:
                time.sleep(wait)
            path.write_text(f"{time.time():.3f}\n", encoding="utf-8")
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def acquire_youtube_slot(kind: str = ON_AIR) -> bool:
    """Shared-ledger slot for any code path that calls YouTube."""
    return youtube_budget().acquire_shared(kind)


def reset_youtube_budget_for_tests() -> None:
    global _BUDGET
    with _BUDGET_GUARD:
        _BUDGET = None
