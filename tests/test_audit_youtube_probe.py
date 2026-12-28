"""YouTube URL audit must not treat a session rate-limit as a dead video."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_unified_channel_urls.py"
spec = importlib.util.spec_from_file_location("audit_unified_channel_urls", SCRIPT)
assert spec and spec.loader
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

RATE_LIMIT_MSG = (
    "ERROR: [youtube] M43wsiNBwmo: Video unavailable. This content isn't available, "
    "try again later. The current session has been rate-limited by YouTube for up to an hour."
)


def test_rate_limit_message_is_uncertain_not_unavailable() -> None:
    assert audit.youtube_error_status(RATE_LIMIT_MSG) == "uncertain"


def test_bot_check_is_uncertain() -> None:
    assert audit.youtube_error_status("Sign in to confirm you're not a bot") == "uncertain"


def test_true_unavailable_stays_unavailable() -> None:
    assert audit.youtube_error_status("ERROR: [youtube] abc: Video unavailable") == "unavailable"


def test_rate_limit_cache_entry_is_not_reused() -> None:
    entry = {
        "status": "unavailable",
        "detail": RATE_LIMIT_MSG,
        "checked_at": 1.0,
    }
    assert audit._cache_entry_reusable(entry) is False


def test_ok_cache_entry_is_reused() -> None:
    entry = {"status": "ok", "detail": "Title", "checked_at": 1.0}
    assert audit._cache_entry_reusable(entry) is True
