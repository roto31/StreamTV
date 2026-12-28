"""Heal-gated tools + watcher guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_streamtv_ops import guards


def test_apply_window_blocks_then_allows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guards, "STATE_DIR", tmp_path)
    monkeypatch.setattr(guards, "APPLY_WINDOW_FILE", tmp_path / "apply_window.json")
    monkeypatch.setattr(guards, "COOLDOWN_FILE", tmp_path / "cooldowns.json")
    monkeypatch.setattr(guards, "JOURNAL_FILE", tmp_path / "journal.jsonl")
    monkeypatch.delenv("STREAMTV_OPS_ALLOW_APPLY", raising=False)

    assert guards.require_apply_allowed(dry_run=True) is None
    assert guards.require_apply_allowed(dry_run=False)
    guards.open_apply_window(minutes=5, reason="test")
    assert guards.require_apply_allowed(dry_run=False) is None
    guards.close_apply_window()
    assert guards.require_apply_allowed(dry_run=False)


def test_cooldown_and_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guards, "STATE_DIR", tmp_path)
    monkeypatch.setattr(guards, "COOLDOWN_FILE", tmp_path / "cooldowns.json")
    monkeypatch.setattr(guards, "JOURNAL_FILE", tmp_path / "journal.jsonl")
    assert guards.check_cooldown("heal_stalled_ffmpeg") is None
    guards.mark_apply("heal_stalled_ffmpeg", ok=True)
    assert guards.check_cooldown("heal_stalled_ffmpeg")
    guards.journal({"kind": "test", "ok": True})
    lines = (tmp_path / "journal.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(lines[-1])["kind"] == "test"


def test_heal_profile_registers_destructive_tools() -> None:
    pytest.importorskip("mcp")
    from mcp_streamtv_ops.profiles import PROFILES, is_read_only

    assert "heal" in PROFILES
    assert "ops_heal_stalled_ffmpeg" in PROFILES["heal"]
    assert is_read_only("ops_health")
    assert not is_read_only("ops_heal_stalled_ffmpeg")


@pytest.mark.anyio
async def test_heal_server_marks_destructive() -> None:
    pytest.importorskip("mcp")
    from mcp_streamtv_ops.main import build_server

    server = build_server("heal")
    tools = {t.name: t for t in await server.list_tools()}
    assert tools["ops_health"].annotations.read_only_hint is True
    assert tools["ops_heal_stalled_ffmpeg"].annotations.destructive_hint is True
