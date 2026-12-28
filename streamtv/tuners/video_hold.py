"""Plex Live TV video hold — real h264+aac MPEG-TS instead of null keepalives.

Emits a pre-encoded hold loop until upstream produces non-null video TS packets,
then splices. If upstream goes silent (or only null PID 0x1FFF) for silence_sec,
resumes the hold. Does not modify frozen streaming/hdhomerun/cache modules.

Silence default is intentionally high: FFmpeg -re / overlay encodes routinely
gap >2s between stdout flushes; a short timeout flaps back to black hold forever.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Callable, Optional, Union

from starlette.responses import StreamingResponse

from streamtv.utils import scale_720

from streamtv.utils.resolve_failure import has_recent_resolve_failure

logger = logging.getLogger(__name__)



TS_PACKET_SIZE = 188
NULL_PID = 0x1FFF
# Match mid-stream stall ballpark; override via STREAMTV_PLEX_HOLD_SILENCE_SEC
DEFAULT_SILENCE_SEC = 45.0
DEFAULT_HOLD_CHUNK = 8192
# Pace hold ~1.5 Mbps so Plex is not flooded with black and the event loop yields
HOLD_BITRATE_BPS = 1_500_000
# Archive FFmpeg often emits a tiny PAT/PMT/video burst then stdout-stalls while
# the non-faststart MP4 opens. Splicing on that burst (rehold=False) leaves the
# client with no further A/V. Require sustained bytes before leaving the hold.
DEFAULT_ARCHIVE_MIN_SPLICE_BYTES = 65_536
# Exact-size hold encode for a newly seen WxH. Never substitute 480/720.
HOLD_GENERATE_TIMEOUT_SEC = 15.0
HOLD_GENERATE_SECONDS = "2"
HOLD_GENERATE_GOP = "30"
HOLD_GENERATE_BITRATE = "1500k"
MIN_GENERATED_HOLD_BYTES = 10_000
# Error slate shown instead of the black hold after repeated resolve failures.
# One still PNG is scaled to each exact hold geometry (never a mismatched size).
SLATE_PNG_NAME = "plex_slate.png"
SLATE_FRAME_RATE = "30"
_SLATE_ENV = "STREAMTV_PLEX_ERROR_SLATE"
_SLATE_GENERATING: set[tuple[int, int]] = set()
_HOLD_GENERATE_LOCKS: dict[tuple[int, int], threading.Lock] = {}
_HOLD_GENERATE_LOCKS_GUARD = threading.Lock()

HoldPath = Union[str, Path]


def silence_sec_from_env(default: float = DEFAULT_SILENCE_SEC) -> float:
    raw = os.environ.get("STREAMTV_PLEX_HOLD_SILENCE_SEC", "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    return val if val > 0 else default


def _hold_splice_restamp_enabled() -> bool:
    """Restamp buffered upstream at hold->program splice (timeline merge).

    Default off: discontinuity-only handoff matches pre-hold lip sync on Plex
    Original. Enable for ch123-style continuity (STREAMTV_PLEX_HOLD_SPLICE_RESTAMP=1).
    """
    return os.environ.get("STREAMTV_PLEX_HOLD_SPLICE_RESTAMP", "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _hold_continuous_restamp_enabled() -> bool:
    """Keep restamping every upstream chunk after splice (rebase_state).

    Default off; continuous PCR/PTS shifts can throw off Plex Original (audio ahead).
    Requires splice restamp. Set STREAMTV_PLEX_HOLD_CONTINUOUS_RESTAMP=1 to enable.
    """
    if not _hold_splice_restamp_enabled():
        return False
    return os.environ.get("STREAMTV_PLEX_HOLD_CONTINUOUS_RESTAMP", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _hold_audio_pts_bias_ticks() -> int:
    """Extra 90 kHz ticks added to audio PES PTS during restamp (negative = earlier audio).

    Use when Plex Original shows audio behind video after hold splice (typical: -200..-500).
  Set STREAMTV_PLEX_HOLD_AUDIO_PTS_BIAS_MS (default 0).
    """
    raw = os.environ.get("STREAMTV_PLEX_HOLD_AUDIO_PTS_BIAS_MS", "0").strip()
    try:
        ms = float(raw)
    except ValueError:
        return 0
    return int(round(ms * 90.0))


# Hold chunk size inside video_hold_mux: 8 packets keeps the black hold smooth
# at its real (~100 kbps) bitrate instead of one 8 KiB burst every ~0.7 s.
HOLD_MUX_CHUNK_BYTES = 188 * 8
# 90 kHz ticks.
TS_CLOCK_HZ = 90_000
# Hold -> upstream splice: minimum forward step (one 30 fps frame) in 90 kHz.
HOLD_SPLICE_PTS_GAP = 3000
HOLD_SPLICE_PCR_GAP = 3000
# Wait for real upstream video this long before putting the hold on the wire.
DEFAULT_WAIT_GRACE_SEC = 1.5
# Give up waiting for SPS+PPS+IDR (parameter sets not repeated) and splice on PUSI.
IDR_GATE_MAX_SEC = 8.0
# Budget for geometry probe / hold generation inside the async tune route.
HOLD_PICK_BUDGET_SEC = 3.0
_NAL_SPS, _NAL_PPS, _NAL_IDR = 7, 8, 5


def hold_chunk_pace_sec(chunk_len: int, bitrate_bps: float = HOLD_BITRATE_BPS) -> float:
    """Realtime delay for one hold chunk at the hold loop's real bitrate.

    Pacing at a nominal bitrate far above the file's true bitrate replays the
    2 s loop ~15x faster than its PCR/PTS, so the timeline races ahead of the
    wall clock and the splice to upstream jumps backward by minutes.
    """
    if chunk_len <= 0:
        return 0.05
    bps = bitrate_bps if bitrate_bps > 0 else float(HOLD_BITRATE_BPS)
    return max(0.02, (chunk_len * 8) / bps)


HOLD_GEOMETRY_240 = (320, 240)
HOLD_GEOMETRY_288 = (512, 288)
HOLD_GEOMETRY_360 = (640, 360)
HOLD_GEOMETRY_480 = (640, 480)
HOLD_GEOMETRY_480W = (854, 480)
HOLD_GEOMETRY_720 = (1280, 720)
HOLD_GEOMETRY_1080 = (1920, 1080)
HOLD_GEOMETRY_1080SQ = (1080, 1080)
HOLD_GEOMETRY_1440 = (1440, 1080)
_HOLD_FILE_RE = re.compile(r"^plex_hold_(\d+)x(\d+)\.ts$")


def hold_data_dir() -> Path:
    env = os.environ.get("STREAMTV_PLEX_HOLD_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[2] / "data"


def default_hold_path() -> Path:
    env = os.environ.get("STREAMTV_PLEX_HOLD_TS", "").strip()
    if env:
        return Path(env).expanduser()
    # Repo root / data/plex_hold.ts relative to this package: streamtv/tuners/
    return hold_data_dir() / "plex_hold.ts"


def default_archive_hold_480_path() -> Path:
    env = os.environ.get("STREAMTV_PLEX_HOLD_ARCHIVE_TS", "").strip()
    if env:
        return Path(env).expanduser()
    return hold_data_dir() / "plex_hold_480.ts"


def default_youtube_hold_path(width: int, height: int) -> Path:
    return hold_data_dir() / f"plex_hold_{width}x{height}.ts"


def canonical_hold_path(width: int, height: int) -> Path:
    """Path for an exact WxH hold. Standard 480/720 keep their legacy names."""
    if (width, height) == HOLD_GEOMETRY_480:
        return default_archive_hold_480_path()
    if (width, height) == HOLD_GEOMETRY_720:
        return default_hold_path()
    return default_youtube_hold_path(width, height)


def generate_exact_hold(path: Path, width: int, height: int) -> bool:
    """Write a black h264+aac hold at the program's exact size.

    A 1280x720 or 640x480 hold on a different size melts Apple TV after the
    splice (Lesson 41c). Odd yuv420p sizes cannot be encoded and are skipped.
    """
    return _generate_hold_asset(
        path,
        width,
        height,
        video_input=["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r=30"],
        filter_args=[],
        kind="hold",
    )


def canonical_slate_path(width: int, height: int) -> Path:
    return hold_data_dir() / f"plex_slate_{width}x{height}.ts"


def slate_png_path() -> Path:
    return hold_data_dir() / SLATE_PNG_NAME


def generate_exact_slate(path: Path, width: int, height: int) -> bool:
    """Write the error slate at the hold's exact size, encoded like the hold.

    Same codec settings, GOP and 2 s length as ``generate_exact_hold`` so the
    mux can swap hold <-> slate at a loop boundary without a timeline jump.
    """
    png = slate_png_path()
    if not png.is_file():
        logger.info("video_hold: slate PNG missing %s", png)
        return False
    # Overlay on the same lavfi black source the hold uses: scaling the PNG
    # alone makes x264 write VUI colour signalling the hold lacks, which would
    # change the SPS at the hold <-> slate swap.
    overlay = (
        f"[1:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
        "format=yuv420p[s];[0:v][s]overlay=(W-w)/2:(H-h)/2:shortest=1[v]"
    )
    return _generate_hold_asset(
        path,
        width,
        height,
        video_input=[
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={width}x{height}:r=30",
            "-loop",
            "1",
            "-framerate",
            SLATE_FRAME_RATE,
            "-i",
            str(png),
        ],
        filter_args=["-filter_complex", overlay, "-map", "[v]", "-map", "2:a"],
        kind="slate",
    )


def _generate_hold_asset(
    path: Path,
    width: int,
    height: int,
    *,
    video_input: list[str],
    filter_args: list[str],
    kind: str,
) -> bool:
    if width <= 0 or height <= 0 or width % 2 or height % 2:
        logger.info(
            "video_hold: cannot generate exact %s for %sx%s",
            kind,
            width,
            height,
        )
        return False
    try:
        from streamtv.config import config

        ffmpeg = str(getattr(config.ffmpeg, "ffmpeg_path", "") or "ffmpeg")
        ffprobe = str(getattr(config.ffmpeg, "ffprobe_path", "") or "ffprobe")
    except Exception:
        ffmpeg = "ffmpeg"
        ffprobe = "ffprobe"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *video_input,
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo",
        *filter_args,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "high",
        "-g",
        HOLD_GENERATE_GOP,
        "-keyint_min",
        HOLD_GENERATE_GOP,
        "-sc_threshold",
        "0",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        HOLD_GENERATE_BITRATE,
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-ar",
        "48000",
        "-t",
        HOLD_GENERATE_SECONDS,
        "-f",
        "mpegts",
        "-mpegts_flags",
        "+resend_headers",
        str(tmp),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=HOLD_GENERATE_TIMEOUT_SEC)
        if not tmp.is_file() or tmp.stat().st_size < MIN_GENERATED_HOLD_BYTES:
            raise RuntimeError(f"generated hold too small: {tmp}")
        probe = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,width,height",
                "-of",
                "csv=p=0",
                str(tmp),
            ],
            text=True,
            timeout=HOLD_GENERATE_TIMEOUT_SEC,
        ).strip().splitlines()[0]
        expected = f"h264,{width},{height}"
        if probe != expected:
            raise RuntimeError(f"generated hold probe {probe!r} != {expected!r}")
        tmp.replace(path)
    except Exception as exc:
        logger.warning(
            "video_hold: exact %s generate failed for %sx%s: %s",
            kind,
            width,
            height,
            exc,
        )
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    logger.info(
        "video_hold: generated exact %s %sx%s path=%s", kind, width, height, path
    )
    return path.is_file()


def _hold_generate_lock(width: int, height: int) -> threading.Lock:
    key = (width, height)
    with _HOLD_GENERATE_LOCKS_GUARD:
        lock = _HOLD_GENERATE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _HOLD_GENERATE_LOCKS[key] = lock
        return lock


def ensure_exact_hold_path(width: int, height: int) -> Optional[Path]:
    """Return the exact-size hold, generating it when the asset is missing."""
    path = canonical_hold_path(width, height)
    if path.is_file():
        return path
    with _hold_generate_lock(width, height):
        if path.is_file():
            return path
        if generate_exact_hold(path, width, height) and path.is_file():
            return path
    return None


def discovered_hold_paths_by_geometry() -> dict[tuple[int, int], Path]:
    """Exact WxH parsed from data/plex_hold_{width}x{height}.ts filenames."""
    paths: dict[tuple[int, int], Path] = {}
    data_dir = hold_data_dir()
    if not data_dir.is_dir():
        return paths
    for path in data_dir.glob("plex_hold_*x*.ts"):
        match = _HOLD_FILE_RE.match(path.name)
        if match is None:
            continue
        paths[(int(match.group(1)), int(match.group(2)))] = path
    return paths


def youtube_hold_paths_by_geometry() -> dict[tuple[int, int], Path]:
    """YouTube wait-phase holds, including SD sizes common in the Mini cache."""
    paths = discovered_hold_paths_by_geometry()
    paths[HOLD_GEOMETRY_480] = default_archive_hold_480_path()
    paths[HOLD_GEOMETRY_720] = default_hold_path()
    for geometry in (
        HOLD_GEOMETRY_240,
        HOLD_GEOMETRY_288,
        HOLD_GEOMETRY_360,
        HOLD_GEOMETRY_480W,
        HOLD_GEOMETRY_1080,
        HOLD_GEOMETRY_1080SQ,
        HOLD_GEOMETRY_1440,
    ):
        paths[geometry] = default_youtube_hold_path(*geometry)
    return paths


def archive_hold_paths_by_geometry() -> dict[tuple[int, int], Path]:
    """Hold asset per program geometry; a hold whose SPS differs from the
    program melts Apple TV after the splice (Lesson 41c), so no fallback.

    Archive uses the same exact-size map as YouTube, plus any extra
    plex_hold_WxH.ts files generated for Archive-only geometries.
    """
    return youtube_hold_paths_by_geometry()


def pid_of_packet(packet: bytes) -> int:
    if len(packet) < 3 or packet[0] != 0x47:
        return -1
    return ((packet[1] & 0x1F) << 8) | packet[2]


def is_null_packet(packet: bytes) -> bool:
    return pid_of_packet(packet) == NULL_PID


def is_all_null_keepalive(chunk: bytes) -> bool:
    """True if chunk is empty or only MPEG-TS null packets (StreamTV keepalive)."""
    if not chunk:
        return True
    if len(chunk) < TS_PACKET_SIZE:
        return False
    # Align to sync byte if needed
    offset = 0
    if chunk[0] != 0x47:
        try:
            offset = chunk.index(0x47)
        except ValueError:
            return False
    body = chunk[offset:]
    n = len(body) // TS_PACKET_SIZE
    if n == 0:
        return False
    for i in range(n):
        pkt = body[i * TS_PACKET_SIZE : (i + 1) * TS_PACKET_SIZE]
        if not is_null_packet(pkt):
            return False
    return True


def strip_null_packets(chunk: bytes) -> bytes:
    """Return only non-null TS packets from chunk (preserve order)."""
    if not chunk:
        return b""
    offset = 0
    if chunk[0] != 0x47:
        try:
            offset = chunk.index(0x47)
        except ValueError:
            return b""
    out = bytearray()
    body = chunk[offset:]
    n = len(body) // TS_PACKET_SIZE
    for i in range(n):
        pkt = body[i * TS_PACKET_SIZE : (i + 1) * TS_PACKET_SIZE]
        if not is_null_packet(pkt):
            out.extend(pkt)
    return bytes(out)


def has_video_payload(chunk: bytes) -> bool:
    """True if chunk contains at least one non-null TS packet."""
    return bool(strip_null_packets(chunk))


# MPEG-TS PSI / common FFmpeg PMT PID — never truncate these for discontinuity.
_PSI_OR_PMT_PIDS = frozenset({0x0000, 0x0001, 0x0010, 0x0011, 0x0012, 0x0013, 0x0014, 0x1000})
# FFmpeg mpegts default elementary video PID in StreamTV holds / remux.
_DEFAULT_VIDEO_PID = 0x0100


def discontinuity_flag_chunk(chunk: bytes) -> bytes:
    """Set discontinuity_indicator on the first TS packet with adaptation field.

    If the first packet has no adaptation field, prepend a minimal discontinuity
    null-PID-free PAT-like approach: set adaptation_field_control and flag on
    the first packet when possible. Best-effort; splice hitch is acceptable.
    """
    if len(chunk) < TS_PACKET_SIZE or chunk[0] != 0x47:
        return chunk
    pkt = bytearray(chunk[:TS_PACKET_SIZE])
    afc = (pkt[3] >> 4) & 0x03
    if afc in (0b10, 0b11) and len(pkt) > 5 and pkt[4] >= 1:
        # adaptation field present; set discontinuity_indicator (bit 7 of flags)
        pkt[5] = pkt[5] | 0x80
        return bytes(pkt) + chunk[TS_PACKET_SIZE:]
    # No adaptation field: insert 1-byte adaptation with discontinuity
    # Original: sync, pid, flags with payload only (afc=01)
    # Rebuild first packet with afc=11 (adaptation + payload), shorten payload
    pid_hi, pid_lo = pkt[1], pkt[2]
    cc = pkt[3] & 0x0F
    payload = bytes(pkt[4:])
    # adaptation_field_length=1, flags=0x80 (discontinuity), then payload truncated
    new_pkt = bytearray(TS_PACKET_SIZE)
    new_pkt[0] = 0x47
    new_pkt[1] = pid_hi
    new_pkt[2] = pid_lo
    new_pkt[3] = 0x30 | cc  # adaptation + payload
    new_pkt[4] = 1
    new_pkt[5] = 0x80
    room = TS_PACKET_SIZE - 6
    new_pkt[6 : 6 + min(room, len(payload))] = payload[:room]
    return bytes(new_pkt) + chunk[TS_PACKET_SIZE:]


def discontinuity_flag_media_chunk(chunk: bytes) -> bytes:
    """Like discontinuity_flag_chunk, but never truncates PSI/PMT packets.

    Archive splices often start with SDT/PAT/PMT (payload-only). Mutating those
    by stuffing an adaptation field corrupts table sections and leaves Plex /
    Apple TV decoders in a green/pixel melt after the hold.
    """
    if len(chunk) < TS_PACKET_SIZE or chunk[0] != 0x47:
        return chunk
    n = len(chunk) // TS_PACKET_SIZE
    for i in range(n):
        off = i * TS_PACKET_SIZE
        pkt = chunk[off : off + TS_PACKET_SIZE]
        pid = pid_of_packet(pkt)
        if pid < 0 or pid in _PSI_OR_PMT_PIDS or pid == NULL_PID:
            continue
        flagged = discontinuity_flag_chunk(pkt)
        return chunk[:off] + flagged + chunk[off + TS_PACKET_SIZE :]
    return chunk


def pending_has_video_pusi(chunks: list[bytes], *, video_pid: int = _DEFAULT_VIDEO_PID) -> bool:
    """True if buffered upstream contains a video PES start (random-access hint)."""
    for chunk in chunks:
        if len(chunk) < TS_PACKET_SIZE or chunk[0] != 0x47:
            continue
        n = len(chunk) // TS_PACKET_SIZE
        for i in range(n):
            pkt = chunk[i * TS_PACKET_SIZE : (i + 1) * TS_PACKET_SIZE]
            if pid_of_packet(pkt) != video_pid:
                continue
            if pkt[1] & 0x40:  # payload_unit_start_indicator
                return True
    return False



_TS_TIMESTAMP_MASK = (1 << 33) - 1
# 30 fps hold clips: one frame in 90 kHz ticks between loop PCR spans.
_HOLD_LOOP_PCR_GAP = 3000


def _packet_payload_offset(pkt: bytes) -> int:
    afc = (pkt[3] >> 4) & 0x03
    if afc in (0, 2):
        return TS_PACKET_SIZE
    if afc == 1:
        return 4
    return 5 + pkt[4]


def _read_pcr_base(pkt: bytes) -> Optional[int]:
    afc = (pkt[3] >> 4) & 0x03
    if afc not in (2, 3) or len(pkt) < 12 or pkt[4] < 7:
        return None
    if not (pkt[5] & 0x10):
        return None
    b = pkt[6:12]
    return (b[0] << 25) | (b[1] << 17) | (b[2] << 9) | (b[3] << 1) | (b[4] >> 7)


def _write_pcr_base(pkt: bytearray, base: int) -> None:
    base &= _TS_TIMESTAMP_MASK
    ext = ((pkt[10] & 0x01) << 8) | pkt[11]
    pkt[6] = (base >> 25) & 0xFF
    pkt[7] = (base >> 17) & 0xFF
    pkt[8] = (base >> 9) & 0xFF
    pkt[9] = (base >> 1) & 0xFF
    pkt[10] = ((base & 0x01) << 7) | 0x7E | ((ext >> 8) & 0x01)
    pkt[11] = ext & 0xFF


def _read_pts(buf: bytes, off: int) -> int:
    b0, b1, b2, b3, b4 = buf[off : off + 5]
    return (
        ((b0 >> 1) & 0x07) << 30
        | (b1 << 22)
        | ((b2 >> 1) & 0x7F) << 15
        | (b3 << 7)
        | ((b4 >> 1) & 0x7F)
    )


def _write_pts(buf: bytearray, off: int, value: int, prefix: int) -> None:
    value &= _TS_TIMESTAMP_MASK
    buf[off] = ((prefix & 0x0F) << 4) | (((value >> 30) & 0x07) << 1) | 1
    buf[off + 1] = (value >> 22) & 0xFF
    buf[off + 2] = (((value >> 15) & 0x7F) << 1) | 1
    buf[off + 3] = (value >> 7) & 0xFF
    buf[off + 4] = ((value & 0x7F) << 1) | 1


def _note_hold_cc(pkt: bytes, cc_state: dict[int, int]) -> None:
    pid = pid_of_packet(pkt)
    if pid < 0 or pid == NULL_PID:
        return
    afc = (pkt[3] >> 4) & 0x03
    cc = pkt[3] & 0x0F
    if afc in (1, 3):
        cc_state[pid] = (cc + 1) & 0x0F
    elif afc == 2:
        cc_state[pid] = cc


def _stamp_hold_packet(
    pkt: bytearray,
    *,
    cc_state: dict[int, int],
    ts_offset: int,
    audio_pids: Optional[set[int]] = None,
    audio_bias_ticks: int = 0,
) -> None:
    pid = pid_of_packet(pkt)
    if pid < 0 or pid == NULL_PID:
        return
    afc = (pkt[3] >> 4) & 0x03
    has_payload = afc in (1, 3)
    next_cc = cc_state.get(pid)
    first_for_pid = next_cc is None
    if first_for_pid:
        next_cc = pkt[3] & 0x0F
    if has_payload:
        pkt[3] = (pkt[3] & 0xF0) | (next_cc & 0x0F)
        cc_state[pid] = (next_cc + 1) & 0x0F
    elif afc == 2:
        # ISO 13818-1: adaptation-only packets repeat the last payload CC.
        stamped_cc = next_cc if first_for_pid else ((next_cc - 1) & 0x0F)
        pkt[3] = (pkt[3] & 0xF0) | (stamped_cc & 0x0F)
        cc_state[pid] = (stamped_cc + 1) & 0x0F
    else:
        pkt[3] = (pkt[3] & 0xF0) | (next_cc & 0x0F)
    if not ts_offset:
        return
    pcr = _read_pcr_base(pkt)
    if pcr is not None:
        _write_pcr_base(pkt, pcr + ts_offset)
    if not (pkt[1] & 0x40) or not has_payload:
        return
    off = _packet_payload_offset(pkt)
    if off + 9 > TS_PACKET_SIZE or bytes(pkt[off : off + 3]) != b"\x00\x00\x01":
        return
    pts_dts = (pkt[off + 7] >> 6) & 0x03
    hdr_len = pkt[off + 8]
    if pts_dts not in (2, 3) or hdr_len < 5 or off + 14 > TS_PACKET_SIZE:
        return
    pts = _read_pts(pkt, off + 9)
    extra = audio_bias_ticks if (audio_pids and pid in audio_pids) else 0
    shift = ts_offset + extra
    prefix = 0x02 if pts_dts == 2 else 0x03
    _write_pts(pkt, off + 9, pts + shift, prefix)
    if pts_dts == 3 and hdr_len >= 10 and off + 19 <= TS_PACKET_SIZE:
        dts = _read_pts(pkt, off + 14)
        _write_pts(pkt, off + 14, dts + shift, 0x01)



_ADTS_SAMPLE_RATES = (
    96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350
)


def _adts_frames_and_ticks(payload: bytes) -> tuple[int, int]:
    """Count ADTS frames in a TS payload and the 90 kHz duration of one frame."""
    frames = 0
    ticks = 0
    i = 0
    n = len(payload)
    while i + 7 <= n:
        if payload[i] != 0xFF or (payload[i + 1] & 0xF0) != 0xF0:
            i += 1
            continue
        sr_index = (payload[i + 2] >> 2) & 0x0F
        frame_len = ((payload[i + 3] & 0x03) << 11) | (payload[i + 4] << 3) | ((payload[i + 5] >> 5) & 0x07)
        if sr_index >= len(_ADTS_SAMPLE_RATES) or frame_len < 7:
            break
        frames += 1
        if not ticks:
            ticks = int(round(TS_CLOCK_HZ * 1024 / _ADTS_SAMPLE_RATES[sr_index]))
        i += frame_len
    return frames, ticks


def _hold_loop_timestamp_span(data: bytes) -> int:
    """Ticks to add on each hold replay so PCR and PES timestamps keep moving forward.

    PCR often ends hundreds of milliseconds before the last audio/video PTS.
    A PCR-only span restarts the next loop on top of those trailing frames and
    Plex then reports non-existing PPS / a stuck playbackTime near 1s.
    """
    first_pcr: Optional[int] = None
    last_pcr: Optional[int] = None
    first_pts: dict[int, int] = {}
    last_pts: dict[int, int] = {}
    audio_frames_after_pts: dict[int, int] = {}
    audio_frame_ticks: dict[int, int] = {}
    for i in range(0, len(data), TS_PACKET_SIZE):
        pkt = data[i : i + TS_PACKET_SIZE]
        pcr = _read_pcr_base(pkt)
        if pcr is not None:
            if first_pcr is None:
                first_pcr = pcr
            last_pcr = pcr
        pid = pid_of_packet(pkt)
        pes = _pes_timestamps(pkt)
        if pes is not None:
            lo, hi = min(pes), max(pes)
            if pid not in first_pts or lo < first_pts[pid]:
                first_pts[pid] = lo
            if pid not in last_pts or hi > last_pts[pid]:
                last_pts[pid] = hi
            audio_frames_after_pts[pid] = 0
        if pid in last_pts and ((pkt[3] >> 4) & 0x03) in (1, 3):
            payload = pkt[_packet_payload_offset(pkt) :]
            frames, ticks = _adts_frames_and_ticks(payload)
            if frames:
                audio_frames_after_pts[pid] = audio_frames_after_pts.get(pid, 0) + frames
                audio_frame_ticks[pid] = ticks
    deltas: list[int] = []
    if first_pcr is not None and last_pcr is not None:
        deltas.append((last_pcr - first_pcr) & _TS_TIMESTAMP_MASK)
    for pid, start in first_pts.items():
        end = last_pts[pid]
        extra = audio_frames_after_pts.get(pid, 0)
        ticks = audio_frame_ticks.get(pid, 0)
        if extra and ticks:
            # Packed AAC PES carries one PTS; later frames still occupy the timeline.
            end = last_pts[pid] + extra * ticks
        deltas.append((end - start) & _TS_TIMESTAMP_MASK)
    if not deltas:
        return 0
    return max(deltas) + _HOLD_LOOP_PCR_GAP


def _stamp_hold_chunk(
    piece: bytes,
    *,
    cc_state: dict[int, int],
    ts_offset: int,
    first_loop: bool,
) -> bytes:
    out = bytearray()
    for i in range(0, len(piece), TS_PACKET_SIZE):
        pkt = bytearray(piece[i : i + TS_PACKET_SIZE])
        if first_loop:
            _note_hold_cc(pkt, cc_state)
        else:
            _stamp_hold_packet(pkt, cc_state=cc_state, ts_offset=ts_offset)
        out.extend(pkt)
    return bytes(out)


def hold_loop_bitrate_bps(data: bytes) -> float:
    """True bitrate of one hold loop (bytes over PCR span); nominal when unknown."""
    span = _hold_loop_timestamp_span(data)
    if span <= _HOLD_LOOP_PCR_GAP or not data:
        return float(HOLD_BITRATE_BPS)
    return (len(data) * 8) * TS_CLOCK_HZ / float(span)


def _pes_timestamps(pkt: bytes) -> Optional[tuple[int, int]]:
    """(pts, dts) of a PES start packet; dts falls back to pts. None otherwise."""
    afc = (pkt[3] >> 4) & 0x03
    if not (pkt[1] & 0x40) or afc not in (1, 3):
        return None
    off = _packet_payload_offset(pkt)
    if off + 14 > TS_PACKET_SIZE or bytes(pkt[off : off + 3]) != b"\x00\x00\x01":
        return None
    flags = (pkt[off + 7] >> 6) & 0x03
    if flags not in (2, 3) or pkt[off + 8] < 5:
        return None
    pts = _read_pts(pkt, off + 9)
    if flags == 3 and pkt[off + 8] >= 10 and off + 19 <= TS_PACKET_SIZE:
        return pts, _read_pts(pkt, off + 14)
    return pts, pts


class HoldTimeline:
    """Continuity and timestamps of the hold bytes already on the wire."""

    def __init__(self) -> None:
        self.cc_state: dict[int, int] = {}
        self.last_pcr: Optional[int] = None
        self.max_ts: Optional[int] = None
        self.emitted = False
        self.audio_pids: set[int] = set()

    def observe(self, chunk: bytes, *, emitted: bool = True) -> None:
        for i in range(0, len(chunk) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE):
            pkt = chunk[i : i + TS_PACKET_SIZE]
            if emitted:
                self.emitted = True
            _note_hold_cc(pkt, self.cc_state)
            pcr = _read_pcr_base(pkt)
            if pcr is not None:
                self.last_pcr = pcr
            pid = pid_of_packet(pkt)
            if pid >= 0 and ((pkt[3] >> 4) & 0x03) in (1, 3):
                payload = pkt[_packet_payload_offset(pkt) :]
                if _adts_frames_and_ticks(payload)[0]:
                    self.audio_pids.add(pid)
            stamps = _pes_timestamps(pkt)
            if stamps is not None:
                top = max(stamps)
                if self.max_ts is None or top > self.max_ts:
                    self.max_ts = top


def _split_packets(chunks: list[bytes]) -> list[bytes]:
    out: list[bytes] = []
    for chunk in chunks:
        for i in range(0, len(chunk) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE):
            out.append(chunk[i : i + TS_PACKET_SIZE])
    return out


def splice_ts_offset(timeline: HoldTimeline, packets: list[bytes]) -> Optional[int]:
    """Offset that places upstream just after the hold on the hold's timeline.

    Upstream starts near PTS/PCR 0 while the hold has run for many seconds; a
    raw splice jumps the clock backward and Plex's remux drops or stalls it.
    Returns None when either side has no timestamps to anchor on.
    """
    first_pcr: Optional[int] = None
    first_ts: Optional[int] = None
    seen_pid: set[int] = set()
    for pkt in packets:
        if first_pcr is None:
            first_pcr = _read_pcr_base(pkt)
        pid = pid_of_packet(pkt)
        if pid in seen_pid:
            continue
        stamps = _pes_timestamps(pkt)
        if stamps is not None:
            seen_pid.add(pid)
            low = min(stamps)
            if first_ts is None or low < first_ts:
                first_ts = low
    needs: list[int] = []
    if timeline.max_ts is not None and first_ts is not None:
        needs.append(timeline.max_ts + HOLD_SPLICE_PTS_GAP - first_ts)
    if timeline.last_pcr is not None and first_pcr is not None:
        needs.append(timeline.last_pcr + HOLD_SPLICE_PCR_GAP - first_pcr)
    return max(needs) if needs else None


class IdrScanner:
    """Incrementally find the first video access unit holding SPS+PPS+IDR."""

    def __init__(self, video_pid: int = _DEFAULT_VIDEO_PID) -> None:
        self.video_pid = video_pid
        self.packet_count = 0
        self.idr_index: Optional[int] = None
        self._au_start: Optional[int] = None
        self._tail = b""
        self._nals: set[int] = set()

    @property
    def ready(self) -> bool:
        return self.idr_index is not None

    def feed(self, chunk: bytes) -> None:
        for i in range(0, len(chunk) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE):
            pkt = chunk[i : i + TS_PACKET_SIZE]
            idx = self.packet_count
            self.packet_count += 1
            if self.idr_index is not None or pid_of_packet(pkt) != self.video_pid:
                continue
            if ((pkt[3] >> 4) & 0x03) not in (1, 3):
                continue
            if pkt[1] & 0x40:
                self._au_start = idx
                self._tail = b""
                self._nals = set()
            elif self._au_start is None:
                continue
            data = self._tail + pkt[_packet_payload_offset(pkt) :]
            pos = data.find(b"\x00\x00\x01")
            while pos >= 0 and pos + 3 < len(data):
                self._nals.add(data[pos + 3] & 0x1F)
                pos = data.find(b"\x00\x00\x01", pos + 3)
            self._tail = data[-3:]
            if {_NAL_SPS, _NAL_PPS, _NAL_IDR} <= self._nals:
                self.idr_index = self._au_start


def trim_before_idr(packets: list[bytes], idr_index: int, video_pid: int) -> list[bytes]:
    """Drop media before the IDR access unit; keep PSI and whole PES packets only."""
    out: list[bytes] = []
    started: set[int] = {video_pid}
    for idx, pkt in enumerate(packets):
        pid = pid_of_packet(pkt)
        if idx >= idr_index or pid in _PSI_OR_PMT_PIDS:
            if idx >= idr_index and pid not in _PSI_OR_PMT_PIDS and pid not in started:
                if not (pkt[1] & 0x40):
                    continue
                started.add(pid)
            out.append(pkt)
    return out


def restamp_upstream(
    packets: list[bytes],
    *,
    cc_state: dict[int, int],
    ts_offset: int,
    timeline: Optional[HoldTimeline] = None,
) -> bytes:
    """Continue hold continuity counters and shift PCR/PTS/DTS by ts_offset."""
    audio_pids = timeline.audio_pids if timeline is not None else None
    bias = _hold_audio_pts_bias_ticks()
    out = bytearray()
    for raw in packets:
        pkt = bytearray(raw)
        _stamp_hold_packet(
            pkt,
            cc_state=cc_state,
            ts_offset=ts_offset,
            audio_pids=audio_pids,
            audio_bias_ticks=bias,
        )
        out.extend(pkt)
    return bytes(out)


def flag_first_pcr_discontinuity(packets: list[bytes]) -> None:
    """Set discontinuity_indicator on the first PCR packet (in place via list)."""
    for idx, raw in enumerate(packets):
        if _read_pcr_base(raw) is not None:
            pkt = bytearray(raw)
            pkt[5] |= 0x80
            packets[idx] = bytes(pkt)
            return


def _ts_pids(data: bytes) -> set[int]:
    return {
        pid
        for i in range(0, len(data) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE)
        if (pid := pid_of_packet(data[i : i + TS_PACKET_SIZE])) >= 0
        and pid != NULL_PID
    }


def _first_pcr(data: bytes) -> Optional[int]:
    for i in range(0, len(data) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE):
        pcr = _read_pcr_base(data[i : i + TS_PACKET_SIZE])
        if pcr is not None:
            return pcr
    return None


def load_compatible_slate(hold_data: bytes, slate_path: HoldPath) -> Optional[bytes]:
    """Slate bytes when they can replace the hold on the same timeline, else None.

    The mux swaps assets at a loop boundary reusing one continuity/timestamp
    clock, so the slate must have the hold's PIDs, first PCR and loop span.
    """
    path = Path(slate_path)
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    usable = len(raw) - (len(raw) % TS_PACKET_SIZE)
    data = raw[:usable]
    if not data:
        return None
    if (
        _hold_loop_timestamp_span(data) != _hold_loop_timestamp_span(hold_data)
        or _first_pcr(data) != _first_pcr(hold_data)
        or _ts_pids(data) != _ts_pids(hold_data)
    ):
        logger.warning(
            "video_hold: slate %s does not match hold timeline; slate disabled",
            path.name,
        )
        return None
    return data


async def iter_hold_file(
    hold_path: HoldPath,
    *,
    chunk_size: int = DEFAULT_HOLD_CHUNK,
    slate_path: Optional[HoldPath] = None,
    slate_active: Optional[Callable[[], bool]] = None,
    rate_state: Optional[dict[str, float]] = None,
) -> AsyncIterator[bytes]:
    """Infinite loop reading hold MPEG-TS file in chunk_size pieces (caller paces).

    Each replay rewrites continuity counters and PCR/PTS/DTS so Plex/Apple TV
    keep decoding the black hold until splice. A raw file loop jumps CC and
    PCR backward every ~2s and freezes Live TV on the hold frame.

    With ``slate_path`` and ``slate_active`` the loop plays the error slate
    instead of the hold whenever ``slate_active()`` is true at a loop boundary
    (IDR-aligned). ``rate_state["bps"]`` is kept at the playing asset's bitrate
    so the caller paces both in real time.
    """
    path = Path(hold_path)
    if not path.is_file():
        raise FileNotFoundError(f"Plex hold TS missing: {path}")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"Plex hold TS empty: {path}")
    # Align loop to 188-byte packets
    usable = len(data) - (len(data) % TS_PACKET_SIZE)
    if usable <= 0:
        raise ValueError(f"Plex hold TS too short: {path}")
    data = data[:usable]
    cc_state: dict[int, int] = {}
    hold_span = _hold_loop_timestamp_span(data)
    hold_bps = hold_loop_bitrate_bps(data)
    slate_data: Optional[bytes] = None
    slate_span = 0
    slate_bps = hold_bps
    slate_rejected = False
    ts_offset = 0
    loop_index = 0
    while True:
        asset, span, bps = data, hold_span, hold_bps
        if slate_path is not None and slate_active is not None and slate_active():
            if slate_data is None and not slate_rejected and Path(slate_path).is_file():
                slate_data = load_compatible_slate(data, slate_path)
                slate_rejected = slate_data is None
                if slate_data is not None:
                    slate_span = _hold_loop_timestamp_span(slate_data)
                    slate_bps = hold_loop_bitrate_bps(slate_data)
            if slate_data is not None:
                asset, span, bps = slate_data, slate_span, slate_bps
        if rate_state is not None:
            rate_state["bps"] = bps
        first_loop = loop_index == 0
        for i in range(0, len(asset), chunk_size):
            piece = asset[i : i + chunk_size]
            # pad to packet boundary for last slice
            rem = len(piece) % TS_PACKET_SIZE
            if rem:
                piece = piece[: len(piece) - rem]
            if piece:
                yield _stamp_hold_chunk(
                    piece,
                    cc_state=cc_state,
                    ts_offset=0 if first_loop else ts_offset,
                    first_loop=first_loop,
                )
        ts_offset += span
        loop_index += 1


async def video_hold_mux(
    upstream: AsyncIterator[bytes],
    *,
    hold_path: Optional[HoldPath] = None,
    silence_sec: Optional[float] = None,
    rehold_on_silence: bool = True,
    hold_label: Optional[str] = None,
    min_splice_bytes: int = 0,
    require_video_pusi: bool = False,
    require_idr: bool = False,
    grace_sec: float = 0.0,
    slate_path: Optional[HoldPath] = None,
    slate_active: Optional[Callable[[], bool]] = None,
) -> AsyncIterator[bytes]:
    """Yield hold until upstream has real video; optionally re-hold on silence/nulls.

    The first hold -> upstream splice rebases upstream PCR/PTS/DTS and continuity
    counters onto the hold's timeline (a raw splice jumps the clock back to ~0).
    ``require_idr`` waits for an access unit with SPS+PPS+IDR (falls back to PUSI
    after IDR_GATE_MAX_SEC) and trims media before it. ``grace_sec`` withholds the
    hold for that long so an upstream that is already fast is passed untouched.

    When ``rehold_on_silence`` is False (YouTube wait-phase on native /auto/v*):
    emit hold only until the first non-null splice, then pass upstream forever.
    That avoids Archive-style post-splice black freeze while still covering the
    youtube_full_cache tune-buffer gap that returns Plex to the guide.

    ``min_splice_bytes`` (Archive wait-phase) keeps emitting hold until at least
    that many cleaned upstream bytes are buffered, so a tiny first FFmpeg burst
    followed by stdout stall does not leave the client with no A/V.
    ``require_video_pusi`` also waits for a video PES start before splicing so
    decoders are not handed mid-GOP after the black hold.
    """
    path = Path(hold_path) if hold_path else default_hold_path()
    if silence_sec is None:
        silence_sec = silence_sec_from_env()
    splice_floor = max(0, int(min_splice_bytes))
    queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue(maxsize=64)
    stop = asyncio.Event()

    async def _pump_upstream() -> None:
        # FFmpeg reads are 8192 bytes (43 TS packets + 96 byte tail). Cutting
        # each read on its own drops the straddling packet and the next read
        # resyncs, which is a continuity jump every chunk — Plex tears.
        carry = b""
        try:
            async for chunk in upstream:
                if stop.is_set():
                    break
                # A new chunk that already starts on 0x47 is not the tail of the
                # previous packet (tests, or a resync). Drop the orphan tail.
                # A real FFmpeg read that continues a split packet does not
                # start with 0x47, so the tail is prepended.
                if carry and chunk[:1] == b"\x47" and carry[:1] == b"\x47":
                    carry = b""
                data = carry + chunk
                if data and data[0] != 0x47:
                    sync_at = data.find(0x47)
                    if sync_at < 0:
                        carry = b""
                        continue
                    data = data[sync_at:]
                usable = len(data) - (len(data) % TS_PACKET_SIZE)
                carry = data[usable:]
                piece = data[:usable]
                if not piece or is_all_null_keepalive(piece):
                    continue
                cleaned = strip_null_packets(piece)
                if not cleaned:
                    continue
                # Block when full. Dropping the oldest chunk opens continuity
                # gaps and Plex/Apple TV tear for the rest of the item.
                await queue.put(cleaned)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("video_hold upstream ended: %s", exc)
        finally:
            try:
                queue.put_nowait(None)  # sentinel EOF
            except asyncio.QueueFull:
                pass

    pump = asyncio.create_task(_pump_upstream(), name="plex-video-hold-upstream")
    loop = asyncio.get_running_loop()
    holding = True
    try:
        hold_bps = hold_loop_bitrate_bps(path.read_bytes())
    except OSError:
        hold_bps = float(HOLD_BITRATE_BPS)
    rate_state: dict[str, float] = {"bps": hold_bps}

    def _new_hold_iter() -> AsyncIterator[bytes]:
        return iter_hold_file(
            path,
            chunk_size=HOLD_MUX_CHUNK_BYTES,
            slate_path=slate_path,
            slate_active=slate_active,
            rate_state=rate_state,
        )

    hold_iter = _new_hold_iter()
    # Observe hold timestamps before grace/upstream can splice (otherwise
    # hold_emitted=False → ts_offset=None → no restamp → Apple TV/Plex A/V blowout).
    try:
        _prime_chunk = await hold_iter.__anext__()
    except StopAsyncIteration:
        hold_iter = _new_hold_iter()
        _prime_chunk = await hold_iter.__anext__()
    timeline = HoldTimeline()
    # Record the primed hold timestamps, but do not treat them as on the wire.
    # Grace can splice before that chunk is yielded; marking emitted here would
    # restamp an upstream the client never saw a hold in front of.
    timeline.observe(_prime_chunk, emitted=False)
    held_chunk: Optional[bytes] = _prime_chunk
    first_upstream = True
    pending: list[bytes] = []
    pending_bytes = 0
    scanner = IdrScanner()
    pending_since: Optional[float] = None
    grace_deadline = loop.time() + max(0.0, grace_sec)
    # Active after each hold -> upstream splice; cleared when a re-hold starts.
    rebase_state: dict[str, Any] = {"on": False, "offset": 0}
    hold_pace_deadline = 0.0
    hold_yields = 0

    try:
        while True:
            if holding:
                in_grace = grace_sec > 0 and loop.time() < grace_deadline
                if in_grace:
                    pace = max(0.001, grace_deadline - loop.time())
                else:
                    # Pull the next hold chunk only after the previous one was
                    # emitted on the pace clock. Reusing a stashed chunk keeps
                    # IDR/PUSI waits from dumping the hold at upstream speed.
                    if held_chunk is None:
                        try:
                            held_chunk = await hold_iter.__anext__()
                        except StopAsyncIteration:
                            hold_iter = _new_hold_iter()
                            held_chunk = await hold_iter.__anext__()
                        pace = hold_chunk_pace_sec(len(held_chunk), rate_state["bps"])
                        hold_pace_deadline = loop.time() + pace
                    else:
                        pace = max(0.001, hold_pace_deadline - loop.time())
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=pace)
                except asyncio.TimeoutError:
                    if held_chunk is not None:
                        timeline.observe(held_chunk)
                        hold_yields += 1
                        yield held_chunk
                        held_chunk = None
                    continue
                if item is None:
                    # Upstream EOF while holding — flush any buffered burst, else stop
                    if not pending:
                        break
                    item = b""  # fall through to splice pending only
                else:
                    if not pending:
                        pending_since = loop.time()
                    pending.append(item)
                    pending_bytes += len(item)
                    if require_idr:
                        scanner.feed(item)
                    thin = splice_floor > 0 and pending_bytes < splice_floor
                    no_pusi = require_video_pusi and not pending_has_video_pusi(
                        pending
                    )
                    idr_wait = (
                        require_idr
                        and not scanner.ready
                        and (loop.time() - (pending_since or loop.time()))
                        < IDR_GATE_MAX_SEC
                    )
                    if thin or no_pusi or idr_wait:
                        # Keep buffering upstream. Hold stays on the pace clock;
                        # emitting a hold chunk here races the timeline ahead of
                        # wall clock and Plex freezes after the splice.
                        continue
                holding = False
                flush = pending
                pending = []
                flush_bytes = pending_bytes
                pending_bytes = 0
                pending_since = None
                if first_upstream and flush:
                    first_upstream = False
                    packets = _split_packets(flush)
                    if require_idr and scanner.idr_index is not None:
                        packets = trim_before_idr(
                            packets, scanner.idr_index, scanner.video_pid
                        )
                    offset = (
                        splice_ts_offset(timeline, packets) if timeline.emitted else None
                    )
                    splice_restamp = _hold_splice_restamp_enabled()
                    continuous = _hold_continuous_restamp_enabled()
                    if offset is not None and splice_restamp:
                        flag_first_pcr_discontinuity(packets)
                        flush = [
                            restamp_upstream(
                                packets,
                                cc_state=timeline.cc_state,
                                ts_offset=offset,
                                timeline=timeline,
                            )
                        ]
                        if continuous:
                            rebase_state["on"] = True
                            rebase_state["offset"] = offset
                    else:
                        flush = [b"".join(packets)]
                        if timeline.emitted and flush[0]:
                            flush[0] = discontinuity_flag_media_chunk(flush[0])
                    logger.info(
                        "video_hold: spliced to upstream "
                        "(silence_sec=%.1f rehold=%s hold=%s flush_bytes=%d "
                        "hold_emitted=%s ts_offset=%s idr_index=%s "
                        "splice_restamp=%s continuous_restamp=%s)",
                        silence_sec,
                        rehold_on_silence,
                        hold_label or path.name,
                        flush_bytes,
                        timeline.emitted,
                        offset,
                        scanner.idr_index,
                        splice_restamp,
                        continuous,
                    )
                for piece in flush:
                    if piece:
                        yield piece
                continue

            # Playing upstream — wait for next chunk or long silence timeout
            if rehold_on_silence:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=silence_sec)
                except asyncio.TimeoutError:
                    logger.info(
                        "video_hold: upstream silent >%.1fs — resuming hold",
                        silence_sec,
                    )
                    holding = True
                    first_upstream = True
                    rebase_state["on"] = False
                    timeline = HoldTimeline()
                    continue
            else:
                # Wait-phase: block until next real chunk (no black re-hold)
                item = await queue.get()

            if item is None:
                if not rehold_on_silence:
                    # End of upstream after wait-phase splice — stop cleanly
                    break
                logger.info("video_hold: upstream EOF — resuming hold")
                holding = True
                first_upstream = True
                rebase_state["on"] = False
                timeline = HoldTimeline()
                # Do not break — keep hold for mid-show item gaps until client disconnects
                continue
            if rebase_state["on"] and _hold_continuous_restamp_enabled():
                item = restamp_upstream(
                    _split_packets([item]),
                    cc_state=timeline.cc_state,
                    ts_offset=rebase_state["offset"],
                    timeline=timeline,
                )
            yield item
    finally:
        stop.set()
        pump.cancel()
        try:
            await pump
        except asyncio.CancelledError:
            pass
        try:
            await hold_iter.aclose()
        except Exception:
            pass


def youtube_wait_hold_env_enabled() -> bool:
    """STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE defaults off (spinner/black while cold).

    Opt-in with STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=1 once on-air downloads are reliable.
    """
    return os.environ.get("STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def channel_needs_youtube_wait_hold(channel_number: str, db: Any) -> bool:
    """True when youtube_full_cache is on and this channel's on-air/playlist is YouTube.

    Archive/CDN-first channels must not be wrapped (copy-mode splice black freeze).
    """
    if not youtube_wait_hold_env_enabled():
        return False
    try:
        from streamtv.cache.playback_mode import youtube_full_cache_enabled
        from streamtv.database.models import (
            Channel,
            ChannelPlaybackPosition,
            MediaItem,
            Playlist,
            PlaylistItem,
            StreamSource,
        )
    except Exception:
        return False

    if not youtube_full_cache_enabled():
        return False

    ch = (
        db.query(Channel)
        .filter(Channel.number == str(channel_number), Channel.enabled == True)  # noqa: E712
        .first()
    )
    if not ch:
        return False

    pos = (
        db.query(ChannelPlaybackPosition)
        .filter(ChannelPlaybackPosition.channel_id == ch.id)
        .first()
    )
    if pos and pos.last_item_media_id:
        media = (
            db.query(MediaItem).filter(MediaItem.id == pos.last_item_media_id).first()
        )
        if media is not None and media.source == StreamSource.YOUTUBE:
            return True

    hit = (
        db.query(MediaItem.id)
        .join(PlaylistItem, PlaylistItem.media_item_id == MediaItem.id)
        .join(Playlist, Playlist.id == PlaylistItem.playlist_id)
        .filter(
            Playlist.channel_id == ch.id,
            MediaItem.source == StreamSource.YOUTUBE,
        )
        .limit(1)
        .first()
    )
    return hit is not None


def slate_enabled() -> bool:
    return os.environ.get(_SLATE_ENV, "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _generate_slate_in_background(width: int, height: int) -> None:
    key = (width, height)
    with _HOLD_GENERATE_LOCKS_GUARD:
        if key in _SLATE_GENERATING:
            return
        _SLATE_GENERATING.add(key)

    def _run() -> None:
        try:
            generate_exact_slate(canonical_slate_path(width, height), width, height)
        finally:
            with _HOLD_GENERATE_LOCKS_GUARD:
                _SLATE_GENERATING.discard(key)

    threading.Thread(target=_run, name="plex-slate-generate", daemon=True).start()


def slate_hooks(
    channel_number: Optional[str], geometry: tuple[int, int]
) -> dict[str, Any]:
    """``slate_path``/``slate_active`` kwargs for ``video_hold_mux`` (or {})."""
    if channel_number is None or not slate_enabled():
        return {}
    width, height = geometry
    path = canonical_slate_path(width, height)

    def _active() -> bool:
        if not has_recent_resolve_failure(channel_number):
            return False
        if path.is_file():
            return True
        _generate_slate_in_background(width, height)
        return False

    return {"slate_path": path, "slate_active": _active}


def maybe_wrap_mpegts_hold(
    response: Any,
    *,
    hold_path: Optional[HoldPath] = None,
    silence_sec: Optional[float] = None,
    enabled: Optional[bool] = None,
    rehold_on_silence: bool = True,
    hold_label: Optional[str] = None,
    min_splice_bytes: int = 0,
    require_video_pusi: bool = False,
    require_idr: bool = False,
    grace_sec: float = 0.0,
    channel_number: Optional[str] = None,
    hold_geometry: Optional[tuple[int, int]] = None,
) -> Any:
    """Wrap a StreamingResponse body with video hold when enabled and hold file exists.

    ``channel_number`` + ``hold_geometry`` (the hold's exact WxH; the default
    hold is 1280x720) enable the error slate for that channel.
    """
    if enabled is None:
        enabled = os.environ.get("STREAMTV_PLEX_VIDEO_HOLD", "1").strip() not in (
            "0",
            "false",
            "no",
            "off",
        )
    if not enabled:
        return response
    if not isinstance(response, StreamingResponse):
        return response
    path = Path(hold_path) if hold_path else default_hold_path()
    if not path.is_file():
        logger.warning("Plex video hold disabled — missing %s", path)
        return response

    upstream_body = response.body_iterator
    effective_silence = (
        silence_sec if silence_sec is not None else silence_sec_from_env()
    )

    if channel_number is not None and hold_geometry is None and hold_path is None:
        hold_geometry = HOLD_GEOMETRY_720
    slate_kwargs = (
        slate_hooks(channel_number, hold_geometry)
        if channel_number is not None and hold_geometry is not None
        else {}
    )

    async def _held() -> AsyncIterator[bytes]:
        async for chunk in video_hold_mux(
            upstream_body,
            hold_path=path,
            **slate_kwargs,
            silence_sec=effective_silence,
            rehold_on_silence=rehold_on_silence,
            hold_label=hold_label,
            min_splice_bytes=min_splice_bytes,
            require_video_pusi=require_video_pusi,
            require_idr=require_idr,
            grace_sec=grace_sec,
        ):
            yield chunk

    return StreamingResponse(
        _held(),
        status_code=response.status_code,
        headers=dict(response.headers),
        media_type=response.media_type or "video/mp2t",
        background=response.background,
    )


def on_air_media_item(channel_number: str, db: Any) -> Any:
    """Current playout MediaItem for a channel, or None."""
    from streamtv.database.models import Channel, ChannelPlaybackPosition, MediaItem

    ch = (
        db.query(Channel)
        .filter(Channel.number == str(channel_number), Channel.enabled == True)  # noqa: E712
        .first()
    )
    if not ch:
        return None
    pos = (
        db.query(ChannelPlaybackPosition)
        .filter(ChannelPlaybackPosition.channel_id == ch.id)
        .first()
    )
    if not pos or not pos.last_item_media_id:
        return None
    return db.query(MediaItem).filter(MediaItem.id == pos.last_item_media_id).first()


def youtube_cached_geometry(source_id: str) -> Optional[tuple[int, int]]:
    """Probe a READY YouTube cache file. Unknown geometry must not guess a hold."""
    from streamtv.config import config

    sid = str(source_id or "").strip()
    if not sid:
        return None
    path = Path(config.cache.cache_directory) / "youtube" / f"{sid}.mp4"
    if not path.is_file():
        return None
    ffprobe = str(getattr(config.ffmpeg, "ffprobe_path", "") or "ffprobe")
    try:
        import subprocess

        out = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(path),
            ],
            text=True,
            timeout=8,
        ).strip()
    except Exception:
        return None
    parts = [p.strip() for p in out.split(",") if p.strip()]
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def youtube_hold_pick(
    channel_number: str,
    db: Any,
) -> tuple[Optional[Path], Optional[tuple[int, int]], str]:
    """Pick a geometry-matched hold for the on-air YouTube cache file."""
    try:
        media = on_air_media_item(channel_number, db)
    except Exception as exc:
        return None, None, f"on-air lookup failed: {exc}"
    if media is None:
        return None, None, "no on-air media"
    return youtube_hold_pick_for_source(str(getattr(media, "source_id", "") or ""))


def youtube_hold_pick_for_source(
    source_id: str,
) -> tuple[Optional[Path], Optional[tuple[int, int]], str]:
    """Blocking part of youtube_hold_pick (ffprobe / hold encode); no DB access."""
    geometry = youtube_cached_geometry(source_id)
    if geometry is None:
        return None, None, "no cached YouTube geometry"
    # Mini 720p upscale: the program SPS is 1280x720, so the hold must be too.
    geometry = scale_720.program_geometry(geometry)
    path = ensure_exact_hold_path(*geometry)
    if path is None:
        return None, geometry, f"no exact hold for {geometry[0]}x{geometry[1]}"
    return path, geometry, "geometry match"


def maybe_wrap_youtube_wait_hold(
    response: Any,
    channel_number: str,
    db: Any,
    *,
    hold_path: Optional[HoldPath] = None,
) -> Any:
    """Hold only for YouTube full-cache channels during null-keepalive wait (no re-hold).

    A hold whose SPS differs from the program melts Apple TV after the splice
    (Lesson 41c). Skip the wrap when the cached file geometry is unknown or has
    no matching hold asset.
    """
    if not channel_needs_youtube_wait_hold(channel_number, db):
        return response
    path: Optional[Path]
    geometry: Optional[tuple[int, int]]
    reason = "explicit hold_path"
    if hold_path is not None:
        path = Path(hold_path)
        geometry = None
    else:
        path, geometry, reason = youtube_hold_pick(channel_number, db)
    if path is None or not path.is_file():
        logger.info(
            "video_hold: YouTube wait-phase skip for channel %s — %s",
            channel_number,
            reason if path is None else f"hold asset missing: {path}",
        )
        return response
    label = (
        f"{geometry[0]}x{geometry[1]}"
        if geometry is not None
        else "youtube-wait"
    )
    logger.info(
        "video_hold: YouTube wait-phase wrap for channel %s hold=%s path=%s (rehold=False)",
        channel_number,
        label,
        path,
    )
    return maybe_wrap_mpegts_hold(
        response,
        hold_path=path,
        rehold_on_silence=False,
        hold_label=label,
        require_idr=True,
        grace_sec=DEFAULT_WAIT_GRACE_SEC,
    )


def archive_hold_pick(
    stream_url: Optional[str],
) -> tuple[Optional[Path], Optional[tuple[int, int]], str]:
    """Pick the hold asset matching an Archive item's exact geometry.

    Returns (hold_path or None, geometry or None, reason). None means skip the
    wrap: unknown geometry must not be guessed onto 480/720. Missing sidecar
    WxH is probed and stored. A missing exact hold file is generated at the
    program size; channels are not allowlisted.
    """
    from streamtv.utils import archive_derivative, archive_probe_cache

    if not stream_url or archive_probe_cache.archive_item_key(stream_url) is None:
        return None, None, "not an archive.org item"
    # Verified derivative: hold must match the file that will be played (pin-aware).
    geometry = archive_derivative.program_geometry(stream_url)
    if geometry is None:
        geometry = archive_probe_cache.ensure_video_geometry(stream_url)
    if geometry is None:
        return None, None, "no archive geometry"
    # Mini 720p upscale: the program SPS is 1280x720, so the hold must be too.
    geometry = scale_720.program_geometry(geometry)
    path = ensure_exact_hold_path(*geometry)
    if path is None:
        return None, geometry, f"no exact hold for {geometry[0]}x{geometry[1]}"
    return path, geometry, "geometry match"


def on_air_media_url(channel_number: str, db: Any) -> Optional[str]:
    """URL of the channel's current playout item (continuous playout anchor)."""
    from streamtv.database.models import Channel, ChannelPlaybackPosition, MediaItem

    ch = (
        db.query(Channel)
        .filter(Channel.number == str(channel_number), Channel.enabled == True)  # noqa: E712
        .first()
    )
    if not ch:
        return None
    pos = (
        db.query(ChannelPlaybackPosition)
        .filter(ChannelPlaybackPosition.channel_id == ch.id)
        .first()
    )
    if not pos or not pos.last_item_media_id:
        return None
    media = db.query(MediaItem).filter(MediaItem.id == pos.last_item_media_id).first()
    return media.url if media is not None else None


