# Cache Status

**Area:** [Troubleshooting](WebUI-Troubleshooting) · **URL:** `/cache` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Operator view of download-cache statistics and scheduler activity.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Cache Status](images/webui/24-cache.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Refresh | Reloads cache statistics. |
| 2 | Stats block | Shows cache directory, size budget, used space, item counts, queue depth, failures, and hits. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Inspect | Cache Status | Shows current cache counters | Paths are host-specific |
| Reload | Refresh | Fetches /api/cache/stats again | Does not clear the cache |
| Clear | Troubleshooting → Clear Cache | Maintenance script clears application cache entries | Confirm before running |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
