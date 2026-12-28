"""Reject template-like or malformed user-supplied stream URLs.

Stream URLs reach yt-dlp and FFmpeg ``-i``. Neither goes through a shell or a
template engine in StreamTV, but a value carrying template markers, control
characters or a non-network scheme (``file:``, ``concat:``, ``subfile:``) has no
legitimate use in a channel and is blocked before it enters the library.

This never removes content already in the library (Issue 75): callers refuse
the single bad URL at import / validation time only.
"""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlparse

ALLOWED_URL_SCHEMES = frozenset({"http", "https", "plex"})
# Plex items may be stored as a server-relative metadata path.
PLEX_RELATIVE_PREFIX = "/library/metadata/"
TEMPLATE_MARKERS = ("{{", "}}", "${", "{%", "%}", "<%", "%>")
MAX_URL_LENGTH = 4096


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def stream_url_problem(url: Any) -> Optional[str]:
    """Return a human-readable reason the URL is unsafe, or None when acceptable."""
    if not isinstance(url, str) or not url.strip():
        return "stream url is empty or not a string"
    if len(url) > MAX_URL_LENGTH:
        return f"stream url exceeds {MAX_URL_LENGTH} characters"
    if _has_control_chars(url):
        return "stream url contains control characters"
    for marker in TEMPLATE_MARKERS:
        if marker in url:
            return f"stream url contains template marker {marker!r}"
    if url.startswith(PLEX_RELATIVE_PREFIX):
        return None
    scheme = urlparse(url).scheme.lower()
    if scheme not in ALLOWED_URL_SCHEMES:
        return f"stream url scheme {scheme or '<none>'!r} is not allowed"
    return None


def ensure_stream_url_safe(url: Any) -> str:
    """Return the URL unchanged, or raise ValueError describing the problem."""
    problem = stream_url_problem(url)
    if problem:
        raise ValueError(f"Unsafe stream url rejected: {problem}")
    return str(url)
