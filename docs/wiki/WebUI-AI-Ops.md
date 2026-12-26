# AI Ops

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/ai-ops` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Optional monitoring MCP and gated heals. Playout does not require it. Live heals need an apply window.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![AI Ops](images/webui/20-ai-ops.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Status | Mode, package, app install state, and whether an apply window is open. |
| 2 | Profile | observe is read-only. heal is gated. |
| 3 | Host checkboxes | Choose which AI hosts receive MCP wiring. |
| 4 | Enable Ops MCP | Writes the selected host wiring. |
| 5 | Remove wiring | Removes Ops MCP host wiring. |
| 6 | Open apply window (30m) | Opens a 30-minute window for gated live heals. |
| 7 | Close window | Closes the apply window. |
| 8 | Run watcher once | Runs one watcher pass. |
| 9 | Build local .app | Builds the local AI Ops app. |
| 10 | Install .app | Installs the app into the user Applications folder. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Observe | Profile observe + Enable | Wires read-only monitoring | Does not heal |
| Allow heals | Open apply window | Permits gated heals for 30 minutes | Close window ends that permission |
| Remove | Remove wiring | Deletes host MCP entries | Playout continues |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
