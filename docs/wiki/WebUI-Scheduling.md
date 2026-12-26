# Scheduling

[WebUI](WebUI)

Sidebar heading **Scheduling**.

## Screens

- [Playouts](#playouts)
- [Schedules](#schedules)

## Playouts

**URL:** `/playouts`

Live channel playout state. Search channels, refresh one playout or all playouts, view a schedule, and jump to Player or Manage Channels.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playouts](images/webui/08-playouts.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Search | Filters the playout table. |
| 2 | Refresh All | Asks for confirmation, then regenerates schedules for all channels. |
| 3 | View Schedule | Opens the current schedule for that channel. |
| 4 | Refresh Playout | Asks for confirmation, then regenerates that channel's playout. |
| 5 | Manage Channel | Opens Manage Channels. |
| 6 | Play Channel | Opens Player on that channel. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Inspect | View Schedule | Shows generated schedule items | Schedule YAML itself is edited on disk |
| Rebuild one | Refresh Playout | Regenerates one channel after confirm | Use after a schedule or playlist change |
| Rebuild fleet | Refresh All | Regenerates every channel after confirm | Heavier than a single-channel refresh |
| Watch | Play Channel | Tunes the browser player | Same stream Plex tunes |

## Schedules

**URL:** `/schedules`

Read-only inventory of on-disk YAML playout schedules. Create and reorder stay in the YAML files, Channel Builder, or Import.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Schedules](images/webui/09-schedules.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Schedule path note | Continuous playout and XMLTV read schedules/{channel}.yml. |
| 2 | Refresh | Reloads the schedule inventory from disk. |
| 3 | Open Playouts | Jumps to live playout state. |
| 4 | Playouts | Opens Playouts for that schedule's channel. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| List | Schedules page | Shows each schedules/*.yml entry | No create or edit form |
| Reload | Refresh | Re-reads disk | Does not rewrite YAML |
| Operate | Playouts | Inspects or refreshes live state | Edit YAML, then soft-deploy or restart the channel stream |
