"""Mini-Dev: shared 720p upscale decision for the streamer and the Plex hold.

STREAMTV_SCALE_720=1 re-encodes only sources shorter than 720 lines onto a
1280x720 letterboxed canvas. Unknown geometry and 720p/1080p stay remuxed.
The FFmpeg argv and the hold asset must agree on this decision, so both call
program_geometry() / should_upscale().
"""

from __future__ import annotations

import os
from typing import Any, Optional

from streamtv.ffmpeg.constants import (
    SCALE_720_HEIGHT,
    SCALE_720_MIN_SOURCE_HEIGHT,
    SCALE_720_WIDTH,
)

ENV_SCALE_720 = "STREAMTV_SCALE_720"
_TRUTHY = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get(ENV_SCALE_720, "").strip().lower() in _TRUTHY


def geometry_from_info(codec_info: Optional[dict[str, Any]]) -> Optional[tuple[int, int]]:
    """(width, height) from probe/sidecar codec info, or None if unknown."""
    if not codec_info:
        return None
    try:
        width = int(codec_info.get("width") or 0)
        height = int(codec_info.get("height") or 0)
    except (TypeError, ValueError):
        return None
    return (width, height) if width > 0 and height > 0 else None


def should_upscale(geometry: Optional[tuple[int, int]]) -> bool:
    return enabled() and geometry is not None and geometry[1] < SCALE_720_MIN_SOURCE_HEIGHT


def program_geometry(geometry: Optional[tuple[int, int]]) -> Optional[tuple[int, int]]:
    """Geometry the client sees after the upscale decision (hold SPS must match)."""
    if should_upscale(geometry):
        return SCALE_720_WIDTH, SCALE_720_HEIGHT
    return geometry
