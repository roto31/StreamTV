"""CA bundle fallback for Python builds without root certificates."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from streamtv.utils import ca_bundle


@pytest.fixture(autouse=True)
def _no_env_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ca_bundle.CA_ENV, "placeholder")
    monkeypatch.delenv(ca_bundle.CA_ENV)


def _python_without_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    real = ca_bundle._has_roots
    monkeypatch.setattr(ca_bundle, "_has_roots", lambda cafile=None: bool(cafile) and real(cafile))


def test_falls_back_to_certifi(monkeypatch: pytest.MonkeyPatch) -> None:
    _python_without_roots(monkeypatch)
    status = ca_bundle.ensure_ca_bundle()
    assert status.ok
    assert os.environ[ca_bundle.CA_ENV] == ca_bundle.certifi_path()


def test_keeps_python_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ca_bundle, "_has_roots", lambda cafile=None: True)
    assert ca_bundle.ensure_ca_bundle().ok
    assert ca_bundle.CA_ENV not in os.environ


def test_reports_bad_configured_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(ca_bundle.CA_ENV, str(tmp_path / "missing.pem"))
    assert not ca_bundle.install_ca_bundle().ok


def test_setup_installs_missing_certifi(monkeypatch: pytest.MonkeyPatch) -> None:
    _python_without_roots(monkeypatch)
    bundle = ca_bundle.certifi_path()
    installed: list[str] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        installed.append(cmd[-1])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ca_bundle, "certifi_path", lambda: bundle if installed else None)
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert ca_bundle.install_ca_bundle().ok
    assert installed == ["certifi"]


def test_tls_context_has_roots() -> None:
    assert ca_bundle.tls_context().cert_store_stats()["x509_ca"] > 0
