"""agent：计划检查（不执行工具）。"""

from __future__ import annotations

from pathlib import Path

from ..agent_plan import check
from ..io_utils import read_json
from .common import Outcome, format_human


def cmd_check(args) -> Outcome:
    plan = read_json(Path(args.plan))
    approved = {s for s in (args.approve or "").split(",") if s}
    result = check(plan, edition=args.edition, approved=approved)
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
