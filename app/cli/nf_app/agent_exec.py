"""Agent 执行器：只执行 allow 的步骤；ask 停等批准；deny 拒绝。

输出 `nf-agent-run/1`（含 `nf-agent-trace/2` 轨迹）：每步 start/call/result 都留事件，
预算超限/未知工具/失败都给出结构化 stopped 值。写操作仍只经既有 core op。
"""

from __future__ import annotations

from typing import Any

from . import core
from .agent_plan import check
from .agent_policy import ALLOW, ASK, DAILY_TOOLS, DENY, pro_tools
from .errors import AppError

HARD_MAX_STEPS = 50


def _tool(name: str, edition: str):
    table = pro_tools() if edition == "pro" else DAILY_TOOLS
    return table.get(name)


def _event(kind: str, at: int, **fields: Any) -> dict[str, Any]:
    event: dict[str, Any] = {"type": kind, "at": at}
    for key, value in fields.items():
        if value is not None:
            event[key] = value
    return event


def _artifacts(result: Any) -> list[str]:
    found: list[str] = []
    if not isinstance(result, dict):
        return found
    files = result.get("files")
    if isinstance(files, list):
        found.extend(f"file:{p}" for p in files if isinstance(p, str))
    if result.get("schema") == "nf-draft/1" and isinstance(result.get("id"), str):
        found.append(f"draft:{result['id']}")
    return found


def _digest_of(plan: dict[str, Any]) -> str:
    return str(core.call_ok("canonical", {"value": plan})["digest"])


def run(
    plan: dict[str, Any],
    edition: str = "daily",
    approved: set[str] | None = None,
    dry_run: bool = False,
    policy: dict[str, Any] | None = None,
    approvals: dict[str, str] | None = None,
    max_steps: int | None = None,
    stop_after: int | None = None,
    resume_from: int = 0,
    custom_tools: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    checked = check(plan, edition=edition, approved=approved, policy=policy, approvals=approvals, custom_tools=custom_tools)
    budget = int((plan.get("budget") or {}).get("max_steps") or HARD_MAX_STEPS)
    limit = max(1, min(max_steps if max_steps is not None else budget, HARD_MAX_STEPS))

    events: list[dict[str, Any]] = [_event("plan_created", 0, detail=str(plan.get("mode") or "co_pilot"))]
    steps_out: list[dict[str, Any]] = []
    artifacts: list[str] = []
    executed = 0
    stopped: str | None = None
    at = 0

    planned = {d["id"]: d for d in checked["decisions"]}
    steps = plan.get("steps") or []

    for index, step in enumerate(steps):
        sid = str(step.get("id") or "")
        tool_name = str(step.get("tool") or "")
        decision = planned.get(sid, {}).get("decision", DENY)
        if index < resume_from:
            steps_out.append({"id": sid, "tool": tool_name, "status": "skipped"})
            continue
        if executed >= limit:
            events.append(_event("error", at, detail=f"超出步数预算 {limit}"))
            stopped = "budget_exceeded"
            break
        at = index * 1000
        if decision == DENY:
            events.append(_event("error", at, step_id=sid, detail="策略拒绝"))
            steps_out.append({"id": sid, "tool": tool_name, "status": "denied"})
            stopped = "denied"
            break
        if decision == ASK:
            events.append(_event("approval", at, step_id=sid, tool=tool_name, detail="required"))
            steps_out.append({"id": sid, "tool": tool_name, "status": "awaiting_approval"})
            stopped = "awaiting_approval"
            break
        events.append(_event("step_start", at, step_id=sid, tool=tool_name))
        events.append(_event("tool_call", at, step_id=sid, tool=tool_name))
        if dry_run:
            events.append(_event("tool_result", at, step_id=sid, tool=tool_name, status="skipped"))
            steps_out.append({"id": sid, "tool": tool_name, "status": "planned"})
            executed += 1
            continue
        custom = (custom_tools or {}).get(tool_name) if _tool(tool_name, edition) is None else None
        tool = _tool(tool_name, edition)
        if custom is None and (tool is None or not tool.ops):
            events.append(_event("error", at, step_id=sid, detail="工具没有可执行的 core op"))
            steps_out.append({"id": sid, "tool": tool_name, "status": "unsupported"})
            stopped = "unsupported"
            break
        step_args = step.get("args") or {}
        results: list[Any] = []
        failure: AppError | None = None
        try:
            if custom is not None:
                from .meta.tool import run as run_custom_tool

                results.append(run_custom_tool(custom, step_args, approved=True))
            else:
                for op in tool.ops:
                    results.append(core.call_ok(op, step_args))
        except AppError as exc:
            failure = exc
        if failure is not None:
            events.append(_event("tool_result", at, step_id=sid, tool=tool_name, status="failed", error=failure.code))
            steps_out.append({"id": sid, "tool": tool_name, "status": "failed", "error": failure.to_error()})
            stopped = "failed"
            break
        events.append(_event("tool_result", at, step_id=sid, tool=tool_name, status="ok"))
        for result in results:
            for artifact in _artifacts(result):
                artifacts.append(artifact)
                events.append(_event("artifact", at, detail=artifact))
        steps_out.append({"id": sid, "tool": tool_name, "status": "done", "results": results})
        executed += 1
        if stop_after is not None and executed >= stop_after:
            stopped = "paused"
            break

    trace = {"schema": "nf-agent-trace/2", "plan_digest": _digest_of(plan), "events": events}
    return {
        "schema": "nf-agent-run/1",
        "plan": plan.get("id"),
        "edition": edition,
        "dry_run": dry_run,
        "steps": steps_out,
        "artifacts": artifacts,
        "trace": trace,
        "stopped": stopped,
        "ok": stopped is None,
    }
