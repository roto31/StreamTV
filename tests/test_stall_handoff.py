"""Stall handoff helpers (Lesson 41 / transition keepalive)."""

from __future__ import annotations

import os

from streamtv.streaming.channel_manager import (
    is_ffmpeg_stall_error,
    stall_handoff_sec,
    stall_resume_seek_seconds,
)


def test_is_ffmpeg_stall_error_matches_runtime_message() -> None:
    exc = RuntimeError(
        "FFmpeg stalled — no stdout for 90s after first chunk "
        "(STREAMTV_FFMPEG_STALL_SEC=90)"
    )
    assert is_ffmpeg_stall_error(exc) is True


def test_is_ffmpeg_stall_error_matches_recent_window() -> None:
    exc = RuntimeError(
        "FFmpeg stalled — no stdout for recent window (24000 B / 20s, floor=16384 B/s)"
    )
    assert is_ffmpeg_stall_error(exc) is True


def test_is_ffmpeg_stall_error_rejects_unrelated() -> None:
    assert is_ffmpeg_stall_error(RuntimeError("HTTP 403 Forbidden")) is False
    assert is_ffmpeg_stall_error(TimeoutError("timed out")) is False


def test_stall_resume_mid_item() -> None:
    assert stall_resume_seek_seconds(400.0, 1417.0) == 400.0


def test_stall_resume_near_eof_advances() -> None:
    assert stall_resume_seek_seconds(1300.0, 1417.0) is None


def test_stall_resume_unknown_duration_keeps_offset() -> None:
    assert stall_resume_seek_seconds(90.0, 0) == 90.0


def test_stall_handoff_sec_default_and_clamp(monkeypatch) -> None:
    monkeypatch.delenv("STREAMTV_STALL_HANDOFF_SEC", raising=False)
    assert stall_handoff_sec() == 20.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "8")
    assert stall_handoff_sec() == 8.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "1")
    assert stall_handoff_sec() == 5.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "999")
    assert stall_handoff_sec() == 120.0
    monkeypatch.setenv("STREAMTV_STALL_HANDOFF_SEC", "nope")
    assert stall_handoff_sec() == 20.0
