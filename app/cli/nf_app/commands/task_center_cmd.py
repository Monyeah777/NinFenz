"""V6-58 统一任务中心 CLI：nf task-center submit/run/show/list/logs/cancel/retry/verify。

- 所有命令都直接调 Rust core 的 task-center-* op；同一个 <root>/task-center/ 存储。
- submit/run/cancel/retry 是写 op（fs_write + edit + consent；还需显式 --confirm + 非空 --reason；
  缺 --confirm → NF-TC-004、空 --reason → NF-TC-005，exit 3 零写）。--input 相对当前目录解析为绝对路径后入请求
  （缺文件也可提交，run 时失败给 NF-TC-101 原因；补好文件后 retry 生成新 attempt）。
- --json 走统一信封；任务失败/被拒绝 exit 1 且 error 带 code/message/fix、result 带完整回执+任务记录。
- 只读 show/list/logs/verify 免 confirm。verify ok=false 仍 exit 0（issues 列表）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _call(op: str, req: dict) -> Any:
    env = core.call(op, req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    return env.get("result")


def _task_summary(task: dict) -> str:
    p = task.get("progress") or {}
    return "%s [%s/%s] %s · attempt=%s · retry_of=%s · %s/%s (%s%%) %s · digest=%s" % (
        task.get("id"), task.get("submitted_via"), task.get("kind"), task.get("status"),
        task.get("attempt"), task.get("retry_of") or "-",
        p.get("current"), p.get("total"), p.get("percent"), p.get("message") or "",
        task.get("task_digest"))


def _task_lines(task: dict) -> list[str]:
    lines = [_task_summary(task)]
    if task.get("title"):
        lines.append("  title: %s" % task.get("title"))
    for s in task.get("steps") or []:
        msg = (" · " + s["message"]) if s.get("message") else ""
        lines.append("  step %s %-20s %s%s" % (s.get("index"), s.get("name"), s.get("status"), msg))
    err = task.get("error")
    if isinstance(err, dict):
        lines.append("  error: %s: %s" % (err.get("code"), err.get("message")))
        lines.append("  fix: %s" % err.get("fix"))
    for a in task.get("artifacts") or []:
        lines.append("  artifact[%s] %s %s (%s bytes) label=%s" % (
            a.get("kind"), a.get("path"), a.get("digest"), a.get("bytes", "?"), a.get("label")))
    for l in (task.get("logs") or [])[-8:]:
        lines.append("  log#%s %s %s %s" % (l.get("seq"), l.get("at"), l.get("level"), l.get("message")))
    return lines


def _op_lines(res: dict) -> list[str]:
    lines = ["task-center %s: ok=%s changed=%s already=%s cancelled=%s refused=%s%s" % (
        res.get("action"), res.get("ok"), res.get("changed"), res.get("already"), res.get("cancelled"),
        res.get("refused"), (" · reason=" + res["reason"]) if res.get("reason") else "")]
    if "task" in res:
        lines.extend(_task_lines(res["task"]))
    return lines


def _raise_if_op_failed(res: dict, what: str) -> None:
    """Core write op 已成功执行但结果被拒绝/任务失败：转 exit 1 的 AppError，保留 result 任务记录。"""
    if res.get("ok"):
        return
    task = res.get("task") or {}
    err = task.get("error") if isinstance(task, dict) else None
    reason = res.get("reason") or "operation_not_effective"
    if isinstance(err, dict) and err.get("code"):
        raise AppError(err.get("code", "NF-TC-011"), message="%s 失败（任务 %s, status=%s）：%s" % (
            what, task.get("id"), task.get("status"), err.get("message")),
            fix=err.get("fix") or "按错误原因修复后重试", exit=1, result=res)
    raise AppError("NF-TC-011", message="%s 未生效（任务 %s, status=%s）：%s" % (
        what, task.get("id"), task.get("status"), reason),
        fix="用 nf task-center show 查看任务状态；失败任务用 retry 生成新 attempt", exit=1, result=res)


def cmd_submit(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "kind": args.kind, "confirm": bool(args.confirm), "reason": args.reason}
    if args.title:
        req["title"] = args.title
    if args.input:
        req["input"] = str(Path(args.input).expanduser().resolve())
    if args.content is not None:
        req["content"] = args.content
    if args.pace_ms is not None:
        req["pace_ms"] = args.pace_ms
    if args.idempotency_key:
        req["idempotency_key"] = args.idempotency_key
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    res = _call("task-center-submit", req)
    _raise_if_op_failed(res, "task-center submit")
    return Outcome(result=res, human="\n".join(["已提交任务："] + _op_lines(res)))


def cmd_run(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "id": args.id, "confirm": bool(args.confirm), "reason": args.reason}
    if args.resume:
        req["resume"] = True
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    res = _call("task-center-run", req)
    _raise_if_op_failed(res, "task-center run")
    return Outcome(result=res, human="\n".join(["任务运行结束："] + _op_lines(res)))


def cmd_cancel(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "id": args.id, "confirm": bool(args.confirm), "reason": args.reason}
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    res = _call("task-center-cancel", req)
    _raise_if_op_failed(res, "task-center cancel")
    return Outcome(result=res, human="\n".join(["取消结果："] + _op_lines(res)))


def cmd_retry(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "id": args.id, "confirm": bool(args.confirm), "reason": args.reason}
    if args.retry_key:
        req["retry_key"] = args.retry_key
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    res = _call("task-center-retry", req)
    _raise_if_op_failed(res, "task-center retry")
    return Outcome(result=res, human="\n".join(["重试结果："] + _op_lines(res)))


def cmd_show(args) -> Outcome:
    res = _call("task-center-show", {"root": str(_root(args)), "id": args.id})
    return Outcome(result=res, human="\n".join(["任务详情："] + _task_lines(res)))


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if args.kind:
        req["kind"] = args.kind
    if args.status:
        req["status"] = args.status
    if args.submitted_via:
        req["submitted_via"] = args.submitted_via
    res = _call("task-center-list", req)
    lines = ["任务列表：count=%s total=%s invalid=%s filter=%s list_digest=%s" % (
        res.get("count"), res.get("total"), len(res.get("invalid") or []), res.get("filter"), res.get("list_digest"))]
    for t in res.get("tasks") or []:
        p = t.get("progress") or {}
        lines.append("  %s [%s/%s] %s · %s/%s %s%% · attempt=%s retry_of=%s · %s" % (
            t.get("id"), t.get("submitted_via"), t.get("kind"), t.get("status"),
            p.get("current"), p.get("total"), p.get("percent"), t.get("attempt"), t.get("retry_of") or "-", t.get("title")))
    for bad in res.get("invalid") or []:
        lines.append("  INVALID %s: %s %s" % (bad.get("path"), bad.get("code"), bad.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_logs(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if args.limit is not None:
        req["limit"] = args.limit
    if args.level:
        req["level"] = args.level
    res = _call("task-center-logs", req)
    lines = ["任务日志：%s status=%s total=%s count=%s truncated=%s log_digest=%s" % (
        res.get("task_id"), res.get("status"), res.get("total"), res.get("count"), res.get("truncated"), res.get("log_digest"))]
    for l in res.get("logs") or []:
        lines.append("  #%s %s %-5s %s" % (l.get("seq"), l.get("at"), l.get("level"), l.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = _call("task-center-verify", {"root": str(_root(args)), "id": args.id})
    lines = ["任务复核：ok=%s task=%s digest=%s recomputed=%s events=%s ok=%s verify_digest=%s" % (
        res.get("ok"), res.get("task_id"), res.get("task_digest"), res.get("recomputed_task_digest"),
        res.get("events_checked"), res.get("events_ok"), res.get("verify_digest"))]
    for a in res.get("artifacts") or []:
        lines.append("  artifact %s exists=%s ok=%s digest=%s actual=%s" % (
            a.get("path"), a.get("exists"), a.get("ok"), a.get("digest"), a.get("actual_digest")))
    for i in res.get("issues") or []:
        lines.append("  ISSUE %s @ %s: %s · fix: %s" % (i.get("code"), i.get("path"), i.get("message"), i.get("fix")))
    return Outcome(result=res, human="\n".join(lines))
