"""FFmpeg flag constants — single source of truth.

Any FFmpeg flag string used in more than one place, or whose exact value was
the subject of a past bug, MUST be defined here and imported. Never inline
these literals. See .cursor/rules/streamtv-safety.mdc.
"""

# Input fflags for network streams (YouTube path).
# +genpts: synthesize missing PTS; +discardcorrupt: drop corrupt packets;
# +igndts: ignore broken DTS from CDN segment boundaries.
# NEVER add +fastseek (local-file optimization) or use -flags +low_delay
# (breaks decoder reordering on HLS) on network inputs.
FFLAGS_NETWORK_STREAMING = "+genpts+discardcorrupt+igndts"

# Pace direct YouTube VOD inputs by media timestamps. Without this input flag,
# FFmpeg consumes multi-hour VODs in minutes and reaches CDN EOF prematurely.
INPUT_FLAG_REALTIME = "-re"

# H.264 bitstream filters for stream-copy into MPEG-TS.
# h264_mp4toannexb converts AVCC (length-prefixed, MP4/MOV/MKV containers) to
# Annex B (start-code prefixed) as required by MPEG-TS. It must NOT be forced
# onto sources that are already Annex B (HLS .m3u8, .ts). dump_extra re-injects
# SPS/PPS at keyframes and is safe for both.
BSF_H264_MP4TOANNEXB = "h264_mp4toannexb"
BSF_H264_DUMP_EXTRA = "dump_extra"

# Container format_name substrings (from ffprobe) that indicate AVCC packaging
# and therefore require h264_mp4toannexb when copying into MPEG-TS.
AVCC_CONTAINER_HINTS = ("mp4", "mov", "m4a", "3gp", "matroska", "webm")

# YouTube signed CDN URLs are valid ~6 minutes. Reuse a resolved URL for at most
# 90s so a long-running ffmpeg opening it still has most of its validity left.
YOUTUBE_URL_TTL_VOD_SECONDS = 90
# One mid-stream URL refresh is budgeted per this many seconds of item duration.
# Independent of the reuse TTL above so shortening reuse does not inflate the budget.
YOUTUBE_REFRESH_BUDGET_SECONDS = 240
YOUTUBE_URL_TTL_LIVE_SECONDS = 25

# yt-dlp client policy (PO Token Guide + yt-dlp 2026.08+ defaults).
# YouTube enforces Proof-of-Origin (PO) Tokens per client:
#   web / mweb / android / ios -> GVS or Player PO Token (needs plugin)
#   tv                         -> formats DRM'd without account cookies
#   android_vr                 -> 403 on many GVS URLs (removed from yt-dlp defaults)
#   visionos                   -> no PO Token; progressive + HLS   <- primary
#   web_safari                 -> HLS (m3u8) often no PO Token     <- fallback
#   web_embedded               -> no PO Token (embeddable only)    <- last resort
# HLS live streams require no PO Token on any client except ios.
YOUTUBE_PLAYER_CLIENTS = ["visionos", "web_safari", "web_embedded"]

# Extractor args dict to merge into every yt-dlp options dict for YouTube.
YOUTUBE_EXTRACTOR_ARGS = {"youtube": {"player_client": YOUTUBE_PLAYER_CLIENTS}}

# Minimum acceptable yt-dlp version; warn loudly at startup if older.
# Floor includes visionos client (#17184) and android_vr default removal (#17461).
YTDLP_MIN_VERSION = "2026.08.19"

# STREAMING selector (Track B, single- or dual-URL consumption by FFmpeg):
# prefer muxed H.264+AAC (incl. HLS variants), then split avc1+mp4a pairs
# (returned as info['requested_formats'] -> dual-input FFmpeg), then anything.
def youtube_stream_selector(max_height: int = 1080) -> str:
    h = int(max_height)
    return (
        f"best[vcodec^=avc1][acodec^=mp4a][height<={h}]"
        f"/bestvideo[vcodec^=avc1][height<={h}]+bestaudio[acodec^=mp4a]"
        f"/best[height<={h}]/best"
    )

# DOWNLOAD selector (Track A): yt-dlp merges split streams itself via FFmpeg,
# so a merged selector is safe here and yields H.264+AAC MP4 for direct-play.
def youtube_format_selector(max_height: int = 1080) -> str:
    h = int(max_height)
    return (
        f"bestvideo[vcodec^=avc1][height<={h}]+bestaudio[acodec^=mp4a]"
        f"/bestvideo[vcodec^=avc][height<={h}]+bestaudio[acodec^=mp4a]"
        f"/best[ext=mp4][height<={h}]"
        f"/best[height<={h}]"
    )

# Mini-Dev 720p upscale (STREAMTV_SCALE_720=1, default off). Only sources whose
# probed height is below SCALE_720_MIN_SOURCE_HEIGHT are re-encoded onto a
# letterboxed 1280x720 canvas; 720p/1080p stay remuxed so Plex can downscale.
SCALE_720_WIDTH = 1280
SCALE_720_HEIGHT = 720
SCALE_720_MIN_SOURCE_HEIGHT = 720
# Bake non-square pixel aspect first, then fit inside the canvas (even sizes
# for yuv420p) and pad to exactly 1280x720 so the SPS matches plex_hold.ts.
VF_SCALE_PAD_720 = (
    "scale=iw*sar:ih,setsar=1,"
    f"scale={SCALE_720_WIDTH}:{SCALE_720_HEIGHT}"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bicubic,"
    f"pad={SCALE_720_WIDTH}:{SCALE_720_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,"
    "setsar=1"
)
# Upscale path only: no B-frames/lookahead keeps encoder delay (and A/V skew
# vs the copied/AAC audio) minimal; SD material does not need the extra RD.
X264_TUNE_UPSCALE_720 = "zerolatency"
