# Player

**Area:** [Dashboard and Player](WebUI-Dashboard-and-Player) · **URL:** `/player` · [WebUI index](WebUI) · [Shell](WebUI-Shell)

Browser preview of a live channel using MPEG-TS and mpegts.js. Use it as a troubleshooting tool: if Player shows picture and motion, StreamTV playout is healthy and a later failure is in Plex, the tuner client, or the network path. The still and recording below are channel 80, Magnum P.I. Complete Series, not the demo channel.

Numbers on the screenshot match the definition list. Arrows and text boxes mark the primary controls.

![Player](images/webui/02c-player-playing.png)

![Player continued](images/webui/02b-player-channels.png)

## Callout map

| # | Item | Definition |
|---|------|------------|
| 1 | Now playing | Channel name of the tune in progress. |
| 2 | Stream URL | Shows the live MPEG-TS path, here /player/live/80.ts. |
| 3 | Open in VLC | Hands the same tune to VLC if the browser preview stalls. |
| 4 | Raw .ts | Opens the raw tuner stream. |
| 5 | Channel M3U | Downloads an M3U for this channel. |
| 6 | Full M3U | Downloads the fleet M3U. |
| 7 | Live picture | Moving picture means this channel is producing video. A black surface after the join wait means the tune failed. |
| 8 | Available Channels | Grid of enabled channels. Scroll down from the player to reach it. |
| 9 | Channel tile | Click a tile to tune that channel in the preview. |
| 10 | Enabled badge | Shows the channel is enabled for tune. |

## Function matrix

| Function | Control | Result | Notes |
|---|---|---|---|
| Preview a real channel | /player?channel=80 or a channel tile | Starts MPEG-TS preview of that live channel | Demo channel 101 is not the troubleshooting sample |
| Confirm playout | Moving picture + channel name | Shows StreamTV is serving the channel | Mid-join can wait for a keyframe |
| Hand off | Open in VLC / Raw .ts | Opens the same tune outside the browser | Use when the browser preview stalls |
| Download lineup | Channel M3U / Full M3U | Saves an M3U for one channel or the fleet | Does not change the live schedule |
| Isolate Plex | Player healthy, Plex fails | Points at the client or PMS path | Check Plex Server Logs and AAC codecs |

## Also on this screen

Troubleshooting use: open `/player?channel=80` or click a channel tile. If the name, stream URL, and moving picture appear, StreamTV is playing that channel. Then compare the same channel in Plex. If Player is healthy and Plex fails, check the tuner client, Plex logs, and host AAC/transcode path. If Player stays black, use Test Stream only for a single media ID; a channel failure belongs on Player, Streaming Logs, and Health Check. Screen recording: [channel 80 Player playback](images/webui/player-channel-80.mp4). Inline motion: ![Channel 80 playing](images/webui/player-channel-80.gif).

Shared app bar and sidebar numbers are defined on [WebUI Shell](WebUI-Shell).
