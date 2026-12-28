"""Shared pytest fixtures for clean-CI HTTP tests.

GitHub-hosted runners have no operator ``config.yaml`` / ``streamtv.db``.
Disable API-key middleware for mutating requests and ensure SQLite tables exist
(``TestClient`` without a context manager does not run app lifespan / ``init_db``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from streamtv.config import config
from streamtv.database import init_db


@pytest.fixture(autouse=True)
def _clean_ci_http_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.security, "api_key_required", False)
    monkeypatch.setattr(config.security, "access_token", None)
    init_db()


@pytest.fixture(autouse=True)
def _fresh_youtube_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from streamtv.youtube import request_budget

    monkeypatch.setattr(
        request_budget, "COOLDOWN_STATE_PATH", tmp_path / "youtube_rate_limit_until"
    )
    monkeypatch.setattr(
        request_budget, "EXTERNAL_LEDGER_PATH", tmp_path / "youtube_external_requests.jsonl"
    )
    monkeypatch.setattr(
        request_budget, "LAST_DOWNLOAD_PATH", tmp_path / "youtube_last_download"
    )
    monkeypatch.setattr(request_budget, "DOWNLOAD_GAP_SEC", 0.0)
    request_budget.reset_youtube_budget_for_tests()
    from streamtv.youtube import accounts

    accounts.reset_accounts_for_tests()
    accounts.configure_cookie_paths(
        None,
        None,
        state_path=tmp_path / "youtube_account_state.json",
    )
