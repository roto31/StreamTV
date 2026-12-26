# Health Check

**Area:** [Troubleshooting](WebUI-Troubleshooting) · **URL:** `/health-check` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Quick, detailed, and per-component health checks.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Health Check](images/webui/22-health-check.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Run Quick Check | Runs the short platform check and fills Overall Status. |
| 2 | Overall Status | Healthy, warning, and error counts from the last quick check. |
| 3 | Analyze Logs | When checked, the detailed check also analyzes logs. |
| 4 | Run Detailed Check | Runs the longer check. |
| 5 | Check Server | Checks that the server is running. |
| 6 | Check FFmpeg | Verifies the FFmpeg installation. |
| 7 | Check Database | Checks database connectivity. |
| 8 | Check Network | Tests network connectivity. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Quick | Run Quick Check | Updates Overall Status | Does not replace a tune test |
| Detailed | Run Detailed Check | Runs the full component set | Analyze Logs includes log findings |
| One component | Check Server / FFmpeg / Database / Network / Channels / Logs | Runs only that check | Result appears under the button |

## Also on this screen

Below the fold: Check Channels verifies channel status, and Analyze Logs runs the log component check.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
