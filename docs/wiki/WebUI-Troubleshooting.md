# Troubleshooting

[WebUI](WebUI)

Sidebar heading **Troubleshooting**. Settings → Troubleshooting opens the same Scripts page.

## Screens

- [Scripts](#scripts)
- [Health Check](#health-check)
- [Test Stream](#test-stream)
- [Cache Status](#cache-status)

## Scripts

**URL:** `/settings/troubleshooting`

Public-safe operator scripts. Hover a script name for guidance. Repair actions ask for confirmation. Kickstart plus pre-warm is Terminal-only.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Troubleshooting Scripts](images/webui/21-troubleshooting.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | Related | Links to Health Check, Test Stream, Streaming Logs, Cache Status, and the troubleshooting guide. |
| 3 | Run | Runs that script after confirmation when the script is a repair. |
| 4 | Heal Keepalive apply | Repair: kills stalled Archive FFmpeg and soft-restarts keepalive-only channels. |
| 5 | Heal Keepalive dry-run | Diagnostic: samples HDHomeRun channels without killing processes. |
| 6 | Heal Stalled FFmpeg apply | Repair: kills stalled Archive FFmpeg so playout can advance. |

### Function matrix

| Script id | Name | Type | What it does |
|---|---|---|---|
| check_core_dependency_freshness | Check yt-dlp / Dependency Floors | diagnostic | Verifies yt-dlp version and YouTube player-client policy |
| heal_keepalive_tunes_apply | Heal Keepalive Tunes (apply) | repair | Kills stalled Archive FFmpeg and soft-restarts keepalive-only channels |
| heal_keepalive_tunes_dry | Heal Keepalive Tunes (dry-run) | diagnostic | Samples HDHR channels for keepalive-only wedges without killing |
| heal_stalled_ffmpeg_apply | Heal Stalled FFmpeg (apply) | repair | Kills stalled Archive.org FFmpeg so playout can advance |
| heal_stalled_ffmpeg_dry | Heal Stalled FFmpeg (dry-run) | diagnostic | Lists Archive.org FFmpeg processes that look stalled |
| health_check | Platform Health Check | diagnostic | Broad health report |
| probe_hdhr_hang | Probe HDHomeRun Hang | diagnostic | Samples /auto/v* sizes and looks for stalled FFmpeg |
| prewarm_youtube_cache | Pre-warm YouTube Cache | maintenance | Warms SSD cache for a few YouTube channels |
| deploy_soft | Soft Deploy | repair | Restarts channel streams inside the running server |
| verify_plex_aac_codecs | Verify Plex AAC Codecs | diagnostic | Checks PMS for the AAC decoder Live TV needs |
| kickstart_with_prewarm | Kickstart + Pre-warm | maintenance | Terminal-only full LaunchAgent kickstart then YouTube pre-warm |
| check_python | Check Python | diagnostic | Verifies the Python interpreter |
| check_ffmpeg | Check FFmpeg | diagnostic | Verifies FFmpeg is installed |
| check_database | Check Database | diagnostic | Opens SQLite and counts channels |
| check_ports | Check Ports | diagnostic | Checks StreamTV and HDHomeRun ports |
| test_connectivity | Test Source Connectivity | diagnostic | DNS and HTTPS reachability for YouTube and Archive.org |
| repair_database | Repair Database | repair | Attempts SQLite integrity repair |
| clear_cache | Clear Cache | maintenance | Clears application cache entries |

### Also on this screen

The full script matrix is below. Dry-run and diagnostic scripts do not kill processes. Apply and repair scripts change runtime state.

## Health Check

**URL:** `/health-check`

Quick, detailed, and per-component health checks.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Health Check](images/webui/22-health-check.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Run Quick Check | Runs the short platform check and fills Overall Status. |
| 2 | Overall Status | Healthy, warning, and error counts from the last quick check. |
| 3 | Analyze Logs | When checked, the detailed check also analyzes logs. |
| 4 | Run Detailed Check | Runs the longer check. |
| 5 | Check Server | Checks that the server is running. |
| 6 | Check FFmpeg | Verifies the FFmpeg installation. |
| 7 | Check Database | Checks database connectivity. |
| 8 | Check Network | Tests network connectivity. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Quick | Run Quick Check | Updates Overall Status | Does not replace a tune test |
| Detailed | Run Detailed Check | Runs the full component set | Analyze Logs includes log findings |
| One component | Check Server / FFmpeg / Database / Network / Channels / Logs | Runs only that check | Result appears under the button |

### Also on this screen

Below the fold: Check Channels verifies channel status, and Analyze Logs runs the log component check.

## Test Stream

**URL:** `/test-stream`

Loads one media item by ID through /iptv/stream/{id} and plays it in the page.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Test Stream](images/webui/23-test-stream.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Media ID | Library media identifier to test. |
| 2 | Load Stream | Requests /iptv/stream/{id} and starts the preview. |
| 3 | Status line | Shows which stream URL is loading. |
| 4 | Preview player | Plays the test stream. |
| 5 | Available Media IDs | Lists IDs that can be entered above. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Test one item | Media ID + Load Stream | Plays that library item | This is not a channel tune |
| Pick an ID | Available Media IDs | Shows valid IDs | Use Manage Channels or Player to test a live channel |

## Cache Status

**URL:** `/cache`

Operator view of download-cache statistics and scheduler activity.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Cache Status](images/webui/24-cache.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Refresh | Reloads cache statistics. |
| 2 | Stats block | Shows cache directory, size budget, used space, item counts, queue depth, failures, and hits. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Inspect | Cache Status | Shows current cache counters | Paths are host-specific |
| Reload | Refresh | Fetches /api/cache/stats again | Does not clear the cache |
| Clear | Troubleshooting → Clear Cache | Maintenance script clears application cache entries | Confirm before running |
