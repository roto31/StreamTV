"""StreamTV AI Ops MCP (observe profile): parsing, redaction, profile safety, host wiring.

Run in the add-on venv: ./.venv-ops/bin/python -m pytest --noconftest tests/test_mcp_streamtv_ops.py
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mcp_streamtv_ops import hosts, observe

XMLTV_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="1984"><display-name>1984</display-name></channel>
  <programme start="20261205120000 +0000" stop="20261205130000 +0000" channel="1984">
    <title>Opening Ceremony</title>
  </programme>
  <programme start="20261205130000 +0000" stop="20261205140000 +0000" channel="1984">
    <title>Downhill</title>
  </programme>
  <programme start="20261205120000 +0000" stop="20261205130000 +0000" channel="1988">
    <title>Other channel</title>
  </programme>
</tv>
"""


def test_redact_strips_tokens_and_signed_query() -> None:
    text = (
        "GET https://rr1.googlevideo.com/videoplayback?sig=abc&expire=1 "
        "access_token=SECRET1 X-API-Key: SECRET2 Authorization: Bearer SECRET3"
    )
    out = observe.redact(text)
    for secret in ("sig=abc", "SECRET1", "SECRET2", "SECRET3"):
        assert secret not in out
    assert "https://rr1.googlevideo.com/videoplayback?<redacted>" in out


def test_log_slice_starts_at_last_server_start() -> None:
    lines = [
        "2026-12-05 01:00:00 - x - ERROR - old failure\n",
        "2026-12-05 06:29:02 - uvicorn.error - INFO - Started server process [1]\n",
        "2026-12-05 06:30:00 - y - WARNING - new warning\n",
        "2026-12-05 06:31:00 - z - ERROR - new error\n",
    ]
    out = observe.summarize_log_slice(lines, max_lines=10, min_level="ERROR")
    assert out["since_server_start"] is True
    assert out["level_counts"] == {"INFO": 1, "WARNING": 1, "ERROR": 1}
    assert out["lines"] == ["2026-12-05 06:31:00 - z - ERROR - new error"]


def test_log_slice_rejects_unknown_level() -> None:
    with pytest.raises(ValueError):
        observe.summarize_log_slice(["a\n"], max_lines=5, min_level="LOUD")


def test_latest_log_file_ignores_rotated(tmp_path: Path) -> None:
    for name in ("streamtv-2026-12-04.log", "streamtv-2026-12-05.log", "streamtv-2026-12-05.log.1"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    assert observe.latest_log_file(tmp_path) == tmp_path / "streamtv-2026-12-05.log"


def test_now_next_filters_channel() -> None:
    now = datetime(2026, 12, 5, 12, 30, tzinfo=timezone.utc)
    out = observe.now_next_from_xmltv(XMLTV_SAMPLE, "1984", now)
    assert out["now"]["title"] == "Opening Ceremony"
    assert out["next"]["title"] == "Downhill"


def test_ffmpeg_ps_summary_redacts_and_classifies() -> None:
    ps = (
        "  101   01:02:03  12.5  204800 /opt/homebrew/bin/ffmpeg -re -i "
        "https://ia800.us.archive.org/1/items/x/y.mp4?cookie=1 -c:v copy -f mpegts pipe:1\n"
        "  102   00:10  0.1  1024 /usr/bin/python3 worker.py\n"
    )
    rows = observe.summarize_ffmpeg_ps(ps)
    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == "archive_org"
    assert row["realtime_re"] and row["video_copy"] and not row["filter_complex"]
    assert "cookie=1" not in row["args"]


@pytest.mark.parametrize(
    ("cwd", "mode"),
    [
        ("/Users/chris/Library/Application Support/StreamTV", "app"),
        ("/Volumes/SSD Storage/XCode Projects/StreamTV", "repo"),
        (None, "unknown"),
    ],
)
def test_classify_listener(cwd: str | None, mode: str) -> None:
    assert observe.classify_listener_cwd(cwd) == mode


def test_observe_profile_is_read_only() -> None:
    pytest.importorskip("mcp")
    from mcp_streamtv_ops.profiles import PROFILES

    assert "observe" in PROFILES and "heal" in PROFILES
    assert all(name.startswith("ops_") for name in PROFILES["observe"])


@pytest.mark.anyio
async def test_server_registers_only_read_only_tools() -> None:
    pytest.importorskip("mcp")
    from mcp_streamtv_ops.main import build_server

    server = build_server("observe")
    tools = await server.list_tools()
    assert tools
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


def test_hosts_apply_preserves_other_servers_and_backs_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
    monkeypatch.setitem(hosts.JSON_HOSTS, "cursor", hosts.JsonHost("Cursor", cfg, "mcpServers"))

    result = hosts.apply_json_host("cursor", "apply")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert result["ok"] and result["backup"]
    assert set(data["mcpServers"]) == {"other", hosts.SERVER_KEY}

    hosts.apply_json_host("cursor", "remove")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert set(data["mcpServers"]) == {"other"}


def test_hosts_refuses_non_object_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "mcp.json"
    cfg.write_text("[]", encoding="utf-8")
    monkeypatch.setitem(hosts.JSON_HOSTS, "cursor", hosts.JsonHost("Cursor", cfg, "mcpServers"))
    results = hosts.wire(["cursor"], "apply")
    assert results[0]["ok"] is False
    assert cfg.read_text(encoding="utf-8") == "[]"
