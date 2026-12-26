# Media

[WebUI](WebUI)

Sidebar heading **Media**.

## Screens

- [Media Items](#media-items)
- [Playlists](#playlists)

## Media Items

**URL:** `/media`

Library of ingested assets. Filter by source, inspect metadata, add an item from a URL, or open the raw API response.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Media Items](images/webui/06-media.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Add from URL | Ingests one media URL into the library. |
| 2 | API Response | Opens /api/media in a new tab. |
| 3 | Refresh | Reloads library rows and stats. |
| 4 | Total Items | Count of media items. |
| 5 | YouTube | Count of YouTube items. |
| 6 | Archive.org | Count of Archive.org items. |
| 7 | Avg Duration | Average item duration. |
| 8 | Search | Filters by title, uploader, or URL. |
| 9 | All | Shows every source. |
| 10 | YouTube filter | Shows YouTube items only. |
| 11 | Archive.org filter | Shows Archive.org items only. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Ingest | Add from URL | Adds one asset | Channel Builder also creates media while building |
| Inspect | Row select | Shows full metadata | API Response is the raw JSON |
| Filter | Search and source chips | Narrows the table | Does not delete items |

### Also on this screen

Select a row to view metadata, upload info, and JSON payloads. The trash action deletes that library row. The external-link action opens the source URL.

## Playlists

**URL:** `/playlists`

Browse playlists, see which channel each playlist maps to, and inspect ordered items.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playlists](images/webui/07-playlists.png)

### Callout map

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

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Reload | Refresh | Updates counts and the library | Does not rebuild schedules |
| Find mapping | Search / Assigned | Shows the channel for a playlist | Unassigned playlists are not on a tuner channel |
| Inspect order | Select row | Opens Playlist Detail | Read-only inventory |

### Also on this screen

Select a playlist row to reveal metadata, channel mapping, and the ordered item list in Playlist Detail.