def maybe_wrap_archive_wait_hold(
    response: Any,
    channel_number: str,
    db: Any,
) -> Any:
    """Hold any Archive channel until first real video (no re-hold).

    Non-faststart multi-GB Archive MP4s can take ~40s to open over HTTP; null
    keepalives make Plex abandon the tune before the first program TS. The hold
    must match the on-air item's exact geometry, otherwise the wrap is skipped.
    """
    try:
        url = on_air_media_url(channel_number, db)
    except Exception as exc:
        logger.warning(
            "video_hold: Archive wait-phase skip for channel %s — on-air lookup failed: %s",
            channel_number,
            exc,
        )
        return response
    from streamtv.utils import archive_probe_cache

    if not url or archive_probe_cache.archive_item_key(url) is None:
        return response
    path, geometry, reason = archive_hold_pick(url)
    if path is None or geometry is None:
        logger.info(
            "video_hold: Archive wait-phase skip for channel %s — %s",
            channel_number,
            reason,
        )
        return response
    label = f"{geometry[0]}x{geometry[1]}"
    logger.info(
        "video_hold: Archive wait-phase wrap for channel %s hold=%s path=%s (rehold=False)",
        channel_number,
        label,
        path,
    )
    return maybe_wrap_mpegts_hold(
        response,
        hold_path=path,
        rehold_on_silence=False,
        hold_label=label,
        min_splice_bytes=DEFAULT_ARCHIVE_MIN_SPLICE_BYTES,
        require_video_pusi=True,
        require_idr=True,
        grace_sec=DEFAULT_WAIT_GRACE_SEC,
    )


