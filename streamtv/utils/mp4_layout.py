"""Top-level MP4 box layout from the head of a file (moov before/after mdat)."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

HEAD_SCAN_BYTES = 256 * 1024

_BOX_HEADER_BYTES = 8
_LARGE_BOX_HEADER_BYTES = 16
_LARGE_SIZE_MARKER = 1
_FULL_BOX_PREFIX_BYTES = 4
_HDLR_TYPE_OFFSET = 8  # version/flags + pre_defined
_STCO_ENTRY_COUNT_BYTES = 4
_MEDIA_HANDLERS = (b"vide", b"soun")


@dataclass(frozen=True)
class Mp4HeadLayout:
    """``faststart`` is True (moov first), False (moov at tail), None (not MP4)."""

    faststart: Optional[bool]
    moov_end: int = 0
    moov_start: int = field(default=0, compare=False)


NOT_MP4 = Mp4HeadLayout(faststart=None)


def scan_mp4_head(data: bytes) -> Optional[Mp4HeadLayout]:
    """Classify ``data`` (file prefix); None when more bytes are needed to decide."""
    if len(data) < _BOX_HEADER_BYTES:
        return None
    if data[4:8] != b"ftyp":
        return NOT_MP4
    offset = 0
    while offset + _BOX_HEADER_BYTES <= len(data):
        size, box_type = struct.unpack(">I4s", data[offset : offset + _BOX_HEADER_BYTES])
        header = _BOX_HEADER_BYTES
        if size == _LARGE_SIZE_MARKER:
            if offset + _LARGE_BOX_HEADER_BYTES > len(data):
                return None
            size = struct.unpack(">Q", data[offset + 8 : offset + 16])[0]
            header = _LARGE_BOX_HEADER_BYTES
        if box_type == b"moov" and size >= header:
            return Mp4HeadLayout(
                faststart=True, moov_end=offset + size, moov_start=offset
            )
        if box_type == b"mdat":
            return Mp4HeadLayout(faststart=False)
        if size < header:
            return NOT_MP4
        offset += size
    return None


def read_mp4_head_layout(path: Path) -> Optional[Mp4HeadLayout]:
    """Classify the on-disk prefix of ``path`` (e.g. a ring-buffer .part)."""
    try:
        with path.open("rb") as handle:
            return scan_mp4_head(handle.read(HEAD_SCAN_BYTES))
    except OSError:
        return None


def _child_boxes(data: bytes, start: int, end: int):
    """Yield (type, payload_start, box_end) for boxes packed in ``data[start:end]``."""
    offset = start
    while offset + _BOX_HEADER_BYTES <= end:
        size, box_type = struct.unpack(">I4s", data[offset : offset + _BOX_HEADER_BYTES])
        header = _BOX_HEADER_BYTES
        if size == _LARGE_SIZE_MARKER:
            if offset + _LARGE_BOX_HEADER_BYTES > end:
                return
            size = struct.unpack(">Q", data[offset + 8 : offset + 16])[0]
            header = _LARGE_BOX_HEADER_BYTES
        if size < header or offset + size > end:
            return
        yield box_type, offset + header, offset + size
        offset += size


def _find_box(data: bytes, start: int, end: int, kind: bytes) -> Optional[tuple[int, int]]:
    for box_type, payload, box_end in _child_boxes(data, start, end):
        if box_type == kind:
            return payload, box_end
    return None


def _first_chunk_offset(data: bytes, stbl: tuple[int, int]) -> Optional[int]:
    for kind, width in ((b"stco", 4), (b"co64", 8)):
        box = _find_box(data, stbl[0], stbl[1], kind)
        if box is None:
            continue
        count_at = box[0] + _FULL_BOX_PREFIX_BYTES
        first_at = count_at + _STCO_ENTRY_COUNT_BYTES
        if first_at + width > box[1]:
            return None
        count = struct.unpack(">I", data[count_at:first_at])[0]
        if count == 0:
            return None
        return int.from_bytes(data[first_at : first_at + width], "big")
    return None


def media_start_offset(moov: bytes) -> Optional[int]:
    """Largest first-chunk file offset across video and audio tracks.

    A head must reach this byte for FFmpeg to read the first sample of every
    stream without seeking (audio stored after all video defeats a prefix).
    None when no track exposes chunk offsets (fragmented or unparseable moov).
    """
    offsets: list[int] = []
    for kind, payload, box_end in _child_boxes(moov, _BOX_HEADER_BYTES, len(moov)):
        if kind != b"trak":
            continue
        mdia = _find_box(moov, payload, box_end, b"mdia")
        if mdia is None:
            continue
        hdlr = _find_box(moov, mdia[0], mdia[1], b"hdlr")
        if hdlr is None:
            continue
        type_at = hdlr[0] + _HDLR_TYPE_OFFSET
        if moov[type_at : type_at + 4] not in _MEDIA_HANDLERS:
            continue
        minf = _find_box(moov, mdia[0], mdia[1], b"minf")
        stbl = _find_box(moov, minf[0], minf[1], b"stbl") if minf else None
        first = _first_chunk_offset(moov, stbl) if stbl else None
        if first is not None:
            offsets.append(first)
    return max(offsets) if offsets else None


def read_media_start_offset(path: Path, layout: Mp4HeadLayout) -> Optional[int]:
    """``media_start_offset`` for the moov already present in ``path``'s prefix."""
    if layout.faststart is not True or layout.moov_end <= layout.moov_start:
        return None
    length = layout.moov_end - layout.moov_start
    try:
        with path.open("rb") as handle:
            handle.seek(layout.moov_start)
            moov = handle.read(length)
    except OSError:
        return None
    if len(moov) < length:
        return None
    return media_start_offset(moov)
