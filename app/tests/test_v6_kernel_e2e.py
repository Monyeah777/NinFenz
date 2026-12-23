"""3.20 G2/G3/G4 整体黄金链 E2E：V6-06 → V6-01 → V6-09 → V6-05 → V6-02 → run → V6-03 → V6-08 → V6-10 → 干净 root rebuild。

真实调用链 → 真实 nf-app-core 二进制（conftest 的 core_in_tmp 把 core 复制到临时目录，避开
沙箱对工作区内 exe 写盘的限制）；不 mock core。黄金链的 23 次 CLI 调用走进程内
`nf_app.cli.main(argv)`（见 conftest.run_cli_inprocess：同一 CLI 函数、同样的 --json 信封与
退出码，只免掉每次 python -m nf_app 的解释器启动）；G3/G4 等用例仍用 `python -m nf_app`
子进程（conftest.run_cli）。另含：反例链（缺件 / 非法参数 / stale / 篡改 / gate 未确认 /
权限拒绝）与 CLI/core/MCP 三面同 digest（MCP 走 desktop/src/core/mcp_ops.OpsRuntime；
Studio UI smoke 不在本文件，未跑）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, preload_cli_inprocess, run_cli, run_cli_inprocess, run_core_raw
from nf_app.canonical import digest as dg

AT = "2026-12-16T18:00:00+08:00"
ORDER_ID = "po_golden-0001"
TEXTS = {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}
SAMPLE = "# 开场\n\n法师站在塔下。\n\n# 正文\n\n正文内容。\n"
SCHEMA = REPO / "app" / "schema"
BUDGET_SECONDS = 10.0


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _w(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _ok(res, label: str = "") -> dict:
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (label, env, res.stderr[:1500])
    return env["result"]


def _err(res, code: str | None = None, label: str = "") -> dict:
    env = res.envelope()
    assert env["exit"] != 0 and env["ok"] is False, (label, env)
    if code is not None:
        assert env["error"]["code"] == code, (label, code, env)
    assert env["error"]["message"] and env["error"]["fix"], (label, env["error"])
    return env


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for rel, data in _tree(root).items():
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def _spec_doc() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "demo-spec", "title": "黄金链规范", "domain": "demo",
        "version": "1.0.0", "heading_level": 1,
        "sections": [
            {"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
            {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": ["A-01"],
             "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": False,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "text", "required": True,
             "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [],
             "budget": {"max_chars": 2000}},
        ],
        "constraints": [],
        "acceptance": [{"id": "A-01", "description": "角色名非空", "severity": "error"}],
        "references": [],
    }


def _graph_doc() -> dict:
    return {
        "schema": "nf-pipeline-graph/2", "id": "demo-graph", "version": "1.0.0",
        "title": "黄金链演示管线", "mode": "pro",
        "nodes": [
            {"id": "N01", "kind": "stage", "title": "准备", "ports": {"in": [], "out": ["o"]}},
            {"id": "N02", "kind": "module", "title": "角色地点",
             "module_ref": {"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
             "ports": {"in": ["i"], "out": ["o"]}},
            {"id": "N03", "kind": "module", "title": "正文",
             "module_ref": {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64},
             "ports": {"in": ["i"], "out": ["o"]}},
            {"id": "N04", "kind": "gate", "title": "交付确认", "ports": {"in": ["i"], "out": ["o"]},
             "gate": {"prompt": "确认可交付？", "block_on": "always"}},
        ],
        "edges": [
            {"id": "E01", "from": "N01", "to": "N02", "from_port": "o", "to_port": "i", "type": "control"},
            {"id": "E02", "from": "N02", "to": "N03", "from_port": "o", "to_port": "i", "type": "data"},
            {"id": "E03", "from": "N03", "to": "N04", "from_port": "o", "to_port": "i", "type": "data"},
        ],
        "weights": {"N02": 40, "N03": 30}, "params": {}, "settings": {"seed": 7},
    }


def _recipe_doc(spec: dict, graph: dict) -> dict:
    return {
        "schema": "nf-recipe/1", "id": "rcp-golden", "version": "1.0.0", "title": "黄金链做法",
        "form": "longform",
        "refs": {
            "pack": {"id": "golden-pack", "version": "1.0.0", "tree": "e" * 64},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": dg(graph)},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": dg(spec)},
            "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                        {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
            "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        },
        "output_presets": ["md-default"],
        "parameter_schema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "tone": {"type": "string", "enum": ["formal", "friendly"], "default": "formal", "title": "语气"},
                "max_words": {"type": "integer", "minimum": 100, "maximum": 5000, "default": 1200, "title": "字数上限"},
            },
            "required": [],
        },
    }


def _plan_doc(graph: dict) -> dict:
    p = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-aa",
             "weight": 40, "inputs": ["SLT-01", "SLT-02", "tone"], "outputs": ["SLT-01", "SLT-02"],
             "params": {"tone": "冷静"}},
            {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-bb",
             "weight": 30, "inputs": ["SLT-01", "tone"], "outputs": ["SLT-03"]},
            {"id": "S03", "node": "N04", "stage": "N01", "executor": "gate", "weight": 10,
             "inputs": ["SLT-03"], "outputs": [],
             "gate": {"prompt": "确认可交付？", "block_on": "always"}},
        ],
        "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                    {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
        "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        "slots": ["SLT-01", "SLT-02", "SLT-03"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": dg(graph), "parent_digest": "", "revision": 0, "author": "ai"},
    }
    p["digest"] = dg(p)
    return p


def _inventory_doc(recipe: dict) -> dict:
    return {
        "schema": "nf-can-build-inventory/1", "source": "golden-fixture-e2e",
        "packs": [{"id": "golden-pack", "version": "1.0.0"}],
        "modules": [
            {"id": "mod-aa", "version": "1.0.0", "provides": ["SLT-01", "SLT-02"], "cost": 1},
            {"id": "mod-bb", "version": "1.0.0", "provides": ["SLT-03"], "cost": 1},
        ],
        "assets": [{"key": "tone", "version": "1.0.0"}],
        "gates": [{"id": "preflight"}],
        "recipes": [{"id": "rcp-golden", "version": "1.0.0", "digest": dg(recipe)}],
        "budget": 10,
    }


def _candidate(recipe: dict) -> dict:
    return {"kind": "recipe", "id": "rcp-golden", "version": "1.0.0", "digest": dg(recipe),
            "form": "longform", "format": "md", "profile": "standard"}


def _build_golden(tmp: Path) -> dict:
    fx = tmp / "fixture"
    fx.mkdir(parents=True, exist_ok=True)
    spec, graph = _spec_doc(), _graph_doc()
    recipe = _recipe_doc(spec, graph)
    plan = _plan_doc(graph)
    inventory = _inventory_doc(recipe)
    samplep = fx / "sample.md"
    samplep.write_text(SAMPLE, encoding="utf-8")
    specp = _w(fx / "spec.json", spec)
    graphp = _w(fx / "graph.json", graph)
    recipep = _w(fx / "recipe.json", recipe)
    planp = _w(fx / "plan.json", plan)
    invp = _w(fx / "inventory.json", inventory)
    candsp = _w(fx / "candidates.json", [_candidate(recipe)])
    root = tmp / "data-root"
    for d in ("recipes", "specs", "graphs"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "recipes" / "rcp-golden.json").write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
    (root / "specs" / "demo-spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (root / "graphs" / "demo-graph.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    (root / "inventory.json").write_text(json.dumps(inventory, ensure_ascii=False), encoding="utf-8")
    inputs_path = root / "inputs.json"
    inputs_path.write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    for slot, text in TEXTS.items():
        (root / f"{slot}.txt").write_text(text, encoding="utf-8")
    state: dict = {
        "tmp": tmp, "fx": fx, "root": root, "spec": spec, "graph": graph, "recipe": recipe,
        "plan": plan, "inventory": inventory, "specp": specp, "graphp": graphp,
        "recipep": recipep, "planp": planp, "invp": invp, "inputs_path": inputs_path,
        "samplep": samplep, "candsp": candsp,
    }
    # 计时口径：黄金链的 CLI 调用走进程内 nf_app.cli.main（同一 CLI 函数，真实 core 子进程），
    # 排除 23 次 python -m nf_app 的进程启动与 argparse 重建；在计时外预热。G3/G4 等仍用 run_cli。
    preload_cli_inprocess()
    run_cli = run_cli_inprocess  # 仅本 fixture 局部遮蔽：下面所有 run_cli(...) 都是进程内调用
    t_chain = time.perf_counter()
    # 1) V6-06 目标 → proposal（每条 requirement 有 evidence；inputs_needed 不编造 digest）
    prop = _ok(run_cli("order", "from-goal", "--root", str(root), "--sample", str(samplep),
                       "--spec", str(specp), "--candidates", str(candsp),
                       "--out", str(fx / "proposal.json"), "--json"), "from-goal")
    state["proposal"] = prop
    accepted = _ok(run_cli("order", "proposal-edit", str(fx / "proposal.json"), "--root", str(root),
                           "--confirm-all", "--select-path", "0",
                           "--out", str(fx / "proposal-accepted.json"), "--json"), "proposal-edit")
    state["accepted"] = accepted
    # 2) V6-06 接受 → V6-01 order（draft；recipe 已锁）
    built = _ok(run_cli("order", "from-proposal", str(fx / "proposal-accepted.json"),
                        "--root", str(root), "--id", ORDER_ID, "--at", AT,
                        "--sample", str(samplep), "--spec", str(specp), "--json"), "from-proposal")
    state["built"] = built
    # 绑定输入 digest（真实内容）+ 订单级 gate 声明
    patch = {"inputs": [{"slot": k, "uri": f"{k}.txt", "digest": _sha(v.encode("utf-8")), "kind": "file"}
                        for k, v in TEXTS.items()],
             "gates": [{"id": "preflight", "mode": "block"}]}
    patchp = _w(fx / "inputs-patch.json", patch)
    edited = _ok(run_cli("order", "edit", ORDER_ID, "--root", str(root), "--from", str(patchp),
                         "--at", AT, "--json"), "order-edit")
    state["edited"] = edited
    # 3) V6-09 参数（按 recipe.parameter_schema 校验并冻结）
    param_set = _ok(run_cli("order", "params", "set", ORDER_ID, "--root", str(root),
                            "--set", "tone=friendly", "--set", "max_words=2000",
                            "--at", AT, "--json"), "params-set")
    state["param_set"] = param_set
    params_show = _ok(run_cli("order", "params", "show", ORDER_ID, "--root", str(root), "--json"), "params-show")
    state["params_show"] = params_show
    # 4) V6-01 release（released 是权威预检/run 的对象版本）
    release = _ok(run_cli("order", "release", ORDER_ID, "--root", str(root), "--at", AT, "--json"), "release")
    state["release"] = release
    pre_show = _ok(run_cli("order", "show", ORDER_ID, "--root", str(root), "--json"), "show-pre-run")
    state["pre_show"] = pre_show
    # 5) V6-05 can-build → V6-02 dry-run（带 --from-can-build 闸；只读零写盘）
    pre_tree = _tree_digest(root)
    cb = _ok(run_cli("order", "can-build", ORDER_ID, "--root", str(root), "--plan", str(planp),
                     "--inventory", str(invp), "--json"), "can-build")
    dry = _ok(run_cli("order", "dry-run", ORDER_ID, "--root", str(root), "--plan", str(planp),
                      "--inventory", str(invp), "--from-can-build", cb["can_build_digest"], "--json"), "dry-run")
    assert _tree_digest(root) == pre_tree, "can-build/dry-run 必须零写盘"
    state["cb"], state["dry"] = cb, dry
    # 6) run（带 dry-run / can-build 双闸；gate 未自动确认 → awaiting_gate → 显式 resume）
    run_res = _ok(run_cli("order", "run", ORDER_ID, "--root", str(root), "--plan", str(planp),
                          "--inventory", str(invp), "--from-can-build", cb["can_build_digest"],
                          "--from-dry-run", dry["dry_run_digest"], "--spec", str(specp),
                          "--inputs", str(inputs_path), "--at", AT, "--json"), "order-run")
    state["run_res"] = run_res
    assert run_res["run"]["status"] == "awaiting_gate", run_res["run"]
    resumed = _ok(run_cli("order", "resume", ORDER_ID, "--root", str(root), "--confirm-gate",
                          "--at", AT, "--json"), "order-resume")
    assert resumed["run"]["status"] == "completed", resumed["run"]
    state["resumed"] = resumed
    post_show = _ok(run_cli("order", "show", ORDER_ID, "--root", str(root), "--json"), "show-post-run")
    state["post_show"] = post_show
    run_dir = Path(run_res["run_dir"])
    state["run_dir"] = run_dir
    state["run_state"] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    state["final_order"] = json.loads((root / "orders" / f"{ORDER_ID}.json").read_text(encoding="utf-8"))
    prov = json.loads((run_dir / "provenance.json").read_text(encoding="utf-8"))
    state["prov"] = prov
    # 7) V6-03 解释：coverage / explain-check / 来源卡
    coverage = _ok(run_cli("order", "explain", ORDER_ID, "--root", str(root), "--run", "latest",
                           "--list", "--json"), "explain-list")
    explain_check = _ok(run_cli("order", "explain-check", ORDER_ID, "--root", str(root), "--json"),
                        "explain-check")
    fid = prov["fragments"][0]["fragment_id"]
    source_card = _ok(run_cli("order", "explain", ORDER_ID, "--root", str(root), "--run", "latest",
                              "--fragment", fid, "--json"), "explain-card")
    state.update({"coverage": coverage, "explain_check": explain_check, "source_card": source_card})
    # V6-07 地址：订单与 run（run_key 区分同 plan 重复 run）
    run_key = run_dir.name
    run_addr = f"nf://order/{ORDER_ID}@1/run/{run_key}"
    state["run_addr"] = run_addr
    state["address_order"] = _ok(run_cli("address", "resolve", f"nf://order/{ORDER_ID}@1",
                                         "--root", str(root), "--json"), "address-order")
    state["address_run"] = _ok(run_cli("address", "resolve", run_addr, "--root", str(root), "--json"),
                               "address-run")
    # 8) V6-08 做法卡：example 来自真实 run 的 result.md；不伪造 runs 信号
    md = (run_dir / "result.md").read_bytes()
    example = {"name": "golden", "input": TEXTS, "expected_output_digest": _sha(md)}
    example_results = [{"name": "golden", "input_digest": dg(TEXTS), "output_digest": _sha(md),
                        "ok": True, "run_ref": run_addr}]
    exf = _w(fx / "example.json", example)
    erf = _w(fx / "example-results.json", example_results)
    card = _ok(run_cli("recipe", "card", "rcp-golden", "--root", str(root),
                       "--spec", str(specp), "--graph", str(graphp),
                       "--example", str(exf), "--example-results", str(erf),
                       "--now", AT, "--json"), "recipe-card")
    state.update({"example": example, "example_results": example_results, "card": card})
    # 9) V6-10 导出 → verify → 移包 → 干净 root import → rebuild（显式确认 gate）
    bundle = tmp / "bundle"
    export = _ok(run_cli("bundle", "export", ORDER_ID, "--root", str(root), "--out", str(bundle),
                         "--json"), "bundle-export")
    state["export"] = export
    state["bundle"] = bundle
    state["bundle_tree"] = _tree_digest(bundle)
    verify = _ok(run_cli("bundle", "verify", str(bundle), "--json"), "bundle-verify")
    state["verify"] = verify
    state["nf"] = json.loads((bundle / "data" / "nf-repro.json").read_text(encoding="utf-8"))
    moved = tmp / "other-machine-bundle"
    shutil.copytree(bundle, moved)
    state["moved"] = moved
    fresh = tmp / "other-machine-root"
    assert not fresh.exists()
    imp = _ok(run_cli("bundle", "import", str(moved), "--root", str(fresh), "--json"), "bundle-import")
    state["import"] = imp
    reb = _ok(run_cli("bundle", "rebuild", str(moved), "--out", str(fresh), "--confirm-gates",
                      "--json"), "bundle-rebuild")
    state["rebuild"] = reb
    state["fresh_root"] = fresh
    state["fresh_order"] = json.loads((fresh / "orders" / f"{ORDER_ID}.json").read_text(encoding="utf-8"))
    state["root_tree"] = _tree_digest(root)
    state["elapsed"] = time.perf_counter() - t_chain
    return state


@pytest.fixture(scope="module")
def golden(tmp_path_factory) -> dict:
    return _build_golden(tmp_path_factory.mktemp("v6-kernel-e2e"))


# ------------------------------------------------------------------ G2 黄金链


def test_g2_golden_chain_one_revision_digest_chain_and_fresh_rebuild(golden) -> None:
    g = golden
    spec, graph, recipe, plan, inv = g["spec"], g["graph"], g["recipe"], g["plan"], g["inventory"]
    prop, acc, built, pre, post = g["proposal"], g["accepted"], g["built"], g["pre_show"], g["post_show"]
    cb, dry, run_state, prov = g["cb"], g["dry"], g["run_state"], g["prov"]
    nf, card, params_show = g["nf"], g["card"], g["params_show"]
    # --- 1 目标→草案→单：requirement 有 evidence；确认/选路后建 draft，proposal_digest 对得上
    assert prop["schema"] == "nf-order-proposal/1"
    assert all(r["evidence"] for r in prop["requirements"])
    assert all(i["digest"] is None for i in prop["inputs_needed"])
    assert all(gp["kind"] in ("missing_input", "missing_recipe") for gp in prop["gaps"])
    assert acc["proposal_digest"] != prop["proposal_digest"], "confirm/select 改了提案 → digest 必须变"
    selected = [c for c in acc["candidate_paths"] if c.get("selected") is True]
    assert len(selected) == 1 and selected[0]["id"] == "rcp-golden" and selected[0]["digest"] == dg(recipe)
    assert built["proposal_digest"] == acc["proposal_digest"]
    order0 = built["order"]
    assert order0["state"] == "draft" and order0["revision"] == 1 and order0["runs"] == []
    assert order0["recipe"] == {"id": "rcp-golden", "version": "1.0.0", "digest": dg(recipe)}
    assert any(e["action"] == "from_proposal" and acc["proposal_digest"] in e["detail"] for e in order0["history"])
    assert order0["id"] == ORDER_ID
    # --- 参数：schema 校验 + effective digest 复算 + 与 recipe.parameter_schema 同源
    eff = params_show["effective"]
    assert params_show["has_schema"] is True and params_show["ok"] is True
    assert eff == {"tone": "friendly", "max_words": 2000} and params_show["defaulted"] == []
    assert params_show["parameters_digest"] == dg(eff)
    assert params_show["schema_digest"] == dg(recipe["parameter_schema"])
    assert params_show["revision"] == 1
    # --- release 冻结 / pre-run 身份
    assert g["release"]["order"]["state"] == "released"
    assert g["release"]["order"]["release_digest"] == g["release"]["frozen_digest"] == pre["frozen_digest"]
    assert g["release"]["canonical_digest"] == pre["canonical_digest"]
    assert pre["order"]["revision"] == 1 and pre["order"]["state"] == "released"
    pre_cd, pre_fd = pre["canonical_digest"], pre["frozen_digest"]
    # --- V6-05 预检与 V6-02 干跑：同一 order_ref（pre-run released canonical digest）、同一 plan_digest
    assert cb["schema"] == "nf-can-build/1" and cb["verdict"] == "can_build" and cb["witness"]
    assert cb["order_ref"] == {"order_id": ORDER_ID, "revision": 1, "canonical_digest": pre_cd}
    assert cb["plan_digest"] == dg(plan) and cb["inventory_digest"] == dg(inv)
    _validate("nf-can-build", cb)
    assert dry["schema"] == "nf-dry-run/1" and dry["verdict"] == "ready"
    assert dry["order_ref"] == cb["order_ref"]
    assert dry["plan_digest"] == dg(plan)
    assert [s["decision"] for s in dry["steps"]] == ["would_run", "would_run", "would_gate"]
    assert dry["gates"] == [{"step": "S03", "prompt": "确认可交付？", "block_on": "always"}]
    _validate("nf-dry-run", dry)
    # --- run：双闸 binding；gate 显式确认；run.json 记录 digests 与 artifact 预报；步骤产物同 digest
    assert g["run_res"]["run"]["status"] == "awaiting_gate"
    assert g["resumed"]["run"]["status"] == "completed"
    assert run_state["status"] == "completed"
    assert run_state["order_ref"] == {"order_id": ORDER_ID, "revision": 1}
    assert run_state["plan_digest"] == dry["plan_digest"] == prov["plan_digest"] == dg(plan) == nf["plan_digest"]
    assert run_state["preflight_digest"] == dry["dry_run_digest"]
    assert run_state["can_build_digest"] == cb["can_build_digest"]
    assert run_state["run_id"] == prov["run_id"] == g["run_res"]["run"]["run_id"]
    by_step = {s["id"]: s for s in run_state["steps"]}
    assert by_step["S01"]["artifact_digest"] == dry["steps"][0]["would_artifact_digest"]
    assert by_step["S02"]["artifact_digest"] == dry["steps"][1]["would_artifact_digest"]
    assert by_step["S03"]["status"] == "done"
    md = (g["run_dir"] / "result.md").read_bytes()
    # --- V6-03 provenance：order_ref 是 pre-run released order；digest 可复算；100% 片段有源
    assert prov["order_ref"] == {"order_id": ORDER_ID, "revision": 1,
                                 "canonical_digest": pre_cd, "frozen_digest": pre_fd}
    assert prov["plan_digest"] == dry["plan_digest"]
    assert prov["artifact_digest"] == _sha(md)
    assert prov["provenance_digest"] == dg({k: v for k, v in prov.items() if k != "provenance_digest"})
    assert len(prov["fragments"]) == 3
    _validate("nf-provenance", prov)
    cov, chk, sc = g["coverage"], g["explain_check"], g["source_card"]
    assert cov["schema"] == "nf-explain-coverage/1" and cov["total"] == cov["explained"] == 3
    assert cov["unexplained"] == [] and cov["provenance_digest"] == prov["provenance_digest"]
    assert chk["ok"] is True and chk["verdict"] == "pass" and chk["issues"] == []
    assert sc["schema"] == "nf-source-card/1" and sc["provenance_digest"] == prov["provenance_digest"]
    assert sc["order_ref"] == prov["order_ref"] and sc["fragment_id"] == prov["fragments"][0]["fragment_id"]
    _validate("nf-source-card", sc)
    link_kinds = {l["kind"] for l in sc["links"]}
    assert {"order", "plan", "input", "module", "asset", "variable", "activity", "fragment"} <= link_kinds
    addressed = [l for l in sc["links"] if l["kind"] in ("order", "input", "module", "asset")]
    assert addressed and all(l.get("address", "").startswith("nf://") for l in addressed)
    order_links = [l for l in addressed if l["kind"] == "order"]
    assert any(l["address"] == f"nf://order/{ORDER_ID}@1" for l in order_links)
    assert g["address_order"]["state"] == "resolved"
    assert g["address_order"]["object"]["id"] == ORDER_ID
    assert g["address_order"]["object"]["canonical_digest"] == post["canonical_digest"]
    assert g["address_order"]["address"] == f"nf://order/{ORDER_ID}@1"
    assert g["address_run"]["state"] == "resolved"
    assert g["address_run"]["object"]["run_key"] == g["run_dir"].name
    assert g["address_run"]["object"]["run_id"] == run_state["run_id"]
    # --- V6-08 做法卡：ready；recipe_ref 与 order 锁同 digest；card/source digest 可复算；example 真跑
    assert card["status"] == "ready" and card["runnable"] is True and card["gaps"] == []
    assert card["recipe_ref"] == {"id": "rcp-golden", "version": "1.0.0", "digest": dg(recipe)}
    assert card["card_id"] == "rcpt_" + card["card_digest"][:16]
    assert card["card_digest"] == dg({k: v for k, v in card.items() if k not in ("card_id", "card_digest")})
    assert card["source_digest"] == dg({"recipe": dg(recipe), "sources": card["source_versions"]})
    assert card["example"]["last_result"] == "verified"
    assert card["example"]["input_digest"] == dg(TEXTS)
    assert card["example"]["expected_output_digest"] == g["example_results"][0]["output_digest"] == _sha(md)
    assert card["example"]["run_ref"] == g["run_addr"]
    assert card["signals"]["runs"] == 0 and card["cost_hint"]["basis"] == "unknown"
    sv = {(s["kind"], s["id"], s["version"]): s["digest"] for s in card["source_versions"]}
    assert sv[("spec", "demo-spec", "1.0.0")] == dg(spec)
    assert sv[("graph", "demo-graph", "1.0.0")] == dg(graph)
    assert sv[("module", "mod-aa", "1.0.0")] == "a" * 64 and sv[("module", "mod-bb", "1.0.0")] == "c" * 64
    assert sv[("asset", "tone", "1.0.0")] == "d" * 64 and sv[("pack", "golden-pack", "1.0.0")] == "e" * 64
    _validate("nf-recipe-card", card)
    # --- V6-10 导出 / verify：一条 digest 链（final order canonical；frozen 与 pre-run 相同）
    assert g["export"]["state"] == "complete" and g["export"]["missing"] == []
    assert g["export"]["bundle_id"] == g["verify"]["bundle_id"] == nf["bundle_id"]
    assert g["export"]["repro_digest"] == g["verify"]["repro_digest"] == nf["repro_digest"]
    assert g["verify"]["ok"] is True and g["verify"]["state"] == "complete"
    assert g["verify"]["bag_valid"] and g["verify"]["crate_valid"] and g["verify"]["bundle_valid"]
    assert g["verify"]["missing"] == [] and g["verify"]["divergences"] == []
    _validate("nf-repro-verify", g["verify"])
    final_order = g["final_order"]
    assert dg(final_order) == post["canonical_digest"]
    assert nf["order_ref"] == {"order_id": ORDER_ID, "revision": 1,
                               "canonical_digest": post["canonical_digest"], "frozen_digest": pre_fd}
    assert nf["order_ref"]["canonical_digest"] != pre_cd, "run 登记后 final order canonical 变；pre-run 由 provenance 保留"
    assert nf["plan_digest"] == dg(plan) == dry["plan_digest"]
    assert nf["spec_digest"] == dg(spec)
    assert nf["provenance_digest"] == prov["provenance_digest"]
    assert nf["parameters_digest"] == params_show["parameters_digest"] == dg(eff)
    assert nf["parameter_schema_digest"] == params_show["schema_digest"] == dg(recipe["parameter_schema"])
    assert nf["parameters_effective"] == eff
    assert nf["recipe_ref"] == {"id": "rcp-golden", "version": "1.0.0", "digest": dg(recipe)}
    assert nf["run_status"] == "completed" and nf["run_ref"]["run_id"] == run_state["run_id"]
    assert nf["run_ref"]["revision"] == 1 and nf["run_ref"]["run_dir"] == g["run_res"]["run_ref"]["run_dir"]
    assert nf["inventory_ref"]["path"] == "inventory.json" and nf["inventory_ref"]["digest"] == dg(inv)
    assert [i["slot"] for i in nf["inputs"]] == ["SLT-01", "SLT-02", "SLT-03"]
    assert all(i["included"] is True and i["digest"] == _sha(TEXTS[i["slot"]].encode("utf-8")) for i in nf["inputs"])
    nf_sv = {(s["kind"], s["id"], s["version"]): s["digest"] for s in nf["source_versions"]}
    assert nf_sv[("spec", "demo-spec", "1.0.0")] == dg(spec) and nf_sv[("graph", "demo-graph", "1.0.0")] == dg(graph)
    assert nf_sv[("module", "mod-aa", "1.0.0")] == "a" * 64 and nf_sv[("module", "mod-bb", "1.0.0")] == "c" * 64
    assert nf_sv[("asset", "tone", "1.0.0")] == "d" * 64 and nf_sv[("pack", "golden-pack", "1.0.0")] == "e" * 64
    # bundle 自摘要可复算；epoch 取 order.updated_at 的 logical 时间（不是 mtime/系统时钟）
    assert nf["source_date_epoch"] == int(datetime.fromisoformat(AT).timestamp())
    body = {k: v for k, v in nf.items() if k not in ("bundle_id", "repro_digest", "source_date_epoch")}
    assert nf["repro_digest"] == dg(body)
    seed = {k: nf[k] for k in ("source_date_epoch", "order_ref", "recipe_ref", "parameters_digest",
                               "plan_digest", "outputs")}
    assert nf["bundle_id"] == "rb_" + dg(seed)[:16]
    assert nf["bundle_id"].startswith("rb_") and len(nf["bundle_id"]) == 19
    out_paths = [o["path"] for o in nf["outputs"]]
    assert len(out_paths) == len(set(out_paths)) == 13, out_paths  # V6-16: + outputs/lock.json; V6-39: + outputs/rebuild-source/{order,spec,inputs}.json (3)
    assert "outputs/lock.json" in out_paths
    assert {o["compare_rule"] for o in nf["outputs"]} <= {"exact_bytes", "canonical_json"}
    by_path = {o["path"]: o for o in nf["outputs"]}
    assert by_path["outputs/result.md"]["compare_rule"] == "exact_bytes"
    for name in ("result.meta.json", "provenance.json", "run.json"):
        assert by_path[f"outputs/{name}"]["compare_rule"] == "canonical_json", name
    for o in nf["outputs"]:
        rel = o["path"][len("outputs/"):]
        data = (g["run_dir"] / rel).read_bytes()
        assert o["sha256"] == _sha(data) and o["bytes"] == len(data), rel
        assert (g["bundle"] / "data" / o["path"]).read_bytes() == data
    # --- 干净 root：import → rebuild（另一台机只拿包）；包不被写；只读校验
    assert _tree_digest(g["bundle"]) == g["bundle_tree"], "export/verify 不得改包"
    assert _tree_digest(g["moved"]) == g["bundle_tree"], "import/rebuild 不得改包"
    assert _tree_digest(g["root"]) == g["root_tree"], "verify/import/rebuild 不得改源 root"
    imp, reb, moved = g["import"], g["rebuild"], g["moved"]
    _validate("nf-repro-import", imp)
    assert imp["ok"] is True and imp["bundle_id"] == nf["bundle_id"] and imp["repro_digest"] == nf["repro_digest"]
    assert imp["order_id"] == ORDER_ID and imp["revision"] == 1
    assert Path(imp["order_path"]).read_bytes() == (moved / "data/order.json").read_bytes()
    assert Path(imp["recipe_path"]).is_file() and Path(imp["spec_path"]).is_file()
    assert Path(imp["bundle_store"]).is_dir() and (Path(imp["bundle_store"]) / "bagit.txt").is_file()
    _validate("nf-repro-rebuild", reb)
    assert reb["ok"] is True and reb["verdict"] == "pass" and reb["state"] == "complete"
    assert reb["bundle_id"] == nf["bundle_id"] and reb["repro_digest"] == nf["repro_digest"]
    assert reb["capability_registry_match"] is True and reb["dry_run_verdict"] == "ready"
    sm = reb["summary"]
    assert sm == {"total": len(nf["outputs"]), "matched": len(nf["outputs"]), "differs": 0, "missing": 0, "extra": 0}
    assert all(o["state"] == "matched" for o in reb["outputs"])
    rebuilt_dir = Path(reb["run_dir"])
    assert rebuilt_dir.is_dir() and rebuilt_dir.is_relative_to(g["fresh_root"])
    rebuilt_files = {p.relative_to(rebuilt_dir).as_posix() for p in rebuilt_dir.rglob("*") if p.is_file()}
    assert rebuilt_files == {o["path"][len("outputs/"):] for o in nf["outputs"]}, "重建产物集合必须与声明 outputs 全等"
    for o in nf["outputs"]:
        rel = o["path"][len("outputs/"):]
        actual = (rebuilt_dir / rel).read_bytes()
        original = (g["run_dir"] / rel).read_bytes()
        row = next(r for r in reb["outputs"] if r["path"] == o["path"])
        assert row["rule"] == o["compare_rule"] and row["state"] == "matched", rel
        if o["compare_rule"] == "exact_bytes":
            assert actual == original == (g["bundle"] / "data" / o["path"]).read_bytes(), rel
            assert _sha(actual) == o["sha256"] and len(actual) == o["bytes"], rel
        else:
            assert dg(json.loads(actual)) == dg(json.loads(original)) == dg(json.loads((g["bundle"] / "data" / o["path"]).read_bytes())), rel
    assert dg(g["fresh_order"]) == dg(final_order) == nf["order_ref"]["canonical_digest"] == post["canonical_digest"]
    assert g["fresh_order"] == final_order, "重建后的最终 order 快照必须与包内 order.json 逐字段一致"
    assert dg(final_order) == post["canonical_digest"]
    assert g["elapsed"] <= BUDGET_SECONDS, f"黄金链耗时 {g['elapsed']:.2f}s > 预算 {BUDGET_SECONDS}s"
    # 给证据表用：run pytest -s 可看到这行（digest 由固定 fixture 决定）
    summary = {
        "elapsed_s": round(g["elapsed"], 3),
        "proposal_digest": acc["proposal_digest"],
        "order_id": ORDER_ID, "revision": 1,
        "pre_run_order_canonical": pre_cd, "frozen_digest": pre_fd,
        "final_order_canonical": post["canonical_digest"],
        "parameters_digest": params_show["parameters_digest"],
        "schema_digest": params_show["schema_digest"],
        "can_build_digest": cb["can_build_digest"],
        "dry_run_digest": dry["dry_run_digest"],
        "plan_digest": dg(plan),
        "run_id": run_state["run_id"],
        "provenance_digest": prov["provenance_digest"],
        "card_digest": card["card_digest"], "source_digest": card["source_digest"],
        "repro_digest": nf["repro_digest"], "bundle_id": nf["bundle_id"],
        "capability_registry_digest": nf["capability_snapshot"]["registry_digest"],
        "outputs": len(nf["outputs"]),
    }
    print("V6_KERNEL_E2E_EVIDENCE " + json.dumps(summary, ensure_ascii=False, sort_keys=True))


# ------------------------------------------------------------------ G3 反例链


def test_g3_invalid_params_and_stale_after_input_param_change(tmp_path, golden) -> None:
    g = golden
    root = tmp_path / "copy-root"
    shutil.copytree(g["root"], root)
    oid, planp, invp = ORDER_ID, g["planp"], g["invp"]
    ofile = root / "orders" / f"{oid}.json"
    # 已发布单改参数 → NF-ORD-002，不写盘；revise 到 rev2 才能改
    tree0 = _tree_digest(root)
    e = _err(run_cli("order", "params", "set", oid, "--root", str(root), "--set", "tone=formal",
                     "--at", AT, "--json"), "NF-ORD-002", "params-after-release")
    assert e["error"].get("address") == f"nf://order/{oid}", "order 相关错误信封必须带 V6-07 地址"
    assert _tree_digest(root) == tree0, "被拒的 params set 不得留半状态"
    rv2 = _ok(run_cli("order", "revise", oid, "--root", str(root), "--at", AT, "--json"), "revise-r2")
    assert rv2["order"]["revision"] == 2 and rv2["order"]["state"] == "draft"
    assert (root / "orders" / "revisions" / oid / "r1.json").is_file(), "旧 revision 只读快照必须保留"
    # V6-07：改 title 后同一地址仍 resolve 到同一 id；旧 revision pin 仍可读（不回退 head、不按标题定位）
    title_p = _w(tmp_path / "title-patch.json", {"title": "黄金链改名"})
    _ok(run_cli("order", "edit", oid, "--root", str(root), "--from", str(title_p), "--at", AT, "--json"),
        "title-edit-r2")
    addr_head = _ok(run_cli("address", "resolve", f"nf://order/{oid}", "--root", str(root), "--json"),
                    "addr-head-r2")
    addr_old = _ok(run_cli("address", "resolve", f"nf://order/{oid}@1", "--root", str(root), "--json"),
                   "addr-old-r1")
    assert addr_head["state"] == "resolved" and addr_head["object"]["title"] == "黄金链改名"
    assert addr_head["object"]["revision"] == 2 and addr_head["object"]["id"] == oid
    assert addr_old["state"] == "resolved" and addr_old["object"]["revision"] == 1
    assert addr_old["object"]["canonical_digest"] == g["post_show"]["canonical_digest"], "旧 rev pin 仍读旧 digest"
    # 非法参数（enum / 数值范围 / 类型不偷换）一次列清并 fail-closed；值不落盘
    before = ofile.read_bytes()
    for args, code in ((["--set", "tone=angry"], "NF-PARAM-003"),
                       (["--set", "max_words=5"], "NF-PARAM-004"),
                       (["--set", "max_words=\"5\""], "NF-PARAM-001"),
                       (["--set", "unknown=1"], "NF-PARAM-005")):
        e = _err(run_cli("order", "params", "set", oid, "--root", str(root), *args, "--at", AT, "--json"),
                 code, "bad-params " + " ".join(args))
        assert e["error"].get("path"), e["error"]
        assert ofile.read_bytes() == before, f"非法参数 {args} 不得改 order 文件"
    # 直接改文件模拟旧数据里的坏参数 → release 被参数校验拦住（一次列全），不落盘、不进 released
    bad_doc = json.loads(ofile.read_text(encoding="utf-8"))
    bad_doc["parameters"] = {"tone": "angry", "max_words": "5", "extra": 1}
    ofile.write_text(json.dumps(bad_doc, ensure_ascii=False), encoding="utf-8")
    bad_bytes = ofile.read_bytes()
    rel_err = run_cli("order", "release", oid, "--root", str(root), "--at", AT, "--json").envelope()
    assert rel_err["ok"] is False and rel_err["exit"] == 1
    assert rel_err["error"]["code"].startswith("NF-PARAM-"), rel_err
    assert rel_err["result"]["schema"] == "nf-param-check/1" and len(rel_err["result"]["issues"]) >= 3
    assert ofile.read_bytes() == bad_bytes, "release 失败不得改写成半份 order"
    # 恢复合法参数：tone=formal，max_words 仍 2000；release rev2 → 新权威预检/干跑
    # 文件被手改后 CLI 会先校验当前文件不变量；用 core order-edit 不适用，改回原合法字节后再走正规 params set
    ofile.write_bytes(before)
    _ok(run_cli("order", "params", "set", oid, "--root", str(root), "--set", "tone=formal",
                "--at", AT, "--json"), "params-set-r2")
    rel2 = _ok(run_cli("order", "release", oid, "--root", str(root), "--at", AT, "--json"), "release-r2")
    assert rel2["order"]["revision"] == 2 and rel2["order"]["state"] == "released"
    pre2 = _ok(run_cli("order", "show", oid, "--root", str(root), "--json"), "show-r2")
    cb2 = _ok(run_cli("order", "can-build", oid, "--root", str(root), "--plan", str(planp),
                      "--inventory", str(invp), "--json"), "can-build-r2")
    dry2 = _ok(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                       "--inventory", str(invp), "--from-can-build", cb2["can_build_digest"], "--json"), "dry-r2")
    assert cb2["order_ref"] == {"order_id": oid, "revision": 2, "canonical_digest": pre2["canonical_digest"]}
    assert dry2["order_ref"] == cb2["order_ref"] and dry2["verdict"] == "ready"
    ps2 = _ok(run_cli("order", "params", "show", oid, "--root", str(root), "--json"), "params-show-r2")
    assert ps2["effective"] == {"tone": "formal", "max_words": 2000}
    assert ps2["parameters_digest"] == dg(ps2["effective"]) != g["params_show"]["parameters_digest"]
    # 改 plan → 旧 can_build / dry_run digest 过期（NF-CAN-004 / NF-DRY-004），不建 run dir
    run_dirs_before = sorted(p.name for p in (root / "runs" / oid).iterdir())
    plan_mod = copy.deepcopy(g["plan"])
    plan_mod["steps"][0]["weight"] = 41
    plan_mod["digest"] = dg({k: v for k, v in plan_mod.items() if k != "digest"})
    plan_modp = _w(tmp_path / "plan-mod.json", plan_mod)
    _err(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(plan_modp),
                 "--inventory", str(invp), "--from-can-build", cb2["can_build_digest"], "--json"),
         "NF-CAN-004", "plan-changed-can-build-stale")
    _err(run_cli("order", "run", oid, "--root", str(root), "--plan", str(plan_modp),
                 "--inventory", str(invp), "--from-can-build", cb2["can_build_digest"],
                 "--from-dry-run", dry2["dry_run_digest"], "--spec", str(g["specp"]),
                 "--inputs", str(g["inputs_path"]), "--at", AT, "--json"),
         "NF-DRY-004", "plan-changed-dry-run-stale")
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == run_dirs_before
    # 改 inventory → can_build digest 变；旧 digest 不能授权 dry-run
    inv_mod = copy.deepcopy(g["inventory"])
    inv_mod["budget"] = 9
    inv_modp = _w(tmp_path / "inventory-mod.json", inv_mod)
    cb2_mod = _ok(run_cli("order", "can-build", oid, "--root", str(root), "--plan", str(planp),
                          "--inventory", str(inv_modp), "--json"), "can-build-inv-mod")
    assert cb2_mod["verdict"] == "can_build" and cb2_mod["inventory_digest"] == dg(inv_mod)
    assert cb2_mod["can_build_digest"] != cb2["can_build_digest"]
    _err(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                 "--inventory", str(inv_modp), "--from-can-build", cb2["can_build_digest"], "--json"),
         "NF-CAN-004", "inventory-changed-can-build-stale")
    # revise → rev3 改参数 → 旧 rev2 的 can_build/dry_run digest（即使 plan 未变）也不能授权新 revision
    _ok(run_cli("order", "revise", oid, "--root", str(root), "--at", AT, "--json"), "revise-r3")
    # 输入内容/digest 也变：改 SLT-01 文本并 edit 绑定新 digest（新 revision 才能改）
    new_text = "新法师"
    (root / "SLT-01.txt").write_text(new_text, encoding="utf-8")
    new_inputs = {"inputs": [{"slot": k, "uri": f"{k}.txt",
                               "digest": _sha((new_text if k == "SLT-01" else v).encode("utf-8")),
                               "kind": "file"} for k, v in TEXTS.items()]}
    nip = _w(tmp_path / "inputs-r3.json", new_inputs)
    _ok(run_cli("order", "edit", oid, "--root", str(root), "--from", str(nip), "--at", AT, "--json"),
        "edit-inputs-r3")
    _ok(run_cli("order", "params", "set", oid, "--root", str(root), "--set", "max_words=3000",
                "--at", AT, "--json"), "params-set-r3")
    _ok(run_cli("order", "release", oid, "--root", str(root), "--at", AT, "--json"), "release-r3")
    pre3 = _ok(run_cli("order", "show", oid, "--root", str(root), "--json"), "show-r3")
    assert pre3["order"]["inputs"][0]["digest"] == _sha(new_text.encode("utf-8"))
    assert pre3["order"]["inputs"][0]["digest"] != g["final_order"]["inputs"][0]["digest"]
    assert pre3["order"]["revision"] == 3 and pre3["order"]["state"] == "released"
    cb3 = _ok(run_cli("order", "can-build", oid, "--root", str(root), "--plan", str(planp),
                      "--inventory", str(invp), "--json"), "can-build-r3")
    dry3 = _ok(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                       "--inventory", str(invp), "--from-can-build", cb3["can_build_digest"], "--json"), "dry-r3")
    assert cb3["order_ref"]["revision"] == 3 and dry3["order_ref"]["revision"] == 3
    assert cb3["can_build_digest"] != cb2["can_build_digest"] and dry3["dry_run_digest"] != dry2["dry_run_digest"]
    ps3 = _ok(run_cli("order", "params", "show", oid, "--root", str(root), "--json"), "params-show-r3")
    assert ps3["effective"]["max_words"] == 3000 and ps3["parameters_digest"] == dg(ps3["effective"])
    tree_before = _tree_digest(root)
    _err(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                 "--inventory", str(invp), "--from-can-build", cb2["can_build_digest"], "--json"),
         "NF-CAN-004", "old-rev-can-build-stale")
    _err(run_cli("order", "run", oid, "--root", str(root), "--plan", str(planp),
                 "--inventory", str(invp), "--from-can-build", cb2["can_build_digest"],
                 "--from-dry-run", dry2["dry_run_digest"], "--spec", str(g["specp"]),
                 "--inputs", str(g["inputs_path"]), "--at", AT, "--json"),
         "NF-DRY-004", "old-rev-dry-run-stale")
    assert _tree_digest(root) == tree_before, "过期 digest 被拒后不得留半状态"
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == run_dirs_before


def test_g3_missing_input_and_cannot_build_fail_closed_once(tmp_path, golden) -> None:
    g = golden
    root = tmp_path / "copy-root"
    shutil.copytree(g["root"], root)
    oid, planp, invp = ORDER_ID, g["planp"], g["invp"]
    _ok(run_cli("order", "revise", oid, "--root", str(root), "--at", AT, "--json"), "revise-r2")
    # 把 1 个输入的 digest 置 null（保留 uri）→ release 被 NF-ORD-003 挡，state 保持 draft、无 runs 新增
    patch = {"inputs": [{"slot": k, "uri": f"{k}.txt", "digest": (None if k == "SLT-02" else _sha(v.encode("utf-8"))),
                         "kind": "file"} for k, v in TEXTS.items()]}
    pp = _w(tmp_path / "inputs-missing.json", patch)
    _ok(run_cli("order", "edit", oid, "--root", str(root), "--from", str(pp), "--at", AT, "--json"), "edit-null")
    before = (root / "orders" / f"{oid}.json").read_bytes()
    e = _err(run_cli("order", "release", oid, "--root", str(root), "--at", AT, "--json"), "NF-ORD-003", "release-missing")
    assert "SLT-02" in e["error"]["message"]
    assert (root / "orders" / f"{oid}.json").read_bytes() == before
    shown = _ok(run_cli("order", "show", oid, "--root", str(root), "--json"), "show-draft")
    assert shown["order"]["state"] == "draft" and shown["order"]["revision"] == 2
    # 补齐输入后 release rev2；缺模块的 inventory → can-build cannot_build 一次列全；run --require-can-build 不开跑
    full = {"inputs": [{"slot": k, "uri": f"{k}.txt", "digest": _sha(v.encode("utf-8")), "kind": "file"}
                       for k, v in TEXTS.items()]}
    fp = _w(tmp_path / "inputs-full.json", full)
    _ok(run_cli("order", "edit", oid, "--root", str(root), "--from", str(fp), "--at", AT, "--json"), "edit-full")
    _ok(run_cli("order", "release", oid, "--root", str(root), "--at", AT, "--json"), "release-r2")
    inv_missing = copy.deepcopy(g["inventory"])
    inv_missing["modules"] = [m for m in inv_missing["modules"] if m["id"] != "mod-bb"]
    inv_mp = _w(tmp_path / "inventory-missing-module.json", inv_missing)
    cb_bad = _ok(run_cli("order", "can-build", oid, "--root", str(root), "--plan", str(planp),
                         "--inventory", str(inv_mp), "--json"), "can-build-cannot")
    assert cb_bad["verdict"] == "cannot_build" and cb_bad["witness"] is None
    assert cb_bad["blockers"], cb_bad
    for b in cb_bad["blockers"]:
        assert b["path"].startswith("$.") and b["message"] and (b["fix_options"] or b.get("fix_note"))
    kinds = [b["kind"] for b in cb_bad["blockers"]]
    assert "missing_module" in kinds and kinds.count("missing_module") >= 1, kinds
    assert cb_bad["unsat_core"]
    runs_before = sorted(p.name for p in (root / "runs" / oid).iterdir())
    tree_before = _tree_digest(root)
    _err(run_cli("order", "run", oid, "--root", str(root), "--plan", str(planp),
                 "--inventory", str(inv_mp), "--require-can-build", "--spec", str(g["specp"]),
                 "--inputs", str(g["inputs_path"]), "--at", AT, "--json"), "NF-CAN-006", "run-cannot-build")
    # 干跑也不能绕过：把 cannot_build 的 digest 当授权 → NF-CAN-005（exit 1），不建 run、不改盘
    _err(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                 "--inventory", str(inv_mp), "--from-can-build", cb_bad["can_build_digest"], "--json"),
         "NF-CAN-005", "dry-run-cannot-build")
    assert _tree_digest(root) == tree_before
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == runs_before
    assert not (root / "runs" / oid / "r2-01").exists(), "被预检拒绝不得创建 r2-01"


def test_g3_tamper_provenance_and_gate_unconfirmed_no_writes(tmp_path, golden) -> None:
    g = golden
    # 篡改 provenance 自摘要 → explain-check NF-EXPL-002 拒绝（跨 V6-03）
    root_t = tmp_path / "root-tamper-prov"
    shutil.copytree(g["root"], root_t)
    prov_path = root_t / g["run_dir"].relative_to(g["root"]) / "provenance.json"
    prov_bad = json.loads(prov_path.read_text(encoding="utf-8"))
    prov_bad["provenance_digest"] = "0" * 64
    prov_path.write_text(json.dumps(prov_bad, ensure_ascii=False), encoding="utf-8")
    e = _err(run_cli("order", "explain-check", ORDER_ID, "--root", str(root_t), "--json"),
             "NF-EXPL-002", "explain-check-tamper")
    assert "provenance" in e["error"]["message"] or "digest" in e["error"]["message"]
    # 篡改 bundle payload（result.md 追加一字节）→ verify 拒绝 + path/expected/actual；rebuild/import 不建 out；包不被写
    tampered = tmp_path / "bundle-tampered"
    shutil.copytree(g["bundle"], tampered)
    rp = tampered / "data" / "outputs" / "result.md"
    rp.write_bytes(rp.read_bytes() + b"x")
    before = _tree_digest(tampered)
    ve = _err(run_cli("bundle", "verify", str(tampered), "--json"), "NF-REPRO-001", "verify-tamper")
    rep = ve["result"]
    assert rep["ok"] is False and rep["bag_valid"] is False
    hit = [d for d in rep["divergences"] if "result.md" in d["path"]]
    assert hit and hit[0]["code"] == "NF-REPRO-001", rep["divergences"][:3]
    assert any(k in hit[0] for k in ("expected", "actual"))
    assert _tree_digest(tampered) == before, "verify 必须只读"
    out_bad = tmp_path / "tamper-rebuild-root"
    _err(run_cli("bundle", "rebuild", str(tampered), "--out", str(out_bad), "--confirm-gates", "--json"),
         None, "rebuild-tamper")
    assert not out_bad.exists(), "验包失败的 rebuild 不得留下半个 root"
    root_bad = tmp_path / "tamper-import-root"
    _err(run_cli("bundle", "import", str(tampered), "--root", str(root_bad), "--json"), None, "import-tamper")
    assert not root_bad.exists(), "验包失败的 import 不得留下半个 root"
    # gate 未确认：rebuild 必须 fail-closed（NF-REPRO-003）且不写任何产物（out 不创建）
    nogate = tmp_path / "gate-refused-root"
    ge = _err(run_cli("bundle", "rebuild", str(g["moved"]), "--out", str(nogate), "--json"),
              "NF-REPRO-003", "rebuild-gate-unconfirmed")
    grep = ge["result"]
    assert grep["ok"] is False and grep["verdict"] == "fail"
    gate_divs = [d for d in grep["divergences"] if d["code"] == "NF-REPRO-003" and "gate" in (d["path"] + d["message"]).lower()]
    assert gate_divs and "awaiting_gate" in gate_divs[0]["message"], grep["divergences"][:3]
    assert grep["summary"]["total"] == len(g["nf"]["outputs"]) and grep["summary"]["matched"] == 0
    assert all(o["state"] == "missing" for o in grep["outputs"])
    assert not nogate.exists(), "gate 未确认的 rebuild 不得先写半份 root / run_dir"
    assert _tree_digest(g["moved"]) == g["bundle_tree"], "失败的 rebuild 不得改包"


# ------------------------------------------------------------------ G4 三面同 digest + 权限


def _mcp_env():
    src = str(REPO / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from core import mcp_ingress as ing  # noqa: PLC0415
    from core import mcp_ops  # noqa: PLC0415
    from core.mcp_runtime import INVALID_PARAMS  # noqa: PLC0415
    policy = {"require_consent_for_effects": True}
    gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    return rt, INVALID_PARAMS


def _mcp_call(rt, name: str, args: dict, meta: dict | None = None) -> dict:
    params = {"name": name, "arguments": args}
    if meta:
        params["_meta"] = meta
    return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})


def _sc(resp: dict) -> dict:
    assert "error" not in resp, resp
    return resp["result"]["structuredContent"]


def _core_env(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env.get("ok") is True and env.get("exit") == 0 and code == 0, (op, env, err[:500])
    return env["result"]


def test_g4_cli_core_mcp_same_report_digest_and_consent_refusal(tmp_path, golden, monkeypatch, core) -> None:
    g = golden
    rt, INVALID_PARAMS = _mcp_env()
    root, oid, planp, invp = g["root"], ORDER_ID, g["planp"], g["invp"]
    monkeypatch.setenv("NFSTUDIO_HOME", str(root))
    # V6-01 show：CLI == MCP == 最终 order digest
    cli_show = _ok(run_cli("order", "show", oid, "--root", str(root), "--json"), "cli-show")
    mcp_show = _sc(_mcp_call(rt, "nf_order", {"action": "show", "order_id": oid}))
    assert mcp_show["canonical_digest"] == cli_show["canonical_digest"] == g["post_show"]["canonical_digest"]
    assert mcp_show["frozen_digest"] == cli_show["frozen_digest"] == g["pre_show"]["frozen_digest"]
    assert mcp_show["order"] == cli_show["order"] == g["final_order"]
    # V6-05 can-build（当前 final order 状态）：CLI == core == MCP，逐字段同报告/digest
    cli_cb = _ok(run_cli("order", "can-build", oid, "--root", str(root), "--plan", str(planp),
                         "--inventory", str(invp), "--json"), "cli-cb-current")
    mcp_cb = _sc(_mcp_call(rt, "nf_order", {"action": "can_build", "order_id": oid,
                                           "plan": g["plan"], "inventory": g["inventory"]}))
    core_cb = _core_env(core, "order-can-build", {"order": g["final_order"], "plan": g["plan"],
                                                  "inventory": g["inventory"]})
    assert cli_cb == core_cb == mcp_cb, "order-can-build 三面必须同一报告/同一 can_build_digest"
    assert cli_cb["can_build_digest"] == core_cb["can_build_digest"] == mcp_cb["can_build_digest"]
    # V6-02 dry-run：CLI == core == MCP；当前 final order 的 dry_run_digest 与 pre-run 预报不同
    cli_dry = _ok(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                          "--inventory", str(invp), "--json"), "cli-dry-current")
    mcp_dry = _sc(_mcp_call(rt, "nf_order", {"action": "dry_run", "order_id": oid, "plan": g["plan"]}))
    core_dry = _core_env(core, "assemble-dry-run", {"order": g["final_order"], "plan": g["plan"]})
    assert cli_dry == core_dry == mcp_dry, "assemble-dry-run 三面必须同一报告/同一 dry_run_digest"
    assert cli_dry["dry_run_digest"] == core_dry["dry_run_digest"] == mcp_dry["dry_run_digest"]
    assert cli_dry["dry_run_digest"] != g["dry"]["dry_run_digest"]
    # 干跑对真实 run 的对照（V6-02）：用当时的 pre-run 预报 dry 与真实 run 比 → 全 match
    cmp_view = _core_env(core, "dry-run-compare", {"dry_run": g["dry"], "run": g["run_state"]})
    assert cmp_view["schema"] == "nf-dry-run-compare/1" and cmp_view["match"] is True, cmp_view
    assert cmp_view["artifacts_compared"] == 2 and cmp_view["gates_compared"] == 1, cmp_view
    # run 入单后 order canonical 变了：旧预报对当前状态重算不再 match（preflight_digest_mismatch），不静默匹配
    cli_cmp = _ok(run_cli("order", "dry-run", oid, "--root", str(root), "--plan", str(planp),
                          "--inventory", str(invp), "--compare", str(g["run_dir"]), "--json"),
                  "cli-dry-compare-current")
    assert cli_cmp["schema"] == "nf-dry-run-compare-view/1"
    assert cli_cmp["compare"]["match"] is False
    assert any(d["kind"] == "preflight_digest_mismatch" for d in cli_cmp["compare"]["divergences"]), cli_cmp["compare"]
    # V6-03 explain：coverage 与来源卡三面同一（CLI == MCP；来源卡来自同一 core provenance）
    cli_cov = _ok(run_cli("order", "explain", oid, "--root", str(root), "--run", "latest",
                          "--list", "--json"), "cli-cov")
    mcp_cov = _sc(_mcp_call(rt, "nf_order", {"action": "explain", "order_id": oid, "list": True}))
    assert cli_cov == mcp_cov == g["coverage"]
    fid = g["prov"]["fragments"][0]["fragment_id"]
    cli_card_sc = _ok(run_cli("order", "explain", oid, "--root", str(root), "--run", "latest",
                              "--fragment", fid, "--json"), "cli-src-card")
    mcp_card_sc = _sc(_mcp_call(rt, "nf_order", {"action": "explain", "order_id": oid,
                                             "fragment_id": fid, "run_id": "latest"}))
    assert cli_card_sc == mcp_card_sc == g["source_card"]
    assert cli_card_sc["provenance_digest"] == mcp_card_sc["provenance_digest"] == g["prov"]["provenance_digest"]
    # V6-08 recipe-card：CLI == core == MCP（同一 card_digest / source_digest）
    mcp_card = _sc(_mcp_call(rt, "nf_recipe_card", {"recipe": g["recipe"], "spec": g["spec"],
                                                    "graph": g["graph"], "example": g["example"],
                                                    "example_results": g["example_results"], "now": AT}))
    core_card = _core_env(core, "recipe-card", {"recipe": g["recipe"], "spec": g["spec"],
                                               "graph": g["graph"], "example": g["example"],
                                               "example_results": g["example_results"], "now": AT})
    assert mcp_card == core_card == g["card"]
    assert mcp_card["card_digest"] == core_card["card_digest"] == g["card"]["card_digest"]
    # V6-09 param-table：MCP == CLI params show 的 table（schema_digest 同）
    mcp_table = _sc(_mcp_call(rt, "nf_param_table", {"recipe": g["recipe"]}))
    assert mcp_table == g["params_show"]["table"]
    assert mcp_table["schema_digest"] == g["params_show"]["schema_digest"] == dg(g["recipe"]["parameter_schema"])
    # V6-10 repro-verify：CLI == core == MCP 同一报告（bundle_id / repro_digest / outputs 全同）
    cli_ver = _ok(run_cli("bundle", "verify", str(g["bundle"]), "--json"), "cli-verify-again")
    mcp_ver = _sc(_mcp_call(rt, "nf_repro_verify", {"dir": str(g["bundle"].resolve())}))
    core_ver = _core_env(core, "repro-verify", {"dir": str(g["bundle"].resolve())})
    assert cli_ver == core_ver == mcp_ver == g["verify"]
    assert mcp_ver["repro_digest"] == g["nf"]["repro_digest"] and mcp_ver["bundle_id"] == g["nf"]["bundle_id"]
    # V6-07 address resolve：CLI == MCP
    mcp_addr = _sc(_mcp_call(rt, "nf_address_resolve", {"address": f"nf://order/{oid}@1"}))
    assert mcp_addr == g["address_order"] and mcp_addr["state"] == "resolved"
    # V6-06 from-goal：MCP == CLI proposal（同 proposal_digest）
    cand = _candidate(g["recipe"])
    mcp_prop = _sc(_mcp_call(rt, "nf_order", {"action": "from_goal", "sample": SAMPLE, "spec": g["spec"],
                                                 "candidates": [cand], "sample_name": "sample.md"}))
    assert mcp_prop == g["proposal"] and mcp_prop["proposal_digest"] == g["proposal"]["proposal_digest"]
    # 权限拒绝：写工具无 consent → 拒绝且无半状态；consent=true 才只建 draft（不 release/run）
    perm_root = tmp_path / "perm-root"
    monkeypatch.setenv("NFSTUDIO_HOME", str(perm_root))
    no = _mcp_call(rt, "nf_order_from_proposal", {"proposal": g["accepted"], "order_id": "po_perm-0001", "at": AT})
    assert "error" in no and no["error"]["code"] == INVALID_PARAMS and "consent" in no["error"]["message"]
    assert not (perm_root / "orders" / "po_perm-0001.json").exists(), "无 consent 被拒不得写 order"
    no_ro = _mcp_call(rt, "nf_op", {"op": "repro-export", "payload": {"root": str(perm_root), "order_id": oid, "out_dir": str(tmp_path / "x")}})
    assert "error" in no_ro, "只读 nf_op 不得放行写 op（repro-export）"
    assert not (tmp_path / "x").exists()
    ok_write = _mcp_call(rt, "nf_order_from_proposal",
                         {"proposal": g["accepted"], "order_id": "po_perm-0001", "at": AT,
                          "spec": g["spec"]}, meta={"consent": True})
    body = _sc(ok_write)
    assert body["order"]["state"] == "draft" and body["order"]["runs"] == []
    assert body["proposal_digest"] == g["accepted"]["proposal_digest"]
    assert (perm_root / "orders" / "po_perm-0001.json").is_file()
    assert not (perm_root / "runs").exists(), "发同意后也只建 draft，不自动 release/run"
    # 恢复环境并确认 test 自身无误：root 没被 MCP 读操作写（tree 同 golden build 时）
    monkeypatch.setenv("NFSTUDIO_HOME", str(root))
    assert _tree_digest(g["bundle"]) == g["bundle_tree"]
