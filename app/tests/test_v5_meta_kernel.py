"""v5 元能力：recipe/outline/layout/tool/policy/eval/skill 的行为测试。"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from nf_app import core as nf_core
from nf_app.errors import AppError
from nf_app.meta import eval as eval_mod
from nf_app.meta import layout, outline, policy, recipe, skill, tool
from nf_app.meta.core import compile_meta

ROOT = Path(__file__).resolve().parents[2]


def _graph() -> dict:
    return json.load(io.open(ROOT / "app/fixtures/schema/valid/nf-pipeline-graph/minimal.json", encoding="utf-8"))


def _recipe(tone: str = "学术") -> dict:
    return {
        "schema": "nf-recipe/1",
        "id": "rcp-demo",
        "version": "1.0.0",
        "title": "演示配方",
        "form": "report",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "0" * 64},
            "graph": {"id": "demo-pipeline", "version": "1.0.0", "digest": "0" * 64},
            "spec": {"id": "spec-demo", "version": "1.0.0", "digest": "0" * 64},
        },
        "output_presets": ["report-md"],
        "overrides": {"weights": {}, "params": {"tone": tone}},
    }


def test_recipe_params_change_plan_digest_and_ab() -> None:
    graph = _graph()
    a = recipe.preview(_recipe("学术"), graph)
    b = recipe.preview(_recipe("冷静"), graph)
    assert a["plan_digest"] != b["plan_digest"]
    ab = recipe.ab(_recipe("学术"), _recipe("冷静"), graph)
    assert ab["same_plan"] is False
    # 同输入稳定
    assert recipe.preview(_recipe("学术"), graph)["plan_digest"] == a["plan_digest"]


def _draft(entries: list[str]) -> dict:
    return nf_core.call_ok("draft-create", {"title": "大纲稿", "text": "\n\n".join(entries)})


def _grammar() -> dict:
    return {
        "schema": "nf-outline-grammar/1",
        "id": "ogm-report",
        "version": "1.0.0",
        "title": "报告语法",
        "description": "开篇/正文/附录",
        "chapter_types": [
            {"name": "intro", "label": "开篇", "min": 1, "max": 2, "required": True, "keywords": ["开篇", "背景"]},
            {"name": "body", "label": "正文", "min": 2, "max": 20, "required": True, "keywords": ["方法", "结论"]},
            {"name": "appendix", "label": "附录", "min": 0, "max": 2, "required": False, "keywords": ["附录"]},
        ],
        "order": ["intro", "body", "appendix"],
        "bounds": {"min_chapters": 3, "max_chapters": 20, "min_coverage": 80},
    }


def test_outline_solve_ten_chapters_and_apply() -> None:
    entries = ["# 开篇\n\n引入。"]
    for i in range(1, 9):
        entries.append(f"## 第{i}节\n\n正文内容 {i}。")
    entries.append("## 结论\n\n收束。")
    draft = _draft(entries)
    result = outline.solve(_grammar(), draft)
    best = result["candidates"][0]
    assert best["score"]["coverage"] >= 80
    assert result["pass"] is True
    assert len(best["chapters"]) >= 3
    applied = outline.apply(_grammar(), draft, best)
    assert applied["schema"] == "nf-draft/1"
    assert len(applied.get("outline") or []) == len([c for c in best["chapters"] if c.get("block_ids")])


def _layout() -> dict:
    return {
        "schema": "nf-layout-spec/1",
        "id": "lay-report",
        "version": "1.0.0",
        "title": "报告版式",
        "description": "A4 中文报告",
        "page": {"size": "A4"},
        "margins": {"top": 20, "bottom": 20, "left": 18, "right": 18},
        "font": {"family": "Noto Serif CJK SC", "size_pt": 11},
        "line_height": 160,
        "toc": True,
        "flow": {"widow_orphan": True, "justify": True},
        "cjk": {"line_break": "strict", "font_fallback": ["Noto Serif CJK SC"]},
        "outputs": ["screen", "pdf", "html"],
    }


def test_layout_tree_is_same_source_for_screen_and_print() -> None:
    env = compile_meta("layout", _layout())
    blocks = [
        {"id": "b_01", "type": "heading", "text": "标题", "level": 1},
        {"id": "b_02", "type": "paragraph", "text": "正文内容。"},
    ]
    tree = layout.tree(env, blocks, title="报告")
    plan = layout.print_plan(tree)
    assert plan["tree_digest"] == tree["tree_digest"]
    assert plan["blocks"] == tree["nodes"]
    page = layout.html(tree)
    assert "size: 210mm 297mm" in page
    assert "line-break: strict" in page
    assert "正文内容。" in page


def _tool() -> dict:
    return {
        "schema": "nf-tool-spec/1",
        "id": "tool-weekly",
        "version": "1.0.0",
        "title": "周报生成",
        "description": "读→写→导出",
        "ops": ["canonical"],
        "effect": "read",
        "risk": "R0",
        "scopes": ["project", "pack", "export"],
        "reversible": True,
    }


def test_tool_derives_risk_and_rejects_self_downgrade() -> None:
    env = compile_meta("tool", _tool())
    assert env["compiled"]["derived_risk"] == "R0"
    bad = _tool()
    bad["ops"] = ["pack-update"]
    bad["effect"] = "read"
    bad["risk"] = "R0"
    with pytest.raises(AppError) as exc:
        compile_meta("tool", bad)
    assert "低于 ops 派生风险" in (exc.value.message or "")


def test_tool_run_and_dry_run() -> None:
    dry = tool.dry_run(_tool(), {"value": {"b": 1, "a": 2}})
    assert dry["allow"] is True and dry["denied"] is False
    out = tool.run(_tool(), {"value": {"b": 1, "a": 2}})
    assert out["ok"] is True
    assert out["steps"][0]["result"]["canonical"] == '{"a":2,"b":1}'


def _policy(decision: str = "deny") -> dict:
    return {
        "schema": "nf-policy/1",
        "id": "pol-pack",
        "version": "1.0.0",
        "title": "Pack 写保护",
        "description": "拒绝写 packs/",
        "default": "deny",
        "rules": [
            {"subject": "op", "name": "pack-update", "decision": decision, "risk": "R2", "scopes": ["pack"], "priority": 80}
        ],
    }


def test_policy_deny_and_no_widening() -> None:
    base = policy.apply_policy("allow", _policy("deny"), tool="pack-update", ops=["pack-update"], scopes=["pack"], risk="R2")
    assert base["decision"] == "deny"
    assert base["rule_id"]
    widened = policy.apply_policy("deny", _policy("allow"), tool="pack-update", ops=["pack-update"], scopes=["pack"], risk="R2")
    assert widened["decision"] == "deny"


def test_policy_conflict_and_log(tmp_path) -> None:
    bad = _policy("deny")
    bad["rules"].append({"subject": "op", "name": "pack-update", "decision": "allow", "risk": "R2", "scopes": ["pack"], "priority": 80})
    with pytest.raises(AppError) as exc:
        compile_meta("policy", bad)
    assert "策略冲突" in (exc.value.message or "")
    row = policy.check(_policy("deny"), tool="pack-update", ops=["pack-update"], scopes=["pack"], risk="R2")
    path = policy.log(tmp_path / "policy.log", row)
    assert path.is_file() and '"decision": "deny"' in path.read_text(encoding="utf-8")


def _eval(n: int = 20) -> dict:
    return {
        "schema": "nf-eval/1",
        "id": "eval-academic",
        "version": "1.0.0",
        "title": "学术语气评估",
        "description": "20 条术语/句长样例",
        "tasks": [{"id": f"e{i + 1}", "input": f"样本 {i + 1}", "expected": "该事项"} for i in range(n)],
        "metrics": ["contains"],
        "pass_threshold": 80,
        "baseline": "eval-academic@1.0.0",
    }


def test_eval_20_tasks_and_baseline_decide() -> None:
    spec = _eval()
    good = eval_mod.run(spec, lambda t: "该事项已处理。" if "样本" in t["input"] else "该事项")
    assert good["score"] == 100 and good["pass"] is True
    bad = eval_mod.run(spec, lambda t: "这个事儿")
    assert bad["score"] == 0 and bad["pass"] is False
    decision = eval_mod.decide(bad, good)
    assert decision["action"] == "rollback"
    assert decision["delta"] < 0


def _skill() -> dict:
    return {
        "schema": "nf-skill/1",
        "id": "skl-weekly",
        "version": "1.0.0",
        "title": "周报 Skill",
        "description": "读草稿 + 输出 schema",
        "prompt": "读取草稿并生成周报，只输出 JSON。",
        "tools": ["canonical"],
        "output_schema": {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}},
        "eval": "eval-academic",
    }


def test_skill_compile_and_output_schema() -> None:
    env = compile_meta("skill", _skill())
    assert env["compiled"]["tool_count"] == 1
    assert skill.check_output(_skill(), {"summary": "完成"})["ok"] is True
    assert skill.check_output(_skill(), {})["ok"] is False
    bad = _skill()
    bad["tools"] = ["no-such-tool"]
    with pytest.raises(AppError) as exc:
        compile_meta("skill", bad)
    assert exc.value.code == "NF-E-002"
