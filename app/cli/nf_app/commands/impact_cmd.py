"""V6-40 输入→产物影响面 CLI：impact analyze / apply / rebuild / save / show / verify / list（nf-change-impact/1）。

- analyze（只读）：给定 proposed change / changes / input-lock diff，读真实依赖，输出跨形态受影响清单
  （slot/段/卡/QA/preview/consistency/output + 中间 source 节点）与 rebuild_plan；不写任何字节。
- apply/rebuild（写 op：confirm+reason）：只执行 rebuild_plan 中 auto=true 的既有 reproject op
  （projection→card→qa，仅受影响项）；失败整体回滚（原子失败）；结果给 changed_artifacts 与 reanalysis。
- save（写 op：confirm+reason）：把报告存到 <root>/impact-reports/<id>.json（旧报告不覆盖）。
- show/verify/list（只读）：展示/复核/列出已存报告；verify 给 --root 时比对当前证据快照（stale 不假绿）。
"""

from __future__ import annotations

import json
import sys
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


def _read_text_target(target: str, what: str) -> str:
    if target == "-":
        return sys.stdin.read()
    p = Path(target)
    try:
        return p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-CI-012", message=f"读不到{what}文件：{target}（{exc}）", fix="检查路径；或把 JSON 放文件后给路径，- 表 stdin") from exc


