"""V6-33 形态间一致性检查 CLI：nf consistency policy list/show/validate/save / check / list / show / verify。
- 读：policy list/show/validate、check（不落盘）、report list/show/verify 只读免 consent。
- 写：policy save、check --save（内部调 consistency-report-save）必须 --confirm；不静默覆盖旧 policy/旧 report。
- check 只读 graph/deck/qa/卡片/问答/源正文；修复只给既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject 建议。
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
        raise AppError("NF-E-003", message=f"缺{what}文件", fix="给出 JSON 文件路径（- 表示 stdin）")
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


def _report_lines(r: dict[str, Any]) -> list[str]:
    sm = r.get("summary") or {}
    lines = ["consistency check：policy=%s@%s · passed=%s · units=%s consistent=%s mismatch=%s missing=%s unknown=%s · observations=%s (match=%s mismatch=%s missing=%s unknown=%s)" % (
        r.get("policy_id"), r.get("policy_version"), sm.get("passed"), sm.get("units"), sm.get("consistent"), sm.get("mismatch"),
        sm.get("missing"), sm.get("unknown"), sm.get("observations"), sm.get("matched"), sm.get("mismatched"),
        sm.get("missing_observations"), sm.get("unknown_observations"))]
    lines.append("report id=%s · report_digest=%s" % (r.get("id"), r.get("report_digest")))
    sg = r.get("source_graph") or {}
    lines.append("source_graph: id=%s declared=%s current=%s" % (sg.get("id"), str(sg.get("declared_digest"))[:12], str(sg.get("current_digest"))[:12]))
    for inp in r.get("inputs") or []:
        lines.append("input form=%-8s kind=%-16s id=%s digest=%s path=%s" % (inp.get("form"), inp.get("kind"), inp.get("id"), inp.get("digest"), inp.get("path")))
    for u in r.get("units") or []:
        lines.append("  [%s] %s kind=%s field=%s match=%s source=%s expected=%r" % (
            str(u.get("state")).upper(), u.get("unit_id"), u.get("kind"), u.get("field"), u.get("match"), u.get("source_id"), u.get("expected")))
        for o in u.get("observations") or []:
            extra = ""
            if o.get("state") in ("missing", "unknown"):
                extra = " reason=%s" % o.get("reason")
            lines.append("      %-8s %-10s %-28s found=%r%s" % (o.get("form"), o.get("state"), o.get("path"), o.get("found"), extra))
    for m in r.get("mismatches") or []:
        lines.append("  MISMATCH unit=%s form=%s path=%s field=%s expected=%r found=%r digest=%s" % (
            m.get("unit_id"), m.get("form"), m.get("path"), m.get("field"), m.get("expected"), m.get("found"), str(m.get("digest"))[:12]))
    for rep in r.get("repairs") or []:
        lines.append("  FIX[%s, requires_confirm=%s] %s" % (rep.get("action"), rep.get("requires_confirm"), rep.get("command")))
    lines.extend(_issues_lines(r.get("issues")))
    for w in r.get("warnings") or []:
        lines.append("  WARN [%s] path=%s: %s" % (w.get("code"), w.get("path"), w.get("message")))
    return lines


# ------------------------------------------------------------------ policy


def cmd_policy_list(args) -> Outcome:
    res = core.call_ok("consistency-policy-list", {"root": str(_root(args))})
    lines = ["consistency policies：%s（invalid=%s）· root=%s" % (res.get("count"), len(res.get("invalid") or []), res.get("root"))]
    for it in res.get("policies") or []:
        lines.append("  %-24s v%-8s valid=%-5s units=%-3s digest=%s  %s" % (
            it.get("id"), it.get("version"), it.get("valid"), it.get("units_count"), str(it.get("policy_digest"))[:12], it.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_policy_show(args) -> Outcome:
    res = core.call_ok("consistency-policy-show", {"root": str(_root(args)), "id": args.id})
    p = res.get("policy") or {}
    lines = ["consistency policy %s · %s · v%s · valid=%s · policy_digest=%s" % (
        res.get("id"), p.get("title"), p.get("version"), res.get("valid"), res.get("policy_digest"))]
    lines.append("source_graph=%s@%s · units=%s" % ((p.get("source_graph") or {}).get("id"), str((p.get("source_graph") or {}).get("digest"))[:12], len(p.get("units") or [])))
    for u in p.get("units") or []:
        lines.append("  unit %-24s kind=%-10s source=%-12s field=%-9s forms=%s" % (u.get("id"), u.get("kind"), u.get("source_id"), u.get("field"), ",".join(u.get("forms") or [])))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_policy_validate(args) -> Outcome:
    req: dict[str, Any] = {"policy": _read_json(args.file, "consistency policy")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("consistency-policy-validate", req)
    lines = ["consistency policy 校验：%s · issues=%s · digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("policy_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_policy_save(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "policy": _read_json(args.file, "consistency policy")}
    req = _write(req, args)
    if getattr(args, "replace", False):
        req["replace"] = True
    res = core.call_ok("consistency-policy-save", req)
    lines = ["consistency policy save：%s · id=%s · digest=%s · path=%s%s" % (
        "already（幂等）" if res.get("already") else ("replaced（旧声明被显式覆盖）" if res.get("replaced") else "saved"),
        res.get("policy_id"), str(res.get("policy_digest"))[:16], res.get("path"), "")]
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ check / reports


def cmd_check(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "policy_id": args.policy_id}
    artifacts: dict[str, str] = {}
    if getattr(args, "deck", None):
        artifacts["cards"] = args.deck
    if getattr(args, "qa_set", None):
        artifacts["qa"] = args.qa_set
    if artifacts:
        req["artifacts"] = artifacts
    report = core.call_ok("consistency-check", req)
    lines = _report_lines(report)
    result: dict[str, Any] = report
    if getattr(args, "save", False):
        sreq: dict[str, Any] = {"root": str(_root(args)), "report": report}
        sreq = _write(sreq, args)
        saved = core.call_ok("consistency-report-save", sreq)
        result = {"report": report, "save": saved}
        lines.append("saved report：%s · id=%s · path=%s" % (
            "already（幂等，未覆盖）" if saved.get("already") else "saved", saved.get("report_id"), saved.get("path")))
    return Outcome(result=result, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = core.call_ok("consistency-report-list", {"root": str(_root(args))})
    lines = ["consistency reports：%s（invalid=%s）· root=%s" % (res.get("count"), len(res.get("invalid") or []), res.get("root"))]
    for it in res.get("reports") or []:
        sm = it.get("summary") or {}
        lines.append("  %-20s valid=%-5s passed=%-5s units=%s mismatch=%s missing=%s unknown=%s policy=%s@%s digest=%s %s" % (
            it.get("id"), it.get("valid"), sm.get("passed"), sm.get("units"), sm.get("mismatch"), sm.get("missing"), sm.get("unknown"),
            it.get("policy_id"), it.get("policy_version"), str(it.get("report_digest"))[:12], it.get("created_at")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = core.call_ok("consistency-report-show", {"root": str(_root(args)), "id": args.id})
    lines = ["consistency report %s · valid=%s · current=%s · stale=%s · path=%s" % (
        res.get("id"), res.get("valid"), res.get("current"), res.get("stale"), res.get("path"))]
    if isinstance(res.get("report"), dict):
        lines.extend(_report_lines(res["report"]))
    lines.extend(_issues_lines(res.get("issues")))
    for sr in res.get("stale_reasons") or []:
        lines.append("  STALE [%s] %s" % (sr.get("code"), sr.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    req: dict[str, Any] = {}
    if getattr(args, "file", None):
        req["report"] = _read_json(args.file, "consistency report")
    elif getattr(args, "id", None):
        req["id"] = args.id
        if getattr(args, "root", None):
            req["root"] = str(_root(args))
        else:
            # verify by id still needs root to load saved report; default cwd like other subcommands
            req["root"] = str(_root(args))
    else:
        raise AppError("NF-CONS-001", message="consistency verify 需要 report_id 或 --file report.json", fix="nf consistency verify <report_id> --root D 或 nf consistency verify --file report.json")
    res = core.call_ok("consistency-report-verify", req)
    lines = ["consistency verify：%s · valid=%s · issues=%s · report_digest=%s · recomputed=%s · current=%s · stale=%s" % (
        "有效" if res.get("valid") else "无效", res.get("valid"), res.get("error_count"), res.get("report_digest"), res.get("recomputed_digest"), res.get("current"), res.get("stale"))]
    lines.extend(_issues_lines(res.get("issues")))
    for sr in res.get("stale_reasons") or []:
        lines.append("  STALE [%s] %s" % (sr.get("code"), sr.get("message")))
    return Outcome(result=res, human="\n".join(lines))
