"""Verified Archive derivative selection: decision rules and tune-path safety."""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

from streamtv.utils import archive_derivative as ad
from streamtv.validation.playout_guards import validate_archive_stream_urls

IDENT = "cmt-1993"
FILE = "CMT1993.mp4"
URL = f"https://archive.org/download/{IDENT}/{FILE}"
NOW = 1_000_000.0


def _files(*, oh=404, dh=404, delta=0.02, with_derivative=True, fmt=ad.DERIVATIVE_FORMAT):
    files = {FILE: {"name": FILE, "source": "original", "format": "MPEG4",
                    "width": "720", "height": str(oh), "length": "1000.00"}}
    if with_derivative:
        files["CMT1993.ia.mp4"] = {"name": "CMT1993.ia.mp4", "source": "derivative", "format": fmt,
                                   "original": FILE, "width": "716", "height": str(dh),
                                   "length": f"{1000 + delta:.2f}"}
    return files


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ad, "sidecar_path", lambda i, f: tmp_path / i / f"{f}.json")
    monkeypatch.setenv(ad.ENV_DERIVATIVE, "1")
    ad._PINS.clear()
    ad._VERIFIED.clear()
    ad._EMPTY.clear()


@pytest.mark.parametrize(
    ("kwargs", "use", "reason"),
    [
        ({}, True, ad.REASON_USE),
        ({"oh": 720, "dh": 720}, False, ad.REASON_HD_ORIGINAL),
        ({"oh": 1080, "dh": 480}, False, ad.REASON_HD_ORIGINAL),
        ({"delta": -2.5}, False, ad.REASON_DURATION),
        ({"delta": -4112.9}, False, ad.REASON_DURATION),
        ({"dh": 360}, False, ad.REASON_SMALLER),
        ({"with_derivative": False}, False, ad.REASON_NO_DERIVATIVE),
        ({"fmt": "Other"}, False, ad.REASON_NO_DERIVATIVE),
    ],
)
def test_decision_rules(kwargs, use, reason) -> None:
    d = ad.decide_from_metadata(IDENT, FILE, _files(**kwargs), now=NOW)
    assert (d.use_derivative, d.reason) == (use, reason)


def test_decision_original_missing_and_case_insensitive() -> None:
    assert ad.decide_from_metadata(IDENT, "nope.mp4", _files(), now=NOW).reason == ad.REASON_ORIGINAL_MISSING
    assert ad.decide_from_metadata(IDENT, FILE.lower(), _files(), now=NOW).use_derivative


@pytest.mark.parametrize(
    "url",
    [
        URL,
        f"https://archive.org/details/{IDENT}/{FILE}",
        f"https://dn1.us.archive.org/0/items/{IDENT}/{FILE}",
    ],
)
def test_derivative_url_forms(url: str) -> None:
    out = ad.derivative_url(url, "CMT1993.ia.mp4")
    assert out is not None and out.endswith("/CMT1993.ia.mp4")
    assert out.split("CMT1993")[0] == url.split("CMT1993")[0]


def test_derivative_url_keeps_subdir_and_encodes() -> None:
    url = "https://archive.org/download/x/Season%2001/My%20Show.mp4"
    assert ad.derivative_url(url, "Season 01/My Show.ia.mp4") == (
        "https://archive.org/download/x/Season%2001/My%20Show.ia.mp4"
    )


def test_resolve_never_touches_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a, **_k):
        raise AssertionError("network on tune path")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    assert ad.resolve(URL, "s1", now=NOW).endswith("CMT1993.ia.mp4")
    assert ad.resolve(URL.replace(IDENT, "other"), "s2", now=NOW).endswith("/other/CMT1993.mp4")


