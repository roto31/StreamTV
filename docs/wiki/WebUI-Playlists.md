# Playlists

**Area:** [Media](WebUI-Media) · **URL:** `/playlists` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Browse playlists, see which channel each playlist maps to, and inspect ordered items.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playlists](images/webui/07-playlists.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | API Response | Opens the playlists API in a new tab. |
| 2 | Refresh | Reloads playlist stats and rows. |
| 3 | Total Playlists | Number of playlists. |
| 4 | Channel Coverage | How many playlists are mapped to channels. |
| 5 | Total Items | Scheduled media items across playlists. |
| 6 | Last Refreshed | Local time of the last reload. |
| 7 | Search | Filters playlists, channels, or descriptions. |
| 8 | All | Shows every playlist. |
| 9 | Assigned | Shows playlists mapped to a channel. |
| 10 | Unassigned | Shows playlists with no channel. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Reload | Refresh | Updates counts and the library | Does not rebuild schedules |
| Find mapping | Search / Assigned | Shows the channel for a playlist | Unassigned playlists are not on a tuner channel |
| Inspect order | Select row | Opens Playlist Detail | Read-only inventory |

## Also on this screen

Select a playlist row to reveal metadata, channel mapping, and the ordered item list in Playlist Detail.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
