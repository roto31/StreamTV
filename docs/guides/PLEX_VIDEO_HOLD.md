# Plex video hold (identity-preserving)

Apple TV / Plex Live TV cancels a tune when it does not see a **video** keyframe
within ~10 seconds. StreamTV’s MPEG-TS **null** keepalives (`PID 0x1FFF`, 8192
bytes) keep the HTTP socket open but do **not** count as video. This hold layer
emits a real **H.264 + AAC** MPEG-TS loop immediately, then splices to the
upstream StreamTV or external stream when it produces non-null TS packets.

## What stays the same

- StreamTV DeviceID, BaseURL (`:8410`), UDP **65001** discovery
- No new HDHomeRun device in Plex

## Components

| Piece | Role |
|-------|------|
| [`streamtv/tuners/video_hold.py`](../../streamtv/tuners/video_hold.py) | Hold mux: emit hold → splice → optional re-hold; YouTube wait-phase (`rehold=False`) |
| [`streamtv/main.py`](../../streamtv/main.py) `/auto/v*` | **YouTube wait-phase hold** when `STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=1` and `youtube_full_cache` + YouTube channel (**default off**). Full native re-hold only with `STREAMTV_PLEX_VIDEO_HOLD_NATIVE=1`. Archive CDN-first stays unwrapped unless listed in `STREAMTV_PLEX_VIDEO_HOLD_ARCHIVE_CHANNELS` (wait-phase, no re-hold; production `1984.2`; see [Layer C](ARCHIVE_PROBE_RETRY_KEEPALIVE.md#layer-c--non-faststart-slow-open-lesson-41c)). `/hdhomerun/auto/v*` is never wrapped. |
| `data/plex_hold.ts` | Pre-encoded 2s 1280×720 loop: YouTube wait-phase and 720p Archive items (gitignored; generate below) |
| `data/plex_hold_480.ts` | Pre-encoded 2s 640×480 High@L3.0 loop for SD Archive items (gitignored) |
| `scripts/generate_plex_hold_ts.sh` | Builds both hold files |
| `scripts/report_archive_hold_geometry.py` | Read-only: per Archive item, sidecar WxH and which hold (or skip) it gets |

## Archive hold geometry (Lesson 41c)

A hold whose SPS geometry differs from the program (720p hold → 480p Tape 1)
leaves Apple TV's decoder in a green/smeared melt after the splice. Allowlisted
Archive channels therefore pick the hold from the **on-air item's probe sidecar**
(`width`/`height`, written by `scripts/warm_archive_probe_cache.py`):

| Sidecar geometry | Hold |
|------------------|------|
| 640×480 | `data/plex_hold_480.ts` (`STREAMTV_PLEX_HOLD_ARCHIVE_TS` override) |
| 1280×720 | `data/plex_hold.ts` (`STREAMTV_PLEX_HOLD_TS` override) |
| anything else, no geometry, or hold file missing | **skip wrap** — null keepalives, no splice |

There is no fallback hold. Warm sidecars before allowlisting; the on-air item is
`ChannelPlaybackPosition.last_item_media_id`. The SSD cache healer never trims
`<cache>/archive_probe/`.

## SSD cache

- **StreamTV cache** uses `/Volumes/SSD Storage/StreamTV-media-cache` (`com.streamtv.ssd-cache-heal`, 30 GB cap, 15 GB free floor).
- **external HLS/transcode** must use `~/Library/Caches/streamtv-transcode`.

Set external → Settings → FFmpeg → Transcode directory, or edit
`~/Library/Preferences/external/settings.json` `settings.ffmpeg.transcodeDirectory`,
then restart external.app.

## Operator install

```bash
# 1) Hold assets (plex_hold.ts 720p + plex_hold_480.ts 480p)
bash scripts/generate_plex_hold_ts.sh

# 2) external SSD heal LaunchAgent

# 3) After streamtv/ changes: full kickstart (not soft deploy)
launchctl kickstart -k "gui/$(id -u)/com.streamtv"
```

Disable hold everywhere: `STREAMTV_PLEX_VIDEO_HOLD=0` in the StreamTV LaunchAgent env.

`/auto/v*` behavior:

| Mode | Env | Behavior |
|------|-----|----------|
| **YouTube wait-phase (opt-in)** | `STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=1` | When `youtube_full_cache` is on and the channel’s on-air/playlist is YouTube, emit hold until first non-null video, then **never re-hold**. Archive CDN-first channels are not wrapped. **Default is off** (`0`) — cold full-cache waits otherwise use null keepalives. |
| Full native re-hold | `STREAMTV_PLEX_VIDEO_HOLD_NATIVE=1` | Hold + re-hold on silence for all `/auto/v*` (risk: Archive copy-mode black freeze). Default **off**. |
| Off (default for YouTube wait) | `STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=0` (or unset) and native unset | Null keepalives only during waits (Plex may return to guide on long cold caches). |


Silence before re-hold (external / native full mode) defaults to **45s**. Override with
`STREAMTV_PLEX_HOLD_SILENCE_SEC`.

## Verify

```bash
# YouTube music channel: first bytes should be hold h264, not 8192-byte nulls
curl -s -m 8 -o /tmp/hold_probe.ts -w 'HTTP %{http_code} size=%{size_download}\n' \
  'http://127.0.0.1:8410/auto/v1987'
ffprobe -v error -show_entries stream=codec_type,codec_name -of default=nw=1 /tmp/hold_probe.ts

# Archive Magnum should stay CDN-first (no YouTube wait wrap)
curl -s -m 8 -o /tmp/arch_probe.ts -w 'HTTP %{http_code} size=%{size_download}\n' \
  'http://127.0.0.1:8410/auto/v80'

# SSD healer dry-run
```

**Pass (YouTube):** `size_download` ≫ 8192, `h264` + `aac` within ~2s; log
`video_hold: YouTube wait-phase wrap`. Apple TV cold tune stays on channel.
**Pass (Archive):** real program TS after brief keepalive; no wait-phase wrap log.
**Pass (allowlisted Archive, e.g. 1984.2):** TTFB < 1 s with hold h264/aac at the
program's geometry; log `video_hold: Archive wait-phase wrap … hold=640x480` then
`spliced to upstream (… rehold=False hold=640x480)`. A `wait-phase skip … — <reason>`
line means no matching hold (null keepalives only), never a mismatched splice.

**Pass (Issue 79):** soak the Archive tune **past 3 s**. Hold loops restamp
continuity counters and PCR/PTS/DTS. Apple TV `playbackTime` must keep moving
after splice. HTTP 200 plus a splice log is not enough. A freeze near 1 s with
Plex `non-existing PPS` means the hold loop jumped CC/PCR backward.

## Related

- [TunarrRAM recovery](TUNARRRAM_PLAYOUT_RECOVERY.md)
- [FFmpeg stall / keepalive](FFMPEG_STALL_KEEPALIVE.md) — mid-stream FFmpeg 0% CPU
- Rule `plex-hdhomerun-tuning.mdc` — null keepalive vs video hold
