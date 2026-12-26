# FFmpeg Profiles

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/ffmpeg-profiles` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Optional encode templates. Default Live TV remuxes at source resolution.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![FFmpeg Profiles](images/webui/13-ffmpeg-profiles.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Transcoding | Returns to the Transcoding hub. |
| 2 | Add Profile | Starts a new profile in the form below. |
| 3 | Edit | Loads that profile into the form. |
| 4 | Delete | Removes the profile. |
| 5 | Name | Profile name. Required. |
| 6 | Thread Count | 0 means auto. |
| 7 | Hardware Acceleration | Software or a hardware encoder for this profile. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Create | Add Profile + save | Stores a named template | Unused until bound to a channel |
| Change | Edit | Updates codec and bitrate fields | Does not change unbound channels |
| Remove | Delete | Deletes the template | Bound channels should be checked first |

## Also on this screen

The form continues below the fold with video and audio codec, bitrate, and scale fields. A profile does nothing until a channel binds it.

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
