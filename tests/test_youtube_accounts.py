"""Sticky failover between two YouTube cookie files."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from streamtv.utils.youtube_cookies import readonly_cookiefile
from streamtv.youtube import accounts
from streamtv.youtube.accounts import (
    FALLBACK,
    PRIMARY,
    active_cookiefile,
    fallback_ready,
    switch_after_rate_limit,
)
from streamtv.youtube.request_budget import ON_AIR, YouTubeRequestBudget

HOLD_SEC = 600.0


def _signed_in_cookies(token: str) -> str:
    return (
        "# Netscape HTTP Cookie File\n"
        f".youtube.com\tTRUE\t/\tTRUE\t1818106810\tLOGIN_INFO\t{token}\n"
        f".youtube.com\tTRUE\t/\tTRUE\t1818106810\t__Secure-3PSID\t{token}-sid\n"
    )


def _write_pair(tmp_path: Path) -> tuple[Path, Path]:
    primary = tmp_path / "youtube_cookies.txt"
    fallback = tmp_path / "youtube_fallback_cookies.txt"
    primary.write_text(_signed_in_cookies("primary"), encoding="utf-8")
    fallback.write_text(_signed_in_cookies("fallback"), encoding="utf-8")
    accounts.configure_cookie_paths(
        str(primary),
        str(fallback),
        state_path=tmp_path / "youtube_account_state.json",
    )
    return primary, fallback


def test_no_fallback_keeps_primary(tmp_path: Path) -> None:
    primary = tmp_path / "youtube_cookies.txt"
    primary.write_text(_signed_in_cookies("primary"), encoding="utf-8")
    accounts.configure_cookie_paths(
        str(primary), None, state_path=tmp_path / "state.json"
    )
    assert not fallback_ready()
    assert switch_after_rate_limit(HOLD_SEC) is False
    assert active_cookiefile(str(primary)) == str(primary)


def test_rate_limit_switches_to_fallback(tmp_path: Path) -> None:
    primary, fallback = _write_pair(tmp_path)
    before_primary = primary.read_bytes()
    before_fallback = fallback.read_bytes()
    assert active_cookiefile(str(primary)) == str(primary.resolve())
    assert switch_after_rate_limit(HOLD_SEC) is True
    assert active_cookiefile(str(primary)) == str(fallback.resolve())
    assert primary.read_bytes() == before_primary
    assert fallback.read_bytes() == before_fallback
    state = json.loads((tmp_path / "youtube_account_state.json").read_text())
    assert state["active"] == FALLBACK


def test_second_limit_pauses_when_both_accounts_are_limited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary, fallback = _write_pair(tmp_path)
    now = time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now)
    assert switch_after_rate_limit(HOLD_SEC) is True
    monkeypatch.setattr(accounts.time, "time", lambda: now + accounts.GRACE_SEC + 1)
    assert switch_after_rate_limit(HOLD_SEC) is False
    state = json.loads((tmp_path / "youtube_account_state.json").read_text())
    assert state["limited_until"][PRIMARY] > now
    assert state["limited_until"][FALLBACK] > now
    assert active_cookiefile(str(primary)) in {str(primary.resolve()), str(fallback.resolve())}


def test_grace_period_ignores_duplicate_report(tmp_path: Path) -> None:
    primary, fallback = _write_pair(tmp_path)
    assert switch_after_rate_limit(HOLD_SEC) is True
    assert switch_after_rate_limit(HOLD_SEC) is True
    state = json.loads((tmp_path / "youtube_account_state.json").read_text())
    assert state["active"] == FALLBACK
    assert float(state["limited_until"][FALLBACK]) == 0.0
    assert active_cookiefile(str(primary)) == str(fallback.resolve())


def test_corrupt_state_file_uses_primary(tmp_path: Path) -> None:
    primary, _fallback = _write_pair(tmp_path)
    state_path = tmp_path / "youtube_account_state.json"
    state_path.write_text("{not json", encoding="utf-8")
    assert active_cookiefile(str(primary)) == str(primary.resolve())


def test_same_file_fallback_is_refused(tmp_path: Path) -> None:
    primary = tmp_path / "youtube_cookies.txt"
    primary.write_text(_signed_in_cookies("primary"), encoding="utf-8")
    accounts.configure_cookie_paths(
        str(primary), str(primary), state_path=tmp_path / "state.json"
    )
    assert not fallback_ready()
    assert switch_after_rate_limit(HOLD_SEC) is False


def test_identical_cookie_bytes_are_refused(tmp_path: Path) -> None:
    primary = tmp_path / "youtube_cookies.txt"
    fallback = tmp_path / "youtube_fallback_cookies.txt"
    text = _signed_in_cookies("same")
    primary.write_text(text, encoding="utf-8")
    fallback.write_text(text, encoding="utf-8")
    accounts.configure_cookie_paths(
        str(primary), str(fallback), state_path=tmp_path / "state.json"
    )
    assert not fallback_ready()
    assert switch_after_rate_limit(HOLD_SEC) is False


def test_readonly_cookiefile_copies_active_account(tmp_path: Path) -> None:
    primary, fallback = _write_pair(tmp_path)
    assert switch_after_rate_limit(HOLD_SEC) is True
    with readonly_cookiefile(str(primary)) as copied:
        assert copied is not None
        assert Path(copied).read_text(encoding="utf-8") == fallback.read_text(encoding="utf-8")
    assert primary.read_text(encoding="utf-8") == _signed_in_cookies("primary")
    assert fallback.read_text(encoding="utf-8") == _signed_in_cookies("fallback")


def test_budget_does_not_pause_after_account_switch(tmp_path: Path) -> None:
    _write_pair(tmp_path)
    budget = YouTubeRequestBudget(4, 0.5)
    assert budget.note_rate_limited(HOLD_SEC) is False
    assert budget.cooldown_remaining() == 0
    assert budget.try_acquire(ON_AIR)


def test_leftover_cooldown_switches_to_fallback(tmp_path: Path) -> None:
    _write_pair(tmp_path)
    state = tmp_path / "cooldown"
    state.write_text(f"{time.time() + HOLD_SEC:.0f}\n")
    budget = YouTubeRequestBudget(4, 0.5, state_path=state)
    assert budget.cooldown_remaining() == 0
    assert not state.exists()
    from streamtv.youtube.accounts import FALLBACK, active_account

    assert active_account() == FALLBACK
    assert budget.try_acquire(ON_AIR)


def test_budget_pauses_when_no_fallback_is_configured() -> None:
    budget = YouTubeRequestBudget(4, 0.5)
    assert budget.note_rate_limited(HOLD_SEC) is True
    assert budget.cooldown_remaining() > 0
    assert not budget.try_acquire(ON_AIR)
