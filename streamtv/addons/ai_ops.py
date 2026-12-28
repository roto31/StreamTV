"""StreamTV AI Ops add-on status, host wiring, and future .app install.

Phase 1: package lives in the StreamTV tree (`mcp_streamtv_ops/`). A signed
`StreamTV AI Ops.app` GitHub release asset is the long-term install path; until
that ships, Settings enables the in-tree observe MCP and wires AI hosts.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

PUBLIC_REPO = os.environ.get("STREAMTV_PUBLIC_REPO", "roto31/StreamTV")
APP_NAME = "StreamTV AI Ops.app"
APP_ASSET_PREFIX = "StreamTV-AI-Ops-"
STATE_DIR = Path.home() / "Library" / "Application Support" / "StreamTV" / "addons" / "ai-ops"
STATE_FILE = STATE_DIR / "state.json"
APP_INSTALL_DIR = Path.home() / "Applications"
EXPECTED_HOSTS = ("cursor", "claude-desktop", "vscode", "claude-code")
VENV_NAME = ".venv-ops"
REQUIREMENTS = "requirements-mcp-streamtv-ops.txt"
PIP_TIMEOUT_SEC = 600
RELEASE_FETCH_TIMEOUT_SEC = 20


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def package_dir() -> Path:
    return repo_root() / "mcp_streamtv_ops"


def venv_python() -> Path:
    return repo_root() / VENV_NAME / "bin" / "python"


def app_bundle_path() -> Path:
    return APP_INSTALL_DIR / APP_NAME


def _load_state() -> Dict[str, Any]:
    try:
        if STATE_FILE.is_file():
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("ai-ops state read failed: %s", exc)
    return {}


def _save_state(data: Dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _package_version() -> Optional[str]:
    init_py = package_dir() / "__init__.py"
    if not init_py.is_file():
        return None
    for line in init_py.read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    return None


def _wired_hosts() -> Dict[str, bool]:
    home = Path.home()
    checks = {
        "cursor": home / ".cursor" / "mcp.json",
        "claude-desktop": home
        / "Library"
        / "Application Support"
        / "Claude"
        / "claude_desktop_config.json",
        "vscode": home / "Library" / "Application Support" / "Code" / "User" / "mcp.json",
    }
    out: Dict[str, bool] = {}
    for host, path in checks.items():
        present = False
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8") or "{}")
                servers = data.get("mcpServers") or data.get("servers") or {}
                present = "streamtv-ai-ops" in servers
        except (OSError, json.JSONDecodeError):
            present = False
        out[host] = present
    # Claude Code: best-effort via CLI list
    claude = shutil.which("claude")
    if claude:
        try:
            proc = subprocess.run(
                [claude, "mcp", "list"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            out["claude-code"] = "streamtv-ai-ops" in (proc.stdout or "")
        except (OSError, subprocess.SubprocessError):
            out["claude-code"] = False
    else:
        out["claude-code"] = False
    return out


def _fetch_release_asset() -> Dict[str, Any]:
    url = f"https://api.github.com/repos/{PUBLIC_REPO}/releases/latest"
    req = Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "StreamTV-AI-Ops"},
    )
    try:
        with urlopen(req, timeout=RELEASE_FETCH_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (URLError, HTTPError, TimeoutError, json.JSONDecodeError) as exc:
        return {"available": False, "error": str(exc), "assets": []}

    assets = []
    chosen = None
    for asset in data.get("assets") or []:
        name = asset.get("name") or ""
        entry = {
            "name": name,
            "browser_download_url": asset.get("browser_download_url"),
            "size": asset.get("size"),
        }
        assets.append(entry)
        if name.startswith(APP_ASSET_PREFIX) and (
            name.endswith(".zip") or name.endswith(".dmg")
        ):
            chosen = entry
    return {
        "available": chosen is not None,
        "asset": chosen,
        "tag_name": data.get("tag_name"),
        "html_url": data.get("html_url"),
        "assets": assets,
        "error": None if chosen else "No StreamTV-AI-Ops-*.zip/dmg on latest release",
    }


def status() -> Dict[str, Any]:
    pkg = package_dir()
    py = venv_python()
    app = app_bundle_path()
    release = _fetch_release_asset()
    state = _load_state()
    return {
        "addon": "ai-ops",
        "profile": "observe",
        "package_present": (pkg / "main.py").is_file(),
        "package_version": _package_version(),
        "package_path": str(pkg) if pkg.is_dir() else None,
        "venv_ready": py.is_file(),
        "venv_python": str(py) if py.is_file() else None,
        "app_installed": app.is_dir(),
        "app_path": str(app) if app.is_dir() else None,
        "app_download_available": bool(release.get("available")),
        "release": release,
        "wired_hosts": _wired_hosts(),
        "hosts": list(EXPECTED_HOSTS),
        "enabled": bool(state.get("enabled")),
        "last_wire": state.get("last_wire"),
        "mode": "app" if app.is_dir() else ("package" if (pkg / "main.py").is_file() else "missing"),
        "notes": (
            "Signed StreamTV AI Ops.app not on GitHub yet — Enable uses in-tree "
            "mcp_streamtv_ops (observe-only)."
            if not release.get("available")
            else "App asset available for download."
        ),
    }


def ensure_venv() -> Dict[str, Any]:
    root = repo_root()
    req = root / REQUIREMENTS
    if not req.is_file():
        return {"ok": False, "error": f"Missing {REQUIREMENTS}"}
    venv_dir = root / VENV_NAME
    if not (venv_dir / "bin" / "python").is_file():
        proc = subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0:
            return {
                "ok": False,
                "error": f"venv create failed: {(proc.stderr or proc.stdout or '')[-1500:]}",
            }
    pip = venv_dir / "bin" / "pip"
    proc = subprocess.run(
        [str(pip), "install", "-q", "-r", str(req)],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=PIP_TIMEOUT_SEC,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "error": f"pip install failed: {(proc.stderr or proc.stdout or '')[-1500:]}",
        }
    return {"ok": True, "python": str(venv_dir / "bin" / "python")}


def wire_hosts(hosts: List[str], *, mode: str = "apply") -> Dict[str, Any]:
    if mode not in ("apply", "remove", "emit"):
        return {"ok": False, "error": f"invalid mode {mode!r}"}
    selected = [h for h in hosts if h in EXPECTED_HOSTS]
    if not selected:
        return {"ok": False, "error": "No valid hosts selected", "hosts": []}

    env_ready = ensure_venv()
    if not env_ready.get("ok"):
        return env_ready

    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root())
    # Prefer venv interpreter for host configs so Cursor/Claude find mcp deps.
    env["STREAMTV_OPS_LAUNCHER"] = ""  # force python -m until .app ships
    cmd = [
        env_ready["python"],
        "-m",
        "mcp_streamtv_ops.hosts",
        "--mode",
        mode,
    ]
    for host in selected:
        cmd += ["--host", host]

    # hosts.py uses sys.executable for launch_command — run under venv python
    proc = subprocess.run(
        cmd,
        cwd=str(repo_root()),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )
    payload: Dict[str, Any]
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        payload = {"raw_stdout": (proc.stdout or "")[-2000:]}

    ok = proc.returncode == 0
    state = _load_state()
    state["enabled"] = mode == "apply" and ok
    state["last_wire"] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": mode,
        "hosts": selected,
        "ok": ok,
    }
    _save_state(state)
    return {
        "ok": ok,
        "mode": mode,
        "hosts": selected,
        "returncode": proc.returncode,
        "stderr": (proc.stderr or "")[-1500:],
        "result": payload,
        "status": status(),
    }


def install_app() -> Dict[str, Any]:
    """Prefer local built app; else download signed release asset when published."""
    local = install_local_app()
    if local.get("ok"):
        return local
    release = _fetch_release_asset()
    if not release.get("available"):
        return {
            "ok": False,
            "error": release.get("error") or "AI Ops app not published yet",
            "fallback": (
                "Build locally: bash packaging/ai-ops/build_ai_ops_app.sh "
                "then Install again; or use Enable (in-tree MCP)."
            ),
            "local": local,
            "status": status(),
        }
    return {
        "ok": False,
        "error": "GitHub asset download/install not wired yet — use local build",
        "release": release,
        "status": status(),
    }


def build_local_app() -> Dict[str, Any]:
    script = repo_root() / "packaging" / "ai-ops" / "build_ai_ops_app.sh"
    if not script.is_file():
        return {"ok": False, "error": f"missing {script}"}
    proc = subprocess.run(
        ["bash", str(script)],
        cwd=str(repo_root()),
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "")[-3000:],
        "stderr": (proc.stderr or "")[-2000:],
        "app": str(repo_root() / "dist" / "ai-ops" / APP_NAME),
    }


def install_local_app() -> Dict[str, Any]:
    """Copy dist/ai-ops/StreamTV AI Ops.app → ~/Applications (ad-hoc signed OK)."""
    built = repo_root() / "dist" / "ai-ops" / APP_NAME
    if not built.is_dir():
        return {"ok": False, "error": f"No local build at {built}. Run build first."}
    APP_INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    dest = app_bundle_path()
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(built, dest)
    launcher = dest / "Contents" / "MacOS" / "streamtv-ops-mcp"
    state = _load_state()
    state["app_installed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["app_path"] = str(dest)
    _save_state(state)
    # Point host wiring at the app launcher on next enable
    if launcher.is_file():
        os.environ["STREAMTV_OPS_LAUNCHER"] = str(launcher)
    return {"ok": True, "app_path": str(dest), "launcher": str(launcher), "status": status()}


def apply_window_status() -> Dict[str, Any]:
    from mcp_streamtv_ops import guards

    return guards.apply_window_status()


def open_apply_window(minutes: int = 30, reason: str = "settings") -> Dict[str, Any]:
    from mcp_streamtv_ops import guards

    return guards.open_apply_window(minutes=minutes, reason=reason, opened_by="settings")


def close_apply_window() -> Dict[str, Any]:
    from mcp_streamtv_ops import guards

    return guards.close_apply_window()


async def run_watcher_once(*, notify: bool = False, preview_heals: bool = True) -> Dict[str, Any]:
    """Run one watcher scan in-process (observe + optional dry-run heals)."""
    from mcp_streamtv_ops.watcher import run_once

    return await run_once(notify=notify, preview_heals=preview_heals, apply_heals=False)
