"""确定性规划器（v2 §3.1「先规则后模型」）：关键词 → 固定工具序列。

离线可跑、同输入同计划；LLM 规划只作可选增强（B8），失败回退到这里。
不生成删除等破坏性步骤；计划只是提案，云端/客户端都可编辑。
"""

from __future__ import annotations

from typing import Any

from .agent_policy import DAILY_TOOLS


def tools_for(goal: str) -> list[str] | None:
    lower = goal.lower()

    def has(*words: str) -> bool:
        return any(word in lower for word in words)

    if has("质量", "quality"):
        return ["read_draft", "quality_check"]
    if has("批量", "系列", "series", "跑批"):
        return ["plan_series"]
    if has("导出", "交付", "export", "docx", "markdown", "word", "md"):
        return ["read_draft", "export"]
    if has("翻译", "translate"):
        return ["read_draft", "translate"]
    if has("对比", "diff", "版本差异"):
        return ["read_draft", "diff"]
    if has("大纲", "提纲", "outline"):
        return ["read_draft", "suggest_outline", "apply_outline"]
    if has("缩短", "扩写", "改写", "润色", "重写", "改短", "精简", "rewrite", "shorten", "expand"):
        return ["read_draft", "suggest_text"]
    if has("报告", "起稿", "整理", "report", "draft"):
        return ["read_draft", "suggest_outline", "create_draft", "apply_outline", "assemble", "export"]
    if has("校验", "validate"):
        return ["read_draft", "validate"]
    if has("搜索", "查找", "search", "find"):
        return ["search"]
    return None


def _args_for(tool_id: str, context: dict[str, Any]) -> dict[str, Any]:
    if tool_id not in {
        "read_draft", "edit_block", "apply_suggestion", "apply_outline", "set_meta",
        "validate", "diff", "quality_check", "assemble", "export",
    }:
        return {}
    args: dict[str, Any] = {}
    if context.get("draft_id"):
        args["draft_id"] = context["draft_id"]
    if tool_id == "suggest_text" and context.get("selection"):
        args["selection"] = context["selection"]
    return args


def plan(goal: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    context = context or {}
    clean = goal.strip()
    if not clean:
        return {"kind": "clarify", "question": "你想让我做什么？例如：把这份草稿导出成 docx。", "tools": []}
    tools = tools_for(clean)
    if tools is None:
        return {
            "kind": "clarify",
            "question": "这个目标我还不能确定步骤。是要「整理成报告 / 改写 / 翻译 / 导出 / 查质量」中的哪一种？",
            "tools": [],
        }
    specs = [DAILY_TOOLS[t] for t in tools if t in DAILY_TOOLS]
    scopes = sorted({scope for spec in specs for scope in spec.scopes})
    steps = [
        {
            "id": f"s{index + 1}",
            "tool": spec.name,
            "args": _args_for(spec.name, context),
            "effect": spec.effect,
            "risk": spec.risk,
            "reversible": spec.reversible,
        }
        for index, spec in enumerate(specs)
    ]
    payload: dict[str, Any] = {
        "schema": "nf-agent-plan/1",
        "id": "ap_" + format(abs(hash(clean)) % (16**8), "08x"),
        "goal": clean,
        "mode": "co_pilot",
        "budget": {"max_steps": len(steps), "max_tokens": 20000, "max_seconds": 180},
        "permissions": {"profile": "co_pilot", "scopes": scopes},
        "steps": steps,
        "status": "planned",
    }
    if context:
        payload["context"] = {k: v for k, v in context.items() if v}
    return {"kind": "plan", "plan": payload, "tools": tools}
