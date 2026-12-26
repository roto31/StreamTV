# WebUI shell

**Area:** [Shell](WebUI-Shell) · **URL:** `every admin page` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Shared app bar and sidebar. Every admin screen uses this chrome. Channel Builder is a full-page wizard and hides the sidebar.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![WebUI shell](images/webui/01-shell.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Menu | Collapses or expands the left navigation drawer. |
| 2 | Search | Finds pages, channels, and media. Press / to focus. |
| 3 | M3U | Opens the IPTV playlist at /iptv/channels.m3u. |
| 4 | XMLTV | Opens the programme guide at /iptv/xmltv.xml. |
| 5 | API | Opens Swagger UI at /docs. |
| 6 | Appearance | Toggles light and dark appearance. |
| 7 | Online | Shows whether the WebUI can reach the StreamTV API. |
| 8 | Dashboard | Platform status overview. |
| 9 | Player | Browser preview of live channels. |
| 10 | Manage Channels | Channel inventory, enablement, icons, and preview. |
| 11 | Channel Builder | Guided channel creation from Archive.org or YouTube. |
| 12 | Import Channels | Load channel YAML from disk. |
| 13 | Media Items | Ingested asset library. |
| 14 | Playlists | Playlist inventory and channel mapping. |
| 15 | Playouts | Live schedule state and playout refresh. |
| 16 | Schedules | Read-only on-disk YAML schedule inventory. |
| 17 | Settings Overview | Hub for transcoding, tuner, Plex, auth, backup, and updates. |
| 18 | Transcoding | Global FFmpeg runtime and optional channel profiles. |
| 19 | HDHomeRun | Virtual tuner identity, tuner count, and SSDP. |
| 20 | Playout | How many days of schedule are built ahead. |
| 21 | Plex API | Plex Media Server URL and token for guide reload. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Navigate | Sidebar link | Opens that admin screen | Active item is highlighted |
| Export lineup | M3U / XMLTV | Opens tuner playlist or guide | Used by Plex, Emby, Jellyfin |
| Inspect API | API | Opens Swagger UI | ReDoc is under Help |
| Find a screen | Search or / | Jumps to a matching page | Also searches channels and media |

## Also on this screen

Sidebar items below the fold, documented on their own pages: Source Authentication, Backup & Restore, Updates, Troubleshooting scripts, Health Check, Test Stream, Cache Status, Streaming Logs, Plex Server Logs, and the Documentation menu.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