def test_cold_stale_and_flag_off_use_original(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ad.resolve(URL, "cold", now=NOW) == URL
    ad.release(URL)
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    assert ad.resolve(URL, "stale", now=NOW + ad.DECISION_TTL_SEC + 1) == URL
    ad.release(URL)
    monkeypatch.setenv(ad.ENV_DERIVATIVE, "0")
    assert ad.resolve(URL, "off", now=NOW) == URL
    assert ad._PINS == {}  # flag off keeps no state at all


def test_flag_off_and_non_archive_and_derivative_urls_are_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    other = "https://example.com/video.mp4"
    der = f"https://archive.org/download/{IDENT}/CMT1993.ia.mp4"
    assert ad.resolve(other) == other and ad.resolve(der) == der
    monkeypatch.setenv(ad.ENV_DERIVATIVE, "0")
    assert ad.resolve(URL) == URL and ad._PINS == {}


def test_pin_is_per_item_not_per_source_id() -> None:
    assert ad.resolve(URL, "a", now=NOW) == URL
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    assert ad.resolve(URL, "different-source-id", now=NOW) == URL  # prime/tune/hold all agree


def test_verified_ref_and_release_scope() -> None:
    other = "Other.mp4"
    files = _files()
    files[other] = {**files[FILE], "name": other}
    files["Other.ia.mp4"] = {**files["CMT1993.ia.mp4"], "name": "Other.ia.mp4", "original": other}
    ad.store(ad.decide_from_metadata(IDENT, FILE, files, now=NOW))
    ad.store(ad.decide_from_metadata(IDENT, other, files, now=NOW))
    other_url = URL.replace(FILE, other)
    assert ad.resolve(URL, now=NOW).endswith("CMT1993.ia.mp4") and ad.resolve(other_url, now=NOW).endswith("Other.ia.mp4")
    der = f"https://archive.org/download/{IDENT}/CMT1993.ia.mp4"
    assert ad.is_verified_ref(der)
    assert ad.is_verified_ref(f"/cache/archive_org/{IDENT}/CMT1993.ia.mp4.part")
    assert not ad.is_verified_ref(f"https://archive.org/download/{IDENT}/Unverified.ia.mp4")
    ad.release(URL)
    assert not ad.is_verified_ref(der) and ad.is_verified_ref(f"https://archive.org/download/{IDENT}/Other.ia.mp4")


def test_playback_view_is_read_only_and_none_when_original() -> None:
    from types import SimpleNamespace

    from streamtv.database.models import StreamSource

    item = SimpleNamespace(url=URL, source=StreamSource.ARCHIVE_ORG, source_id="s", title="t")
    assert ad.playback_view(item) is None  # cold -> original
    ad.release(URL)
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=time_now()))
    view = ad.playback_view(item)
    assert view is not None and view.url.endswith("CMT1993.ia.mp4") and view.title == "t"
    assert view.derivative_original_url == URL and item.url == URL
    with pytest.raises(AttributeError):
        view.url = "x"
    yt = SimpleNamespace(url="https://youtube.com/watch?v=1", source=StreamSource.YOUTUBE)
    assert ad.playback_view(yt) is None


def test_fall_back_once_leaves_no_record_and_empties_escalate() -> None:
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    assert ad.resolve(URL, now=NOW).endswith("CMT1993.ia.mp4")
    assert ad.fall_back_once(URL, now=NOW) == URL and ad.resolve(URL, now=NOW) == URL
    assert ad.load(URL, now=NOW).use_derivative  # no persisted failure
    assert ad.note_empty(URL) == 1 and ad.note_empty(URL) == 2


def test_pin_blocks_mid_item_switch_until_release() -> None:
    assert ad.resolve(URL, "s1", now=NOW) == URL  # cold -> original, pinned
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))  # decision arrives later
    assert ad.resolve(URL, "s1", now=NOW + 5) == URL  # still pinned
    assert ad.program_geometry(URL, "s1", now=NOW + 5) is None  # pinned original -> normal probe path
    ad.release(URL, "s1")
    assert ad.resolve(URL, "s1", now=NOW + 10).endswith("CMT1993.ia.mp4")
    assert ad.program_geometry(URL, "s1", now=NOW + 10) == (716, 404)


def test_fall_back_is_one_way_and_blocks_retry() -> None:
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=NOW))
    assert ad.resolve(URL, "s1", now=NOW).endswith("CMT1993.ia.mp4")
    assert ad.fall_back_to_original(URL, "s1", now=NOW + 1) == URL
    assert ad.resolve(URL, "s1", now=NOW + 2) == URL
    ad.release(URL, "s1")
    assert ad.resolve(URL, "s1", now=NOW + 3) == URL  # failed decision, not re-selected
    assert ad.load(URL, now=NOW + 3).reason == ad.REASON_FAILED
    assert ad.load(URL, now=NOW + ad.FAILED_TTL_SEC + 5) is None  # eventually retried


def test_compute_failures_keep_original() -> None:
    def fail(_ident: str):
        raise OSError("timeout")

    d = ad.compute(URL, fetch=fail, now=NOW)
    assert (d.use_derivative, d.reason, d.ttl_sec) == (False, ad.REASON_UNCERTAIN, ad.UNCERTAIN_TTL_SEC)
    d = ad.compute(URL, fetch=lambda _i: _files(), reachable=lambda _u: False, now=NOW)
    assert (d.use_derivative, d.reason) == (False, ad.REASON_UNREACHABLE)
    d = ad.compute(URL, fetch=lambda _i: _files(), reachable=lambda _u: True, now=NOW)
    assert d.use_derivative and ad.load(URL, now=NOW).use_derivative


def test_ia_mp4_still_rejected_in_yaml_streams() -> None:
    report = validate_archive_stream_urls(
        [{"source": "archive", "id": "a", "url": f"https://archive.org/download/{IDENT}/CMT1993.ia.mp4"}]
    )
    assert not report.ok


