"""Process-wide YouTube request budget keeps the account under its rate limit."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from streamtv.cache.youtube_downloader import YouTubeDownloader
from streamtv.streaming.youtube_adapter import YouTubeAdapter
from streamtv.utils.download_errors import DownloadFailure
from streamtv.youtube import request_budget
from streamtv.youtube.request_budget import (
    BACKGROUND,
    ON_AIR,
    WINDOW_SEC,
    YouTubeRequestBudget,
)

VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
MAX_PER_HOUR = 4
HALF = 0.5
COOLDOWN_SEC = 600.0


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _budget(clock: _Clock) -> YouTubeRequestBudget:
    return YouTubeRequestBudget(MAX_PER_HOUR, HALF, clock=clock)


def test_background_share_reserves_slots_for_tunes() -> None:
    budget = _budget(_Clock())
    assert budget.try_acquire(BACKGROUND)
    assert budget.try_acquire(BACKGROUND)
    assert not budget.try_acquire(BACKGROUND)
    assert not budget.background_available()
    assert budget.try_acquire(ON_AIR)
    assert budget.try_acquire(ON_AIR)
    assert not budget.try_acquire(ON_AIR)


def test_window_slides_after_an_hour() -> None:
    clock = _Clock()
    budget = _budget(clock)
    for _ in range(MAX_PER_HOUR):
        assert budget.try_acquire(ON_AIR)
    assert not budget.try_acquire(ON_AIR)
    clock.now += WINDOW_SEC
    assert budget.try_acquire(ON_AIR)


def test_rate_limit_pauses_every_kind() -> None:
    clock = _Clock()
    budget = _budget(clock)
    budget.note_rate_limited(COOLDOWN_SEC)
    assert not budget.try_acquire(ON_AIR)
    assert not budget.try_acquire(BACKGROUND)
    assert budget.background_wait_sec() == pytest.approx(COOLDOWN_SEC)
    clock.now += COOLDOWN_SEC
    assert budget.try_acquire(ON_AIR)


def test_cooldown_survives_restart(tmp_path: Path) -> None:
    state = tmp_path / "youtube_rate_limit_until"
    YouTubeRequestBudget(MAX_PER_HOUR, HALF, state_path=state).note_rate_limited(COOLDOWN_SEC)
    restarted = YouTubeRequestBudget(MAX_PER_HOUR, HALF, state_path=state)
    assert restarted.cooldown_remaining() > COOLDOWN_SEC - 5
    assert not restarted.try_acquire(ON_AIR)


@pytest.fixture
def downloader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> YouTubeDownloader:
    dl = YouTubeDownloader(tmp_path)
    dl._min_delay = 0.0
    monkeypatch.setattr(YouTubeDownloader, "_last_download_time", 0.0)
    monkeypatch.setattr(YouTubeDownloader, "_rate_limited_until", 0.0)
    monkeypatch.setattr(YouTubeDownloader, "_lock", None)
    monkeypatch.setattr(dl, "_find_existing", lambda _video_id: None)
    monkeypatch.setattr(dl, "_download_sync", lambda *_args: tmp_path / "x.mp4")
    return dl


def test_on_air_download_fails_fast_when_budget_exhausted(
    downloader: YouTubeDownloader, monkeypatch: pytest.MonkeyPatch
) -> None:
    exhausted = YouTubeRequestBudget(1, HALF)
    assert exhausted.try_acquire(ON_AIR)
    monkeypatch.setattr(request_budget, "_BUDGET", exhausted)
    with pytest.raises(DownloadFailure):
        asyncio.run(downloader.download_video(VIDEO_URL, "mp4", on_air=True))


def test_download_rate_limit_shared_with_budget(
    downloader: YouTubeDownloader, monkeypatch: pytest.MonkeyPatch
) -> None:
    def rate_limited(*_args: object) -> Path:
        import yt_dlp

        raise yt_dlp.utils.DownloadError(
            "ERROR: Your account has been rate-limited by YouTube for up to an hour."
        )

    monkeypatch.delattr(downloader, "_download_sync")
    monkeypatch.setattr("yt_dlp.YoutubeDL.download", rate_limited)
    with pytest.raises(DownloadFailure):
        asyncio.run(downloader.download_video(VIDEO_URL, "mp4", on_air=True))
    assert request_budget.youtube_budget().cooldown_remaining() > 0


@pytest.mark.parametrize("force_refresh", [False, True])
def test_live_tune_resolve_respects_cooldown(
    monkeypatch: pytest.MonkeyPatch, force_refresh: bool
) -> None:
    adapter = YouTubeAdapter()
    calls: list[str] = []
    monkeypatch.setattr(YouTubeAdapter, "_shared_url_cache", {})
    monkeypatch.setattr(
        adapter, "_get_stream_url_sync", lambda url, *_a, **_k: calls.append(url)
    )
    request_budget.youtube_budget().note_rate_limited(COOLDOWN_SEC)
    with pytest.raises(ValueError, match="rate limit active"):
        asyncio.run(
            adapter.get_stream_url(
                VIDEO_URL, tune_priority=True, force_refresh=force_refresh
            )
        )
    assert calls == []


def test_cooldown_written_by_another_process_is_seen(tmp_path: Path) -> None:
    state = tmp_path / "cooldown"
    budget = YouTubeRequestBudget(MAX_PER_HOUR, HALF, state_path=state)
    assert budget.try_acquire(ON_AIR)
    state.write_text(f"{time.time() + COOLDOWN_SEC:.0f}\n")
    assert budget.cooldown_remaining() > 0
    assert not budget.try_acquire(ON_AIR)


def test_external_requests_count_toward_hourly_limit(tmp_path: Path) -> None:
    import json

    ledger = tmp_path / "ledger.jsonl"
    budget = YouTubeRequestBudget(2, HALF, ledger_path=ledger)
    ledger.write_text(json.dumps({"t": time.time(), "k": "tunarr"}) + "\n")
    assert budget.try_acquire(ON_AIR)
    with ledger.open("a") as fh:
        fh.write(json.dumps({"t": time.time(), "k": "tunarr"}) + "\n")
    assert not budget.try_acquire(ON_AIR)
    assert budget.snapshot()["window_total"] == 3


def test_expired_external_requests_are_ignored(tmp_path: Path) -> None:
    import json

    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"t": time.time() - WINDOW_SEC - 5, "k": "tunarr"}) + "\n")
    budget = YouTubeRequestBudget(1, HALF, ledger_path=ledger)
    assert budget.try_acquire(ON_AIR)


def test_own_requests_are_written_once_to_the_shared_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    budget = YouTubeRequestBudget(5, HALF, ledger_path=ledger)
    assert budget.try_acquire(ON_AIR)
    assert budget.try_acquire(BACKGROUND)
    assert len(ledger.read_text().splitlines()) == 2
    assert budget.snapshot()["window_total"] == 2

