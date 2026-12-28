"""AI Ops add-on status helpers (no live GitHub required for package checks)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamtv.addons import ai_ops


def test_package_present_on_dev_tree() -> None:
    assert (ai_ops.package_dir() / "main.py").is_file()
    assert ai_ops._package_version() is not None


def test_status_without_release(monkeypatch) -> None:
    monkeypatch.setattr(
        ai_ops,
        "_fetch_release_asset",
        lambda: {"available": False, "error": "none", "assets": []},
    )
    monkeypatch.setattr(ai_ops, "_wired_hosts", lambda: {h: False for h in ai_ops.EXPECTED_HOSTS})
    st = ai_ops.status()
    assert st["package_present"] is True
    assert st["app_download_available"] is False
    assert st["mode"] in ("package", "app")


def test_install_app_refuses_when_unpublished(monkeypatch) -> None:
    monkeypatch.setattr(
        ai_ops,
        "_fetch_release_asset",
        lambda: {"available": False, "error": "No asset", "assets": []},
    )
    monkeypatch.setattr(
        ai_ops, "install_local_app", lambda: {"ok": False, "error": "no local build"}
    )
    out = ai_ops.install_app()
    assert out["ok"] is False
    assert "fallback" in out
