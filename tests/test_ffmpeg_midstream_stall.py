"""Issue 59 — overlay stdout gaps vs true hang (no live FFmpeg)."""

from __future__ import annotations

from streamtv.streaming.mpegts_streamer import midstream_stall_decision


def test_copy_path_warns_on_first_silence() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=5.0,
            stall_limit_sec=90.0,
            bytes_yielded=8192,
            first_silence_event=True,
        )
        == "warn"
    )


def test_copy_path_continues_until_limit() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=40.0,
            stall_limit_sec=90.0,
            bytes_yielded=8192,
            first_silence_event=False,
        )
        == "continue"
    )


def test_copy_path_aborts_at_stall_limit() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=90.0,
            stall_limit_sec=90.0,
            bytes_yielded=8192,
            first_silence_event=False,
        )
        == "abort"
    )


def test_overlay_growing_ts_does_not_warn() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=True,
            silence_sec=5.0,
            stall_limit_sec=90.0,
            bytes_yielded=39_000_000,
            first_silence_event=True,
        )
        == "continue"
    )


def test_copy_path_aborts_when_trickle_never_goes_silent() -> None:
    """A chunk every few seconds resets consecutive silence; rate still aborts."""
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=8192,
            first_silence_event=False,
            elapsed_sec=20.0,
        )
        == "abort"
    )


def test_copy_path_rate_ok_does_not_abort() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=2_000_000,
            first_silence_event=False,
            elapsed_sec=20.0,
        )
        == "continue"
    )


def test_recent_window_aborts_trickle_at_zero_silence() -> None:
    """CDN drip resets silence; recent under-rate must still abort (Mini-Dev)."""
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=80_000_000,
            first_silence_event=False,
            elapsed_sec=1400.0,
            recent_bytes=24_000,
            recent_window_sec=20.0,
        )
        == "abort"
    )


def test_recent_window_aborts_eof_trickle_after_healthy_episode() -> None:
    """Lifetime average stays high after a full show; last 20s does not."""
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=15.0,
            stall_limit_sec=90.0,
            bytes_yielded=80_000_000,
            first_silence_event=False,
            elapsed_sec=1400.0,
            recent_bytes=24_000,
            recent_window_sec=20.0,
        )
        == "abort"
    )


def test_recent_window_ignores_slow_open() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=2_000_000,
            first_silence_event=False,
            elapsed_sec=30.0,
            recent_bytes=8_000,
            recent_window_sec=20.0,
        )
        == "continue"
    )


def test_recent_window_healthy_copy_continues() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=5.0,
            stall_limit_sec=90.0,
            bytes_yielded=80_000_000,
            first_silence_event=True,
            elapsed_sec=600.0,
            recent_bytes=2_000_000,
            recent_window_sec=20.0,
        )
        == "warn"
    )


def test_overlay_true_hang_still_aborts() -> None:
    assert (
        midstream_stall_decision(
            overlay_active=True,
            silence_sec=90.0,
            stall_limit_sec=90.0,
            bytes_yielded=39_000_000,
            first_silence_event=False,
        )
        == "abort"
    )


def test_recent_window_soft_dip_with_healthy_lifetime_continues() -> None:
    """~16KiB/s for 20s is just under the floor but not an EOF drip (ship gate)."""
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=25.0,
            bytes_yielded=80_000_000,
            first_silence_event=False,
            elapsed_sec=600.0,
            recent_bytes=324_488,
            recent_window_sec=20.0,
        )
        == "continue"
    )


def test_recent_window_aborts_five_second_drip() -> None:
    """~8KiB every 5s over 20s ≈ 1.6KiB/s — well under 16KiB/s floor."""
    assert (
        midstream_stall_decision(
            overlay_active=False,
            silence_sec=0.0,
            stall_limit_sec=90.0,
            bytes_yielded=80_000_000,
            first_silence_event=False,
            elapsed_sec=600.0,
            recent_bytes=4 * 8192,
            recent_window_sec=20.0,
        )
        == "abort"
    )
