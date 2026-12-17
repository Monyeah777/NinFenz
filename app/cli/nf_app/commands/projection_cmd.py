"""V6-30 同源多形投影 CLI：nf projection validate/create/show/list/history/impact/reproject/tweak/reset。

- 读：validate/show/list/history/impact 只读（免 consent）；写：create/reproject/tweak/reset 必须 --confirm（MCP consent=true）并走 capability edit。
- 来源本体是 V6-26 point / V6-23 computed_number / V6-27 quantity（root 内）；本模块只读写 root/projections 与 root/projection-history。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _read_json(path: str | None, what: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-E-004", message=f"读不到{what}文件：{path}（{exc}）", fix="检查路径；或把 JSON 放文件用 - 表 stdin") from exc
    else:
        raise AppError("NF-E-003", message=f"缺少{what}文件", fix="给出 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-E-002", message=f"{what} JSON 解析失败：{exc}", fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _write(req: dict[str, Any], args) -> dict[str, Any]:
    req["confirm"] = bool(getattr(args, "confirm", False))
    for k in ("at", "by"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    return req


def _issues_lines(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! [%s] path=%s: %s -> 修：%s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _placement_lines(rows: list | None) -> list[str]:
    out: list[str] = []
    for p in rows or []:
        out.append("  [%s] %-22s %-8s unit=%-9s path=%-18s src=%s digest=%s render=%s tweaked=%s" % (
            p.get("state"), p.get("id") or p.get("placement_id"), p.get("form"), p.get("unit_id"), p.get("path"),
            p.get("source_id"), str(p.get("source_digest") or p.get("old_digest") or "")[:12],
            str(p.get("render_digest") or p.get("old_render_digest") or "")[:12], p.get("tweaked", p.get("tweak") is not None)))
        if p.get("rendered") is not None:
            out.append("      rendered: %s" % p.get("rendered"))
    return out


def cmd_validate(args) -> Outcome:
    req: dict[str, Any] = {"graph": _read_json(args.file, "projection graph")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("projection-validate", req)
    lines = ["projection graph 校验：%s · issues=%s · projection_digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("projection_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_create(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "graph": _read_json(args.graph, "projection graph 草稿")}
    res = core.call_ok("projection-create", _write(req, args))
    lines = ["projection create：%s · graph=%s · projection_digest=%s · placements=%s · sources=%s" % (
        "already（幂等）" if res.get("already") else "created", res.get("graph_id"), res.get("projection_digest"), res.get("placement_count"), res.get("source_count"))]
    lines.extend(_placement_lines(res.get("graph", {}).get("placements")))
    lines.append("下一步：nf projection show %s；改 source 后 nf projection impact %s；nf projection reproject %s --confirm" % (res.get("graph_id"), res.get("graph_id"), res.get("graph_id")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    res = core.call_ok("projection-show", req)
    g = res.get("graph") or {}
    lines = ["projection %s · %s · state=%s · fresh=%s affected=%s · projection_digest=%s%s" % (
        res.get("id"), g.get("title"), res.get("state"), res.get("fresh"), res.get("affected"), res.get("projection_digest"),
        " · historical snapshot" if res.get("historical") else "")]
    lines.append("sources:")
    for s in res.get("sources") or []:
        lines.append("  %-10s %-16s ref=%-22s recorded=%s current=%s state=%s" % (s.get("id"), s.get("kind"), s.get("ref"), str(s.get("recorded_digest"))[:12], str(s.get("current_digest"))[:12], s.get("state")))
    lines.append("placements:")
    lines.extend(_placement_lines(res.get("placements")))
    lines.extend(_issues_lines(res.get("issues")))
    hist = res.get("history") or []
    if hist:
        lines.append("history snapshots: " + ", ".join(str(h.get("digest"))[:12] for h in hist))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = core.call_ok("projection-list", {"root": str(_root(args))})
    lines = ["projection graphs：%s（invalid=%s）· root=%s" % (res.get("count"), len(res.get("invalid") or []), res.get("root"))]
    for it in res.get("projections") or []:
        lines.append("  %-28s %-8s state=%-8s affected=%s fresh=%s placements=%s forms=%s digest=%s  %s" % (
            it.get("id"), it.get("updated_at"), it.get("state"), it.get("affected"), it.get("fresh"), it.get("placement_count"),
            ",".join(it.get("delivery_form_ids") or []), str(it.get("projection_digest"))[:12], it.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    res = core.call_ok("projection-history", {"root": str(_root(args)), "id": args.id})
    lines = ["projection %s history：%s 个旧快照" % (res.get("id"), res.get("count"))]
    for h in res.get("history") or []:
        lines.append("  %s  updated_at=%s  %s" % (h.get("digest"), h.get("updated_at"), h.get("path")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_impact(args) -> Outcome:
    res = core.call_ok("projection-impact", {"root": str(_root(args)), "id": args.id})
    sm = res.get("summary") or {}
    lines = ["projection impact %s · complete=%s · affected=%s fresh=%s tweaked_still=%s · impact_digest=%s" % (
        res.get("graph_id"), res.get("complete"), sm.get("affected"), sm.get("fresh"), sm.get("tweaked_still"), res.get("impact_digest"))]
    for cs in res.get("changed_sources") or []:
        lines.append("  changed source %s (%s %s): %s -> %s · affected_count=%s" % (
            cs.get("id"), cs.get("kind"), cs.get("ref"), str(cs.get("old_digest"))[:12], str(cs.get("new_digest"))[:12], cs.get("affected_count")))
    lines.append("affected positions:")
    for a in res.get("affected") or []:
        lines.append("  %-6s form=%-8s unit=%-9s path=%-18s source=%s tweaked=%s %s -> %s" % (
            a.get("placement_id"), a.get("form"), a.get("unit_id"), a.get("path"), a.get("source_id"), a.get("tweaked"),
            str(a.get("old_digest"))[:12], str(a.get("new_digest"))[:12]))
        if a.get("expected_rendered") is not None:
            lines.append("      old: %s" % a.get("old_rendered"))
            lines.append("      new: %s" % a.get("expected_rendered"))
    lines.extend(_issues_lines(res.get("issues")))
    if sm.get("affected"):
        lines.append("下一步：nf projection reproject %s --confirm（只更新 affected，fresh 字节不变）" % res.get("graph_id"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_reproject(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "expect_projection_digest", None):
        req["expect_projection_digest"] = args.expect_projection_digest
    res = core.call_ok("projection-reproject", _write(req, args))
    lines = ["projection reproject %s：%s · %s -> %s · changed=%s untouched=%s" % (
        res.get("graph_id"), "already（无 affected，未写盘）" if res.get("already") else "reprojected",
        str(res.get("previous_projection_digest"))[:12], str(res.get("projection_digest"))[:12], len(res.get("changed") or []), res.get("untouched"))]
    for c in res.get("changed") or []:
        lines.append("  ~ %-6s form=%-8s unit=%-9s path=%-18s tweaked=%s" % (c.get("placement_id"), c.get("form"), c.get("unit_id"), c.get("path"), c.get("tweaked")))
        lines.append("      before: %s (%s)" % ((c.get("before") or {}).get("rendered"), str((c.get("before") or {}).get("render_digest"))[:12]))
        lines.append("      after : %s (%s)" % ((c.get("after") or {}).get("rendered"), str((c.get("after") or {}).get("render_digest"))[:12]))
    return Outcome(result=res, human="\n".join(lines))


def _tweak_from_args(args) -> Any:
    if getattr(args, "tweak", None):
        return _read_json(args.tweak, "tweak")
    t: dict[str, Any] = {}
    for k in ("prefix", "suffix", "label", "emphasis"):
        v = getattr(args, k, None)
        if v is not None:
            t[k] = v
    return t


def cmd_tweak(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "placement_id": args.placement, "tweak": _tweak_from_args(args)}
    if getattr(args, "expect_projection_digest", None):
        req["expect_projection_digest"] = args.expect_projection_digest
    res = core.call_ok("projection-tweak", _write(req, args))
    c = (res.get("changed") or [{}])[0]
    lines = ["projection tweak %s · placement %s · %s -> %s" % (res.get("graph_id"), c.get("placement_id"), str(res.get("previous_projection_digest"))[:12], str(res.get("projection_digest"))[:12])]
    lines.append("  source chain: source_id=%s source_digest=%s tweak_digest=%s" % ((c.get("after") or {}).get("source_id"), (c.get("after") or {}).get("source_digest"), (c.get("after") or {}).get("tweak_digest")))
    lines.append("  rendered: %s" % (c.get("after") or {}).get("rendered"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_reset(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "placement_id": args.placement}
    if getattr(args, "expect_projection_digest", None):
        req["expect_projection_digest"] = args.expect_projection_digest
    res = core.call_ok("projection-reset", _write(req, args))
    c = (res.get("changed") or [{}])[0]
    lines = ["projection reset %s · placement %s · %s" % (res.get("graph_id"), args.placement, "already（已是 canonical）" if res.get("already") else "reset")]
    if c.get("after"):
        lines.append("  source chain: source_id=%s source_digest=%s" % ((c.get("after") or {}).get("source_id"), (c.get("after") or {}).get("source_digest")))
        lines.append("  rendered: %s" % (c.get("after") or {}).get("rendered"))
    return Outcome(result=res, human="\n".join(lines))
