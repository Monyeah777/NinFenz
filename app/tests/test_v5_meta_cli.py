"""v5 元能力 CLI 端到端测试（子进程 --json 信封）。"""

from __future__ import annotations

import json

from conftest import run_cli


def _write(tmp_path, name, doc):
    path = tmp_path / name
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _block(version="1.0.0"):
    return {
        "schema": "nf-block-spec/1",
        "id": "blk-case-card",
        "version": version,
        "title": "案例卡",
        "description": "d",
        "type": "case-card",
        "template": "## {{title}}\n\n{{text}}",
        "fields": [{"name": "source", "label": "来源", "type": "text", "required": False}],
        "sample": {"title": "案例 A", "text": "正文"},
        "exports": {"md": "## {{title}}\n\n{{text}}\n\n> 来源：{{source}}\n"},
    }


def test_cli_validate_install_list_pack_import(tmp_path):
    spec = _write(tmp_path, "block.json", _block())
    assert run_cli("meta", "validate", "--kind", "block", "--spec", spec, "--json").envelope()["ok"] is True

    src = str(tmp_path / "src")
    env = run_cli("meta", "install", "--kind", "block", "--spec", spec, "--root", src, "--json").envelope()
    assert env["ok"] is True and env["result"]["active"] is True

    listed = run_cli("meta", "list", "--root", src, "--json").envelope()["result"]
    assert listed["count"] == 1

    pack = str(tmp_path / "pack.json")
    env = run_cli("meta", "pack", "--id", "mpk-demo", "--root", src, "--out", pack, "--json").envelope()
    assert env["ok"] is True and env["result"]["items"][0]["id"] == "blk-case-card"

    dst = str(tmp_path / "dst")
    env = run_cli("meta", "import", "--pack", pack, "--root", dst, "--json").envelope()
    assert env["ok"] is True and env["result"]["count"] == 1
    assert run_cli("meta", "verify", "--root", dst, "--json").envelope()["result"]["ok"] is True


def test_cli_block_render_and_expand(tmp_path):
    spec = _write(tmp_path, "block.json", _block())
    env = run_cli("meta", "block-render", "--spec", spec, "--values", json.dumps({"title": "B", "text": "正文", "source": "访谈"}), "--json").envelope()
    assert env["ok"] is True
    assert "访谈" in env["result"]["md"]

    draft = {
        "schema": "nf-draft/1",
        "id": "d_test",
        "title": "t",
        "lang": "zh",
        "blocks": [{"id": "b_1", "type": "case-card", "title": "B", "text": "正文"}],
        "digest": "0" * 64,
    }
    draft_path = _write(tmp_path, "draft.json", draft)
    reg = str(tmp_path / "reg")
    run_cli("meta", "install", "--kind", "block", "--spec", spec, "--root", reg, "--json")
    env = run_cli("meta", "block-expand", "--draft", draft_path, "--root", reg, "--json").envelope()
    assert env["ok"] is True
    assert all(b["type"] in {"heading", "paragraph"} for b in env["result"]["blocks"])


def test_cli_transform_apply(tmp_path):
    tr = {
        "schema": "nf-transform/1",
        "id": "tr-academic",
        "version": "1.0.0",
        "title": "学术",
        "description": "d",
        "kind": "tone",
        "input": "selection",
        "output": "suggestion",
        "replacements": {"这个事儿": "该事项", "咱们": "我们"},
        "forbid": ["这个事儿", "咱们"],
        "require": ["该事项"],
    }
    spec = _write(tmp_path, "tr.json", tr)
    draft = run_cli("draft", "create", "--title", "稿", "--text", "这个事儿挺好的，咱们得再琢磨。", "--json").envelope()["result"]
    draft_path = _write(tmp_path, "draft.json", draft)
    env = run_cli("meta", "transform-apply", "--spec", spec, "--draft", draft_path, "--block", draft["blocks"][0]["id"], "--apply", "--json").envelope()
    assert env["ok"] is True
    assert "该事项" in env["result"]["draft"]["blocks"][0]["text"]


