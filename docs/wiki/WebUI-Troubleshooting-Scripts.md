# Troubleshooting Scripts

**Area:** [Troubleshooting](WebUI-Troubleshooting) · **URL:** `/settings/troubleshooting` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Public-safe operator scripts. Hover a script name for guidance. Repair actions ask for confirmation. Kickstart plus pre-warm is Terminal-only.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Troubleshooting Scripts](images/webui/21-troubleshooting.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | Related | Links to Health Check, Test Stream, Streaming Logs, Cache Status, and the troubleshooting guide. |
| 3 | Run | Runs that script after confirmation when the script is a repair. |
| 4 | Heal Keepalive apply | Repair: kills stalled Archive FFmpeg and soft-restarts keepalive-only channels. |
| 5 | Heal Keepalive dry-run | Diagnostic: samples HDHomeRun channels without killing processes. |
| 6 | Heal Stalled FFmpeg apply | Repair: kills stalled Archive FFmpeg so playout can advance. |

## Function matrix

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

## Also on this screen

The full script matrix is below. Dry-run and diagnostic scripts do not kill processes. Apply and repair scripts change runtime state.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
