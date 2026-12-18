"""V6-61 锁定槽位 / 保护对象 CLI：nf protection-lock create/list/show/digest/release/check-change。

- 全部直接调 Rust core 的 protection-lock-* op（同一 <root>/protection-locks/ 存储与公共 guard）。
- create/release 是写 op（fs_write + edit + consent；需 --confirm + 非空 --reason + 具名人类 --by；缺→NF-PL-009/007/008，零写）。
- create 不手算 digest：省略 --digest 时先只读调 protection-lock-digest 取当前摘要（与 create 同算法）再提交。
- check-change 只读：给 --file changes.json（{changes:[{path,before,after}]} 或 {path,before,after}）或 --path+--before-file+--after-file。
- 被保护锁阻塞时 core 返回 NF-PL-030/020/021，error.message/fix 含锁 id、原因、路径与 release 修复指引。
"""
from __future__ import annotations

import json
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


def _target(args) -> dict:
    kind = getattr(args, "kind", None)
    target: dict[str, Any] = {"kind": kind, "path": getattr(args, "path", None) or ""}
    if kind == "field":
        if getattr(args, "pointer", None):
            target["pointer"] = args.pointer
    elif kind == "block":
        if getattr(args, "line_start", None) is not None:
            target["line_start"] = args.line_start
        if getattr(args, "line_end", None) is not None:
            target["line_end"] = args.line_end
    elif kind == "slot":
        sel: dict[str, Any] = {}
        if getattr(args, "collection", None):
            sel["collection"] = args.collection
        if getattr(args, "selector_id", None):
            sel["id"] = args.selector_id
        target["selector"] = sel
    return target


def _human_line(rec: dict) -> str:
    t = rec.get("target") or {}
    loc = "%s %s" % (t.get("kind"), t.get("path"))
    if t.get("kind") == "field":
        loc += " pointer=%s" % t.get("pointer")
    elif t.get("kind") == "block":
        loc += " lines=%s-%s" % (t.get("line_start"), t.get("line_end"))
    elif t.get("kind") == "slot":
        s = t.get("selector") or {}
        loc += " selector=%s/%s" % (s.get("collection"), s.get("id"))
    return loc


def _lines_for_lock(l: dict) -> list[str]:
    by = l.get("locked_by") or {}
    line = "[%s] %s  status=%s" % (l.get("id"), _human_line(l), l.get("status"))
    line2 = "  原因: %s | 锁定人: %s <%s> @ %s | digest=%s" % (l.get("reason"), by.get("name"), by.get("id"), l.get("locked_at"), l.get("digest"))
    out = [line, line2]
    if l.get("stale"):
        out.append("  STALE: 当前受保护内容摘要 %s 与锁定摘要不符（锁外被改动）" % (l.get("current_digest") or "不可读/缺失"))
    if l.get("status") == "released":
        rb = l.get("released_by") or {}
        out.append("  已释放: %s <%s> @ %s | 释放原因: %s | previous_lock_digests=%s" % (rb.get("name"), rb.get("id"), l.get("released_at"), l.get("release_reason"), len(l.get("previous_lock_digests") or [])))
    return out


def cmd_create(args) -> Outcome:
    root = str(_root(args))
    target = _target(args)
    req: dict[str, Any] = {"root": root, "target": target, "reason": getattr(args, "reason", "") or "", "confirm": bool(getattr(args, "confirm", False))}
    for a, k in (("by", "by"), ("by_name", "by_name"), ("role", "role"), ("at", "at")):
        v = getattr(args, a, None)
        if v:
            req[k] = v
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    elif bool(getattr(args, "confirm", False)):
        # 只读复算当前 digest（同一 core 算法）；缺 confirm 时不抢先报其它错。
        dg = _call("protection-lock-digest", {"root": root, "target": target})
        req["digest"] = dg.get("digest")
    res = _call("protection-lock-create", req)
    rec = res.get("record") or {}
    lines = ["保护锁 create %s：id=%s already=%s changed=%s" % (res.get("action"), res.get("lock_id"), res.get("already"), res.get("changed"))]
    lines.extend(_lines_for_lock(rec))
    lines.append("释放：nf protection-lock release %s --by <human> --reason <原因> --confirm --root %s" % (res.get("lock_id"), root))
    return Outcome(result=res, human="\n".join(lines))


