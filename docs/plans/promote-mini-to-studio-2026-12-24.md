# Promote Mini-Dev platform to Studio production

**Date:** 2026-12-24
**Status:** Production is cut over on Mac Studio (current soak PID 2026-12-26 18:32, DeviceID `6EE39EC9`). PBS video is parked. DLNA is parked. Owner confirmed Plex / Apple TV picture, lip-sync, and resume on 2026-12-26. Phase 5 soak continues until about 2026-12-27 18:32. Mini sync waits for the owner.
**Source:** `origin/mini-dev-platform` @ `1005c212`, folder `Dev-MacMIni/` (hash-identical to live Mini `streamtv/`, `scripts/`, `tests/`)
**Target:** Mac Studio, `main` @ `30d6f9bc` plus uncommitted WIP
**Goal:** Studio mirrors the Mini in code, tests and behavior flags. Identity, secrets, database and host paths stay Studio's own.

## Owner decisions already given

| Item | Decision |
|---|---|
| Streaming freeze | Lifted for this promotion |
| DLNA | Retire |
| TunarrRAM and its healers | Retire, use an SSD cache |
| Mini `config.yaml`, cookies, device id, `streamtv.db` | Never copied |
| LaunchAgent flags | Match the Mini |
| Golden FFmpeg snapshots | Update after line-by-line review |
| Restart | Full kickstart |

## Findings that shape the plan

1. **Overwriting would hide conflicts.** Since the common base (`08761a55`), both sides changed the same files. A trial three-way merge conflicts in `channel_manager.py` (6), `mpegts_streamer.py` (7), `video_hold.py` (9), `main.py` (2), `archive_probe_cache.py` (2), `scripts/import_channels.py` (1) and three test files (9). These are overlapping edits, not missing Mini features: a line-by-line check of `e4d07f8f` shows the Mini already has Studio's stall handoff, seek-resume, FFmpeg PATH lookup and Vimeo removal, and extends the stall handling. **The Mini version wins for stall handling.**
2. **The SSD cache already exists and is live.** Studio uses `/Volumes/SSD Storage/StreamTV-media-cache` (26 GB used, 30 GB cap). TunarrRAM is empty with no open files. No new folder is needed.
3. **Both trees have leftover debug logging.** Blocks marked `agent log` append to `.cursor/debug-*.log` with no size limit: `channel_manager.py` (Mini only), and `mpegts_streamer.py` and `cache_first_stream_manager.py` (both hosts).
4. **Two Mini flags do nothing.** No Python reads `STREAMTV_TVOS_HLS`, and Mini code no longer gates holds on `STREAMTV_PLEX_VIDEO_HOLD_ARCHIVE_CHANNELS`.
5. **Some Mini agents are failing.** `stalled-ffmpeg-heal` and `ytdlp-upgrade` last exited 126 on the Mini. Studio's own `stalled-ffmpeg-heal` exits 0, so keep Studio's.
6. **Studio database:** 54 channels, 16,974 media items, 14,120 playlist items, `quick_check` ok, no exact duplicate URLs. 159 rows hold `.ia.mp4` URLs and 137 are non-`http` (128 of all rows are Plex). Both groups need review.
7. **No Python dependency change.** `requirements.txt` is identical and both hosts run Python 3.15.2.

## Never copied from the Mini

`config.yaml`, `data/cookies/**`, `data/hdhomerun_device_id`, `streamtv.db*`, `secrets.env`, `.env`, LaunchAgent plists, `STREAMTV_PLEX_TOKEN`, `*.bak*`, `.venv*`, `venv*`, logs, pid files, `data/youtube_rate_limit_until`.

**Gate:** SHA-256 of Studio's `config.yaml`, cookies and device id is recorded in Phase 1 and rechecked before every kickstart. DeviceID must remain `6EE39EC9`. The Mini is `A50C1050`. `config.yaml` may change only by the DLNA key removal in Phase 3.

## Phase 1: Full backup (no downtime)

Location: `/Volumes/SSD Storage/StreamTV-rollback/2026-12-24/`, with a second copy on the internal disk (48 GB free) so one drive failure cannot take both.

- Entire repo tree, including `.git`, `venv`, `config.yaml`, cookies, device id and all uncommitted WIP.
- Database through SQLite `.backup`, not a file copy, because the WAL is active. Run `PRAGMA integrity_check` on the copy.
- All `com.streamtv*` and `com.tunarr.ramdisk` plists, plus `launchctl list` output.
- Baseline: `/health`, `lineup.json`, XMLTV, current FFmpeg argv, and a tune result for every channel.
- Git bundle of all refs, and a patch of uncommitted WIP.
- Media cache is excluded: 26 GB, re-downloadable, and not modified here.
- Folder is mode 700 because it contains credentials.

