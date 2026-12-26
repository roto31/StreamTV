# System

[WebUI](WebUI)

Sidebar heading **System**.

## Screens

- [Streaming Logs](#streaming-logs)
- [Plex Server Logs](#plex-server-logs)

## Streaming Logs

**URL:** `/logs`

Real-time StreamTV log viewer.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Streaming Logs](images/webui/25-logs.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | All Levels | Filters DEBUG, INFO, WARNING, and ERROR. |
| 2 | Line count | How many recent lines to load. Default 500. |
| 3 | Refresh | Reloads the log view. |
| 4 | Auto-scroll | Keeps the view pinned to the newest line. Click to pause or resume. |
| 5 | Clear | Clears the on-screen log view. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Filter | Level menu | Hides lines below the chosen level | All Levels shows everything loaded |
| Follow | Auto-scroll | Tracks new lines | Pause when reading an earlier line |
| Reload | Refresh | Fetches the latest lines | Clear only affects the page view |

### Also on this screen

Public and wiki screenshots blur log lines because they can contain host paths and channel titles. Use the live page for diagnosis.

## Plex Server Logs

**URL:** `/plex-logs`

Viewer for Plex Media Server logs used when diagnosing Live TV playback.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Plex Server Logs](images/webui/26-plex-logs.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Log file | Most Recent, or a specific Plex log file. |
| 2 | All Levels | Filters Plex log severity. |
| 3 | Line count | How many lines to load. |
| 4 | Refresh | Reloads the selected Plex log. |
| 5 | Auto-scroll | Follows new Plex log lines. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Choose file | Log file menu | Loads that Plex log | Most Recent follows the active log |
| Diagnose Live TV | Refresh + filter | Shows PMS requests around a tune | Pair with Streaming Logs on the StreamTV side |

### Also on this screen

Screenshots blur log bodies because Plex logs can contain tokens, LAN addresses, and request URLs.
