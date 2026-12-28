"""Archive cookie parse is cached so cold tunes do not re-read the file."""

from __future__ import annotations

from pathlib import Path

from streamtv.streaming.archive_org_adapter import (
    load_archive_cookies_cached,
    reset_archive_cookie_cache,
)


def test_cookie_cache_reads_file_once(tmp_path: Path) -> None:
    reset_archive_cookie_cache()
    cookie = tmp_path / "cookies.txt"
    cookie.write_text(
        "# Netscape\n"
        ".archive.org\tTRUE\t/\tTRUE\t0\tlogged-in-user\troto@example.com\n",
        encoding="utf-8",
    )
    first, cached_first = load_archive_cookies_cached(str(cookie))
    second, cached_second = load_archive_cookies_cached(str(cookie))
    assert first["logged-in-user"] == "roto@example.com"
    assert cached_first is False
    assert second == first
    assert cached_second is True
    reset_archive_cookie_cache()
