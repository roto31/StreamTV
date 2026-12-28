"""Two YouTube cookie files with sticky failover after a rate limit.

Account 1 stays in the primary cookies file. Account 2 stays in the fallback
file. Switching only records which file is active. Standard library only so
the Tunarr wrapper can import this module without loading StreamTV config.
"""

from __future__ import annotations

import fcntl
import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

logger = logging.getLogger(__name__)

PRIMARY = "primary"
FALLBACK = "fallback"
STATE_PATH = Path("data") / "youtube_account_state.json"
GRACE_SEC = 60.0
_CORE_AUTH_COOKIES = frozenset({"__Secure-3PSID", "__Secure-1PSID", "SAPISID"})

_primary_override: Optional[str] = None
_fallback_override: Optional[str] = None
_paths_pinned = False
_warned_fallback = False


def configure_cookie_paths(
    primary: Optional[str],
    fallback: Optional[str],
    *,
    state_path: Optional[Path] = None,
) -> None:
    """Pin cookie paths (Tunarr wrapper and tests)."""
    global _primary_override, _fallback_override, STATE_PATH, _warned_fallback, _paths_pinned
    _primary_override = primary
    _fallback_override = fallback
    _paths_pinned = True
    if state_path is not None:
        STATE_PATH = state_path
    _warned_fallback = False


def reset_accounts_for_tests() -> None:
    global _primary_override, _fallback_override, STATE_PATH, _warned_fallback, _paths_pinned
    _primary_override = None
    _fallback_override = None
    _paths_pinned = False
    STATE_PATH = Path("data") / "youtube_account_state.json"
    _warned_fallback = False


def _config_paths() -> tuple[Optional[str], Optional[str]]:
    if _paths_pinned:
        return _primary_override, _fallback_override
    try:
        from streamtv.config import config

        return (
            getattr(config.youtube, "cookies_file", None),
            getattr(config.youtube, "fallback_cookies_file", None),
        )
    except Exception as exc:
        logger.warning("YouTube accounts: config unavailable: %s", exc)
        return None, None


def _resolve(path: Optional[str]) -> Optional[Path]:
    if not path:
        return None
    resolved = Path(path).expanduser()
    if not resolved.is_absolute():
        resolved = Path.cwd() / resolved
    try:
        return resolved.resolve()
    except OSError:
        return resolved


def _cookie_names(path: Path) -> set[str]:
    names: set[str] = set()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return names
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain = parts[0].lower().lstrip(".")
        if domain == "youtube.com" or domain.endswith(".youtube.com"):
            names.add(parts[5])
    return names


def _signed_in(path: Path) -> bool:
    names = _cookie_names(path)
    return "LOGIN_INFO" in names and bool(names & _CORE_AUTH_COOKIES)


def _warn_once(message: str, *args: object) -> None:
    global _warned_fallback
    if _warned_fallback:
        return
    _warned_fallback = True
    logger.warning(message, *args)


def fallback_ready(primary: Optional[str] = None, fallback: Optional[str] = None) -> bool:
    """True when the fallback file is a distinct, signed-in YouTube export."""
    cfg_primary, cfg_fallback = _config_paths()
    primary_path = _resolve(primary if primary is not None else cfg_primary)
    fallback_path = _resolve(fallback if fallback is not None else cfg_fallback)
    if fallback_path is None:
        return False
    if not fallback_path.is_file():
        _warn_once("YouTube fallback cookies file is missing: %s", fallback_path)
        return False
    if primary_path is not None and primary_path == fallback_path:
        _warn_once("YouTube fallback cookies file is the same path as the primary file")
        return False
    if primary_path is not None and primary_path.is_file():
        try:
            if primary_path.read_bytes() == fallback_path.read_bytes():
                _warn_once("YouTube fallback cookies file is identical to the primary file")
                return False
        except OSError as exc:
            logger.warning("YouTube accounts: cannot compare cookie files: %s", exc)
            return False
    if not _signed_in(fallback_path):
        _warn_once("YouTube fallback cookies file is not a signed-in export: %s", fallback_path)
        return False
    return True


def _empty_state() -> dict[str, Any]:
    return {
        "active": PRIMARY,
        "limited_until": {PRIMARY: 0.0, FALLBACK: 0.0},
        "last_switch": 0.0,
    }


def _load_state_unlocked() -> dict[str, Any]:
    state = _empty_state()
    if not STATE_PATH.exists():
        return state
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        logger.warning("YouTube accounts: unreadable state %s: %s", STATE_PATH, exc)
        return state
    if not isinstance(raw, dict):
        logger.warning("YouTube accounts: invalid state %s", STATE_PATH)
        return state
    active = raw.get("active")
    if active in (PRIMARY, FALLBACK):
        state["active"] = active
    limited = raw.get("limited_until")
    if isinstance(limited, dict):
        for key in (PRIMARY, FALLBACK):
            try:
                state["limited_until"][key] = float(limited.get(key) or 0.0)
            except (TypeError, ValueError):
                state["limited_until"][key] = 0.0
    try:
        state["last_switch"] = float(raw.get("last_switch") or 0.0)
    except (TypeError, ValueError):
        state["last_switch"] = 0.0
    return state


