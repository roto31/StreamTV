#!/usr/bin/env python3
"""yt-dlp wrapper for Tunarr.

YouTube URLs are resolved with the StreamTV player clients, Deno/EJS challenge
solving, and a private copy of the YouTube cookies. Archive URLs that the
add-on mapped return the relay (or StreamTV) item endpoint, so Tunarr never
receives Archive credentials. Cached YouTube files are returned as relay URLs.

Resolved stream URLs are reused until shortly before they expire, which keeps
repeat opens of the same video from spending the shared hourly YouTube budget.
Every resolve is counted in the shared ledger under a file lock, together with
StreamTV's own requests.

Paths come from ``tunarr_yt_dlp.json`` beside this script, or from the
``STREAMTV_TREE`` environment variable. Nothing is hard-coded to one Mac.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import sysconfig
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
SETTINGS_FILE = HERE / "tunarr_yt_dlp.json"
LEDGER_WINDOW_SEC = 3600.0
URL_REUSE_MARGIN_SEC = 600.0
URL_CHECK_TIMEOUT_SEC = 5.0
RATE_LIMIT_BACKOFF_SEC = 3600.0
YOUTUBE_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})")
# HLS manifests put the signed expiry in the path: /expire/1798460431/
PATH_EXPIRE_RE = re.compile(r"/expire/(\d+)(?:/|$)")
RATE_LIMIT_MARKERS = (
    "http error 429",
    "too many requests",
    "rate-limited",
    "rate limited",
    "rate-limit",
    "rate limit",
    "this content isn't available, try again later",
)
DEFAULT_SELECTOR = (
    "best[vcodec^=avc1][acodec^=mp4a][height<=1080]"
    "/bestvideo[vcodec^=avc1][height<=1080]+bestaudio[acodec^=mp4a]"
    "/best[height<=1080]/best"
)


def load_settings() -> Dict[str, Any]:
    raw: Dict[str, Any] = {}
    if SETTINGS_FILE.is_file():
        try:
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"tunarr-yt-dlp: bad settings file: {exc}", file=sys.stderr)
    tree = Path(raw.get("tree") or os.environ.get("STREAMTV_TREE") or HERE.parent)
    cache = Path(raw.get("youtube_cache_dir") or (tree.parent / "streamtv-cache" / "youtube"))
    python = raw.get("python") or sys.executable
    return {
        "tree": tree,
        "python": python,
        "site_packages": raw.get("site_packages") or "",
        "cookie_src": Path(raw.get("cookie_file") or (tree / "data" / "cookies" / "youtube.com_cookies.txt")),
        "cookie_copy": tree / "data" / "addons" / "tunarr_youtube_cookies.txt",
        "fallback_cookie_src": Path(raw["fallback_cookie_file"]) if raw.get("fallback_cookie_file") else None,
        "fallback_cookie_copy": tree / "data" / "addons" / "tunarr_youtube_fallback_cookies.txt",
        "account_state": tree / "data" / "youtube_account_state.json",
        "gated_map": tree / "data" / "addons" / "tunarr_gated_items.json",
        "relay_items": tree / "data" / "addons" / "tunarr_relay_items.json",
        "streamtv_base": str(raw.get("streamtv_base") or "http://127.0.0.1:8410").rstrip("/"),
        "cooldown": tree / "data" / "youtube_rate_limit_until",
        "ledger": tree / "data" / "youtube_external_requests.jsonl",
        "url_cache": tree / "data" / "addons" / "tunarr_youtube_urls.json",
        "max_per_hour": int(raw.get("max_requests_per_hour") or 127),
        "youtube_cache_dir": cache,
        "relay_base": str(raw.get("relay_base") or "http://127.0.0.1:8412").rstrip("/"),
        "player_clients": str(raw.get("player_clients") or "web_embedded,mweb"),
        "js_runtime": str(raw.get("js_runtime") or "deno:/opt/homebrew/bin/deno"),
        "remote_components": str(raw.get("remote_components") or "ejs:github"),
        "ffmpeg_location": str(raw.get("ffmpeg_location") or "/opt/homebrew/bin/ffmpeg"),
        "selector": str(raw.get("format_selector") or DEFAULT_SELECTOR),
    }


S = load_settings()


def _bind_accounts() -> None:
    tree = Path(S["tree"])
    tree_s = str(tree)
    if tree_s not in sys.path:
        sys.path.insert(0, tree_s)
    from streamtv.youtube.accounts import configure_cookie_paths

    fallback = S.get("fallback_cookie_src")
    configure_cookie_paths(
        str(S["cookie_src"]),
        str(fallback) if fallback else None,
        state_path=Path(S["account_state"]),
    )


def _target_url(argv: List[str]) -> str:
    if "--" in argv:
        idx = argv.index("--")
        if idx + 1 < len(argv):
            return argv[idx + 1]
    for arg in reversed(argv):
        if arg.startswith("http://") or arg.startswith("https://"):
            return arg
    return ""


def _gated_item_url(url: str) -> str:
    path: Path = S["gated_map"]
    if not path.is_file():
        return ""
    try:
        mapping = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(mapping, dict):
        return ""
    return str(mapping.get(url) or mapping.get(url.rstrip("/")) or "")


def _item_endpoint(item_id: str) -> str:
    """Relay URL when the relay lists the item, else StreamTV's own item proxy."""
    try:
        items = json.loads(Path(S["relay_items"]).read_text(encoding="utf-8")).get("items") or {}
    except (OSError, ValueError, AttributeError):
        items = {}
    if item_id in items:
        return f"{S['relay_base']}/item/{item_id}"
    return f"{S['streamtv_base']}/api/addons/tunarr-remote/item/{item_id}"