**Gate:** restore into a scratch folder, compare hashes, open the restored database and match row counts. No later phase starts until this passes.

## Phase 2: Build the merge away from production

Work in a new worktree on branch `promote/mini-2026-12-24`, from `main`.

1. Commit Studio's current `streamtv/` WIP on that branch first, so DLNA stays recoverable from history.
2. Three-way merge `streamtv/`, `scripts/`, `tests/`, `mcp_streamtv_ops/` and related docs. The Mini wins all stall and playout conflicts. That includes the slow-trickle rule: Studio waits for 15 s of silence before acting; the Mini instead aborts on a true drip (under 4 KiB/s over 20 s) or when the whole stream is also slow, and ignores brief dips. Hand-merge is only for Studio-only work outside playout.
3. Remove `_agent_debug_log`, its call sites, and every `agent log` block under `streamtv/`.
4. Replace host-specific paths. Exclude Mini-only soak and health scripts from Studio agents.
5. Copy missing hold and slate assets (Mini has 94 `plex_hold*` files, Studio has 2). They carry no identity.
6. Diff the 9 differing channel YAMLs and 2 schedules one by one. Studio-only channel file `2319` is kept.

### Golden FFmpeg snapshots

- `archive_org_copy.json` and `archive_org_mpeg4.json` are the only two that differ.
- Generate argv from the merged code and compare with both the Studio and Mini goldens.
- For the copy golden, the only accepted additions are `-rw_timeout 60000000`, `-reconnect_on_network_error 1`, `-reconnect_on_http_error 5xx`, `-reconnect_max_retries 5` and `-reconnect_delay_total_max 60`. The MPEG-4 diff is reviewed the same way.
- Confirm Studio's FFmpeg binary accepts every option, then run the exact argv against a real Archive item.
- PBS and Plex goldens must stay byte-identical. `-reconnect_at_eof` must stay absent for YouTube and Archive.

**Gate:** full pytest suite passes, compared with a baseline run on current `main`. Then a trial server on port 8411, with a copied database, scratch config, separate device id and SSDP off, serves real video from Archive, YouTube, and Plex channels.

**PBS parked (2026-12-25):** PBS video streaming is out of the Phase 2 gate. DRM-protected PBS video has too many unresolved playback issues. Do not treat a PBS tune failure as a promotion blocker.

## Phase 3: Retire DLNA and TunarrRAM

**DLNA parked (2026-12-25):** DLNA is not part of the Mini platform. Live code no longer imports or serves it. The sources stay in `parked/dlna/` and in snapshot commit `01b9330f`. Any TV or VLC client using DLNA loses access after cutover. Production `config.yaml` keeps its unused `dlna:` section until cutover; the promoted code ignores it.

**TunarrRAM:**
- Unload `com.streamtv.tunarr-ram-heal`, which already fails with exit 126, and `com.tunarr.ramdisk`. Move both plists to the rollback folder.
- Confirm again that nothing has files open, then eject the RAM disk.
- Remove the heal and verify scripts and their tests. Repoint remaining defaults, docs, rules and skills to the SSD cache.
- Keep `com.streamtv.ssd-cache-heal` (30 GB cap, 15 GB free floor).
- The Tunarr app is running, but its current `settings.json` does not reference TunarrRAM. Leave the app and its XMLTV agent alone.

Agent and disk changes happen during cutover, not before.

## Phase 4: Cutover

Tuned clients drop at each kickstart. Check for active Plex sessions first.

1. Take a final database backup and recheck protected-file hashes.
2. Land the merged branch in the production tree.
3. **Kickstart A:** new code, with only `STREAMTV_FFMPEG_STALL_SEC=25` changed. This separates code faults from flag faults.
4. **Kickstart B:** add the remaining flags.

