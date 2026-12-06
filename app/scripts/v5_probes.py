#!/usr/bin/env python3
"""v5 元能力册的可复跑探针（单一实现，pytest 与验收脚本共用）。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v5-元能力册-2026-12-02.md`。
每条探针只经本仓 Python 编译器 + 真实 release core 的既有 op（suggestion-apply /
draft-create / recipe-compile / outline-suggest / outline-apply），不联网、不 mock。
Kotlin/Compose 消费面由 JVM 单测守，本模块不冒充。

跑：python app/scripts/v5_probes.py
被 pytest：app/tests/test_v5_meta_probes.py 直接导入 PROBES。
"""

from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
import sys

sys.path.insert(0, str(ROOT / "app" / "cli"))

from nf_app import core  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
from nf_app.meta import block, eval as eval_mod, layout, outline, policy, recipe, skill, tool, transform  # noqa: E402
from nf_app.meta.core import compile_meta  # noqa: E402
from nf_app.meta.registry import MetaRegistry  # noqa: E402


def _draft(text: str, title: str = "探针稿") -> dict:
    return core.call_ok("draft-create", {"title": title, "text": text})


def _block_spec(version: str = "1.0.0") -> dict:
    return {
        "schema": "nf-block-spec/1",
        "id": "blk-case-card",
        "version": version,
        "title": "案例卡",
        "description": "标题 + 正文 + 来源",
        "type": "case-card",
        "template": "## {{title}}\n\n{{text}}",
        "fields": [{"name": "source", "label": "来源", "type": "text", "required": False}],
        "sample": {"title": "案例 A", "text": "正文示例", "source": "访谈"},
        "exports": {
            "md": "## {{title}}\n\n{{text}}\n\n> 来源：{{source}}\n",
            "html": "<section><h2>{{title}}</h2><p>{{text}}</p></section>",
            "docx": "{{title}}\n{{text}}",
        },
        "render": {"engine": "mustache-lite", "html_escape": True},
    }


def _transform_spec(version: str = "1.0.0") -> dict:
    return {
        "schema": "nf-transform/1",
        "id": "tr-academic",
        "version": version,
        "title": "学术语气",
        "description": "术语替换 + 句长约束",
        "kind": "tone",
        "input": "selection",
        "output": "suggestion",
        "replacements": {"这个事儿": "该事项", "挺好的": "较为妥当", "咱们": "我们", "琢磨": "研究"},
        "forbid": ["这个事儿", "咱们", "琢磨"],
        "require": ["该事项"],
        "max_sentence_chars": 40,
    }


def _graph() -> dict:
    return json.loads((ROOT / "app/fixtures/schema/valid/nf-pipeline-graph/minimal.json").read_text(encoding="utf-8"))


def _recipe(tone: str) -> dict:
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


def _grammar() -> dict:
    return {
        "schema": "nf-outline-grammar/1",
        "id": "ogm-report",
        "version": "1.0.0",
        "title": "报告语法",
        "description": "开篇/正文/结论",
        "chapter_types": [
            {"name": "intro", "label": "开篇", "min": 1, "max": 2, "required": True, "keywords": ["开篇", "背景"]},
            {"name": "body", "label": "正文", "min": 2, "max": 20, "required": True, "keywords": ["方法", "结论"]},
        ],
        "order": ["intro", "body"],
        "bounds": {"min_chapters": 3, "max_chapters": 20, "min_coverage": 80},
    }


def _layout_spec() -> dict:
    return {
        "schema": "nf-layout-spec/1",
        "id": "lay-report",
        "version": "1.0.0",
        "title": "报告版式",
        "description": "A4 中文",
        "page": {"size": "A4"},
        "margins": {"top": 20, "bottom": 20, "left": 18, "right": 18},
        "font": {"family": "Noto Serif CJK SC", "size_pt": 11},
        "line_height": 160,
        "toc": True,
        "flow": {"widow_orphan": True, "justify": True},
        "cjk": {"line_break": "strict", "font_fallback": ["Noto Serif CJK SC"]},
        "outputs": ["screen", "pdf", "html"],
    }


