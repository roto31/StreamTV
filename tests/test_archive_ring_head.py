"""Archive ring head: moov-aware cap, local head + origin continuation, handoff wait."""

from __future__ import annotations

import asyncio
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import AsyncIterator

import pytest

from streamtv.api import cache_files
from streamtv.cache import playback_mode
from streamtv.cache.archive_org_http_downloader import ArchiveOrgHttpDownloader
from streamtv.cache.download_queue import DownloadQueue
from streamtv.database.models import StreamSource
from streamtv.streaming import channel_manager
from streamtv.streaming.channel_manager import ChannelStream
from streamtv.utils.mp4_layout import NOT_MP4, Mp4HeadLayout, scan_mp4_head

_BASE_CAP = 1000


def _box(kind: bytes, payload_len: int) -> bytes:
    return struct.pack(">I4s", 8 + payload_len, kind) + b"\0" * payload_len


def _faststart(moov_payload: int = 200, mdat_payload: int = 5000) -> bytes:
    return _box(b"ftyp", 16) + _box(b"moov", moov_payload) + _box(b"mdat", mdat_payload)


def _tail_moov() -> bytes:
    return _box(b"ftyp", 16) + _box(b"mdat", 5000) + _box(b"moov", 200)


def test_scan_mp4_head_classifies_layouts() -> None:
    fast = _faststart(moov_payload=200)
    assert scan_mp4_head(fast) == Mp4HeadLayout(faststart=True, moov_end=24 + 208)
    assert scan_mp4_head(_tail_moov()) == Mp4HeadLayout(faststart=False)
    assert scan_mp4_head(b"\x30\x26\xb2\x75" + b"\0" * 60) == NOT_MP4
    assert scan_mp4_head(_box(b"ftyp", 16)) is None
    large = struct.pack(">I4sQ", 1, b"moov", 16 + 40) + b"\0" * 40
    assert scan_mp4_head(_box(b"ftyp", 16) + large) == Mp4HeadLayout(
        faststart=True, moov_end=24 + 56
    )


def test_archive_ring_cap_covers_moov_plus_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(playback_mode, "ring_buffer_max_bytes", lambda: _BASE_CAP)
    assert playback_mode.archive_ring_cap_bytes(0) == _BASE_CAP
    assert playback_mode.archive_ring_cap_bytes(100) == 100 + _BASE_CAP
    huge = playback_mode.ARCHIVE_RING_HARD_CAP_BYTES * 2
    assert (
        playback_mode.archive_ring_cap_bytes(huge)
        == playback_mode.ARCHIVE_RING_HARD_CAP_BYTES
    )


class _FakeResponse:
    def __init__(self, body: bytes, status_code: int = 200, chunk: int = 64) -> None:
        self._body = body
        self.status_code = status_code
        self._chunk = chunk

    async def aiter_bytes(self, chunk_size: int = 0) -> AsyncIterator[bytes]:
        for i in range(0, len(self._body), self._chunk):
            yield self._body[i : i + self._chunk]

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