def _parse_json_text(raw: str, what: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CI-001", message=f"{what} JSON 解析失败：{exc}", fix="检查 JSON 语法（UTF-8、无 BOM）；--change 可给内联 JSON 或 @文件/文件路径") from exc


def _json_arg(value: str | None, what: str) -> Any:
    if value is None:
        return None
    raw = value
    if raw == "-":
        raw = sys.stdin.read()
    elif raw.startswith("@"):
        raw = _read_text_target(raw[1:], what)
    elif Path(raw).is_file():
        raw = _read_text_target(raw, what)
    return _parse_json_text(raw, what)


def _target_arg(args) -> str:
    target = getattr(args, "target", None) or getattr(args, "report_id", None)
    if not target:
        raise AppError("NF-CI-001", message="缺报告：给位置参数 imp_id|report.json|- 或 --report-id <imp_id>", fix="nf impact list --root 看已存报告；或由 nf impact analyze 生成 report JSON")
    return target


def _target_req(root: Path, target: str) -> tuple[dict, dict]:
    """返回 (用于显示的 report?, 用于调用的 req)。target: imp_id / report.json / -。"""
    if target == "-":
        doc = _parse_json_text(sys.stdin.read(), "影响报告")
        if not isinstance(doc, dict):
            raise AppError("NF-CI-012", message="影响报告顶层必须是 object", fix="传 nf-change-impact/1 报告 JSON")
        return doc, {"report": doc}
    p = Path(target)
    if p.is_file():
        doc = _parse_json_text(_read_text_target(target, "影响报告"), "影响报告")
        if not isinstance(doc, dict):
            raise AppError("NF-CI-012", message="影响报告顶层必须是 object", fix="传 nf-change-impact/1 报告 JSON")
        return doc, {"report": doc}
    return {}, {"root": str(root), "id": target}


def _change_lines(report: dict, indent: str = "  ") -> list[str]:
    dif = report.get("diff") or {}
    lines = []
    if dif:
        lines.append(f"{indent}diff: from={dif.get('from_id')} → to={dif.get('to_id')} diff_digest={dif.get('diff_digest')}")
    for c in report.get("changes") or []:
        lines.append(f"{indent}change: kind={c.get('kind')} target={c.get('target')} old={str(c.get('old_digest'))[:16]}… → new={str(c.get('new_digest'))[:16]}…")
    return lines


def _tag(a: dict) -> str:
    nd = a.get("new_digest")
    nds = str(nd)[:12] + "…" if nd else "unknown"
    return "[%s/%s]" % (str(a.get("kind") or "").upper(), str(a.get("artifact", {}).get("kind") or ""))


def report_lines(report: dict) -> list[str]:
    sm = report.get("summary") or {}
    lines = [
        f"影响面报告 {report.get('id')} · mode={report.get('mode')} · report_digest={report.get('report_digest')} · complete={report.get('complete')}",
    ]
    lines.extend(_change_lines(report))
    lines.append(f"  summary: affected={sm.get('affected')} evaluated={sm.get('evaluated')} leaf_affected={sm.get('evaluated_leaf_affected')} unaffected={(report.get('unaffected') or {}).get('count')}")
    lines.append(f"  by_kind={sm.get('by_kind')} by_form={sm.get('by_form')}")
    affected = report.get("affected") or []
    if affected:
        lines.append("  affected（按 form/kind 清单）：")
        groups: dict[str, list[dict]] = {}
        for a in affected:
            groups.setdefault(str(a.get("form") if a.get("form") is not None else "none"), []).append(a)
        for form in sorted(groups):
            lines.append(f"    [{form}]")
            for a in groups[form]:
                nd = a.get("new_digest")
                ndtxt = (str(nd)[:12] + "…") if nd else "unknown"
                lines.append("      %s %s path=%s id=%s source=%s old=%s → new=%s (%s) reason=%s op=%s" % (
                    _tag(a), a.get("artifact", {}).get("id"), a.get("path"), a.get("id"), a.get("source_id"),
                    str(a.get("old_digest"))[:12] + "…", ndtxt, a.get("new_digest_state"), a.get("reason"), a.get("rebuild_op")))
                if a.get("locator"):
                    lines.append(f"        locator={a.get('locator')}")
    else:
        lines.append("  affected: （空）explicit none — 只代表已扫描并对上的引用为空，不代表未来新增引用也安全")
    plan = report.get("rebuild_plan") or []
    lines.append(f"  rebuild_plan（{len(plan)} 组；auto=true 由 impact apply 仅对受影响项执行）：")
    for p in plan:
        art = p.get("artifact") or {}
        lines.append("    #%s %s %s:%s auto=%s affected=%s expected=%s" % (p.get("order"), p.get("rebuild_op"), art.get("kind"), art.get("id"), p.get("auto"), len(p.get("affected_ids") or []), str(p.get("expected_digest"))[:12]))
    for w in report.get("warnings") or []:
        lines.append("  ! warning %s %s: %s -> 修：%s" % (w.get("code"), w.get("path"), w.get("message"), w.get("fix")))
    for b in report.get("blockers") or []:
        lines.append("  ✗ blocker %s %s: %s -> 修：%s" % (b.get("code"), b.get("path"), b.get("message"), b.get("fix")))
    return lines


def _result_lines(res: dict) -> list[str]:
    lines = [
        f"影响面 apply 结果 {res.get('id')} · applied={res.get('applied')} · report={res.get('report_id')} · result_digest={res.get('result_digest')}",
        f"  changed_artifacts: {[(c.get('kind'), c.get('id')) for c in res.get('changed_artifacts') or []]}",
        f"  untouched_count={res.get('untouched_count')} before_snapshot={res.get('before_snapshot_digest')} after_snapshot={res.get('after_snapshot_digest')}",
    ]
    for o in res.get("ops") or []:
        a = o.get("artifact") or {}
        lines.append("  op %s %s:%s already=%s changed=%s ids=%s untouched=%s before=%s after=%s" % (
            o.get("rebuild_op"), a.get("kind"), a.get("id"), o.get("already"), o.get("changed_count"), o.get("changed_ids"), o.get("untouched"),
            str(a.get("digest_before"))[:12], str(a.get("digest_after"))[:12]))
    for n in res.get("not_executed") or []:
        lines.append("  not_executed %s %s:%s reason=%s" % (n.get("rebuild_op"), (n.get("artifact") or {}).get("kind"), (n.get("artifact") or {}).get("id"), n.get("reason")))
    ra = res.get("reanalysis") or {}
    if "error" in ra:
        lines.append(f"  reanalysis error: {ra['error']}")
    else:
        lines.append("  reanalysis（同 changes 重析）affected=%s complete=%s by_kind=%s report_digest=%s" % (ra.get("affected"), ra.get("complete"), ra.get("by_kind"), ra.get("report_digest")))
    return lines


def cmd_analyze(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "diff", None):
        raw = _read_text_target(args.diff, "input-lock diff") if args.diff != "-" else sys.stdin.read()
        req["diff"] = _parse_json_text(raw, "input-lock diff")
    elif getattr(args, "change", None):
        req["change"] = _json_arg(args.change, "change")
    elif getattr(args, "changes", None):
        req["changes"] = _json_arg(args.changes, "changes")
    elif getattr(args, "kind", None):
        for k in ("kind", "target"):
            v = getattr(args, k, None)
            if v is not None:
                req[k] = v
        for k in ("old_digest", "new_digest", "source"):
            v = getattr(args, k, None)
            if v is not None:
                req[k] = v
    if getattr(args, "mode", None):
        req["mode"] = args.mode
    if getattr(args, "at", None):
        req["at"] = args.at
    report = _call("impact-analyze", req)
    if not isinstance(report, dict) or report.get("schema") != "nf-change-impact/1":
        raise AppError("NF-CI-008", message="impact-analyze 未返回 nf-change-impact/1", fix="升级/重建 nf-app-core")
    return Outcome(result=report, human="\n".join(report_lines(report)))


def cmd_apply(args) -> Outcome:
    root = _root(args)
    _, req = _target_req(root, _target_arg(args))
    req["root"] = str(root)
    if getattr(args, "confirm", False):
        req["confirm"] = True
    if getattr(args, "reason", None) is not None:
        req["reason"] = args.reason
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("impact-apply", req)
    if not isinstance(res, dict) or res.get("schema") != "nf-impact-rebuild-result/1":
        raise AppError("NF-CI-008", message="impact-apply 未返回 nf-impact-rebuild-result/1", fix="升级/重建 nf-app-core")
    return Outcome(result=res, human="\n".join(_result_lines(res)))


def cmd_save(args) -> Outcome:
    root = _root(args)
    doc, _ = _target_req(root, args.target)
    if not doc:
        raise AppError("NF-CI-012", message="impact save 需要报告文件或 -（stdin）；已存报告用 show/verify", fix="传 report JSON 文件或 -；先 nf impact analyze 生成")
    req: dict[str, Any] = {"root": str(root), "report": doc}
    if getattr(args, "confirm", False):
        req["confirm"] = True
    if getattr(args, "reason", None) is not None:
        req["reason"] = args.reason
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("impact-report-save", req)
    lines = [
        f"影响报告保存：{res.get('report_id')} · saved={res.get('saved')} already={res.get('already')} path={res.get('path')}",
        f"  report_digest={res.get('report_digest')} · by={res.get('by')} at={res.get('at')}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    doc, req = _target_req(root, _target_arg(args))
    req.setdefault("root", str(root))
    report = _call("impact-report-show", req)
    return Outcome(result=report, human="\n".join(report_lines(report)))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    doc, req = _target_req(root, _target_arg(args))
    req.setdefault("root", str(root))
    v = _call("impact-report-verify", req)
    lines = [
        f"影响报告复核：{v.get('report_id')} · ok={v.get('ok')} valid={v.get('valid')} stale={v.get('stale')} snapshot_checked={v.get('snapshot_checked')}/{v.get('snapshot_matches')}",
        f"  digest: recorded={v.get('report_digest')} computed={v.get('computed_digest')} match={v.get('digest_match')} id_match={v.get('id_match')} schema_ok={v.get('schema_ok')}",
        f"  current_snapshot_digest={v.get('current_snapshot_digest')} verify_digest={v.get('verify_digest')}",
    ]
    for it in v.get("issues") or []:
        lines.append("  ! %s %s: %s -> 修：%s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    if v.get("stale"):
        lines.append("  结论：证据快照已变（stale）——报告仍是当时证据，不是当前状态；对当前 root 重新 nf impact analyze")
    return Outcome(result=v, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("impact-report-list", {"root": str(root)})
    lines = [f"影响报告列表 count={res.get('count')} · invalid={len(res.get('invalid') or [])}"]
    for r in res.get("reports") or []:
        lines.append("  %s mode=%s valid=%s affected=%s complete=%s digest=%s path=%s" % (r.get("id"), r.get("mode"), r.get("valid"), r.get("affected"), r.get("complete"), str(r.get("report_digest"))[:12], r.get("path")))
    for r in res.get("invalid") or []:
        lines.append("  ! invalid %s %s: %s" % (r.get("id"), r.get("code"), r.get("message")))
    return Outcome(result=res, human="\n".join(lines))
