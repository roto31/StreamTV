"""CA bundle for HTTPS requests made with Python's standard library.

python.org builds for macOS ship without root certificates until
``Install Certificates.command`` is run, so ``urllib`` fails every HTTPS call
with ``CERTIFICATE_VERIFY_FAILED``. StreamTV falls back to the ``certifi``
bundle that ``requirements.txt`` installs.
"""

from __future__ import annotations

import importlib
import logging
import os
import ssl
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CA_ENV = "SSL_CERT_FILE"
PIP_TIMEOUT_SEC = 120
MANUAL_FIX = "run ./venv/bin/python -m pip install -U certifi and restart StreamTV"


@dataclass(frozen=True)
class CABundleStatus:
    ok: bool
    detail: str


def certifi_path() -> Optional[str]:
    try:
        certifi = importlib.import_module("certifi")
    except ImportError:
        return None
    path = str(certifi.where())
    return path if Path(path).is_file() else None


def _has_roots(cafile: Optional[str] = None) -> bool:
    try:
        context = ssl.create_default_context(cafile=cafile)
    except (OSError, ssl.SSLError) as exc:
        logger.warning("CA bundle %s could not be loaded: %s", cafile or "default", exc)
        return False
    if context.cert_store_stats()["x509_ca"] > 0:
        return True
    # A hashed certificate directory loads lazily, so its count starts at 0.
    capath = ssl.get_default_verify_paths().capath
    return cafile is None and bool(capath) and any(Path(capath).iterdir())


def ensure_ca_bundle() -> CABundleStatus:
    """Point this process and its children at certifi when Python has no roots."""
    configured = os.environ.get(CA_ENV)
    if configured:
        if _has_roots(configured):
            return CABundleStatus(True, f"{CA_ENV}={configured}")
        return CABundleStatus(False, f"{CA_ENV}={configured} has no usable certificates; unset it or fix the path")
    if _has_roots():
        return CABundleStatus(True, "Python's own CA bundle")
    bundle = certifi_path()
    if bundle is None or not _has_roots(bundle):
        return CABundleStatus(False, f"No CA bundle found; {MANUAL_FIX}")
    os.environ[CA_ENV] = bundle
    return CABundleStatus(True, f"certifi ({bundle})")


def install_ca_bundle() -> CABundleStatus:
    """Setup helper: install certifi into this venv when it is missing."""
    status = ensure_ca_bundle()
    if status.ok or os.environ.get(CA_ENV) or certifi_path() is not None:
        return status
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "certifi"],
            capture_output=True,
            text=True,
            timeout=PIP_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("certifi install failed: %s", exc)
        return status
    if proc.returncode != 0:
        logger.warning("certifi install failed: %s", (proc.stderr or proc.stdout or "").strip()[-300:])
        return status
    importlib.invalidate_caches()
    return ensure_ca_bundle()


def tls_context() -> ssl.SSLContext:
    """Verified TLS context that works even when Python ships no roots."""
    configured = os.environ.get(CA_ENV)
    if configured:
        return ssl.create_default_context(cafile=configured)
    return ssl.create_default_context(cafile=certifi_path())


if __name__ == "__main__":
    result = ensure_ca_bundle()
    print(result.detail)
    raise SystemExit(0 if result.ok else 1)
