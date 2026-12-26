# Schedules

**Area:** [Scheduling](WebUI-Scheduling) · **URL:** `/schedules` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Read-only inventory of on-disk YAML playout schedules. Create and reorder stay in the YAML files, Channel Builder, or Import.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Schedules](images/webui/09-schedules.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Schedule path note | Continuous playout and XMLTV read schedules/{channel}.yml. |
| 2 | Refresh | Reloads the schedule inventory from disk. |
| 3 | Open Playouts | Jumps to live playout state. |
| 4 | Playouts | Opens Playouts for that schedule's channel. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| List | Schedules page | Shows each schedules/*.yml entry | No create or edit form |
| Reload | Refresh | Re-reads disk | Does not rewrite YAML |
| Operate | Playouts | Inspects or refreshes live state | Edit YAML, then soft-deploy or restart the channel stream |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