def _tool_spec() -> dict:
    return {
        "schema": "nf-tool-spec/1",
        "id": "tool-canon",
        "version": "1.0.0",
        "title": "规范输出",
        "description": "组合 canonical op",
        "ops": ["canonical"],
        "effect": "read",
        "risk": "R0",
        "scopes": ["project", "pack", "export"],
        "reversible": True,
    }


def _skill_spec() -> dict:
    return {
        "schema": "nf-skill/1",
        "id": "skl-weekly",
        "version": "1.0.0",
        "title": "周报 Skill",
        "description": "prompt + 白名单 + 输出 schema",
        "prompt": "读取草稿并生成周报，只输出 JSON。",
        "tools": ["canonical"],
        "output_schema": {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}},
        "eval": "eval-academic",
    }


def _eval_spec(n: int = 20) -> dict:
    return {
        "schema": "nf-eval/1",
        "id": "eval-academic",
        "version": "1.0.0",
        "title": "学术语气评估",
        "description": "20 条术语样例",
        "tasks": [{"id": f"e{i + 1}", "input": f"样本 {i + 1}", "expected": "该事项"} for i in range(n)],
        "metrics": ["contains"],
        "pass_threshold": 80,
        "baseline": "eval-academic@1.0.0",
    }


def _policy_spec() -> dict:
    return {
        "schema": "nf-policy/1",
        "id": "pol-pack",
        "version": "1.0.0",
        "title": "Pack 写保护",
        "description": "拒绝写 packs/",
        "default": "deny",
        "rules": [{"subject": "op", "name": "pack-update", "decision": "deny", "risk": "R2", "scopes": ["pack"], "priority": 80}],
    }


# ---------------------------------------------------------------- 10 条探针

def probe_block_sdk() -> dict:
    env = compile_meta("block", _block_spec())
    assert env["compiled"]["preview"]["md"].startswith("## 案例 A")
    rendered = block.render(_block_spec(), {"title": "案例 B", "text": "正文", "source": "访谈"})
    assert "案例 B" in rendered["md"] and "访谈" in rendered["md"]
    blocks = block.to_blocks(_block_spec(), {"title": "案例 C", "text": "第一段\n\n第二段", "source": "x"})
    assert [b["type"] for b in blocks][:2] == ["heading", "paragraph"]
    with tempfile.TemporaryDirectory() as tmp:
        reg = MetaRegistry(Path(tmp) / "reg")
        reg.install("block", _block_spec("1.0.0"))
        reg.install("block", _block_spec("1.1.0"))
        assert reg.rollback("block", "blk-case-card")["version"] == "1.0.0"
        assert reg.verify()["ok"] is True
    return {"preview": env["compiled"]["preview"]["md"][:40], "blocks": len(blocks), "docx": True, "versions": 2}


def probe_transform_dsl() -> dict:
    draft = _draft("这个事儿挺好的，但是我觉得吧，咱们得再琢磨琢磨。")
    block_id = draft["blocks"][0]["id"]
    out = transform.apply_to_draft(_transform_spec(), draft, block_id, apply=True)
    assert out["result"]["ok"] is True
    text = next(b["text"] for b in out["draft"]["blocks"] if b["id"] == block_id)
    assert "该事项" in text and "这个事儿" not in text
    second = _draft("咱们这个事儿得再琢磨。")
    sec_block = second["blocks"][0]["id"]
    out2 = transform.apply_to_draft(_transform_spec(), second, sec_block, apply=True)
    assert "该事项" in out2["draft"]["blocks"][0]["text"]
    env = compile_meta("transform", _transform_spec())
    assert env["compiled"]["mode"] == "rules"
    assert "--- before" in env["compiled"]["preview"]["diff"]
    return {"first": text[:30], "second": out2["draft"]["blocks"][0]["text"][:30], "mode": "rules"}