async def test_write_ring_stream_extends_cap_past_front_moov(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(playback_mode, "ring_buffer_max_bytes", lambda: 100)
    body = _faststart(moov_payload=400, mdat_payload=5000)
    moov_end = 24 + 408
    part = tmp_path / "item.mp4.part"

    cap = await ArchiveOrgHttpDownloader._write_ring_stream(
        _FakeResponse(body), part, 0, 100
    )

    assert cap == moov_end + 100
    assert cap <= part.stat().st_size < cap + 64


async def test_ring_resume_416_keeps_complete_short_file(tmp_path: Path) -> None:
    class _Stream:
        async def __aenter__(self) -> _FakeResponse:
            return _FakeResponse(b"", status_code=416)

        async def __aexit__(self, *exc: object) -> None:
            return None

    class _Client:
        def stream(self, *_a: object, **_k: object) -> _Stream:
            return _Stream()

        async def aclose(self) -> None:
            return None

    async def _client() -> _Client:
        return _Client()

    async def _url(_ident: str, _name: str) -> str:
        return "https://ia.example/item/short.mp4"

    adapter = SimpleNamespace(_ensure_authenticated=_client, get_stream_url=_url)
    downloader = object.__new__(ArchiveOrgHttpDownloader)
    downloader.cache_dir = tmp_path
    downloader._adapter = adapter
    part = tmp_path / "item" / "short.mp4.part"
    part.parent.mkdir()
    part.write_bytes(_box(b"ftyp", 16) + b"x" * 200)

    result = await downloader._download_ring_buffer_once(
        "item", "mp4", Path("item/short.mp4"), filename="short.mp4", max_bytes=10_000
    )

    assert result == part
    assert part.exists()


def _queue() -> DownloadQueue:
    q = object.__new__(DownloadQueue)
    q._in_flight = set()
    q._ring_pending = set()
    q._ring_heads = {}
    q._ring_unplayable = set()
    return q


def test_record_ring_head_only_for_locally_playable(tmp_path: Path) -> None:
    q = _queue()
    media = SimpleNamespace(
        url="https://archive.org/download/x/y.mp4",
        source=StreamSource.ARCHIVE_ORG,
    )

    fast = tmp_path / "fast.mp4.part"
    fast.write_bytes(_faststart(moov_payload=200, mdat_payload=400))
    q._record_ring_head("fast", media, fast)
    head = q.ring_head("fast")
    assert head is not None and head.size == fast.stat().st_size
    assert q.ring_head_for_path(fast.resolve()) == head

    tail = tmp_path / "tail.mp4.part"
    tail.write_bytes(_tail_moov())
    q._record_ring_head("tail", media, tail)
    assert q.ring_head("tail") is None
    assert q.ring_warm_settled("tail") is True

    cut = tmp_path / "cut.mp4.part"
    cut.write_bytes(_faststart(moov_payload=5000)[:1000])
    q._record_ring_head("cut", media, cut)
    assert q.ring_head("cut") is None

    fast.unlink()
    assert q.ring_head("fast") is None
    assert q.ring_warm_settled("fast") is False


async def _collect(gen: AsyncIterator[bytes]) -> bytes:
    return b"".join([chunk async for chunk in gen])


async def test_stream_head_then_origin_continues_at_head_offset(tmp_path: Path) -> None:
    full = bytes(range(256)) * 40
    head_size = 3000
    part = tmp_path / "h.mp4.part"
    part.write_bytes(full[:head_size] + b"TRAILING-GROWTH")
    offsets: list[int] = []

    async def _origin(offset: int) -> AsyncIterator[bytes]:
        offsets.append(offset)
        yield full[offset:]

    out = await _collect(cache_files._stream_head_then_origin(part, head_size, _origin))

    assert out == full
    assert offsets == [head_size]


async def test_stream_head_then_origin_resumes_after_cdn_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_files, "_ORIGIN_RESUME_BACKOFF_SEC", 0.0)
    full = bytes(range(256)) * 40
    head_size = 3000
    part = tmp_path / "h.mp4.part"
    part.write_bytes(full[:head_size])
    offsets: list[int] = []

    async def _origin(offset: int) -> AsyncIterator[bytes]:
        offsets.append(offset)
        if len(offsets) == 1:
            yield full[offset : offset + 500]
            raise RuntimeError("peer closed connection")
        yield full[offset:]

    out = await _collect(cache_files._stream_head_then_origin(part, head_size, _origin))

    assert out == full
    assert offsets == [head_size, head_size + 500]


async def test_stream_head_then_origin_ends_after_repeated_cdn_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_files, "_ORIGIN_RESUME_BACKOFF_SEC", 0.0)
    part = tmp_path / "h.mp4.part"
    part.write_bytes(b"a" * 500)
    calls: list[int] = []

    async def _origin(offset: int) -> AsyncIterator[bytes]:
        calls.append(offset)
        raise RuntimeError("cdn down")
        yield b""  # pragma: no cover

    out = await asyncio.wait_for(
        _collect(cache_files._stream_head_then_origin(part, 500, _origin)), timeout=5
    )
    assert out == b"a" * 500
    assert len(calls) == cache_files._ORIGIN_MAX_RESUMES


