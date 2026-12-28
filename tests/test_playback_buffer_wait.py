"""Playback buffer wait caps for Plex tuner sessions."""

from __future__ import annotations

import pytest

from streamtv.cache.playback_buffer import resolve_buffer_max_wait_seconds


def test_youtube_full_cache_uses_extended_wait_when_tuner_connected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg

    monkeypatch.setattr(cfg.config.cache, "tune_buffer_max_wait_seconds", 5.0)
    monkeypatch.setattr(cfg.config.cache, "youtube_cache_wait_seconds", 120.0)
    monkeypatch.setenv("STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK", "0")
    # Fallback off: keep the 60s local-file wait (Issue 63).
    assert resolve_buffer_max_wait_seconds(on_tune=True, yt_full=True) == 60.0


def test_youtube_full_cache_on_tune_uses_short_wait_when_cdn_fallback_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg

    monkeypatch.setattr(cfg.config.cache, "tune_buffer_max_wait_seconds", 5.0)
    monkeypatch.setattr(cfg.config.cache, "youtube_cache_wait_seconds", 120.0)
    monkeypatch.setenv("STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK", "1")
    assert resolve_buffer_max_wait_seconds(on_tune=True, yt_full=True) == 5.0


def test_youtube_full_cache_uses_long_wait_for_background_playout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg

    monkeypatch.setattr(cfg.config.cache, "tune_buffer_max_wait_seconds", 5.0)
    monkeypatch.setattr(cfg.config.cache, "youtube_cache_wait_seconds", 120.0)
    assert resolve_buffer_max_wait_seconds(on_tune=False, yt_full=True) == 120.0


def test_non_youtube_tune_uses_tune_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamtv import config as cfg

    monkeypatch.setattr(cfg.config.cache, "tune_buffer_max_wait_seconds", 8.0)
    assert resolve_buffer_max_wait_seconds(on_tune=True, yt_full=False) == 8.0


def test_youtube_full_cache_cdn_fallback_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from streamtv.cache.playback_buffer import youtube_full_cache_cdn_fallback_enabled

    monkeypatch.delenv("STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK", raising=False)
    assert youtube_full_cache_cdn_fallback_enabled() is True
    monkeypatch.setenv("STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK", "0")
    assert youtube_full_cache_cdn_fallback_enabled() is False
    monkeypatch.setenv("STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK", "1")
    assert youtube_full_cache_cdn_fallback_enabled() is True


