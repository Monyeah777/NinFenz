"""确定性规划器（v2 §3.1「先规则后模型」）：关键词 → 固定工具序列。

离线可跑、同输入同计划；LLM 规划只作可选增强（B8），失败回退到这里。
不生成删除等破坏性步骤；计划只是提案，云端/客户端都可编辑。
"""

from __future__ import annotations

from typing import Any

from .agent_policy import DAILY_TOOLS


def tools_for(goal: str, context: dict[str, Any] | None = None) -> list[str] | None:
    context = context or {}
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
        if context.get("asset_id"):
            return ["read_asset", "suggest_outline", "create_draft", "apply_outline", "assemble", "export"]
        if context.get("draft_id"):
            return ["read_draft", "suggest_outline", "apply_outline", "assemble", "export"]
        return []
    if has("校验", "validate"):
        return ["read_draft", "validate"]
    if has("搜索", "查找", "search", "find"):
        return ["search"]
    return None


def _ref(step_id: str, path: str | None = None) -> dict[str, Any]:
    ref: dict[str, Any] = {"$from_step": step_id}
    if path:
        ref["path"] = path
    return ref


def _args_for(
    tool_id: str,
    context: dict[str, Any],
    anchor_step: str | None,
    read_asset_step: str | None,
    outline_step: str | None,
) -> dict[str, Any]:
    draft_ref: Any = None
    if anchor_step:
        draft_ref = _ref(anchor_step, "id")
    elif context.get("draft_id"):
        draft_ref = context["draft_id"]
    args: dict[str, Any] = {}
    if tool_id == "read_draft" and context.get("draft_id"):
        args["draft_id"] = context["draft_id"]
    elif tool_id == "read_asset" and context.get("asset_id"):
        args["asset_id"] = context["asset_id"]
    elif tool_id == "suggest_outline":
        if context.get("asset_id"):
            args["asset_id"] = context["asset_id"]
        elif context.get("draft_id"):
            args["draft_id"] = context["draft_id"]
    elif tool_id == "create_draft":
        args["title"] = context.get("project_id") or "Agent 草稿"
        if read_asset_step:
            args["text"] = _ref(read_asset_step, "text")
    elif tool_id == "apply_outline":
        if draft_ref:
            args["draft_id"] = draft_ref
        if outline_step:
            args["outline"] = _ref(outline_step, "outline")
    elif tool_id in {"assemble", "export", "validate", "quality_check", "diff"}:
        if draft_ref:
            args["draft_id"] = draft_ref
    elif tool_id in {"edit_block", "apply_suggestion", "set_meta"} and context.get("draft_id"):
        args["draft_id"] = context["draft_id"]
    elif tool_id == "suggest_text":
        if context.get("draft_id"):
            args["draft_id"] = context["draft_id"]
        if context.get("selection"):
            args["selection"] = context["selection"]
    return args


def plan(goal: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    context = context or {}
    clean = goal.strip()
    if not clean:
        return {"kind": "clarify", "question": "你想让我做什么？例如：把这份草稿导出成 docx。", "tools": []}
    tools = tools_for(clean, context)
    if tools == []:
        return {"kind": "clarify", "question": "先选一份草稿或素材，我才能起稿成报告。", "tools": []}
    if tools is None:
        return {
            "kind": "clarify",
            "question": "这个目标我还不能确定步骤。是要「整理成报告 / 改写 / 翻译 / 导出 / 查质量」中的哪一种？",
            "tools": [],
        }
    specs = [DAILY_TOOLS[t] for t in tools if t in DAILY_TOOLS]
    scopes = sorted({scope for spec in specs for scope in spec.scopes})
    step_ids = [f"s{index + 1}" for index in range(len(specs))]

    def id_of(tool_name: str) -> str | None:
        index = next((i for i, spec in enumerate(specs) if spec.name == tool_name), None)
        return step_ids[index] if index is not None else None

    anchor_step = id_of("create_draft")
    read_asset_step = id_of("read_asset")
    outline_step = id_of("suggest_outline")
    steps = [
        {
            "id": step_ids[index],
            "tool": spec.name,
            "args": _args_for(spec.name, context, anchor_step, read_asset_step, outline_step),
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
