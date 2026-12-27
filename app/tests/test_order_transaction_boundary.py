"""事务边界不变量：order 锁所有权/崩溃回收、run attempt journal、幂等恢复、锁内读改写。

真实 Rust core + 真实 nf_app CLI（子进程/进程内真实函数）；临时 root 隔离，不共享固定路径。
- 锁：活持有者 → NF-ORD-008 零写；硬崩（os._exit）留下的锁按 PID 死亡即时回收。
- 崩溃窗口：执行成功+产物落盘 → state=ready → 登记 order → state=recorded；
  ready 补登记恰好一次；prepared/failed 永不自动登记（进 uncertain 待核）。
- 身份：run_dir 才是 attempt 身份；同一 plan 重跑 run_id 相同也必须能恢复。
- 写路径：param set 的读-算-写必须在订单锁内基于最新 doc（revision 不随 edit 递增）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import CLI_DIR, run_cli

T0 = "2026-12-15T13:00:00+08:00"
T1 = "2026-12-15T13:01:00+08:00"


def _ok(res, code=0):
    env = res.envelope()
    assert env["exit"] == code, (env, res.stderr[:500])
    assert env["ok"] is True
    return env["result"]


def _err(res, code, exit_code):
    env = res.envelope()
    assert env["ok"] is False, env
    assert env["exit"] == exit_code, env
    assert env["error"]["code"] == code, env
    return env


def _ready_patch() -> dict:
    return {
        "inputs": [{"slot": "brief", "uri": "brief.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
        "parameters": {"language": "zh-CN"},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
    }


def _plan() -> dict:
    hexa = "a" * 64
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": hexa},
        "steps": [
            {"id": "S01", "node": "N01", "stage": "N01", "executor": "module", "module": "m1",
             "weight": 50, "inputs": ["text"], "outputs": ["out"]},
            {"id": "S02", "node": "N02", "stage": "N01", "executor": "operation",
             "weight": 50, "inputs": ["out"], "outputs": ["final"],
             "effects": [{"kind": "none"}]},
        ],
        "modules": [{"id": "m1", "version": "1.0.0"}],
        "assets": [], "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "c" * 64,
    }


def _write_plan(tmp_path: Path, name: str = "plan.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(_plan(), ensure_ascii=False), encoding="utf-8")
    return p


def _write_patch(tmp_path: Path, payload: dict, name: str = "patch.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return p


def _new_ready(root: Path, tmp_path: Path, order_id: str = "po_cli-0001") -> Path:
    patch = _write_patch(tmp_path, _ready_patch())
    out = _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", order_id,
                      "--title", "CLI 单", "--from", str(patch), "--at", T0))
    return Path(out["path"])


def _run_args(root: Path, oid: str, plan: Path, **overrides):
    ns = SimpleNamespace(
        root=str(root), order_id=oid, plan=str(plan), mode="all", until=None,
        expected_revision=1, spec=None, inputs=None, from_dry_run=None, from_can_build=None,
        require_can_build=False, require_input_lock=False, at=T1, actor="user",
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def _attempt_file(root: Path, oid: str, run_dir: str) -> Path:
    return root / "runs" / oid / ".attempts" / (Path(run_dir).name + ".json")


def test_live_lock_blocks_and_dead_owner_lock_is_reclaimed(tmp_path: Path) -> None:
    from nf_app.file_lock import FileLock

    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    before = path.read_bytes()
    patch = _write_patch(tmp_path, {"title": "不该写入"})
    lock_path = root / "orders" / "po_cli-0001.lock"
    live = FileLock(lock_path, lease=120).acquire()
    try:
        env = _err(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                           "--from", str(patch), "--if-match-revision", "1"), "NF-ORD-008", 3)
        assert "锁住" in env["error"]["message"]
        assert path.read_bytes() == before, "锁冲突必须零写"
        assert lock_path.is_file(), "活锁不得被回收"
    finally:
        live.release()

    # 真实硬崩：子进程拿到锁后 os._exit，不执行 finally；锁文件留在盘上。
    script = (
        "import os, sys\n"
        "from nf_app.file_lock import FileLock\n"
        "lock = FileLock(sys.argv[1], lease=120)\n"
        "lock.acquire()\n"
        "os._exit(0)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR)
    proc = subprocess.run([sys.executable, "-c", script, str(lock_path)], env=env,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert lock_path.is_file()
    dead_meta = json.loads(lock_path.read_text(encoding="utf-8"))
    assert dead_meta["pid"] != os.getpid()

    edited = _ok(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                         "--from", str(patch), "--if-match-revision", "1"))
    assert edited["order"]["title"] == "不该写入"
    assert not lock_path.exists(), "正常释放后锁文件应消失"


def test_recover_after_crash_before_record_is_exactly_once(tmp_path: Path, monkeypatch) -> None:
    import nf_app.commands.order_cmd as oc

    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    before = path.read_bytes()
    plan = _write_plan(tmp_path)
    real = oc.core.call_ok

    def crash_before_record(op, req):
        if op == "order-record-run":
            raise RuntimeError("simulated crash before order write")
        return real(op, req)

    monkeypatch.setattr(oc.core, "call_ok", crash_before_record)
    with pytest.raises(oc.AppError) as caught:
        oc.cmd_run(_run_args(root, "po_cli-0001", plan))
    assert caught.value.code == "NF-ORD-001"
    assert path.read_bytes() == before, "登记失败不得改订单文件"

    run_dirs = [p for p in (root / "runs" / "po_cli-0001").iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert len(run_dirs) == 1
    marker = _attempt_file(root, "po_cli-0001", run_dirs[0].relative_to(root).as_posix())
    assert marker.is_file()
    state = json.loads(marker.read_text(encoding="utf-8"))
    assert state["schema"] == "nf-order-run-attempt/1"
    assert state["state"] == "ready"
    assert state["run_id"]

    rec = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001",
                      "--if-match-revision", "1"))
    assert len(rec["recovered"]) == 1
    ref = rec["recovered"][0]
    assert ref["revision"] == 1 and ref["run_dir"].startswith("runs/po_cli-0001/")
    assert rec["order"]["runs"] == [ref]
    assert rec["uncertain"] == []
    assert json.loads(marker.read_text(encoding="utf-8"))["state"] == "recorded"

    again = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert again["recovered"] == [] and again["order"]["runs"] == [ref]
    conflict = run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001",
                       "--if-match-revision", "99")
    _err(conflict, "NF-ORD-004", 3)
    assert _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))["order"]["runs"] == [ref]


def test_failed_attempt_is_uncertain_and_never_auto_registered(tmp_path: Path, monkeypatch) -> None:
    import nf_app.commands.order_cmd as oc
    from nf_app.errors import AppError

    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    plan = _write_plan(tmp_path)
    real = oc.core.call_ok

    def fail_after_checkpoint(op, req):
        out = real(op, req)
        if op == "assemble-run":
            raise AppError("NF-E-005", message="simulated failure after checkpoint", fix="inspect")
        return out

    monkeypatch.setattr(oc.core, "call_ok", fail_after_checkpoint)
    with pytest.raises(AppError) as caught:
        oc.cmd_run(_run_args(root, "po_cli-0001", plan))
    assert caught.value.code == "NF-E-005"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["runs"] == []
    assert doc["last_error"]["code"] == "NF-E-005"
    markers = list((root / "runs" / "po_cli-0001" / ".attempts").glob("*.json"))
    assert len(markers) == 1
    marker_doc = json.loads(markers[0].read_text(encoding="utf-8"))
    assert marker_doc["state"] == "failed"
    run_dirs = [p for p in (root / "runs" / "po_cli-0001").iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert (run_dirs[0] / "run.json").is_file(), "失败前的检查点已落盘；这正是旧 recover-runs 会误登记的窗口"

    rec = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert rec["recovered"] == []
    assert rec["order"]["runs"] == []
    assert any(u["state"] == "failed" and u["run_dir"] == run_dirs[0].relative_to(root).as_posix()
               for u in rec["uncertain"]), rec


def test_same_plan_rerun_crash_recovery_uses_run_dir_identity(tmp_path: Path) -> None:
    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    plan = _write_plan(tmp_path)
    first = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001", "--plan", str(plan)))
    ref1 = first["run_ref"]
    after_first = path.read_bytes()
    second = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001", "--plan", str(plan)))
    ref2 = second["run_ref"]
    assert ref2["run_id"] == ref1["run_id"], "run_id 由 plan_digest 派生：同计划重跑本就相同"
    assert ref2["run_dir"] != ref1["run_dir"]
    assert second["order"]["runs"] == [ref1, ref2]

    # 模拟第二次 run 已成功落盘、登记前进程死了：订单回到只有 ref1 的字节。
    path.write_bytes(after_first)
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert shown["order"]["runs"] == [ref1]
    rec = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert rec["recovered"] == [ref2]
    assert rec["order"]["runs"] == [ref1, ref2]
    again = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert again["recovered"] == [] and again["order"]["runs"] == [ref1, ref2]


def test_two_processes_param_set_does_not_lose_updates(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _new_ready(root, tmp_path)

    def set_param(pair: str):
        # 锁 busy 时重试（与用户重试等价）；只要成功写都已生效，不允许后者用旧 parameters 覆盖前者。
        for _ in range(12):
            res = run_cli("--json", "order", "--root", str(root), "params", "set", "po_cli-0001",
                          "--set", pair, "--if-match-revision", "1", "--at", T1)
            env = res.envelope()
            if env["ok"]:
                return env
            if env["error"]["code"] != "NF-ORD-008":
                raise AssertionError(env)
        raise AssertionError("lock never released: " + pair)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(set_param, ["tone=friendly", "max_words=2000"]))
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    params = shown["order"]["parameters"]
    assert params.get("tone") == "friendly" and params.get("max_words") == 2000, params


def test_digest_cas_rejects_stale_editor_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    digest = shown["canonical_digest"]
    revision = shown["order"]["revision"]
    pa = _write_patch(tmp_path, {"title": "A 写者"}, "a.json")
    pb = _write_patch(tmp_path, {"title": "B 写者"}, "b.json")
    first = _ok(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                        "--from", str(pa), "--if-match-digest", digest, "--at", T1))
    assert first["order"]["revision"] == revision, "order-edit 不递增 revision —— 所以 revision 不能当写版本"
    after_first = path.read_bytes()
    stale = run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                    "--from", str(pb), "--if-match-digest", digest, "--at", T1)
    env = _err(stale, "NF-ORD-004", 3)
    assert "canonical_digest" in env["error"]["message"]
    assert path.read_bytes() == after_first, "旧摘要写者的补丁必须零写"
    final = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert final["order"]["title"] == "A 写者" and final["order"]["revision"] == revision


def test_two_processes_same_digest_only_one_writer_wins(tmp_path: Path) -> None:
    root = tmp_path / "data"
    path = _new_ready(root, tmp_path)
    digest = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))["canonical_digest"]
    before = path.read_bytes()
    pa = _write_patch(tmp_path, {"title": "A 写者"}, "a.json")
    pb = _write_patch(tmp_path, {"title": "B 写者"}, "b.json")

    def edit(p: Path):
        # 锁 busy 时用同一读时摘要重试；一旦别人先提交，重试必须变成 NF-ORD-004（不是覆盖）。
        for _ in range(20):
            env = run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                          "--from", str(p), "--if-match-digest", digest, "--at", T1).envelope()
            if env["ok"] or env["error"]["code"] != "NF-ORD-008":
                return env
        raise AssertionError("lock never released")

    with ThreadPoolExecutor(max_workers=2) as pool:
        envs = list(pool.map(edit, [pa, pb]))
    wins = [e for e in envs if e["ok"]]
    losses = [e for e in envs if not e["ok"]]
    assert len(wins) == 1 and len(losses) == 1, envs
    assert losses[0]["error"]["code"] == "NF-ORD-004", losses[0]
    final = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert final["order"]["title"] == wins[0]["result"]["order"]["title"]
    assert path.read_bytes() != before
