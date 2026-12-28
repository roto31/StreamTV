# AI Ops add-on (Mini-Dev / optional)

Optional MCP + watcher for Cursor, Claude Desktop/Code, and VS Code.
**Not required for playout.** Live heals are gated behind an apply window.

## Status

| Piece | Ready? |
|-------|--------|
| Observe MCP | Yes |
| Heal profile (dry-run default + apply window) | Yes |
| Watcher (`--once` / `--loop`) | Yes |
| Settings → AI Ops | Yes |
| Local `StreamTV AI Ops.app` build/install | Yes (ad-hoc sign on Mini) |
| Notarized GitHub `.app` asset | Not yet (needs Developer ID CI) |
| MLX LoRA training kit (Studio) | Yes — see AI_OPS_TRAINING_STUDIO.md |

## Enable on Mini (dev tree)

```bash
DST="/Volumes/SSD Storage 2/Development_working_Drive/StreamTV"
cd "$DST"
PYTHONPATH=. .venv-ops/bin/python scripts/ops_mcp_smoke.py
PYTHONPATH=. .venv-ops/bin/python -m mcp_streamtv_ops.watcher --once --apply-dry-run-heals --json
# Settings → AI Ops → Enable (profile observe|heal)
```

Build/install local app:

```bash
bash packaging/ai-ops/build_ai_ops_app.sh
# or Settings → Build local .app → Install .app
```

Watcher LaunchAgent example: `packaging/ai-ops/com.streamtv.ai-ops-watcher.plist.example`.

After changing `streamtv/` on Mini: `launchctl kickstart -k gui/$(id -u)/com.streamtv`.

## Tools

**Observe:** `ops_status_summary`, `ops_health`, `ops_listener`, `ops_channels`,
`ops_lineup`, `ops_now_next`, `ops_log_slice`, `ops_ffmpeg_processes`,
`ops_disk_headroom`.

**Heal (profile=heal):** apply-window open/close/status; `ops_heal_stalled_ffmpeg`,
`ops_heal_keepalive_tunes`, `ops_heal_playout_lag`, `ops_heal_ssd_cache`,
`ops_soft_deploy`, `ops_playout_reset`. Default `dry_run=true`.
