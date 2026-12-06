"""agent：计划检查（不执行工具）。"""

from __future__ import annotations

from pathlib import Path

from ..agent_plan import check
from ..io_utils import read_json
from .common import Outcome, format_human


def _custom_tools(root: str | None) -> dict:
    from ..meta.registry import MetaRegistry

    reg = MetaRegistry(root) if root else MetaRegistry()
    out: dict = {}
    for row in reg.list("tool")["objects"]:
        if not row.get("active"):
            continue
        env = reg.resolve("tool", str(row["id"]))
        out[str(row["id"])] = env.get("spec") or {}
    return out


def cmd_check(args) -> Outcome:
    plan = read_json(Path(args.plan))
    approved = {s for s in (args.approve or "").split(",") if s}
    policy = read_json(Path(args.policy)) if getattr(args, "policy", None) else None
    result = check(
        plan,
        edition=args.edition,
        approved=approved,
        policy=policy,
        custom_tools=_custom_tools(getattr(args, "meta_root", None)),
    )
    human = format_human(
        "Agent 计划检查",
        [
            ("plan", result.get("plan")),
            ("edition", result.get("edition")),
            ("allow", ",".join(result.get("allow") or []) or "-"),
            ("ask", ",".join(result.get("asks") or []) or "-"),
            ("deny", ",".join(result.get("denies") or []) or "-"),
        ],
    )
    return Outcome(result=result, human=human)


def cmd_run(args) -> Outcome:
    from pathlib import Path

    from ..agent_exec import run
    from ..io_utils import read_json

    plan = read_json(Path(args.plan))
    approved = {s for s in (args.approve or "").split(",") if s}
    policy = read_json(Path(args.policy)) if getattr(args, "policy", None) else None
    result = run(
        plan,
        edition=args.edition,
        approved=approved,
        dry_run=args.dry_run,
        policy=policy,
        max_steps=getattr(args, "max_steps", None),
        stop_after=getattr(args, "stop_after", None),
        resume_from=int(getattr(args, "resume_from", 0) or 0),
        custom_tools=_custom_tools(getattr(args, "meta_root", None)),
    )
    human = format_human(
        "Agent 计划执行",
        [
            ("plan", result.get("plan")),
            ("ok", result.get("ok")),
            ("stopped", result.get("stopped") or "-"),
            ("steps", ",".join(f"{s['id']}:{s['status']}" for s in result.get("steps") or [])),
        ],
    )
    return Outcome(result=result, human=human)
