"""Agent 计划检查（白箱）：schema + 权限决策，不执行工具。

执行器后续只消费 decisions：allow 直接跑，ask 等审批，deny 拒绝。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .agent_policy import ALLOW, ASK, DENY, evaluate
from .errors import AppError
from .schemas import validate as validate_schema


@dataclass(frozen=True)
class StepDecision:
    id: str
    tool: str
    risk: str
    decision: str


def check(plan: dict[str, Any], edition: str = "daily", approved: set[str] | None = None) -> dict[str, Any]:
    issues = validate_schema("nf-agent-plan", plan)
    if issues:
        raise AppError("NF-E-002", message=f"计划不满足 nf-agent-plan/1: {issues[0]['message']}", path=issues[0]["path"])
    scopes = tuple((plan.get("permissions") or {}).get("scopes") or ())
    approved = approved or set()
    decisions: list[StepDecision] = []
    for step in plan.get("steps") or []:
        sid = str(step.get("id") or "")
        tool = str(step.get("tool") or "")
        risk = str(step.get("risk") or "")
        decision = evaluate(tool, edition, scopes, approved=sid in approved)
        decisions.append(StepDecision(sid, tool, risk, decision))
    return {
        "schema": "nf-agent-plan-check/1",
        "plan": plan.get("id"),
        "edition": edition,
        "scopes": list(scopes),
        "decisions": [d.__dict__ for d in decisions],
        "asks": [d.id for d in decisions if d.decision == ASK],
        "denies": [d.id for d in decisions if d.decision == DENY],
        "ok": not any(d.decision == DENY for d in decisions),
        "allow": [d.id for d in decisions if d.decision == ALLOW],
    }
