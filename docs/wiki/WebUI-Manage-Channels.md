# Manage Channels

**Area:** [Channels](WebUI-Channels) · **URL:** `/channels` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Inventory of IPTV channels. Add a channel, show disabled channels, and use per-row actions.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Manage Channels](images/webui/03-channels.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Add Channel | Opens the create dialog: number, name, group, playout mode, and related fields. |
| 2 | Show Disabled | Includes disabled channels in the table. |
| 3 | Number | Tuner channel number. |
| 4 | Logo | Channel icon. The small image button uploads or replaces the icon. |
| 5 | Name | Display name shown in the guide and tuner clients. |
| 6 | Group | Guide group. |
| 7 | Playout Mode | Continuous keeps the timeline. On-demand starts from the beginning. |
| 8 | Preview | Opens /player for that channel. |
| 9 | Status | Enabled or disabled. |
| 10 | Download YAML | Exports that channel as YAML. |
| 11 | Edit | Edits a database channel. YAML-sourced channels are locked. |
| 12 | Enable / disable | Toggles whether the channel can be tuned. |
| 13 | Delete | Deletes a database channel. YAML-sourced channels cannot be deleted here. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Create | Add Channel → Save | Adds a database channel | YAML channels are imported or built, then locked here |
| Preview | Play icon | Opens Player on that number | Disabled channels cannot preview |
| Export | Download icon | Downloads channel YAML | Use Import to load YAML back |
| Retire from tune | Eye icon | Disables the channel | Show Disabled reveals it again |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