def test_cache_file_url_round_trips_archive_names(tmp_path: Path) -> None:
    from urllib.parse import unquote, urlparse

    from streamtv.streaming.cache_first_stream_manager import CacheFirstStreamManager

    mgr = object.__new__(CacheFirstStreamManager)
    mgr._cache = SimpleNamespace(cache_dir=tmp_path)
    mgr._base_url = "http://127.0.0.1:8410"
    rel = "archive_org/cmt/CMT (Country Music Television)  Videos #02?.mp4.part"

    url = mgr._file_to_http_url(tmp_path / rel)

    parsed = urlparse(url)
    assert parsed.fragment == "" and parsed.query == ""
    assert unquote(parsed.path) == f"/cache/files/{rel}"


def _stream_stub(priority: bool) -> ChannelStream:
    cs = ChannelStream.__new__(ChannelStream)
    cs._ffmpeg_start_is_priority = lambda: priority  # type: ignore[method-assign]
    return cs


@pytest.mark.parametrize(
    ("priority", "warm", "expected"),
    [(False, False, 3.0), (False, True, 12.0), (True, False, 20.0), (True, True, 20.0)],
)
def test_archive_handoff_wait_raised_only_for_warm_head(
    monkeypatch: pytest.MonkeyPatch, priority: bool, warm: bool, expected: float
) -> None:
    monkeypatch.delenv("STREAMTV_STALL_HANDOFF_SEC", raising=False)
    assert channel_manager._ARCHIVE_WARM_HEAD_WAIT_SEC == 12.0
    assert _stream_stub(priority)._archive_handoff_wait_sec(warm) == expected


async def test_stream_head_then_origin_closes_origin_on_client_disconnect(
    tmp_path: Path,
) -> None:
    part = tmp_path / "h.mp4.part"
    part.write_bytes(b"a" * 100)
    closed = asyncio.Event()
    started = asyncio.Event()

    async def _origin(offset: int) -> AsyncIterator[bytes]:
        try:
            started.set()
            while True:
                yield b"o" * 10
                await asyncio.sleep(0.01)
        finally:
            closed.set()

    gen = cache_files._stream_head_then_origin(part, 100, _origin)
    seen = 0
    async for chunk in gen:
        seen += len(chunk)
        if seen > 100:
            break
    await gen.aclose()

    assert started.is_set()
    assert closed.is_set()


def _mp4_box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _trak(handler: bytes, first_chunk: int, *, wide: bool = False) -> bytes:
    hdlr = _mp4_box(b"hdlr", b"\0" * 8 + handler + b"\0" * 12)
    entry = struct.pack(">Q" if wide else ">I", first_chunk)
    table = _mp4_box(b"co64" if wide else b"stco", b"\0" * 4 + struct.pack(">I", 1) + entry)
    stbl = _mp4_box(b"stbl", table)
    return _mp4_box(b"trak", _mp4_box(b"mdia", hdlr + _mp4_box(b"minf", stbl)))


def _interleave_file(video_first: int, audio_first: int, total: int) -> bytes:
    moov = _mp4_box(b"moov", _trak(b"vide", video_first) + _trak(b"soun", audio_first, wide=True))
    head = _mp4_box(b"ftyp", b"\0" * 16) + moov
    return head + b"\0" * (total - len(head))


def test_media_start_offset_is_largest_first_chunk() -> None:
    from streamtv.utils.mp4_layout import media_start_offset

    moov = _mp4_box(b"moov", _trak(b"vide", 900) + _trak(b"soun", 5_000_000_000, wide=True))
    assert media_start_offset(moov) == 5_000_000_000
    assert media_start_offset(_mp4_box(b"moov", b"\0" * 40)) is None


def test_record_ring_head_rejects_audio_stored_after_head(tmp_path: Path) -> None:
    q = _queue()
    media = SimpleNamespace(
        url="https://archive.org/download/x/y.mp4",
        source=StreamSource.ARCHIVE_ORG,
    )

    split = tmp_path / "split.mp4.part"
    split.write_bytes(_interleave_file(video_first=200, audio_first=1_265_000_000, total=4000))
    q._record_ring_head("split", media, split)
    assert q.ring_head("split") is None
    assert q.ring_warm_settled("split") is True

    inter = tmp_path / "inter.mp4.part"
    inter.write_bytes(_interleave_file(video_first=200, audio_first=1500, total=4000))
    q._record_ring_head("inter", media, inter)
    assert q.ring_head("inter") is not None
