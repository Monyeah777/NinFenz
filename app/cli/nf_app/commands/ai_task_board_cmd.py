"""V7-53 AI 任务计划板 CLI：nf ai-task-board derive|show|list|blockers|start|complete|fail|retry|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import ai_task_board as atb
from ..errors import AppError
from .common import Outcome

NL = chr(10)


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _summary_line(s: dict) -> str:
    return "汇总：todo=%d ready=%d running=%d done=%d failed=%d blocked=%d" % (s.get("todo", 0), s.get("ready", 0), s.get("running", 0), s.get("done", 0), s.get("failed", 0), s.get("blocked", 0))


def _render_verify(res: dict) -> str:
    lines = ["AI 任务计划板 verify " + str(res.get("board_path") or "") + " · state=" + str(res.get("state")) + " · valid=" + ("true" if res.get("valid") else "false"),
             _summary_line(res.get("summary") or {}),
             "checks: " + ", ".join(k + "=" + ("ok" if v else "fail") for k, v in res.get("checks", {}).items()),
             "counts: tasks=%d history=%d candidates_checked=%d" % (res.get("counts", {}).get("tasks", 0), res.get("counts", {}).get("history", 0), res.get("counts", {}).get("candidates_checked", 0))]
    issues = res.get("issues") or []
    if issues:
        lines.append("issues %d 条：" % len(issues))
        for it in issues[:20]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    else:
        lines.append("完整性 / 生产单 / 槽位 / 历史 / 结果候选区全部一致。")
    return NL.join(lines)


def _render_list(res: dict) -> str:
    lines = ["AI 任务计划板列表 · count=%d · root=%s" % (res.get("count", 0), res.get("root"))]
    for b in res.get("boards") or []:
        s = b.get("summary") or {}
        lines.append("- " + str(b.get("board_id")) + " [" + str(b.get("state")) + "] order=" + str(b.get("order_id")) + " tasks=" + str(b.get("task_count")) + " issues=" + str(b.get("issues_count")) + " · " + _summary_line(s))
    if not res.get("boards"):
        lines.append("（空：尚无 ai-task-boards/*.json）")
    return NL.join(lines)


def _finish(res: dict, human: str, *, verify: bool = False) -> Outcome:
    state = res.get("state")
    if state == "invalid":
        issues = res.get("issues") or [{"code": "invalid", "path": "$", "reason": "完整性失败"}]
        first = issues[0]
        raise AppError("NF-ATB-003", message="AI 任务计划板校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale" and verify:
        issues = res.get("issues") or [{"code": "stale", "path": "$", "reason": "stale"}]
        first = issues[0]
        raise AppError("NF-ATB-004", message="AI 任务计划板已 stale（生产单/槽位已变）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return Outcome(result=res, human=human)


def cmd_derive(args) -> Outcome:
    res = atb.derive(_root(args), args.order, plan_arg=getattr(args, "plan", None), at=getattr(args, "at", None))
    b = res["board"]
    human = NL.join([
        "AI 任务计划板" + ("已派生" if res["written"] else "已存在（幂等，未重写）") + "：" + res["board_id"] + " → " + res["board_path"],
        atb.render_show({"board_id": res["board_id"], "state": "valid", "summary": b["summary"], "tasks": b["tasks"], "issues": []}),
    ])
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    res = atb.show(_root(args), args.board)
    return _finish(res, res["human"])


def cmd_list(args) -> Outcome:
    res = atb.list_boards(_root(args))
    return Outcome(result=res, human=_render_list(res))


def cmd_blockers(args) -> Outcome:
    res = atb.blockers(_root(args), args.board)
    return _finish(res, res["human"])


def cmd_verify(args) -> Outcome:
    res = atb.verify(_root(args), args.board)
    return _finish(res, _render_verify(res), verify=True)


def cmd_start(args) -> Outcome:
    res = atb.start(_root(args), args.board, args.task, at=getattr(args, "at", None))
    return Outcome(result=res, human=atb.render_operation(res))


def cmd_complete(args) -> Outcome:
    res = atb.complete(_root(args), args.board, args.task, args.candidate_set, args.candidate, at=getattr(args, "at", None))
    return Outcome(result=res, human=atb.render_operation(res))


def cmd_fail(args) -> Outcome:
    res = atb.fail(_root(args), args.board, args.task, args.reason, at=getattr(args, "at", None))
    return Outcome(result=res, human=atb.render_operation(res))


def cmd_retry(args) -> Outcome:
    res = atb.retry(_root(args), args.board, args.task, at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    return Outcome(result=res, human=atb.render_operation(res))
