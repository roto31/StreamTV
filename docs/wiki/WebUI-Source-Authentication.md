# Source Authentication

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/auth` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Entry point for YouTube and Archive.org credentials used by Channel Builder and playout.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Source Authentication](images/webui/17-auth.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | YouTube | Opens cookie, OAuth, and passkey setup. |
| 3 | Archive.org | Opens account login and cookie upload. |
| 4 | Plex API Token | Points to Settings → Plex API for guide-reload credentials. |
| 5 | Channel Builder Auth | Notes that Builder can also sign in during assembly. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| YouTube access | YouTube card | Opens YouTube authentication | Needed for age-restricted or account media |
| Archive access | Archive.org card | Opens Archive authentication | Needed for gated Archive items |
| Plex token | Plex API Token card | Opens Plex settings | Separate from source cookies |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
