"""V6-62 装配视图（nf-assembly-view/1）S1–S5 e2e（14 道口径）。
运行：python -X utf8 -m pytest app/tests/test_v6_62_e2e.py -q
用真实 V6-59 fixture builder 生成的生产单 root（order/release/run 全经真实 op）；不 mock 数据源。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import core  # noqa: E402

import test_v6_59_e2e as t59  # noqa: E402
import perf_gate

OID = t59.OID
ALICE = {"id": "human:alice", "kind": "human", "name": "Alice", "role": "editor"}
OPS = ["assembly-view-show", "assembly-view-select", "assembly-view-actions", "assembly-view-submit-task", "assembly-view-execute"]
READ_OPS = OPS[:3]
WRITE_OPS = OPS[3:]


def _root(tmp_path: Path, save_rebuild: bool = False) -> Path:
    return t59._build_root(tmp_path, save_rebuild=save_rebuild)["root"]


def _ok(op: str, req: dict) -> dict:
    env = core.call(op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"))
    return env["result"]


def _err(op: str, req: dict, code: str | None = None) -> dict:
    env = core.call(op, req)
    assert env["ok"] is False and env["exit"] != 0 and env.get("error"), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    if code:
        assert e["code"] == code, (op, code, e)
    return env


def _show(root: Path, oid: str = OID) -> dict:
    return _ok("assembly-view-show", {"root": str(root), "order_id": oid})


def _sel(root: Path, node: str, **kw) -> dict:
    req = {"root": str(root), "order_id": OID, "node_id": node}
    req.update(kw)
    return _ok("assembly-view-select", req)


def _js(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], (name, [(list(e.absolute_path), e.message) for e in errs][:5])


def _digest(root: Path, rel: str) -> str:
    return hashlib.sha256((root / rel).read_bytes()).hexdigest()


def _node(view: dict, node_id: str) -> dict:
    return view["nodes_index"][node_id]


# 1 schema / registry / docs / Studio static / CLI help
def test_q01_schema_registry_docs_studio_and_cli():
    for n in ["nf-assembly-view", "nf-assembly-view-selection", "nf-assembly-view-actions", "nf-assembly-view-operation"]:
        s = json.loads((SCHEMA_DIR / f"{n}.schema.json").read_text(encoding="utf-8"))
        assert s["$schema"].endswith("2020-12/schema")
    view_schema = json.loads((SCHEMA_DIR / "nf-assembly-view.schema.json").read_text(encoding="utf-8"))
    assert view_schema["additionalProperties"] is False
    assert view_schema["$defs"]["node"]["additionalProperties"] is False
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    for op in OPS:
        assert op in entries, op
    for op in READ_OPS:
        e = entries[op]
        assert e["side_effect"] == "none" and e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False, op
    for op in WRITE_OPS:
        e = entries[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True and e["examples"], op
    mcp = {t["name"] for t in json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))["tools"]}
    assert set(OPS) <= mcp
    nf_tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    by = {o["name"]: o for o in nf_tools["ops"]}
    for op in OPS:
        assert by[op]["documented"] is True, op
    for op in READ_OPS:
        assert by[op]["side_effect"] == "none", op
    for op in WRITE_OPS:
        assert by[op]["side_effect"] == "fs_write", op
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in OPS:
        assert ("`" + op + "`") in cli_doc, op
    svc = (REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "AssemblyViewService.cs").read_text(encoding="utf-8")
    for op in OPS:
        assert op in svc, op
    xaml = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AssemblyViewPage.xaml").read_text(encoding="utf-8")
    cs = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AssemblyViewPage.xaml.cs").read_text(encoding="utf-8")
    for word in ["输入槽", "做法", "运行", "产物", "交付", "AutomationProperties.Name", "KeyDown", "TabIndex", "OnNodeSelected", "DetailBox", "PreviewBox", "DiffBox", "ActionsList", "SubmitTaskButton", "ExecuteButton", "RollbackButton"]:
        assert word in xaml, word
    for word in ["assembly-view-select", "assembly-view-actions", "assembly-view-submit-task", "assembly-view-execute", "SelectNode", "OnExecute", "OnRollbackHint"]:
        assert word in svc + cs, word
    assert "AssemblyViews = new AssemblyViewService" in "\n".join((REPO / "app" / "windows" / "src" / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    helped = run_cli("assembly-view", "--help")
    assert "show" in helped.stdout or "select" in helped.stdout


# 2 real five-stage chain / actual refs / sha256 / cross links / missing reason
def test_q02_five_stage_chain_real_refs_and_missing(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    _js("nf-assembly-view", v)
    assert [s["kind"] for s in v["stages"]] == ["input", "recipe", "run", "artifact", "delivery"]
    assert [s["label"] for s in v["stages"]] == ["输入槽", "做法", "运行", "产物", "交付"]
    assert v["summary"]["stages"] == 5 and v["summary"]["nodes"] == len(v["nodes_index"])
    ins = v["stages"][0]["nodes"]
    assert [n["id"] for n in ins] == ["input:SLT-01", "input:SLT-02"]
    assert ins[0]["digest"] == _digest(root, "brief.txt") and ins[1]["digest"] == _digest(root, "notes.md")
    rec = v["stages"][1]["nodes"][0]
    assert rec["id"] == "recipe:rcp-demo@1.0.0" and rec["path"] == "recipes/rcp-demo.json" and rec["digest"] == _digest(root, rec["path"]) and rec["state"] == "available"
    run = v["stages"][2]["nodes"][0]
    assert run["path"] == "runs/po_wsb-0001/r1-01/run.json" and run["digest"] == _digest(root, run["path"]) and run["run_status"] == "completed"
    arts = v["stages"][3]["nodes"]
    assert "artifact:runs/po_wsb-0001/r1-01/result.md" in [a["id"] for a in arts]
    for a in arts:
        assert a["state"] == "available" and a["digest"] == _digest(root, a["path"]), a
    delv = v["stages"][4]["nodes"][0]
    assert delv["state"] == "not_available" and delv["digest"] == "" and delv["reason"] == "no_delivery_acceptance_for_order"
    assert {"stage": "delivery", "node_id": "delivery:not_available", "reason": "no_delivery_acceptance_for_order"} in v["missing"]
    assert "no_delivery_acceptance_for_order" in v["reasons"]
    # every internal link target is a real node in this view; every available path sha256 matches digest
    for nid, n in v["nodes_index"].items():
        for l in n["links"]:
            if l.get("to", "").startswith(("input:", "recipe:", "run:", "artifact:", "delivery:")):
                assert l["to"] in v["nodes_index"], (nid, l)
        if n["state"] in ("available", "modified") and n["path"]:
            assert hashlib.sha256((root / n["path"]).read_bytes()).hexdigest() == n["digest"], nid
    for nid, n in v["nodes_index"].items():
        assert [a["action"] for a in n["actions"]] == ["view", "diff", "submit-task", "execute", "rollback"], nid
    assert v["id"] == "av_" + v["view_digest"][:16]
    assert _show(root)["view_digest"] == v["view_digest"]  # deterministic re-compute


# 3 select same snapshot digest + preview + deterministic diff
def test_q03_select_same_digest_preview_diff(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    nid = "artifact:runs/po_wsb-0001/r1-01/result.md"
    s = _sel(root, nid, against="input:SLT-01", expected_view_digest=v["view_digest"])
    _js("nf-assembly-view-selection", s)
    n = _node(v, nid)
    assert s["view_digest"] == v["view_digest"] and s["view_id"] == v["id"]
    assert s["node_digest"] == n["digest"] == s["detail"]["digest"] == s["preview"]["digest"] == s["diff"]["digest"]
    for k in ("digest", "node_digest", "detail_digest", "preview_digest", "diff_digest"):
        assert s["selection"][k] == n["digest"], k
    assert s["detail"]["view_digest"] == v["view_digest"] and s["detail"]["order_digest"] == v["order_digest"]
    assert (root / n["path"]).read_text(encoding="utf-8")[:50] in s["preview"]["content"]
    assert s["diff"]["available"] is True and s["diff"]["kind"] == "deterministic_line_diff" and s["diff"]["lines"]
    assert s["diff"]["against_node_id"] == "input:SLT-01" and s["diff"]["against_digest"] == _node(v, "input:SLT-01")["digest"]
    s2 = _sel(root, nid, against="input:SLT-01")
    assert s2["diff"] == s["diff"] and s2["selection"] == s["selection"]
    # no baseline => honest unavailable diff with same digest
    s3 = _sel(root, "input:SLT-01")
    assert s3["diff"]["available"] is False and s3["diff"]["reason"] == "no_baseline_given_use_against_node_id" and s3["diff"]["digest"] == _node(v, "input:SLT-01")["digest"]
    # all real nodes selectable
    for nid, n in v["nodes_index"].items():
        ss = _sel(root, nid)
        assert ss["node_digest"] == n["digest"] and ss["selection"]["detail_digest"] == n["digest"], nid


# 4 unknown order/node, bad/tampered order, missing input file -> not_available reason
def test_q04_unknown_bad_order_and_missing_stage(tmp_path):
    root = _root(tmp_path)
    _err("assembly-view-show", {"root": str(root), "order_id": "po_nope-9999"}, "NF-AV-002")
    _err("assembly-view-show", {"root": str(root), "order_id": "../escape"}, "NF-AV-001")
    _err("assembly-view-select", {"root": str(root), "order_id": OID, "node_id": "artifact:nope"}, "NF-AV-004")
    _err("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": "node:nope"}, "NF-AV-004")
    _err("assembly-view-select", {"root": str(root), "order_id": OID, "node_id": "input:SLT-01", "against": "input:nope"}, "NF-AV-004")
    # bad order JSON / schema wrong / wrong id -> NF-AV-003
    bad = tmp_path / "bad"
    (bad / "orders").mkdir(parents=True)
    (bad / "orders" / f"{OID}.json").write_text("{not-json", encoding="utf-8")
    _err("assembly-view-show", {"root": str(bad), "order_id": OID}, "NF-AV-003")
    (bad / "orders" / f"{OID}.json").write_text(json.dumps({"schema": "nf-production-order/1", "id": "po_other-0002"}), encoding="utf-8")
    _err("assembly-view-show", {"root": str(bad), "order_id": OID}, "NF-AV-003")
    # missing input file => real node not_available with reason, no fake digest
    root2 = _root(tmp_path / "second")
    (root2 / "brief.txt").unlink()
    v2 = _show(root2)
    missing_in = v2["stages"][0]["nodes"][0]
    assert missing_in["id"] == "input:SLT-01" and missing_in["state"] == "not_available" and missing_in["digest"] == ""
    assert missing_in["reason"] == "input_file_not_found"
    assert any(m["node_id"] == "input:SLT-01" and m["reason"] == "input_file_not_found" for m in v2["missing"])
    assert "input_file_not_found" in v2["reasons"]
    s = _sel(root2, "input:SLT-01")
    assert s["preview"]["content"] == "" and s["preview"]["reason"] == "input_file_not_found"
    # missing recipe: delete recipe file, still a recipe node not_available
    root3 = _root(tmp_path / "third")
    (root3 / "recipes" / "rcp-demo.json").unlink()
    v3 = _show(root3)
    rr = v3["stages"][1]["nodes"][0]
    assert rr["state"] == "not_available" and rr["reason"] == "recipe_not_found_in_project_store"


# 5 stale: external mutation changes node digest/view digest; old expect rejected
def test_q05_stale_after_external_mutation(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    nid = "artifact:runs/po_wsb-0001/r1-01/result.md"
    old = _node(v, nid)["digest"]
    p = root / _node(v, nid)["path"]
    p.write_bytes(p.read_bytes() + b"\nEXTERNAL-EDIT-V6-62\n")
    env = core.call("assembly-view-select", {"root": str(root), "order_id": OID, "node_id": nid, "expected_view_digest": v["view_digest"]})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-010" and env["exit"] == 3 and v["view_digest"] in env["error"]["message"]
    env = core.call("assembly-view-select", {"root": str(root), "order_id": OID, "node_id": nid, "expected_node_digest": old})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-010"
    v2 = _show(root)
    assert v2["view_digest"] != v["view_digest"] and v2["id"] != v["id"]
    n2 = _node(v2, nid)
    assert n2["digest"] != old and n2["digest"] == hashlib.sha256(p.read_bytes()).hexdigest() and n2["state"] == "modified"
    s2 = _sel(root, nid, expected_view_digest=v2["view_digest"], against="input:SLT-01")
    assert s2["node_digest"] == n2["digest"] and s2["preview"]["digest"] == n2["digest"] and "EXTERNAL-EDIT-V6-62" in s2["preview"]["content"]
    assert s2["diff"]["available"] is True and s2["diff"]["same"] is False
    # order file edited -> order_digest changes, new view
    op = root / "orders" / f"{OID}.json"
    o = json.loads(op.read_text(encoding="utf-8")); o["title"] = "changed title"; op.write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
    v3 = _show(root)
    assert v3["order_digest"] != v2["order_digest"] and v3["view_digest"] != v2["view_digest"]


# 6 read actions descriptors + write permission matrix
def test_q06_actions_matrix_and_read_zero_write(tmp_path):
    root = _root(tmp_path)
    before = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    v = _show(root)
    for nid in ["input:SLT-01", "recipe:rcp-demo@1.0.0", "run:cfb3813c8dd3f6dc", "artifact:runs/po_wsb-0001/r1-01/result.md", "delivery:not_available"]:
        a = _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})
        _js("nf-assembly-view-actions", a)
        assert a["view_digest"] == v["view_digest"] and a["node_digest"] == _node(v, nid)["digest"]
        acts = {x["action"]: x for x in a["actions"]}
        assert list(acts) == ["view", "diff", "submit-task", "execute", "rollback"]
        assert acts["view"]["available"] is True and acts["view"]["why"]
        assert acts["submit-task"]["available"] is True and acts["submit-task"]["input_template"]["op"] == "assembly-view-submit-task"
    a_in = {x["action"]: x for x in _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": "input:SLT-01"})["actions"]}
    assert a_in["execute"]["available"] is False and "no_human_gate_action" in a_in["execute"]["why"]
    assert a_in["rollback"]["available"] is False and "no_v6_47" in a_in["rollback"]["why"]
    all_a = _ok("assembly-view-actions", {"root": str(root), "order_id": OID})
    assert all_a["count"] == len(v["nodes_index"]) and len(all_a["nodes"]) == all_a["count"]
    for n in all_a["nodes"]:
        _js("nf-assembly-view-actions", {"schema": "nf-assembly-view-actions/1", "view_id": all_a["view_id"], "view_digest": all_a["view_digest"], "order_id": OID, "node_id": n["node_id"], "node_digest": n["node_digest"], "actions": n["actions"], "count": len(n["actions"])})
    after = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    assert before == after  # all reads zero-write root
    # CLI read zero-write + JSON envelope
    env = run_cli("--json", "assembly-view", "show", "--root", str(root), "--order", OID).envelope()
    assert env["ok"] is True and env["result"]["view_digest"] == v["view_digest"]
    env = run_cli("--json", "assembly-view", "select", "--root", str(root), "--order", OID, "--node", "input:SLT-01").envelope()
    assert env["ok"] is True and env["result"]["view_digest"] == v["view_digest"]
    env = run_cli("--json", "assembly-view", "actions", "--root", str(root), "--order", OID, "--node", "input:SLT-01").envelope()
    assert env["ok"] is True and len(env["result"]["actions"]) == 5


# 7 submit-task real V6-58 task + link back + gates/permission matrix
def test_q07_submit_task_real_task_center_and_link_back(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    nid = "artifact:runs/po_wsb-0001/r1-01/result.md"
    nd = _node(v, nid)["digest"]
    req = {"root": str(root), "order_id": OID, "node_id": nid, "confirm": True, "reason": "v6-62 e2e submit", "at": t59.AT, "by": "tester"}
    before = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    env = core.call("assembly-view-submit-task", {**req, "confirm": False})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-020"
    env = core.call("assembly-view-submit-task", {**req, "reason": "  "})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-021"
    env = core.call("assembly-view-submit-task", {**req, "expected_view_digest": "0" * 64})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-010"
    env = core.call("assembly-view-submit-task", {**req, "node_id": "artifact:nope"})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-004"
    after_reject = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert before == after_reject  # refused writes zero-write root
    res = _ok("assembly-view-submit-task", {**req, "expected_view_digest": v["view_digest"], "expected_node_digest": nd})
    _js("nf-assembly-view-operation", res)
    assert res["action"] == "submit-task" and res["already"] is False and res["task_id"].startswith("tc_")
    assert res["view_digest"] == v["view_digest"] and res["node_digest"] == nd
    tid = res["task_id"]
    link_rel = f"assembly-view/links/{tid}.json"
    assert res["link_path"] == link_rel and (root / link_rel).is_file()
    link = json.loads((root / link_rel).read_text(encoding="utf-8"))
    assert link["task_id"] == tid and link["node_id"] == nid and link["view_digest"] == v["view_digest"] and link["node_digest"] == nd and link["task_digest"] == res["task_digest"]
    # real V6-58 store readable via unchanged task-center-show/list; task content carries node context
    task = _ok("task-center-show", {"root": str(root), "id": tid})
    assert task["kind"] == "export" and task["title"].startswith("装配视图任务") and task["submitted_via"] == "cli"
    assert nd in task["request"]["content"]
    lst = _ok("task-center-list", {"root": str(root), "kind": "export"})
    assert any(t["id"] == tid for t in lst["tasks"])
    # new view carries real link back on the node
    v2 = _show(root)
    assert v2["view_digest"] != v["view_digest"]
    back = [l for l in _node(v2, nid)["links"] if l.get("rel") == "task"]
    assert back and back[0]["to"] == tid and back[0]["path"] == link_rel and back[0]["link_id"] == link["id"]
    assert _node(v2, nid)["digest"] == nd
    # idempotent replay of submit via task-center idempotency key
    r2 = _ok("assembly-view-submit-task", {**req, "idempotency_key": "v662-idem-1"})
    r3 = _ok("assembly-view-submit-task", {**req, "idempotency_key": "v662-idem-1"})
    assert r2["task_id"] == r3["task_id"] and r3["already"] is True
    # CLI write missing --confirm refused exit 3 zero-write: no new task ids
    env = run_cli("--json", "assembly-view", "submit-task", "--root", str(root), "--order", OID, "--node", nid, "--reason", "x").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-020" and env["exit"] == 3
    assert {t["id"] for t in _ok("task-center-list", {"root": str(root)})["tasks"]} == {tid, r2["task_id"]}


# 8 execute respects V6-56 human gate (blocked -> reasons), then named human confirm allows
def test_q08_execute_human_gate_blocked_then_allowed(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    nid = "artifact:runs/po_wsb-0001/r1-01/result.md"
    n = _node(v, nid)
    a = _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})
    ex = {x["action"]: x for x in a["actions"]}["execute"]
    assert ex["available"] is False and ex["why"].startswith("human_gate_blocked:action=export") and "no_matching_human_confirmation" in ex["why"]
    assert not (root / "human-gate-actions").exists()
    req = {"root": str(root), "order_id": OID, "node_id": nid, "confirm": True, "reason": "v6-62 e2e execute", "at": t59.AT, "by": "tester"}
    env = core.call("assembly-view-execute", req)
    assert env["ok"] is False and env["error"]["code"] == "NF-HC-030" and env["exit"] == 3 and "export" in env["error"]["message"]
    assert not (root / "human-gate-actions").exists()
    env = core.call("assembly-view-execute", {**req, "confirm": False})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-020"
    env = core.call("assembly-view-execute", {**req, "node_id": "input:SLT-01"})
    assert env["ok"] is False and env["error"]["code"] == "NF-AV-023"
    # named human confirmation on exact subject (kind/id/digest/path) via unchanged V6-56 confirm
    conf = _ok("human-confirm", {"root": str(root), "subject": {"kind": "artifact", "id": nid, "digest": n["digest"], "path": n["path"]}, "principal": ALICE, "confirm": True, "reason": "human reviewed artifact", "at": t59.AT})
    assert any((root / "human-confirmations").glob("hc_*.json"))
    a2 = _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})
    ex2 = {x["action"]: x for x in a2["actions"]}["execute"]
    assert ex2["available"] is True and ex2["why"].startswith("human_gate_allowed:action=export")
    out = _ok("assembly-view-execute", req)
    _js("nf-assembly-view-operation", out)
    assert out["action"] == "execute" and out["gate_action"] == "export" and out["record_id"].startswith("hga_")
    rec = json.loads((root / "human-gate-actions" / f"{out['record_id']}.json").read_text(encoding="utf-8"))
    assert rec["action"] == "export" and rec["reason"] == req["reason"] and rec["subjects"][0]["id"] == nid
    # another subject digest is not confirmed (digest-bound confirmation)
    old = _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": "input:SLT-01"})
    assert {x["action"]: x for x in old["actions"]}["execute"]["available"] is False


# 9 rollback descriptor: points to real V6-47 undo eligibility, stale -> disabled
def test_q09_rollback_descriptor_v6_47_undo(tmp_path):
    root = _root(tmp_path)
    v = _show(root)
    nid = "artifact:runs/po_wsb-0001/r1-01/result.md"
    n = _node(v, nid)
    rb = {x["action"]: x for x in _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})["actions"]}["rollback"]
    assert rb["available"] is False and rb["why"] == "no_v6_47_applied_action_for_node_no_snapshot"
    assert rb["input_template"]["op"] == "action-undo"
    # synthetic journal entry matching node path (descriptor only; actual action-undo re-validates journal digest)
    jdir = root / "agent-sessions" / "sess-e2e"
    jdir.mkdir(parents=True)
    (jdir / "journal.json").write_text(json.dumps({"entries": [
        {"seq": 1, "event": "apply", "action_id": "act_e2e01", "payload": {"target_path": n["path"], "after_digest": n["digest"]}},
    ]}), encoding="utf-8")
    rb2 = {x["action"]: x for x in _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})["actions"]}["rollback"]
    assert rb2["available"] is True and rb2["why"] == "v6_47_undo_eligible_live_matches_after_digest"
    assert rb2["input_template"]["op"] == "action-undo" and rb2["input_template"]["action_id"] == "act_e2e01" and rb2["input_template"]["session_id"] == "sess-e2e"
    p = root / n["path"]
    p.write_bytes(p.read_bytes() + b"\nchanged after undo snapshot\n")
    rb3 = {x["action"]: x for x in _ok("assembly-view-actions", {"root": str(root), "order_id": OID, "node_id": nid})["actions"]}["rollback"]
    assert rb3["available"] is False and "target_digest_changed_stale" in rb3["why"] and rb3["input_template"]["action_id"] == "act_e2e01"


# 10 delivery available when real acceptance store has record for order
def test_q10_real_delivery_acceptance_flows_to_chain(tmp_path):
    root = _root(tmp_path)
    accdir = root / "delivery-acceptances"; accdir.mkdir(exist_ok=True)
    acc = {"schema": "nf-diff-accept/1", "id": "ac_0123456789abcdef", "order_id": OID, "side": "to", "accepted_by": "user", "at": t59.AT, "reason": "e2e accept", "report_id": "ad_demo"}
    (accdir / "ac_0123456789abcdef.json").write_text(json.dumps(acc, ensure_ascii=False), encoding="utf-8")
    v = _show(root)
    ds = v["stages"][4]["nodes"]
    assert ds[0]["id"] == "delivery:ac_0123456789abcdef" and ds[0]["state"] == "available"
    assert ds[0]["path"] == "delivery-acceptances/ac_0123456789abcdef.json" and ds[0]["digest"] == _digest(root, ds[0]["path"])
    assert "delivery:not_available" not in v["nodes_index"]
    assert any(l.get("rel") == "delivered_as" and l["to"] == ds[0]["id"] for a in v["stages"][3]["nodes"] for l in a["links"])
    s = _sel(root, ds[0]["id"])
    assert s["node_digest"] == ds[0]["digest"] and s["preview"]["content"]
    # unrelated acceptance for another order is NOT included
    (accdir / "ac_fedcba9876543210.json").write_text(json.dumps({**acc, "id": "ac_fedcba9876543210", "order_id": "po_other-0002"}), encoding="utf-8")
    v2 = _show(root)
    assert [n["id"] for n in v2["stages"][4]["nodes"]] == ["delivery:ac_0123456789abcdef"]


# 11 large node bounded preview/perf
def test_q11_perf_large_node_bounded(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    t0 = time.perf_counter()
    v = _show(root)
    t_show = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_62_e2e.t_show.max", budget_ms=3000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    big = "line-%06d " + "x" * 60 + "\n"
    p = root / _node(v, "artifact:runs/po_wsb-0001/r1-01/result.md")["path"]
    p.write_text("".join(big % i for i in range(4000)), encoding="utf-8")  # ~1.2MB
    t0 = time.perf_counter()
    s = _sel(root, "artifact:runs/po_wsb-0001/r1-01/result.md", against="input:SLT-01")
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_62_e2e.elapsed.max", budget_ms=4000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert s["preview"]["truncated"] is True and len(s["preview"]["content"]) <= 2000 and s["preview"]["chars"] <= 2000
    assert s["diff"]["available"] is True and s["diff"]["truncated"] in (True, False)
    assert len(s["diff"]["lines"]) <= 800 + 400
    assert s["node_digest"] == hashlib.sha256(p.read_bytes()).hexdigest()
    perf_gate.enforce(perf_results)


# 12 generators --check + plan §10 + regression anchors
def test_q12_generators_check_plan_and_regression_anchors():
    env_py = {**__import__("os").environ, "PYTHONUTF8": "1"}
    for script, arg in [("nf_tools.py", "--check"), ("nf_capabilities.py", "--check"), ("nf_surface_matrix.py", "--check"), ("agent_tools.py", "--check")]:
        r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "scripts" / script), arg], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env_py, timeout=120)
        assert r.returncode == 0, (script, r.stdout[-1000:], r.stderr[-1000:])
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-62_ASSEMBLY_VIEW_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "## 10." in plan or "§10" in plan
    for f in ["app/core/src/assembly_view.rs", "app/cli/nf_app/commands/assembly_view_cmd.py", "app/tests/test_v6_62_e2e.py", "app/windows/src/NFStudio.App/Pages/AssemblyViewPage.xaml.cs"]:
        assert (REPO / f).is_file(), f
    for t in ["test_v6_43_e2e.py", "test_v6_47_e2e.py", "test_v6_56_e2e.py", "test_v6_58_e2e.py", "test_v6_59_e2e.py"]:
        assert (REPO / "app" / "tests" / t).is_file(), t
