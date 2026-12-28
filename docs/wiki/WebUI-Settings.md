# Settings

[WebUI](WebUI)

Sidebar heading **Settings**. Transcoding opens FFmpeg Settings and FFmpeg Profiles. Source Authentication opens YouTube and Archive.org sign-in. Tunarr Remote Streams and AI Ops are opened from Settings overview cards.

## Screens

- [Overview](#overview)
- [Transcoding](#transcoding)
- [FFmpeg Settings](#ffmpeg-settings)
- [FFmpeg Profiles](#ffmpeg-profiles)
- [HDHomeRun](#hdhomerun)
- [Playout](#playout)
- [Plex API](#plex-api)
- [Source Authentication](#source-authentication)
- [Authentication Setup](#authentication-setup)
- [YouTube Authentication](#youtube-authentication)
- [Archive.org Authentication](#archive-org-authentication)
- [Backup & Restore](#backup--restore)
- [Updates](#updates)
- [Tunarr Remote Streams](#tunarr-remote-streams)
- [AI Ops](#ai-ops)

## Overview

**URL:** `/settings`

Settings hub. Each card opens one settings screen.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Settings Overview](images/webui/10-settings.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Transcoding | FFmpeg binaries and optional channel profiles. |
| 2 | HDHomeRun | Virtual tuner, discovery, and device ID. |
| 3 | Playout | Continuous playout and schedule horizon. |
| 4 | Plex API | Server URL, token, and EPG guide reload. |
| 5 | Source Authentication | YouTube and Archive.org sign-in. |
| 6 | Backup & Restore | Automatic zip of settings, channels, and schedules. |
| 7 | Updates | Version, release notes, apply, and DMG download. |
| 8 | AI Ops | Optional monitoring MCP. Not required for playout. |
| 9 | Troubleshooting | Diagnostic and playback scripts. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Open a settings screen | Card click | Navigates to that settings page | Sidebar Settings group reaches the same pages |
| Optional ops | AI Ops card | Opens monitoring controls | Playout does not require AI Ops |
| Tunarr | Tunarr Remote Streams card | Opens the Tunarr publishing page | Card sits between Updates and AI Ops; the screenshot predates it |

## Transcoding

**URL:** `/settings/transcoding`

Hub for global FFmpeg runtime and optional per-channel profiles. Live TV remuxes at source resolution unless a profile is bound.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Transcoding](images/webui/11-transcoding.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | Global FFmpeg | Opens binary paths, hardware acceleration, threads, and runtime flags. |
| 3 | Channel profiles | Opens optional encode templates. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Set runtime | Global FFmpeg | Saves ffmpeg/ffprobe paths and acceleration | Restart or kickstart after path changes |
| Optional encode | Channel profiles | Creates named templates | Unbound channels stay source-resolution remux |

## FFmpeg Settings

**URL:** `/settings/ffmpeg`

Binary paths, log level, Mac performance preset, hardware acceleration, thread count, and additional flags.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![FFmpeg Settings](images/webui/12-ffmpeg.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Reload | Reloads saved FFmpeg settings. |
| 2 | Save Changes | Writes the form to configuration. |
| 3 | ffmpeg Path | Path to the ffmpeg binary. |
| 4 | ffprobe Path | Path to the ffprobe binary. |
| 5 | Log Level | FFmpeg log verbosity. |
| 6 | Mac | Performance preset that fills thread count. Custom leaves threads editable. |
| 7 | Threads | 0 lets FFmpeg decide. |
| 8 | Hardware Acceleration | Encoder path, such as VideoToolbox on Apple hardware. |
| 9 | Device | Hardware device identifier when acceleration needs one. |
| 10 | Additional Flags | Extra runtime flags appended to FFmpeg. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Point at binaries | ffmpeg / ffprobe Path | Tells StreamTV which tools to run | Homebrew Apple Silicon is typically /opt/homebrew/bin |
| Choose encode path | Hardware Acceleration | Selects software or hardware encode | Live TV default remains source-resolution remux unless a profile is bound |
| Persist | Save Changes | Stores settings | Reload discards unsaved edits |

## FFmpeg Profiles

**URL:** `/settings/ffmpeg-profiles`

Optional encode templates. Default Live TV remuxes at source resolution.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![FFmpeg Profiles](images/webui/13-ffmpeg-profiles.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Transcoding | Returns to the Transcoding hub. |
| 2 | Add Profile | Starts a new profile in the form below. |
| 3 | Edit | Loads that profile into the form. |
| 4 | Delete | Removes the profile. |
| 5 | Name | Profile name. Required. |
| 6 | Thread Count | 0 means auto. |
| 7 | Hardware Acceleration | Software or a hardware encoder for this profile. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Create | Add Profile + save | Stores a named template | Unused until bound to a channel |
| Change | Edit | Updates codec and bitrate fields | Does not change unbound channels |
| Remove | Delete | Deletes the template | Bound channels should be checked first |

### Also on this screen

The form continues below the fold with video and audio codec, bitrate, and scale fields. A profile does nothing until a channel binds it.

## HDHomeRun

**URL:** `/settings/hdhr`

Virtual tuner identity used by Plex, Emby, and Jellyfin.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![HDHomeRun Settings](images/webui/14-hdhr.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Reload | Reloads saved HDHomeRun settings. |
| 2 | Save Changes | Writes tuner settings. |
| 3 | Enable HDHomeRun Emulation | Lets media servers discover StreamTV as a tuner. |
| 4 | Device ID | 8-character hexadecimal tuner identifier. Each running instance needs a unique ID. |
| 5 | Friendly Name | Name shown in media-server clients. |
| 6 | Tuner Count | Virtual tuners, 1 to 16. Each tuner can stream one channel at a time. |
| 7 | Enable SSDP Discovery | Advertises the tuner on UDP port 1900. If off, add the device manually from /hdhomerun/discover.json. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Advertise | Emulation + SSDP | Plex can discover the tuner | SSDP needs UDP 1900 |
| Identify | Device ID + Friendly Name | Sets the tuner identity clients store | Changing Device ID requires rediscovery |
| Capacity | Tuner Count | Limits simultaneous tunes | A busy tuner makes the next client wait or fail |

## Playout

**URL:** `/settings/playout`

Controls how many days ahead playout schedules are built for EPG and streaming.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Playout Settings](images/webui/15-playout.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Reload | Reloads the saved horizon. |
| 2 | Save Changes | Stores the horizon. The next EPG request uses it. No server restart. |
| 3 | Playout Days To Build | Days ahead to generate, 1 to 14. Default shown on this host is the saved value. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Short horizon | 1 day | Faster EPG updates | Less guide lookahead |
| Normal horizon | 3 to 7 days | Balance of guide depth and build time | Recommended for most installs |
| Long horizon | up to 14 days | More guide data | Longer generation and more memory |

## Plex API

**URL:** `/settings/plex`

Plex Media Server credentials for EPG guide reload. This is not a Plex library browser.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Plex API Integration](images/webui/16-plex.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Test Connection | Checks that the Plex server answers and the token is accepted. |
| 2 | Reload | Reloads saved Plex settings. |
| 3 | Save Changes | Stores URL, token, and enable flags. |
| 4 | Enable Plex API Integration | Turns on guide reload, channel mapping, and schedule management hooks. |
| 5 | Plex Server URL | Base URL of Plex Media Server. |
| 6 | Authentication Token | Plex token. Stored masked. |
| 7 | Show or hide token | Reveals the token field while editing. |
| 8 | Use Plex API for EPG Enhancement | Uses the Plex API for guide generation and metadata enrichment. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Save credentials | URL + token + Save | Stores Plex API access | Token is a secret; do not publish it |
| Verify | Test Connection | Reports connectivity | Does not reload the guide by itself |
| Guide reload | EPG Enhancement enabled | StreamTV can ask Plex to reload Live TV guide | Collections library browse is retired |

### Also on this screen

Connection Status stays idle until Test Connection is clicked. The lower section explains how to copy a Plex token from browser developer tools.

## Source Authentication

**URL:** `/settings/auth`

Entry point for YouTube and Archive.org credentials used by Channel Builder and playout.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Source Authentication](images/webui/17-auth.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | YouTube | Opens cookie, OAuth, and passkey setup. |
| 3 | Archive.org | Opens account login and cookie upload. |
| 4 | Plex API Token | Points to Settings → Plex API for guide-reload credentials. |
| 5 | Channel Builder Auth | Notes that Builder can also sign in during assembly. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| YouTube access | YouTube card | Opens YouTube authentication | Needed for age-restricted or account media |
| Archive access | Archive.org card | Opens Archive authentication | Needed for gated Archive items |
| Plex token | Plex API Token card | Opens Plex settings | Separate from source cookies |

## Authentication Setup

**URL:** `/auth/setup`

Combined sign-in page for Archive.org and YouTube.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Authentication Setup](images/webui/32-auth-setup.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Archive.org Sign-In | Log in so gated Archive media can be accessed. Credentials stay on the host. |
| 2 | YouTube Authentication | Sign in to reach account or age-restricted YouTube media. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Archive | Archive form | Stores Archive session cookies | Required for gated collections |
| YouTube | YouTube form | Stores YouTube cookies or starts OAuth | See YouTube Authentication |

## YouTube Authentication

**URL:** `/api/auth/youtube`

Shows YouTube authentication state and the cookie or OAuth setup steps.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![YouTube Authentication](images/webui/33-youtube-auth.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Back link | Returns to Source Authentication. |
| 2 | Status | Authenticated means a cookies file is present and working. |
| 3 | Remove Authentication | Deletes the stored YouTube authentication. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Cookie method | Upload cookies.txt | Stores the exported browser cookies | Re-export after the browser session changes |
| OAuth method | OAuth setup | Uses a Google OAuth client | Passkey flow is a separate YouTube auth page |
| Sign out | Remove Authentication | Clears stored YouTube auth | Age-restricted items stop resolving until sign-in returns |

### Also on this screen

When not authenticated, the page offers cookie upload and OAuth. Cookies are exported from a signed-in browser and uploaded here. OAuth needs a Google OAuth client.

## Archive.org Authentication

**URL:** `/api/auth/archive`

Shows Archive.org cookie authentication used for gated items and playout.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Archive.org Authentication](images/webui/34-archive-auth.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Status | Authenticated means the Archive cookies file is configured and working. |
| 2 | Remove Authentication | Deletes stored Archive authentication. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Sign in | Login or cookie upload | Stores Archive cookies | Warm and playout probes must send the same cookies |
| Sign out | Remove Authentication | Clears Archive cookies | Gated items then fail closed |

### Also on this screen

When not authenticated, this page accepts Archive.org login or a cookie upload. Anonymous probes can see 401 on gated items even when signed-in playback works.

## Backup & Restore

**URL:** `/settings/backup`

Portable backups of settings, channels, schedules, and secrets.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Backup and Restore](images/webui/18-backup.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Credentials warning | Backup zips contain API tokens, cookies, and secrets.env. Treat them as a password store. |
| 2 | Backup now | Writes a fresh backup immediately. |
| 3 | Download latest | Downloads the newest backup zip. |
| 4 | Restore from zip | Uploads a zip. With Validate only checked, this is a dry run. |
| 5 | Validate only (dry run) | Checks the zip and does not apply it. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Manual backup | Backup now | Writes the latest zip | Automatic backup still runs after changes |
| Take a copy off-box | Download latest | Downloads the zip | Store it like a password |
| Check a zip | Restore + Validate only | Dry-run restore | No files are replaced |
| Apply a zip | Restore with Validate off | Stages restore and requires a server restart | FFmpeg and cache paths stay machine-local |

### Also on this screen

StreamTV also writes streamtv-backup-latest.zip automatically after settings, channel, or schedule changes, with a short debounce. On a new Mac, download the latest zip, then Restore, or use the macOS app first-launch Restore. Restore stops the zip and restarts a server. Machine-local FFmpeg and cache paths are not applied on restore.

## Updates

**URL:** `/settings/updates`

Shows the installed version, checks for a newer release, and can download or apply an update.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Updates](images/webui/19-updates.png)

### Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Version panel | Current version, install mode, and latest-version check. |
| 2 | Agree checkbox | Must be checked before Update is enabled. Apply backs up first and rolls back on failure. |
| 3 | Update | Downloads and applies the release after agreement. |
| 4 | Download DMG | Downloads the macOS disk image without applying it. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Check | Page load | Compares installed version with the latest release | A network or certificate error is shown in the panel |
| Apply | Agree + Update | Backs up, applies, and can roll back | Idle status means no apply is running |
| Manual install | Download DMG | Saves the disk image | Does not change the running install |

### Also on this screen

If the latest-version check cannot reach the release host, the page shows the fetch error and leaves Update unavailable.

## Tunarr Remote Streams

**URL:** `/settings/tunarr-remote`

Publishes StreamTV channels into Tunarr. Install the add-on first; see [Tunarr-Remote-Addon](Tunarr-Remote-Addon).

### Controls

| Item | Definition |
|------|------------|
| Channels | Number of enabled StreamTV channels. |
| Guide URL for Plex | XMLTV address to give Plex when Tunarr is the DVR device. |
| Last sync | Time of the last publish. |
| Tunarr | Whether Tunarr answers, its version and its channel and program counts. |
| Filter | Narrows the channel list by number or name. |
| Channel table | Select channels. Archive, YouTube and Via relay count the items from the last publish. |
| Tunarr URL | Address of the Tunarr server. |
| Dry-run selected / all | Builds the lineups and reports problems without changing Tunarr. |
| Publish selected / all | Creates or updates the channels in Tunarr. |

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Preview | Dry-run selected / all | JSON report below the buttons | No selection means every channel |
| Publish | Publish selected / all | Channels appear in Tunarr | Channels Tunarr already had are left alone |
| Guide | Guide URL for Plex | Plex maps decimal channels correctly | Use instead of Tunarr's own XMLTV URL |

## AI Ops

**URL:** `/settings/ai-ops`

Optional monitoring MCP and gated heals. Playout does not require it. Live heals need an apply window. The card appears only when the AI Ops package or app is installed.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![AI Ops](images/webui/20-ai-ops.png)

### Callout map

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

### Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Observe | Profile observe + Enable | Wires read-only monitoring | Does not heal |
| Allow heals | Open apply window | Permits gated heals for 30 minutes | Close window ends that permission |
| Remove | Remove wiring | Deletes host MCP entries | Playout continues |