_PickResult = tuple[Optional[Path], Optional[tuple[int, int]], str]


async def _pick_within_budget(
    fn: Any, arg: str, *, budget_sec: float, kind: str, channel_number: str
) -> _PickResult:
    """Run a blocking hold pick in a thread; give up (keep running) after budget_sec.

    ffprobe over the network and a first-time hold encode can take 15 s. Doing
    that on the event loop stalls every request (Plex discover.json 408) and
    pushes the tune past Plex's 25 s limit (Can't Reach).
    """
    task = asyncio.ensure_future(asyncio.to_thread(fn, arg))
    task.add_done_callback(
        lambda t: t.cancelled() or t.exception()  # consume late failures
    )
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=budget_sec)
    except asyncio.TimeoutError:
        logger.info(
            "video_hold: %s wait-phase skip for channel %s — geometry pending (>%.1fs)",
            kind,
            channel_number,
            budget_sec,
        )
        return None, None, "geometry pending"
    except Exception as exc:
        logger.warning(
            "video_hold: %s wait-phase skip for channel %s — pick failed: %s",
            kind,
            channel_number,
            exc,
        )
        return None, None, f"pick failed: {exc}"


def _wrap_picked_hold(
    response: Any,
    kind: str,
    channel_number: str,
    pick: _PickResult,
    **wrap_kwargs: Any,
) -> Any:
    path, geometry, reason = pick
    if path is None or geometry is None or not path.is_file():
        logger.info(
            "video_hold: %s wait-phase skip for channel %s — %s",
            kind,
            channel_number,
            reason if path is None or geometry is None else f"hold asset missing: {path}",
        )
        return response
    label = f"{geometry[0]}x{geometry[1]}"
    logger.info(
        "video_hold: %s wait-phase wrap for channel %s hold=%s path=%s (rehold=False)",
        kind,
        channel_number,
        label,
        path,
    )
    return maybe_wrap_mpegts_hold(
        response,
        hold_path=path,
        rehold_on_silence=False,
        hold_label=label,
        require_idr=True,
        grace_sec=DEFAULT_WAIT_GRACE_SEC,
        channel_number=channel_number,
        hold_geometry=geometry,
        **wrap_kwargs,
    )


