"""V6-32 长文→问答 CLI：nf qa rule-list/rule-show/rule-validate/rule-save / generate / show / list / history /
source-map / validate / confirm / edit / delete / reproject。

- 读：rule-list/rule-show/rule-validate/validate/show/list/history/source-map 只读（免 consent）；
  写：rule-save/generate/confirm/edit/delete/reproject 必须 --confirm（MCP consent=true）并走 capability edit。
- 输入是 V6-30 来源图（root/projections/<proj_id>.json）里的 point_unit sources；本模块只读写
  root/qa-rules、root/qa-sets、root/qa-set-history（不改 point/来源图/表单注册表）。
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
    for k in ("at", "by", "note", "expect_set_digest"):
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


_STATUS_TEXT = {"candidate": "candidate（候选）", "needs_review": "needs_review（需复核）", "confirmed": "confirmed（已确认）", "deleted": "deleted（tombstone）"}


def _status_label(status: Any, effective: Any = None, state: Any = None) -> str:
    s = str(status)
    e = str(effective if effective is not None else status)
    if s == "confirmed" and e != "confirmed":
        return "confirmed 已降级→ %s（%s；不得显示已确认）" % (e, state)
    return "%s [%s]" % (_STATUS_TEXT.get(s, s), state)


def _item_lines(it: dict[str, Any]) -> list[str]:
    lines = ["  [%s] #%s %s" % (it.get("state", "-"), it.get("ordinal"), _status_label(it.get("status"), it.get("effective_status"), it.get("state")))]
    lines.append("      id: %s" % it.get("qa_id", it.get("id")))
    lines.append("      Q: %s" % it.get("question"))
    lines.append("      A: %s" % it.get("answer"))
    for r in it.get("source_refs") or []:
        lines.append("      src → source_id=%s kind=%s ref=%s v%s digest=%s" % (
            r.get("source_id"), r.get("kind"), r.get("ref"), r.get("version"), r.get("digest")))
        lines.append("            path=%s locator=%s quote=%r" % (r.get("path"), r.get("locator"), r.get("quote")))
    lines.append("      edits=%s history=%s item_digest=%s" % (it.get("edits_count"), it.get("history_count"), str(it.get("item_digest", (it.get("item") or {}).get("item_digest")))[:16]))
    return lines


# ------------------------------------------------------------------ rule


def cmd_rule_list(args) -> Outcome:
    req: dict[str, Any] = {}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("qa-rule-list", req)
    lines = ["qa rules：%s（invalid=%s）" % (res.get("count"), len(res.get("invalid") or []))]
    for r in res.get("rules") or []:
        lines.append("  %-22s v%-8s builtin=%-5s one_per_source=%-5s max_items=%s digest=%s  %s" % (
            r.get("id"), r.get("version"), r.get("builtin"), r.get("one_per_source"), r.get("max_items"), str(r.get("rule_digest"))[:12], r.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_show(args) -> Outcome:
    req: dict[str, Any] = {"id": args.id}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("qa-rule-show", req)
    r = res.get("rule") or {}
    lines = ["qa rule %s · %s · v%s · %s · builtin=%s · rule_digest=%s · valid=%s" % (
        r.get("id"), r.get("title"), r.get("version"), r.get("target_form"), res.get("builtin"), r.get("rule_digest"), res.get("valid"))]
    lines.append("  source_kind=%s one_per_source=%s status=%s max_items=%s" % (r.get("source_kind"), r.get("one_per_source"), r.get("status"), r.get("max_items")))
    lines.append("  question: %s" % json.dumps(r.get("question"), ensure_ascii=False))
    lines.append("  answer: %s" % json.dumps(r.get("answer"), ensure_ascii=False))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_validate(args) -> Outcome:
    req: dict[str, Any] = {"rule": _read_json(args.file, "qa rule")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("qa-rule-validate", req)
    lines = ["qa rule 校验：%s · issues=%s · rule_digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("rule_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_save(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "rule": _read_json(args.file, "qa rule")}
    res = core.call_ok("qa-rule-save", _write(req, args))
    lines = ["qa rule save：%s · rule=%s · digest=%s · path=%s" % (
        "already（幂等）" if res.get("already") else "saved", res.get("rule_id"), str(res.get("rule_digest"))[:16], res.get("path"))]
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ generate / show / list


def cmd_generate(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "graph_id": args.graph_id}
    if getattr(args, "rule_id", None):
        req["rule_id"] = args.rule_id
    res = core.call_ok("qa-generate", _write(req, args))
    s = res.get("set") or {}
    lines = ["qa generate：%s · set=%s · set_digest=%s · items=%s · ready=%s · rule=%s@%s" % (
        "already（幂等）" if res.get("already") else "created", res.get("set_id"), res.get("set_digest"),
        len(s.get("items") or []), s.get("ready"), s.get("rule_id"), s.get("rule_version"))]
    lines.append("source_graph: %s@%s · source_version_digest=%s" % (
        (s.get("source_graph") or {}).get("id"), str((s.get("source_graph") or {}).get("digest"))[:12], str(s.get("source_version_digest"))[:12]))
    for it in (s.get("items") or [])[:200]:
        lines.append("  #%s qa=%s [%s] Q: %s" % (it.get("ordinal"), it.get("id"), it.get("status"), it.get("question")))
        lines.append("      A: %s" % it.get("answer"))
        for r in it.get("source_refs") or []:
            lines.append("      src: source_id=%s kind=%s ref=%s v%s digest=%s path=%s locator=%s" % (
                r.get("source_id"), r.get("kind"), r.get("ref"), r.get("version"), str(r.get("digest"))[:16], r.get("path"), r.get("locator")))
    lines.append("下一步：nf qa show %s --root D；nf qa source-map %s --root D；nf qa confirm %s --item <qa_id> --confirm" % (res.get("set_id"), res.get("set_id"), res.get("set_id")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    res = core.call_ok("qa-show", req)
    s = res.get("set") or {}
    lines = ["qa set %s · %s · state=%s · ready=%s · items=%s · set_digest=%s%s" % (
        res.get("id"), s.get("title"), res.get("state"), res.get("ready"), res.get("item_count"), res.get("set_digest"), " · historical snapshot" if res.get("historical") else "")]
    lines.append("rule=%s@%s digest=%s rule_changed=%s · source_graph=%s@%s · source_version_digest=%s" % (
        s.get("rule_id"), s.get("rule_version"), str(s.get("rule_digest"))[:12], res.get("rule_changed"),
        (s.get("source_graph") or {}).get("id"), str((s.get("source_graph") or {}).get("digest"))[:12], str(s.get("source_version_digest"))[:12]))
    cnt = res.get("effective_status_counts") or {}
    lines.append("有效状态计数（confirmed 显示须过来源/状态门）：confirmed=%s needs_review=%s candidate=%s deleted=%s" % (
        cnt.get("confirmed"), cnt.get("needs_review"), cnt.get("candidate"), cnt.get("deleted")))
    sm = res.get("pending_summary") or {}
    if res.get("state") != "fresh":
        lines.append("pending: changed=%s added=%s removed=%s unchanged=%s（qa reproject 后应用）" % (sm.get("changed"), sm.get("added"), sm.get("removed"), sm.get("unchanged")))
    for it in res.get("items") or []:
        lines.extend(_item_lines(it))
    lines.extend(_issues_lines(res.get("issues")))
    hist = res.get("history") or []
    if hist:
        lines.append("history snapshots: " + ", ".join(str(h.get("digest"))[:12] for h in hist))
    lines.append("互跳：item→来源看每条的 source_refs.path（point-units/<ref>/v<ver>.json#statement）；来源→items 用 nf qa source-map %s --root D" % res.get("id"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = core.call_ok("qa-list", {"root": str(_root(args))})
    lines = ["qa sets：%s（invalid=%s）· root=%s" % (res.get("count"), len(res.get("invalid") or []), res.get("root"))]
    for it in res.get("sets") or []:
        p = it.get("pending") or {}
        sc = it.get("status_counts") or {}
        lines.append("  %-24s %-8s state=%-8s ready=%s items=%s c=%s/%s/%s/%s rule=%-18s digest=%s pending(changed=%s added=%s removed=%s unchanged=%s)  %s" % (
            it.get("id"), it.get("updated_at"), it.get("state"), it.get("ready"), it.get("item_count"),
            sc.get("candidate"), sc.get("needs_review"), sc.get("confirmed"), sc.get("deleted"),
            it.get("rule_id"), str(it.get("set_digest"))[:12], p.get("changed"), p.get("added"), p.get("removed"), p.get("unchanged"), it.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    res = core.call_ok("qa-history", {"root": str(_root(args)), "id": args.id})
    lines = ["qa set %s history：%s 个旧快照" % (res.get("id"), res.get("count"))]
    for h in res.get("history") or []:
        lines.append("  %s  updated_at=%s  %s" % (h.get("digest"), h.get("updated_at"), h.get("path")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_source_map(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    res = core.call_ok("qa-source-map", req)
    lines = ["qa source-map %s · state=%s · items=%s sources=%s links=%s · map_digest=%s" % (
        res.get("qa_set_id"), res.get("state"), res.get("item_count"), res.get("source_count"), res.get("link_count"), res.get("map_digest"))]
    for b in res.get("by_source") or []:
        lines.append("  source %s → %s item(s) [%s] kind=%s ref=%s rev=%s digest=%s current=%s" % (
            b.get("source_id"), b.get("count"), b.get("state"), b.get("kind"), b.get("ref"), b.get("recorded_version"), str(b.get("recorded_digest"))[:16], str(b.get("current_digest"))[:16]))
        lines.append("      path=%s locator=%s title=%s" % (b.get("path"), b.get("locator"), b.get("title")))
        for m in b.get("items") or []:
            lines.append("      → %s [%s/有效 %s] %s  (%s)" % (m.get("qa_id"), m.get("status"), m.get("effective_status"), m.get("question"), m.get("path")))
        for iv in b.get("issues") or []:
            lines.append("      ! [%s] %s" % (iv.get("code"), iv.get("message")))
    for m in res.get("missing") or []:
        lines.append("  MISSING source %s [%s] kind=%s ref=%s digest=%s: %s" % (m.get("source_id"), m.get("reason"), m.get("kind"), m.get("ref"), str(m.get("recorded_digest"))[:16], m.get("message")))
        for mi in m.get("items") or []:
            lines.append("      → %s [%s/有效 %s] %s" % (mi.get("qa_id"), mi.get("status"), mi.get("effective_status"), mi.get("question")))
    lines.extend(_issues_lines(res.get("issues")))
    lines.append("反向：每个 item 的 source_refs.path/locator 可跳回原 point 块；正向：本表 source→items。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    req: dict[str, Any] = {"set": _read_json(args.file, "qa set")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("qa-validate", req)
    lines = ["qa set 校验：%s · issues=%s · set_digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("set_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ write: confirm/edit/delete/reproject


def _write_result(res: dict[str, Any], verb: str, extra: list[str] | None = None) -> list[str]:
    lines = ["qa %s %s · %s -> %s · %s" % (
        verb, res.get("set_id"), str(res.get("previous_set_digest"))[:12], str(res.get("set_digest"))[:12],
        "already（幂等，未写盘）" if res.get("already") else "written")]
    if res.get("item_id"):
        lines.append("  item=%s status/effective: %s" % (res.get("item_id"), _status_label((res.get("item") or {}).get("status"), None, "fresh")))
    ch = res.get("changed") or []
    if ch:
        c = ch[0]
        after = c.get("after") or {}
        lines.append("  before_digest=%s after_digest=%s" % (str(c.get("before_digest"))[:12], str(c.get("after_digest"))[:12]))
        lines.append("  Q: %s" % after.get("question"))
        lines.append("  A: %s" % after.get("answer"))
        lines.append("  source_refs kept: %s" % json.dumps(after.get("source_refs"), ensure_ascii=False)[:700])
        lines.append("  edits=%s history=%s" % (len(after.get("edits") or []), len(after.get("history") or [])))
    if res.get("history"):
        lines.append("old snapshot: %s" % (res.get("history") or {}).get("path"))
    for e in extra or []:
        lines.append(e)
    return lines


def cmd_confirm(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "item_id": args.item}
    res = core.call_ok("qa-confirm", _write(req, args))
    after = res.get("item") or {}
    lines = _write_result(res, "confirm", ["确认后 status=%s（gate：来源有效且非 outdated 才可 confirmed）" % after.get("status")])
    return Outcome(result=res, human="\n".join(lines))


def cmd_edit(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "item_id": args.item}
    if getattr(args, "question", None) is not None:
        req["question"] = args.question
    if getattr(args, "answer", None) is not None:
        req["answer"] = args.answer
    res = core.call_ok("qa-edit", _write(req, args))
    after = res.get("item") or {}
    lines = _write_result(res, "edit", ["编辑后 status=%s（必须 needs_review；source_refs 保留；重确认需再次 qa confirm）" % after.get("status")])
    return Outcome(result=res, human="\n".join(lines))


def cmd_delete(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "item_id": args.item}
    res = core.call_ok("qa-delete", _write(req, args))
    after = res.get("item") or {}
    lines = _write_result(res, "delete", ["删除后 status=%s（tombstone 保留在 items[]，来源/历史仍在；source-map 仍列该 item）" % after.get("status")])
    return Outcome(result=res, human="\n".join(lines))


def cmd_reproject(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "rule_id", None):
        req["rule_id"] = args.rule_id
    res = core.call_ok("qa-reproject", _write(req, args))
    d = res.get("set") or {}
    lines = ["qa reproject %s：%s · %s -> %s · changed=%s added=%s removed=%s untouched=%s · rule_changed=%s" % (
        res.get("set_id"), "already（无变化，未写盘）" if res.get("already") else "reprojected",
        str(res.get("previous_set_digest"))[:12], str(res.get("set_digest"))[:12], len(res.get("changed") or []), len(res.get("added") or []), len(res.get("removed") or []), res.get("untouched"), res.get("rule_changed"))]
    for c in res.get("changed") or []:
        before = c.get("before") or {}
        after = c.get("after") or {}
        lines.append("  ~ %s  %s -> %s  path=%s" % (c.get("qa_id"), before.get("status"), after.get("status"), c.get("path")))
        lines.append("      before: Q=%r A=%r" % (before.get("question"), before.get("answer")))
        lines.append("      after : Q=%r A=%r" % (after.get("question"), after.get("answer")))
        for r in c.get("source_refs") or []:
            lines.append("      source → %s %s v%s digest=%s path=%s" % (r.get("source_id"), r.get("kind"), r.get("version"), str(r.get("digest"))[:16], r.get("path")))
    for a in res.get("added") or []:
        it = a.get("item") or {}
        lines.append("  + %s #%s [%s] Q=%r" % (a.get("qa_id"), a.get("ordinal"), it.get("status"), it.get("question")))
    for r in res.get("removed") or []:
        it = r.get("item") or {}
        lines.append("  - %s #%s [%s] Q=%r" % (r.get("qa_id"), r.get("ordinal"), it.get("status"), it.get("question")))
    if res.get("history"):
        lines.append("old snapshot: %s" % (res.get("history") or {}).get("path"))
    lines.append("step set_digest=%s · items=%s" % (d.get("set_digest"), len(d.get("items") or [])))
    return Outcome(result=res, human="\n".join(lines))
