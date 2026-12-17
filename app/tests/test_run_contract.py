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
    # V6-02：零写盘预演改走 assemble-dry-run（nf-dry-run/1）；旧 assemble-run mode=dry_run 已删除。
    target = tmp_path / "dry"
    code, made = _call(core, "order-new", {"legacy": True, "id": "po_dry-0001", "title": "dry",
                                           "at": "2026-12-15T16:00:00+08:00"})
    assert code == 0, made
    code, env = _call(core, "assemble-dry-run", {"order": made["result"]["order"],
                                                "plan": _plan(False)})
    assert code == 0
    assert env["result"]["schema"] == "nf-dry-run/1"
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


def _plan_n(n: int) -> dict:
    steps = [
        {"id": f"S{i:02}", "node": f"N{i:02}", "stage": "N01", "executor": "module",
         "module": f"m{i}", "weight": 1, "inputs": [f"in{i}"], "outputs": [f"out{i}"]}
        for i in range(1, n + 1)
    ]
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo-long", "version": "2.0.0", "digest": "b" * 64},
        "steps": steps,
        "modules": [], "assets": [], "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 1},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0,
                       "author": "ai"},
        "digest": "c" * 64,
    }


def _artifacts(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("artifact.json"))
    }


def test_resume_in_fresh_process_matches_single_run(core, tmp_path):
    """断点续跑只依赖盘上状态：上一个进程停在第 60 步，新进程接着跑，产物与一次跑到底逐字节一致。"""
    fresh = tmp_path / "fresh"
    stopped = tmp_path / "stopped"
    plan = _plan_n(60)
    code, env = _call(core, "assemble-run", {"plan": plan, "mode": "all",
                                             "run_dir": str(fresh)})
    assert code == 0 and env["result"]["status"] == "completed"

    code, env = _call(core, "assemble-run", {"plan": plan, "mode": "until",
                                             "until": "S30", "run_dir": str(stopped)})
    assert code == 0 and env["result"]["status"] == "stopped"
    # 这里换了进程：没有任何内存状态可继承。
    code, env = _call(core, "assemble-resume", {"run_dir": str(stopped)})
    assert code == 0, env
    assert env["result"]["status"] == "completed"
    assert _artifacts(stopped) == _artifacts(fresh)


def test_kill9_mid_run_then_resume_converges(core, tmp_path):
    """进程被强杀（Windows TerminateProcess ≈ kill -9）后，resume 必须收敛到与一次跑到底一致的产物。"""
    import subprocess
    import time

    fresh = tmp_path / "fresh"
    killed = tmp_path / "killed"
    plan = _plan_n(90)  # plan/2 的步 id 是 S##（两位），上限即 99
    code, env = _call(core, "assemble-run", {"plan": plan, "mode": "all",
                                             "run_dir": str(fresh)})
    assert code == 0

    payload = json.dumps({"plan": plan, "mode": "all", "run_dir": str(killed)},
                         ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    proc = subprocess.Popen([str(core), "assemble-run", "--in", "-"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
        # 等第一个检查点落盘再杀：杀在「写到一半」没有意义，要杀在「步与步之间」。
        deadline = time.time() + 5.0
        while time.time() < deadline and not (killed / "run.json").is_file():
            time.sleep(0.001)
        assert (killed / "run.json").is_file(), "5s 内没写出第一个检查点"
    finally:
        proc.kill()
        proc.wait(timeout=30)

    code, env = _call(core, "assemble-resume", {"run_dir": str(killed)})
    assert code == 0, env
    assert env["result"]["status"] == "completed"
    assert _artifacts(killed) == _artifacts(fresh), "强杀后 resume 的产物必须与一次跑到底一致"


def test_corrupt_run_json_is_rejected(core, tmp_path):
    """手改 run.json（status 不在枚举里）→ NF-E-002 exit 3，而不是被当成合法状态继续跑。"""
    run_dir = tmp_path / "corrupt"
    _call(core, "assemble-run", {"plan": _plan(False), "mode": "all",
                                 "run_dir": str(run_dir)})
    path = run_dir / "run.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["status"] = "done"
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    code, env = _call(core, "assemble-inspect", {"run_dir": str(run_dir)})
    assert code == 3, env
    assert env["error"]["code"] == "NF-E-002"
