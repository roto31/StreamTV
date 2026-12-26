# Dashboard

**Area:** [Dashboard and Player](WebUI-Dashboard-and-Player) · **URL:** `/` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Platform status overview: source sign-in, FFmpeg, Plex API, StreamTV API, and authentication APIs.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Dashboard](images/webui/01-dashboard.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Channel Builder | Opens the guided builder. |
| 2 | Import channels | Opens YAML import. |
| 3 | Source authentication | Opens YouTube and Archive.org sign-in. |
| 4 | Import vs Builder guide | Opens the in-app comparison guide. |
| 5 | YouTube.com | Shows whether YouTube cookies or OAuth are signed in and reachable. |
| 6 | Archive.org | Shows whether Archive.org cookies are signed in and the site is reachable. |
| 7 | FFmpeg | Shows whether FFmpeg is installed and reports its version. |
| 8 | API Status | Plex API, StreamTV API, and authentication API health rows. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Check sources | Status rows | Green means signed in and reachable | A red or yellow row links to the matching auth page |
| Start a channel | Quick links | Opens Builder, Import, or Auth | Does not change playout by itself |
| Confirm APIs | API Status | Reports Plex, StreamTV, and auth endpoints | Plex row covers guide reload, not library browse |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