def _prepare_cookie_copy() -> str:
    _bind_accounts()
    from streamtv.youtube.accounts import FALLBACK, active_account

    if active_account() == FALLBACK and S.get("fallback_cookie_src"):
        src = Path(S["fallback_cookie_src"])
        dst: Path = S["fallback_cookie_copy"]
    else:
        src = Path(S["cookie_src"])
        dst = Path(S["cookie_copy"])
    if not src.is_file():
        return ""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.chmod(dst, 0o600)
    return str(dst)


def _rewrite_youtube_args(argv: List[str]) -> List[str]:
    out: List[str] = []
    skip_next = False
    replaced_format = False
    for arg in argv:
        if skip_next:
            skip_next = False
            continue
        if arg in {"-f", "--format"} or (arg.startswith("-f") and arg != "-f"):
            out.extend(["-f", S["selector"]])
            skip_next = arg in {"-f", "--format"}
            replaced_format = True
            continue
        out.append(arg)
    if not replaced_format and ("-g" in argv or "--get-url" in argv):
        flag = "-g" if "-g" in out else "--get-url"
        out[out.index(flag) + 1 : out.index(flag) + 1] = ["-f", S["selector"]]
    extras = [
        "--extractor-args",
        f"youtube:player_client={S['player_clients']}",
        "--js-runtimes",
        S["js_runtime"],
        "--remote-components",
        S["remote_components"],
        "--ffmpeg-location",
        S["ffmpeg_location"],
    ]
    cookie = _prepare_cookie_copy()
    if cookie:
        extras.extend(["--cookies", cookie])
    if "--" in out:
        idx = out.index("--")
        return out[:idx] + extras + out[idx:]
    return extras + out


def _is_youtube_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "youtu.be" or host.endswith("youtube.com")


def _youtube_id(url: str) -> str:
    match = YOUTUBE_ID_RE.search(url)
    return match.group(1) if match else ""


def _cached_youtube_url(video_id: str) -> str:
    if not video_id:
        return ""
    path = Path(S["youtube_cache_dir"]) / f"{video_id}.mp4"
    try:
        if path.is_file() and path.stat().st_size > 0:
            return f"{S['relay_base']}/youtube/{video_id}.mp4"
    except OSError:
        return ""
    return ""