def _save_state_unlocked(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


@contextmanager
def _locked_state() -> Iterator[dict[str, Any]]:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(STATE_PATH) + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            state = _load_state_unlocked()
            yield state
            _save_state_unlocked(state)
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def _account_available(account: str, state: dict[str, Any], now: float) -> bool:
    if float(state["limited_until"].get(account) or 0.0) > now:
        return False
    if account == FALLBACK:
        return fallback_ready()
    primary, _fallback = _config_paths()
    primary_path = _resolve(primary)
    return primary_path is None or primary_path.is_file()


def active_account() -> str:
    """Return the sticky active account, falling back if its file disappeared."""
    now = time.time()
    with _locked_state() as state:
        active = state["active"] if state["active"] in (PRIMARY, FALLBACK) else PRIMARY
        if active == FALLBACK and not fallback_ready():
            state["active"] = PRIMARY
            return PRIMARY
        if not _account_available(active, state, now):
            other = FALLBACK if active == PRIMARY else PRIMARY
            if _account_available(other, state, now):
                state["active"] = other
                state["last_switch"] = now
                logger.warning("YouTube accounts: switched to %s", other)
                return other
        return active


def active_cookiefile(primary: Optional[str]) -> Optional[str]:
    """Return the cookie file for the active account.

    A caller-supplied path that is not the configured primary file is left
    unchanged so tests and one-off tools keep using the file they passed.
    """
    cfg_primary, cfg_fallback = _config_paths()
    if not fallback_ready(cfg_primary, cfg_fallback):
        return primary
    primary_resolved = _resolve(primary)
    configured_primary = _resolve(cfg_primary)
    if (
        primary_resolved is not None
        and configured_primary is not None
        and primary_resolved != configured_primary
    ):
        return primary
    if active_account() == FALLBACK:
        fallback_path = _resolve(cfg_fallback)
        if fallback_path is not None:
            return str(fallback_path)
    if primary:
        return primary
    if configured_primary is not None:
        return str(configured_primary)
    return primary


def switch_after_rate_limit(seconds: float) -> bool:
    """Mark the active account limited and switch when the other is free.

    Returns True when a usable account remains (caller must not pause).
    Returns False when every configured account is limited.
    """
    now = time.time()
    hold = max(0.0, float(seconds))
    with _locked_state() as state:
        last_switch = float(state.get("last_switch") or 0.0)
        if last_switch > 0 and now - last_switch < GRACE_SEC:
            logger.info(
                "YouTube accounts: ignoring rate-limit report %.0fs after switch",
                now - last_switch,
            )
            return fallback_ready() or _account_available(PRIMARY, state, now)

        active = state["active"] if state["active"] in (PRIMARY, FALLBACK) else PRIMARY
        if active == FALLBACK and not fallback_ready():
            active = PRIMARY
            state["active"] = PRIMARY
        state["limited_until"][active] = now + hold
        other = FALLBACK if active == PRIMARY else PRIMARY
        if other == FALLBACK and not fallback_ready():
            logger.warning(
                "YouTube accounts: %s is rate-limited; no fallback account is available",
                active,
            )
            return False
        if _account_available(other, state, now):
            state["active"] = other
            state["last_switch"] = now
            logger.warning(
                "YouTube accounts: %s is rate-limited; switched to %s",
                active,
                other,
            )
            return True
        logger.warning("YouTube accounts: both accounts are rate-limited")
        return False


def adopt_fallback_if_primary_paused(remaining_sec: float) -> bool:
    """Use the fallback when a leftover fleet pause belongs to the primary account.

    A cool-down written before the fallback existed still names only one pause.
    If the fallback file is ready, mark the primary limited for the remaining
    time, switch, and tell the caller to clear the fleet pause.
    """
    if remaining_sec <= 0 or not fallback_ready():
        return False
    now = time.time()
    with _locked_state() as state:
        active = state["active"] if state["active"] in (PRIMARY, FALLBACK) else PRIMARY
        if active == FALLBACK and _account_available(FALLBACK, state, now):
            return True
        if not _account_available(FALLBACK, state, now):
            return False
        primary_until = float(state["limited_until"].get(PRIMARY) or 0.0)
        state["limited_until"][PRIMARY] = max(primary_until, now + float(remaining_sec))
        state["active"] = FALLBACK
        state["last_switch"] = now
        logger.warning(
            "YouTube accounts: leftover cool-down belongs to primary; switched to fallback"
        )
        return True


def pause_remaining() -> float:
    """Seconds until the first limited account recovers (0 when one is free)."""
    now = time.time()
    with _locked_state() as state:
        if _account_available(PRIMARY, state, now) or (
            fallback_ready() and _account_available(FALLBACK, state, now)
        ):
            return 0.0
        waits = []
        for account in (PRIMARY, FALLBACK):
            until = float(state["limited_until"].get(account) or 0.0)
            if until > now:
                waits.append(until - now)
        return min(waits) if waits else 0.0
