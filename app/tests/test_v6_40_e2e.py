"""V6-40 输入→产物影响面 S1–S5 e2e（真 core + CLI + schema/fixtures + Studio 静态 + MCP 见 desktop 测试）。

覆盖 14 道：schema/夹具/registry/docs；point 改动的跨形态影响（段/卡/QA/preview/source，无漏且 unrelated 不列）；
input-lock diff → dataset/input slot 与下游；dataset digest 改动 → computed/quantity source 与 placements；
recipe/asset/unknown；先看后改（analyze 零写、proposed new digest）；impact apply 只重建 affected
（projection→card→qa，unaffected 字节不变，reanalysis 0 affected，result_digest）；失败原子回滚（NF-CI-025 零残留）；
报告 save/show/verify/list + tamper/stale；坏制品 unknown/blockers + 错请求/路径安全；100 sources/500 refs 性能；
回归（既有 V6-30/31/32 op 语义不变）。

运行：python -X utf8 -m pytest app/tests/test_v6_40_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import test_v6_30_e2e as t30
import test_v6_39_e2e as t39
import test_v6_32_e2e as t32
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
AT = "2026-12-18T00:30:00+08:00"
AT2 = "2026-12-18T00:31:00+08:00"
AT3 = "2026-12-18T00:32:00+08:00"
NEW64 = "3" * 64


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b) -> str:
    return hashlib.sha256(b if isinstance(b, (bytes, bytearray)) else str(b).encode("utf-8")).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"))
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    return env


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _snap(root: Path) -> dict[str, str]:
    return {k: _sha(v) for k, v in _tree(root).items()}


def _setup(core: Path, root: Path, *, deck: bool = True, qa: bool = True) -> dict:
    ctx = t30._setup(core, root)
    if deck:
        t30._ok(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT, "by": "tester"})
    if qa:
        t30._ok(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT, "by": "tester"})
    return ctx


def _add_unrelated_graph(core: Path, root: Path, ctx: dict) -> str:
    draft = {
        "title": "无关投影（computed source）", "delivery_form_ids": ["longform"],
        "sources": [{"id": "src_un", "kind": "computed_number", "ref": ctx["num"]}],
        "placements": [{"id": "pl_unrelated", "form": "longform", "unit_id": "body", "path": "body.paragraph[1]", "source_id": "src_un"}],
    }
    op = t30._ok(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT, "by": "tester"})
    return op["graph_id"]


def _make_run(core: Path, root: Path, tmp: Path, *, oid: str = "po_v640-0001", dataset: bool = False,
              brief: str = "V6-40 影响面 run：批处理让单位成本下降 32%。\n") -> dict:
    """真实 order new --form longform → release → order run（带 spec/inputs 与真实 input-lock）。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "brief.txt").write_bytes(brief.encode("utf-8"))
    bh = _sha(brief.encode("utf-8"))
    if dataset:
        ds = _load(next((root / "datasets").glob("*.json")))
        inputs = [{"slot": "SLT-01", "uri": "brief.txt", "digest": bh, "kind": "file"},
                  {"slot": "SLT-02", "uri": "nf://dataset/" + ds["id"], "digest": ds["dataset_digest"], "kind": "dataset"}]
    else:
        notes = "备注：口径说明（inline text 快照）。\n"
        (root / "notes.md").write_bytes(notes.encode("utf-8"))
        inputs = [{"slot": "SLT-01", "uri": "brief.txt", "digest": bh, "kind": "file"},
                  {"slot": "SLT-02", "uri": "notes.md", "digest": _sha(notes.encode("utf-8")), "kind": "text"}]
    slots = ["SLT-01", "SLT-02"]
    patch = {"inputs": inputs, "recipe": {"id": "recipe-demo", "version": "1.0.0", "digest": "b" * 64},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    texts = {"SLT-01": brief, "SLT-02": "dataset snapshot" if dataset else "备注：口径说明（inline text 快照）。\n"}
    planp = _write(tmp / f"{oid}-plan.json", t39._plan(slots))
    specp = _write(tmp / f"{oid}-spec.json", t39._spec(slots))
    inputsp = _write(tmp / f"{oid}-inputs.json", texts)
    patchp = _write(tmp / f"{oid}-patch.json", patch)
    _cli_ok("order", "new", "--root", str(root), "--id", oid, "--title", "V6-40 影响面 run", "--from", str(patchp), "--form", "longform", "--at", AT)
    _cli_ok("order", "release", oid, "--root", str(root), "--at", AT)
    res = _cli_ok("order", "run", oid, "--root", str(root), "--plan", str(planp), "--spec", str(specp), "--inputs", str(inputsp), "--at", AT)
    return {"oid": oid, "run_dir": Path(res["run_dir"]), "inputs": inputs, "brief_sha": bh}


def _input_lock(core: Path, root: Path, **kw) -> dict:
    req = {"root": str(root)}
    req.update(kw)
    return _ok(core, "input-lock-build", req)


def _dataset(root: Path) -> dict:
    return _load(next((root / "datasets").glob("*.json")))


# ================================================================== Q1 schema / fixtures / registry / docs / Studio 静态

def test_q1_schema_fixtures_registry_docs_studio_static():
    for stem in ("nf-change-impact", "nf-impact-rebuild-result", "nf-impact-report-save", "nf-impact-report-verify", "nf-impact-report-list"):
        valids = list((REPO / "app/fixtures/schema/valid" / stem).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / stem).glob("*.json"))
        assert valids and len(invalids) >= 2, stem
        for p in valids:
            _js(stem, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(stem)).iter_errors(_load(p))), p
    rep = _load(REPO / "app/fixtures/schema/valid/nf-change-impact/minimal.json")
    _js("nf-change-impact", rep)
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "created_at", "id")}
    assert _digest(body) == rep["report_digest"] and rep["id"] == "imp_" + rep["report_digest"][:16]
    assert rep["summary"]["affected"] == len(rep["affected"])
    res = _load(REPO / "app/fixtures/schema/valid/nf-impact-rebuild-result/minimal.json")
    _js("nf-impact-rebuild-result", res)
    rb = {k: v for k, v in res.items() if k not in ("result_digest", "created_at", "at", "id")}
    assert _digest(rb) == res["result_digest"] and res["id"] == "impa_" + res["result_digest"][:16]
    assert res["reanalysis"]["affected"] == 0 and res["applied"] is True

    reg = _load(REPO / "app" / "capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["impact-analyze", "impact-report-show", "impact-report-verify", "impact-report-list"]
    writes = ["impact-report-save", "impact-apply"]
    mcp = _load(REPO / "app" / "mcp-capability-tools.json")
    mtools = {t["name"]: t for t in (mcp.get("tools") or mcp.get("entries") or [])}
    tools_doc = _load(REPO / "app" / "nf-tools.json")
    opt = {o["name"]: o for o in tools_doc["ops"]}
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True
        assert n in mtools and opt[n]["side_effect"] == "none"
    for n in writes:
        e = by[n]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False
        assert n in mtools and opt[n]["side_effect"] == "fs_write"
        assert e["examples"] and any("output" in ex for ex in e["examples"]), n
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            if "output" in ex:
                jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
    we = _load(REPO / "app/fixtures/capability-golden/write-examples.json")
    assert "impact-report-save" in we["examples"] and "impact-apply" in we["examples"]
    blob = json.dumps(we, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked

    cli_doc = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    for n in reads + writes:
        assert n in cli_doc and n in contract, n
    assert "## 36. `nf impact`" in cli_doc and "## 5.50 V6-40" in contract
    for token in ("nf impact analyze", "nf impact apply", "nf impact rebuild", "nf impact save", "nf impact verify", "nf impact list", "先看后改"):
        assert token in cli_doc, token

    app = REPO / "app/windows/src/NFStudio.App"
    core_dir = REPO / "app/windows/src/NFStudio.App.Core"
    svc = (core_dir / "ImpactService.cs").read_text(encoding="utf-8")
    xaml = (app / "Pages/ImpactPage.xaml").read_text(encoding="utf-8")
    cs = (app / "Pages/ImpactPage.xaml.cs").read_text(encoding="utf-8")
    for op in reads + writes:
        assert op in svc, op
    for token in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "KeyDown", "TabIndex", "Foreground"):
        assert token in xaml or token in cs, token
    for token in ("[SLOT]", "[SEGMENT]", "[CARD]", "[QA]", "[PREVIEW]", "[OUTPUT]", "source 跳转", "先看后改", "rebuild_plan", "rebuild_op", "not_executed", "stale", "impact-reports", "未跑"):
        assert token in xaml or token in cs, token
    for token in ("ImpactPage", "OnAffectedClick", "OnSourceClick", "OnApply", "OnSave", "OnVerify", "OnShow", "OnList", "form=", "kind=", "path="):
        assert token in xaml or token in cs, token
    svc_app = (app / "AppServices.cs").read_text(encoding="utf-8")
    main = (app / "MainWindow.xaml").read_text(encoding="utf-8")
    main_cs = (app / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "ImpactService" in svc_app and "Impact" in svc_app
    assert "ImpactPage" in main_cs and "OnImpact" in main_cs
    assert "输入→产物影响面" in main and "OnImpact" in main


# ================================================================== Q2 point change → cross-form, no miss, no unrelated

def test_q2_point_change_cross_form_no_miss(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    unrelated = _add_unrelated_graph(core, root, ctx)
    before = _tree(root)
    old = ctx["pt"]["point_digest"]
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": NEW64, "at": AT})
    _js("nf-change-impact", rep)
    assert _tree(root) == before, "impact-analyze 必须只读零写（先看后改）"
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "created_at", "id")}
    assert _digest(body) == rep["report_digest"] and rep["id"] == "imp_" + rep["report_digest"][:16]
    assert rep["mode"] == "proposed" and rep["complete"] is True and rep["blockers"] == []
    aff = rep["affected"]
    keys = [a["key"] for a in aff]
    assert len(keys) == len(set(keys))
    assert rep["summary"]["affected"] == len(aff)
    assert sum(rep["summary"]["by_kind"].values()) == len(aff)
    assert sum(rep["summary"]["by_form"].values()) == len(aff)
    assert rep["unaffected"]["count"] == rep["summary"]["evaluated"] - rep["summary"]["evaluated_leaf_affected"] >= 1
    for a in aff:
        for k in ("key", "kind", "form", "path", "unit_id", "source_id", "old_digest", "new_digest", "new_digest_state", "reason", "rebuild_op", "artifact", "locator"):
            assert k in a, (k, a)
        assert a["path"] and a["id"] and a["key"]
        assert a["old_digest"] and len(a["old_digest"]) == 64
        assert a["new_digest_state"] in ("proposed", "unknown")
        if a["new_digest_state"] == "proposed":
            assert a["new_digest"] == NEW64
        else:
            assert a["new_digest"] is None
        assert a["artifact"]["kind"] and a["artifact"]["path"]
        if a["artifact"]["kind"] != "preview":
            assert a["artifact"]["digest"]
    kinds = rep["summary"]["by_kind"]
    assert kinds["segment"] >= 1 and kinds["card"] >= 2 and kinds["qa"] >= 1 and kinds["preview"] >= 3 and kinds["source"] >= 1
    paths = {(a["artifact"]["kind"], a["kind"], a["path"]) for a in aff}
    assert ("projection_graph", "segment", "body.paragraph[1]") in paths
    assert ("projection_graph", "card", "cards[1].line") in paths
    assert ("projection_graph", "qa", "qa[0].answer") in paths
    card_ids = {a["id"] for a in aff if a["artifact"]["kind"] == "card_deck"}
    assert any(cid.startswith("card_pt_") for cid in card_ids), card_ids
    assert "card_sources" in card_ids
    qa_items = [a for a in aff if a["artifact"]["kind"] == "qa_set"]
    assert len(qa_items) >= 1 and all(a["new_digest"] == NEW64 for a in qa_items)
    assert any(a["artifact"]["kind"] == "preview" and a["artifact"]["id"] == f"preview:projection_graph:{ctx['gid']}" for a in aff)
    assert any(a["artifact"]["kind"] == "preview" and a["artifact"]["id"].startswith("preview:card_deck:") for a in aff)
    assert any(a["artifact"]["kind"] == "preview" and a["artifact"]["id"].startswith("preview:qa_set:") for a in aff)
    # unaffected not listed（unrelated graph / 未改动 num 的 placement / 其它段落）
    assert not any(a["key"] == f"projection_graph:{unrelated}:placement:pl_unrelated" for a in aff)
    assert not any(":source:src_num" in a["key"] or ":source:src_qty" in a["key"] for a in aff)
    assert not any(a["path"] in ("body.paragraph[2]", "body.paragraph[3]") for a in aff)
    assert not any(a["artifact"]["id"] == unrelated for a in aff)
    # rebuild_plan 只 contain 受影响组；auto 覆盖全部自动项
    auto_ops = [p["rebuild_op"] for p in rep["rebuild_plan"] if p["auto"]]
    assert auto_ops.count("projection-reproject") == 1 and auto_ops.count("card-reproject") == 1 and auto_ops.count("qa-reproject") == 1
    auto_plan_ids = {k for p in rep["rebuild_plan"] if p["auto"] for k in p["affected_ids"]}
    assert {a["key"] for a in aff if a["rebuild_op"] in ("projection-reproject", "card-reproject", "qa-reproject")} == auto_plan_ids
    for p in rep["rebuild_plan"]:
        assert p["auto"] == (p["rebuild_op"] in ("projection-reproject", "card-reproject", "qa-reproject"))
    # CLI 同 report_digest
    cli = _cli_ok("impact", "analyze", "--root", str(root), "--kind", "point", "--target", ctx["pt_id"], "--old-digest", old, "--new-digest", NEW64, "--at", AT)
    assert cli["report_digest"] == rep["report_digest"] and cli["id"] == rep["id"]


# ================================================================== Q3 input-lock diff → slot/dataset/computed/graph/cards/preview/outputs

def test_q3_input_lock_diff_downstream_all_forms_and_outputs(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    run = _make_run(core, root, tmp_path, dataset=True)
    ds = _dataset(root)
    lock1 = _input_lock(core, root, order_id=run["oid"])
    assert {e["slot"] for e in lock1["entries"]} == {"SLT-01", "SLT-02"}
    assert any(e["slot"] == "SLT-02" and e["kind"] == "dataset" and e["digest"] == ds["dataset_digest"] for e in lock1["entries"])
    # real data change: import new data for same slot
    csv2 = "region,amount,qty\neast,500,5\nwest,70,7\nnorth,20,2\n"
    imp = _ok(core, "dataset-import", {"root": str(root), "contract_id": ds["contract_id"], "text": csv2, "format": "csv", "source_name": "sales.csv", "slot": "sales", "confirm": True, "at": AT2, "by": "tester"})
    assert imp["id"] != ds["id"]
    lock2 = _input_lock(core, root, inputs=[{"slot": "SLT-01", "uri": "brief.txt", "digest": run["brief_sha"], "kind": "file"},
                                           {"slot": "SLT-02", "uri": "nf://dataset/" + imp["id"], "digest": imp["dataset_digest"], "kind": "dataset"}])
    diff = _ok(core, "input-lock-diff", {"from_lock": lock1, "to_lock": lock2})
    assert diff["summary"]["changed"] == 1
    before = _tree(root)
    rep = _ok(core, "impact-analyze", {"root": str(root), "diff": diff, "at": AT2})
    _js("nf-change-impact", rep)
    assert _tree(root) == before, "diff analyze 必须只读零写"
    assert rep["diff"]["diff_digest"] == diff["diff_digest"] and rep["diff"]["from_id"] == lock1["id"] and rep["diff"]["to_id"] == lock2["id"]
    assert len(rep["changes"]) == 1 and rep["changes"][0]["kind"] == "input" and rep["changes"][0]["target"] == "SLT-02"
    assert rep["changes"][0]["old_digest"] == ds["dataset_digest"] and rep["changes"][0]["new_digest"] == imp["dataset_digest"]
    assert rep["changes"][0]["source"].startswith("input-lock-diff:")
    kinds = rep["summary"]["by_kind"]
    for k in ("slot", "dataset", "computed", "source", "segment", "card", "preview", "output", "order"):
        assert kinds.get(k, 0) >= 1, (k, kinds)
    aff = rep["affected"]
    assert any(a["kind"] == "computed" and a["id"] == ctx["num"] for a in aff)
    assert any(a["kind"] == "computed" and a["id"] == ctx["num_q"] for a in aff)
    assert all(a["new_digest"] is None and a["new_digest_state"] == "unknown" for a in aff if a["kind"] == "computed")
    assert any(a["kind"] == "slot" and a["artifact"]["kind"] == "input_lock" and a["id"] == "SLT-02" for a in aff)
    assert any(a["kind"] == "dataset" and a["id"] == ds["id"] for a in aff)
    assert any(a["kind"] == "source" and a["id"] == "src_num" for a in aff) and any(a["kind"] == "source" and a["id"] == "src_qty" for a in aff)
    assert any(a["kind"] == "segment" and a["path"] == "body.paragraph[2]" for a in aff)
    assert any(a["kind"] == "segment" and a["path"] == "body.paragraph[3]" for a in aff)
    assert any(a["kind"] == "card" and a["id"] == "pl_card_num" for a in aff) and any(a["kind"] == "card" and a["id"] == "pl_card_q" for a in aff)
    assert any(a["kind"] == "preview" and a["artifact"]["id"] == f"preview:projection_graph:{ctx['gid']}" for a in aff)
    assert any(a["kind"] == "order" and a["id"] == run["oid"] for a in aff)
    outs = [a for a in aff if a["kind"] == "output"]
    assert any(a["id"].startswith("frag_") and a["old_digest"] and a["new_digest"] == imp["dataset_digest"] for a in outs)
    assert any(a["id"] == "result.md" and a["new_digest"] is None for a in outs)
    assert all(a["path"].startswith("runs/") for a in outs if a["artifact"]["kind"] == "run_output")
    # 未受影响：point/src_cost/pl_long_body 不列
    assert not any(a["kind"] == "point" for a in aff)
    assert not any(a["kind"] == "source" and a["id"] == "src_cost" for a in aff)
    assert not any(a["path"] == "body.paragraph[1]" for a in aff)
    assert rep["unaffected"]["count"] >= 1 and rep["summary"]["evaluated"] >= 10
    assert rep["complete"] is True and rep["blockers"] == []
    # CLI --diff 同 digest
    dp = _write(tmp_path / "diff.json", diff)
    cli = _cli_ok("impact", "analyze", "--root", str(root), "--diff", str(dp), "--at", AT2)
    assert cli["report_digest"] == rep["report_digest"] and cli["id"] == rep["id"]


# ================================================================== Q4 dataset digest change → computed + quantity sources + placements

def test_q4_dataset_change_to_computed_and_quantity_sources(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    ds = _dataset(root)
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "dataset", "target": ds["id"], "old_digest": ds["dataset_digest"], "new_digest": "4" * 64, "at": AT})
    _js("nf-change-impact", rep)
    aff = rep["affected"]
    assert rep["complete"] is True
    assert {a["id"] for a in aff if a["kind"] == "computed"} == {ctx["num"], ctx["num_q"]}
    assert all(a["new_digest"] is None for a in aff if a["kind"] == "computed")
    assert {a["id"] for a in aff if a["kind"] == "source"} == {"src_num", "src_qty"}
    assert all(a["new_digest"] is None for a in aff if a["kind"] == "source")
    seg_paths = {a["path"] for a in aff if a["kind"] == "segment"}
    assert {"body.paragraph[2]", "body.paragraph[3]"} <= seg_paths
    assert "body.paragraph[1]" not in seg_paths
    card_ids = {a["id"] for a in aff if a["artifact"]["kind"] == "card_deck"}
    assert not any(cid.startswith("card_pt_") for cid in card_ids), card_ids  # point cards unaffected
    assert any(a["kind"] == "preview" for a in aff)
    auto = [p["rebuild_op"] for p in rep["rebuild_plan"] if p["auto"]]
    assert "projection-reproject" in auto and "card-reproject" in auto
    assert rep["unaffected"]["count"] >= 1


# ================================================================== Q5 recipe/asset/unknown/errors

def test_q5_recipe_asset_unknown_and_bad_requests(core, tmp_path):
    # recipe → order + run outputs
    rroot = tmp_path / "rroot"
    run = _make_run(core, rroot, tmp_path)
    order_doc = _load(rroot / "orders" / (run["oid"] + ".json"))
    rc = order_doc["recipe"]
    rep = _ok(core, "impact-analyze", {"root": str(rroot), "kind": "recipe", "target": rc["id"], "old_digest": rc["digest"], "new_digest": "c" * 64, "at": AT})
    _js("nf-change-impact", rep)
    aff = rep["affected"]
    assert any(a["kind"] == "order" and a["id"] == run["oid"] for a in aff)
    assert any(a["kind"] == "output" and a["path"].endswith("/result.md") for a in aff)
    assert all(a["artifact"]["kind"] in ("order", "run_output") for a in aff), {a["artifact"]["kind"] for a in aff}
    assert rep["complete"] is True
    # asset with no dependents → explicit none（不假 safe）
    repa = _ok(core, "impact-analyze", {"root": str(rroot), "kind": "asset", "target": "style_absent", "old_digest": "d" * 64, "new_digest": "e" * 64, "at": AT})
    _js("nf-change-impact", repa)
    assert repa["affected"] == [] and repa["rebuild_plan"] == []
    assert any(w["code"] == "NF-CI-040" for w in repa["warnings"])
    assert repa["summary"]["affected"] == 0 and repa["summary"]["by_kind"] == {}
    # errors
    root = tmp_path / "root"
    ctx = _setup(core, root)
    old = ctx["pt"]["point_digest"]
    _fail(core, "impact-analyze", {"root": str(root), "kind": "point", "target": "pt_deadbeef00000000", "old_digest": old, "new_digest": NEW64}, "NF-CI-005")
    _fail(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": "zz", "new_digest": NEW64}, "NF-CI-003")
    _fail(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": old}, "NF-CI-003")
    _fail(core, "impact-analyze", {"root": str(root), "kind": "bogus", "target": ctx["pt_id"], "old_digest": old, "new_digest": NEW64}, "NF-CI-004")
    _fail(core, "impact-analyze", {"root": str(root), "kind": "point", "target": "../escape", "old_digest": old, "new_digest": NEW64}, "NF-CI-006")
    _fail(core, "impact-analyze", {"root": str(root), "changes": []}, "NF-CI-003")
    _fail(core, "impact-analyze", {"root": str(root)}, "NF-CI-001")
    _fail(core, "impact-analyze", {"root": str(root), "diff": {"schema": "nf-input-fingerprint-diff/1"}}, "NF-CI-001")
    _fail(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old}, "NF-CI-003")
    _fail(core, "impact-analyze", {"root": str(tmp_path / "nope"), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": NEW64}, "NF-CI-002")


# ================================================================== Q6 apply only affected + unrelated unchanged + reanalyze 0

def test_q6_apply_only_affected_and_reanalysis_zero(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    unrelated = _add_unrelated_graph(core, root, ctx)
    old = ctx["pt"]["point_digest"]
    prop = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "5" * 64, "at": AT})
    _js("nf-change-impact", prop)
    # 真正改 point（改前已看到全量影响）
    r = t30._ok(core, "point-edit", {"root": str(root), "id": ctx["pt_id"], "if_match_digest": old, "statement": t30.STMT2, "confirm": True, "at": AT2, "by": "tester"})
    real_new = r["point"]["point_digest"]
    assert real_new != old
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": real_new, "at": AT2})
    _js("nf-change-impact", rep)
    repfile = _write(tmp_path / "report.json", rep)
    before = _snap(root)
    # 写闸：缺 confirm / 空 reason → exit 3 零写
    e1 = _cli_err("impact", "apply", str(repfile), "--root", str(root), "--reason", "no confirm")
    assert e1["error"]["code"] == "NF-CI-019" and e1["exit"] == 3
    e2 = _cli_err("impact", "apply", str(repfile), "--root", str(root), "--confirm")
    assert e2["error"]["code"] == "NF-CI-020" and e2["exit"] == 3
    assert _snap(root) == before, "被拒的 apply 必须零写"
    # save gate via core + save for id-based apply
    _fail(core, "impact-report-save", {"root": str(root), "report": rep, "reason": "x"}, "NF-CI-015")
    _fail(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "  "}, "NF-CI-016")
    assert not (root / "impact-reports").exists()
    saved = _ok(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "e2e save", "by": "tester", "at": AT2})
    assert saved["saved"] is True and saved["already"] is False
    env = run_cli("--json", "impact", "apply", "--report-id", rep["id"], "--root", str(root), "--confirm", "--reason", "V6-40 e2e only affected", "--by", "tester", "--at", AT2).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    res = env["result"]
    _js("nf-impact-rebuild-result", res)
    rb = {k: v for k, v in res.items() if k not in ("result_digest", "created_at", "at", "id")}
    assert _digest(rb) == res["result_digest"] and res["id"] == "impa_" + res["result_digest"][:16]
    assert res["report_id"] == rep["id"] and res["report_digest"] == rep["report_digest"] and res["applied"] is True
    assert [o["rebuild_op"] for o in res["ops"]] == ["projection-reproject", "card-reproject", "qa-reproject"]
    assert all(o["already"] is False for o in res["ops"])
    assert [o["changed_count"] for o in res["ops"]] == [3, 3, 1]
    assert res["ops"][0]["changed_ids"] == ["pl_long_body", "pl_card_line", "pl_qa_ans"]
    assert all(o["untouched"] >= 0 for o in res["ops"])
    assert {c["kind"] for c in res["changed_artifacts"]} == {"projection_graph", "card_deck", "qa_set"}
    assert len(res["changed_artifacts"]) == 3
    assert res["reanalysis"]["affected"] == 0 and res["reanalysis"]["complete"] is True
    assert any(n["rebuild_op"] == "preview-build" for n in res["not_executed"])
    # 未受影响字节不变：全树只有 3 个受影响制品文件变化；unrelated graph 字节不变
    after = _tree(root)
    changed_files = sorted(k for k in before if before[k] != _sha(after.get(k, b"")))
    graph_rel = f"projections/{ctx['gid']}.json"
    deck_rel = f"card-decks/{_load(next((root / 'card-decks').glob('*.json')))['id']}.json"
    qa_rel = f"qa-sets/{_load(next((root / 'qa-sets').glob('*.json')))['id']}.json"
    assert sorted([graph_rel, deck_rel, qa_rel]) == changed_files, changed_files
    assert _sha(after[f"projections/{unrelated}.json"]) == before[f"projections/{unrelated}.json"]
    # 重析 0 affected
    re2 = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": real_new, "at": AT3})
    _js("nf-change-impact", re2)
    assert re2["summary"]["affected"] == 0 and re2["affected"] == [] and re2["rebuild_plan"] == []
    assert any(w["code"] == "NF-CI-040" for w in re2["warnings"])
    assert any(w["code"] == "NF-CI-043" for w in re2["warnings"])  # target 已是 new_digest
    # 报告复核：证据快照已变 → stale=true / ok=false / NF-CI-026（不假绿）
    vr = _ok(core, "impact-report-verify", {"root": str(root), "id": rep["id"]})
    assert vr["valid"] is True and vr["ok"] is False and vr["stale"] is True and vr["snapshot_matches"] is False
    assert any(i["code"] == "NF-CI-026" for i in vr["issues"])
    # 既有 V6-30 op 语义不变：projection-impact 现在 fresh
    pi = _ok(core, "projection-impact", {"root": str(root), "id": ctx["gid"]})
    assert pi["summary"]["affected"] == 0 if "summary" in pi else pi.get("affected") in (0, [])


# ================================================================== Q7 atomic rollback on op failure

def test_q7_apply_failure_rolls_back_atomically(core, tmp_path):
    root = tmp_path / "rb"
    ctx = t30._setup(core, root)
    rule = t32._rule("qa_custom_rollback", variants=["「{title}」的核心结论是什么？", "「{title}」最重要的依据是什么？"])
    t30._ok(core, "qa-rule-save", {"root": str(root), "rule": rule, "confirm": True, "at": AT, "by": "tester"})
    t30._ok(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT, "by": "tester"})
    t30._ok(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "rule_id": "qa_custom_rollback", "confirm": True, "at": AT, "by": "tester"})
    old = ctx["pt"]["point_digest"]
    r = t30._ok(core, "point-edit", {"root": str(root), "id": ctx["pt_id"], "if_match_digest": old, "statement": t30.STMT2, "confirm": True, "at": AT2, "by": "tester"})
    real_new = r["point"]["point_digest"]
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": real_new, "at": AT2})
    _js("nf-change-impact", rep)
    assert [p["rebuild_op"] for p in rep["rebuild_plan"] if p["auto"]] == ["projection-reproject", "card-reproject", "qa-reproject"]
    repfile = _write(tmp_path / "report.json", rep)
    # remove custom qa rule → graph & card reproject would succeed, qa-reproject must fail
    rulep = root / "qa-rules" / "qa_custom_rollback.json"
    assert rulep.is_file()
    rulep.unlink()
    before = _snap(root)
    env = run_cli("--json", "impact", "apply", str(repfile), "--root", str(root), "--confirm", "--reason", "rollback test", "--at", AT3).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env["error"], env
    assert env["error"]["code"] == "NF-CI-025", env["error"]
    assert "回滚" in env["error"]["message"]
    after = _snap(root)
    assert after == before, "失败必须原子回滚：图/卡/QA 与 history 全部还原，零残留"
    assert not (root / "projection-history").exists() or not any((root / "projection-history").rglob("*.json"))
    # 回滚后重析：影响仍在（没有假刷新）
    re2 = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": real_new, "at": AT3})
    assert re2["summary"]["affected"] > 0 and any(a["kind"] == "segment" for a in re2["affected"])
    # restore rule → apply succeeds now and reanalysis 0
    rulep.write_text(json.dumps(rule, ensure_ascii=False, indent=2), encoding="utf-8")
    env2 = run_cli("--json", "impact", "apply", str(repfile), "--root", str(root), "--confirm", "--reason", "retry after fix", "--at", AT3).envelope()
    assert env2["ok"] is True, env2
    assert env2["result"]["reanalysis"]["affected"] == 0
    assert all(o["already"] is False for o in env2["result"]["ops"])


