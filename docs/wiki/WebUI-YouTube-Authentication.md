# YouTube Authentication

**Area:** [Authentication](WebUI-Authentication) · **URL:** `/api/auth/youtube` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Shows YouTube authentication state and the cookie or OAuth setup steps.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![YouTube Authentication](images/webui/33-youtube-auth.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Back link | Returns to Source Authentication. |
| 2 | Status | Authenticated means a cookies file is present and working. |
| 3 | Remove Authentication | Deletes the stored YouTube authentication. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Cookie method | Upload cookies.txt | Stores the exported browser cookies | Re-export after the browser session changes |
| OAuth method | OAuth setup | Uses a Google OAuth client | Passkey flow is a separate YouTube auth page |
| Sign out | Remove Authentication | Clears stored YouTube auth | Age-restricted items stop resolving until sign-in returns |

## Also on this screen

When not authenticated, the page offers cookie upload and OAuth. Cookies are exported from a signed-in browser and uploaded here. OAuth needs a Google OAuth client.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
