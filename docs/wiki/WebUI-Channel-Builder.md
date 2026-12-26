# Channel Builder

**Area:** [Channels](WebUI-Channels) · **URL:** `/builder` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Six-step wizard that builds a channel from Archive.org or YouTube links. The sidebar is hidden; Back to StreamTV returns to the dashboard.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Channel Builder](images/webui/04-builder.png)

## Callout map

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

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Pick source | Archive.org or YouTube | Sets URL rules for later steps | Custom sources are documented, not first-party playout |
| Authenticate | Sign In step | Uses saved YouTube or Archive credentials | Gated Archive items need cookies |
| Resolve | URLs → Next | Expands collections and checks each link | Failed links stay visible on review |
| Build | Review → Build | Creates the channel, playlist, and schedule | Does not replace YAML import |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
