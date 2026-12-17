"""V6-26 要点单元（Point Unit）CLI：nf point list/show/create/edit/usage/view-show/view-create/render。

只读面走 side_effect=none 的 core op（免 consent）：list/show/usage/view-show；
写面（create/edit/view-create/render）必须 --confirm（MCP consent=true）并走 capability edit。
CLI 不另造 schema/摘要：全部来自 nf-app-core，同一 point_digest/render_digest/usage_digest 与 Studio/MCP 一致。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from .common import Outcome


def _root(args):
    from . import order_cmd

    return order_cmd._root(args)


def _source(args) -> Any:
    raw = getattr(args, "source_json", None)
    if raw:
        return json.loads(raw)
    f = getattr(args, "source_file", None)
    if f:
        text = Path(f).read_text(encoding="utf-8") if f != "-" else __import__("sys").stdin.read()
        return json.loads(text)
    return None


def _labels(args) -> list[str] | None:
    return list(getattr(args, "label", None) or []) or None


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "query", None):
        req["query"] = args.query
    if getattr(args, "label_filter", None):
        req["label"] = args.label_filter
    res = core.call_ok("point-list", req)
    lines = ["要点库：%d 条（扫描 %s）" % (res.get("count", 0), res.get("scanned", 0))]
    for p in res.get("points") or []:
        u = p.get("usage") or {}
        lines.append(
            "  %s v%s · %s · [%s] · usage=%s(stale=%s) · %s · %s" % (
                p.get("id"), p.get("version"), p.get("state"), ",".join(p.get("labels") or []),
                u.get("total"), u.get("stale"), p.get("title"), p.get("statement"),
            )
        )
    for inv in res.get("invalid") or []:
        lines.append("  无效记录：%s（%s）" % (inv.get("path"), inv.get("message")))
    if not res.get("points"):
        lines.append("  （空：还没有要点；nf point create --root D --title ... --statement ... --source-json ... --confirm）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "version", None):
        req["version"] = int(args.version)
    res = core.call_ok("point-show", req)
    p = res.get("point") or {}
    lines = [
        "要点 %s v%s/%s · state=%s · %s" % (
            p.get("id"), p.get("version"), res.get("current_version"), res.get("state"), p.get("title")),
        "statement: " + str(p.get("statement")),
        "point_digest: %s" % p.get("point_digest"),
        "labels: %s · updated_at=%s by=%s" % (",".join(p.get("labels") or []), p.get("updated_at"), p.get("by")),
    ]
    if res.get("issues"):
        lines.append("来源/证据问题（point 仍可读，但不算有效依据）：")
        for i in res["issues"]:
            lines.append("  [%s] %s · path=%s · %s · 修复：%s" % (i.get("code"), i.get("message"), i.get("path"), i.get("message"), i.get("fix")))
    src = p.get("source") or {}
    for c in src.get("claim_refs") or []:
        lines.append("  来源 claim: ledger=%s claim=%s evidence=%s locator=claim-ledgers/%s.json -> %s" % (
            c.get("ledger_id"), c.get("claim_id"), c.get("evidence_sha256"), c.get("ledger_id"), c.get("claim_id")))
    for r in src.get("input_refs") or []:
        lines.append("  来源 input: %s %s locator=%s digest=%s" % (r.get("kind"), r.get("id"), r.get("locator"), r.get("digest")))
    lines.append("版本：%s" % ", ".join("v%s%s" % (v.get("version"), "*" if v.get("is_current") else "") for v in res.get("versions") or []))
    u = res.get("usage") or {}
    lines.append("被引用：total=%s fresh=%s stale=%s by_form=%s（nf point usage %s 看清单/跳转）" % (
        u.get("total"), u.get("fresh"), u.get("stale"), json.dumps(u.get("by_form"), ensure_ascii=False), p.get("id")))
    lines.append("旧版本仍可读：nf point show %s --version N" % p.get("id"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_usage(args) -> Outcome:
    res = core.call_ok("point-usage", {"root": str(_root(args)), "id": args.id})
    s = res.get("summary") or {}
    lines = [
        "要点 %s v%s 被引用：total=%s fresh=%s stale=%s · by_form=%s · point_state=%s" % (
            res.get("point_id"), res.get("point_version"), s.get("total"), s.get("fresh"), s.get("stale"),
            json.dumps(res.get("by_form"), ensure_ascii=False), res.get("point_state")),
        "usage_digest: %s · scope=%s" % (res.get("usage_digest"), json.dumps(res.get("scope"), ensure_ascii=False)),
    ]
    for i in res.get("issues") or []:
        lines.append("  来源问题 [%s] %s · 修复：%s" % (i.get("code"), i.get("message"), i.get("fix")))
    if not res.get("used_by"):
        lines.append("没有被任何 view 引用（如实 0，扫描范围见 scope）。")
    for u in res.get("used_by") or []:
        lines.append("  [%s] %s · view=%s · doc=%s path=%s · point_version=%s%s · locator=%s · address=%s" % (
            u.get("form"), "stale" if u.get("stale") else "fresh", u.get("view_id"), u.get("doc"), u.get("path"),
            u.get("point_version"), "（需重渲染）" if u.get("stale") else "", u.get("locator"), u.get("address")))
    for inv in res.get("invalid") or []:
        lines.append("  无效 view：%s（%s）" % (inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_view_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "id", None):
        req["id"] = args.id
    if getattr(args, "point_id", None):
        req["point_id"] = args.point_id
    res = core.call_ok("point-view-show", req)
    if "views" in res:
        lines = ["要点 %s 的三形态 view：%d 条" % (res.get("point_id"), res.get("count", 0))]
        for v in res.get("views") or []:
            lines.append("  [%s] %s · state=%s · rendered=%s · render_digest=%s · doc=%s path=%s" % (
                v.get("form"), v.get("view_id"), v.get("state"), v.get("rendered_text"), v.get("render_digest"), v.get("doc"), v.get("path")))
        return Outcome(result=res, human="\n".join(lines))
    lines = [
        "view %s · form=%s · state=%s · point=%s v%s digest=%s" % (
            res.get("view_id"), res.get("form"), res.get("state"), res.get("point_id"), res.get("point_version"), res.get("point_digest")),
        "rendered_text（从 point 重算，不是 view 存的副本）: " + str(res.get("rendered_text")),
        "render_digest=%s · recorded=%s · doc=%s path=%s" % (
            res.get("render_digest"), res.get("recorded_render_digest"), res.get("doc"), res.get("path")),
        "locator=%s · address=%s" % (res.get("locator"), res.get("address")),
    ]
    if res.get("stale"):
        lines.append("STALE：当前 point v%s digest=%s；view 仍钉 v%s。用 nf point render --view-id %s --confirm 或 --point-id %s --confirm 重渲染。" % (
            res.get("current_point_version"), res.get("current_point_digest"), res.get("point_version"), res.get("view_id"), res.get("point_id")))
    for i in res.get("issues") or []:
        lines.append("  问题 [%s] %s · 修复：%s" % (i.get("code"), i.get("message"), i.get("fix")))
    return Outcome(result=res, human="\n".join(lines))


def _write(req: dict[str, Any], args) -> dict[str, Any]:
    req["confirm"] = bool(getattr(args, "confirm", False))
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "note", None) is not None:
        req["note"] = args.note
    return req


def cmd_create(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "title": args.title, "statement": args.statement}
    labels = _labels(args)
    if labels:
        req["labels"] = labels
    src = _source(args)
    if src is not None:
        req["source"] = src
    res = core.call_ok("point-create", _write(req, args))
    p = res.get("point") or {}
    lines = [
        "要点已%s：%s v%s · %s" % ("存在(already)" if res.get("already") else "创建", p.get("id"), p.get("version"), p.get("title")),
        "statement: %s" % p.get("statement"),
        "point_digest: %s · path=%s" % (p.get("point_digest"), res.get("path")),
        "下一步：nf point view-create --root D --form longform|card|qa --point-id %s --doc DOC --path P --confirm" % p.get("id"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_edit(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "if_match_digest", None):
        req["if_match_digest"] = args.if_match_digest
    if getattr(args, "title", None) is not None:
        req["title"] = args.title
    if getattr(args, "statement", None) is not None:
        req["statement"] = args.statement
    labels = _labels(args)
    if labels:
        req["labels"] = labels
    src = _source(args)
    if src is not None:
        req["source"] = src
    if getattr(args, "no_rerender", False):
        req["rerender"] = False
    res = core.call_ok("point-edit", _write(req, args))
    p = res.get("point") or {}
    if res.get("already"):
        return Outcome(result=res, human="无变更：仍是 %s v%s · %s（零写入）" % (p.get("id"), p.get("version"), p.get("point_digest")))
    lines = [
        "要点已更新：%s v%s → v%s · changed=%s" % (p.get("id"), res.get("previous_version"), p.get("version"), ",".join(res.get("changed") or [])),
        "statement: %s" % p.get("statement"),
        "point_digest: %s → %s" % (res.get("previous_digest"), p.get("point_digest")),
        "旧 view 现在 stale（nf point usage %s）；同步三形态：nf point render --root D --point-id %s --confirm" % (p.get("id"), p.get("id")),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_view_create(args) -> Outcome:
    req: dict[str, Any] = {
        "root": str(_root(args)), "form": args.form, "point_id": args.point_id,
        "bind": {"doc": args.doc, "path": args.path},
    }
    if getattr(args, "slot", None) or getattr(args, "wraps", None):
        tmpl: dict[str, Any] = {}
        if getattr(args, "slot", None):
            tmpl["slot"] = args.slot
        if getattr(args, "wraps", None):
            tmpl["wraps"] = args.wraps
        req["view_template"] = tmpl
    if getattr(args, "question", None) is not None:
        req["question"] = args.question
    res = core.call_ok("point-view-create", _write(req, args))
    v = res.get("view") or {}
    rendered = (res.get("rendered") or [{}])[0]
    lines = [
        "view %s：%s → %s · doc=%s path=%s" % ("已存在(already)" if res.get("already") else "已创建", v.get("id"), v.get("form"), args.doc, args.path),
        "引用 point=%s v%s digest=%s · render_digest=%s" % (v.get("point_id"), v.get("point_version"), v.get("point_digest"), v.get("render_digest")),
        "渲染（来自同一 point statement）: %s" % rendered.get("rendered_text"),
        "locator=%s" % rendered.get("locator"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_render(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "view_id", None):
        req["view_id"] = args.view_id
    if getattr(args, "point_id", None):
        req["point_id"] = args.point_id
    if getattr(args, "form", None):
        req["form"] = args.form
    res = core.call_ok("point-render", _write(req, args))
    lines = ["重渲染：changed=%s total=%s%s" % (res.get("changed"), res.get("total"), "（already）" if res.get("already") else "")]
    for r in res.get("rendered") or []:
        lines.append("  [%s] %s · state=%s · point v%s digest=%s · render_digest=%s · %s" % (
            r.get("form"), r.get("view_id"), r.get("state"), r.get("point_version"), r.get("point_digest"), r.get("render_digest"), r.get("rendered_text")))
    if res.get("already"):
        lines.append("三形态已与当前 point 同步（零写入）。")
    return Outcome(result=res, human="\n".join(lines))
