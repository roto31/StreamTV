# FFmpeg Settings

**Area:** [Settings](WebUI-Settings) · **URL:** `/settings/ffmpeg` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Binary paths, log level, Mac performance preset, hardware acceleration, thread count, and additional flags.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![FFmpeg Settings](images/webui/12-ffmpeg.png)

## Callout map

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

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Point at binaries | ffmpeg / ffprobe Path | Tells StreamTV which tools to run | Homebrew Apple Silicon is typically /opt/homebrew/bin |
| Choose encode path | Hardware Acceleration | Selects software or hardware encode | Live TV default remains source-resolution remux unless a profile is bound |
| Persist | Save Changes | Stores settings | Reload discards unsaved edits |

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
