"""Signed-URL expiry helpers (googlevideo ``expire=`` query parameter).

A cached resolved stream URL is only reusable when it will still be valid for
the rest of the item it is about to play. Mirrors Tunarr's RemoteUrlCache rule:
``expire >= now + remaining_duration + margin``. URLs without a parseable
``expire=`` are treated as reusable (the fixed cache TTL still applies).
"""

from __future__ import annotations

import time
from typing import Iterable, Optional, Union
from urllib.parse import parse_qs, urlparse

EXPIRE_QUERY_PARAM = "expire"
# Safety margin so a URL is not served right at its signed deadline.
URL_EXPIRY_MARGIN_SECONDS = 60.0

ResolvedStream = Union[str, tuple]


def extract_expire_epoch(url: str) -> Optional[float]:
    """Unix expiry (seconds) from the URL's ``expire=`` parameter, or None."""
    if not isinstance(url, str) or not url:
        return None
    try:
        values = parse_qs(urlparse(url).query).get(EXPIRE_QUERY_PARAM)
    except ValueError:
        return None
    if not values:
        return None
    raw = values[0]
    if not raw.isdigit():
        return None
    epoch = float(int(raw))
    return epoch if epoch > 0 else None


def _iter_urls(resolved: ResolvedStream) -> Iterable[str]:
    if isinstance(resolved, str):
        return (resolved,)
    return tuple(part for part in resolved if isinstance(part, str))


def earliest_expire_epoch(resolved: ResolvedStream) -> Optional[float]:
    """Earliest ``expire=`` across a URL or a (video_url, audio_url) tuple."""
    epochs = [
        epoch
        for epoch in (extract_expire_epoch(url) for url in _iter_urls(resolved))
        if epoch is not None
    ]
    return min(epochs) if epochs else None


def outlives(
    expire_epoch: Optional[float],
    required_seconds: float = 0.0,
    *,
    margin_seconds: float = URL_EXPIRY_MARGIN_SECONDS,
    now: Optional[float] = None,
) -> bool:
    """True when the URL stays valid for ``required_seconds`` plus the margin."""
    if expire_epoch is None:
        return True
    current = time.time() if now is None else now
    needed = max(0.0, float(required_seconds or 0.0)) + margin_seconds
    return expire_epoch >= current + needed
