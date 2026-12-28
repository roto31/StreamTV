"""Tunarr origin-URL remote-program add-on."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from streamtv.addons import tunarr_remote
from streamtv.main import app


def test_normalize_archive_details_and_spaces() -> None:
    details = (
        "https://archive.org/details/cmt-circa-1994/CMT_Circa1994.mp4"
    )
    assert tunarr_remote.normalize_archive_url(details) == (
        "https://archive.org/download/cmt-circa-1994/CMT_Circa1994.mp4"
    )
    spaced = (
        "https://archive.org/download/walt-disneys-silly-symphonies/"
        "01 - The Skeleton Dance (1929).mp4"
    )
    encoded = tunarr_remote.normalize_archive_url(spaced)
    assert " " not in encoded
    assert encoded.endswith("01%20-%20The%20Skeleton%20Dance%20%281929%29.mp4")


def test_pick_archive_video_prefers_canonical_mp4() -> None:
    files = [
        {"name": "1244 Computer Bowl 1995.ia.mp4", "size": "10", "format": "h.264 IA"},
        {"name": "1244 Computer Bowl 1995.mp4", "size": "20", "format": "h.264"},
        {"name": "CCRP-1244A-BS Raw.mkv", "size": "99", "format": "Matroska"},
    ]
    assert tunarr_remote.pick_archive_video_file(files) == "1244 Computer Bowl 1995.mp4"


def test_resolve_details_url_uses_metadata_file(monkeypatch) -> None:
    monkeypatch.setattr(
        tunarr_remote,
        "fetch_archive_metadata",
        lambda identifier: {
            "files": [
                {"name": "Show.ia.mp4", "size": 1, "format": "h.264 IA"},
                {"name": "Show.mp4", "size": 2, "format": "h.264"},
            ]
        },
    )
    monkeypatch.setattr(tunarr_remote, "load_file_cache", lambda: {})
    monkeypatch.setattr(tunarr_remote, "save_file_cache", lambda cache: None)
    resolved = tunarr_remote.resolve_archive_origin_url(
        "https://archive.org/details/CCRP-1244A-BS",
        file_cache={},
    )
    assert resolved == "https://archive.org/download/CCRP-1244A-BS/Show.mp4"


def test_classify_youtube_and_open_archive(monkeypatch) -> None:
    youtube = SimpleNamespace(
        source="YOUTUBE",
        url="https://www.youtube.com/watch?v=3GlY7PoDs8E",
        duration=120,
        id=1,
    )
    monkeypatch.setattr(tunarr_remote, "source_name", lambda media: str(media.source))
    row = tunarr_remote.classify_item(youtube, access_cache={})
    assert row["provider"] == "yt-dlp"
    assert row["stream_url"].startswith("https://www.youtube.com/watch")
    archive = SimpleNamespace(
        source="ARCHIVE_ORG",
        url="https://archive.org/download/JHiggens/clip.mp4",
        duration=120,
        id=2,
    )
    monkeypatch.setattr(tunarr_remote, "source_name", lambda media: str(media.source))
    monkeypatch.setattr(tunarr_remote, "relay_enabled", lambda: False)
    opened = tunarr_remote.classify_item(
        archive, access_cache={tunarr_remote.normalize_archive_url(archive.url): "open"}
    )
    assert opened["provider"] == "raw"
    assert opened["kind"] == "archive_direct"
    gated = tunarr_remote.classify_item(
        archive, access_cache={tunarr_remote.normalize_archive_url(archive.url): "gated"}
    )
    assert gated["provider"] == "yt-dlp"
    assert gated["via_streamtv"] is True
    assert gated["stream_url"].startswith("https://archive.org/")
    monkeypatch.setattr(tunarr_remote, "relay_enabled", lambda: True)
    relayed = tunarr_remote.classify_item(
        archive, access_cache={tunarr_remote.normalize_archive_url(archive.url): "open"}
    )
    assert relayed["provider"] == "raw"
    assert relayed["stream_url"] == "http://127.0.0.1:8412/item/2"
    assert relayed["origin_url"].startswith("https://archive.org/")


def test_finite_program_payload_origin() -> None:
    payload = tunarr_remote.finite_program_payload(
        title="Pilot",
        stream_url="https://archive.org/download/example/clip.mp4",
        duration_sec=2400,
        provider="raw",
    )
    assert payload["durationBehavior"] == "finite"
    assert payload["streamUrl"].startswith("https://archive.org/")
    assert payload["durationMs"] == 2_400_000


def test_missing_duration_becomes_empty_slot_length() -> None:
    media = SimpleNamespace(duration=None)
    assert tunarr_remote.item_duration_sec(media) is None
    assert tunarr_remote.DEFAULT_MISSING_DURATION_SEC == 1800


def test_start_time_from_anchor() -> None:
    from datetime import datetime, timezone

    anchor = datetime(2026, 12, 26, 18, 0, 0)
    ms = tunarr_remote.naive_utc_to_ms(anchor)
    assert ms == int(datetime(2026, 12, 26, 18, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)


def test_atomic_json_write_uses_unique_temp(tmp_path, monkeypatch) -> None:
    target = tmp_path / "tunarr_gated_items.json"
    monkeypatch.setattr(tunarr_remote, "GATED_MAP_PATH", target)
    tunarr_remote.save_gated_map({"https://archive.org/download/x/y.mp4": 1279})
    assert target.is_file()
    assert not list(tmp_path.glob("*.tmp"))
    loaded = tunarr_remote.load_gated_map()
    assert loaded["https://archive.org/download/x/y.mp4"] == 1279


def test_select_channels_filters_numbers() -> None:
    rows = [{"number": "80"}, {"number": "1965"}, {"number": "123"}]
    selected = tunarr_remote._select_channels(rows, ["1965", "80"])
    assert [row["number"] for row in selected] == ["80", "1965"]


def test_inventory_api_and_settings_page(monkeypatch) -> None:
    monkeypatch.setattr(tunarr_remote, "list_channel_entries", lambda enabled_only=True: [{"number": "5"}])
    monkeypatch.setattr(tunarr_remote, "tunarr_status", lambda url: {"reachable": False})
    client = TestClient(app)
    inv = client.get("/api/addons/tunarr-remote/channels")
    assert inv.status_code == 200
    body = inv.json()
    assert body["addon"] == "tunarr-remote"
    assert body["channels"]
    page = client.get("/settings/tunarr-remote")
    assert page.status_code == 200
    assert "Tunarr Remote Streams" in page.text
    assert "Guide URL for Plex" in page.text
    status = client.get("/api/addons/tunarr-remote/status")
    assert status.status_code == 200


def test_lookup_prefers_saved_tunarr_id() -> None:
    channels = [
        {"id": "aaa", "number": 1954.1},
        {"id": "bbb", "number": 2954},
    ]
    found = tunarr_remote._find_tunarr_channel(channels, "1954.1", "bbb")
    assert found["number"] == 2954
    assert tunarr_remote._find_tunarr_channel(channels, "1954.1")["id"] == "aaa"


def test_existing_channel_keeps_mode_and_profile() -> None:
    existing = {"id": "x", "streamMode": "hls", "transcodeConfigId": "profile-6m"}
    body = tunarr_remote._channel_put_body(existing, 123)
    assert body["streamMode"] == "hls"
    assert body["transcodeConfigId"] == "profile-6m"
    assert tunarr_remote._stream_mode_for({"needs_transcode": False}, live=False) == "hls"


def test_channels_not_created_by_streamtv_are_left_alone() -> None:
    foreign = {"id": "f", "groupTitle": "Kids"}
    assert not tunarr_remote.channel_is_owned(foreign, None)
    assert tunarr_remote.channel_is_owned({"id": "o", "groupTitle": "StreamTV"}, None)
    assert tunarr_remote.channel_is_owned(foreign, {"tunarr_channel_id": "f"})


def test_decimal_guide_ids_are_distinct() -> None:
    raw = b'<channel id="C2016.1.tunarr.com"/><programme channel="C2016.2.99.tunarr.com"/>'
    out = tunarr_remote.rewrite_decimal_xmltv_ids(raw)
    assert b"C2016.1.tunarr.com" in out
    assert b"C2016.2.251.tunarr.com" in out


def test_relay_rows_mark_on_air_and_upcoming() -> None:
    from datetime import datetime, timezone

    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    lineup = {
        "number": "2002",
        "anchor": "2026-12-27T12:00:00",
        "total_duration_sec": 3600 + 3660 + 7800,
        "items": [
            {"media_item_id": 1, "duration_sec": 3600, "kind": "archive_direct",
             "stream_url": "http://127.0.0.1:8412/item/1", "origin_url": "https://archive.org/download/a/1.mp4"},
            {"media_item_id": 2, "duration_sec": 3660, "kind": "archive_direct",
             "stream_url": "http://127.0.0.1:8412/item/2", "origin_url": "https://archive.org/download/a/2.mp4"},
            {"media_item_id": 3, "duration_sec": 7800, "kind": "archive_direct",
             "stream_url": "http://127.0.0.1:8412/item/3", "origin_url": "https://archive.org/download/a/3.mp4"},
        ],
    }
    rows = tunarr_remote.relay_rows_for_lineup(lineup, now_ms=int(now.timestamp() * 1000))
    assert rows["1"]["prime"] is True
    assert rows["2"]["prime"] is True
    assert rows["3"]["prime"] is False


def test_prefetch_picks_soonest_uncached_youtube(tmp_path) -> None:
    from datetime import datetime, timezone

    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    cached = tmp_path / "aaaaaaaaaaa.mp4"
    cached.write_bytes(b"cached")
    mappings = [
        {
            "anchor": "2026-12-27T12:00:00",
            "items": [
                {
                    "kind": "youtube",
                    "duration_sec": 600,
                    "stream_url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                },
                {
                    "kind": "youtube",
                    "duration_sec": 600,
                    "stream_url": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                },
                {
                    "kind": "youtube",
                    "duration_sec": 7200,
                    "stream_url": "https://www.youtube.com/watch?v=ccccccccccc",
                },
            ],
        }
    ]
    url = tunarr_remote.next_uncached_youtube_url(
        mappings, tmp_path, now_ms=int(now.timestamp() * 1000)
    )
    assert url == "https://www.youtube.com/watch?v=bbbbbbbbbbb"


def test_prefetch_only_considers_watched_channels(monkeypatch) -> None:
    mappings = [{"tunarr_channel_id": "idle"}, {"tunarr_channel_id": "busy"}]
    monkeypatch.setattr(tunarr_remote, "_http_json", lambda url, **_: {"busy": [{"state": "running"}]})
    assert tunarr_remote.watched_mappings(mappings, "http://tunarr") == [mappings[1]]

    def down(url: str, **_: object) -> None:
        raise OSError("down")

    monkeypatch.setattr(tunarr_remote, "_http_json", down)
    assert tunarr_remote.watched_mappings(mappings, "http://tunarr") == []


def test_installer_waits_for_bootout_and_copies_profile(monkeypatch, tmp_path) -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "install_tunarr_addon.py"
    spec = importlib.util.spec_from_file_location("install_tunarr_addon", path)
    assert spec and spec.loader
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)

    calls: list[str] = []
    codes = {"bootout": [0], "print": [0, 113], "bootstrap": [5, 0]}

    def fake_run(cmd, **_kwargs):
        calls.append(cmd[1])
        return SimpleNamespace(returncode=codes[cmd[1]].pop(0), stderr="")

    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    monkeypatch.setattr(installer.time, "sleep", lambda _s: None)
    installer.load_agent("gui/501", tmp_path / "relay.plist")
    assert calls == ["bootout", "print", "print", "bootstrap", "bootstrap"]

    posted: list[dict] = []

    def fake_api(url, method="GET", body=None):
        if url.endswith("remote-stream-tools"):
            return {"ytDlp": {"available": True}}
        if method == "POST":
            posted.append(body)
            return body
        return [{"id": "x", "name": "Native", "hardwareAccelerationMode": "videotoolbox", "isDefault": True}]

    monkeypatch.setattr(installer, "_api", fake_api)
    installer.configure_tunarr("http://tunarr", tmp_path / "tunarr-yt-dlp", "")
    assert posted[0]["name"] == installer.PROFILE_NAME
    assert "id" not in posted[0] and posted[0]["isDefault"] is False


def test_distribution_build_skips_addon_runtime_state() -> None:
    import importlib.util
    from pathlib import Path

    import pytest

    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "build_distributions.py"
    if not script.is_file():
        pytest.skip("distribution builder is not part of this tree")
    spec = importlib.util.spec_from_file_location("build_distributions", script)
    assert spec and spec.loader
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build._copy_filter(str(root / "data"), ["addons"]) == {"addons"}
    assert build._copy_filter(str(root / "streamtv"), ["addons"]) == set()
    assert "scripts/tunarr_yt_dlp.json" in build.SHARED_EXCLUDE_FILES
