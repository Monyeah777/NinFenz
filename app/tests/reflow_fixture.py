"""V6-11 回槽测试夹具：真实 order → params → release → order run（--spec/--inputs → result.md + provenance）。

交付物 5 个正文块：2 个标题（fixed 候选）+ 3 个段落（slot / rule / asset 候选）。
只用仓库真实 CLI/core 入口构造，不 mock 核心。供 app/tests/test_reflow_cli.py 与 desktop MCP 测试复用。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from conftest import run_cli
from nf_app.canonical import digest as dg

AT = "2026-12-16T16:00:00+08:00"
TEXTS = {
    "SLT-01": "法师",
    "SLT-02": "塔",
    "SLT-03": "正文内容。",
    "SLT-04": "正文不得为空。",
    "SLT-05": "品牌口号：以证据说话。",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def spec_doc() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "reflow-demo-spec", "title": "回槽演示规范", "domain": "demo",
        "version": "1.0.0", "heading_level": 2,
        "sections": [
            {"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
            {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03", "SLT-04", "SLT-05"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "text", "required": True,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 2000}},
            {"id": "SLT-04", "name": "规则句", "section": "SEC-02", "kind": "text", "required": True,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-05", "name": "口号句", "section": "SEC-02", "kind": "text", "required": True,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
        ],
        "constraints": [], "acceptance": [], "references": [],
    }


def graph_doc() -> dict:
    return {"schema": "nf-pipeline-graph/2", "id": "reflow-demo-graph", "version": "1.0.0",
            "title": "reflow demo graph", "nodes": [], "edges": []}


def plan_doc(graph: dict) -> dict:
    steps = [
        {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-aa",
         "weight": 40, "inputs": ["SLT-01", "SLT-02", "tone"], "outputs": ["SLT-01", "SLT-02"],
         "params": {"tone": "冷静"}},
        {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-bb",
         "weight": 30, "inputs": ["SLT-01", "tone"], "outputs": ["SLT-03", "SLT-04", "SLT-05"]},
    ]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "reflow-demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                    {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
        "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        "slots": ["SLT-01", "SLT-02", "SLT-03", "SLT-04", "SLT-05"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": dg(graph), "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = dg(plan)
    return plan


def recipe_doc(spec: dict, graph: dict) -> dict:
    return {
        "schema": "nf-recipe/1", "id": "rcp-reflow-demo", "version": "1.0.0",
        "title": "回槽演示做法", "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
            "graph": {"id": "reflow-demo-graph", "version": "1.0.0", "digest": dg(graph)},
            "spec": {"id": "reflow-demo-spec", "version": "1.0.0", "digest": dg(spec)},
            "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                        {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
            "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        },
        "output_presets": ["md-default"],
    }


def ok(res, code: int = 0) -> dict:
    env = res.envelope()
    assert env["exit"] == code and env["ok"] is (code == 0), (env, res.stderr[:1500])
    return env["result"]


def make_source(tmp_path: Path, *, order_id: str = "po_reflow-0001", tag: str = "src") -> dict:
    base = tmp_path / tag
    root = base / "root"
    (root / "recipes").mkdir(parents=True)
    (root / "specs").mkdir()
    (root / "graphs").mkdir()
    spec = spec_doc()
    graph = graph_doc()
    plan = plan_doc(graph)
    recipe = recipe_doc(spec, graph)
    (root / "recipes" / "rcp-reflow-demo.json").write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
    (root / "specs" / "reflow-demo-spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (root / "graphs" / "reflow-demo-graph.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    plan_path = base / "plan.json"
    spec_path = base / "spec.json"
    inputs_path = base / "inputs.json"
    patch_path = base / "patch.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    inputs_path.write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    patch = {
        "inputs": [
            {"slot": k, "uri": f"{k}.md", "digest": sha(v.encode("utf-8")), "kind": "text"}
            for k, v in TEXTS.items()
        ],
        "recipe": {"id": "rcp-reflow-demo", "version": "1.0.0", "digest": dg(recipe)},
        "parameters": {},
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
        "gates": [],
    }
    patch_path.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    ok(run_cli("order", "new", "--legacy", "--root", str(root), "--id", order_id, "--title", "回槽演示",
               "--from", str(patch_path), "--at", AT, "--json"))
    ok(run_cli("order", "release", order_id, "--root", str(root), "--at", AT, "--json"))
    run_res = ok(run_cli("order", "run", order_id, "--root", str(root), "--plan", str(plan_path),
                         "--spec", str(spec_path), "--inputs", str(inputs_path), "--mode", "all",
                         "--at", AT, "--json"))
    assert run_res["run"]["status"] == "completed", run_res["run"]
    return {
        "base": base, "root": root, "order_id": order_id, "recipe": recipe, "spec": spec,
        "graph": graph, "plan": plan, "run_dir": Path(run_res["run_dir"]),
        "run_ref": run_res["run_ref"], "texts": TEXTS,
    }
