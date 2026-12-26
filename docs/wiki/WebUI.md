# WebUI

StreamTV WebUI is the browser admin for the local server, usually `http://127.0.0.1:8410/`. The macOS app can show the same UI in its Web UI sidebar.

This wiki section is split by function area. Each screen has its own page. Screenshots use numbered callouts. When a screen has many controls, the number is defined in the callout map. Primary buttons also have an arrow and a text box.

## Start here

- [WebUI Shell](WebUI-Shell) — app bar and sidebar
- [Dashboard and Player](WebUI-Dashboard-and-Player)
- [Channels](WebUI-Channels)
- [Media](WebUI-Media)
- [Scheduling](WebUI-Scheduling)
- [Settings](WebUI-Settings)
- [Troubleshooting](WebUI-Troubleshooting)
- [System logs](WebUI-System-Logs)
- [Help](WebUI-Help)
- [Authentication and setup](WebUI-Authentication)

## Screen matrix

| Area | Screen | URL |
|------|--------|-----|
| Shell | [WebUI Shell](WebUI-Shell) | shared chrome |
| Dashboard and Player | [Dashboard](WebUI-Dashboard) | `/` |
| Dashboard and Player | [Player](WebUI-Player) | `/player` |
| Channels | [Manage Channels](WebUI-Manage-Channels) | `/channels` |
| Channels | [Channel Builder](WebUI-Channel-Builder) | `/builder` |
| Channels | [Import Channels](WebUI-Import-Channels) | `/import` |
| Media | [Media Items](WebUI-Media-Items) | `/media` |
| Media | [Playlists](WebUI-Playlists) | `/playlists` |
| Scheduling | [Playouts](WebUI-Playouts) | `/playouts` |
| Scheduling | [Schedules](WebUI-Schedules) | `/schedules` |
| Settings | [Settings Overview](WebUI-Settings-Overview) | `/settings` |
| Settings | [Transcoding](WebUI-Transcoding) | `/settings/transcoding` |
| Settings | [FFmpeg Settings](WebUI-FFmpeg) | `/settings/ffmpeg` |
| Settings | [FFmpeg Profiles](WebUI-FFmpeg-Profiles) | `/settings/ffmpeg-profiles` |
| Settings | [HDHomeRun Settings](WebUI-HDHomeRun) | `/settings/hdhr` |
| Settings | [Playout Settings](WebUI-Playout-Settings) | `/settings/playout` |
| Settings | [Plex API Integration](WebUI-Plex-API) | `/settings/plex` |
| Settings | [Source Authentication](WebUI-Source-Authentication) | `/settings/auth` |
| Settings | [Backup and Restore](WebUI-Backup-and-Restore) | `/settings/backup` |
| Settings | [Updates](WebUI-Updates) | `/settings/updates` |
| Settings | [AI Ops](WebUI-AI-Ops) | `/settings/ai-ops` |
| Troubleshooting | [Troubleshooting Scripts](WebUI-Troubleshooting-Scripts) | `/settings/troubleshooting` |
| Troubleshooting | [Health Check](WebUI-Health-Check) | `/health-check` |
| Troubleshooting | [Test Stream](WebUI-Test-Stream) | `/test-stream` |
| Troubleshooting | [Cache Status](WebUI-Cache-Status) | `/cache` |
| System logs | [Streaming Logs](WebUI-Streaming-Logs) | `/logs` |
| System logs | [Plex Server Logs](WebUI-Plex-Server-Logs) | `/plex-logs` |
| Help | [Documentation](WebUI-Documentation) | `/documentation` |
| Help | [Quick Start guide](WebUI-Guide-Quick-Start) | `/docs/quick_start` |
| Help | [Beginner guide](WebUI-Guide-Beginner) | `/docs/beginner` |
| Help | [Installation guide](WebUI-Guide-Installation) | `/docs/installation` |
| Help | [Path Independence guide](WebUI-Guide-Path-Independence) | `/docs/path_independence` |
| Help | [GUI Installer guide](WebUI-Guide-GUI-Installer) | `/docs/gui_installer` |
| Help | [SwiftUI Installer guide](WebUI-Guide-SwiftUI-Installer) | `/docs/swiftui_installer` |
| Help | [SwiftUI Complete guide](WebUI-Guide-SwiftUI-Complete) | `/docs/swiftui_readme` |
| Help | [SwiftUI Quick Start guide](WebUI-Guide-SwiftUI-Quick-Start) | `/docs/swiftui_quick_start` |
| Help | [Building SwiftUI guide](WebUI-Guide-SwiftUI-Build) | `/docs/swiftui_build` |
| Help | [Troubleshooting guide](WebUI-Guide-Troubleshooting) | `/docs/troubleshooting` |
| Help | [OpenAPI Swagger](WebUI-OpenAPI) | `/docs` |
| Help | [ReDoc](WebUI-ReDoc) | `/redoc` |
| Authentication and setup | [First-run Setup](WebUI-First-Run-Setup) | `/setup` |
| Authentication and setup | [Authentication Setup](WebUI-Authentication-Setup) | `/auth/setup` |
| Authentication and setup | [YouTube Authentication](WebUI-YouTube-Authentication) | `/api/auth/youtube` |
| Authentication and setup | [Archive.org Authentication](WebUI-Archive-Authentication) | `/api/auth/archive` |

## Retired routes

| Old URL | Current behavior |
|---------|------------------|
| `/collections` | Redirects to `/media` |
| `/settings/resolutions` | Redirects to `/settings/ffmpeg` |
| `/settings/watermarks` | Redirects to `/settings` |

Public screenshots blur channel inventory, host paths, device identifiers, and log bodies. Use the live WebUI for host-specific values.
