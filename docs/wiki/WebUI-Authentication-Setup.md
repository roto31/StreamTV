# Authentication Setup

**Area:** [Authentication](WebUI-Authentication) · **URL:** `/auth/setup` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Combined sign-in page for Archive.org and YouTube.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Authentication Setup](images/webui/32-auth-setup.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Archive.org Sign-In | Log in so gated Archive media can be accessed. Credentials stay on the host. |
| 2 | YouTube Authentication | Sign in to reach account or age-restricted YouTube media. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Archive | Archive form | Stores Archive session cookies | Required for gated collections |
| YouTube | YouTube form | Stores YouTube cookies or starts OAuth | See YouTube Authentication |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
