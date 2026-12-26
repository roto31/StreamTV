# Archive.org Authentication

**Area:** [Authentication](WebUI-Authentication) · **URL:** `/api/auth/archive` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Shows Archive.org cookie authentication used for gated items and playout.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Archive.org Authentication](images/webui/34-archive-auth.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Status | Authenticated means the Archive cookies file is configured and working. |
| 2 | Remove Authentication | Deletes stored Archive authentication. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Sign in | Login or cookie upload | Stores Archive cookies | Warm and playout probes must send the same cookies |
| Sign out | Remove Authentication | Clears Archive cookies | Gated items then fail closed |

## Also on this screen

When not authenticated, this page accepts Archive.org login or a cookie upload. Anonymous probes can see 401 on gated items even when signed-in playback works.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
