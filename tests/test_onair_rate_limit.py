"""On-air YouTube downloads must not queue behind the shared prefetch rate-limit slot."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from streamtv.cache.youtube_downloader import YouTubeDownloader

VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
MIN_DELAY_SECONDS = 30.0
FAST_SECONDS = 2.0


@pytest.fixture
def downloader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> YouTubeDownloader:
    dl = YouTubeDownloader(tmp_path)
    dl._min_delay = MIN_DELAY_SECONDS
    monkeypatch.setattr(YouTubeDownloader, "_last_download_time", time.time())
    monkeypatch.setattr(YouTubeDownloader, "_rate_limited_until", 0.0)
    monkeypatch.setattr(YouTubeDownloader, "_lock", None)
    monkeypatch.setattr(dl, "_find_existing", lambda _video_id: None)
    monkeypatch.setattr(dl, "_download_sync", lambda *_args: tmp_path / "x.mp4")
    return dl


def test_on_air_skips_min_delay(downloader: YouTubeDownloader) -> None:
    started = time.monotonic()
    result = asyncio.run(downloader.download_video(VIDEO_URL, "mp4", on_air=True))
    assert result is not None
    assert time.monotonic() - started < FAST_SECONDS


def test_on_air_not_blocked_by_held_prefetch_lock(downloader: YouTubeDownloader) -> None:
    async def scenario() -> float:
        YouTubeDownloader._lock = asyncio.Lock()
        async with YouTubeDownloader._lock:
            started = time.monotonic()
            await downloader.download_video(VIDEO_URL, "mp4", on_air=True)
            return time.monotonic() - started

    assert asyncio.run(scenario()) < FAST_SECONDS


def test_on_air_still_honours_429_cooldown(
    downloader: YouTubeDownloader, monkeypatch: pytest.MonkeyPatch
) -> None:
    from streamtv.utils.download_errors import DownloadFailure

    slept: list[float] = []
    downloaded: list[str] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(YouTubeDownloader, "_rate_limited_until", time.time() + 120)
    monkeypatch.setattr("streamtv.cache.youtube_downloader.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        downloader, "_download_sync", lambda *_args: downloaded.append("hit")
    )
    started = time.monotonic()
    with pytest.raises(DownloadFailure, match="rate limit active"):
        asyncio.run(downloader.download_video(VIDEO_URL, "mp4", on_air=True))
    assert time.monotonic() - started < FAST_SECONDS
    assert slept == []
    assert downloaded == []


def test_prefetch_still_waits_min_delay(
    downloader: YouTubeDownloader, monkeypatch: pytest.MonkeyPatch
) -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("streamtv.cache.youtube_downloader.asyncio.sleep", fake_sleep)
    asyncio.run(downloader.download_video(VIDEO_URL, "mp4"))
    assert slept and slept[0] > MIN_DELAY_SECONDS - FAST_SECONDS