def test_cli_recipe_outline_layout_eval_policy_tool(tmp_path):
    graph = json.loads((__import__("pathlib").Path(__file__).resolve().parents[2] / "app/fixtures/schema/valid/nf-pipeline-graph/minimal.json").read_text(encoding="utf-8"))
    recipe = {
        "schema": "nf-recipe/1",
        "id": "rcp-demo",
        "version": "1.0.0",
        "title": "t",
        "form": "report",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "0" * 64},
            "graph": {"id": "demo-pipeline", "version": "1.0.0", "digest": "0" * 64},
            "spec": {"id": "spec-demo", "version": "1.0.0", "digest": "0" * 64},
        },
        "output_presets": ["md"],
        "overrides": {"weights": {}, "params": {"tone": "学术"}},
    }
    rp = _write(tmp_path, "recipe.json", recipe)
    gp = _write(tmp_path, "graph.json", graph)
    env = run_cli("meta", "recipe-preview", "--spec", rp, "--graph", gp, "--json").envelope()
    assert env["ok"] is True and env["result"]["plan_digest"]

    grammar = {
        "schema": "nf-outline-grammar/1",
        "id": "ogm-report",
        "version": "1.0.0",
        "title": "t",
        "description": "d",
        "chapter_types": [{"name": "body", "min": 1, "max": 20, "required": True, "keywords": ["节"]}],
        "order": ["body"],
        "bounds": {"min_chapters": 1, "max_chapters": 20, "min_coverage": 80},
    }
    draft = run_cli("draft", "create", "--title", "稿", "--text", "# 一节\n\n内容。\n\n## 二节\n\n内容。", "--json").envelope()["result"]
    op = _write(tmp_path, "grammar.json", grammar)
    dp = _write(tmp_path, "draft.json", draft)
    env = run_cli("meta", "outline-solve", "--spec", op, "--draft", dp, "--json").envelope()
    assert env["ok"] is True and env["result"]["pass"] is True

    layout_spec = {
        "schema": "nf-layout-spec/1",
        "id": "lay-a4",
        "version": "1.0.0",
        "title": "A4",
        "description": "d",
        "page": {"size": "A4"},
        "margins": {"top": 20, "bottom": 20, "left": 18, "right": 18},
        "font": {"family": "Noto Serif CJK SC", "size_pt": 11},
        "line_height": 160,
        "outputs": ["screen", "pdf", "html"],
    }
    lp = _write(tmp_path, "layout.json", layout_spec)
    env = run_cli("meta", "layout-render", "--spec", lp, "--draft", dp, "--format", "print", "--json").envelope()
    assert env["ok"] is True and env["result"]["tree_digest"]

    ev = {
        "schema": "nf-eval/1",
        "id": "eval-x",
        "version": "1.0.0",
        "title": "t",
        "description": "d",
        "tasks": [{"id": "e1", "input": "x", "expected": "好"}],
        "metrics": ["contains"],
        "pass_threshold": 80,
    }
    ep = _write(tmp_path, "eval.json", ev)
    outputs = _write(tmp_path, "outputs.json", {"e1": "好"})
    env = run_cli("meta", "eval-run", "--spec", ep, "--outputs", outputs, "--json").envelope()
    assert env["ok"] is True and env["result"]["score"] == 100

    pol = {
        "schema": "nf-policy/1",
        "id": "pol-pack",
        "version": "1.0.0",
        "title": "t",
        "description": "d",
        "default": "deny",
        "rules": [{"subject": "op", "name": "pack-update", "decision": "deny", "risk": "R2", "scopes": ["pack"]}],
    }
    pp = _write(tmp_path, "policy.json", pol)
    log = tmp_path / "policy.log"
    env = run_cli("meta", "policy-check", "--spec", pp, "--tool", "pack-update", "--ops", "pack-update", "--scopes", "pack", "--risk", "R2", "--log", str(log), "--json").envelope()
    assert env["ok"] is True and env["result"]["decision"] == "deny"
    assert log.is_file()

    tool_spec = {
        "schema": "nf-tool-spec/1",
        "id": "tool-canon",
        "version": "1.0.0",
        "title": "规范",
        "description": "d",
        "ops": ["canonical"],
        "effect": "read",
        "risk": "R0",
        "scopes": ["project", "pack", "export"],
        "reversible": True,
    }
    tp = _write(tmp_path, "tool.json", tool_spec)
    env = run_cli("meta", "tool-run", "--spec", tp, "--input", '{"value":{"b":1,"a":2}}', "--json").envelope()
    assert env["ok"] is True and env["result"]["steps"][0]["result"]["canonical"] == '{"a":2,"b":1}'
