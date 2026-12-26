# Playouts

**Area:** [Scheduling](WebUI-Scheduling) · **URL:** `/playouts` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Live channel playout state. Search channels, refresh one playout or all playouts, view a schedule, and jump to Player or Manage Channels.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playouts](images/webui/08-playouts.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Search | Filters the playout table. |
| 2 | Refresh All | Asks for confirmation, then regenerates schedules for all channels. |
| 3 | View Schedule | Opens the current schedule for that channel. |
| 4 | Refresh Playout | Asks for confirmation, then regenerates that channel's playout. |
| 5 | Manage Channel | Opens Manage Channels. |
| 6 | Play Channel | Opens Player on that channel. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Inspect | View Schedule | Shows generated schedule items | Schedule YAML itself is edited on disk |
| Rebuild one | Refresh Playout | Regenerates one channel after confirm | Use after a schedule or playlist change |
| Rebuild fleet | Refresh All | Regenerates every channel after confirm | Heavier than a single-channel refresh |
| Watch | Play Channel | Tunes the browser player | Same stream Plex tunes |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
