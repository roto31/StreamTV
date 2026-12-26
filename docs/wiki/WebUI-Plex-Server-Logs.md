# Plex Server Logs

**Area:** [System Logs](WebUI-System-Logs) · **URL:** `/plex-logs` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Viewer for Plex Media Server logs used when diagnosing Live TV playback.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Plex Server Logs](images/webui/26-plex-logs.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Log file | Most Recent, or a specific Plex log file. |
| 2 | All Levels | Filters Plex log severity. |
| 3 | Line count | How many lines to load. |
| 4 | Refresh | Reloads the selected Plex log. |
| 5 | Auto-scroll | Follows new Plex log lines. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Choose file | Log file menu | Loads that Plex log | Most Recent follows the active log |
| Diagnose Live TV | Refresh + filter | Shows PMS requests around a tune | Pair with Streaming Logs on the StreamTV side |

## Also on this screen

Screenshots blur log bodies because Plex logs can contain tokens, LAN addresses, and request URLs.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
