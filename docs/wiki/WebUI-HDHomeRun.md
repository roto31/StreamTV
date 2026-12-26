# HDHomeRun Settings

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/hdhr` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Virtual tuner identity used by Plex, Emby, and Jellyfin.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![HDHomeRun Settings](images/webui/14-hdhr.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Reload | Reloads saved HDHomeRun settings. |
| 2 | Save Changes | Writes tuner settings. |
| 3 | Enable HDHomeRun Emulation | Lets media servers discover StreamTV as a tuner. |
| 4 | Device ID | 8-character hexadecimal tuner identifier. Each running instance needs a unique ID. |
| 5 | Friendly Name | Name shown in media-server clients. |
| 6 | Tuner Count | Virtual tuners, 1 to 16. Each tuner can stream one channel at a time. |
| 7 | Enable SSDP Discovery | Advertises the tuner on UDP port 1900. If off, add the device manually from /hdhomerun/discover.json. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Advertise | Emulation + SSDP | Plex can discover the tuner | SSDP needs UDP 1900 |
| Identify | Device ID + Friendly Name | Sets the tuner identity clients store | Changing Device ID requires rediscovery |
| Capacity | Tuner Count | Limits simultaneous tunes | A busy tuner makes the next client wait or fail |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
