# Updates

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/updates` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Shows the installed version, checks for a newer release, and can download or apply an update.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Updates](images/webui/19-updates.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Version panel | Current version, install mode, and latest-version check. |
| 2 | Agree checkbox | Must be checked before Update is enabled. Apply backs up first and rolls back on failure. |
| 3 | Update | Downloads and applies the release after agreement. |
| 4 | Download DMG | Downloads the macOS disk image without applying it. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Check | Page load | Compares installed version with the latest release | A network or certificate error is shown in the panel |
| Apply | Agree + Update | Backs up, applies, and can roll back | Idle status means no apply is running |
| Manual install | Download DMG | Saves the disk image | Does not change the running install |

## Also on this screen

If the latest-version check cannot reach the release host, the page shows the fetch error and leaves Update unavailable.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
