# WebUI — Settings

[WebUI index](WebUI) · [Shell](WebUI-Shell)

This section covers the Settings screens. Each screen has its own page with a numbered screenshot, callout map, and function matrix.

## Screens

- [Settings Overview](WebUI-Settings-Overview) — `/settings` — Settings hub. Each card opens one settings screen.
- [Transcoding](WebUI-Transcoding) — `/settings/transcoding` — Hub for global FFmpeg runtime and optional per-channel profiles. Live TV remuxes at source resolution unless a profile is bound.
- [FFmpeg Settings](WebUI-FFmpeg) — `/settings/ffmpeg` — Binary paths, log level, Mac performance preset, hardware acceleration, thread count, and additional flags.
- [FFmpeg Profiles](WebUI-FFmpeg-Profiles) — `/settings/ffmpeg-profiles` — Optional encode templates. Default Live TV remuxes at source resolution.
- [HDHomeRun Settings](WebUI-HDHomeRun) — `/settings/hdhr` — Virtual tuner identity used by Plex, Emby, and Jellyfin.
- [Playout Settings](WebUI-Playout-Settings) — `/settings/playout` — Controls how many days ahead playout schedules are built for EPG and streaming.
- [Plex API Integration](WebUI-Plex-API) — `/settings/plex` — Plex Media Server credentials for EPG guide reload. This is not a Plex library browser.
- [Source Authentication](WebUI-Source-Authentication) — `/settings/auth` — Entry point for YouTube and Archive.org credentials used by Channel Builder and playout.
- [Backup and Restore](WebUI-Backup-and-Restore) — `/settings/backup` — Portable backups of settings, channels, schedules, and secrets.
- [Updates](WebUI-Updates) — `/settings/updates` — Shows the installed version, checks for a newer release, and can download or apply an update.
- [AI Ops](WebUI-AI-Ops) — `/settings/ai-ops` — Optional monitoring MCP and gated heals. Playout does not require it. Live heals need an apply window.

## Section matrix

| Screen | URL | Primary job |
|--------|-----|-------------|
| [Settings Overview](WebUI-Settings-Overview) | `/settings` | Settings hub. Each card opens one settings screen. |
| [Transcoding](WebUI-Transcoding) | `/settings/transcoding` | Hub for global FFmpeg runtime and optional per-channel profiles. Live TV remuxes at source resolution unless a profile is bound. |
| [FFmpeg Settings](WebUI-FFmpeg) | `/settings/ffmpeg` | Binary paths, log level, Mac performance preset, hardware acceleration, thread count, and additional flags. |
| [FFmpeg Profiles](WebUI-FFmpeg-Profiles) | `/settings/ffmpeg-profiles` | Optional encode templates. Default Live TV remuxes at source resolution. |
| [HDHomeRun Settings](WebUI-HDHomeRun) | `/settings/hdhr` | Virtual tuner identity used by Plex, Emby, and Jellyfin. |
| [Playout Settings](WebUI-Playout-Settings) | `/settings/playout` | Controls how many days ahead playout schedules are built for EPG and streaming. |
| [Plex API Integration](WebUI-Plex-API) | `/settings/plex` | Plex Media Server credentials for EPG guide reload. This is not a Plex library browser. |
| [Source Authentication](WebUI-Source-Authentication) | `/settings/auth` | Entry point for YouTube and Archive.org credentials used by Channel Builder and playout. |
| [Backup and Restore](WebUI-Backup-and-Restore) | `/settings/backup` | Portable backups of settings, channels, schedules, and secrets. |
| [Updates](WebUI-Updates) | `/settings/updates` | Shows the installed version, checks for a newer release, and can download or apply an update. |
| [AI Ops](WebUI-AI-Ops) | `/settings/ai-ops` | Optional monitoring MCP and gated heals. Playout does not require it. Live heals need an apply window. |