def probe_recipe_plan() -> dict:
    graph = _graph()
    a = recipe.preview(_recipe("学术"), graph)
    b = recipe.preview(_recipe("冷静"), graph)
    assert a["plan_digest"] != b["plan_digest"]
    assert recipe.preview(_recipe("学术"), graph)["plan_digest"] == a["plan_digest"]
    ab = recipe.ab(_recipe("学术"), _recipe("冷静"), graph)
    assert ab["same_plan"] is False
    env = compile_meta("recipe", _recipe("学术"))
    assert env["compiled"]["params_keys"] == ["tone"]
    return {"plan": a["plan_digest"][:12], "steps": len(a["steps"]), "params_effect": True}


def probe_outline_grammar() -> dict:
    entries = ["# 开篇\n\n引入。"]
    for i in range(1, 9):
        entries.append(f"## 第{i}节\n\n正文内容 {i}。")
    entries.append("## 结论\n\n收束。")
    draft = _draft("\n\n".join(entries))
    result = outline.solve(_grammar(), draft)
    best = result["candidates"][0]
    assert best["score"]["coverage"] >= 80
    assert len(best["chapters"]) >= 3
    applied = outline.apply(_grammar(), draft, best)
    assert len(applied.get("outline") or []) == len([c for c in best["chapters"] if c.get("block_ids")])
    return {"coverage": best["score"]["coverage"], "chapters": len(best["chapters"]), "applied": len(applied["outline"])}


def probe_layout_renderer() -> dict:
    env = compile_meta("layout", _layout_spec())
    blocks = [
        {"id": "b_01", "type": "heading", "text": "标题", "level": 1},
        {"id": "b_02", "type": "paragraph", "text": "中文正文，不能出现方块。"},
    ]
    tree = layout.tree(env, blocks, title="报告")
    plan = layout.print_plan(tree)
    assert plan["tree_digest"] == tree["tree_digest"]
    page = layout.html(tree)
    assert "size: 210mm 297mm" in page and "line-break: strict" in page
    assert "中文正文" in page
    return {"tree": tree["tree_digest"][:12], "nodes": len(tree["nodes"]), "same_digest": True}


