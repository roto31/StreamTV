# Plex API Integration

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/plex` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Plex Media Server credentials for EPG guide reload. This is not a Plex library browser.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Plex API Integration](images/webui/16-plex.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Test Connection | Checks that the Plex server answers and the token is accepted. |
| 2 | Reload | Reloads saved Plex settings. |
| 3 | Save Changes | Stores URL, token, and enable flags. |
| 4 | Enable Plex API Integration | Turns on guide reload, channel mapping, and schedule management hooks. |
| 5 | Plex Server URL | Base URL of Plex Media Server. |
| 6 | Authentication Token | Plex token. Stored masked. |
| 7 | Show or hide token | Reveals the token field while editing. |
| 8 | Use Plex API for EPG Enhancement | Uses the Plex API for guide generation and metadata enrichment. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Save credentials | URL + token + Save | Stores Plex API access | Token is a secret; do not publish it |
| Verify | Test Connection | Reports connectivity | Does not reload the guide by itself |
| Guide reload | EPG Enhancement enabled | StreamTV can ask Plex to reload Live TV guide | Collections library browse is retired |

## Also on this screen

Connection Status stays idle until Test Connection is clicked. The lower section explains how to copy a Plex token from browser developer tools.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
