# Test Stream

**Area:** [Troubleshooting](WebUI-Troubleshooting) · **URL:** `/test-stream` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Loads one media item by ID through /iptv/stream/{id} and plays it in the page.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Test Stream](images/webui/23-test-stream.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Media ID | Library media identifier to test. |
| 2 | Load Stream | Requests /iptv/stream/{id} and starts the preview. |
| 3 | Status line | Shows which stream URL is loading. |
| 4 | Preview player | Plays the test stream. |
| 5 | Available Media IDs | Lists IDs that can be entered above. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Test one item | Media ID + Load Stream | Plays that library item | This is not a channel tune |
| Pick an ID | Available Media IDs | Shows valid IDs | Use Manage Channels or Player to test a live channel |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
