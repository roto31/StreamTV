# Playout Settings

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/playout` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Controls how many days ahead playout schedules are built for EPG and streaming.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playout Settings](images/webui/15-playout.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Reload | Reloads the saved horizon. |
| 2 | Save Changes | Stores the horizon. The next EPG request uses it. No server restart. |
| 3 | Playout Days To Build | Days ahead to generate, 1 to 14. Default shown on this host is the saved value. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Short horizon | 1 day | Faster EPG updates | Less guide lookahead |
| Normal horizon | 3 to 7 days | Balance of guide depth and build time | Recommended for most installs |
| Long horizon | up to 14 days | More guide data | Longer generation and more memory |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
