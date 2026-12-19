"""V7-72 inline-help CLI：nf inline-help hint|do|enable|disable|show|list|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import inline_help as ih
from ..errors import AppError
from .common import Outcome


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


def _context(args) -> tuple[str, str]:
    positional = getattr(args, "target", None)
    topic = getattr(args, "topic_opt", None)
    obj = getattr(args, "object_opt", None)
    err = getattr(args, "error_code", None)
    n = sum(1 for v in (topic, obj, err) if v is not None)
    if n > 1 or (positional is not None and n):
        raise AppError("NF-IHL-001", message="上下文只能给一个：位置参数 TARGET，或 --topic / --object / --error 三选一")
    if err is not None:
        return "error", err
    if obj is not None:
        return "object", obj
    if topic is not None:
        return "topic", topic
    if positional is not None:
        return "auto", positional
    return "auto", ih.DEFAULT_TOPIC


def _render_help(rec: dict) -> str:
    if rec.get("schema") == "nf-inline-help-hidden/1":
        return "就地帮助已关闭（enabled=false, hidden=true）；用 nf inline-help enable 恢复。"
    lines = [rec["title"], "", rec["what"], "", "下一步："]
    lines += ["- " + s for s in rec["next_steps"]]
    lines += ["", "示例命令：" + (rec["example_command"] if rec["example_command"] else "（无安全只读示例）")]
    lines += ["来源："]
    lines += ["- [" + s["type"] + "] " + s["path"] + s["pointer"] + "  sha256:" + s["digest"] for s in rec["sources"]]
    lines += ["", "help_digest: " + rec["help_digest"]]
    return "\n".join(lines)


def _render_toggle(rec: dict) -> str:
    state = "开启" if rec["enabled"] else "关闭"
    tail = "（已是该状态，未改写）" if rec["already"] else "（已持久化）"
    return f"就地帮助已{state}{tail}：{rec['settings']['updated_at']}"


def _render_do(rec: dict) -> str:
    if not rec["executed"]:
        if rec["reason"] == "disabled":
            return "就地帮助已关闭（hidden=true）；未执行示例。用 nf inline-help enable 恢复。"
        if rec["reason"] == "no_example":
            return "没有绑定安全只读示例（no_example）；未执行任何命令。"
        return "未执行示例（reason=" + rec["reason"] + "）"
    lines = ["已执行（只读示例）: " + str(rec["example_command"]),
             "实际 argv: " + " ".join(rec["executed_argv"]),
             "退出码: " + str(rec["exit_code"]) + "；ok: " + str(rec["ok"])]
    summary = rec.get("result_summary")
    if summary:
        lines.append("结果摘要: schema=" + str(summary["schema"]) + " kind=" + summary["kind"] +
                     " keys=" + ",".join(summary["keys"]) + " digest=" + summary["digest"])
    lines.append("do_digest: " + rec["do_digest"])
    return "\n".join(lines)


def _render_verify(rec: dict) -> str:
    lines = [f"inline-help verify: state={rec['state']} verified={rec['verified']} scope={rec['scope']}",
             f"counts: topics={rec['counts']['topics']} errors={rec['counts']['errors']} issues={rec['counts']['issues']}",
             "issues:"]
    lines.append(ih.render_issue_lines(rec["issues"]))
    lines.append("verify_digest: " + rec["verify_digest"])
    return "\n".join(lines)


def _render_list(rec: dict) -> str:
    lines = [f"inline-help list: enabled={rec['enabled']} topics={rec['count']} errors={len(rec['errors'])}"]
    for t in rec["topics"]:
        lines.append(f"- [{t['kind']}] {t['topic']} state={t['state']} example={t['example_command'] or '（无）'}")
    for e in rec["errors"]:
        lines.append(f"- [error] {e['error_code']} -> {e['topic']} state={e['state']} example={e['example_command'] or '（无）'}")
    lines.append("list_digest: " + rec["list_digest"])
    return "\n".join(lines)


def cmd_hint(args) -> Outcome:
    kind, key = _context(args)
    rec = ih.hint(kind, key, root=_root(args), bindings_path=getattr(args, "bindings", None),
                  expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=rec, human=_render_help(rec))


def cmd_show(args) -> Outcome:
    return cmd_hint(args)


def cmd_do(args) -> Outcome:
    kind, key = _context(args)
    rec = ih.do(kind, key, root=_root(args), bindings_path=getattr(args, "bindings", None))
    return Outcome(result=rec, human=_render_do(rec))


def cmd_enable(args) -> Outcome:
    rec = ih.toggle(_root(args), True, at=getattr(args, "at", None))
    return Outcome(result=rec, human=_render_toggle(rec))


def cmd_disable(args) -> Outcome:
    rec = ih.toggle(_root(args), False, at=getattr(args, "at", None))
    return Outcome(result=rec, human=_render_toggle(rec))


def cmd_list(args) -> Outcome:
    rec = ih.list_view(root=_root(args), bindings_path=getattr(args, "bindings", None))
    return Outcome(result=rec, human=_render_list(rec))


def cmd_verify(args) -> Outcome:
    rec = ih.verify(root=_root(args), target=getattr(args, "target", None),
                    help_file=getattr(args, "help_file", None),
                    expect_digest=getattr(args, "expect_digest", None),
                    bindings_path=getattr(args, "bindings", None))
    if rec["state"] == "invalid":
        first = next((i for i in rec["issues"] if i["kind"] == "integrity"), None)
        msg = "就地帮助 verify 未通过（invalid/被篡改）：" + (first["message"] if first else "完整性校验失败")
        raise AppError("NF-IHL-003", message=msg, result=rec)
    if rec["state"] == "stale":
        first = next((i for i in rec["issues"] if i["kind"] == "stale"), None)
        msg = "就地帮助 verify 发现 stale（权威源已变化/绑定过期）：" + (first["message"] if first else "stale")
        raise AppError("NF-IHL-004", message=msg, result=rec)
    return Outcome(result=rec, human=_render_verify(rec))

