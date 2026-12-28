"""CacheFirstStreamManager honors allow_youtube_cdn_fallback after tune wait timeout."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from streamtv.database.models import StreamSource
from streamtv.streaming import cache_first_stream_manager as cf_mod
from streamtv.streaming.cache_first_stream_manager import (
    CacheFirstStreamManager,
    CacheNotReadyError,
)


def _make_mgr(monkeypatch: pytest.MonkeyPatch) -> tuple[CacheFirstStreamManager, AsyncMock]:
    monkeypatch.setattr(cf_mod.config.cache, "enabled", True)
    monkeypatch.setattr(cf_mod, "youtube_full_cache_enabled", lambda: True)
    monkeypatch.setattr(cf_mod, "background_downloads_enabled", lambda: False)
    stream_mgr = AsyncMock()
    stream_mgr.get_stream_url.return_value = "https://cdn.example/video.mp4"
    cache_mgr = SimpleNamespace(
        get_cached_path=lambda _sid: None,
        get_playable_path=lambda _sid: None,
        is_download_pending=lambda _sid: True,
    )
    queue = AsyncMock()
    return CacheFirstStreamManager(stream_mgr, cache_mgr, queue, "http://127.0.0.1:8410"), stream_mgr


def _yt_item() -> SimpleNamespace:
    return SimpleNamespace(
        source=StreamSource.YOUTUBE,
        source_id="Gvfx_0IETtM",
        url="https://www.youtube.com/watch?v=Gvfx_0IETtM",
        title="Olympics Game",
    )


@pytest.mark.asyncio
async def test_youtube_full_cache_blocks_cdn_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    mgr, stream_mgr = _make_mgr(monkeypatch)
    with pytest.raises(CacheNotReadyError):
        await mgr.get_stream_url(_yt_item(), tune_priority=True)
    stream_mgr.get_stream_url.assert_not_awaited()


@pytest.mark.asyncio
async def test_youtube_full_cache_allows_cdn_when_fallback_authorized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr, stream_mgr = _make_mgr(monkeypatch)
    url = await mgr.get_stream_url(
        _yt_item(), tune_priority=True, allow_youtube_cdn_fallback=True
    )
    assert url == "https://cdn.example/video.mp4"
    stream_mgr.get_stream_url.assert_awaited_once()
