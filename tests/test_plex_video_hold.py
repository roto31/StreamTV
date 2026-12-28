"""Tests for Plex video hold mux."""

from __future__ import annotations

import asyncio

import pytest

# StreamTV null keepalive (same construction as mpegts_keepalive)
_MPEGTS_NULL = bytes([0x47, 0x1F, 0xFF, 0x10] + [0xFF] * 184)
_KEEPALIVE = (_MPEGTS_NULL * ((8192 // 188) + 1))[:8192]


@pytest.fixture(scope="module")
def hold_mod():
    from streamtv.tuners import video_hold

    return video_hold


def _fake_video_packet(pid: int = 0x0100, *, pusi: bool = False) -> bytes:
    pkt = bytearray(188)
    pkt[0] = 0x47
    pkt[1] = (pid >> 8) & 0x1F
    if pusi:
        pkt[1] |= 0x40
    pkt[2] = pid & 0xFF
    pkt[3] = 0x10  # payload only, cc=0
    pkt[4:] = b"\x00" * 184
    return bytes(pkt)


def test_keepalive_is_all_null(hold_mod) -> None:
    assert hold_mod.is_all_null_keepalive(_KEEPALIVE)
    assert hold_mod.is_all_null_keepalive(b"")
    assert not hold_mod.is_all_null_keepalive(_fake_video_packet())


def test_strip_null_keeps_video(hold_mod) -> None:
    video = _fake_video_packet()
    mixed = _MPEGTS_NULL + video + _MPEGTS_NULL
    out = hold_mod.strip_null_packets(mixed)
    assert out == video
    assert hold_mod.has_video_payload(mixed)


def test_hold_chunk_not_keepalive_size_only(hold_mod) -> None:
    """Hold file must be real MPEG-TS, not the 8192-byte null keepalive."""
    path = hold_mod.default_hold_path()
    if not path.is_file():
        pytest.skip("data/plex_hold.ts not generated")
    data = path.read_bytes()
    assert len(data) > 8192
    assert not hold_mod.is_all_null_keepalive(data[:8192])
    assert hold_mod.has_video_payload(data[:188 * 40])


@pytest.mark.asyncio
async def test_video_hold_emits_before_slow_upstream(hold_mod, tmp_path: Path) -> None:
    # Tiny synthetic hold: repeating video packets
    hold = tmp_path / "hold.ts"
    hold.write_bytes(_fake_video_packet() * 50)

    async def slow_upstream():
        await asyncio.sleep(0.35)
        yield _fake_video_packet(0x0200) * 10

    chunks: list[bytes] = []
    deadline = asyncio.get_event_loop().time() + 2.0
    async for chunk in hold_mod.video_hold_mux(
        slow_upstream(), hold_path=hold, silence_sec=2.0
    ):
        chunks.append(chunk)
        if asyncio.get_event_loop().time() > deadline:
            break
        if len(chunks) >= 5:
            break

    assert chunks, "expected hold chunks before upstream"
    # First chunk should arrive quickly (hold), not after 0.35s sleep alone
    assert hold_mod.has_video_payload(chunks[0])
    assert not hold_mod.is_all_null_keepalive(chunks[0])


@pytest.mark.asyncio
async def test_video_hold_skips_null_prefix(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    hold.write_bytes(_fake_video_packet() * 20)
    real = _fake_video_packet(0x0101) * 5

    async def upstream():
        yield _KEEPALIVE
        yield _KEEPALIVE
        yield real

    got_real = False
    async for chunk in hold_mod.video_hold_mux(
        upstream(), hold_path=hold, silence_sec=2.0
    ):
        cleaned = hold_mod.strip_null_packets(chunk)
        if cleaned and cleaned[:3] == real[:3]:
            got_real = True
            break
        if hold_mod.is_all_null_keepalive(chunk):
            pytest.fail("null keepalive must not be forwarded to client")
    assert got_real


@pytest.mark.asyncio
async def test_video_hold_no_rehold_after_splice(hold_mod, tmp_path: Path) -> None:
    """Wait-phase mode: after first real video, silence must not resume hold."""
    hold = tmp_path / "hold.ts"
    hold_pkt = _fake_video_packet(0x0100)
    hold.write_bytes(hold_pkt * 40)
    real = _fake_video_packet(0x0200) * 5

    async def upstream():
        yield _KEEPALIVE
        await asyncio.sleep(0.15)
        yield real
        await asyncio.sleep(0.5)  # silence longer than silence_sec if rehold were on
        yield real

    chunks: list[bytes] = []
    spliced = False
    # Hold is paced in small chunks, so the first real PID can arrive after the
    # old 8-chunk cutoff. Stop once the splice has been visible for a few chunks.
    async for chunk in hold_mod.video_hold_mux(
        upstream(),
        hold_path=hold,
        silence_sec=0.2,
        rehold_on_silence=False,
    ):
        chunks.append(chunk)
        cleaned = hold_mod.strip_null_packets(chunk)
        if cleaned and hold_mod.pid_of_packet(cleaned[:188]) == 0x0200:
            spliced = True
        if spliced and len(chunks) >= 12:
            break
        if len(chunks) >= 40:
            break

    assert chunks
    # After splice, further chunks must be real PID 0x0200 — not hold PID 0x0100
    spliced = False
    for chunk in chunks:
        cleaned = hold_mod.strip_null_packets(chunk)
        if not cleaned:
            continue
        pid = hold_mod.pid_of_packet(cleaned[:188])
        if pid == 0x0200:
            spliced = True
        elif spliced and pid == 0x0100:
            pytest.fail("rehold must not resume after wait-phase splice")
    assert spliced


@pytest.mark.asyncio
async def test_video_hold_trickle_keeps_emitting_hold(
    hold_mod, tmp_path: Path
) -> None:
    """Continuous sub-floor upstream must not stop hold output."""
    hold = tmp_path / "hold.ts"
    hold_pkt = _fake_video_packet(0x0100)
    hold.write_bytes(hold_pkt * 40)
    thin = _fake_video_packet(0x0200) * 2  # 376 bytes
    fat = _fake_video_packet(0x0200) * 400

    async def upstream():
        for _ in range(12):
            yield thin
            await asyncio.sleep(0.02)
        yield fat

    hold_before_splice = 0
    spliced = False

    async def _consume() -> None:
        nonlocal hold_before_splice, spliced
        async for chunk in hold_mod.video_hold_mux(
            upstream(),
            hold_path=hold,
            silence_sec=2.0,
            rehold_on_silence=False,
            min_splice_bytes=8_000,
        ):
            cleaned = hold_mod.strip_null_packets(chunk)
            if not cleaned:
                continue
            pid = hold_mod.pid_of_packet(cleaned[:188])
            if pid == 0x0100:
                hold_before_splice += 1
            if pid == 0x0200:
                spliced = True
                break

    await asyncio.wait_for(_consume(), timeout=3.0)

    # 12 trickle gaps of 20ms plus hold pacing should emit several hold chunks.
    # The starve bug stops hold after the first thin upstream piece.
    assert hold_before_splice >= 4, "hold must keep emitting during trickle"
    assert spliced, "must splice once floor is met"


@pytest.mark.asyncio
async def test_video_hold_min_splice_bytes_buffers_thin_burst(
    hold_mod, tmp_path: Path
) -> None:
    """Archive wait-phase: thin first burst must not splice until floor is met."""
    hold = tmp_path / "hold.ts"
    hold_pkt = _fake_video_packet(0x0100)
    hold.write_bytes(hold_pkt * 40)
    thin = _fake_video_packet(0x0200) * 2  # 376 bytes
    fat = _fake_video_packet(0x0200) * 400  # 75200 bytes

    async def upstream():
        yield thin
        await asyncio.sleep(0.25)  # hold should keep looping through this gap
        yield fat

    chunks: list[bytes] = []
    saw_hold_after_thin = False
    spliced = False
    async for chunk in hold_mod.video_hold_mux(
        upstream(),
        hold_path=hold,
        silence_sec=2.0,
        rehold_on_silence=False,
        min_splice_bytes=8_000,
    ):
        chunks.append(chunk)
        cleaned = hold_mod.strip_null_packets(chunk)
        if not cleaned:
            continue
        pid = hold_mod.pid_of_packet(cleaned[:188])
        if not spliced and pid == 0x0100:
            saw_hold_after_thin = True
        if pid == 0x0200:
            spliced = True
            break
        if len(chunks) > 80:
            break

    assert saw_hold_after_thin, "must keep emitting hold through thin burst"
    assert spliced, "must splice once buffered bytes meet the floor"


@pytest.mark.asyncio
async def test_hold_reassembles_8192_straddle(hold_mod, tmp_path: Path) -> None:
    """8192-byte reads split a TS packet; the splice must not drop it."""
    hold = tmp_path / "hold.ts"
    hold.write_bytes(_fake_video_packet(0x00FF) * 4)
    packet = _fake_video_packet(0x0200, pusi=True)
    raw = packet * 50  # 9400 bytes, not a multiple of 8192
    assert len(raw) > 8192

    async def upstream():
        yield raw[:8192]
        yield raw[8192:]

    out = b""
    async for chunk in hold_mod.video_hold_mux(
        upstream(),
        hold_path=hold,
        silence_sec=2.0,
        rehold_on_silence=False,
    ):
        out += chunk
    got = 0
    aligned = len(out) - (len(out) % 188)
    for i in range(0, aligned, 188):
        if out[i] != 0x47:
            continue
        if hold_mod.pid_of_packet(out[i : i + 188]) == 0x0200:
            got += 1
    assert got == 50


def test_discontinuity_skips_sdt_truncation(hold_mod) -> None:
    """Hold→program splice must not truncate SDT/PAT when stuffing discontinuity."""
    sdt = _fake_video_packet(0x0011)
    video = _fake_video_packet(0x0100, pusi=True)
    chunk = sdt + video
    out = hold_mod.discontinuity_flag_media_chunk(chunk)
    # SDT payload-only bytes preserved (no adaptation stuffed into SDT)
    assert out[:188] == sdt
    assert hold_mod.pid_of_packet(out[188:376]) == 0x0100
    assert out[188 + 3] & 0x30 == 0x30  # adaptation + payload on video
    assert out[188 + 5] & 0x80  # discontinuity_indicator


@pytest.mark.asyncio
async def test_archive_splice_waits_for_video_pusi(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    hold_pkt = _fake_video_packet(0x00FF)  # distinct hold PID
    hold.write_bytes(hold_pkt * 40)
    fat_no_pusi = _fake_video_packet(0x0100, pusi=False) * 400
    with_pusi = _fake_video_packet(0x0100, pusi=True) * 10

    async def upstream():
        yield fat_no_pusi
        await asyncio.sleep(0.2)
        yield with_pusi

    saw_hold = False
    saw_pusi_upstream = False
    n = 0
    async for chunk in hold_mod.video_hold_mux(
        upstream(),
        hold_path=hold,
        silence_sec=2.0,
        rehold_on_silence=False,
        min_splice_bytes=8_000,
        require_video_pusi=True,
    ):
        n += 1
        pid = hold_mod.pid_of_packet(chunk[:188]) if len(chunk) >= 188 else -1
        if pid == 0x00FF:
            saw_hold = True
        if hold_mod.pending_has_video_pusi([chunk]):
            saw_pusi_upstream = True
            break
        if n > 120:
            break
    assert saw_hold, "must keep hold while upstream lacks video PUSI"
    assert saw_pusi_upstream, "must splice once a video PUSI arrives"


def test_youtube_wait_hold_env_default_on(hold_mod, monkeypatch) -> None:
    monkeypatch.delenv("STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE", raising=False)
    assert hold_mod.youtube_wait_hold_env_enabled() is False
    monkeypatch.setenv("STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE", "1")
    assert hold_mod.youtube_wait_hold_env_enabled() is True


def _streaming_response():
    from starlette.responses import StreamingResponse

    async def body():
        yield _KEEPALIVE

    return StreamingResponse(body(), media_type="video/mp2t")


ARCHIVE_URL = "https://archive.org/download/tape-1/Tape%201.mp4"


@pytest.fixture
def archive_env(hold_mod, monkeypatch, tmp_path):
    """Isolate sidecars, write both hold assets, fix on-air URL, stub live probe."""
    from streamtv.utils import archive_probe_cache

    root = tmp_path / "probe_cache"
    monkeypatch.setattr(
        archive_probe_cache,
        "sidecar_path",
        lambda identifier, filename: root / identifier / f"{filename}.probe.json",
    )
    monkeypatch.setattr(
        archive_probe_cache,
        "probe_video_geometry_fields",
        lambda url, timeout=15.0: None,
    )
    hold_480 = tmp_path / "plex_hold_480.ts"
    hold_720 = tmp_path / "plex_hold.ts"
    for path in (hold_480, hold_720):
        path.write_bytes(_fake_video_packet() * 20)
    monkeypatch.setenv("STREAMTV_PLEX_HOLD_ARCHIVE_TS", str(hold_480))
    monkeypatch.setenv("STREAMTV_PLEX_HOLD_TS", str(hold_720))
    monkeypatch.setenv("STREAMTV_PLEX_HOLD_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(hold_mod, "on_air_media_url", lambda channel, db: ARCHIVE_URL)
    monkeypatch.setattr(hold_mod, "generate_exact_hold", lambda path, width, height: False)
    return {"cache": archive_probe_cache, "hold_480": hold_480, "hold_720": hold_720}


def _save_sidecar(cache, width=None, height=None) -> None:
    info = {"video_codec": "h264", "audio_codec": "aac", "can_copy_video": True}
    if width is not None:
        info.update(width=width, height=height)
    assert cache.save(ARCHIVE_URL, info)


def _wrapped_hold_path(hold_mod, monkeypatch, channel: str = "1984.2"):
    """Return the hold_path the Archive wrap passed to maybe_wrap_mpegts_hold, or None."""
    seen: dict = {}

    def fake_wrap(response, **kwargs):
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(hold_mod, "maybe_wrap_mpegts_hold", fake_wrap)
    resp = _streaming_response()
    out = hold_mod.maybe_wrap_archive_wait_hold(resp, channel, db=None)
    return None if out is resp else seen["hold_path"]


def test_archive_wait_hold_480_item_uses_480_hold(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    assert _wrapped_hold_path(hold_mod, monkeypatch) == archive_env["hold_480"]


def test_archive_wait_hold_720_item_uses_720_hold(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"], 1280, 720)
    assert _wrapped_hold_path(hold_mod, monkeypatch) == archive_env["hold_720"]


def test_archive_wait_hold_other_geometry_skips(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"], 1280, 714)
    assert _wrapped_hold_path(hold_mod, monkeypatch) is None
    assert _wrapped_hold_path(hold_mod, monkeypatch) != archive_env["hold_720"]


def test_archive_wait_hold_near_480_does_not_use_480_hold(
    hold_mod, archive_env, monkeypatch
) -> None:
    _save_sidecar(archive_env["cache"], 650, 360)
    assert _wrapped_hold_path(hold_mod, monkeypatch) is None
    assert _wrapped_hold_path(hold_mod, monkeypatch) != archive_env["hold_480"]


def test_generate_exact_hold_rejects_odd_yuv420p_size(hold_mod, tmp_path) -> None:
    path = tmp_path / "plex_hold_1281x714.ts"
    assert hold_mod.generate_exact_hold(path, 1281, 714) is False
    assert not path.exists()


def test_archive_wait_hold_generates_exact_nonstandard_hold(
    hold_mod, archive_env, monkeypatch, tmp_path
) -> None:
    def fake_generate(path, width, height) -> bool:
        assert (width, height) == (1280, 714)
        path.write_bytes(_fake_video_packet() * 20)
        return True

    monkeypatch.setattr(hold_mod, "generate_exact_hold", fake_generate)
    _save_sidecar(archive_env["cache"], 1280, 714)
    expected = tmp_path / "plex_hold_1280x714.ts"
    picked = _wrapped_hold_path(hold_mod, monkeypatch)
    assert picked == expected
    assert picked != archive_env["hold_720"]
    assert picked != archive_env["hold_480"]


def test_archive_wait_hold_exact_extra_geometry_wraps(
    hold_mod, archive_env, monkeypatch, tmp_path
) -> None:
    hold_extra = tmp_path / "plex_hold_1280x714.ts"
    hold_extra.write_bytes(_fake_video_packet() * 20)
    _save_sidecar(archive_env["cache"], 1280, 714)
    assert _wrapped_hold_path(hold_mod, monkeypatch) == hold_extra


def test_mixed_channel_youtube_skip_falls_through_to_archive_wrap(
    hold_mod, archive_env, monkeypatch
) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    monkeypatch.setattr(hold_mod, "channel_needs_youtube_wait_hold", lambda channel, db: True)
    monkeypatch.setattr(
        hold_mod,
        "youtube_hold_pick",
        lambda channel, db: (None, None, "no cached YouTube geometry"),
    )
    resp = _streaming_response()
    youtube = hold_mod.maybe_wrap_youtube_wait_hold(resp, "1984.2", db=None)
    assert youtube is resp
    archive = hold_mod.maybe_wrap_archive_wait_hold(youtube, "1984.2", db=None)
    assert archive is not resp


def test_archive_wait_hold_missing_geometry_skips(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"])
    assert _wrapped_hold_path(hold_mod, monkeypatch) is None


def test_archive_wait_hold_no_sidecar_skips(hold_mod, archive_env, monkeypatch) -> None:
    assert _wrapped_hold_path(hold_mod, monkeypatch) is None


def test_archive_wait_hold_probes_missing_sidecar_geometry(
    hold_mod, archive_env, monkeypatch
) -> None:
    _save_sidecar(archive_env["cache"])
    monkeypatch.setattr(
        archive_env["cache"],
        "probe_video_geometry_fields",
        lambda url, timeout=15.0: {
            "video_codec": "h264",
            "width": 640,
            "height": 480,
        },
    )
    assert _wrapped_hold_path(hold_mod, monkeypatch, channel="1980") == archive_env["hold_480"]
    assert archive_env["cache"].video_geometry(archive_env["cache"].load(ARCHIVE_URL)) == (
        640,
        480,
    )


def test_archive_wait_hold_missing_hold_file_skips(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    archive_env["hold_480"].unlink()
    assert _wrapped_hold_path(hold_mod, monkeypatch) is None


def test_archive_wait_hold_wraps_any_archive_channel(
    hold_mod, archive_env, monkeypatch
) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    assert _wrapped_hold_path(hold_mod, monkeypatch, channel="1980") == archive_env["hold_480"]


def test_archive_wait_hold_empty_env_still_wraps(hold_mod, archive_env, monkeypatch) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    monkeypatch.delenv("STREAMTV_PLEX_VIDEO_HOLD_ARCHIVE_CHANNELS", raising=False)
    assert _wrapped_hold_path(hold_mod, monkeypatch) == archive_env["hold_480"]


def test_archive_wait_hold_real_wrap_returns_new_response(hold_mod, archive_env) -> None:
    _save_sidecar(archive_env["cache"], 640, 480)
    resp = _streaming_response()
    assert hold_mod.maybe_wrap_archive_wait_hold(resp, "1984.2", db=None) is not resp


def test_youtube_wait_hold_uses_default_720_hold(hold_mod, archive_env, monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(hold_mod, "channel_needs_youtube_wait_hold", lambda channel, db: True)
    monkeypatch.setattr(
        hold_mod,
        "youtube_hold_pick",
        lambda channel, db: (archive_env["hold_720"], (1280, 720), "geometry match"),
    )
    monkeypatch.setattr(
        hold_mod, "maybe_wrap_mpegts_hold", lambda response, **kw: seen.update(kw) or object()
    )
    hold_mod.maybe_wrap_youtube_wait_hold(_streaming_response(), "1985", db=None)
    assert seen.get("hold_path") == archive_env["hold_720"]
    assert hold_mod.default_hold_path() == archive_env["hold_720"]


def test_youtube_wait_hold_skips_unknown_geometry(hold_mod, archive_env, monkeypatch) -> None:
    monkeypatch.setattr(hold_mod, "channel_needs_youtube_wait_hold", lambda channel, db: True)
    monkeypatch.setattr(
        hold_mod,
        "youtube_hold_pick",
        lambda channel, db: (None, None, "no cached YouTube geometry"),
    )
    resp = _streaming_response()
    assert hold_mod.maybe_wrap_youtube_wait_hold(resp, "1985", db=None) is resp


def test_youtube_wait_hold_480_uses_480_hold(hold_mod, archive_env, monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(hold_mod, "channel_needs_youtube_wait_hold", lambda channel, db: True)
    monkeypatch.setattr(
        hold_mod,
        "youtube_hold_pick",
        lambda channel, db: (archive_env["hold_480"], (640, 480), "geometry match"),
    )
    monkeypatch.setattr(
        hold_mod, "maybe_wrap_mpegts_hold", lambda response, **kw: seen.update(kw) or object()
    )
    hold_mod.maybe_wrap_youtube_wait_hold(_streaming_response(), "1985", db=None)
    assert seen.get("hold_path") == archive_env["hold_480"]


def test_hold_chunk_pace(hold_mod) -> None:
    pace = hold_mod.hold_chunk_pace_sec(8192)
    assert 0.02 <= pace <= 0.2

def _video_cc_and_pcr(chunk: bytes, pid: int = 0x0100) -> tuple[list[int], list[int]]:
    ccs: list[int] = []
    pcrs: list[int] = []
    for i in range(0, len(chunk) - 187, 188):
        pkt = chunk[i : i + 188]
        if hold_pid(pkt) != pid:
            continue
        afc = (pkt[3] >> 4) & 0x03
        if afc in (1, 3):
            ccs.append(pkt[3] & 0x0F)
        if afc in (2, 3) and pkt[4] >= 7 and (pkt[5] & 0x10):
            b = pkt[6:12]
            pcrs.append(
                (b[0] << 25) | (b[1] << 17) | (b[2] << 9) | (b[3] << 1) | (b[4] >> 7)
            )
    return ccs, pcrs


def hold_pid(pkt: bytes) -> int:
    return ((pkt[1] & 0x1F) << 8) | pkt[2]


@pytest.mark.asyncio

def _video_pts(data: bytes) -> list[int]:
    out: list[int] = []
    for i in range(0, len(data) - 187, 188):
        pkt = data[i : i + 188]
        stamps = None
        # Reuse module helper when available via packet parse in test module.
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        if pid != 0x0100 or not (pkt[1] & 0x40):
            continue
        afc = (pkt[3] >> 4) & 0x03
        if afc not in (1, 3):
            continue
        off = 4 if afc == 1 else 5 + pkt[4]
        if off + 14 > 188 or pkt[off : off + 3] != b"\x00\x00\x01":
            continue
        flags = (pkt[off + 7] >> 6) & 0x03
        if flags not in (2, 3):
            continue
        b0, b1, b2, b3, b4 = pkt[off + 9 : off + 14]
        pts = (
            ((b0 >> 1) & 0x07) << 30
            | (b1 << 22)
            | ((b2 >> 1) & 0x7F) << 15
            | (b3 << 7)
            | ((b4 >> 1) & 0x7F)
        )
        out.append(pts)
    return out


async def test_iter_hold_file_loop_keeps_cc_and_pcr_continuous(
    hold_mod, tmp_path: Path
) -> None:
    """A raw hold-file replay jumps CC/PCR backward and freezes Apple TV."""
    src = hold_mod.default_archive_hold_480_path()
    if not src.is_file():
        pytest.skip("data/plex_hold_480.ts not generated")
    hold = tmp_path / "hold.ts"
    hold.write_bytes(src.read_bytes())
    data = hold.read_bytes()
    usable = len(data) - (len(data) % 188)
    loops_needed = 2
    collected = bytearray()
    async for chunk in hold_mod.iter_hold_file(hold, chunk_size=usable):
        collected.extend(chunk)
        if len(collected) >= usable * loops_needed:
            break
    first = bytes(collected[:usable])
    second = bytes(collected[usable : usable * 2])
    cc1, pcr1 = _video_cc_and_pcr(first)
    cc2, pcr2 = _video_cc_and_pcr(second)
    assert cc1 and cc2, "hold must carry video continuity counters"
    assert cc2[0] == ((cc1[-1] + 1) & 0x0F)
    assert pcr1 and pcr2, "hold must carry PCR"
    assert pcr2[0] > pcr1[-1]
    pts1 = _video_pts(first)
    pts2 = _video_pts(second)
    assert pts1 and pts2, "hold must carry video PTS"
    assert pts2[0] > pts1[-1]


# --- splice rebase / IDR gate / grace / non-blocking pick -------------------

_SPS = b"\x00\x00\x00\x01\x67\x64\x00\x28"
_PPS = b"\x00\x00\x00\x01\x68\xee\x3c\x80"
_IDR = b"\x00\x00\x00\x01\x65\x88\x84\x00"
_PFRAME = b"\x00\x00\x00\x01\x41\x9a\x24\x6c"
_VIDEO_PID = 0x0100


def _ts_pes_packet(
    hold_mod, pid: int, *, pts: int, cc: int, payload: bytes = b"", pcr: int | None = None
) -> bytes:
    """One TS packet starting a video PES with a PTS (and optional PCR)."""
    pkt = bytearray(b"\xff" * 188)
    pkt[0] = 0x47
    pkt[1] = 0x40 | ((pid >> 8) & 0x1F)
    pkt[2] = pid & 0xFF
    if pcr is None:
        pkt[3] = 0x10 | (cc & 0x0F)
        off = 4
    else:
        pkt[3] = 0x30 | (cc & 0x0F)
        pkt[4] = 7
        pkt[5] = 0x10
        pkt[6:12] = b"\x00\x00\x00\x00\x00\x00"
        pkt[10] = 0x7E
        hold_mod._write_pcr_base(pkt, pcr)
        off = 12
    pes = bytearray(b"\x00\x00\x01\xe0\x00\x00\x80\x80\x05") + bytearray(5)
    hold_mod._write_pts(pes, 9, pts, 0x02)
    body = bytes(pes) + payload
    pkt[off : off + len(body)] = body
    return bytes(pkt[:188])


def _video_packets(hold_mod, data: bytes, pid: int = _VIDEO_PID) -> list[bytes]:
    return [
        data[i : i + 188]
        for i in range(0, len(data) - 187, 188)
        if hold_mod.pid_of_packet(data[i : i + 188]) == pid
    ]


def _make_hold(hold_mod, path: Path, pid: int = _VIDEO_PID, count: int = 40) -> None:
    base = 126_000
    path.write_bytes(
        b"".join(
            _ts_pes_packet(
                hold_mod, pid, pts=base + n * 3000, cc=n, pcr=base - 9000 + n * 3000
            )
            for n in range(count)
        )
    )


def _idr_access_unit(hold_mod, *, pts: int, cc: int, pcr: int | None = None) -> bytes:
    return _ts_pes_packet(
        hold_mod, _VIDEO_PID, pts=pts, cc=cc, payload=_SPS + _PPS + _IDR, pcr=pcr
    )


@pytest.mark.asyncio
async def test_splice_rebases_upstream_onto_hold_timeline(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    _make_hold(hold_mod, hold)
    # Upstream is a fresh encode: timestamps near 0, unrelated continuity counters.
    up = [_idr_access_unit(hold_mod, pts=0, cc=7, pcr=0)] + [
        _ts_pes_packet(hold_mod, _VIDEO_PID, pts=n * 3000, cc=7 + n, payload=_PFRAME, pcr=n * 3000)
        for n in range(1, 12)
    ]

    async def upstream():
        await asyncio.sleep(0.7)
        yield b"".join(up)

    out = b""
    async for chunk in hold_mod.video_hold_mux(
        upstream(), hold_path=hold, silence_sec=2.0, rehold_on_silence=False,
        require_idr=True,
    ):
        out += chunk
    pkts = _video_packets(hold_mod, out)
    assert len(pkts) > len(up), "hold must be emitted before the splice"
    ccs = [p[3] & 0x0F for p in pkts]
    assert all(b == (a + 1) & 0x0F for a, b in zip(ccs, ccs[1:])), ccs
    pcrs = [hold_mod._read_pcr_base(p) for p in pkts]
    pts = [hold_mod._pes_timestamps(p)[0] for p in pkts]
    assert all(b > a for a, b in zip(pcrs, pcrs[1:])), "PCR must not step back"
    assert all(b > a for a, b in zip(pts, pts[1:])), "PTS must not step back"


@pytest.mark.asyncio
async def test_idr_gate_trims_mid_gop_and_keeps_hold(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    hold.write_bytes(_fake_video_packet(0x00FF) * 40)
    mid_gop = b"".join(
        _ts_pes_packet(hold_mod, _VIDEO_PID, pts=n * 3000, cc=n, payload=_PFRAME)
        for n in range(400)
    )
    idr = _idr_access_unit(hold_mod, pts=2_000_000, cc=400)

    async def upstream():
        yield mid_gop
        await asyncio.sleep(0.3)
        yield idr

    out = b""
    async for chunk in hold_mod.video_hold_mux(
        upstream(), hold_path=hold, silence_sec=2.0, rehold_on_silence=False,
        require_idr=True,
    ):
        out += chunk
    assert _video_packets(hold_mod, out, 0x00FF), "hold must cover the mid-GOP wait"
    program = _video_packets(hold_mod, out)
    assert len(program) == 1 and b"\x00\x00\x00\x01\x65" in program[0]
    assert b"\x00\x00\x00\x01\x41" not in out


@pytest.mark.asyncio
async def test_fast_upstream_within_grace_emits_no_hold(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    hold.write_bytes(_fake_video_packet(0x00FF) * 40)
    au = _idr_access_unit(hold_mod, pts=0, cc=0)

    async def upstream():
        yield au

    out = b""
    async for chunk in hold_mod.video_hold_mux(
        upstream(), hold_path=hold, silence_sec=2.0, rehold_on_silence=False,
        require_idr=True, grace_sec=1.0,
    ):
        out += chunk
    assert not _video_packets(hold_mod, out, 0x00FF)
    assert out == au


def test_hold_pace_uses_loop_bitrate(hold_mod, tmp_path: Path) -> None:
    hold = tmp_path / "hold.ts"
    _make_hold(hold_mod, hold)
    data = hold.read_bytes()
    bps = hold_mod.hold_loop_bitrate_bps(data)
    # 40 packets over (39 * 3000 + gap) ticks of 90 kHz.
    assert bps == pytest.approx(len(data) * 8 * 90_000 / (39 * 3000 + 3000))
    chunk = hold_mod.HOLD_MUX_CHUNK_BYTES
    assert hold_mod.hold_chunk_pace_sec(chunk, bps) == pytest.approx(chunk * 8 / bps)


@pytest.mark.asyncio
async def test_wait_hold_pick_does_not_block_event_loop(
    hold_mod, archive_env, monkeypatch
) -> None:
    import time

    def slow_pick(url):
        time.sleep(0.6)
        return archive_env["hold_480"], (640, 480), "geometry match"

    monkeypatch.setattr(hold_mod, "archive_hold_pick", slow_pick)
    monkeypatch.setattr(hold_mod, "channel_needs_youtube_wait_hold", lambda c, d: False)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    task = asyncio.create_task(ticker())
    resp = _streaming_response()
    started = time.monotonic()
    out = await hold_mod.maybe_wrap_wait_hold_async(resp, "1984.2", None, budget_sec=0.2)
    elapsed = time.monotonic() - started
    task.cancel()
    assert out is resp, "slow geometry must skip the hold, not wait for it"
    assert elapsed < 0.45
    assert ticks >= 5, "event loop was blocked during the pick"


# --- error slate on repeated resolve failure ----------------------------------

_SLATE_MARK = b"SLATE-ASSET"


def _make_slate(hold_mod, path: Path, pid: int = _VIDEO_PID, count: int = 40) -> None:
    base = 126_000
    path.write_bytes(
        b"".join(
            _ts_pes_packet(
                hold_mod,
                pid,
                pts=base + n * 3000,
                cc=n,
                pcr=base - 9000 + n * 3000,
                payload=_SLATE_MARK,
            )
            for n in range(count)
        )
    )


async def _collect_loops(hold_mod, hold: Path, loops: int, **kwargs) -> list[bytes]:
    usable = hold.stat().st_size - (hold.stat().st_size % 188)
    out: list[bytes] = []
    async for chunk in hold_mod.iter_hold_file(hold, chunk_size=usable, **kwargs):
        out.append(chunk)
        if len(out) >= loops:
            break
    return out


async def test_iter_hold_file_swaps_to_slate_on_the_same_timeline(
    hold_mod, tmp_path: Path
) -> None:
    hold, slate = tmp_path / "hold.ts", tmp_path / "slate.ts"
    _make_hold(hold_mod, hold)
    _make_slate(hold_mod, slate)
    flags = iter([False, True, True, False])
    loops = await _collect_loops(
        hold_mod, hold, 4, slate_path=slate, slate_active=lambda: next(flags)
    )
    has_mark = [_SLATE_MARK in loop for loop in loops]
    assert has_mark == [False, True, True, False]
    cc, pcr = [], []
    for loop in loops:
        c, p = _video_cc_and_pcr(loop)
        cc.extend(c)
        pcr.extend(p)
    assert all(b == (a + 1) & 0x0F for a, b in zip(cc, cc[1:])), "CC must stay continuous"
    assert all(b > a for a, b in zip(pcr, pcr[1:])), "PCR must keep increasing"


async def test_iter_hold_file_ignores_slate_with_different_timeline(
    hold_mod, tmp_path: Path
) -> None:
    hold, slate = tmp_path / "hold.ts", tmp_path / "slate.ts"
    _make_hold(hold_mod, hold)
    _make_slate(hold_mod, slate, count=20)
    loops = await _collect_loops(
        hold_mod, hold, 3, slate_path=slate, slate_active=lambda: True
    )
    assert not any(_SLATE_MARK in loop for loop in loops)


async def test_iter_hold_file_reports_asset_bitrate(hold_mod, tmp_path: Path) -> None:
    hold, slate = tmp_path / "hold.ts", tmp_path / "slate.ts"
    _make_hold(hold_mod, hold)
    _make_slate(hold_mod, slate)
    rate: dict[str, float] = {}
    await _collect_loops(
        hold_mod, hold, 1, slate_path=slate, slate_active=lambda: True, rate_state=rate
    )
    assert rate["bps"] == hold_mod.hold_loop_bitrate_bps(slate.read_bytes())


def test_slate_needs_two_consecutive_failures(hold_mod) -> None:
    from streamtv.utils import resolve_failure as rf

    rf.clear_resolve_failure("slate-test")
    assert not rf.has_recent_resolve_failure("slate-test")
    rf.note_resolve_failure("slate-test", "x")
    assert not rf.has_recent_resolve_failure("slate-test")
    rf.note_resolve_failure("slate-test", "x")
    assert rf.has_recent_resolve_failure("slate-test")
    rf.clear_resolve_failure("slate-test")
    assert not rf.has_recent_resolve_failure("slate-test")


def test_slate_hooks_follow_failure_state_and_env(hold_mod, monkeypatch, tmp_path) -> None:
    from streamtv.utils import resolve_failure as rf

    monkeypatch.setenv("STREAMTV_PLEX_HOLD_DATA_DIR", str(tmp_path))
    hooks = hold_mod.slate_hooks("slate-hook", (1280, 720))
    assert hooks["slate_path"] == tmp_path / "plex_slate_1280x720.ts"
    hooks["slate_path"].write_bytes(b"x")
    rf.clear_resolve_failure("slate-hook")
    assert not hooks["slate_active"]()
    rf.note_resolve_failure("slate-hook")
    rf.note_resolve_failure("slate-hook")
    assert hooks["slate_active"]()
    rf.clear_resolve_failure("slate-hook")
    monkeypatch.setenv("STREAMTV_PLEX_ERROR_SLATE", "0")
    assert hold_mod.slate_hooks("slate-hook", (1280, 720)) == {}


def test_generate_exact_slate_matches_hold_timeline(hold_mod, monkeypatch, tmp_path) -> None:
    import shutil
    from pathlib import Path

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    png = Path(__file__).resolve().parents[1] / "data" / "plex_slate.png"
    if not png.is_file():
        pytest.skip("data/plex_slate.png missing")
    monkeypatch.setenv("STREAMTV_PLEX_HOLD_DATA_DIR", str(png.parent))
    hold, slate = tmp_path / "hold.ts", tmp_path / "slate.ts"
    assert hold_mod.generate_exact_hold(hold, 640, 480)
    assert hold_mod.generate_exact_slate(slate, 640, 480)
    assert hold_mod.load_compatible_slate(hold.read_bytes(), slate) is not None
    if shutil.which("ffprobe"):
        import subprocess

        def _range(path: Path) -> str:
            return subprocess.check_output(
                [
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=color_range,color_space", "-of", "csv=p=0",
                    str(path),
                ],
                text=True,
            ).strip()

        # Same SPS colour signalling as the hold (no VUI change at the swap).
        assert _range(hold) == _range(slate)


async def test_wrapped_response_shows_slate_after_repeated_failures(
    hold_mod, monkeypatch, tmp_path: Path
) -> None:
    from streamtv.utils import resolve_failure as rf

    monkeypatch.setenv("STREAMTV_PLEX_HOLD_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STREAMTV_PLEX_VIDEO_HOLD", "1")
    hold = tmp_path / "hold.ts"
    _make_hold(hold_mod, hold)
    _make_slate(hold_mod, hold_mod.canonical_slate_path(640, 480))
    channel = "slate-wrap"
    rf.clear_resolve_failure(channel)

    async def _silent_upstream():
        await asyncio.sleep(60)
        yield b""

    from starlette.responses import StreamingResponse

    wrapped = hold_mod.maybe_wrap_mpegts_hold(
        StreamingResponse(_silent_upstream(), media_type="video/mp2t"),
        hold_path=hold,
        channel_number=channel,
        hold_geometry=(640, 480),
        rehold_on_silence=False,
    )
    seen_slate = False
    seen_hold_first = False
    try:
        async with asyncio.timeout(15):
            async for chunk in wrapped.body_iterator:
                if _SLATE_MARK in chunk:
                    seen_slate = True
                    break
                seen_hold_first = True
                rf.note_resolve_failure(channel, "boom")
                rf.note_resolve_failure(channel, "boom")
    finally:
        rf.clear_resolve_failure(channel)
    assert seen_hold_first and seen_slate


def _cc_payload_packet(pid: int, cc: int, *, pusi: bool = False) -> bytes:
    pkt = bytearray(188)
    pkt[0] = 0x47
    pkt[1] = ((pid >> 8) & 0x1F) | (0x40 if pusi else 0)
    pkt[2] = pid & 0xFF
    pkt[3] = 0x10 | (cc & 0x0F)
    return bytes(pkt)


def _cc_adapt_only_packet(pid: int, cc: int) -> bytes:
    pkt = bytearray(188)
    pkt[0] = 0x47
    pkt[1] = (pid >> 8) & 0x1F
    pkt[2] = pid & 0xFF
    pkt[3] = 0x20 | (cc & 0x0F)
    pkt[4] = 183
    pkt[5:] = b"\xff" * 183
    return bytes(pkt)


def test_restamp_keeps_adaptation_only_cc(hold_mod) -> None:
    """Adaptation-only packets must repeat the last payload continuity counter."""
    pid = 0x0100
    packets = [
        _cc_payload_packet(pid, 5, pusi=True),
        _cc_adapt_only_packet(pid, 5),
        _cc_payload_packet(pid, 6),
        _cc_adapt_only_packet(pid, 6),
        _cc_payload_packet(pid, 7),
    ]
    out = hold_mod.restamp_upstream(packets, cc_state={}, ts_offset=0)
    stamped = [out[i : i + 188] for i in range(0, len(out), 188)]
    assert [(pkt[3] >> 4) & 0x03 for pkt in stamped] == [1, 2, 1, 2, 1]
    assert [pkt[3] & 0x0F for pkt in stamped] == [5, 5, 6, 6, 7]

    continued = hold_mod.restamp_upstream(
        packets, cc_state={pid: 9}, ts_offset=90000
    )
    cont = [continued[i : i + 188] for i in range(0, len(continued), 188)]
    assert [pkt[3] & 0x0F for pkt in cont] == [9, 9, 10, 10, 11]