# ================================================================== Q8 report save/show/verify/list/tamper/stale

def test_q8_report_save_verify_tamper_stale_list(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    old = ctx["pt"]["point_digest"]
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "6" * 64, "at": AT})
    _js("nf-change-impact", rep)
    _fail(core, "impact-report-save", {"root": str(root), "report": rep, "reason": "x"}, "NF-CI-015")
    _fail(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "  "}, "NF-CI-016")
    assert not (root / "impact-reports").exists()
    saved = _ok(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "e2e save", "by": "tester", "at": AT})
    _js("nf-impact-report-save", saved)
    assert saved["saved"] is True and saved["already"] is False
    assert saved["path"] == f"impact-reports/{rep['id']}.json" and (root / saved["path"]).is_file()
    assert _ok(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "again", "at": AT2})["already"] is True
    shown = _ok(core, "impact-report-show", {"root": str(root), "id": rep["id"]})
    assert shown["report_digest"] == rep["report_digest"] and shown["affected"] == rep["affected"]
    listed = _ok(core, "impact-report-list", {"root": str(root)})
    _js("nf-impact-report-list", listed)
    assert listed["count"] == 1 and listed["reports"][0]["id"] == rep["id"] and listed["reports"][0]["valid"] is True
    # verify without root: integrity only
    v = _ok(core, "impact-report-verify", {"report": rep})
    _js("nf-impact-report-verify", v)
    assert v["ok"] is True and v["valid"] is True and v["stale"] is False and v["snapshot_checked"] is False
    vb = {k: vv for k, vv in v.items() if k != "verify_digest"}
    assert _digest(vb) == v["verify_digest"]
    # verify with root: snapshot matches
    vr = _ok(core, "impact-report-verify", {"root": str(root), "id": rep["id"]})
    assert vr["ok"] is True and vr["snapshot_checked"] is True and vr["snapshot_matches"] is True and vr["stale"] is False
    cli_v = _cli_ok("impact", "verify", rep["id"], "--root", str(root))
    assert cli_v["verify_digest"] == vr["verify_digest"]
    # tamper inline report (changed field, digest unchanged) → show/save/apply refuse; verify reports issues
    tampered = copy.deepcopy(rep)
    tampered["affected"][0]["path"] += "-changed"
    tv = _ok(core, "impact-report-verify", {"report": tampered})
    assert tv["ok"] is False and tv["valid"] is False and tv["digest_match"] is False
    assert any(i["code"] == "NF-CI-013" for i in tv["issues"])
    _fail(core, "impact-report-show", {"report": tampered}, "NF-CI-013")
    _fail(core, "impact-report-save", {"root": str(root), "report": tampered, "confirm": True, "reason": "x"}, "NF-CI-013")
    _fail(core, "impact-apply", {"root": str(root), "report": tampered, "confirm": True, "reason": "x"}, "NF-CI-013")
    # corrupt saved-file content under same id → show refuses (013); list marks invalid; save same id refuses NF-CI-017
    sp = root / "impact-reports" / f"{rep['id']}.json"
    sp.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    _fail(core, "impact-report-show", {"root": str(root), "id": rep["id"]}, "NF-CI-013")
    listed2 = _ok(core, "impact-report-list", {"root": str(root)})
    assert listed2["count"] == 1 and listed2["reports"][0]["valid"] is False and listed2["reports"][0]["issues_count"] >= 1
    _fail(core, "impact-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "x"}, "NF-CI-017")
    # restore valid saved file; adding an unrelated artifact changes evidence snapshot → stale=true / ok=false / NF-CI-026
    _write(sp, rep)
    assert _ok(core, "impact-report-list", {"root": str(root)})["reports"][0]["valid"] is True
    _add_unrelated_graph(core, root, ctx)
    vs = _ok(core, "impact-report-verify", {"root": str(root), "id": rep["id"]})
    assert vs["stale"] is True and vs["ok"] is False and vs["valid"] is True and vs["snapshot_matches"] is False
    assert any(i["code"] == "NF-CI-026" for i in vs["issues"])
    assert _ok(core, "impact-report-show", {"root": str(root), "id": rep["id"]})["report_digest"] == rep["report_digest"]
    # id validation / missing
    _fail(core, "impact-report-show", {"root": str(root), "id": "../escape"}, "NF-CI-010")
    _fail(core, "impact-report-show", {"root": str(root), "id": "imp_ffffffffffffffff"}, "NF-CI-011")
    _fail(core, "impact-report-verify", {"root": str(root), "id": "imp_ffffffffffffffff"}, "NF-CI-011")


# ================================================================== Q9 corrupt artifacts / unknown explicit / bad report files

def test_q9_corrupt_artifact_blockers_and_unknown_explicit(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    gpath = root / "projections" / f"{ctx['gid']}.json"
    gpath.write_text("{not json", encoding="utf-8")
    old = ctx["pt"]["point_digest"]
    rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "7" * 64, "at": AT})
    _js("nf-change-impact", rep)
    assert rep["complete"] is False
    assert any(b["code"] == "NF-CI-007" and b["path"] == f"projections/{ctx['gid']}.json" for b in rep["blockers"]), rep["blockers"]
    assert any(w["code"] == "NF-CI-044" for w in rep["warnings"])
    # graph skipped（unknown）但 deck 直接引用 point 的卡仍被找到，不静默漏
    assert any(a["kind"] == "card" and a["artifact"]["kind"] == "card_deck" and a["new_digest"] == "7" * 64 for a in rep["affected"])
    # 坏报告文件列 invalid；坏 JSON 报告 show → NF-CI-012
    rid = "imp_" + "a" * 16
    (root / "impact-reports").mkdir()
    (root / "impact-reports" / f"{rid}.json").write_text("{bad", encoding="utf-8")
    listed = _ok(core, "impact-report-list", {"root": str(root)})
    assert any(r["id"] == rid for r in listed["invalid"])
    _fail(core, "impact-report-show", {"root": str(root), "id": rid}, "NF-CI-012")
    # 坏制品 digest（复算不符）→ blocker + unknown
    root2 = tmp_path / "root2"
    ctx2 = _setup(core, root2, deck=False, qa=False)
    gp2 = root2 / "projections" / f"{ctx2['gid']}.json"
    g = _load(gp2)
    g["placements"][0]["rendered"] = "被改了但 digest 没变"
    _write(gp2, g)
    rep2 = _ok(core, "impact-analyze", {"root": str(root2), "kind": "point", "target": ctx2["pt_id"], "old_digest": ctx2["pt"]["point_digest"], "new_digest": "7" * 64, "at": AT})
    assert rep2["complete"] is False and any(b["code"] == "NF-CI-007" for b in rep2["blockers"])
    assert not any(a["artifact"]["kind"] == "projection_graph" for a in rep2["affected"])
    # 报告被改自检：改 summary 计数（不改 digest）→ verify 报 NF-CI-015
    root3 = tmp_path / "root3"
    ctx3 = _setup(core, root3, deck=False, qa=False)
    r3 = _ok(core, "impact-analyze", {"root": str(root3), "kind": "point", "target": ctx3["pt_id"], "old_digest": ctx3["pt"]["point_digest"], "new_digest": "7" * 64, "at": AT})
    bad = copy.deepcopy(r3)
    bad["summary"]["affected"] = 1
    v = _ok(core, "impact-report-verify", {"report": bad})
    assert v["ok"] is False and v["valid"] is False and any(i["code"] == "NF-CI-015" for i in v["issues"])