def cmd_release(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": getattr(args, "id", "") or "", "reason": getattr(args, "reason", "") or "", "confirm": bool(getattr(args, "confirm", False))}
    for a, k in (("by", "by"), ("by_name", "by_name"), ("role", "role"), ("at", "at")):
        v = getattr(args, a, None)
        if v:
            req[k] = v
    res = _call("protection-lock-release", req)
    rec = res.get("record") or {}
    rb = rec.get("released_by") or {}
    lines = ["保护锁 release %s：id=%s already=%s changed=%s" % (res.get("action"), res.get("lock_id"), res.get("already"), res.get("changed")),
             "  释放人: %s <%s> @ %s | 原因: %s" % (rb.get("name"), rb.get("id"), rec.get("released_at"), rec.get("release_reason")),
             "  记录保留: %s | previous_lock_digests=%s" % (res.get("record_path"), len(rec.get("previous_lock_digests") or []))]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    for a in ("status", "kind", "path"):
        v = getattr(args, a, None)
        if v:
            req[a] = v
    res = _call("protection-lock-list", req)
    lines = ["保护锁列表：total=%s count=%s active=%s released=%s invalid=%s" % (res.get("total"), res.get("count"), res.get("active_count"), res.get("released_count"), res.get("invalid_count"))]
    for l in res.get("locks") or []:
        lines.extend(_lines_for_lock(l))
    for iv in res.get("invalid") or []:
        lines.append("INVALID %s [%s] %s" % (iv.get("path"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = _call("protection-lock-show", {"root": str(_root(args)), "id": getattr(args, "id", "") or ""})
    rec = res.get("lock") or {}
    lines = ["保护锁 show：%s stale=%s current_digest=%s" % (rec.get("id"), res.get("stale"), res.get("current_digest"))]
    lines.extend(_lines_for_lock(rec))
    lines.append("  记录: %s | lock_digest=%s | show_digest=%s" % (res.get("record_path"), rec.get("lock_digest"), res.get("show_digest")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_digest(args) -> Outcome:
    res = _call("protection-lock-digest", {"root": str(_root(args)), "target": _target(args)})
    return Outcome(result=res, human="当前受保护区域摘要: %s\n%s" % (res.get("digest"), _human_line(res.get("target") or {})))


def _read_text_file(p: str, what: str) -> str:
    try:
        return Path(p).expanduser().read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-PL-001", message="读取不到 %s 文件：%s（%s）" % (what, p, exc), fix="给存在的 UTF-8 文本文件；check-change 比较的是 before/after 文本字节") from exc
    except UnicodeDecodeError as exc:
        raise AppError("NF-PL-001", message="%s 文件不是 UTF-8 文本：%s" % (what, p), fix="check-change 只接受 UTF-8 文本 before/after") from exc


def cmd_check_change(args) -> Outcome:
    root = str(_root(args))
    req: dict[str, Any] = {"root": root}
    file_arg = getattr(args, "file", None)
    if file_arg:
        text = __import__("sys").stdin.read() if str(file_arg) == "-" else _read_text_file(file_arg, "changes")
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AppError("NF-PL-001", message="changes 文件不是合法 JSON：%s" % exc, fix='给 {changes:[{path,before,after}]} 或 {path,before,after}') from exc
        if not isinstance(doc, dict):
            raise AppError("NF-PL-001", message="changes 文件顶层必须是 JSON object", fix='给 {changes:[{path,before,after}]} 或 {path,before,after}')
        if "changes" in doc:
            req["changes"] = doc["changes"]
        else:
            for k in ("path", "before", "after"):
                if k in doc:
                    req[k] = doc[k]
    else:
        path = getattr(args, "path", None)
        bf = getattr(args, "before_file", None)
        af = getattr(args, "after_file", None)
        if not (path and bf and af):
            raise AppError("NF-PL-001", message="check-change 需要 --file <changes.json>，或 --path P --before-file B --after-file A", fix="例如 nf protection-lock --root D check-change --file changes.json（changes=[{path,before,after}]）")
        req["path"] = path
        req["before"] = _read_text_file(bf, "before")
        req["after"] = _read_text_file(af, "after")
    res = _call("protection-lock-check-change", req)
    lines = ["保护锁 check-change: decision=%s blocked=%s changes_checked=%s active_locks=%s" % (res.get("decision"), res.get("blocked"), res.get("changes_checked"), res.get("active_locks"))]
    for v in res.get("violations") or []:
        lines.append("BLOCKED [%s] lock=%s path=%s reason=%s" % (v.get("code"), v.get("lock_id"), v.get("path"), v.get("reason")))
        lines.append("  fix: %s" % v.get("fix"))
    for w in res.get("warnings") or []:
        lines.append("WARN[stale] lock=%s path=%s reason=%s" % (w.get("lock_id"), w.get("path"), w.get("reason")))
    return Outcome(result=res, human="\n".join(lines))
