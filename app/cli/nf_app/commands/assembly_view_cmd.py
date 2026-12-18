"""V6-62 装配视图 CLI：nf assembly-view show/select/actions/submit-task/execute/actions。
只读 show/select/actions 直接调 Rust core 同名的 assembly-view-* op；写 submit-task/execute 也走同 op（fs_write + edit + consent）。
"""
from __future__ import annotations

from pathlib import Path

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _call(op: str, req: dict):
    env = core.call(op, req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    return env.get("result")


def _view_lines(v: dict) -> list[str]:
    s = v.get("summary") or {}
    lines = ["装配视图 %s · %s ⊆ %s" % (v.get("id"), v.get("order_id"), v.get("view_digest")),
             "  节点 %s · 可用 %s · 缺 %s · 状态 %s" % (s.get("nodes"), s.get("available"), s.get("missing"), s.get("states"))]
    for st in v.get("stages") or []:
        lines.append("[%s] %s" % (st.get("kind"), st.get("label")))
        for n in st.get("nodes") or []:
            lines.append("  - %s · %s · state=%s · digest=%s · path=%s" % (
                n.get("id"), n.get("title"), n.get("state"), n.get("digest") or "-", n.get("path") or "-"))
    for m in v.get("missing") or []:
        lines.append("  MISSING %s/%s: %s" % (m.get("stage"), m.get("node_id"), m.get("reason")))
    return lines


def cmd_show(args) -> Outcome:
    res = _call("assembly-view-show", {"root": str(_root(args)), "order_id": args.order})
    return Outcome(result=res, human="\n".join(_view_lines(res)))


def _select_req(args) -> dict:
    req = {"root": str(_root(args)), "order_id": args.order, "node_id": args.node}
    for flag, key in (("against", "against"), ("expect_view", "expected_view_digest"), ("expect_node", "expected_node_digest")):
        val = getattr(args, flag, None)
        if val:
            req[key] = val
    return req


def cmd_select(args) -> Outcome:
    res = _call("assembly-view-select", _select_req(args))
    sel = res.get("selection") or {}
    pv = res.get("preview") or {}
    df = res.get("diff") or {}
    lines = ["选中 %s · digest=%s · view=%s" % (res.get("node_id"), res.get("node_digest"), res.get("view_digest")),
             "  同一快照 digest: selection=%s detail=%s preview=%s diff=%s" % (sel.get("node_digest"), sel.get("detail_digest"), sel.get("preview_digest"), sel.get("diff_digest")),
             "  preview (%s, %s chars)\n%s" % (pv.get("media_type"), pv.get("chars"), pv.get("content") or ""),
             "  diff available=%s %s" % (df.get("available"), df.get("summary") or df.get("reason") or "")]
    for ln in df.get("lines") or []:
        lines.append("    %s %s" % (ln.get("op"), ln.get("text")))
    for a in (res.get("detail") or {}).get("actions") or []:
        lines.append("  action %-11s available=%s why=%s" % (a.get("action"), a.get("available"), a.get("why")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_actions(args) -> Outcome:
    req = {"root": str(_root(args)), "order_id": args.order}
    if args.node:
        req["node_id"] = args.node
    res = _call("assembly-view-actions", req)
    lines = ["动作 %s · view=%s" % (res.get("view_digest"), res.get("view_id"))]
    if args.node:
        lines.append("  node=%s digest=%s" % (res.get("node_id"), res.get("node_digest")))
        for a in res.get("actions") or []:
            lines.append("  %-11s available=%s why=%s template=%s" % (a.get("action"), a.get("available"), a.get("why"), a.get("input_template")))
    else:
        for n in res.get("nodes") or []:
            lines.append("  %s state=%s digest=%s" % (n.get("node_id"), n.get("state"), n.get("node_digest") or "-"))
            for a in n.get("actions") or []:
                lines.append("    %-11s available=%s why=%s" % (a.get("action"), a.get("available"), a.get("why")))
    return Outcome(result=res, human="\n".join(lines))


def _write_common(args) -> dict:
    req = {"root": str(_root(args)), "order_id": args.order, "node_id": args.node, "confirm": bool(args.confirm), "reason": args.reason}
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    if getattr(args, "expect_view", None):
        req["expected_view_digest"] = args.expect_view
    if getattr(args, "expect_node", None):
        req["expected_node_digest"] = args.expect_node
    return req


def cmd_submit_task(args) -> Outcome:
    req = _write_common(args)
    for flag, key in (("kind", "kind"), ("title", "title"), ("input", "input"), ("content", "content"), ("idempotency_key", "idempotency_key"), ("submitted_via", "submitted_via")):
        val = getattr(args, flag, None)
        if val:
            req[key] = val
    res = _call("assembly-view-submit-task", req)
    lines = ["已提交任务 %s · kind=%s · status=%s · digest=%s · already=%s" % (res.get("task_id"), (res.get("task") or {}).get("kind"), (res.get("task") or {}).get("status"), res.get("task_digest"), res.get("already")),
             "  回链 %s (link %s digest=%s) ← view %s node %s digest=%s" % (res.get("link_path"), res.get("link_id"), res.get("link_digest"), res.get("view_digest"), res.get("node_id"), res.get("node_digest"))]
    return Outcome(result=res, human="\n".join(lines))


def cmd_execute(args) -> Outcome:
    res = _call("assembly-view-execute", _write_common(args))
    lines = ["已通过 V6-56 人类闸门：节点 %s digest=%s action=%s gate_record=%s already=%s" % (
        res.get("node_id"), res.get("node_digest"), res.get("gate_action"), res.get("record_id"), res.get("already"))]
    return Outcome(result=res, human="\n".join(lines))