def _cooldown_remaining() -> float:
    try:
        until = float(Path(S["cooldown"]).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0.0
    remaining = max(0.0, until - time.time())
    if remaining <= 0:
        return 0.0
    _bind_accounts()
    try:
        from streamtv.youtube.accounts import adopt_fallback_if_primary_paused

        if adopt_fallback_if_primary_paused(remaining):
            Path(S["cooldown"]).unlink(missing_ok=True)
            return 0.0
    except Exception as exc:  # noqa: BLE001
        print(f"YouTube fallback check skipped: {exc}", file=sys.stderr)
    return remaining


def _take_slot() -> bool:
    """Count this resolve against the shared hourly budget, atomically."""
    ledger: Path = S["ledger"]
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(str(ledger) + ".lock", "a+") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            cutoff = time.time() - LEDGER_WINDOW_SEC
            used = 0
            try:
                for line in ledger.read_text(encoding="utf-8").splitlines():
                    try:
                        if float(json.loads(line)["t"]) >= cutoff:
                            used += 1
                    except (ValueError, KeyError, TypeError):
                        continue
            except OSError:
                used = 0
            if used >= S["max_per_hour"]:
                print(
                    f"YouTube hourly allowance used ({used}/{S['max_per_hour']}); skipping yt-dlp",
                    file=sys.stderr,
                )
                return False
            with open(ledger, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": round(time.time(), 3), "k": "tunarr"}) + "\n")
            return True
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def _note_rate_limited() -> bool:
    """Switch accounts when possible. True means every caller must pause."""
    _bind_accounts()
    from streamtv.youtube.accounts import pause_remaining, switch_after_rate_limit

    if switch_after_rate_limit(RATE_LIMIT_BACKOFF_SEC):
        return False
    until = time.time() + (pause_remaining() or RATE_LIMIT_BACKOFF_SEC)
    path: Path = S["cooldown"]
    try:
        if path.is_file():
            until = max(until, float(path.read_text(encoding="utf-8").strip()))
    except (OSError, ValueError):
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{until:.0f}\n", encoding="utf-8")
    except OSError as exc:
        print(f"Could not save YouTube cool-down: {exc}", file=sys.stderr)
    return True


def _looks_rate_limited(text: str) -> bool:
    lowered = text.lower().replace("\u2019", "'")
    return any(marker in lowered for marker in RATE_LIMIT_MARKERS)


def _wants_stream_url(argv: List[str]) -> bool:
    return "-g" in argv or "--get-url" in argv


def _expire_epoch(url: str) -> Optional[float]:
    parsed = urlparse(url)
    values = parse_qs(parsed.query).get("expire")
    if values and values[0].isdigit():
        return float(values[0])
    match = PATH_EXPIRE_RE.search(parsed.path)
    if match:
        return float(match.group(1))
    return None


def _load_url_cache() -> Dict[str, Any]:
    try:
        payload = json.loads(Path(S["url_cache"]).read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_url_cache(cache: Dict[str, Any]) -> None:
    path: Path = S["url_cache"]
    now = time.time()
    fresh = {k: v for k, v in cache.items() if float(v.get("expires") or 0) > now}
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(fresh) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        print(f"Could not save YouTube URL cache: {exc}", file=sys.stderr)


def _tls_context() -> ssl.SSLContext:
    """Verified TLS using certifi; python.org builds on macOS ship no CA bundle."""
    if os.environ.get("SSL_CERT_FILE"):
        return ssl.create_default_context()
    bundle = Path(S["site_packages"] or sysconfig.get_paths()["purelib"]) / "certifi" / "cacert.pem"
    return ssl.create_default_context(cafile=str(bundle) if bundle.is_file() else None)


def _url_answers(url: str) -> bool:
    """A one-byte range read; manifests (m3u8) are fetched whole."""
    try:
        req = Request(url, headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=URL_CHECK_TIMEOUT_SEC, context=_tls_context()) as resp:
            return int(getattr(resp, "status", 200)) in (200, 206)
    except Exception:  # noqa: BLE001 - any failure means resolve again
        return False


def _reused_urls(video_id: str) -> List[str]:
    row = _load_url_cache().get(video_id)
    if not row:
        return []
    urls = [u for u in row.get("urls") or [] if isinstance(u, str)]
    expires = [_expire_epoch(u) for u in urls if "googlevideo" in u]
    if not urls or (expires and min(e for e in expires if e) < time.time() + URL_REUSE_MARGIN_SEC):
        return []
    media = [u for u in urls if not u.endswith(".m3u8") and ".m3u8?" not in u] or urls
    return urls if all(_url_answers(u) for u in media[:1]) else []


def _remember_urls(video_id: str, stdout: str) -> None:
    urls = [line.strip() for line in stdout.splitlines() if line.strip().startswith("http")]
    expires = [e for e in (_expire_epoch(u) for u in urls) if e]
    if not urls or not expires:
        return
    cache = _load_url_cache()
    cache[video_id] = {"urls": urls, "expires": min(expires)}
    _save_url_cache(cache)


def _yt_dlp_command(args: List[str]) -> List[str]:
    return [str(S["python"]), "-m", "yt_dlp", *args]


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    if S["site_packages"]:
        env["PYTHONPATH"] = str(S["site_packages"])
    return env


def _emit_yt_dlp(proc: subprocess.CompletedProcess[str]) -> None:
    if proc.stdout:
        sys.stdout.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)


def _run_yt_dlp(argv: List[str], video_id: str = "") -> int:
    rewritten = _rewrite_youtube_args(argv)
    proc = subprocess.run(
        _yt_dlp_command(rewritten),
        check=False,
        capture_output=True,
        text=True,
        env=_child_env(),
    )
    if proc.returncode != 0 and _looks_rate_limited(proc.stderr + proc.stdout):
        paused = _note_rate_limited()
        if not paused:
            rewritten = _rewrite_youtube_args(argv)
            proc = subprocess.run(
                _yt_dlp_command(rewritten),
                check=False,
                capture_output=True,
                text=True,
                env=_child_env(),
            )
            if proc.returncode != 0 and _looks_rate_limited(proc.stderr + proc.stdout):
                _note_rate_limited()
    _emit_yt_dlp(proc)
    if proc.returncode == 0 and video_id and _wants_stream_url(argv):
        _remember_urls(video_id, proc.stdout)
    return int(proc.returncode)


def main(argv: List[str]) -> int:
    if argv[1:] == ["--version"] or (len(argv) == 2 and argv[1] == "-version"):
        os.execve(str(S["python"]), _yt_dlp_command(["--version"]), _child_env())
    url = _target_url(argv[1:])
    host = (urlparse(url).hostname or "").lower()
    if "archive.org" in host:
        item_url = _gated_item_url(url)
        if not item_url:
            print("Archive URL is not mapped for StreamTV passthrough", file=sys.stderr)
            return 2
        if item_url.isdigit():
            item_url = _item_endpoint(item_url)
        print(item_url)
        return 0
    if _is_youtube_url(url):
        video_id = _youtube_id(url)
        if _wants_stream_url(argv[1:]):
            cached_url = _cached_youtube_url(video_id)
            if cached_url:
                print(cached_url)
                return 0
            reused = _reused_urls(video_id) if video_id else []
            if reused:
                print("\n".join(reused))
                return 0
        remaining = _cooldown_remaining()
        if remaining > 0:
            print(
                f"YouTube cool-down active ({remaining:.0f}s remaining); skipping yt-dlp for {video_id or url}",
                file=sys.stderr,
            )
            return 1
        if not _take_slot():
            return 1
        _bind_accounts()
        try:
            from streamtv.youtube.request_budget import wait_youtube_download_gap

            wait_youtube_download_gap(
                path=Path(S["tree"]) / "data" / "youtube_last_download"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"YouTube download gap skipped: {exc}", file=sys.stderr)
        return _run_yt_dlp(argv[1:], video_id)
    return _run_yt_dlp(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
