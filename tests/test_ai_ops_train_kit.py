"""LoRA training kit unit tests (no MLX download required)."""

from __future__ import annotations

import json
from pathlib import Path

from mcp_streamtv_ops.train import collect, curate, evaluate, package_lora, seed
from mcp_streamtv_ops.train.hardware import host_profile
from mcp_streamtv_ops.train.sanitize import sanitize_text


def test_sanitize_redacts_secrets() -> None:
    text = "token=SECRET https://x.com/a?sig=1 192.0.2.1"
    out = sanitize_text(text)
    assert "SECRET" not in out
    assert "sig=1" not in out
    assert "192.0.2.1" not in out


def test_seed_curate_evaluate_package_dry(tmp_path: Path) -> None:
    assert seed.run(tmp_path)["ok"]
    # Minimal journal episode
    journal = tmp_path / "journal.jsonl"
    journal.write_text(
        json.dumps(
            {
                "kind": "watcher",
                "at": "2026-01-01T00:00:00Z",
                "incident": {
                    "id": "t",
                    "severity": "high",
                    "summary": "test incident",
                    "suggest": ["ops_heal_stalled_ffmpeg"],
                    "evidence": {},
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert collect.run(tmp_path, journal=journal)["ok"]
    curated = curate.run(tmp_path)
    assert curated["ok"] and curated["train"] >= 1
    assert evaluate.run(tmp_path)["ok"]

    # Fake adapter dir for package
    adapter = tmp_path / "checkpoints" / "lora-9b"
    adapter.mkdir(parents=True)
    (adapter / "adapter_config.json").write_text("{}\n", encoding="utf-8")
    (adapter / "train_request.json").write_text(
        json.dumps({"model": "mlx-community/Qwen3-8B-4bit", "tier": "9b"}),
        encoding="utf-8",
    )
    (adapter / "adapters.safetensors").write_bytes(b"fake")
    pkg = package_lora.run(tier="9b", base=tmp_path)
    assert pkg["ok"] and Path(pkg["zip"]).is_file()


def test_doctor_host_profile() -> None:
    profile = host_profile()
    assert profile.mem_gib > 0
