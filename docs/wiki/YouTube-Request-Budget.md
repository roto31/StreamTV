# YouTube request budget

YouTube throttles an account or address that resolves too many videos in an
hour. StreamTV counts every yt-dlp request in one shared ledger and pauses all
of them when YouTube reports a limit.

## How requests are counted

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#d1fae5","primaryTextColor":"#064e3b","primaryBorderColor":"#047857","lineColor":"#334155","secondaryColor":"#dbeafe","tertiaryColor":"#ffedd5","fontFamily":"ui-sans-serif"}}}%%
flowchart TD
    CALLER["yt-dlp caller"] --> LOCK["Lock shared ledger"]
    LOCK --> COOL{"Cool-down active?"}
    COOL -->|yes| DENY["Refused"]
    COOL -->|no| FULL{"Hourly limit used?"}
    FULL -->|yes| DENY
    FULL -->|no| BG{"Background work over its share?"}
    BG -->|yes| WAIT["Wait for a free slot"]
    BG -->|no| TAKE["Record request and call YouTube"]
    TAKE --> ERR{"Limit message?"}
    ERR -->|yes| OTHER{"Other account free?"}
    OTHER -->|yes| FLIP["Switch cookie file"]
    OTHER -->|no| PAUSE["Pause every caller"]
    ERR -->|no| OK["Success"]
    classDef core fill:#d1fae5,stroke:#047857,color:#064e3b,stroke-width:1.5px
    classDef source fill:#ffedd5,stroke:#c2410c,color:#7c2d12,stroke-width:1.5px
    classDef store fill:#e2e8f0,stroke:#475569,color:#0f172a,stroke-width:1.5px
    classDef warn fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d,stroke-width:1.5px
    classDef ok fill:#ccfbf1,stroke:#0f766e,color:#134e4a,stroke-width:1.5px
    class FULL,BG,WAIT,ERR,OTHER core
    class CALLER,TAKE source
    class LOCK store
    class COOL,DENY,PAUSE warn
    class OK,FLIP ok
```

The ledger is `data/youtube_external_requests.jsonl`, one JSON line per request
with a timestamp and a kind. A file lock around the count and the write keeps
two processes from taking the same slot. The count survives restarts, and
expired lines are dropped once the file passes 256 KiB.

## Configuration

```yaml
youtube:
  max_requests_per_hour: 127
  background_request_share: 0.5
  fallback_cookies_file: null
```

| Setting | Default | Meaning |
|---------|---------|---------|
| `youtube.max_requests_per_hour` | `127` | Requests allowed in any rolling hour |
| `youtube.background_request_share` | `0.5` | Share of that limit background caching may use |
| `youtube.fallback_cookies_file` | `null` | Second account cookies, for example `data/cookies/youtube_fallback_cookies.txt` |

The default leaves room for a second StreamTV install on the same YouTube
account. If only one install uses the account, you can raise it toward 255.
Split the total between installs that share an account, because each install
keeps its own ledger.

## Who takes a slot

| Caller | Kind |
|--------|------|
| Live stream resolution (`youtube_adapter.py`) | on air |
| On-air cache download | on air |
| Background cache download and auto-warm | background |
| Channel builder YouTube search and inspection | on air |
| Builder link and playlist resolution | on air |
| Settings connectivity test | on air |
| `scripts/audit_unified_channel_urls.py` | background |
| Tunarr wrapper `scripts/tunarr_yt_dlp.py` | on air (`tunarr` in the ledger) |

Code that calls yt-dlp for YouTube should call
`acquire_youtube_slot()` from `streamtv/youtube/request_budget.py` first and
skip the request when it returns `False`.

## Fallback account

Keep two signed-in cookie files. `youtube.cookies_file` is account 1.
`youtube.fallback_cookies_file` is account 2. Switching only records which file
is active. Neither file is copied over the other.

When YouTube reports a rate limit and the other account is free, StreamTV
switches to that file and stays there until that account is limited. Reports
in the 60 seconds after a switch are ignored so one error cannot mark both
accounts. If both settings point at the same file, or the files are identical,
the fallback stays off. The hourly cap is still shared; filling it does not
switch accounts. A bot-check does not switch accounts.

The web upload and `scripts/refresh_source_cookies.py` write only the primary
file. Export the second account by hand. Do not refresh cookies while the
browser is signed in to the fallback account.

Active account and each account's limited-until time live in
`data/youtube_account_state.json`.

If a cool-down was already running when the fallback was added, StreamTV
marks the primary account limited for the remaining time, switches to the
fallback, and clears `data/youtube_rate_limit_until`.

YouTube downloads and Tunarr resolves wait 12 seconds after the previous
download. The last download time is stored in `data/youtube_last_download`.

## Rate-limit pause

When no fallback account is free, any of these messages starts a cool-down for
every caller:

- `HTTP Error 429`, `Too Many Requests`
- `rate limit`, `rate-limit`, `rate limited`
- `This content isn't available, try again later`

The end time is stored in `data/youtube_rate_limit_until` as a Unix timestamp,
so the pause survives restarts and is shared with the Tunarr wrapper. Cached
YouTube files keep playing during a pause.

## Bot-check

`Sign in to confirm you're not a bot` is a per-item challenge. It can appear
even when the cookie file is current and signed in. StreamTV marks that item
`transient` and retries after `youtube.rate_limit_backoff_min` (default 300 s).
It does not write `data/youtube_rate_limit_until` and does not pause other
callers. Cached YouTube files keep playing. Refresh cookies if the challenge
keeps returning; see [Source auth](Source-Auth-YouTube-Archive). Do not raise
the hourly limit to clear a bot-check.

## Blocked embeds

When an owner disables playback on other websites, the download is marked
`transient` and retried once a day. Private, removed and other unavailable
videos stay failed until you retry them.

## Player clients

`YOUTUBE_PLAYER_CLIENTS` in `streamtv/ffmpeg/constants.py` is
`web_embedded, mweb`. `web_embedded` returns HD streams with account cookies for
videos that allow embedding. `mweb` is the fallback and usually returns 360p.
`scripts/check_core_dependency_freshness.py` expects `web_embedded` first.

## Monitoring

The StreamTV log warns at 80% of the limit and prints a summary every 10
minutes:

```text
YouTube budget: window total=41 background=20 max=127 denied on_air=0 background=3
```

Count the current hour by hand:

```bash
python3 -c "import json,time; print(sum(time.time()-json.loads(l)['t']<3600 for l in open('data/youtube_external_requests.jsonl')))"
```

| Symptom | Meaning |
|---------|---------|
| `YouTube hourly request limit reached` | The rolling hour is full; wait or raise the limit |
| `switched to fallback` | The active account hit a limit; StreamTV is using the other cookie file |
| `all YouTube requests paused` | Both accounts are limited, or no fallback is configured; wait for the cool-down |
| `Sign in to confirm you're not a bot` | Per-item challenge; retry that item; refresh cookies if it repeats |
| `hourly allowance used` from Tunarr | The wrapper hit the same limit |
| Background caching stalls | The background share is used up; it resumes as slots free |

Canonical: [YOUTUBE_REQUEST_BUDGET.md](https://github.com/roto31/StreamTV/blob/main/docs/guides/YOUTUBE_REQUEST_BUDGET.md)
