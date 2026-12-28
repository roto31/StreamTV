"""Tests for read-only yt-dlp cookiefile handling and Netscape cookie validation."""

from __future__ import annotations

from pathlib import Path
import pytest

from streamtv.utils.youtube_cookies import (
    readonly_cookiefile,
    validate_netscape_cookies,
)


def test_readonly_cookiefile_protects_live_file_and_cleans_up(tmp_path: Path) -> None:
    live = tmp_path / "youtube.com_cookies.txt"
    original = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1818106810\tLOGIN_INFO\tabc\n"
    live.write_text(original, encoding="utf-8")

    with readonly_cookiefile(str(live)) as ro_path:
        assert ro_path is not None
        tmp = Path(ro_path)
        assert tmp != live
        assert tmp.is_file()
        assert (tmp.stat().st_mode & 0o777) == 0o600
        # Simulate yt-dlp overwriting/stripping cookies on exit
        tmp.write_text("# gutted by yt-dlp\n", encoding="utf-8")

    assert not tmp.exists()
    assert live.read_text(encoding="utf-8") == original


def test_validate_rejects_webkit_microsecond_timestamps() -> None:
    bad = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t13475205199618456\tLOGIN_INFO\tabc\n"
        ".youtube.com\tTRUE\t/\tTRUE\t13475205199618456\t__Secure-3PSID\txyz\n"
    )
    with pytest.raises(ValueError, match="WebKit"):
        validate_netscape_cookies(
            bad, domain_hint="youtube.com", label="YouTube", require_youtube_auth=True
        )


def test_validate_rejects_missing_login_info() -> None:
    bad = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1818106810\t__Secure-3PSID\txyz\n"
    )
    with pytest.raises(ValueError, match="LOGIN_INFO"):
        validate_netscape_cookies(
            bad, domain_hint="youtube.com", label="YouTube", require_youtube_auth=True
        )


def test_validate_rejects_missing_core_auth_cookie() -> None:
    bad = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1818106810\tLOGIN_INFO\tabc\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1818106810\tPREF\ttz=UTC\n"
    )
    with pytest.raises(ValueError, match="core YouTube auth"):
        validate_netscape_cookies(
            bad, domain_hint="youtube.com", label="YouTube", require_youtube_auth=True
        )


def test_validate_accepts_complete_youtube_and_archive_exports() -> None:
    good_yt = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1818106810\tLOGIN_INFO\tabc\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1818106810\t__Secure-3PSID\txyz\n"
    )
    validate_netscape_cookies(
        good_yt, domain_hint="youtube.com", label="YouTube", require_youtube_auth=True
    )

    good_ia = (
        "# Netscape HTTP Cookie File\n"
        ".archive.org\tTRUE\t/\tTRUE\t1818106810\tlogged-in-sig\txyz\n"
    )
    validate_netscape_cookies(
        good_ia, domain_hint="archive.org", label="Archive.org", require_youtube_auth=False
    )
