"""Playout anchor persistence keeps the on-air item clock."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from streamtv.streaming.channel_manager import ChannelStream


class _FakeQuery:
    def __init__(self, row):
        self._row = row

    def filter(self, *_a, **_k):
        return self

    def first(self):
        return self._row


class _FakeSession:
    def __init__(self, row):
        self.row = row
        self.committed = False

    def query(self, _model):
        return _FakeQuery(self.row)

    def commit(self):
        self.committed = True

    def rollback(self):
        raise AssertionError("rollback")


def test_persist_playout_anchor_writes_item_clock() -> None:
    stream = object.__new__(ChannelStream)
    stream.channel_id = 25
    stream.channel_number = "1998"
    stream._playout_start_time = datetime(2026, 11, 25, 22, 2, 40)
    stream._current_item_start_time = datetime(2026, 12, 3, 2, 0, 0)
    row = SimpleNamespace(
        playout_start_time=None,
        last_item_index=None,
        last_position_update=None,
        current_item_start_time=datetime(2026, 1, 15, 0, 0, 0),
        elapsed_seconds_in_item=490,
        last_item_media_id=None,
    )
    db = _FakeSession(row)
    stream._persist_playout_anchor(db, 226, media_id=42)
    assert db.committed is True
    assert row.playout_start_time == stream._playout_start_time
    assert row.last_item_index == 226
    assert row.current_item_start_time == stream._current_item_start_time
    assert row.elapsed_seconds_in_item >= 0
    assert row.last_item_media_id == 42
    assert row.last_position_update >= stream._current_item_start_time - timedelta(days=1)
