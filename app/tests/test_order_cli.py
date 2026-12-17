"""V6-01 S2：nf_app order CLI 文件 store / 原子写 / 锁 / 冲突检测 / 关进程再开还在。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli
from nf_app.canonical import digest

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


def _plan(*, gate: bool = False) -> dict:
    hexa = "a" * 64
    steps = [
        {"id": "S01", "node": "N01", "stage": "N01", "executor": "module", "module": "m1",
         "weight": 50, "inputs": ["text"], "outputs": ["out"]},
    ]
    if gate:
        steps.append({"id": "S02", "node": "N02", "stage": "N01", "executor": "gate",
                      "weight": 10, "inputs": ["out"], "outputs": ["out"],
                      "gate": {"prompt": "确认可用？", "block_on": "always"}})
        steps.append({"id": "S03", "node": "N03", "stage": "N01", "executor": "operation",
                      "weight": 40, "inputs": ["out"], "outputs": ["final"],
                      "effects": [{"kind": "none"}]})
    else:
        steps.append({"id": "S02", "node": "N02", "stage": "N01", "executor": "operation",
                      "weight": 50, "inputs": ["out"], "outputs": ["final"],
                      "effects": [{"kind": "none"}]})
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": hexa},
        "steps": steps,
        "modules": [{"id": "m1", "version": "1.0.0"}],
        "assets": [], "slots": [],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "c" * 64,
    }


def _write_plan(tmp_path: Path, name: str = "plan.json", *, gate: bool = False) -> str:
    p = tmp_path / name
    p.write_text(json.dumps(_plan(gate=gate), ensure_ascii=False), encoding="utf-8")
    return str(p)

def _write_patch(tmp_path: Path, patch: dict) -> str:
    p = tmp_path / "patch.json"
    p.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    return str(p)


def _new_ready(root: Path, tmp_path: Path, order_id: str = "po_cli-0001"):
    patch = _write_patch(tmp_path, _ready_patch())
    return run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", order_id,
                   "--title", "CLI 单", "--from", patch, "--at", T0)


def test_new_show_list_survive_new_process(tmp_path: Path) -> None:
    root = tmp_path / "data"
    out = _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0001",
                      "--title", "CLI 单", "--at", T0))
    assert out["order"]["state"] == "draft"
    assert Path(out["path"]).is_file()
    assert Path(out["path"]).parent == root / "orders"

    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert shown["order"]["id"] == "po_cli-0001"
    assert shown["view"]["next_action"] == "bind_inputs"
    assert shown["canonical_digest"] == digest(shown["order"])

    listed = _ok(run_cli("--json", "order", "--root", str(root), "list"))
    assert listed["total"] == 1
    assert listed["orders"][0]["id"] == "po_cli-0001"
    assert listed["invalid"] == []


def test_release_edit_revise_close_archive_flow(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    released = _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001",
                           "--if-match-revision", "1", "--at", T1))
    assert released["order"]["state"] == "released"
    assert released["order"]["release_digest"] == released["frozen_digest"]
    assert released["view"]["next_action"] == "run"

    blocked = run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                      "--from", _write_patch(tmp_path, {"title": "改"}))
    _err(blocked, "NF-ORD-002", 3)

    conflict = run_cli("--json", "order", "--root", str(root), "revise", "po_cli-0001",
                       "--if-match-revision", "2", "--at", T1)
    _err(conflict, "NF-ORD-004", 3)

    revised = _ok(run_cli("--json", "order", "--root", str(root), "revise", "po_cli-0001",
                          "--if-match-revision", "1", "--at", T1))
    assert revised["order"]["revision"] == 2
    assert revised["order"]["parent_revision"] == 1
    assert revised["order"]["state"] == "draft"

    edited = _ok(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                         "--from", _write_patch(tmp_path, {"title": "新版"}), "--if-match-revision", "2"))
    assert edited["order"]["title"] == "新版"
    again = _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001",
                        "--if-match-revision", "2", "--at", T1))
    assert again["order"]["revision"] == 2
    closed = _ok(run_cli("--json", "order", "--root", str(root), "close", "po_cli-0001",
                         "--reason", "验收通过", "--at", T1))
    assert closed["order"]["state"] == "closed"
    archived = _ok(run_cli("--json", "order", "--root", str(root), "archive", "po_cli-0001", "--at", T1))
    assert archived["order"]["state"] == "archived"
    _err(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0001",
                 "--from", _write_patch(tmp_path, {"title": "不许"})), "NF-ORD-002", 3)


def test_release_preconditions_and_no_stale_lock_after_error(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0002",
                "--title", "空草稿", "--at", T0))
    _err(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0002"), "NF-ORD-003", 1)
    assert not (root / "orders" / "po_cli-0002.lock").exists()


def test_lock_conflict_reports_nf_ord_008(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    lock = root / "orders" / "po_cli-0001.lock"
    lock.write_text("another writer", encoding="utf-8")
    _err(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001"), "NF-ORD-008", 3)
    lock.unlink()
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001"))


def test_list_reports_invalid_files_instead_of_silently_skipping(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    (root / "orders" / "po_broken.json").write_text("{oops", encoding="utf-8")
    out = _ok(run_cli("--json", "order", "--root", str(root), "list"))
    assert out["total"] == 1
    assert len(out["invalid"]) == 1
    assert out["invalid"][0]["file"] == "po_broken.json"


def test_duplicate_id_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0003",
                "--title", "一", "--at", T0))
    _err(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0003",
                 "--title", "二", "--at", T0), "NF-ORD-009", 3)


def test_missing_order_is_nf_ord_006(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _err(run_cli("--json", "order", "--root", str(root), "show", "po_nope-0001"), "NF-ORD-006", 2)


def test_bad_id_rejected_before_it_becomes_a_path(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _err(run_cli("--json", "order", "--root", str(root), "show", "../escape"), "NF-ORD-001", 1)


def test_default_id_is_generated_and_matches_contract(tmp_path: Path) -> None:
    root = tmp_path / "data"
    out = _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--title", "自动 id", "--at", T0))
    oid = out["order"]["id"]
    assert oid.startswith("po_") and "--" not in oid
    assert (root / "orders" / f"{oid}.json").is_file()


def test_list_state_filter(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path, "po_cli-0004"))
    _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0005", "--title", "draft", "--at", T0))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0004", "--at", T1))
    out = _ok(run_cli("--json", "order", "--root", str(root), "list", "--state", "released"))
    assert [o["id"] for o in out["orders"]] == ["po_cli-0004"]
    assert out["total"] == 1


def test_revise_keeps_old_revision_read_only_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path, "po_cli-0006"))
    rel = _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0006", "--at", T1))
    old_digest = rel["canonical_digest"]
    _ok(run_cli("--json", "order", "--root", str(root), "revise", "po_cli-0006", "--if-match-revision", "1", "--at", T1))
    snap = root / "orders" / "revisions" / "po_cli-0006" / "r1.json"
    assert snap.is_file()
    old = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0006", "--revision", "1"))
    assert old["order"]["revision"] == 1
    assert old["order"]["state"] == "released"
    assert old["canonical_digest"] == old_digest
    _ok(run_cli("--json", "order", "--root", str(root), "edit", "po_cli-0006", "--from", _write_patch(tmp_path, {"title": "改过"})))
    old2 = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0006", "--revision", "1"))
    assert old2["canonical_digest"] == old_digest


def test_order_run_links_run_ref_and_writes_order_ref(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    out = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                      "--plan", _write_plan(tmp_path), "--mode", "all", "--if-match-revision", "1"))
    assert out["order"]["state"] == "released"
    refs = out["order"]["runs"]
    assert len(refs) == 1
    ref = refs[0]
    assert len(ref["run_id"]) == 16 and all(c in "0123456789abcdef" for c in ref["run_id"])
    assert ref["revision"] == 1
    assert ref["run_dir"].startswith("runs/")
    assert out["view"]["latest_run"] == ref
    assert out["view"]["next_action"] == "inspect_runs"
    run_json = json.loads((root / ref["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert run_json["order_ref"] == {"order_id": "po_cli-0001", "revision": 1}
    assert run_json["run_id"] == ref["run_id"]
    assert run_json["status"] == "completed"
    assert (root / ref["run_dir"] / "plan.json").is_file()

    again = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                        "--plan", _write_plan(tmp_path), "--mode", "all"))
    assert len(again["order"]["runs"]) == 2
    assert again["order"]["runs"][0]["run_dir"] != again["order"]["runs"][1]["run_dir"]
    assert (root / again["order"]["runs"][0]["run_dir"] / "run.json").is_file()


def test_order_run_requires_released(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _err(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                 "--plan", _write_plan(tmp_path)), "NF-ORD-002", 3)


def test_order_step_then_resume_completes(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    step = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                       "--plan", _write_plan(tmp_path), "--mode", "step"))
    assert step["run"]["status"] == "stopped"
    assert step["run"]["next"] == "S02"
    cont = _ok(run_cli("--json", "order", "--root", str(root), "resume", "po_cli-0001"))
    assert cont["run"]["status"] == "completed"
    assert cont["run"]["order_ref"] == {"order_id": "po_cli-0001", "revision": 1}
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert shown["view"]["next_action"] == "inspect_runs"


def test_order_gate_needs_explicit_confirm_gate(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    wait = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                       "--plan", _write_plan(tmp_path, gate=True), "--mode", "all"))
    assert wait["run"]["status"] == "awaiting_gate"
    _err(run_cli("--json", "order", "--root", str(root), "resume", "po_cli-0001"), "NF-ASM-009", 1)
    done = _ok(run_cli("--json", "order", "--root", str(root), "resume", "po_cli-0001", "--confirm-gate"))
    assert done["run"]["status"] == "completed"



def test_crash_before_replace_keeps_old_order_and_releases_lock(tmp_path: Path, monkeypatch) -> None:
    import nf_app.commands.order_cmd as oc
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    path = root / "orders" / "po_cli-0001.json"
    before = path.read_bytes()
    patch = _write_patch(tmp_path, {"title": "新标题"})
    def boom(*_a, **_k):
        raise OSError("simulated crash before os.replace")
    monkeypatch.setattr(oc, "write_json_atomic", boom)
    with pytest.raises(OSError):
        oc.cmd_edit(type("A", (), {"root": str(root), "order_id": "po_cli-0001", "from_file": patch, "at": T1, "actor": "user", "expected_revision": None})())
    assert path.read_bytes() == before
    assert not list((root / "orders").glob("*.lock"))
    # 半截临时文件不是 .json，列表不会把它当单，也不会静默吞坏单。
    (root / "orders" / ".nf-tmp-dead").write_text("{\"half\":", encoding="utf-8")
    out = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert out["order"]["revision"] == 1 and out["order"]["state"] == "draft"
    listed = _ok(run_cli("--json", "order", "--root", str(root), "list"))
    assert listed["total"] == 1 and listed["invalid"] == []


def test_crash_after_replace_leaves_new_state_complete(tmp_path: Path, monkeypatch) -> None:
    import nf_app.commands.order_cmd as oc
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    patch = _write_patch(tmp_path, {"title": "替换后崩"})
    real = oc.write_json_atomic
    def write_then_crash(path, obj, *, canonical=True):
        real(path, obj, canonical=canonical)
        raise RuntimeError("simulated crash after os.replace")
    monkeypatch.setattr(oc, "write_json_atomic", write_then_crash)
    with pytest.raises(RuntimeError):
        oc.cmd_edit(type("A", (), {"root": str(root), "order_id": "po_cli-0001", "from_file": patch, "at": T0, "actor": "user", "expected_revision": None})())
    doc = json.loads((root / "orders" / "po_cli-0001.json").read_text(encoding="utf-8"))
    assert doc["title"] == "替换后崩" and doc["revision"] == 1
    out = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert out["order"]["title"] == "替换后崩"


def test_two_processes_revise_same_revision_only_one_wins(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    def revise(_):
        return run_cli("--json", "order", "--root", str(root), "revise", "po_cli-0001",
                       "--if-match-revision", "1", "--at", T1).envelope()
    with ThreadPoolExecutor(max_workers=2) as pool:
        envs = list(pool.map(revise, [1, 2]))
    wins = [e for e in envs if e["ok"]]
    assert len(wins) == 1, envs
    loser = next(e for e in envs if not e["ok"])
    assert loser["error"]["code"] in ("NF-ORD-004", "NF-ORD-008", "NF-ORD-002")
    final = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    assert final["order"]["revision"] == 2
    assert final["order"]["state"] == "draft"


def test_stale_input_digest_and_slot_reported(tmp_path: Path) -> None:
    import hashlib
    root = tmp_path / "data"
    brief = tmp_path / "brief.md"
    brief.write_bytes(b"v1")
    digest_v1 = hashlib.sha256(b"v1").hexdigest()
    patch = _ready_patch()
    patch["inputs"] = [{"slot": "brief", "uri": str(brief), "digest": digest_v1, "kind": "file"}]
    _ok(run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_cli-0010", "--title", "stale",
                 "--from", _write_patch(tmp_path, patch), "--at", T0))
    fresh = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0010"))
    assert fresh["stale"] is False and fresh["stale_slots"] == []
    assert fresh["input_status"][0]["status"] == "fresh"
    brief.write_bytes(b"v2")
    stale = _ok(run_cli("--json", "order", "--root", str(root), "stale", "po_cli-0010"))
    assert stale["stale"] is True and stale["stale_slots"] == ["brief"]
    assert stale["input_status"][0]["status"] == "stale"
    assert stale["input_status"][0]["current_digest"] != digest_v1
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0010"))
    assert shown["stale"] is True and shown["order"]["state"] == "draft"
    assert shown["order"]["revision"] == 1


def test_export_import_roundtrip_same_canonical_digest(tmp_path: Path) -> None:
    root = tmp_path / "data"
    original = _ok(_new_ready(root, tmp_path))
    exported = _ok(run_cli("--json", "order", "--root", str(root), "export", "po_cli-0001",
                          "--out", str(tmp_path / "exported.json")))
    assert exported["canonical_digest"] == original["canonical_digest"]
    assert (tmp_path / "exported.json").is_file()
    root2 = tmp_path / "data2"
    imported = _ok(run_cli("--json", "order", "--root", str(root2), "import", str(tmp_path / "exported.json")))
    assert imported["canonical_digest"] == original["canonical_digest"]
    assert imported["order"] == original["order"]
    again = run_cli("--json", "order", "--root", str(root2), "import", str(tmp_path / "exported.json"))
    _err(again, "NF-ORD-009", 3)



def test_failed_run_records_last_error_without_run_ref(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    bad_plan = _plan()
    bad_plan["steps"] = []
    bad_path = tmp_path / "bad-plan.json"
    bad_path.write_text(json.dumps(bad_plan, ensure_ascii=False), encoding="utf-8")
    res = run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001", "--plan", str(bad_path))
    env = res.envelope()
    assert env["ok"] is False
    shown = _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))
    err = shown["order"].get("last_error") or {}
    assert err.get("code") == env["error"]["code"] and err.get("message")
    assert shown["order"]["runs"] == []
    assert shown["order"]["state"] == "released"
    assert shown["order"]["history"][-1]["action"] == "run_failed"



def test_recover_runs_reconciles_crashed_run_once(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _ok(_new_ready(root, tmp_path))
    _ok(run_cli("--json", "order", "--root", str(root), "release", "po_cli-0001", "--at", T1))
    path = root / "orders" / "po_cli-0001.json"
    before = path.read_bytes()
    ran = _ok(run_cli("--json", "order", "--root", str(root), "run", "po_cli-0001",
                      "--plan", _write_plan(tmp_path), "--mode", "all"))
    ref = ran["run_ref"]
    # 模拟：assemble-run 已写 run.json，但 order-record-run 前进程死了（旧 order 完整、run 未入单）。
    path.write_bytes(before)
    assert _ok(run_cli("--json", "order", "--root", str(root), "show", "po_cli-0001"))["order"]["runs"] == []
    rec = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert rec["recovered"] == [ref]
    assert rec["order"]["runs"] == [ref]
    assert rec["view"]["next_action"] == "inspect_runs"
    again = _ok(run_cli("--json", "order", "--root", str(root), "recover-runs", "po_cli-0001"))
    assert again["recovered"] == [] and again["order"]["runs"] == [ref]
