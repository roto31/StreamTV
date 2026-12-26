# Streaming Logs

**Area:** [System Logs](WebUI-System-Logs) · **URL:** `/logs` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Real-time StreamTV log viewer.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Streaming Logs](images/webui/25-logs.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | All Levels | Filters DEBUG, INFO, WARNING, and ERROR. |
| 2 | Line count | How many recent lines to load. Default 500. |
| 3 | Refresh | Reloads the log view. |
| 4 | Auto-scroll | Keeps the view pinned to the newest line. Click to pause or resume. |
| 5 | Clear | Clears the on-screen log view. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Filter | Level menu | Hides lines below the chosen level | All Levels shows everything loaded |
| Follow | Auto-scroll | Tracks new lines | Pause when reading an earlier line |
| Reload | Refresh | Fetches the latest lines | Clear only affects the page view |

## Also on this screen

Public and wiki screenshots blur log lines because they can contain host paths and channel titles. Use the live page for diagnosis.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
