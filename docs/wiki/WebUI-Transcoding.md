# Transcoding

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/transcoding` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Hub for global FFmpeg runtime and optional per-channel profiles. Live TV remuxes at source resolution unless a profile is bound.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Transcoding](images/webui/11-transcoding.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Settings Overview | Returns to the settings hub. |
| 2 | Global FFmpeg | Opens binary paths, hardware acceleration, threads, and runtime flags. |
| 3 | Channel profiles | Opens optional encode templates. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Set runtime | Global FFmpeg | Saves ffmpeg/ffprobe paths and acceleration | Restart or kickstart after path changes |
| Optional encode | Channel profiles | Creates named templates | Unbound channels stay source-resolution remux |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
