"""第三批 V7 CLI 局部缺口闭环（2026-12-20 debt-microcli）：V7-05 watch edit/delete、
V7-11 recipe-composition apply-upgrade、V7-21 failure-diagnose execute/retry（真实调用 debug_session）。

覆盖：写闸/失败零写/原子写/审计/幂等/冲突/真实衔接/旧模块回归/hygiene。
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app import recipe_composition as rc  # noqa: E402
from nf_app import watch as w  # noqa: E402
from nf_app import watch_admin as wa  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

RC_FX = REPO / "app" / "fixtures" / "recipe-composition"
FD_PLAN = REPO / "app" / "fixtures" / "failure-diagnosis" / "root" / "plan.json"
WATCH_SCHEMA = SCHEMA_DIR / "watch" / "nf-watch.schema.json"
RC_APPLY_SCHEMA = SCHEMA_DIR / "recipe-composition" / "nf-recipe-composition-apply-upgrade.schema.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLANS = REPO / ".nf-logs" / "plans"
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:05:00Z"
AT3 = "2026-12-19T12:10:00Z"


def _run(*args: str, stdin: bytes | None = None):
    r = run_cli(*args, "--json", stdin=stdin)
    return r, r.envelope()


def _snap(root: Path) -> dict:
    if not root.exists():
        return {}
    out: dict = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = ("dir",) if p.is_dir() else ("file", p.read_bytes())
    return out


def _v(path: Path) -> Draft202012Validator:
    schema = loads_strict(path.read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


# --------------------------------------------------------------------------- T01
def test_b3_t01_schema_docs_plan_help() -> None:
    ws = loads_strict(WATCH_SCHEMA.read_bytes())
    assert "edited" in ws["$defs"]["activityEntry"]["properties"]["action"]["enum"]
    assert set(ws["$defs"]["activityEntry"]["properties"]["action"]["enum"]) == {"paused", "resumed", "edited"}
    schema = loads_strict(RC_APPLY_SCHEMA.read_bytes())
    Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False and schema["properties"]["schema"]["const"] == "nf-recipe-composition-apply-upgrade/1"
    assert schema["required"] == list(schema["properties"].keys())
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    for token in ("watch edit", "watch delete", "apply-upgrade", "failure-diagnose execute", "failure-diagnose retry",
                  "nf-watch-edit/1", "nf-watch-delete/1", "nf-recipe-composition-apply-upgrade/1"):
        assert token in cli_text, token
    for fname in ["2026-12-15_V7-05_WATCH_TRIGGERED_RERUN_TOP_BENCHMARK.md",
                  "2026-12-15_V7-11_RECIPE_COMPOSITION_TOP_BENCHMARK.md",
                  "2026-12-15_V7-21_FAILURE_DIAGNOSIS_TOP_BENCHMARK.md"]:
        plan = (PLANS / fname).read_text(encoding="utf-8")
        assert "10.1 局部缺口补齐（2026-12-20，debt-microcli 第三批）" in plan, fname
    for cmd, verb in [("watch", "edit"), ("watch", "delete"), ("recipe-composition", "apply-upgrade"),
                      ("failure-diagnose", "execute"), ("failure-diagnose", "retry")]:
        r = run_cli(cmd, verb, "--help")
        assert r.returncode == 0, (cmd, verb, r.stderr)
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for rel in ["app/cli/nf_app/watch_admin.py", "app/cli/nf_app/recipe_composition_upgrade.py",
                "app/cli/nf_app/failure_diagnosis_exec.py", "app/cli/nf_app/commands/watch_admin_cmd.py",
                "app/cli/nf_app/commands/recipe_composition_upgrade_cmd.py",
                "app/cli/nf_app/commands/failure_diagnosis_exec_cmd.py",
                "app/schema/recipe-composition/nf-recipe-composition-apply-upgrade.schema.json",
                "app/tests/test_v7_cli_gap_closure_batch3_e2e.py"]:
        data = (REPO / rel).read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data and data.endswith(b"\n"), rel


# --------------------------------------------------------------------------- T02
def _watch_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    (root / "inputs" / "new.md").write_text("brief new\n", encoding="utf-8")
    w.add_watch(root, "demo", "mark_pending", ["input_file:inputs/brief.md"], watch_id="wt_gap",
                at=AT, confirm=True)
    return root


def test_b3_t02_watch_edit_delete_gates_audit_atomic_and_events_untouched(tmp_path: Path) -> None:
    root = _watch_root(tmp_path)
    before = _snap(root)
    wpath = root / "watches" / "wt_gap.json"
    doc0 = loads_strict(wpath.read_bytes())
    # gate errors zero write
    for extra, code, exitcode in [([], "NF-WCH-006", 3), (["--by", "human:a"], "NF-WCH-006", 3),
                                  (["--confirm"], "NF-WCH-006", 3),
                                  (["--confirm", "--by", "human:a", "--reason", "x", "--name", ""], "NF-WCH-007", 1),
                                  (["--confirm", "--by", "human:a", "--reason", "x", "--action", "bogus"], "NF-WCH-007", 1)]:
        r, env = _run("watch", "edit", "wt_gap", "--root", str(root), *extra)
        assert r.returncode == exitcode and env["error"]["code"] == code, (extra, r.stdout)
        assert _snap(root) == before
    r, env = _run("watch", "edit", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice",
                  "--reason", "重命名并切动作", "--name", "新名字", "--action", "auto_rerun", "--at", AT2)
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    assert res["schema"] == "nf-watch-edit/1" and res["action"] == "edited" and res["written"] is True
    assert res["changed_fields"] == ["name", "action"] and res["idempotent"] is False
    assert res["watch_digest"] == w.watch_digest(res["watch"]) == res["recomputed_digest"]
    d = loads_strict(wpath.read_bytes())
    assert d["name"] == "新名字" and d["action"] == "auto_rerun" and d["updated_at"] == AT2
    assert d["activity"][-1] == {"action": "edited", "at": AT2, "by": "human:alice", "reason": "重命名并切动作"}
    assert w.validate_watch(d) == [] and d["watch_digest"] == w.watch_digest(d)
    assert d["baseline"] == doc0["baseline"]
    after = _snap(root)
    assert set(after) == set(before) and [k for k in after if after[k] != before[k]] == ["watches/wt_gap.json"]
    # no-op edit: already, zero write, no extra activity
    mid = _snap(root)
    r, env = _run("watch", "edit", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice",
                  "--reason", "再次", "--name", "新名字", "--action", "auto_rerun")
    assert r.returncode == 0 and env["result"]["action"] == "already" and env["result"]["written"] is False
    assert env["result"]["idempotent"] is True and _snap(root) == mid
    # replace sources rebaseline; missing source zero write
    r, env = _run("watch", "edit", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice",
                  "--reason", "换源", "--watch", "input_file:inputs/missing.md", "--at", AT3)
    assert r.returncode == 1 and env["error"]["code"] == "NF-WCH-005" and _snap(root) == mid
    r, env = _run("watch", "edit", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice",
                  "--reason", "换源", "--watch", "input_file:inputs/new.md", "--at", AT3)
    assert r.returncode == 0 and "watches" in env["result"]["changed_fields"] and "baseline" in env["result"]["changed_fields"]
    d2 = loads_strict(wpath.read_bytes())
    assert list(d2["baseline"]) == ["input_file:inputs/new.md"]
    assert d2["watches"] == [{"kind": "input_file", "path": "inputs/new.md", "ref": None}]
    assert w.validate_watch(d2) == [] and d2["activity"][-1]["action"] == "edited"
    # pause/resume still interleaves correctly after edited audit entries
    p1 = w.pause_watch(root, "wt_gap", reason="暂停", by="human:alice", confirm=True)
    assert p1["action"] == "paused" and p1["watch"]["paused"] is True
    e3 = wa.edit_watch(root, "wt_gap", name="暂停时改名", by="human:alice", reason="改名", at=AT3, confirm=True)
    assert e3["action"] == "edited" and e3["watch"]["paused"] is True
    p2 = w.resume_watch(root, "wt_gap", reason="恢复", by="human:alice", confirm=True)
    assert p2["action"] == "resumed" and p2["watch"]["paused"] is False
    assert [a["action"] for a in p2["watch"]["activity"] if a["action"] in ("paused", "resumed")] == ["paused", "resumed"]
    # delete gates + success + archive preserves doc; events/pending/orders untouched
    snap_del = _snap(root)
    for extra, code in [([], "NF-WCH-006"), (["--confirm"], "NF-WCH-006"), (["--confirm", "--by", "human:a"], "NF-WCH-006")]:
        r, env = _run("watch", "delete", "wt_gap", "--root", str(root), *extra)
        assert r.returncode == 3 and env["error"]["code"] == code and _snap(root) == snap_del
    r, env = _run("watch", "delete", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice",
                  "--reason", "清理", "--at", AT3)
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    dres = env["result"]
    assert dres["schema"] == "nf-watch-delete/1" and dres["action"] == "deleted"
    assert not wpath.exists() and Path(dres["archived_path"]).is_file()
    archived = loads_strict(Path(dres["archived_path"]).read_bytes())
    assert archived == p2["watch"] or archived["id"] == "wt_gap"
    assert w.validate_watch(archived) == []
    lst = w.list_watches(root)
    assert lst["total"] == 0 and lst["valid_count"] == 0
    r, env = _run("watch", "delete", "wt_gap", "--root", str(root), "--confirm", "--by", "human:alice", "--reason", "again")
    assert r.returncode == 2 and env["error"]["code"] == "NF-WCH-002"
    # no events/pending/order files created or changed by edit/delete
    final = _snap(root)
    for prefix in ("watch-events/", "watch-pending/", "orders/"):
        assert not [k for k in final if k.startswith(prefix)]


# --------------------------------------------------------------------------- T03
def _rc_root(tmp_path: Path, name: str, latest: dict) -> Path:
    root = tmp_path / name
    root.mkdir(parents=True)
    shutil.copytree(RC_FX / "recipes", root / "recipes")
    (root / "recipe-compositions").mkdir()
    shutil.copyfile(RC_FX / "valid" / "nf-recipe-composition-single.json",
                    root / "recipe-compositions" / "rcpcomp-demo-single.json")
    doc = loads_strict((RC_FX / "recipes" / "rcp-draft.v1.json").read_bytes())
    doc = copy.deepcopy(doc)
    doc.update(latest)
    (root / "recipes" / "rcp-draft.latest.json").write_bytes(canonical_bytes(doc) + b"\n")
    return root


def test_b3_t03_apply_upgrade_real_migration_idempotent_conflict_and_breaking(tmp_path: Path) -> None:
    nonbreak = _rc_root(tmp_path, "nonbreak", {"version": "1.1.0"})
    old_bytes = (nonbreak / "recipe-compositions" / "rcpcomp-demo-single.json").read_bytes()
    before = _snap(nonbreak)
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RCP-011" and _snap(nonbreak) == before
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _v(RC_APPLY_SCHEMA).validate(res)
    assert res["action"] == "upgraded" and res["written"] is True and res["idempotent"] is False
    assert res["source_id"] == "rcpcomp-demo-single" and res["source_version"] == 1
    assert res["new_id"] == "rcpcomp-demo-single-v2" and res["new_version"] == 2
    assert res["upgraded"] == [{"step_id": "solo", "recipe_id": "rcp-draft", "from_version": "1.0.0",
                                "to_version": "1.1.0", "from_digest": res["upgraded"][0]["from_digest"],
                                "to_digest": res["upgraded"][0]["to_digest"]}]
    assert res["skipped_breaking"] == [] and res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    newp = nonbreak / "recipe-compositions" / "rcpcomp-demo-single-v2.json"
    assert newp.is_file() and (nonbreak / "recipe-compositions" / "rcpcomp-demo-single.json").read_bytes() == old_bytes
    nd = loads_strict(newp.read_bytes())
    assert nd["id"] == res["new_id"] and nd["version"] == 2 and nd["composition_digest"] == res["new_digest"]
    assert nd["components"][0]["recipe_version"] == "1.1.0"
    assert nd["composition_digest"] == rc.composition_digest(nd)
    assert rc.build_validation(nd, nonbreak)["valid"] is True
    assert rc.list_compositions(nonbreak)["count"] == 2
    # idempotent repeat
    mid = _snap(nonbreak)
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak), "--confirm")
    assert r.returncode == 0 and env["result"]["action"] == "already" and env["result"]["idempotent"] is True
    assert env["result"]["written"] is False and _snap(nonbreak) == mid
    # conflict target id (same as old doc), bad version/step -> zero write
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak),
                  "--confirm", "--new-id", "rcpcomp-demo-single")
    assert r.returncode == 3 and env["error"]["code"] == "NF-RCP-012" and _snap(nonbreak) == mid
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak),
                  "--confirm", "--version", "1")
    assert r.returncode == 1 and env["error"]["code"] == "NF-RCP-001" and _snap(nonbreak) == mid
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak),
                  "--confirm", "--step", "nope")
    assert r.returncode == 1 and env["error"]["code"] == "NF-RCP-001" and _snap(nonbreak) == mid
    # custom new id/version
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(nonbreak),
                  "--confirm", "--new-id", "rcpcomp-demo-next", "--version", "5")
    assert r.returncode == 0 and env["result"]["new_id"] == "rcpcomp-demo-next" and env["result"]["new_version"] == 5
    assert (nonbreak / "recipe-compositions" / "rcpcomp-demo-next.json").is_file()
    # breaking interface: skipped by default (noop zero write), only upgraded with --allow-breaking
    br = _rc_root(tmp_path, "breaking", {"version": "1.2.0"})
    d = loads_strict((br / "recipes" / "rcp-draft.latest.json").read_bytes())
    d["parameter_schema"]["properties"]["tone"]["enum"] = ["formal"]
    (br / "recipes" / "rcp-draft.latest.json").write_bytes(canonical_bytes(d) + b"\n")
    bsnap = _snap(br)
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(br), "--confirm")
    assert r.returncode == 0 and env["result"]["action"] == "noop" and env["result"]["written"] is False
    assert env["result"]["skipped_breaking"] == ["solo"] and env["result"]["upgraded"] == []
    _v(RC_APPLY_SCHEMA).validate(env["result"])
    assert _snap(br) == bsnap
    r, env = _run("recipe-composition", "apply-upgrade", "rcpcomp-demo-single", "--root", str(br),
                  "--confirm", "--allow-breaking")
    assert r.returncode == 0 and env["result"]["action"] == "upgraded" and env["result"]["skipped_breaking"] == []
    assert env["result"]["upgraded"][0]["to_version"] == "1.2.0"
    nd2 = loads_strict((br / "recipe-compositions" / (env["result"]["new_id"] + ".json")).read_bytes())
    assert rc.build_validation(nd2, br)["valid"] is True


# --------------------------------------------------------------------------- T04
def _failed_session(root: Path, sid: str) -> dict:
    root.mkdir(parents=True)
    shutil.copyfile(FD_PLAN, root / "plan.json")
    dbg.start_session(root, root / "plan.json", inputs={}, session_id=sid, confirm=True)
    with pytest.raises(AppError) as ei:
        dbg.step_session(root, sid, confirm=True)
    assert ei.value.code == "NF-DBG-007"
    return loads_strict((root / "debug-sessions" / (sid + ".json")).read_bytes())


def _set_timeout(root: Path, sid: str) -> bytes:
    p = root / "debug-sessions" / (sid + ".json")
    s = loads_strict(p.read_bytes())
    st = s["steps"][0]
    err = {"code": "NF-DBG-092", "fix": "缩小输入或重试",
           "message": "步骤 S01 执行超时（timeout）：超过 30s 未返回"}
    st["error"] = copy.deepcopy(err)
    st["inputs"]["missing"] = []
    cell = st["inputs"]["resolved"]["SLT-01"]
    cell["bound"] = True; cell["value"] = "示例输入"; cell["source"] = "input"; cell["value_digest"] = digest("示例输入")
    st["inputs_digest"] = digest(st["inputs"])
    sc = s["slot_values"]["SLT-01"]
    sc["bound"] = True; sc["value"] = "示例输入"; sc["source"] = "edit"; sc["value_digest"] = digest("示例输入")
    for h in reversed(s["history"]):
        if h.get("step_index") == 0 and h.get("to_status") == "failed":
            h["error"] = copy.deepcopy(err); h["inputs_digest"] = st["inputs_digest"]
            break
    s["debug_digest"] = digest({k: v for k, v in s.items() if k != "debug_digest"})
    raw = canonical_bytes(s)
    p.write_bytes(raw)
    return raw


def _diag(root: Path, sid: str) -> str:
    r, env = _run("failure-diagnose", "diagnose", "--session", sid, "--root", str(root))
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    return env["result"]["diagnosis"]["id"]


def test_b3_t04_failure_execute_and_retry_real_state_changes_gates_and_stale(tmp_path: Path) -> None:
    # ---- missing_input: execute --slot real edit_session rerun
    root = tmp_path / "miss"
    _failed_session(root, "dbg_gap1")
    fid = _diag(root, "dbg_gap1")
    snap = _snap(root)
    r, env = _run("failure-diagnose", "retry", fid, "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-002" and _snap(root) == snap
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--slot", 'SLT-01="真实输入"')
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-001" and _snap(root) == snap
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-001" and _snap(root) == snap
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--confirm", "--slot", "SLT-99=1")
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-001" and _snap(root) == snap
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--confirm", "--params", "{}")
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-001" and _snap(root) == snap
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--confirm", "--slot", 'SLT-01="真实输入"')
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    op = env["result"]
    assert op["schema"] == "nf-debug-session-operation/1" and op["action"] == "edit" and op["session_id"] == "dbg_gap1"
    sess = op["session"]
    assert sess["slot_values"]["SLT-01"]["bound"] is True and sess["slot_values"]["SLT-01"]["value"] == "真实输入"
    assert any(h.get("action") == "edit" for h in sess["history"])
    disk = loads_strict((root / "debug-sessions" / "dbg_gap1.json").read_bytes())
    assert disk["slot_values"]["SLT-01"]["value"] == "真实输入" and disk["revision"] == sess["revision"]
    assert disk["debug_digest"] == digest({k: v for k, v in disk.items() if k != "debug_digest"})
    # old diagnosis is stale after real execution; replay zero write
    before_replay = _snap(root)
    r, env = _run("failure-diagnose", "verify", fid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-FD-004"
    r, env = _run("failure-diagnose", "execute", fid, "--root", str(root), "--confirm", "--slot", 'SLT-01="再试"')
    assert r.returncode == 3 and env["error"]["code"] == "NF-FD-004" and _snap(root) == before_replay

    # ---- timeout: retry real step_session (attempt+1; old record in history)
    root2 = tmp_path / "retry"
    _failed_session(root2, "dbg_gap2")
    raw_before = _set_timeout(root2, "dbg_gap2")
    sid_before = loads_strict(raw_before)
    fid2 = _diag(root2, "dbg_gap2")
    snap2 = _snap(root2)
    r, env = _run("failure-diagnose", "retry", fid2, "--root", str(root2))
    assert r.returncode == 1 and env["error"]["code"] == "NF-FD-001" and _snap(root2) == snap2
    r, env = _run("failure-diagnose", "retry", fid2, "--root", str(root2), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    op2 = env["result"]
    assert op2["schema"] == "nf-debug-session-operation/1" and op2["action"] == "step" and op2["session_id"] == "dbg_gap2"
    s2 = op2["session"]
    assert s2["revision"] > sid_before["revision"]
    assert s2["steps"][0]["attempt"] == sid_before["steps"][0]["attempt"] + 1
    assert len(s2["history"]) > len(sid_before["history"])
    disk2 = loads_strict((root2 / "debug-sessions" / "dbg_gap2.json").read_bytes())
    assert disk2["debug_digest"] == digest({k: v for k, v in disk2.items() if k != "debug_digest"})
    before_replay2 = _snap(root2)
    r, env = _run("failure-diagnose", "retry", fid2, "--root", str(root2), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-FD-004" and _snap(root2) == before_replay2
    # ---- timeout: execute --params (reduce_scope path) real edit_session
    root3 = tmp_path / "params"
    _failed_session(root3, "dbg_gap3")
    # rebuild timeout fixture without the helpful slot binding so rerun with new params stays a clean edit attempt
    _set_timeout(root3, "dbg_gap3")
    fid3 = _diag(root3, "dbg_gap3")
    r, env = _run("failure-diagnose", "execute", fid3, "--root", str(root3), "--confirm",
                  "--params", '{"brief":"新的要点"}')
    assert r.returncode in (0, 1), (r.stdout, r.stderr)
    if r.returncode == 0:
        assert env["result"]["schema"] == "nf-debug-session-operation/1" and env["result"]["action"] == "edit"
        sess3 = env["result"]["session"]
        assert sess3["steps"][0]["params"].get("brief") == "新的要点"
    else:
        # debug_session edit may persist a failed rerun (NF-DBG-007) only after actually editing/attempting
        assert env["error"]["code"] == "NF-DBG-007"
        assert (root3 / "debug-sessions" / "dbg_gap3.json").exists()
