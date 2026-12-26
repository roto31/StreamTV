# Media Items

**Area:** [Media](WebUI-Media) · **URL:** `/media` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Library of ingested assets. Filter by source, inspect metadata, add an item from a URL, or open the raw API response.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Media Items](images/webui/06-media.png)

## Callout map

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

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Ingest | Add from URL | Adds one asset | Channel Builder also creates media while building |
| Inspect | Row select | Shows full metadata | API Response is the raw JSON |
| Filter | Search and source chips | Narrows the table | Does not delete items |

## Also on this screen

Select a row to view metadata, upload info, and JSON payloads. The trash action deletes that library row. The external-link action opens the source URL.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