def test_long_filenames_get_short_sidecar_names(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(ad.config.cache, "cache_directory", str(tmp_path))
    long_a = "A" * 300 + ".mp4"
    long_b = "A" * 300 + "B.mp4"
    pa, pb = ad.sidecar_path("x", long_a), ad.sidecar_path("x", long_b)
    assert len(pa.name.encode()) < 255 and pa != pb
    assert ad.store(ad.decide_from_metadata("x", long_a, {long_a: {"name": long_a, "height": "480", "width": "640"}}, now=NOW))


# ---- streamer wrapper (STREAMTV_ARCHIVE_DERIVATIVE) -------------------------------------

import asyncio  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from streamtv.database.models import StreamSource  # noqa: E402
from streamtv.streaming.mpegts_streamer import MPEGTSStreamer  # noqa: E402


def _item() -> SimpleNamespace:
    return SimpleNamespace(url=URL, source=StreamSource.ARCHIVE_ORG, source_id="sid", title="CMT1993")


def _drain(gen):
    async def run():
        out, err = [], None
        try:
            async for c in gen:
                out.append(c)
        except Exception as exc:  # noqa: BLE001
            err = exc
        return out, err

    return asyncio.run(run())


def _streamer(monkeypatch: pytest.MonkeyPatch, behaviours: dict[str, object]) -> tuple[MPEGTSStreamer, list[str]]:
    s = MPEGTSStreamer.__new__(MPEGTSStreamer)
    calls: list[str] = []

    async def core(item, channel, allow, **_kw):
        calls.append(item.url)
        how = behaviours["derivative" if item.url.endswith(".ia.mp4") else "original"]
        if how == "ok":
            yield b"x"
        elif how == "empty":
            return
        elif how == "boom":
            raise RuntimeError("ffmpeg died")
        elif how == "bytes_then_boom":
            yield b"x"
            raise RuntimeError("stall")

    async def no_discard(_item):
        return None

    monkeypatch.setattr(MPEGTSStreamer, "_stream_single_item_core", lambda self, *a, **k: core(*a, **k))
    monkeypatch.setattr(MPEGTSStreamer, "_discard_derivative_ring", lambda self, i: no_discard(i))
    return s, calls


def _arm() -> None:
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=time_now()))


def time_now() -> float:
    import time

    return time.time()


def test_wrapper_flag_off_returns_core_generator_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ad.ENV_DERIVATIVE, "0")
    sentinel = object()
    monkeypatch.setattr(MPEGTSStreamer, "_stream_single_item_core", lambda self, *a, **k: sentinel)
    assert MPEGTSStreamer.__new__(MPEGTSStreamer)._stream_single_item(_item(), "1985") is sentinel


def test_wrapper_streams_derivative_then_releases(monkeypatch: pytest.MonkeyPatch) -> None:
    _arm()
    s, calls = _streamer(monkeypatch, {"derivative": "ok", "original": "ok"})
    out, err = _drain(s._stream_single_item(_item(), "1985"))
    assert (out, err) == ([b"x"], None) and calls == [calls[0]] and calls[0].endswith("CMT1993.ia.mp4")
    assert ad._PINS == {}


@pytest.mark.parametrize("how", ["empty", "boom"])
def test_wrapper_falls_back_before_first_byte(monkeypatch: pytest.MonkeyPatch, how: str) -> None:
    _arm()
    s, calls = _streamer(monkeypatch, {"derivative": how, "original": "ok"})
    out, err = _drain(s._stream_single_item(_item(), "1985"))
    assert (out, err) == ([b"x"], None)
    assert calls[0].endswith(".ia.mp4") and calls[1] == URL
    persisted = ad.load(URL).reason == ad.REASON_FAILED
    assert persisted == (how == "boom")  # a single silent empty is not persisted


def test_wrapper_repeated_empty_persists_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _arm()
    s, _calls = _streamer(monkeypatch, {"derivative": "empty", "original": "ok"})
    _drain(s._stream_single_item(_item(), "1985"))
    ad.store(ad.decide_from_metadata(IDENT, FILE, _files(), now=time_now()))  # next cycle re-armed
    _drain(s._stream_single_item(_item(), "1985"))
    assert ad.load(URL).reason == ad.REASON_FAILED


def test_wrapper_never_switches_after_bytes_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    _arm()
    s, calls = _streamer(monkeypatch, {"derivative": "bytes_then_boom", "original": "ok"})
    out, err = _drain(s._stream_single_item(_item(), "1985"))
    assert out == [b"x"] and isinstance(err, RuntimeError) and len(calls) == 1
    assert ad.load(URL).reason == ad.REASON_FAILED and ad.resolve(URL) == URL
