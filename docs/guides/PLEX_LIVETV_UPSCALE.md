# Plex Live TV resolution: upscale vs direct stream (A/V-safe)

**Scope:** Mini-Dev pilot (Dev MacMini PMS `192.0.2.1`, StreamTV `192.0.2.1:8410`,
DVR `9`). Studio production (`192.0.2.1`) changes need an explicit owner go-ahead.

**Short answer:** Plex Media Server **cannot upscale** Live TV. Its transcoder only scales
**down** to the client/quality cap. A 576x432 channel stays 576x432 even when the client
asks for 1080p. Any 720p / 1080p picture on an SD channel is produced by the **TV or
Apple TV output scaler**, not by Plex, unless StreamTV itself encodes at the larger size
(frozen streaming bedrock; needs `APPROVED:`).

## Evidence (Mini, 2026-12-22)

Forced a 1080p transcode of ch80 (576x432 source) through the real PMS decision path
(`directPlay=0&directStream=0&videoResolution=1920x1080&maxVideoBitrate=20000`):

| Item | Value |
|------|-------|
| Master playlist | `RESOLUTION=576x432` (not 1920x1080) |
| Transcoder filter | `scale=w=576:h=432:force_divisible_by=4` |
| Encoder | `h264_videotoolbox` (Mini hardware encode is on) |
| Video / audio bitrate | `756k` / `258k` (quality drops vs source copy) |
| Output segment (`ffprobe`) | h264 `576x432` + aac |
| Sync-relevant flags | `-fps_mode cfr -r 30`, `aresample=async=1`, `-copyts` |

House Apple TV (`192.0.2.1`) default request:
`directPlay=1&directStream=1&videoQuality=100&videoResolution=` ("Original"). Plex runs
the grabber as a **copy remux** (`-codec:V copy -codec:a copy`) and serves the same
`/livetv/sessions/<id>/.../NNNNN.ts` segments to the client. No video re-encode.

## What this means for sync

| Path | Video | Audio | Sync risk |
|------|-------|-------|-----------|
| **Original / direct stream** (Apple TV default) | copy | copy | Lowest. Timestamps are exactly what StreamTV emits (hold, splice restamp). |
| **Plex transcode** (lower quality, Safari/Plex Web, remote) | re-encode, capped at source size | AAC re-encode, `aresample=async=1` | Higher. cfr + async resample can shift or hide drift; never the sync reference. |
| **StreamTV-side scale** (not enabled) | `scale` + encode | re-encode | Needs new golden-tested FFmpeg path and fresh sync proof. |

Do **not** lower the Apple TV Live TV quality to "get 1080p". It forces a transcode that
still outputs the source size at a lower bitrate.

## Recommended settings (Mini and Studio)

1. Apple TV: Plex app **2026.24.1 or later**, **Next Player** enabled
   (`docs/StreamTV_Gap_Closure_Plan_2026-12-20.md`, GAP-004 / GAP-014).
2. Apple TV Plex quality for Live TV: **Original / Maximum** (request shows
   `videoQuality=100`, `videoResolution=` empty).
3. Apple TV system: Settings > Video and Audio > Format at the TV's native (1080p or 4K);
   keep "Match Content" off for Live TV if the TV mode flip causes sync pauses. The
   Apple TV scaler upsizes SD to the display; this is where "720/1080" actually comes from.
4. PMS: keep hardware acceleration on (Mini) and temp directory on a volume with
   headroom (`TranscoderTempDirectory`, see `PLEX_PLAYBACK_ERROR_HOST.md`).
5. Validation clients: **Apple TV Original** and **VLC direct**
   (`http://<streamtv>:8410/auto/v{N}` = what Plex tunes, hold-wrapped; `/hdhomerun/auto/v{N}` is never wrapped and does not exercise the hold splice). **Not** Safari / Plex Web.

## Mini vs Studio transcoder settings

| Setting | Studio (production) | Mini (dev) |
|---------|---------------------|------------|
| Hardware acceleration | off (`HardwareAcceleratedCodecs=False`) | on |
| Hardware encoding | off (`HardwareAcceleratedEncoders=False`) | on |
| Quality | Make my CPU hurt (`TranscoderQuality=3`) | Automatic |
| Temp dir | `/home/streamtv/Movies/PLEX Transcode` | `/Volumes/Server Clone/PlexTranscode` |

Source: `docs/StreamTV_Handoff_2026-12-20.md`. Studio stays untouched until the owner asks.

Note: Mini `Preferences.xml` still lists an older `TranscoderTempDirectory`
(`Macintosh HD/.../TranscoderTemp`); PMS actually uses the CFPreferences value
`/Volumes/Server Clone/PlexTranscode` (visible in transcode job paths). Do not rewrite
`Preferences.xml` to "fix" it (see rule `plex-livetv-host-ops.mdc`).

## Sync verification matrix

Same channel, same wall clock, cold tune (stop, wait, retune) and mid-item:

| Client / probe | Passes when | If it fails |
|----------------|-------------|-------------|
| `scripts/probe_tuner_av_sync.py <N>` on the StreamTV host | video max height as expected, per-segment audio-video offset within limits; on `/auto/vN` exactly one backward jump (the hold-to-upstream splice, `continuous_restamp=False`) is expected. Plex's copy grabber absorbs it (`--input` on Plex segments shows 0 jumps) | hold/splice logs (Issue 81): `hold_emitted=True`, real `ts_offset`, `splice_restamp=True` |
| VLC direct | lips match | source side; stop here |
| Apple TV (Original) | lips match on cold tune and mid-item | Plex copy path; compare PMS segment `ffprobe` |
| Safari / Plex Web | informational only | Plex transcode (cfr + async resample), not a StreamTV defect (Issue 81) |

Fail signatures on Apple TV: `playbackTime` stuck near 1 s, Plex
`non-existing PPS`, or visible drift while VLC is in sync (Issues 79, 81).

## Making StreamTV output larger than source (needs approval)

Only if the owner wants a physical 720p/1080p stream for SD channels:

- Requires an owner `APPROVED:` for `streamtv/streaming/**` and `streamtv/ffmpeg/**`
  (bedrock freeze, `docs/STREAMING_BEDROCK_FROZEN.md`). Golden tests must not be regenerated.
- Hold assets must match the new geometry (`plex_hold_{W}x{H}.ts`, `PLEX_VIDEO_HOLD.md`).
- Audio needs timestamp-preserving handling (`aresample=async=1` or equivalent) and a
  fresh Issue 81 style soak. Expect higher CPU on the Mini.
- Product default stays remux at source resolution (`docs/PRODUCT_SCOPE.md`).

## Related

- `LESSONS_LEARNED.md` Issues 79, 81
- `docs/guides/PLEX_VIDEO_HOLD.md`
- `docs/guides/PLEX_PLAYBACK_ERROR_HOST.md`
- `docs/guides/FFMPEG_PROFILES.md`
