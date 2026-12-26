# Import Channels

**Area:** [Channels](WebUI-Channels) · **URL:** `/import` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Loads an existing channel YAML file. Use this to migrate or bulk-load channels. Channel Builder creates channels from source URLs instead.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Import Channels](images/webui/05-import.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | YAML Format | The file must contain a channels list. Each channel needs number, name, and stream entries. Group, enabled, and collections are optional. |
| 2 | Channel Builder vs Import | Import loads YAML. Builder resolves source URLs and writes YAML plus schedules. |
| 3 | File drop zone | Drop a YAML file or open the picker. After a file is chosen, Import Channels submits it. Clear selection removes the chosen file. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Choose file | Drop zone or picker | Stages one YAML file | Import stays disabled until a file is selected |
| Import | Import Channels | Creates or updates channels from the file | Review the result banner before tuning |
| Clear | Clear selection | Removes the staged file | Does not change existing channels |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
