#!/usr/bin/env python3
"""Install the Archive relay service and the Tunarr yt-dlp wrapper.

Dry run by default. ``--apply`` writes the LaunchAgent and wrapper settings and
points Tunarr at the wrapper. ``--ffmpeg-dir`` also switches Tunarr's FFmpeg.
``--uninstall`` removes the LaunchAgent and leaves caches and state in place.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import sysconfig
import time
from pathlib import Path
from typing import Any, Dict
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LABEL = "com.streamtv.archive-relay"
RELAY_PORT = 8412
HEALTH_WAIT_SEC = 20
PROFILE_NAME = "StreamTV 1080p VideoToolbox"
PROFILE_BITRATE_KBPS = 6000
PROFILE_WIDTH = 1920
PROFILE_HEIGHT = 1080
HTTP_TIMEOUT_SEC = 30


def _api(url: str, method: str = "GET", body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def _abs(path: str) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else ROOT / p


def wrapper_settings() -> Dict[str, Any]:
    from streamtv.config import config
    from streamtv.ffmpeg.constants import YOUTUBE_PLAYER_CLIENTS, youtube_stream_selector

    settings: Dict[str, Any] = {
        "tree": str(ROOT),
        "python": sys.executable,
        "site_packages": sysconfig.get_paths()["purelib"],
        "youtube_cache_dir": str(_abs(str(config.cache.cache_directory)) / "youtube"),
        "relay_base": f"http://127.0.0.1:{RELAY_PORT}",
        "streamtv_base": f"http://127.0.0.1:{int(config.server.port)}",
        "max_requests_per_hour": int(config.youtube.max_requests_per_hour),
        "player_clients": ",".join(YOUTUBE_PLAYER_CLIENTS),
        "format_selector": youtube_stream_selector(),
        "ffmpeg_location": str(config.ffmpeg.ffmpeg_path),
    }
    if config.youtube.js_runtime:
        settings["js_runtime"] = str(config.youtube.js_runtime)
    if config.youtube.cookies_file:
        settings["cookie_file"] = str(_abs(str(config.youtube.cookies_file)))
    fallback = getattr(config.youtube, "fallback_cookies_file", None)
    if fallback:
        settings["fallback_cookie_file"] = str(_abs(str(fallback)))
    return settings


def relay_plist(cap_gb: float, log_dir: Path) -> Dict[str, Any]:
    env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
    log = str(log_dir / "archive-relay.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [
            sys.executable, "-m", "streamtv.addons.archive_relay",
            "--tree", str(ROOT), "--port", str(RELAY_PORT), "--cap-gb", str(cap_gb),
        ],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def install_wrapper(bin_dir: Path) -> Path:
    """Write wrapper settings and a launcher Tunarr can execute."""
    (ROOT / "scripts" / "tunarr_yt_dlp.json").write_text(
        json.dumps(wrapper_settings(), indent=2) + "\n", encoding="utf-8"
    )
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "tunarr-yt-dlp"
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'scripts' / 'tunarr_yt_dlp.py'))}"
    target.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    target.chmod(0o755)
    return target


def configure_tunarr(base: str, wrapper: Path, ffmpeg_dir: str) -> None:
    tools = _api(f"{base}/api/system/remote-stream-tools", "PUT", {"ytDlpExecutablePath": str(wrapper)})
    if not ((tools or {}).get("ytDlp") or {}).get("available"):
        raise RuntimeError(f"Tunarr could not run {wrapper}")
    if ffmpeg_dir:
        current = _api(f"{base}/api/ffmpeg-settings")
        current["ffmpegExecutablePath"] = str(Path(ffmpeg_dir) / "ffmpeg")
        current["ffprobeExecutablePath"] = str(Path(ffmpeg_dir) / "ffprobe")
        _api(f"{base}/api/ffmpeg-settings", "PUT", current)
    profiles = _api(f"{base}/api/transcode_configs") or []
    if any(p.get("name") == PROFILE_NAME for p in profiles):
        return
    seed = next((p for p in profiles if p.get("hardwareAccelerationMode") == "videotoolbox"), None)
    if seed is None:
        print("No VideoToolbox profile in Tunarr to copy; new channels use Tunarr's default.")
        return
    profile = {k: v for k, v in seed.items() if k != "id"}
    profile.update(
        name=PROFILE_NAME,
        resolution={"widthPx": PROFILE_WIDTH, "heightPx": PROFILE_HEIGHT},
        videoFormat="h264",
        audioFormat="aac",
        # The etv-next engine ignores frame-rate normalization.
        normalizeFrameRate=False,
        disableChannelOverlay=False,
        videoBitRate=PROFILE_BITRATE_KBPS,
        videoBufferSize=PROFILE_BITRATE_KBPS * 2,
        errorScreen="pic",
        errorScreenAudio="silent",
    )
    if "isDefault" in profile:
        profile["isDefault"] = False
    _api(f"{base}/api/transcode_configs", "POST", profile)


def load_agent(domain: str, plist_path: Path) -> None:
    """Replace any running relay agent; launchd finishes a bootout asynchronously."""
    service = f"{domain}/{LABEL}"
    subprocess.run(["launchctl", "bootout", service], check=False, capture_output=True)
    deadline = time.time() + HEALTH_WAIT_SEC
    while time.time() < deadline:
        if subprocess.run(["launchctl", "print", service], check=False, capture_output=True).returncode != 0:
            break
        time.sleep(0.5)
    result = subprocess.run(["launchctl", "bootstrap", domain, str(plist_path)], check=False, capture_output=True, text=True)
    while result.returncode != 0 and time.time() < deadline:
        time.sleep(1)
        result = subprocess.run(["launchctl", "bootstrap", domain, str(plist_path)], check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"launchctl bootstrap failed: {result.stderr.strip()}")


def wait_for_relay() -> bool:
    deadline = time.time() + HEALTH_WAIT_SEC
    while time.time() < deadline:
        try:
            if _api(f"http://127.0.0.1:{RELAY_PORT}/health").get("ok"):
                return True
        except (URLError, OSError, ValueError):
            pass
        time.sleep(1)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--tunarr-url", default="http://127.0.0.1:8000")
    parser.add_argument("--cap-gb", type=float, default=10.0)
    parser.add_argument("--ffmpeg-dir", default="", help="Folder holding the ffmpeg Tunarr should use")
    parser.add_argument("--bin-dir", default=str(Path.home() / "bin"))
    args = parser.parse_args()

    os.chdir(ROOT)
    domain = f"gui/{os.getuid()}"
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    log_dir = Path(os.environ.get("STREAMTV_LOG_DIR") or Path.home() / "Library" / "Logs" / "StreamTV")
    bin_dir = Path(args.bin_dir).expanduser()

    if args.uninstall:
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False)
        plist_path.unlink(missing_ok=True)
        print(f"Removed {LABEL}")
        return 0
    if args.ffmpeg_dir and not shutil.which("ffmpeg", path=args.ffmpeg_dir):
        print(f"No ffmpeg in {args.ffmpeg_dir}", file=sys.stderr)
        return 1

    from streamtv.utils.ca_bundle import ensure_ca_bundle, install_ca_bundle

    ca = install_ca_bundle() if args.apply else ensure_ca_bundle()
    if not ca.ok:
        print(f"HTTPS certificates: {ca.detail}", file=sys.stderr)
        if args.apply:
            return 1

    plist = relay_plist(args.cap_gb, log_dir)
    if not args.apply:
        print(json.dumps({"relay": plist, "wrapper": wrapper_settings(), "ca_bundle": ca.detail}, indent=2))
        print("Dry run. Re-run with --apply to install.")
        return 0

    log_dir.mkdir(parents=True, exist_ok=True)
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    plist_path.write_bytes(plistlib.dumps(plist))
    load_agent(domain, plist_path)
    if not wait_for_relay():
        print(f"Relay did not answer on port {RELAY_PORT}; see {log_dir / 'archive-relay.log'}", file=sys.stderr)
        return 1
    wrapper = install_wrapper(bin_dir)
    configure_tunarr(args.tunarr_url.rstrip("/"), wrapper, args.ffmpeg_dir)
    print(f"Relay running on 127.0.0.1:{RELAY_PORT}; Tunarr uses {wrapper}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
