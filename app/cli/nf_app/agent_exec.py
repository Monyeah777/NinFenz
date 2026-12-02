"""Agent 执行器骨架：只执行 allow 的步骤；ask 停等批准；deny 拒绝。

当前只执行有 op 映射的工具（core op）；本地 UI/索引工具（如 read_draft）
返回 unsupported，等 Android/控制面接入。
"""

from __future__ import annotations

from typing import Any

from . import core
from .agent_plan import check
from .agent_policy import ALLOW, ASK, DAILY_TOOLS, DENY, pro_tools
from .errors import AppError


def _tool(name: str, edition: str):
    table = pro_tools() if edition == "pro" else DAILY_TOOLS
    return table.get(name)


def run(plan: dict[str, Any], edition: str = "daily", approved: set[str] | None = None, dry_run: bool = False, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    checked = check(plan, edition=edition, approved=approved, policy=policy)
    trace: list[dict[str, Any]] = []
    stopped: str | None = None
    for d in checked["decisions"]:
        sid = d["id"]
        decision = d["decision"]
        if decision == DENY:
            trace.append({"id": sid, "tool": d["tool"], "status": "denied"})
            stopped = "denied"
            break
        if decision == ASK:
            trace.append({"id": sid, "tool": d["tool"], "status": "awaiting_approval"})
            stopped = "awaiting_approval"
            break
        if dry_run:
            trace.append({"id": sid, "tool": d["tool"], "status": "planned"})
            continue
        tool = _tool(d["tool"], edition)
        if tool is None or not tool.ops:
            trace.append({"id": sid, "tool": d["tool"], "status": "unsupported"})
            stopped = "unsupported"
            break
        step = next((s for s in plan.get("steps") or [] if s.get("id") == sid), {})
        args = step.get("args") or {}
        results = []
        try:
            for op in tool.ops:
                results.append(core.call_ok(op, args))
        except AppError as exc:
            trace.append({"id": sid, "tool": d["tool"], "status": "failed", "error": exc.to_error()})
            stopped = "failed"
            break
        trace.append({"id": sid, "tool": d["tool"], "status": "done", "results": results})
    return {
        "schema": "nf-agent-run/1",
        "plan": plan.get("id"),
        "edition": edition,
        "dry_run": dry_run,
        "steps": trace,
        "stopped": stopped,
        "ok": stopped is None,
    }
