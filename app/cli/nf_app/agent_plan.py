"""Agent 计划检查（白箱）：schema + 权限决策，不执行工具。

执行器后续只消费 decisions：allow 直接跑，ask 等审批，deny 拒绝。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .agent_policy import ALLOW, ASK, DAILY_TOOLS, DENY, evaluate, pro_tools
from .meta.policy import apply_policy
from .errors import AppError
from .schemas import validate as validate_schema


@dataclass(frozen=True)
class StepDecision:
    id: str
    tool: str
    risk: str
    decision: str
    reason: str


def _policy_override(
    decision: str,
    tool: str,
    policy: dict[str, Any] | None,
    *,
    ops: list[str] | None = None,
    scopes: tuple[str, ...] = (),
    risk: str = "R0",
) -> tuple[str, str | None]:
    """策略只能收紧：DENY 不加宽；ASK 不被 allow 绕过。返回 (decision, rule_id)。"""
    if not policy:
        return decision, None
    applied = apply_policy(decision, policy, tool=tool, ops=ops or [], scopes=list(scopes), risk=risk)
    return str(applied["decision"]), applied.get("rule_id")


def _spec(tool: str, edition: str):
    table = pro_tools() if edition == "pro" else DAILY_TOOLS
    return table.get(tool)


def _reason(tool: str, edition: str, scopes: tuple[str, ...], profile: str, decision: str) -> str:
    spec = _spec(tool, edition)
    if spec is None:
        return "未知工具"
    if spec.scopes and not set(spec.scopes).issubset(set(scopes)):
        return f"超出权限范围（需要 {'/'.join(spec.scopes)}）"
    if profile == "suggest" and spec.effect != "read":
        return "Suggest 模式只读"
    if spec.default == DENY:
        return "工具默认拒绝，需显式开启"
    if spec.default == ASK and decision == ASK:
        return f"需要审批（{spec.risk}）"
    return "允许" if decision == ALLOW else "拒绝"


def check(
    plan: dict[str, Any],
    edition: str = "daily",
    approved: set[str] | None = None,
    policy: dict[str, Any] | None = None,
    approvals: dict[str, str] | None = None,
    custom_tools: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    issues = validate_schema("nf-agent-plan", plan)
    if issues:
        raise AppError("NF-E-002", message=f"计划不满足 nf-agent-plan/1: {issues[0]['message']}", path=issues[0]["path"])
    scopes = tuple((plan.get("permissions") or {}).get("scopes") or ())
    profile = str(plan.get("mode") or "co_pilot")
    approved = approved or set()
    approvals = approvals or {}
    custom_tools = custom_tools or {}
    decisions: list[StepDecision] = []
    for step in plan.get("steps") or []:
        sid = str(step.get("id") or "")
        tool = str(step.get("tool") or "")
        risk = str(step.get("risk") or "")
        spec = _spec(tool, edition)
        custom = custom_tools.get(tool) if spec is None else None
        if custom is not None:
            from .meta.tool import compile as compile_tool
            from .meta.tool import evaluate_spec

            compiled_tool = compile_tool(custom)
            decision, why = evaluate_spec(
                custom,
                edition=edition,
                scopes=scopes,
                approved=sid in approved or approvals.get(tool) in ("once", "session", "always"),
            )
            reason = f"自定义工具：{why}"
            policy_ops = [str(step.get("op")) for step in compiled_tool["steps"]]
            policy_risk = risk or compiled_tool["derived_risk"]
        else:
            decision = evaluate(
                tool,
                edition,
                scopes,
                approved=sid in approved,
                profile=profile,
                approval=approvals.get(tool),
            )
            reason = _reason(tool, edition, scopes, profile, decision)
            policy_ops = list(spec.ops) if spec else []
            policy_risk = risk or (spec.risk if spec else "R0")
        decision, rule_id = _policy_override(
            decision, tool, policy,
            ops=policy_ops,
            scopes=scopes,
            risk=policy_risk,
        )
        if rule_id:
            reason = f"{reason}；命中策略 {rule_id}"
        decisions.append(StepDecision(sid, tool, risk, decision, reason))
    return {
        "schema": "nf-agent-plan-check/1",
        "plan": plan.get("id"),
        "edition": edition,
        "profile": profile,
        "scopes": list(scopes),
        "decisions": [d.__dict__ for d in decisions],
        "asks": [d.id for d in decisions if d.decision == ASK],
        "denies": [d.id for d in decisions if d.decision == DENY],
        "ok": not any(d.decision == DENY for d in decisions),
        "allow": [d.id for d in decisions if d.decision == ALLOW],
    }
