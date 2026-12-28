"""Mini-Dev 720p upscale: flag-off identity, height gate, hold geometry."""
from unittest.mock import MagicMock

import pytest

from streamtv.ffmpeg.constants import VF_SCALE_PAD_720
from streamtv.utils import scale_720


def _build(codec_info, source_name="ARCHIVE_ORG", url="https://archive.org/download/x/t.mp4"):
    from streamtv.config import config
    from streamtv.streaming.mpegts_streamer import MPEGTSStreamer
    from streamtv.streaming.stream_manager import StreamSource

    config.ffmpeg.threads = 2
    config.ffmpeg.extra_flags = ""
    streamer = MPEGTSStreamer.__new__(MPEGTSStreamer)
    streamer._ffmpeg_path = "ffmpeg"
    streamer._ffmpeg_profile = None
    streamer._channel_profile = None
    streamer._watermark = None
    sm = MagicMock()
    sm.archive_org_adapter.ffmpeg_cookie_header.return_value = ""
    sm.youtube_adapter.ffmpeg_cookie_header.return_value = ""
    streamer._stream_manager = sm
    return streamer._build_ffmpeg_command(
        url, codec_info, source=getattr(StreamSource, source_name)
    )


def _info(height, width=640):
    return {"video_codec": "h264", "audio_codec": "aac", "can_copy_video": True,
            "can_copy_audio": True, "width": width, "height": height}


def test_flag_off_keeps_remux(monkeypatch):
    monkeypatch.delenv("STREAMTV_SCALE_720", raising=False)
    cmd = _build(_info(480))
    assert "-vf" not in cmd and cmd[cmd.index("-c:v") + 1] == "copy"


def test_flag_on_sd_scales_and_keeps_audio_copy(monkeypatch):
    monkeypatch.setenv("STREAMTV_SCALE_720", "1")
    cmd = _build(_info(432, 576))
    assert cmd[cmd.index("-vf") + 1] == VF_SCALE_PAD_720
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-c:a") + 1] == "copy"


@pytest.mark.parametrize("height", [720, 1080])
def test_flag_on_hd_unchanged(monkeypatch, height):
    monkeypatch.delenv("STREAMTV_SCALE_720", raising=False)
    off = _build(_info(height, 1280))
    monkeypatch.setenv("STREAMTV_SCALE_720", "1")
    assert _build(_info(height, 1280)) == off


def test_flag_on_unknown_geometry_unchanged(monkeypatch):
    info = _info(480)
    del info["width"], info["height"]
    monkeypatch.delenv("STREAMTV_SCALE_720", raising=False)
    off = _build(info)
    monkeypatch.setenv("STREAMTV_SCALE_720", "1")
    assert _build(info) == off


def test_youtube_upscale_has_no_muxrate(monkeypatch):
    monkeypatch.setenv("STREAMTV_SCALE_720", "1")
    cmd = _build(_info(360), "YOUTUBE", "https://rr1.googlevideo.com/videoplayback?x=1")
    assert "-vf" in cmd and "-muxrate" not in cmd


def test_program_geometry(monkeypatch):
    monkeypatch.setenv("STREAMTV_SCALE_720", "1")
    assert scale_720.program_geometry((576, 432)) == (1280, 720)
    assert scale_720.program_geometry((1280, 720)) == (1280, 720)
    assert scale_720.program_geometry((1920, 1080)) == (1920, 1080)
    assert scale_720.program_geometry(None) is None
    monkeypatch.delenv("STREAMTV_SCALE_720")
    assert scale_720.program_geometry((576, 432)) == (576, 432)
