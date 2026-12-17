"""V6-02 装配干跑：CLI order dry-run 的零写盘/逐槽来源/缺件一次列全/同源对照/过期预闸。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli

AT = "2026-12-15T16:00:00+08:00"
D1 = "1" * 64
D2 = "2" * 64
SCHEMA = json.loads((REPO / "app" / "schema" / "nf-dry-run.schema.json").read_text(encoding="utf-8"))


def _plan(slots: list[str], *, gate: bool = False, weight: int = 40) -> dict:
    steps = [
        {"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
         "module": "mod-outline", "weight": weight, "inputs": ["SLT-01"],
         "outputs": ["outline"], "inputs_digest": "a" * 64},
        {"id": "S02", "node": "N03", "stage": "N01", "executor": "module",
         "module": "mod-outline", "weight": 20, "inputs": ["outline"], "outputs": ["out"]},
    ]
    if gate:
        steps.append({"id": "S03", "node": "N04", "stage": "N01", "executor": "gate",
                      "weight": 10, "inputs": ["out"], "outputs": ["out"],
                      "gate": {"prompt": "确认可用？", "block_on": "always"}})
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [],
        "slots": slots,
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _create(home: Path, tmp_path: Path, inputs: list[dict], *, released: bool = False,
            order_id: str = "po_dry-0001") -> None:
    patch = {"inputs": inputs}
    if released:
        patch["recipe"] = {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}
        patch["targets"] = [{"form": "longform", "format": "docx", "profile": "default", "required": True}]
    p = _write(tmp_path / "patch.json", patch)
    env = run_cli("order", "new", "--legacy", "--root", str(home), "--id", order_id, "--title", "干跑单",
                  "--from", str(p), "--at", AT, "--json").envelope()
    assert env["ok"], env
    if released:
        env = run_cli("order", "release", order_id, "--root", str(home), "--at", AT, "--json").envelope()
        assert env["ok"], env


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _snapshot(home: Path) -> dict:
    out = {}
    if not home.exists():
        return out
    for p in sorted(home.rglob("*")):
        rel = p.relative_to(home).as_posix()
        if p.is_file():
            st = p.stat()
            out[rel] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        else:
            out[rel + "/"] = "dir"
    return out


def _dry(home: Path, tmp_path: Path, plan: dict, *extra: str, order_id: str = "po_dry-0001"):
    pf = _write(tmp_path / "plan.json", plan)
    return run_cli("order", "dry-run", order_id, "--root", str(home), "--plan", str(pf), "--json", *extra)


def test_dry_run_is_zero_write_and_deterministic_for_draft_and_released(tmp_path: Path):
    for released in (False, True):
        home = tmp_path / ("home-released" if released else "home-draft")
        _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
                released=released)
        plan = _plan(["SLT-01"])
        before = _snapshot(home)
        order_before = _read_json(home / "orders" / "po_dry-0001.json")
        r1 = _dry(home, tmp_path, plan).envelope()
        r2 = _dry(home, tmp_path, plan).envelope()
        after = _snapshot(home)
        assert r1["ok"] and r1["exit"] == 0, r1
        assert before == after, "dry-run 必须零写盘（文件集合/大小/mtime/内容摘要全同）"
        assert order_before == _read_json(home / "orders" / "po_dry-0001.json"), "生产单零变更"
        assert not (home / "runs").exists(), "不建 run_dir"
        a, b = r1["result"], r2["result"]
        assert a == b, "同 order+plan 两次干跑结果一致"
        assert a["schema"] == "nf-dry-run/1"
        assert a["verdict"] == "ready"
        jsonschema.Draft202012Validator(SCHEMA).validate(a)
        shown = run_cli("order", "show", "po_dry-0001", "--root", str(home), "--json").json()["result"]
        assert a["order_ref"]["canonical_digest"] == shown["canonical_digest"]
        assert a["order_ref"]["revision"] == 1
        assert a["order_ref"]["order_id"] == "po_dry-0001"
        assert a["slots"][0]["status"] == "bound"
        assert a["slots"][0]["source"]["ref"] == "$.inputs[0]"
        assert "run_recorded" not in json.dumps(order_before, ensure_ascii=False)
        assert not any(p.name.endswith(".lock") for p in home.rglob("*"))


def test_dry_run_lists_all_slot_blockers_once_and_exits_zero(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [
        {"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"},
        {"slot": "SLT-02", "uri": "b.md", "digest": None, "kind": "file"},
    ])
    plan = _plan(["SLT-01", "SLT-02", "SLT-03", "SLT-04", "SLT-05"])
    env = _dry(home, tmp_path, plan).envelope()
    assert env["ok"] and env["exit"] == 0, "blocked 是答案不是错误"
    res = env["result"]
    assert res["verdict"] == "blocked"
    blocking = res["blocking"]
    assert len(blocking) == 4, blocking
    assert sum(1 for b in blocking if b["code"] == "NF-DRY-002") == 1
    assert sum(1 for b in blocking if b["code"] == "NF-DRY-001") == 3
    for b in blocking:
        assert b["path"].startswith("$.slots[") and b["message"] and b["fix"]
    by_slot = {s["slot"]: s for s in res["slots"]}
    assert by_slot["SLT-01"]["status"] == "bound" and by_slot["SLT-01"]["source"]
    assert by_slot["SLT-02"]["status"] == "pending" and by_slot["SLT-02"]["source"] is None
    for name in ("SLT-03", "SLT-04", "SLT-05"):
        assert by_slot[name]["status"] in ("missing", "candidate")
        assert by_slot[name]["reason"]
    assert res["summary"]["slots_total"] == 5 and res["summary"]["slots_bound"] == 1
    assert res["summary"]["slots_missing"] == 4


def test_dry_run_steps_and_gates_are_a_forecast_not_a_done_run(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
            released=True)
    plan = _plan(["SLT-01"], gate=True)
    res = _dry(home, tmp_path, plan).envelope()["result"]
    assert [s["id"] for s in res["steps"]] == ["S01", "S02", "S03"]
    assert [s["decision"] for s in res["steps"]] == ["would_run", "would_run", "would_gate"]
    assert all("status" not in s for s in res["steps"]), "干跑 step 没有 status=done"
    assert all("artifact_digest" not in s for s in res["steps"])
    assert res["steps"][2]["gate"]["prompt"] == "确认可用？"
    assert res["gates"] == [{"step": "S03", "prompt": "确认可用？", "block_on": "always"}]
    assert res["steps"][0]["would_artifact_digest"] and len(res["steps"][0]["would_artifact_digest"]) == 64
    assert res["steps"][2]["would_artifact_digest"] is None
    assert any(w["code"] == "NF-DRY-W01" for w in res["warnings"])
    assert res["verdict"] == "ready"


def test_dry_run_compare_with_real_run_and_divergences(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
            released=True)
    plan = _plan(["SLT-01"], gate=True)
    pf = _write(tmp_path / "plan.json", plan)
    run = run_cli("order", "run", "po_dry-0001", "--root", str(home), "--plan", str(pf),
                  "--at", AT, "--json").envelope()
    assert run["ok"], run
    run_dir = Path(run["result"]["run_dir"])
    assert (run_dir / "run.json").is_file()
    cmp_env = _dry(home, tmp_path, plan, "--compare", str(run_dir)).envelope()
    assert cmp_env["ok"], cmp_env
    view = cmp_env["result"]
    assert view["schema"] == "nf-dry-run-compare-view/1"
    cmp = view["compare"]
    assert cmp["schema"] == "nf-dry-run-compare/1"
    assert cmp["match"] is True, cmp
    assert cmp["gates_compared"] == 1 and cmp["artifacts_compared"] == 2
    # 改坏 run.json 的 artifact_digest → 分歧列出，不静默 match。
    bad_dir = tmp_path / "badrun"
    bad_dir.mkdir()
    bad = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    bad["steps"][0]["artifact_digest"] = "0" * 64
    _write(bad_dir / "run.json", bad)
    cmp2 = _dry(home, tmp_path, plan, "--compare", str(bad_dir)).envelope()["result"]["compare"]
    assert cmp2["match"] is False
    assert any(d["kind"] == "artifact_digest_mismatch" for d in cmp2["divergences"])
    # 换一份 plan → plan_digest_mismatch。
    plan2 = _plan(["SLT-01"], gate=True, weight=41)
    cmp3 = _dry(home, tmp_path, plan2, "--compare", str(run_dir)).envelope()["result"]["compare"]
    assert cmp3["match"] is False
    assert any(d["kind"] == "plan_digest_mismatch" for d in cmp3["divergences"])


def test_from_dry_run_gate_accepts_current_and_rejects_stale(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
            released=True)
    plan = _plan(["SLT-01"], gate=True)
    pf = _write(tmp_path / "plan.json", plan)
    dry = _dry(home, tmp_path, plan).envelope()["result"]
    assert dry["verdict"] == "ready"
    digest = dry["dry_run_digest"]
    ok = run_cli("order", "run", "po_dry-0001", "--root", str(home), "--plan", str(pf),
                 "--from-dry-run", digest, "--at", AT, "--json").envelope()
    assert ok["ok"], ok
    run_dir = Path(ok["result"]["run_dir"])
    state = _read_json(run_dir / "run.json")
    assert state["preflight_digest"] == digest
    # order 已追加 run 引用 → canonical_digest 变 → 旧 digest 不再授权新的 run。
    stale = run_cli("order", "run", "po_dry-0001", "--root", str(home), "--plan", str(pf),
                    "--from-dry-run", digest, "--at", AT, "--json")
    assert stale.returncode != 0
    assert stale.json()["error"]["code"] == "NF-DRY-004"
    # 改 plan 后旧 digest 也失效（新 revision 的 order 上）。
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
            released=True, order_id="po_dry-0002")
    plan2 = _plan(["SLT-01"], gate=True)
    pf2 = _write(tmp_path / "plan2.json", plan2)
    d2 = run_cli("order", "dry-run", "po_dry-0002", "--root", str(home), "--plan", str(pf2),
                 "--json").json()["result"]["dry_run_digest"]
    plan2["steps"][0]["weight"] = 41
    _write(pf2, plan2)
    stale2 = run_cli("order", "run", "po_dry-0002", "--root", str(home), "--plan", str(pf2),
                     "--from-dry-run", d2, "--at", AT, "--json")
    assert stale2.returncode != 0 and stale2.json()["error"]["code"] == "NF-DRY-004"


def test_from_dry_run_blocked_prediction_cannot_authorize_run(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
            released=True)
    plan = _plan(["SLT-01", "SLT-09"])
    pf = _write(tmp_path / "plan.json", plan)
    dry = run_cli("order", "dry-run", "po_dry-0001", "--root", str(home), "--plan", str(pf),
                  "--json").json()["result"]
    assert dry["verdict"] == "blocked"
    env = run_cli("order", "run", "po_dry-0001", "--root", str(home), "--plan", str(pf),
                  "--from-dry-run", dry["dry_run_digest"], "--at", AT, "--json")
    assert env.returncode != 0
    assert env.json()["error"]["code"] == "NF-DRY-005"
    assert not (home / "runs").exists() or not list((home / "runs").rglob("run.json")), "不得建 run"


def test_invalid_plan_is_rejected_with_json_pointer_no_partial_result(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}])
    plan = _plan(["SLT-01"])
    del plan["steps"][0]["executor"]
    r = _dry(home, tmp_path, plan)
    env = r.json()
    assert r.returncode == 1 and env["ok"] is False
    assert env["error"]["code"] == "NF-DRY-006"
    assert env["error"]["path"].startswith("$.steps[0]")
    assert env["result"]["schema"] == "nf-validate-report/1", "不是半份 nf-dry-run 结果"


def test_dry_run_writes_nothing_when_blocked_too(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [])
    before = _snapshot(home)
    res = _dry(home, tmp_path, _plan(["SLT-01", "SLT-02"])).json()["result"]
    assert res["verdict"] == "blocked"
    assert before == _snapshot(home)

def test_schema_id_widths_allow_budget_plans_and_reject_out_of_range(tmp_path: Path):
    """缺口闭合：step.id 放宽为 S 加 2–4 位数字、slot id 为 SLT- 加 2–5 位数字，
    1,000 步 plan 与 10,000 槽 plan 是合法输入；越界（5 位 step / 6 位槽）仍被 NF-DRY-006 拒。"""
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-001", "uri": "a.md", "digest": D1, "kind": "file"}])
    steps = [{"id": f"S{i:04d}", "node": "N02", "stage": "N01", "executor": "module",
              "module": "m", "weight": 1, "inputs": ["x"], "outputs": [f"o{i}"]}
             for i in range(1, 1001)]
    plan = _plan(["SLT-001"])
    plan["steps"] = steps
    res = _dry(home, tmp_path, plan).json()["result"]
    assert res["verdict"] == "ready" and res["summary"]["steps_total"] == 1000
    assert res["steps"][-1]["id"] == "S1000"

    # 5 位 step id 仍越界（^S[0-9]{2,4}$）
    bad = _plan(["SLT-001"])
    bad["steps"][0]["id"] = "S10000"
    env_bad = _dry(home, tmp_path, bad).json()
    assert env_bad["ok"] is False and env_bad["error"]["code"] == "NF-DRY-006"
    assert env_bad["error"]["path"] == "$.steps[0].id"

    # 10,000 槽（SLT-00000..SLT-09999）合法
    home2 = tmp_path / "home2"
    slots = [f"SLT-{i:05d}" for i in range(0, 10000)]
    _create(home2, tmp_path, [{"slot": s, "uri": "a.md", "digest": D1, "kind": "file"} for s in slots],
            order_id="po_dry-0002")
    plan2 = _plan(slots)
    res2 = _dry(home2, tmp_path, plan2, order_id="po_dry-0002").json()["result"]
    assert res2["verdict"] == "ready"
    assert res2["summary"]["slots_total"] == 10000 and res2["summary"]["slots_bound"] == 10000

    # 6 位槽名越界（^SLT-[0-9]{2,5}$）
    plan3 = _plan(["SLT-000000"])
    env3 = _dry(home2, tmp_path, plan3, order_id="po_dry-0002").json()
    assert env3["ok"] is False and env3["error"]["code"] == "NF-DRY-006"
    assert env3["error"]["path"] == "$.slots[0]"
