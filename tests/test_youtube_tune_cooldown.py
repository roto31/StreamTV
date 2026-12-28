"""Live YouTube tunes must honor the shared session cool-down."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from streamtv.youtube.request_budget import YouTubeRequestBudget
from streamtv.youtube import request_budget


@pytest.mark.asyncio
async def test_tune_priority_skips_ytdlp_during_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv.streaming.youtube_adapter import YouTubeAdapter

    budget = YouTubeRequestBudget(4, 0.5)
    budget.note_rate_limited(600.0)
    monkeypatch.setattr(request_budget, "_BUDGET", budget)

    adapter = YouTubeAdapter(request_delay=0)
    adapter._get_stream_url_sync = MagicMock(return_value="https://cdn.example/video.mp4")
    YouTubeAdapter._shared_url_cache.clear()
    try:
        with pytest.raises(ValueError, match="rate limit active"):
            await adapter.get_stream_url(
                "https://www.youtube.com/watch?v=cooldown001",
                tune_priority=True,
            )
    finally:
        adapter._executor.shutdown(wait=False)
        adapter._tune_executor.shutdown(wait=False)

    adapter._get_stream_url_sync.assert_not_called()


@pytest.mark.asyncio
async def test_tune_priority_resolves_when_cooldown_clear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv.streaming.youtube_adapter import YouTubeAdapter

    budget = YouTubeRequestBudget(4, 0.5)
    monkeypatch.setattr(request_budget, "_BUDGET", budget)

    adapter = YouTubeAdapter(request_delay=0)
    fresh_url = "https://cdn.example/video.mp4"
    adapter._get_stream_url_sync = MagicMock(return_value=fresh_url)
    YouTubeAdapter._shared_url_cache.clear()
    try:
        result = await adapter.get_stream_url(
            "https://www.youtube.com/watch?v=cooldown002",
            tune_priority=True,
        )
    finally:
        adapter._executor.shutdown(wait=False)
        adapter._tune_executor.shutdown(wait=False)

    assert result == fresh_url
    adapter._get_stream_url_sync.assert_called_once()