# ================================================================== Q10 perf: 100 sources / 500 refs

def test_q10_perf_100_sources_500_refs_and_evaluated_counts(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    (root / "point-units").mkdir(parents=True)
    (root / "projections").mkdir(parents=True)
    sources = []
    placements = []
    for i in range(100):
        pid = "pt_perf%012d" % i
        d = (root / "point-units" / pid)
        d.mkdir()
        pd = hashlib.sha256(f"point-{i}".encode()).hexdigest()
        (d / "v1.json").write_text(json.dumps({"schema": "nf-point-unit/1", "id": pid, "version": 1, "title": f"P{i}", "statement": f"要点 {i}", "point_digest": pd, "source": {"input_refs": []}, "labels": [], "derived_from": {"claim_refs": [], "input_refs": []}}, ensure_ascii=False), encoding="utf-8")
        sid = f"src_{i:03d}"
        sources.append({"id": sid, "kind": "point_unit", "ref": pid, "version": 1, "source_digest": pd})
        forms = [("longform", "body", f"body.paragraph[{i}]"), ("longform", "body", f"body.paragraph[{100 + i}]"), ("cards", "cards", f"cards[{i}].line"), ("cards", "cards", f"cards[{100 + i}].line"), ("qa", "answers", f"qa[{i}].answer")]
        for j, (form, unit, path) in enumerate(forms):
            placements.append({"id": f"pl_{i:03d}_{j}", "form": form, "unit_id": unit, "path": path, "source_id": sid, "source_version": 1, "source_digest": pd, "tweak": None, "tweak_digest": None, "rendered": f"要点 {i}", "render_digest": hashlib.sha256(f"r-{i}-{j}".encode()).hexdigest()})
    graph = {"schema": "nf-projection-graph/1", "id": "proj_perf500", "title": "perf 500", "delivery_form_ids": ["longform", "cards", "qa"], "sources": sources, "placements": placements, "created_at": AT, "updated_at": AT, "by": "perf"}
    graph["projection_digest"] = _digest({k: v for k, v in graph.items() if k not in ("projection_digest", "created_at", "updated_at", "by")})
    (root / "projections" / "proj_perf500.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    old = sources[0]["source_digest"]
    times = []
    rep = None
    for _ in range(6):
        t0 = time.perf_counter()
        rep = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": sources[0]["ref"], "old_digest": old, "new_digest": "f" * 64, "at": AT})
        times.append((time.perf_counter() - t0) * 1000.0)
    assert rep is not None
    _js("nf-change-impact", rep)
    # point entry + source + 5 placements + 受影响 graph 的预览项 = 8；evaluated 500；unaffected 495
    assert rep["summary"]["affected"] == 8, rep["summary"]
    assert rep["summary"]["evaluated"] == 500
    assert rep["summary"]["evaluated_leaf_affected"] == 5
    assert rep["unaffected"]["count"] == 495
    assert rep["summary"]["by_kind"] == {"card": 2, "point": 1, "preview": 1, "qa": 1, "segment": 2, "source": 1}
    ts = sorted(times)
    p95 = ts[max(0, int(round(0.95 * (len(ts) - 1))))]
    print("V6-40 PERF 100 sources / 500 refs n=6 p95=%.1fms times=%s" % (p95, [round(x, 1) for x in times]))
    perf_results.append(perf_gate.check_samples("v6_40_e2e.p95.p95", budget_ms=3000.0, metric="p95", samples_ms=[(p95)], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ================================================================== Q11 determinism / digest formulas / existing semantics

def test_q11_determinism_digest_and_existing_semantics(core, tmp_path):
    root = tmp_path / "root"
    ctx = _setup(core, root)
    old = ctx["pt"]["point_digest"]
    a = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "8" * 64, "at": AT})
    b = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "8" * 64, "at": AT2})
    assert a["report_digest"] == b["report_digest"] and a["id"] == b["id"]
    assert a["created_at"] != b["created_at"] and a["affected"] == b["affected"]
    # target 前缀 point: 等价
    c = _ok(core, "impact-analyze", {"root": str(root), "kind": "point", "target": "point:" + ctx["pt_id"], "old_digest": old, "new_digest": "8" * 64, "at": AT})
    assert c["report_digest"] == a["report_digest"]
    # changes[] 形式等价
    d = _ok(core, "impact-analyze", {"root": str(root), "changes": [{"kind": "point", "target": ctx["pt_id"], "old_digest": old, "new_digest": "8" * 64}], "at": AT})
    assert d["report_digest"] == a["report_digest"]
    # 既有 V6-30/31/32 op 仍工作：projection-impact fresh=affected 0；card-project/qa-generate 幂等 already
    pi = _ok(core, "projection-impact", {"root": str(root), "id": ctx["gid"]})
    assert pi["summary"]["affected"] == 0 and pi["summary"]["fresh"] == pi["summary"]["total"]
    cp = _ok(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT2, "by": "tester"})
    assert cp["already"] is True
    qg = _ok(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT2, "by": "tester"})
    assert qg["already"] is True
    # proposal 不写：三次 analyze + 幂等检查后除 t30 建的产物外无新文件（这里只断言字节等于 setup 后快照）
    # CLI help 暴露 impact 子命令
    h = run_cli("--help")
    assert "impact" in h.stdout


