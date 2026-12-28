# Tunarr Remote Streams add-on

The Tunarr Remote Streams add-on publishes StreamTV channels into
[Tunarr](https://github.com/chrisbenincasa/tunarr). Tunarr then does the
encoding and serves Plex as an HDHomeRun tuner, while StreamTV keeps owning the
channel library, the schedules and the YouTube cache.

The add-on is optional. StreamTV's own HDHomeRun and IPTV outputs work as before
when it is unused.

## How it fits together

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#d1fae5","primaryTextColor":"#064e3b","primaryBorderColor":"#047857","lineColor":"#334155","secondaryColor":"#dbeafe","tertiaryColor":"#ffedd5","fontFamily":"ui-sans-serif"}}}%%
flowchart LR
    PLEX["Plex Live TV"]
    TUNARR["Tunarr :8000"]
    STV["StreamTV :8410<br/>Tunarr add-on"]
    DB[("SQLite + schedules")]
    RELAY["Archive relay :8412"]
    HEADERS[("Header cache")]
    WRAP["tunarr-yt-dlp wrapper"]
    YTCACHE[("YouTube cache")]
    LEDGER[("Shared YouTube ledger")]
    ARCHIVE["archive.org"]
    YT["YouTube"]

    PLEX -->|tune| TUNARR
    PLEX -->|guide| STV
    STV -->|fetch guide| TUNARR
    DB --> STV
    STV -->|publish programs| TUNARR
    TUNARR -->|Archive items| RELAY
    TUNARR -->|YouTube items| WRAP
    WRAP -->|cached file| RELAY
    WRAP -->|resolve| YT
    WRAP --> LEDGER
    STV --> LEDGER
    RELAY --> HEADERS
    RELAY --> YTCACHE
    RELAY -->|media bytes| ARCHIVE
    classDef client fill:#dbeafe,stroke:#1d4ed8,color:#1e3a8a,stroke-width:1.5px
    classDef core fill:#d1fae5,stroke:#047857,color:#064e3b,stroke-width:1.5px
    classDef source fill:#ffedd5,stroke:#c2410c,color:#7c2d12,stroke-width:1.5px
    classDef store fill:#e2e8f0,stroke:#475569,color:#0f172a,stroke-width:1.5px
    class PLEX,TUNARR client
    class STV,RELAY core
    class WRAP,ARCHIVE,YT source
    class DB,HEADERS,YTCACHE,LEDGER store
```

| Part | Where | Job |
|------|-------|-----|
| Add-on | `streamtv/addons/tunarr_remote.py` | Builds lineups, publishes them to Tunarr, keeps them in sync, serves the guide |
| API | `streamtv/api/addons.py` | `/api/addons/tunarr-remote/*` |
| Settings page | `/settings/tunarr-remote` | Status, channel list, dry run and publish |
| Relay | `streamtv/addons/archive_relay.py` | Separate service on `127.0.0.1:8412` for Archive files and cached YouTube files |
| yt-dlp wrapper | `scripts/tunarr_yt_dlp.py` | Resolves YouTube for Tunarr inside the shared hourly limit |
| Installer | `scripts/install_tunarr_addon.py` | Sets up the relay LaunchAgent, the wrapper and a Tunarr profile |

## Requirements

- Tunarr 2026.12.1 or later on the same Mac as StreamTV. The relay listens on
  loopback only.
- `ffmpeg-full` from Homebrew for Tunarr (`brew install ffmpeg-full`).
- Channels whose items are all Archive.org or YouTube. A channel with any other
  source is refused and reported.
- A schedule file for each channel.
- Cookie files set in `archive_org.cookies_file` and `youtube.cookies_file` for
  login-required content. The relay reads only the Archive cookie file.
- The `certifi` CA bundle from `requirements.txt`. The installer checks it and
  installs it when missing. See [HTTPS certificates](First-Run-Setup#https-certificates-ca-bundle).

## Install

Run the installer with the same Python that runs StreamTV. Without `--apply` it
only prints what it would write.

```bash
./venv/bin/python scripts/install_tunarr_addon.py
./venv/bin/python scripts/install_tunarr_addon.py --apply --ffmpeg-dir /opt/homebrew/opt/ffmpeg-full/bin
```

`--apply` first makes sure HTTPS certificates are available, then does four
things:

1. Installs the LaunchAgent `com.streamtv.archive-relay` and waits for
   `http://127.0.0.1:8412/health`.
2. Writes `scripts/tunarr_yt_dlp.json` from `config.yaml` and creates the
   launcher `~/bin/tunarr-yt-dlp`.
3. Points Tunarr's yt-dlp setting at that launcher and checks that Tunarr can
   run it.
4. Creates the Tunarr transcode profile `StreamTV 1080p VideoToolbox` (H.264
   1080p at 6000 kbps, AAC, still error screen with
   silent audio) by copying an existing VideoToolbox profile.

| Option | Default | Meaning |
|--------|---------|---------|
| `--apply` | off | Make the changes |
| `--tunarr-url` | `http://127.0.0.1:8000` | Tunarr address |
| `--cap-gb` | `10` | Size limit of the relay header cache |
| `--ffmpeg-dir` | unchanged | Folder with the `ffmpeg` and `ffprobe` Tunarr should use |
| `--bin-dir` | `~/bin` | Where the `tunarr-yt-dlp` launcher goes |
| `--uninstall` | off | Stop and remove the relay LaunchAgent; caches and state stay |

Restart StreamTV after updating the code so the add-on routes and sync loop load.

## Publish channels

Open **Settings → Tunarr Remote Streams**, select a few channels and click
**Dry-run selected / all**. The dry run builds each lineup and lists item
counts, missing durations, unsupported sources and errors. It writes nothing to
Tunarr. With no channel selected, every enabled channel is included.

Click **Publish selected / all** to create the channels in Tunarr. The same
works through the API:

```bash
curl -X POST http://127.0.0.1:8410/api/addons/tunarr-remote/sync \
  -H 'Content-Type: application/json' \
  -d '{"channel_numbers": ["80"], "dry_run": false}'
```

New Tunarr channels are named `StreamTV <number> <name>`, belong to the group
`StreamTV`, use the `hls` stream mode with the etv-next engine and start from the
StreamTV playout anchor, so the guide lines up with StreamTV's schedule.

### Ownership and safety

- The add-on finds a channel by its saved Tunarr ID first, then by number. A
  channel you renumber in Tunarr stays linked.
- It only changes channels it created. A Tunarr channel with the same number
  that belongs to you is left alone and reported as
  `was not created by StreamTV; left unchanged`. This check runs on publish;
  the dry run does not report it.
- Republishing keeps the stream mode and transcode profile you chose in Tunarr.
- One failing channel does not stop the others.
- When an item's URL changes, its existing Tunarr program is updated in place.

### What each item becomes

| Item | Tunarr provider | URL Tunarr opens |
|------|-----------------|------------------|
| Archive `.mp4` / `.m4v` | `raw` | `http://127.0.0.1:8412/item/<id>` |
| Login-required Archive file, any format | `raw` | `http://127.0.0.1:8412/item/<id>` |
| Other public Archive formats | `raw` | The Archive.org download URL |
| YouTube | `yt-dlp` | The YouTube watch URL, resolved by the wrapper |
| Item with no known duration | none | A flex gap of the guide's length |

Archive `details` links are turned into `download` links. A link to a whole
Archive item is resolved to its main video file from the item metadata.

## Guide for Plex

Add Tunarr to Plex as the DVR device and use this XMLTV guide:

```text
http://127.0.0.1:8410/api/addons/tunarr-remote/xmltv.xml
```

The add-on fetches Tunarr's guide and rewrites the IDs of decimal channels such
as `2024.2`, which Tunarr otherwise emits in a form Plex cannot map. If Plex
runs on another machine, replace `127.0.0.1` with the StreamTV host address.
The endpoint returns 502 when Tunarr is unreachable.

## Keeping channels in sync

StreamTV starts a background sync loop at startup. It does nothing until at
least one channel has been published.

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#d1fae5","primaryTextColor":"#064e3b","primaryBorderColor":"#047857","lineColor":"#334155","secondaryColor":"#dbeafe","tertiaryColor":"#ffedd5","fontFamily":"ui-sans-serif"}}}%%
flowchart TD
    TICK["Every 60s"] --> KEY{"Schedule, anchor or<br/>playlist rows changed?"}
    KEY -->|no| PRIME["Refresh relay item list"]
    KEY -->|yes| BUILD["Rebuild lineup"]
    FULL["Every 15 min"] --> BUILD
    BUILD --> FP{"Lineup differs?"}
    FP -->|no| PRIME
    FP -->|yes| BUSY{"Channel being watched?"}
    BUSY -->|yes| LATER["Skip until a later pass"]
    BUSY -->|no| PUB["Republish channel"]
    classDef core fill:#d1fae5,stroke:#047857,color:#064e3b,stroke-width:1.5px
    classDef store fill:#e2e8f0,stroke:#475569,color:#0f172a,stroke-width:1.5px
    classDef warn fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d,stroke-width:1.5px
    class TICK,PRIME,BUILD,FULL,FP,BUSY,PUB core
    class KEY store
    class LATER warn
```

- Every 60 seconds the loop compares a cheap signature of the schedule file,
  the playout anchor and the channel's playlist rows.
- Every 15 minutes it rebuilds every published lineup to catch edits the
  signature misses, such as collection changes.
- Channels with an open Tunarr session are skipped and picked up later.
- The work runs in a worker thread, so StreamTV keeps answering requests.

## Archive relay

The relay is its own process. It reads its item list from
`data/addons/tunarr_relay_items.json`, so restarting or updating StreamTV does
not interrupt playback.

| Endpoint | Returns |
|----------|---------|
| `GET /health` | `{"ok": true, "items": N, "header_cache_bytes": N}` |
| `GET/HEAD /item/<media_item_id>` | The Archive file, with byte-range support |
| `GET/HEAD /youtube/<video_id>.mp4` | The cached YouTube file |

```mermaid
%%{init: {"theme":"base","themeVariables":{"actorBkg":"#dbeafe","actorBorder":"#1d4ed8","actorTextColor":"#1e3a8a","actorLineColor":"#64748b","signalColor":"#0f766e","signalTextColor":"#134e4a","noteBkgColor":"#fef9c3","noteBorderColor":"#a16207","noteTextColor":"#713f12","activationBkgColor":"#d1fae5","activationBorderColor":"#047857","sequenceNumberColor":"#ffffff"}}}%%
sequenceDiagram
    participant T as Tunarr
    participant R as Archive relay
    participant C as Header cache
    participant A as archive.org
    T->>R: GET /item/123 (Range)
    R->>C: read MP4 index
    C-->>R: index bytes
    R-->>T: index from disk
    R->>A: Range request for media
    A-->>R: media bytes
    Note over R,A: On a drop, re-resolve and resume at the same byte
    R-->>T: media bytes
```

- **Header cache.** The MP4 index (`moov`) is stored in
  `<cache_directory>/archive_headers`. Long files can carry indexes of tens of
  megabytes, and serving them from disk removes the slowest part of a tune.
  Indexes over 128 MiB are treated as malformed and not cached. The cache is
  capped at 10 GB by default and evicts the least recently used entries.
- **Primer.** Every 5 minutes the relay prefetches indexes for items on air or
  starting within 2 hours. On-air items go first, then items over 2 hours long.
  It also caches the first 4 MiB of media, which players read while probing,
  and keeps on-air indexes in memory. It waits 30 seconds after a tune starts
  so the tune gets the disk and network.
- **Slow Archive servers.** Some Archive servers limit each connection to about
  100 KiB/s. When one connection cannot keep up with a file's bitrate, the relay
  reads up to 16 byte ranges at once and sends them in order. The primer checks
  the servers of on-air items ahead of time.
- **Mislabeled files.** A `.mp4` that is really MPEG-TS still plays through the
  relay; its start and end are cached for probing.
- **One source per item.** The relay uses Archive's `.ia.mp4` copy when it has
  the same length, resolution, codec and size as the original, or when
  StreamTV's derivative check already approved it. The choice is kept for 7
  days. If the copy cannot be opened, the relay falls back to the original.
- **Resume.** A dropped Archive connection is reopened at the same byte up to
  four times.
- **Cookies.** Archive cookies are sent only to `archive.org` hosts, and
  redirects are followed by hand so they never leak elsewhere.
- **Cleaned clips.** Clips of 5 minutes or less are copied locally with H.264
  caption data (SEI) removed, because malformed captions make the VideoToolbox
  encoder fail. The video is otherwise unchanged. Copies live in
  `<cache_directory>/archive_clean`, capped at 2 GiB. A stream that started on
  the original keeps using it.
- A failed fetch returns 502 and never marks an item as dead.

The relay log is `~/Library/Logs/StreamTV/archive-relay.log`.

```bash
python -m streamtv.addons.archive_relay --tree . --port 8412 --cap-gb 10
```

## YouTube through Tunarr

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#d1fae5","primaryTextColor":"#064e3b","primaryBorderColor":"#047857","lineColor":"#334155","secondaryColor":"#dbeafe","tertiaryColor":"#ffedd5","fontFamily":"ui-sans-serif"}}}%%
flowchart TD
    REQ["Tunarr asks for a YouTube URL"] --> CACHED{"In YouTube cache?"}
    CACHED -->|yes| LOCAL["Relay URL for the local file"]
    CACHED -->|no| REUSE{"Saved URL still valid?"}
    REUSE -->|yes| SAME["Reuse saved URL"]
    REUSE -->|no| LIMIT{"Cool-down or hourly limit?"}
    LIMIT -->|yes| STOP["Refuse request"]
    LIMIT -->|no| RESOLVE["yt-dlp with StreamTV clients and cookies"]
    RESOLVE --> SAVE["Save URL until it expires"]
    classDef core fill:#d1fae5,stroke:#047857,color:#064e3b,stroke-width:1.5px
    classDef source fill:#ffedd5,stroke:#c2410c,color:#7c2d12,stroke-width:1.5px
    classDef store fill:#e2e8f0,stroke:#475569,color:#0f172a,stroke-width:1.5px
    classDef warn fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d,stroke-width:1.5px
    class REUSE,SAME,SAVE core
    class REQ source
    class CACHED,LOCAL,RESOLVE store
    class LIMIT,STOP warn
```

- Cached files play from `<cache_directory>/youtube` through the relay and cost
  no YouTube request.
- A new YouTube resolve waits 12 seconds after the previous download or resolve.
- Resolved stream URLs are reused until 10 minutes before they expire, after a
  one-byte check that they still answer.
- Each new resolve takes a slot in the shared ledger described in
  [YouTube request budget](YouTube-Request-Budget).
- yt-dlp gets a private copy of the cookie file, so it never rewrites the
  original.
- While a channel is being watched, the sync loop resolves the next uncached
  YouTube item due within 15 minutes. It skips this when the background share
  of the budget is used up and waits 10 minutes before retrying the same video.

Wrapper settings in `scripts/tunarr_yt_dlp.json`:

| Key | Meaning |
|-----|---------|
| `tree` | StreamTV folder |
| `python`, `site_packages` | Interpreter and packages used for `python -m yt_dlp` |
| `youtube_cache_dir` | Folder of cached YouTube files |
| `relay_base` | Relay address |
| `streamtv_base` | StreamTV address for the fallback item proxy |
| `max_requests_per_hour` | Hourly YouTube limit |
| `player_clients` | yt-dlp player clients |
| `format_selector` | yt-dlp format string |
| `js_runtime`, `remote_components` | Challenge solving (Deno and EJS) |
| `ffmpeg_location` | FFmpeg for yt-dlp |
| `cookie_file` | YouTube cookie file |

Re-run the installer after changing the cache folder, the YouTube limit or the
player clients, because these values are copied into that file.

## API

| Method and path | Purpose |
|-----------------|---------|
| `GET /api/addons/tunarr-remote/status?tunarr_url=` | Tunarr reachability, mode, mappings, guide URL, last sync |
| `GET /api/addons/tunarr-remote/channels?enabled_only=true` | StreamTV channels and whether each is published |
| `POST /api/addons/tunarr-remote/sync` | Dry-run or publish channels |
| `GET /api/addons/tunarr-remote/xmltv.xml` | Corrected Tunarr guide |
| `GET/HEAD /api/addons/tunarr-remote/item/{id}` | Loopback-only proxy for login-required Archive files |

`POST /sync` body:

| Field | Default | Meaning |
|-------|---------|---------|
| `tunarr_url` | `http://127.0.0.1:8000` | Tunarr address |
| `channel_numbers` | all enabled | List of StreamTV channel numbers |
| `dry_run` | `true` | Set `false` to publish |
| `mode` | `origin` | `origin` publishes each item; `live` publishes the StreamTV channel stream |
| `use_lan_url` | `false` | In `live` mode, use `server.base_url` instead of loopback |

When `security.api_key_required` is on, send the key with `POST /sync`.

## Live mode

`mode: "live"` gives each Tunarr channel one live program that plays
StreamTV's `/iptv/channel/<number>.ts`. Use it for channels the origin mode
cannot publish. Saving live mode pauses the background sync loop for every
channel until an origin publish sets the mode back.

## Settings

| Variable | Default | Effect |
|----------|---------|--------|
| `STREAMTV_TUNARR_PROFILE` | `StreamTV 1080p VideoToolbox` | Transcode profile for new channels; falls back to any VideoToolbox profile, then Tunarr's default |
| `STREAMTV_TUNARR_RELAY` | `1` | `0` publishes Archive URLs directly; login-required files then go through the wrapper |
| `STREAMTV_TUNARR_YTDLP` | `scripts/tunarr_yt_dlp.py` | Wrapper used for prefetching |
| `STREAMTV_RELAY_PORT` | `8412` | Relay listen port (the add-on always publishes 8412) |
| `STREAMTV_RELAY_CAP_GB` | `10` | Relay header cache cap |
| `STREAMTV_TREE` | current folder | StreamTV folder used by the relay and the `tunarr-yt-dlp` launcher when none is configured |
| `STREAMTV_LOG_DIR` | `~/Library/Logs/StreamTV` | Log folder for StreamTV and the relay |

With the relay off, the wrapper sends login-required files to StreamTV's
`/api/addons/tunarr-remote/item/<id>` proxy. Cached YouTube files still need the
relay service.

## Files

| Path | Contents |
|------|----------|
| `data/addons/tunarr_remote_state.json` | Mappings between StreamTV and Tunarr channels |
| `data/addons/tunarr_relay_items.json` | Item list read by the relay |
| `data/addons/tunarr_relay_sources.json` | Chosen Archive source per item |
| `data/addons/tunarr_archive_access.json` | Whether each Archive URL needs a login |
| `data/addons/tunarr_archive_files.json` | Resolved files for whole-item Archive links |
| `data/addons/tunarr_gated_items.json` | Login-required Archive URLs |
| `data/addons/tunarr_youtube_urls.json` | Reusable YouTube stream URLs |
| `data/addons/tunarr_youtube_prefetch.json` | Recently prefetched videos |
| `data/addons/tunarr_youtube_cookies.txt` | Private cookie copy for yt-dlp (account 1) |
| `data/addons/tunarr_youtube_fallback_cookies.txt` | Private cookie copy for the fallback YouTube account |
| `<cache_directory>/archive_headers` | Cached MP4 indexes |
| `<cache_directory>/archive_clean` | Cleaned short clips |

`scripts/heal_streamtv_ssd_cache.py` leaves `archive_headers`, `archive_clean`,
`tunarr-segments` and the Archive probe and derivative sidecars alone and does
not count them against the media cache cap. Point Tunarr's transcode directory at `<cache_directory>/tunarr-segments`
to keep live segments off the internal disk.
`scripts/heal_stalled_ffmpeg.py` never stops an FFmpeg process started by Tunarr.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| `Tunarr is unreachable` | Tunarr is running on the configured address |
| `was not created by StreamTV` | Another Tunarr channel uses that number; renumber one of them |
| `No schedule file for channel` | Create `schedules/<number>.yml` |
| `on-air items are not Archive or YouTube` | Remove those items or use live mode |
| Archive channels fail to start | `curl http://127.0.0.1:8412/health`; read `archive-relay.log` |
| `CERTIFICATE_VERIFY_FAILED` in `archive-relay.log` | Run `./venv/bin/python -m streamtv.utils.ca_bundle`; see [HTTPS certificates](First-Run-Setup#https-certificates-ca-bundle) |
| Relay returns `unknown item` | Republish the channel so the relay item list is rewritten |
| Relay returns `archive unavailable` | Archive.org is unreachable or the cookie file expired |
| Several channels tune slowly at once | Check disk activity on the cache volume; on a slow USB drive set `cache.download_strategy.max_concurrent_downloads: 1` |
| YouTube channels fail | Run `~/bin/tunarr-yt-dlp -g -- <url>` and read the error; check the budget |
| Decimal channels missing from the Plex guide | Plex must use the add-on guide URL |
| Playback runs ahead of the guide | Tunarr's encoder works ahead of real time |
| A pause shortly after a tune | Tunarr encodes an initial burst, then restarts its encoder at real-time speed |

## Remove

1. Delete the `StreamTV` channels in Tunarr.
2. `./venv/bin/python scripts/install_tunarr_addon.py --uninstall`
3. Clear Tunarr's yt-dlp path and delete `~/bin/tunarr-yt-dlp`,
   `scripts/tunarr_yt_dlp.json` and `data/addons/`.

Canonical: [TUNARR_REMOTE_ADDON.md](https://github.com/roto31/StreamTV/blob/main/docs/guides/TUNARR_REMOTE_ADDON.md)
