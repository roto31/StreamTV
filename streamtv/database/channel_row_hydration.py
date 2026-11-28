"""Coerce raw channel column strings into enums for API list responses.

Used by non-frozen ``streamtv/api/channels.py``. Frozen IPTV and ChannelManager
copies stay until an owner APPROVED consolidation.
"""

from __future__ import annotations

from typing import Any, Type

from streamtv.database.models import PlayoutMode, StreamingMode


def coerce_enum(enum_cls: Type[Any], value: Any, default: Any) -> Any:
    """Return ``value`` as ``enum_cls``, or ``default`` when it does not match."""
    if value is None or value == "":
        return default
    if isinstance(value, enum_cls):
        return value
    text = str(value).replace("-", "_")
    try:
        return enum_cls(value)
    except (ValueError, KeyError):
        try:
            return enum_cls(text)
        except (ValueError, KeyError):
            return default


def hydrate_channel_row(row: dict[str, Any]) -> dict[str, Any]:
    """Copy a channel row dict and normalize enums plus channel number."""
    out = dict(row)
    if out.get("streaming_mode"):
        out["streaming_mode"] = coerce_enum(
            StreamingMode,
            out["streaming_mode"],
            StreamingMode.TRANSPORT_STREAM_HYBRID,
        )
    if out.get("playout_mode"):
        out["playout_mode"] = coerce_enum(
            PlayoutMode,
            out["playout_mode"],
            PlayoutMode.CONTINUOUS,
        )
    if out.get("number") is not None:
        out["number"] = str(out["number"])
    return out
