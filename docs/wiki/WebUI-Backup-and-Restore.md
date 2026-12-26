# Backup and Restore

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/backup` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Portable backups of settings, channels, schedules, and secrets.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Backup and Restore](images/webui/18-backup.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Credentials warning | Backup zips contain API tokens, cookies, and secrets.env. Treat them as a password store. |
| 2 | Backup now | Writes a fresh backup immediately. |
| 3 | Download latest | Downloads the newest backup zip. |
| 4 | Restore from zip | Uploads a zip. With Validate only checked, this is a dry run. |
| 5 | Validate only (dry run) | Checks the zip and does not apply it. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Manual backup | Backup now | Writes the latest zip | Automatic backup still runs after changes |
| Take a copy off-box | Download latest | Downloads the zip | Store it like a password |
| Check a zip | Restore + Validate only | Dry-run restore | No files are replaced |
| Apply a zip | Restore with Validate off | Stages restore and requires a server restart | FFmpeg and cache paths stay machine-local |

## Also on this screen

StreamTV also writes streamtv-backup-latest.zip automatically after settings, channel, or schedule changes, with a short debounce. On a new Mac, download the latest zip, then Restore, or use the macOS app first-launch Restore. Restore stops the zip and restarts a server. Machine-local FFmpeg and cache paths are not applied on restore.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
