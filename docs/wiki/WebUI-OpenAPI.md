# OpenAPI Swagger

**Area:** [Help](WebUI-Help) · **URL:** `/docs` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Interactive OpenAPI browser for the StreamTV HTTP API. The app-bar API link opens this page.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![OpenAPI Swagger](images/webui/42-openapi.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Title | API name, version, and OpenAPI version. |
| 2 | Tag group | Endpoints grouped by area, such as Channels. |
| 3 | Operation row | Expand a row to see parameters and try the request. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Browse | /docs | Lists HTTP operations | CSP can leave some CDN assets blank; /openapi.json still works |
| Try | Expand + Try it out | Sends a request from the browser | Do not paste secrets into a shared screenshot |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
