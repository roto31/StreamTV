# AI Ops LoRA training kit (Mac Studio)

Offline **MLX LoRA** for StreamTV AI Ops. Run on the **Mac Studio** (64 GiB class).
Do **not** train inside the production `com.streamtv` process. Do **not** use Apple
`.fmadapter` (removed on macOS 27).

## Layout

| Path | Role |
|------|------|
| `mcp_streamtv_ops/train/` | Kit (seed/collect/curate/train/eval/package/import) |
| `.venv-ops-train/` | Dedicated venv (gitignored) |
| `~/Library/Application Support/StreamTV/addons/ai-ops/ai_ops_train/` | Workspace |
| `~/Library/Application Support/StreamTV/addons/ai-ops/adapters/` | Imported `.stlora` |

## Model cache (SSD Storage)

Weights live on **`/Volumes/SSD Storage/LLMs/.hf-cache`** (not Macintosh HD).

```bash
source "/Volumes/SSD Storage/LLMs/env.sh"
# ~/.cache/huggingface → symlink to that HF home
```

`mcp_streamtv_ops.train` sets `HF_HOME` there automatically if unset.

## One-time setup (Studio)

```bash
cd "/Volumes/SSD Storage/XCode Projects/StreamTV"
bash scripts/setup_ai_ops_train_studio.sh
```

## Pipeline

```bash
export PYTHONPATH="."
VENV=./.venv-ops-train/bin/python

$VENV -m mcp_streamtv_ops.train doctor
$VENV -m mcp_streamtv_ops.train seed
$VENV -m mcp_streamtv_ops.train collect   # uses Mini/Studio journal if present
$VENV -m mcp_streamtv_ops.train curate
$VENV -m mcp_streamtv_ops.train evaluate
$VENV -m mcp_streamtv_ops.train train --tier 9b --iters 200
# or dry-run command only:
$VENV -m mcp_streamtv_ops.train train --tier 9b --dry-run
$VENV -m mcp_streamtv_ops.train package --tier 9b
$VENV -m mcp_streamtv_ops.train import ~/path/to/streamtv-ops-9b-….stlora.zip
```

Shortcut: `$VENV -m mcp_streamtv_ops.train pipeline --tier 9b`

### Tiers

| Tier | Default model | Memory gate |
|------|---------------|-------------|
| `9b` | `mlx-community/Qwen3-8B-4bit` | ≥32 GiB |
| `27b` | `mlx-community/Qwen3-30B-A3B-4bit` | ≥64 GiB |

Studio (~64 GiB) can run either; start with `9b`.

## Transfer to Mini / AI Ops.app

1. Copy the exported `.stlora.zip` from Studio `…/ai_ops_train/exports/`.
2. On Mini: `STREAMTV_OPS_LLM_ROOT="/Volumes/SSD Storage 2/Development_working_Drive/LLMs" python -m mcp_streamtv_ops.train import /path/to.zip`
3. Suggest-time inference: MCP tool `ops_suggest_plan` and the watcher (`--no-mlx-suggest` to skip) load `adapters/active.json` via MLX LoRA.

## Safety

- Training data is sanitized (tokens, query strings, IPv4).
- Seed set teaches refuse bedrock edits + Issue 75 keep/401.
- Production playout does not load adapters automatically.
