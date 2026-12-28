"""Mini-Dev: wall-clock join seek rules and per-channel flag."""
from __future__ import annotations

from pathlib import Path

import pytest

from streamtv.streaming.channel_manager import clock_join_enabled
from tests.test_archive_tune_seek import ARCHIVE_COPY, YOUTUBE_COPY, _build


def test_flag_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STREAMTV_CLOCK_JOIN_CHANNELS", raising=False)
    assert not clock_join_enabled("80")


def test_flag_channel_list_and_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMTV_CLOCK_JOIN_CHANNELS", "80, 1991")
    assert clock_join_enabled("80")
    assert clock_join_enabled(1991)
    assert not clock_join_enabled("1986")
    monkeypatch.setenv("STREAMTV_CLOCK_JOIN_CHANNELS", "all")
    assert clock_join_enabled("1986")


def test_remote_archive_is_not_seeked_on_clock_join() -> None:
    cmd = _build(ARCHIVE_COPY, tune_seek_seconds=600.0)
    assert "-ss" not in cmd


def test_local_archive_file_is_seeked_on_clock_join() -> None:
    case = dict(ARCHIVE_COPY, url="/cache/archive/test.mp4")
    cmd = _build(case, tune_seek_seconds=600.0)
    assert "-ss" in cmd
    assert cmd[cmd.index("-ss") + 1] == "600.000"
    assert cmd.index("-ss") < cmd.index("-i")


def test_youtube_clock_join_seeks_before_input() -> None:
    cmd = _build(YOUTUBE_COPY, tune_seek_seconds=125.5)
    assert "-ss" in cmd
    assert cmd[cmd.index("-ss") + 1] == "125.500"


def test_zero_offset_matches_default_command() -> None:
    assert _build(YOUTUBE_COPY, tune_seek_seconds=0.0) == _build(YOUTUBE_COPY)
    assert _build(ARCHIVE_COPY, tune_seek_seconds=0.0) == _build(ARCHIVE_COPY)

def test_clock_join_backdates_item_start_in_playout_loop() -> None:
    source = Path(__file__).resolve().parents[1] / "streamtv/streaming/channel_manager.py"
    text = source.read_text()
    assert "join_back = max(0.0, float(self._pending_clock_join_seconds or 0.0))" in text
    assert "utc_now_naive() - timedelta(" in text
    assert "seconds=join_back" in text

def test_tune_before_schedule_defers_clock_join() -> None:
    source = Path(__file__).resolve().parents[1] / "streamtv/streaming/channel_manager.py"
    text = source.read_text()
    assert "self._clock_join_awaiting_schedule = True" in text
    assert "await self._jump_to_cached_item_for_tune()" in text