def probe_tool_builder() -> dict:
    env = compile_meta("tool", _tool_spec())
    assert env["compiled"]["derived_risk"] == "R0"
    bad = _tool_spec()
    bad["ops"] = ["pack-update"]
    bad["risk"] = "R0"
    bad["effect"] = "read"
    try:
        compile_meta("tool", bad)
        raise AssertionError("自报低风险应被拒")
    except AppError as exc:
        assert "低于 ops 派生风险" in (exc.message or "")
    dry = tool.dry_run(_tool_spec(), {"value": {"b": 1, "a": 2}})
    assert dry["allow"] is True
    run = tool.run(_tool_spec(), {"value": {"b": 1, "a": 2}})
    assert run["steps"][0]["result"]["canonical"] == '{"a":2,"b":1}'
    from nf_app.agent_exec import run as agent_run
    from nf_app.agent_plan import check as agent_check

    plan = {
        "schema": "nf-agent-plan/1", "id": "ap_meta", "goal": "g", "mode": "co_pilot",
        "steps": [{"id": "s1", "tool": "tool-canon", "args": {"value": {"b": 1, "a": 2}}, "effect": "read", "risk": "R0", "reversible": True}],
        "budget": {"max_steps": 10, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": ["project", "pack", "export"]},
        "status": "planned",
    }
    custom = {"tool-canon": _tool_spec()}
    assert agent_check(plan, edition="pro", custom_tools=custom)["allow"] == ["s1"]
    executed = agent_run(plan, edition="pro", custom_tools=custom)
    assert executed["steps"][0]["status"] == "done"
    assert agent_check(plan, edition="daily", custom_tools=custom)["denies"] == ["s1"]
    return {"risk": env["compiled"]["derived_risk"], "steps": len(run["steps"]), "agent": True}


def probe_prompt_skill() -> dict:
    env = compile_meta("skill", _skill_spec())
    assert env["compiled"]["tool_count"] == 1
    assert skill.check_output(_skill_spec(), {"summary": "完成"})["ok"] is True
    assert skill.check_output(_skill_spec(), {})["ok"] is False
    out_a = {f"e{i}": "该事项" for i in range(1, 21)}
    out_b = {f"e{i}": "这个事儿" for i in range(1, 21)}
    a = eval_mod.run(_eval_spec(), out_a)
    b = eval_mod.run(_eval_spec(), out_b)
    ab = skill.ab(_skill_spec(), _skill_spec(), _eval_spec(), out_a, out_b)
    assert ab["compare"]["delta"] < 0
    assert ab["decision"]["action"] == "rollback"
    assert a["score"] > b["score"]
    return {"tools": env["compiled"]["tool_count"], "score": a["score"], "delta": ab["compare"]["delta"]}


def probe_registry_pack() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        src = MetaRegistry(Path(tmp) / "src")
        src.install("block", _block_spec("1.0.0"))
        src.install("block", _block_spec("1.1.0"))
        src.install("transform", _transform_spec())
        src.install("policy", _policy_spec())
        pack = src.export_pack("mpk-demo")
        assert len(pack["items"]) == 4
        dst = MetaRegistry(Path(tmp) / "dst")
        imported = dst.import_pack(pack)
        assert imported["count"] == 4
        assert dst.verify()["ok"] is True
        tampered = json.loads(json.dumps(pack))
        tampered["items"][0]["spec"]["title"] = "被改过"
        try:
            dst.import_pack(tampered)
            raise AssertionError("篡改 pack 应被拒")
        except AppError as exc:
            assert exc.code == "NF-E-003"
    return {"items": 4, "imported": 4, "tamper_rejected": True}


def probe_eval_harness() -> dict:
    good = eval_mod.run(_eval_spec(), lambda t: "该事项已处理。")
    bad = eval_mod.run(_eval_spec(), lambda t: "这个事儿")
    assert good["score"] == 100 and good["pass"] is True
    assert bad["score"] == 0 and bad["pass"] is False
    decision = eval_mod.decide(bad, good)
    assert decision["action"] == "rollback"
    assert eval_mod.run(_eval_spec(), lambda t: "该事项已处理。")["score"] == good["score"]
    return {"good": good["score"], "bad": bad["score"], "action": decision["action"], "tasks": 20}


def probe_policy_kernel() -> dict:
    denied = policy.apply_policy("allow", _policy_spec(), tool="pack-update", ops=["pack-update"], scopes=["pack"], risk="R2")
    assert denied["decision"] == "deny" and denied["rule_id"]
    widened = policy.apply_policy("deny", {**_policy_spec(), "rules": [{**_policy_spec()["rules"][0], "decision": "allow"}]},
                                  tool="pack-update", ops=["pack-update"], scopes=["pack"], risk="R2")
    assert widened["decision"] == "deny"
    bad = _policy_spec()
    bad["rules"].append({**bad["rules"][0], "decision": "allow"})
    try:
        compile_meta("policy", bad)
        raise AssertionError("同优先级冲突应被拒")
    except AppError as exc:
        assert "策略冲突" in (exc.message or "")
    with tempfile.TemporaryDirectory() as tmp:
        path = policy.log(Path(tmp) / "p.log", denied)
        assert path.is_file()
    return {"decision": denied["decision"], "rule": denied["rule_id"], "conflict_rejected": True}


PROBES = {
    "block_sdk": probe_block_sdk,
    "transform_dsl": probe_transform_dsl,
    "recipe_plan": probe_recipe_plan,
    "outline_grammar": probe_outline_grammar,
    "layout_renderer": probe_layout_renderer,
    "tool_builder": probe_tool_builder,
    "prompt_skill": probe_prompt_skill,
    "registry_pack": probe_registry_pack,
    "eval_harness": probe_eval_harness,
    "policy_kernel": probe_policy_kernel,
}


def main() -> int:
    failed = 0
    for name, fn in PROBES.items():
        try:
            detail = fn()
            print(f"PASS {name}: {json.dumps(detail, ensure_ascii=False)}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"{len(PROBES) - failed}/{len(PROBES)} probes passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
