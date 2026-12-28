# StreamTV — project in-flight status

Rolling snapshot: **2026-12-26** (tip still **`v1.4.7.7`**). Mac Studio production is on the promoted Mini platform. DeviceID `6EE39EC9`. Current soak PID started 2026-12-26 18:32.

| Field | Value |
|-------|--------|
| VERSION | 1.4.7.7 |
| HEAD | Studio `81c625c2` + dirty Unreleased tree; Mini Dev runtime is a separate non-git fork |
| Latest tag | `v1.4.7.7` |
| Public DMG | https://github.com/roto31/StreamTV/releases/tag/v1.4.7.7 |
| Current assessment | `docs/plans/promote-mini-to-studio-2026-12-24.md` · `CHANGELOG.md` `[Unreleased]` |

## Live production (Studio)

- Listener `com.streamtv` cwd = repo; `/health` DeviceID `6EE39EC9`; SSD cache `/Volumes/SSD Storage/StreamTV-media-cache`
- Flags: `STREAMTV_SCALE_720=1`, `STREAMTV_ARCHIVE_DERIVATIVE=1`, `STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=1`, `STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK=1`, `STREAMTV_PLEX_VIDEO_HOLD_NATIVE=0`, `STREAMTV_FFMPEG_STALL_SEC=25`
- TunarrRAM and DLNA retired from the live platform
- PBS VOD parked; Plex local library retired (Plex Live TV stays)
- 24-hour soak from the current PID runs until about **2026-12-27 18:32**
- Owner Plex / Apple TV picture, lip-sync, and resume check confirmed 2026-12-26
- Mini source sync waits for an explicit owner request

## Cutover checks (2026-12-26)

- Fresh YouTube cookies installed at 13:01; **1987** and **1992.2** then tuned with h264/aac. After the Phase 6 scan rate-limited the account, uncached YouTube extracts now bot-check. Cookie re-export needs the Mac unlocked.
- EPG `--all` matches playout after the soak PID (including **1998**)
- A/V probes **80 / 704 / 1985 / 1987 / 1992.2 / 1998 / 1929** pass after the soak PID
- **1985** now plays canonical Archive MP4s and SCALE_720 upscales to 1280x720 (duplicate `.ia.mp4` streams removed)
- **1929** Silly Symphonies duplicate `.ia.mp4` streams removed; playlist 328
- Live playlist/collection `.ia.mp4` refs: **0**. Unused DB `.ia.mp4` rows remain for owner cleanup. **The Weather Man** stays `.ia.mp4` (no canonical `.mp4` on Archive)

## Open issues

- **2026-12-28, channel 1984 / 1984.1 guide mix-up:** the owner sees 1984 and 1984.1 showing the same items, with 1984's row carrying 1984.1's guide title. StreamTV's lineup and Tunarr's XMLTV list them as separate channels, and Tunarr's guide for 1984 is correct. Tunarr's 1984.1 has 0 programmes. Unconfirmed lead: the Plex DVR mapping 1984 to 1984.1. Not fixed.

## Do not touch without owner `APPROVED:`

Streaming bedrock / scheduling / HDHomeRun / cache behavioral keys / `api/iptv.py` — see `docs/STREAMING_BEDROCK_FROZEN.md`. Studio HEVC MPEG-TS copy stays **off**.

## Doc truth pointers

| Need | Where |
|------|--------|
| What VERSION is tip | Root `VERSION` + this file |
| What’s shipping next | `CHANGELOG.md` `[Unreleased]` / `docs/public-repo/CHANGELOG.md` |
| Studio promotion | `docs/plans/promote-mini-to-studio-2026-12-24.md` |
| Resilience ops | `docs/guides/STREAMING_RESILIENCE_OPS.md` · wiki Streaming-Resilience-Ops |
| Archive probe / heal / auth | `docs/guides/ARCHIVE_PROBE_RETRY_KEEPALIVE.md` |
| Troubleshooting scripts | `docs/TROUBLESHOOTING_SCRIPTS.md` · wiki Scripts-and-Tools |
| Architecture diagrams | Root `ARCHITECTURE.md` (Mermaid; canonical) |
| Issue 75 false purge | `LESSONS_LEARNED.md` Issue 75 · rule `archive-org-auth-reachability.mdc` |