def test_youtube_full_cache_waits_for_complete_file_not_part_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from pathlib import Path
    from types import SimpleNamespace

    from streamtv.cache import playback_buffer as pb_mod
    from streamtv.database.models import StreamSource

    monkeypatch.setattr(pb_mod, "buffer_wait_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "tune_only_buffering", lambda: True)
    monkeypatch.setattr(pb_mod, "prefetch_downloads_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "youtube_full_cache_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "min_buffer_seconds", lambda: 30.0)
    monkeypatch.setattr(pb_mod, "resolve_buffer_max_wait_seconds", lambda **_: 2.0)
    monkeypatch.setattr(pb_mod, "_adopt_youtube_disk_file", lambda *a, **k: False)
    monkeypatch.setattr(pb_mod, "_youtube_disk_mp4", lambda *a, **k: None)

    polls = {"n": 0}

    class FakeCache:
        def set_pin_group(self, _k: str, _v: set[str]) -> None:
            pass

        def evict_lru_to_fit(self, _b: int) -> None:
            pass

        def get_playable_path(self, _sid: str):
            return None

        def get_cached_path(self, _sid: str):
            polls["n"] += 1
            return Path("/tmp/done.mp4") if polls["n"] >= 3 else None

        def estimate_buffered_seconds(self, _sid: str, _item) -> float:
            return 45.0  # > 30s .part buffer; must NOT trigger early return

    class FakeQueue:
        _in_flight = {"vid1"}  # already downloading

    item = SimpleNamespace(
        id=1,
        source=StreamSource.YOUTUBE,
        source_id="vid1",
        title="Test Video",
    )

    ok = asyncio.run(
        pb_mod.wait_for_playback_buffer(
            item,
            FakeCache(),
            FakeQueue(),
            channel_number="1987",
            tuner_active=True,
        )
    )
    assert ok is True
    assert polls["n"] >= 3


def test_youtube_full_cache_skips_wait_when_cooldown_outlasts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import time
    from types import SimpleNamespace

    from streamtv.cache import playback_buffer as pb_mod
    from streamtv.database.models import StreamSource

    monkeypatch.setattr(pb_mod, "buffer_wait_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "tune_only_buffering", lambda: True)
    monkeypatch.setattr(pb_mod, "prefetch_downloads_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "youtube_full_cache_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "min_buffer_seconds", lambda: 30.0)
    monkeypatch.setattr(pb_mod, "resolve_buffer_max_wait_seconds", lambda **_: 30.0)
    monkeypatch.setattr(pb_mod, "_adopt_youtube_disk_file", lambda *a, **k: False)
    monkeypatch.setattr(pb_mod, "_youtube_disk_mp4", lambda *a, **k: None)
    monkeypatch.setattr(
        pb_mod, "youtube_budget", lambda: SimpleNamespace(cooldown_remaining=lambda: 300.0)
    )

    class FakeCache:
        def set_pin_group(self, _k: str, _v: set[str]) -> None:
            pass

        def evict_lru_to_fit(self, _b: int) -> None:
            pass

        def get_playable_path(self, _sid: str):
            return None

        def get_cached_path(self, _sid: str):
            return None

    class FakeQueue:
        _in_flight = {"vid1"}

    item = SimpleNamespace(
        id=1, source=StreamSource.YOUTUBE, source_id="vid1", title="Test Video"
    )
    started = time.monotonic()
    ok = asyncio.run(
        pb_mod.wait_for_playback_buffer(
            item, FakeCache(), FakeQueue(), channel_number="1987", tuner_active=True
        )
    )
    assert ok is True
    assert time.monotonic() - started < 5.0


def test_load_detached_media_item_releases_session_and_keeps_download_fields() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from streamtv.cache.playback_buffer import load_detached_media_item
    from streamtv.database.models import MediaItem, StreamSource
    from streamtv.database.session import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    seed = factory()
    row = MediaItem(
        source=StreamSource.YOUTUBE,
        source_id="detach001",
        url="https://www.youtube.com/watch?v=detach001",
        title="Detach Test",
    )
    seed.add(row)
    seed.commit()
    media_id = row.id
    seed.close()

    item = load_detached_media_item(factory, media_id)
    assert item is not None
    assert item.id == media_id
    assert item.source == StreamSource.YOUTUBE
    assert item.source_id == "detach001"
    assert item.url.endswith("detach001")
    assert item.title == "Detach Test"
    # Session is closed; a new checkout must succeed immediately.
    probe = factory()
    try:
        assert probe.query(MediaItem).filter(MediaItem.id == media_id).first() is not None
    finally:
        probe.close()


def test_on_air_download_now_runs_after_session_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from types import SimpleNamespace

    from streamtv.cache import playback_buffer as pb_mod
    from streamtv.database.models import StreamSource

    monkeypatch.setattr(pb_mod, "buffer_wait_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "tune_only_buffering", lambda: True)
    monkeypatch.setattr(pb_mod, "prefetch_downloads_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "youtube_full_cache_enabled", lambda: True)
    monkeypatch.setattr(pb_mod, "min_buffer_seconds", lambda: 30.0)
    monkeypatch.setattr(pb_mod, "resolve_buffer_max_wait_seconds", lambda **_: 0.2)
    monkeypatch.setattr(pb_mod, "_adopt_youtube_disk_file", lambda *a, **k: False)
    monkeypatch.setattr(pb_mod, "_youtube_disk_mp4", lambda *a, **k: None)

    session_closed = {"value": False}
    download_saw_closed: list[bool] = []

    class FakeItem:
        id = 1
        source = StreamSource.YOUTUBE
        source_id = "vid-close"
        url = "https://www.youtube.com/watch?v=vid-close"
        title = "Close Test"

    class FakeDB:
        def query(self, *_a, **_k):
            return self

        def filter(self, *_a, **_k):
            return self

        def first(self):
            return FakeItem()

        def expunge(self, _item: object) -> None:
            return None

        def close(self) -> None:
            session_closed["value"] = True

    class FakeCache:
        cache_dir = None

        def set_pin_group(self, _k: str, _v: set[str]) -> None:
            pass

        def evict_lru_to_fit(self, _b: int) -> None:
            pass

        def get_playable_path(self, _sid: str):
            return None

        def get_cached_path(self, _sid: str):
            return None

    class FakeQueue:
        def __init__(self) -> None:
            self._in_flight: set[str] = set()
            self.db_session_factory = FakeDB

        def mark_on_air(self, _sid: str) -> None:
            return None

        def clear_on_air(self, _sid: str) -> None:
            return None

        async def download_now(self, item: object) -> None:
            download_saw_closed.append(session_closed["value"])
            assert getattr(item, "url", "").endswith("vid-close")

    item = SimpleNamespace(
        id=1,
        source=StreamSource.YOUTUBE,
        source_id="vid-close",
        title="Close Test",
    )

    async def scenario() -> None:
        await pb_mod.wait_for_playback_buffer(
            item,
            FakeCache(),
            FakeQueue(),
            channel_number="1987",
            tuner_active=True,
        )
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert download_saw_closed == [True]
