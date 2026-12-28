"""Tests for scripts/backfill_archive_durations.py pure helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backfill_archive_durations.py"
spec = importlib.util.spec_from_file_location("backfill_archive_durations", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_parse_length_formats() -> None:
    assert module.parse_length("1796.45") == 1796
    assert module.parse_length("29:56") == 1796
    assert module.parse_length("1:29:56") == 5396
    assert module.parse_length("0.4") is None
    assert module.parse_length("") is None
    assert module.parse_length(None) is None
    assert module.parse_length("n/a") is None


def test_split_download_url_decodes_file_path() -> None:
    url = (
        "https://archive.org/download/Computer_Chronicles/"
        "Season%2001/Computer%20Chronicles%20-%2001x01.mp4"
    )
    assert module.split_download_url(url) == (
        "Computer_Chronicles",
        "Season 01/Computer Chronicles - 01x01.mp4",
    )
    assert module.split_download_url("https://archive.org/details/networks2") is None


def test_file_lengths_is_per_file_not_per_item() -> None:
    metadata = {
        "files": [
            {"name": "a.mp4", "length": "100.0"},
            {"name": "b.mp4", "length": "00:02:00"},
            {"name": "c.txt"},
        ]
    }
    assert module.file_lengths(metadata) == {"a.mp4": 100, "b.mp4": 120}
