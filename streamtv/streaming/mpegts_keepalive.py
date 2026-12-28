"""MPEG-TS null-packet keepalive for HDHomeRun / Plex tune timeouts."""

# Standard 188-byte MPEG-TS null packet (sync 0x47, PID 0x1FFF)
_MPEGTS_NULL_PACKET = bytes([0x47, 0x1F, 0xFF, 0x10] + [0xFF] * 184)
_CHUNK_SIZE = 8192
_KEEPALIVE_CHUNK = (_MPEGTS_NULL_PACKET * ((_CHUNK_SIZE // 188) + 1))[:_CHUNK_SIZE]


def keepalive_chunk() -> bytes:
    """One ~8 KiB chunk of valid MPEG-TS null packets for tune keepalive."""
    return _KEEPALIVE_CHUNK


def is_keepalive_chunk(data: bytes) -> bool:
    """True when *data* is null-PID padding (same shape as keepalive_chunk)."""
    if not data or len(data) < 188:
        return False
    if data == _KEEPALIVE_CHUNK:
        return True
    # Accept truncated/extended copies of the same null pattern.
    if len(data) >= 4 and data[0] == 0x47 and data[1] == 0x1F and data[2] == 0xFF:
        # Sample a few packet starts inside the chunk.
        for off in (0, 188, 376):
            if off + 3 >= len(data):
                break
            if data[off] != 0x47 or data[off + 1] != 0x1F or data[off + 2] != 0xFF:
                return False
        return True
    return False