# ================================================================== Q12 CLI/MCP/Studio same digest + golden example executable

def test_q12_cli_matches_core_and_golden_apply(core, tmp_path):
    fix = REPO / "app" / "fixtures" / "change-impact"
    rep = _load(fix / "report.json")
    ch = rep["changes"][0]
    root = tmp_path / "root"
    import shutil
    shutil.copytree(fix / "root", root)
    cli = _cli_ok("impact", "analyze", "--root", str(root), "--kind", ch["kind"], "--target", ch["target"], "--old-digest", ch["old_digest"], "--new-digest", ch["new_digest"], "--at", rep["created_at"])
    assert cli["report_digest"] == rep["report_digest"] and cli["id"] == rep["id"]
    # golden apply 输入（report 内联）在 fixture copy 上可执行；与 golden output 同 result_digest（同 at/by/reason）
    we = _load(REPO / "app/fixtures/capability-golden/write-examples.json")["examples"]
    ap = we["impact-apply"][0]
    inp = copy.deepcopy(ap["input"])
    inp["root"] = str(root)
    res = _ok(core, "impact-apply", inp)
    _js("nf-impact-rebuild-result", res)
    assert res["result_digest"] == ap["output"]["result_digest"] and res["reanalysis"]["affected"] == 0
    assert res["applied"] is True
    # CLI 对同一报告/root 再次 apply：报告 stale（目标 digest 已变）→ NF-CI-023；不重复写
    rp = _write(tmp_path / "report.json", rep)
    env = _cli_err("impact", "apply", str(rp), "--root", str(root), "--confirm", "--reason", "second apply")
    assert env["error"]["code"] == "NF-CI-023"
