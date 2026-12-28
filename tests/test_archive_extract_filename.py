"""Archive.org URL filename extraction keeps a percent-encoded plus sign."""

from __future__ import annotations

from streamtv.streaming.archive_org_adapter import ArchiveOrgAdapter

_BASE = "https://archive.org/download/some-item/"


def _adapter() -> ArchiveOrgAdapter:
    return ArchiveOrgAdapter()


def test_encoded_plus_stays_plus() -> None:
    url = _BASE + "UZB%20%2B%20Marko.mp4"
    assert _adapter().extract_filename(url) == "UZB + Marko.mp4"


def test_unencoded_plus_still_means_space() -> None:
    url = _BASE + "UZB+Marko.mp4"
    assert _adapter().extract_filename(url) == "UZB Marko.mp4"


def test_nested_path_and_spaces_unchanged() -> None:
    url = _BASE + "Season%201/Show%20-%201x01.mp4"
    assert _adapter().extract_filename(url) == "Season 1/Show - 1x01.mp4"
