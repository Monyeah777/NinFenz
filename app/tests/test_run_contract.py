"""0.4 执行器的 CLI 面：四个 op 经真实核心二进制往返（不是单测里的直接 dispatch）。

覆盖：run→inspect 往返、gate 阻塞后无 confirm 的退出码、回滚后状态。
核心缺失时按 conftest 的 core fixture 显式挂起（不伪造绿）。
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_core_raw


def _plan(with_gate: bool) -> dict:
    steps = [
        {"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
         "module": "mod-outline", "weight": 40, "inputs": ["text"], "outputs": ["outline"]},
        {"id": "S02", "node": "N03", "stage": "N01", "executor": "operation",
         "weight": 20, "inputs": ["outline"], "outputs": ["prompt"],
         "effects": [{"kind": "none"}]},
    ]
    if with_gate:
        steps.append({"id": "S03", "node": "N04", "stage": "N01", "executor": "gate",
                      "weight": 10, "inputs": ["prompt"], "outputs": ["prompt"],
                      "gate": {"prompt": "确认提示词可用？", "block_on": "always"}})
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [], "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "",
                       "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _call(core: Path, op: str, request: dict) -> tuple[int, dict]:
    code, out, err = run_core_raw(core, op, request)
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (env, code, err[:500])
    return code, env


def test_run_inspect_roundtrip(core, tmp_path):
    run_dir = tmp_path / "run"
    code, env = _call(core, "assemble-run", {"plan": _plan(False), "mode": "all",
                                             "run_dir": str(run_dir)})
    assert code == 0, env
    assert env["result"]["status"] == "completed"
    assert (run_dir / "S02" / "artifact.json").is_file()

    code, env = _call(core, "assemble-inspect", {"run_dir": str(run_dir)})
    assert code == 0
    assert env["result"]["steps_done"] == 2
    assert env["result"]["status"] == "completed"


def test_gate_requires_explicit_confirm(core, tmp_path):
    run_dir = tmp_path / "gate-run"
    code, env = _call(core, "assemble-run", {"plan": _plan(True), "mode": "all",
                                             "run_dir": str(run_dir)})
    assert code == 0
    assert env["result"]["status"] == "awaiting_gate"

    code, env = _call(core, "assemble-resume", {"run_dir": str(run_dir)})
    assert code == 1
    assert env["error"]["code"] == "NF-ASM-009"

    code, env = _call(core, "assemble-resume", {"run_dir": str(run_dir),
                                                "confirm_gate": True})
    assert code == 0
    assert env["result"]["status"] == "completed"
    assert (run_dir / "S03" / "gate.json").is_file()


def test_dry_run_leaves_no_run_dir(core, tmp_path):
    target = tmp_path / "dry"
    code, env = _call(core, "assemble-run", {"plan": _plan(False), "mode": "dry_run",
                                             "run_dir": str(target)})
    assert code == 0
    assert not target.exists()


def test_rollback_after_resume(core, tmp_path):
    run_dir = tmp_path / "rb"
    _call(core, "assemble-run", {"plan": _plan(False), "mode": "until", "until": "S01",
                                 "run_dir": str(run_dir)})
    _call(core, "assemble-resume", {"run_dir": str(run_dir)})
    assert (run_dir / "S02" / "artifact.json").is_file()
    code, env = _call(core, "assemble-rollback", {"run_dir": str(run_dir), "to": "S01"})
    assert code == 0
    assert env["result"]["next"] == "S02"
    assert not (run_dir / "S02").exists()
