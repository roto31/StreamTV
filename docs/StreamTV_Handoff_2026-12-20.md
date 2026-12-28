# StreamTV — Handoff notes

**Updated:** 2026-12-20 11:08 America/Chicago  
**Scope:** Mini Dev reliability + Plex/Apple TV Live TV. Studio production observed only.

## Goal

Restore reliable Plex / Jellyfin / Emby Live TV, especially Apple TV first-click from the guide. Stopping, stutter, **Could not reach Server**, and **Cannot Stream** remain open.

## Current state

| Item | Value |
|------|--------|
| Shipped | `1.4.7.7` |
| Studio tree | `08761a5` + 75 dirty paths; production, do not edit unless asked |
| Mini StreamTV | Healthy `A50C1050` `:8410`, 54 channels, PID 3412 since 2026-12-15 22:43 |
| Mini Plex | `1.43.6.11212`, DVR mapped to `http://192.0.2.1:8410`, device alive |
| House Apple TV | `192.0.2.1`, `Plex-tvOS/2285` = **2026.24.0** |
| App Store Plex | **2026.24.1** |
| Mini Jellyfin | 12.4.0, HDHR `A50C1050` + XMLTV; playback unproven |
| Emby | Not running |
| Overall | **58%** — see status report |

## Findings already in the status report

1. First-click is a video-start problem. Mini `/auto/v80` opened on null keepalives; hold flags are off.
2. Unattended soak marks thin ~223–247 kbps captures as OK.
3. Mini Plex duplicate LaunchAgent `com.plexapp.mediaserver.macmini` rotates logs every ~10s.
4. Heal agents `stalled-ffmpeg-heal` and `ytdlp-upgrade` fail TCC 126 on the USB tree.
5. Mini and Studio streaming trees have diverged; Mini has `cold_open.py`.
6. `.125` Plex still probes Studio StreamTV with XMLTV/Tunarr paths → 404.
7. Streaming bedrock is frozen; first-click code needs `APPROVED:`.

## Latest findings (Plex transcoder / new Apple TV client)

Studio and Mini are **not** on the same transcoder settings.

**Prod Mac Studio**
- Hardware acceleration **off** (`HardwareAcceleratedCodecs=False`)
- Hardware encoding **off** (`HardwareAcceleratedEncoders=False`)
- Quality **Make my CPU hurt** (`TranscoderQuality=3`)
- Temp dir `/home/streamtv/Movies/PLEX Transcode`

**Dev Mac Mini**
- Hardware acceleration **on**
- Hardware encoding **on**
- Quality **Automatic**
- Temp dir `/Volumes/Server Clone/PlexTranscode`

Plex history that led to Studio’s hardware-off workaround:
- New Apple TV client 2026.18+ broke Live TV: forced `directPlay=0&directStream=0`, zap **Can’t Reach Server**.
- PMS 1.43.0 on Mac often failed hardware transcode of OTA MPEG-2. Workaround: turn hardware acceleration / encoding off.
- PMS **1.43.3** fixed `(Live-TV) OTA channels would often fail to hardware transcode on MacOS (PM-4103)`.
- PMS **1.43.6** now checks the GPU can decode before choosing hardware decode (PM-6267).
- Apple TV 2026.23–2026.24 added **Next Player**. 2026.24.1 releases the tuner when Live TV closes.

This morning the house Apple TV played **Studio Plex Live TV from the real HDHomeRun `10609310`**, via `/video/:/transcode/universal/session/...` HLS. That session was transcoded, not direct-played.

Later Plex client fixes did **not** remove StreamTV’s H.264/keepalive work. They left a Plex hop in front of it. If the Apple TV client still forces a transcode, Studio re-encodes in **software** at **Make my CPU hurt**. That can delay first-click and still surface as **Could not reach Server**.

Hardware-off was a valid 1.43.0 workaround. It is no longer the documented requirement on 1.43.6. Do **not** flip Studio transcoder settings without an explicit production go-ahead.

## Next sequence

1. Stop Mini duplicate Plex LaunchAgent so logs survive a tune.
2. Update Apple TV Plex to **2026.24.1**; enable **Next Player**; retest one guide first-click.
3. On Mini only, keep hardware acceleration on and confirm a StreamTV channel starts without forced software transcode.
4. Capture one Mini Apple TV first-click with Plex logs intact.
5. If still keepalive-without-picture, get `APPROVED:` for a minimal hold/cold-open patch.
6. Make the soak fail thin or non-video captures.
7. Only after Mini proof, decide whether Studio should turn hardware acceleration back on.
8. **CLOSED — Issue 80:** Owner reported no audio on **2000.2** / **2002**. HLS still carried Opus or AAC. Owner later confirmed the silence was the wrong audio output on the receiver.

## Do not

- Edit or restart Studio production unless asked.
- Change streaming bedrock without `APPROVED:`.
- Copy Mini onto Studio or add a Mini git origin.

## Verify

```bash
curl -sS http://192.0.2.1:8410/health
curl -sS http://192.0.2.1:8410/discover.json
curl -sS http://192.0.2.1:32400/identity
# Apple TV Plex version; Mini Plex Media Server.log grows during a tune
```

## Related docs

- `docs/StreamTV_Status_Report_2026-12-20.md`
- `docs/StreamTV_Gap_Closure_Plan_2026-12-20.md`
- `docs/project-in-flight-status.md`
