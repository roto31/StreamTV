# Channels

[WebUI](WebUI)

Sidebar heading **Channels**.

## Screens

- [Manage Channels](#manage-channels)
- [Channel Builder](#channel-builder)
- [Import Channels](#import-channels)

## Manage Channels

**URL:** `/channels`

Inventory of IPTV channels. Add a channel, show disabled channels, and use per-row actions.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Manage Channels](images/webui/03-channels.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Add Channel | Opens the create dialog: number, name, group, playout mode, and related fields. |
| 2 | Show Disabled | Includes disabled channels in the table. |
| 3 | Number | Tuner channel number. |
| 4 | Logo | Channel icon. The small image button uploads or replaces the icon. |
| 5 | Name | Display name shown in the guide and tuner clients. |
| 6 | Group | Guide group. |
| 7 | Playout Mode | Continuous keeps the timeline. On-demand starts from the beginning. |
| 8 | Preview | Opens /player for that channel. |
| 9 | Status | Enabled or disabled. |
| 10 | Download YAML | Exports that channel as YAML. |
| 11 | Edit | Edits a database channel. YAML-sourced channels are locked. |
| 12 | Enable / disable | Toggles whether the channel can be tuned. |
| 13 | Delete | Deletes a database channel. YAML-sourced channels cannot be deleted here. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Create | Add Channel → Save | Adds a database channel | YAML channels are imported or built, then locked here |
| Preview | Play icon | Opens Player on that number | Disabled channels cannot preview |
| Export | Download icon | Downloads channel YAML | Use Import to load YAML back |
| Retire from tune | Eye icon | Disables the channel | Show Disabled reveals it again |

## Channel Builder

**URL:** `/builder`

Six-step wizard that builds a channel from Archive.org or YouTube links. The sidebar is hidden; Back to StreamTV returns to the dashboard.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Channel Builder](images/webui/04-builder.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Back to StreamTV | Leaves the wizard and returns to the dashboard. |
| 2 | 1. Source | Choose Archive.org or YouTube. |
| 3 | 2. Sign In | Confirm source authentication before resolving links. |
| 4 | 3. URLs | Paste or drop video, playlist, collection, or show URLs. Collections expand on resolve. Maximum 500 URLs per batch. |
| 5 | 4. Order & Fillers | Choose As Added, Chronological, or Shuffle, and attach filler clips. |
| 6 | 5. Channel Info | Set number, name, group, collection, metadata enrichment, and EPG sync. |
| 7 | 6. Review | Review the draft and build the channel. |
| 8 | Archive.org | Selects Archive.org as the link source. |
| 9 | YouTube | Selects YouTube as the link source. |
| 10 | Download guide (PDF) | Downloads the custom-sources guide. |
| 11 | Read on GitHub Wiki | Opens the custom-sources wiki page. |
| 12 | Back | Returns to the previous step. Disabled on step 1. |
| 13 | Next | Advances after the current step is valid. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Pick source | Archive.org or YouTube | Sets URL rules for later steps | Custom sources are documented, not first-party playout |
| Authenticate | Sign In step | Uses saved YouTube or Archive credentials | Gated Archive items need cookies |
| Resolve | URLs → Next | Expands collections and checks each link | Failed links stay visible on review |
| Build | Review → Build | Creates the channel, playlist, and schedule | Does not replace YAML import |

## Import Channels

**URL:** `/import`

Loads an existing channel YAML file. Use this to migrate or bulk-load channels. Channel Builder creates channels from source URLs instead.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Import Channels](images/webui/05-import.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | YAML Format | The file must contain a channels list. Each channel needs number, name, and stream entries. Group, enabled, and collections are optional. |
| 2 | Channel Builder vs Import | Import loads YAML. Builder resolves source URLs and writes YAML plus schedules. |
| 3 | File drop zone | Drop a YAML file or open the picker. After a file is chosen, Import Channels submits it. Clear selection removes the chosen file. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Choose file | Drop zone or picker | Stages one YAML file | Import stays disabled until a file is selected |
| Import | Import Channels | Creates or updates channels from the file | Review the result banner before tuning |
| Clear | Clear selection | Removes the staged file | Does not change existing channels |
