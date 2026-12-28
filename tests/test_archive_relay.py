"""Archive relay: ranges, header cache, resume, limits, source choice, cache cap."""

from __future__ import annotations

import json
import struct
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional

import pytest

from streamtv.addons import archive_relay as ar


def _atom(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


# ftyp, moov (index at front), then media.
FRONT = _atom(b"ftyp", b"isom") + _atom(b"moov", b"M" * 500) + _atom(b"mdat", bytes(range(256)) * 40)
# ftyp, media, then moov (index at end).
END = _atom(b"ftyp", b"isom") + _atom(b"mdat", bytes(range(256)) * 40) + _atom(b"moov", b"M" * 500)


class FakeArchive:
    """Range-capable origin that can drop the first media response midway."""

    def __init__(self, blob: bytes, drop_once: bool = False) -> None:
        self.blob = blob
        self.drop_once = drop_once
        self.requests: List[str] = []
        self.cookies: List[Optional[str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: object) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                rng = self.headers.get("Range") or "bytes=0-"
                outer.requests.append(rng)
                outer.cookies.append(self.headers.get("Cookie"))
                spec = rng.split("=", 1)[1]
                start_s, _, end_s = spec.partition("-")
                start = int(start_s or 0)
                end = int(end_s) if end_s else len(outer.blob) - 1
                body = outer.blob[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(outer.blob)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if outer.drop_once and not end_s:
                    outer.drop_once = False
                    self.wfile.write(body[:100])
                    self.close_connection = True
                    return
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/download/item/file.mp4"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def shutdown(self) -> None:
        self.server.shutdown()


class LocalFetcher(ar.ArchiveFetcher):
    """Talks to the fake origin; records nothing else."""

    def resolve(self, url: str) -> ar.UpstreamInfo:
        return ar.UpstreamInfo(final_url=url, size=len(self.blob), headers={})

    def __init__(self, blob: bytes) -> None:
        super().__init__(None)
        self.blob = blob


@pytest.fixture
def relay_factory(tmp_path: Path):
    servers = []

    def make(blob: bytes, drop_once: bool = False, cap: int = 10 * 1024 * 1024):
        origin = FakeArchive(blob, drop_once)
        items_path = tmp_path / "items.json"
        items_path.write_text(
            json.dumps({"items": {"7": {"url": "https://archive.org/download/item/file.mp4", "duration_sec": 60}}})
        )
        relay = ar.Relay(
            items=ar.ItemStore(items_path),
            cache=ar.HeaderCache(tmp_path / "headers", cap),
            fetcher=LocalFetcher(blob),
            chooser=ar.SourceChooser(tmp_path / "sources.json", lambda ident: None),
            youtube_dir=tmp_path / "youtube",
        )
        # Route every upstream read to the fake origin.
        real_resolve = relay.resolve

        def resolve(item: ar.RelayItem, source_url: str) -> ar.UpstreamInfo:
            info = real_resolve(item, source_url)
            return ar.UpstreamInfo(final_url=origin.url, size=info.size, headers={})

        relay.resolve = resolve  # type: ignore[method-assign]
        ar.RelayHandler.relay = relay
        server = ThreadingHTTPServer(("127.0.0.1", 0), ar.RelayHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.extend([origin, server])
        return relay, origin, f"http://127.0.0.1:{server.server_port}"

    yield make
    for srv in servers:
        srv.shutdown()


def _get(url: str, rng: Optional[str] = None):
    req = urllib.request.Request(url, headers={"Range": rng} if rng else {})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, resp.read(), dict(resp.headers)


@pytest.mark.parametrize("blob", [FRONT, END], ids=["index-front", "index-end"])
def test_full_and_range_reads_match_origin(relay_factory, blob: bytes) -> None:
    _, _, base = relay_factory(blob)
    status, body, headers = _get(base + "/item/7")
    assert status == 200 and body == blob
    status, body, headers = _get(base + "/item/7", "bytes=100-199")
    assert status == 206 and body == blob[100:200]
    assert headers["Content-Range"] == f"bytes 100-199/{len(blob)}"
    status, body, _ = _get(base + "/item/7", "bytes=-50")
    assert body == blob[-50:]


def test_second_open_reads_header_from_disk(relay_factory) -> None:
    relay, origin, base = relay_factory(FRONT)
    _get(base + "/item/7", "bytes=0-15")
    before = len(origin.requests)
    _, body, _ = _get(base + "/item/7", "bytes=0-15")
    assert body == FRONT[:16]
    assert len(origin.requests) == before  # served from the header cache
    assert relay.cache.size_bytes() > 0


def test_resume_after_drop_returns_exact_bytes(relay_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ar, "HEADER_PROBE_BYTES", 64)
    _, origin, base = relay_factory(END, drop_once=True)
    _, body, _ = _get(base + "/item/7")
    assert body == END
    assert origin.drop_once is False


def test_unknown_item_and_health(relay_factory) -> None:
    _, _, base = relay_factory(FRONT)
    with pytest.raises(urllib.error.HTTPError) as err:
        _get(base + "/item/99")
    assert err.value.code == 404
    status, body, _ = _get(base + "/health")
    assert status == 200 and json.loads(body)["ok"] is True


def test_youtube_file_served_with_ranges(relay_factory, tmp_path: Path) -> None:
    relay, _, base = relay_factory(FRONT)
    relay.youtube_dir.mkdir()
    (relay.youtube_dir / "abcdefghijk.mp4").write_bytes(b"0123456789")
    status, body, _ = _get(base + "/youtube/abcdefghijk.mp4", "bytes=2-5")
    assert status == 206 and body == b"2345"


def test_cookies_only_for_archive_hosts() -> None:
    fetcher = ar.ArchiveFetcher(lambda: "logged-in=secret")
    assert "Cookie" in fetcher._headers("https://ia800.us.archive.org/x")
    assert "Cookie" not in fetcher._headers("https://example.com/x")
    assert ar.is_archive_host("archive.org") and not ar.is_archive_host("archive.org.evil.test")


def test_item_store_ignores_non_archive_urls(tmp_path: Path) -> None:
    path = tmp_path / "items.json"
    path.write_text(json.dumps({"items": {"1": {"url": "https://example.com/a.mp4"}}}))
    assert ar.ItemStore(path).get(1) is None


def test_choose_source_rules() -> None:
    url = "https://archive.org/download/show/ep.mp4"
    orig = {"name": "ep.mp4", "size": "1000", "length": "60", "width": "1920", "height": "1080", "format": "h.264"}
    same = {"name": "ep.ia.mp4", "size": "1000", "length": "60", "width": "1920", "height": "1080", "format": "h.264 IA"}
    smaller = dict(same, size="600", height="480", width="640")
    chosen, reason = ar.choose_source(url, {"ep.mp4": orig, "ep.ia.mp4": same})
    assert reason == "derivative" and chosen.endswith("ep.ia.mp4")
    assert ar.choose_source(url, {"ep.mp4": orig, "ep.ia.mp4": smaller})[1] == "original"
    assert ar.choose_source(url, {"ep.mp4": orig, "ep.ia.mp4": smaller}, lambda u: True)[1] == "derivative"
    drift = dict(same, length="62")
    assert ar.choose_source(url, {"ep.mp4": orig, "ep.ia.mp4": drift})[1] == "original"
    assert ar.choose_source(url, {"ep.mp4": orig})[1] == "original"


def test_source_choice_is_sticky_and_uncertain_keeps_original(tmp_path: Path) -> None:
    calls: Dict[str, int] = {"n": 0}

    def fetch(ident: str):
        calls["n"] += 1
        return None

    chooser = ar.SourceChooser(tmp_path / "s.json", fetch)
    item = ar.RelayItem(1, "https://archive.org/download/show/ep.mp4", 60)
    assert chooser.source_for(item) == item.url
    assert chooser.source_for(item) == item.url
    assert calls["n"] == 2  # uncertain decisions are not remembered


def test_header_cache_cap_evicts_oldest(tmp_path: Path) -> None:
    cache = ar.HeaderCache(tmp_path, cap_bytes=2500)
    layout = ar.Mp4Layout(size=5000, spans=[(0, 999)])
    for key in ("a", "b", "c"):
        cache.store(key, layout, b"x" * 1000)
    assert cache.size_bytes() <= 2500
    assert cache.load("c") is not None


def test_parse_range() -> None:
    assert ar.parse_range(None, 100) is None
    assert ar.parse_range("bytes=10-", 100) == (10, 99)
    assert ar.parse_range("bytes=-10", 100) == (90, 99)
    assert ar.parse_range("bytes=200-", 100) == (-1, -1)


def test_header_walk_merges_atoms_and_ignores_malformed_files() -> None:
    blob = _atom(b"ftyp", b"isom") + _atom(b"moov", b"M" * 100) + bytes(16) + _atom(b"mdat", b"x" * 50)
    spans = ar.walk_mp4_header(lambda a, b: blob[a : b + 1], len(blob))
    assert spans == [(0, 12 + 108 - 1)]


def test_primer_only_fetches_items_airing_soon(relay_factory, tmp_path: Path) -> None:
    relay, _, _ = relay_factory(FRONT)
    (tmp_path / "items.json").write_text(
        json.dumps(
            {
                "items": {
                    "7": {"url": "https://archive.org/download/item/a.mp4", "duration_sec": 60, "prime": True},
                    "8": {"url": "https://archive.org/download/item/b.mp4", "duration_sec": 9000},
                }
            }
        )
    )
    relay.items = ar.ItemStore(tmp_path / "items.json")
    seen: List[int] = []
    real = relay.header

    def header(item: ar.RelayItem, remember: bool = True):
        seen.append(item.media_item_id)
        return real(item, remember)

    relay.header = header  # type: ignore[method-assign]
    assert ar.prime_once(relay) == 1
    assert seen == [7]


def test_slow_host_reads_in_parallel_and_keeps_byte_order(relay_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ar, "PARALLEL_CHUNK_BYTES", 1024)
    monkeypatch.setattr(ar, "FIRST_CHUNK_BYTES", 512)
    monkeypatch.setattr(ar, "HEADER_PROBE_BYTES", 64)
    relay, origin, base = relay_factory(END)
    relay.mark_slow(origin.url)
    _, body, _ = _get(base + "/item/7")
    assert body == END
    assert f"bytes={12 + 64}-{12 + 64 + 511}" in origin.requests


def test_non_mp4_file_caches_its_first_block(relay_factory) -> None:
    blob = b"\x47" + bytes(range(256)) * 20
    relay, origin, base = relay_factory(blob)
    _, body, _ = _get(base + "/item/7")
    assert body == blob
    before = len(origin.requests)
    _get(base + "/item/7", "bytes=0-15")
    assert len(origin.requests) == before
    assert relay.cache.size_bytes() > 0


@pytest.mark.parametrize("blob", [END, b"\x47" + bytes(range(256)) * 40], ids=["mp4", "mpegts"])
def test_primer_adds_probe_bytes(relay_factory, monkeypatch: pytest.MonkeyPatch, blob: bytes) -> None:
    monkeypatch.setattr(ar, "HEADER_PROBE_BYTES", 64)
    monkeypatch.setattr(ar, "PROBE_FRONT_BYTES", 2048)
    monkeypatch.setattr(ar, "PROBE_TAIL_BYTES", 256)
    relay, origin, base = relay_factory(blob)
    item = relay.items.get(7)
    assert item is not None
    primed = relay.header(item)
    assert primed is not None
    relay.add_probe_bytes(item, *primed)
    before = len(origin.requests)
    _, body, _ = _get(base + "/item/7", "bytes=0-1999")
    assert body == blob[:2000]
    _, tail, _ = _get(base + "/item/7", "bytes=-100")
    assert tail == blob[-100:]
    assert len(origin.requests) == before
    assert _get(base + "/item/7")[1] == blob


def test_fetcher_trusts_a_ca_bundle() -> None:
    handlers = [h for h in ar.ArchiveFetcher()._opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert handlers and handlers[0]._context.cert_store_stats()["x509_ca"] > 0