async def maybe_wrap_wait_hold_async(
    response: Any,
    channel_number: str,
    db: Any,
    *,
    budget_sec: float = HOLD_PICK_BUDGET_SEC,
) -> Any:
    """YouTube then Archive wait-phase wrap without blocking the event loop.

    DB lookups stay on the loop (the session is not thread-safe); only the
    geometry probe / hold generation runs in a worker thread.
    """
    if channel_needs_youtube_wait_hold(channel_number, db):
        try:
            media = on_air_media_item(channel_number, db)
        except Exception as exc:
            logger.warning(
                "video_hold: YouTube wait-phase skip for channel %s — on-air lookup failed: %s",
                channel_number,
                exc,
            )
            media = None
        if media is not None:
            pick = await _pick_within_budget(
                youtube_hold_pick_for_source,
                str(getattr(media, "source_id", "") or ""),
                budget_sec=budget_sec,
                kind="YouTube",
                channel_number=channel_number,
            )
            wrapped = _wrap_picked_hold(response, "YouTube", channel_number, pick)
            if wrapped is not response:
                return wrapped
    try:
        url = on_air_media_url(channel_number, db)
    except Exception as exc:
        logger.warning(
            "video_hold: Archive wait-phase skip for channel %s — on-air lookup failed: %s",
            channel_number,
            exc,
        )
        return response
    from streamtv.utils import archive_probe_cache

    if not url or archive_probe_cache.archive_item_key(url) is None:
        return response
    pick = await _pick_within_budget(
        archive_hold_pick,
        url,
        budget_sec=budget_sec,
        kind="Archive",
        channel_number=channel_number,
    )
    return _wrap_picked_hold(
        response,
        "Archive",
        channel_number,
        pick,
        min_splice_bytes=DEFAULT_ARCHIVE_MIN_SPLICE_BYTES,
        require_video_pusi=True,
    )


async def proxy_upstream_bytes(url: str, *, timeout: float = 0.0) -> AsyncIterator[bytes]:
    """Stream bytes from an upstream HTTP MPEG-TS URL."""
    import httpx

    timeout_cfg = httpx.Timeout(None if timeout <= 0 else timeout, connect=15.0)
    async with httpx.AsyncClient(timeout=timeout_cfg, follow_redirects=True) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes(chunk_size=DEFAULT_HOLD_CHUNK):
                if chunk:
                    yield chunk
