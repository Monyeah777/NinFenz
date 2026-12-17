"""V6-24 数据陈旧标记（nf-data-stale/1）CLI：nf stale check/preflight/show/recompute/ignore。

只读面走 side_effect=none 的 core op（免 consent）：check / preflight / show；
写面（recompute / ignore）必须 --confirm（MCP consent=true）并走 capability edit。
CLI 不另造 schema/摘要/状态：全部来自 nf-app-core，同一 report_digest/states/digests 与 Studio/MCP 一致。
"""

from __future__ import annotations

from typing import Any

from .. import core
from .common import Outcome


def _root(args):
    from . import order_cmd

    return order_cmd._root(args)


def _req(args, *, confirm: bool = False) -> dict[str, Any]:
    req: dict[str, Any] = {"root": str(_root(args))}
    outputs = getattr(args, "output", None) or []
    if outputs:
        req["outputs"] = list(outputs)
    if confirm:
        req["confirm"] = bool(getattr(args, "confirm", False))
        if getattr(args, "at", None):
            req["at"] = args.at
        if getattr(args, "by", None):
            req["by"] = args.by
    exp = getattr(args, "expect_report_digest", None)
    if exp:
        req["expect_report_digest"] = exp
    note = getattr(args, "note", None)
    if note is not None:
        req["note"] = note
    return req


def _summary(rep: dict) -> str:
    s = rep.get("summary") or {}
    return "state=%s · stale=%s fresh=%s unknown=%s · stale_outputs=%s · report_digest=%s · id=%s" % (
        rep.get("state"), s.get("stale"), s.get("fresh"), s.get("unknown"), s.get("stale_outputs"),
        rep.get("report_digest"), rep.get("id"),
    )


def _items_lines(items: list) -> list[str]:
    out: list[str] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        out.append(
            "  [%s] %s %s · path=%s · reason=%s · recorded=%s current=%s · dataset=%s→%s%s" % (
                it.get("state"), it.get("kind"), it.get("id"), it.get("path"), it.get("reason"),
                it.get("recorded_digest"), it.get("current_digest"),
                it.get("recorded_dataset_digest"), it.get("current_dataset_digest"),
                (" · 旧值=%s(%s)" % (it.get("recorded_display"), it.get("recorded_value"))
                 if it.get("recorded_display") is not None else ""),
            )
        )
    return out


def cmd_check(args) -> Outcome:
    res = core.call_ok("stale-check", _req(args))
    lines = [
        "数据陈旧检查 · " + _summary(res),
        "preflight: counted=%s blocking=%s can_deliver=%s" % (
            (res.get("preflight") or {}).get("counted"), (res.get("preflight") or {}).get("blocking"),
            (res.get("preflight") or {}).get("can_deliver")),
    ]
    st = res.get("stale_items") or []
    un = res.get("unknown_items") or []
    if st:
        lines.append("stale 项（旧稿仍可看，但不得当新数交付）：")
        lines.extend(_items_lines(st))
    if un:
        lines.append("unknown 项（依赖无法确认，不等于 fresh）：")
        lines.extend(_items_lines(un))
    if not st and not un:
        lines.append("全部依赖摘要当前一致（fresh）：无需处理。")
    lines.append("下一步：nf stale preflight --root D（交付前预检）；nf stale recompute --root D --confirm（只重算受影响项）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_preflight(args) -> Outcome:
    res = core.call_ok("stale-preflight", _req(args))
    lines = [
        "交付前预检：can_deliver=%s · state=%s · stale=%s unknown=%s · report_digest=%s" % (
            res.get("can_deliver"), res.get("state"), (res.get("summary") or {}).get("stale"),
            (res.get("summary") or {}).get("unknown"), res.get("report_digest"),
        ),
    ]
    for b in res.get("blockers") or []:
        lines.append("  阻断 [%s] %s %s · path=%s · %s · 修复：%s" % (
            b.get("code"), b.get("kind"), b.get("id"), b.get("path"), b.get("message"), b.get("fix")))
    if res.get("can_deliver"):
        lines.append("通过：无 stale、无 unknown，可按新稿交付。")
    else:
        lines.append("未通过：先 nf stale recompute --confirm 只重算受影响项；ignore 仅记录 ack，不解除阻断。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "id", None):
        req["id"] = args.id
    res = core.call_ok("stale-show", req)
    if res.get("id"):
        if not res.get("found"):
            return Outcome(result=res, human="未找到已保存 stale 报告 " + str(res.get("id")))
        rep = res.get("report") or {}
        lines = ["已保存报告 %s（%s）· path=%s" % (res.get("id"), _summary(rep), res.get("path"))]
        lines.extend(_items_lines(rep.get("stale_items") or []))
        lines.extend(_items_lines(rep.get("unknown_items") or []))
        acks = rep.get("acks") or []
        if acks:
            lines.append("ignore acks：%d 条（仍 stale，不解除阻断）" % len(acks))
        return Outcome(result=res, human="\n".join(lines))
    reps = res.get("reports") or []
    lines = ["已保存 stale 报告：%d 份" % res.get("count", len(reps))]
    for r in reps:
        s = r.get("summary") or {}
        lines.append("  %s · state=%s · stale=%s unknown=%s · path=%s" % (
            r.get("id"), r.get("state"), s.get("stale"), s.get("unknown"), r.get("path")))
    for inv in res.get("invalid") or []:
        lines.append("  无效报告：%s（%s）" % (inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_recompute(args) -> Outcome:
    res = core.call_ok("stale-recompute", _req(args, confirm=True))
    if res.get("already_fresh"):
        return Outcome(result=res, human="无需重算：当前无 stale（already_fresh=true，零写入）。" + _summary(res.get("report") or {}))
    lines = [
        "重算完成：只重算 stale 受影响项（fresh 项不动）· before=%s → after=%s · path=%s" % (
            res.get("report_before_digest"), res.get("report_after_digest"), res.get("path")),
    ]
    for c in res.get("changed") or []:
        lines.append("  changed [%s] %s · path=%s" % (c.get("kind"), c.get("id"), c.get("path")))
    rep = res.get("report") or {}
    lines.append("重算后报告：" + _summary(rep))
    left = rep.get("stale_items") or []
    if left:
        lines.append("仍有 stale 项（未解决，需继续处理）：")
        lines.extend(_items_lines(left))
    return Outcome(result=res, human="\n".join(lines))


def cmd_ignore(args) -> Outcome:
    res = core.call_ok("stale-ignore", _req(args, confirm=True))
    rep = res.get("report") or {}
    acks = res.get("acks") or []
    lines = [
        "已记录 ignore ack（already=%s）：by=%s · report_digest=%s · acks=%d" % (
            res.get("already"), res.get("by"), res.get("report_before_digest"), len(acks)),
        "注意：ignore 只记录显式 ack；内容仍 stale，can_deliver=%s（不会解除交付阻断）。" % (
            (rep.get("preflight") or {}).get("can_deliver")),
    ]
    return Outcome(result=res, human="\n".join(lines))