| Flag | Studio now | Target |
|---|---|---|
| `STREAMTV_FFMPEG_STALL_SEC` | 90 | 25 |
| `STREAMTV_SCALE_720` | unset | 1 |
| `STREAMTV_ARCHIVE_DERIVATIVE` | unset | 1 |
| `STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE` | unset | 1 |
| `STREAMTV_PLEX_VIDEO_HOLD_NATIVE` | unset | 0 |
| `STREAMTV_YOUTUBE_FULL_CACHE_CDN_FALLBACK` | unset | 1 |
| `STREAMTV_PLEX_FRESH_TUNE_REMUX` | unset | 0 |
| `STREAMTV_CACHE_YOUTUBE_FULL_CACHE`, `STREAMTV_PLAYOUT_ARCHIVE_TUNE_SEEK`, `STREAMTV_RELOAD` | already match | no change |
| `STREAMTV_TVOS_HLS`, `STREAMTV_PLEX_VIDEO_HOLD_ARCHIVE_CHANNELS` | no effect in merged code | omit |

A changed plist needs `launchctl bootout` then `bootstrap`; `kickstart -k` alone reuses the old environment.

5. Add the nightly `warm-archive-derivatives` agent with Studio paths. Until an item is warmed, it plays the original file.
6. Keep Studio's direct Python launch. The Mini watchdog wrapper has Mini paths and an orphan-process problem it has to work around.

**A start counts as complete only when all of these pass:** new PID with the repo as cwd; exactly one server process; TCP 8410 and UDP 65001 bound; `/health` healthy with DeviceID `6EE39EC9`; 54 channels in the lineup; XMLTV has a current programme for every channel; flags visible in the process environment; no traceback since the new PID; real video on one channel per source.

## Phase 5: Verification

- Tune every channel with `verify-hdhomerun-streaming` and compare with the Phase 1 baseline.
- Run `post-playout-change-checklist`, EPG alignment and A/V sync probes.
- Test through Plex and Apple TV. The owner confirms picture, lip sync and resume. The Mini's accepted behavior may need Play pressed once after a hold.
- Watch CPU: 720p upscaling re-encodes every sub-720 source, and Studio may serve more clients than the Mini did.
- Watch stall events (`under-rate`, `seeking to`, `treating as complete`). The four newest Mini daily logs checked contain none of these, so the Mini's trickle rule needs confirming under Studio load.
- Watch `loop_paused_recent`; the Mini reported `true` during the comparison.
- 24-hour soak before calling the promotion complete.

## Phase 6: Channel URL and database cleanup

Runs after the new code is stable, so a content fault cannot be mistaken for a code fault. The read-only scans can run earlier.

1. Structural scan: malformed URLs, wrong schemes, template text, ID/URL mismatch, duplicates (`audit_unified_channel_urls.py --structural`, `check_yaml_url_dedupe.py --all`).
2. Archive scan with cookies: `prune_dead_archive_urls.py --all`, report only.
3. YouTube scan with a low worker count, because it shares the account live channels use.
4. PBS and Plex rows, which those scripts do not cover: resolve through the existing adapters.
5. Database pass: YAML/DB mismatches, orphaned rows, the 159 `.ia.mp4` rows and the 9 or more non-Plex rows without an `http` URL.
6. Produce one report sorted into **fix**, **remove** and **keep**. The owner approves removals.
7. Apply per channel: YAML backup, recompile, import, playout reset, tune check, count check.

**Never removed:** 401/403, timeouts, failed metadata lookups, unreachable CDN nodes, or filename-case mismatches (Issue 75). Those are kept or rewritten.

## Phase 7: Keep both hosts aligned

- Commit the landing, update `CHANGELOG.md`, bedrock manifest, status doc and rules that still mention TunarrRAM or DLNA. Run `build_distributions.py`.
- Restore the streaming freeze at the new commit.
- Give the merged platform code back to the Mini, excluding the same protected files, so both run the same source.
- Add a read-only drift check that hashes `streamtv/`, `scripts/` and `tests/` on both hosts and lists differences.
- Public repo sync is separate and not part of this plan.

## Rollback

**Triggers:** the start gate fails; any source type stops playing; more channels fail than in the baseline; DeviceID changes; or sustained stalls or CPU saturation.

1. **Flags only:** restore the previous plist, bootout, bootstrap.
2. **Code:** restore the previous `streamtv/` and plist, then restart. Models and schema are unchanged, so the current database still works.
3. **Full:** stop the service, restore tree, database (removing stale `-wal`/`-shm`), config and agents, recreate the RAM disk, start, and rerun the start gate.

The rollback script is written and rehearsed against the scratch restore in Phase 1.

## Separate security item

The Mini backup commit pushed `config.yaml`, live cookies and a database to GitHub, and the Mini Plex token appears in a LaunchAgent plist and in this session's output. Rotate that Plex token, and decide whether cookies should stay in Git history.
