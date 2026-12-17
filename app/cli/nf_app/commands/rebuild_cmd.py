"""V6-39 重建验证 CLI：rebuild verify / show / list / verify-report / save（nf-rebuild-report/1）。

- verify <order>：读已交付 order/run/lock/input-lock，在隔离临时目录按同输入真重建，逐 slot/file/output
  比 old/new digest+bytes，different 带 first_diff（offset/line/old/new 文本，二进制给 hex），
  输出 nf-rebuild-report/1；identical 才 exit 0，different→NF-RB-030，blocked→首个 blocker 码（报告仍在 result）。
  只读（不写数据根；唯一临时写为系统临时目录，结束清理）；--save --confirm --reason 走 rebuild-report-save 写 op。
- show <rb_id|report.json|->：显示已存报告（复算 report_digest/id/summary/verdict 自洽，被改拒绝）。
- verify-report <rb_id|report.json|->：复核报告自洽 + 给 root 时核对当前基线证据（stale→NF-RB-025）。
- list：列出 <root>/rebuild-reports/ 已保存报告（坏/被改进 invalid 不静默跳过）。
- save <rb_id|report.json|->：独立保存已存在报告（confirm+reason；旧报告不覆盖）。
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


def _read_stdin_json(what: str) -> Any:
    raw = sys.stdin.read()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-RB-017", message=f"{what} JSON 解析失败：{exc}", fix="从 stdin 传合法 JSON（- 表 stdin）") from exc


def _read_path_json(path: Path, what: str) -> Any:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-RB-017", message=f"读不到{what}文件：{path}（{exc}）", fix="检查路径；报告 id 用 nf rebuild list 查看") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-RB-017", message=f"{what} JSON 解析失败：{exc}", fix="报告文件损坏/被截断；从备份恢复或重新 rebuild verify") from exc


def _report_from_target(root: Path, target: str) -> tuple[dict, dict]:
    """返回 (report, op_req)。target: rb_... id / 报告 JSON 文件路径 / - (stdin)。"""
    if target == "-":
        doc = _read_stdin_json("报告")
        return doc, {"report": doc}
    p = Path(target)
    if p.is_file():
        doc = _read_path_json(p, "报告")
        return doc, {"report_path": str(p)}
    req: dict[str, Any] = {"root": str(root), "id": target}
    doc = _call("rebuild-report-show", req)
    return doc, req if isinstance(doc, dict) else req


def _pair(pair: Any) -> str:
    if not isinstance(pair, dict):
        return "∅"
    return f"{pair.get('digest')} ({pair.get('bytes')}B)"


def _state_tag(state: Any) -> str:
    return {
        "equal": "[EQUAL]",
        "different": "[DIFFERENT]",
        "missing": "[MISSING]",
        "extra": "[EXTRA]",
    }.get(str(state), f"[{str(state).upper()}]")


def _entry_lines(e: dict, indent: str = "  ") -> list[str]:
    lines = [
        f"{indent}{_state_tag(e.get('state'))} kind={e.get('kind')} key={e.get('key')} slot={e.get('slot')} path={e.get('path')}",
        f"{indent}  old={_pair(e.get('old'))} → new={_pair(e.get('new'))}",
    ]
    if e.get("relative_path"):
        lines.append(f"{indent}  relative_path={e.get('relative_path')}")
    fd = e.get("first_diff")
    if isinstance(fd, dict):
        lines.append(
            f"{indent}  first_diff: offset={fd.get('offset')} line={fd.get('line')} encoding={fd.get('encoding')} truncated={fd.get('truncated')}"
        )
        lines.append(f"{indent}    old: {fd.get('old')!r}")
        lines.append(f"{indent}    new: {fd.get('new')!r}")
    return lines


def _report_lines(report: dict) -> list[str]:
    sm = report.get("summary") or {}
    inputs = report.get("inputs") or {}
    run_ref = report.get("run_ref") or {}
    iso = report.get("isolation") or {}
    lines = [
        f"重建验证报告 {report.get('id')} · verdict={report.get('verdict')} · report_digest={report.get('report_digest')}",
        f"  order={report.get('order_id')} · run={run_ref.get('run_id')}@{run_ref.get('revision')} · run_dir={run_ref.get('run_dir')}",
        f"  summary: total={sm.get('total')} equal={sm.get('equal')} different={sm.get('different')} missing={sm.get('missing')} extra={sm.get('extra')} by_kind={sm.get('by_kind')}",
        f"  inputs: order_digest={inputs.get('order_digest')} pre_run_order_digest={inputs.get('pre_run_order_digest')}",
        f"          input_lock_digest={inputs.get('input_lock_digest')} run_lock_digest={inputs.get('run_lock_digest')} run_json_digest={inputs.get('run_json_digest')} plan_digest={inputs.get('plan_digest')}",
        f"  manifest: baseline={report.get('baseline_manifest_digest')} rebuild={report.get('rebuild_manifest_digest')}",
        f"  isolation: temp={iso.get('temp')} temp_root_cleaned={iso.get('temp_root_cleaned')} original_unchanged={iso.get('original_unchanged')} before={iso.get('original_digest_before')} after={iso.get('original_digest_after')}",
    ]
    if report.get("verdict") == "identical":
        lines.append("  通过：所有 slot/file/output 的 old/new digest+bytes 完全一致（同输入同字节）。")
    blockers = report.get("blockers") or []
    for b in blockers:
        lines.append(f"  BLOCKED [{b.get('code')}] path={b.get('path')} slot={b.get('slot')} · {b.get('message')} · fix: {b.get('fix')}")
    entries = report.get("entries") or []
    bad = [e for e in entries if e.get("state") != "equal"]
    show = bad if bad else entries
    if entries:
        lines.append(f"  entries（{'全部' if not bad else '非 equal 项'} {len(show)}/{len(entries)}；用 --entry <key|path|slot> 展开单项）：")
        for e in show:
            lines.extend(_entry_lines(e))
    else:
        lines.append("  entries: （空：重建前已 blocked，无可比条目）")
    return lines


def _entry_detail_lines(report: dict, selector: str) -> list[str]:
    sel = str(selector)
    matches = []
    for e in report.get("entries") or []:
        if not isinstance(e, dict):
            continue
        if sel in (e.get("key"), e.get("path"), e.get("relative_path"), e.get("slot")):
            matches.append(e)
    if not matches:
        raise AppError(
            "NF-RB-026",
            message=f"entry 未找到：{sel!r}（可用 key=kind:path / path / relative_path / slot 精确匹配）",
            fix="先 nf rebuild show <报告> 或 --json 看 report.entries[].key/path/slot",
            path="$.entry",
            result=report,
        )
    lines = [f"展开 entry：{sel}（匹配 {len(matches)} 项）"]
    for e in matches:
        lines.extend(_entry_lines(e, indent=""))
    return lines


def _run_req(args, req: dict[str, Any]) -> None:
    sel = getattr(args, "run", None)
    if not sel:
        return
    s = str(sel).strip()
    if not s:
        return
    if s.isdigit():
        req["run_index"] = int(s)
    elif "/" in s or "\\" in s or s.startswith("runs"):
        req["run_dir"] = s.replace("\\", "/").rstrip("/")
    else:
        req["run_id"] = s


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "order_id": args.order_id}
    _run_req(args, req)
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "max_preview_bytes", None) is not None:
        req["max_preview_bytes"] = int(args.max_preview_bytes)
    if getattr(args, "temp_dir", None):
        req["temp_dir"] = args.temp_dir
    save = bool(getattr(args, "save", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if save:
        if not bool(getattr(args, "confirm", False)):
            raise AppError(
                "NF-RB-021",
                message="保存重建报告被拒绝：缺少显式 --confirm",
                fix="先看 rebuild verify 的报告 id/report_digest/verdict，再带 --save --confirm --reason <原因> 重试",
                path="$.confirm",
            )
        if not reason:
            raise AppError("NF-RB-022", message="保存重建报告被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    report = _call("rebuild-verify", req)
    if not isinstance(report, dict) or report.get("schema") != "nf-rebuild-report/1":
        raise AppError("NF-RB-016", message="rebuild-verify 未返回 nf-rebuild-report/1", fix="升级/重建 nf-app-core")
    lines = _entry_detail_lines(report, args.entry) if getattr(args, "entry", None) else _report_lines(report)
    result: Any = report
    if save:
        sreq: dict[str, Any] = {
            "root": str(root),
            "report": report,
            "confirm": True,
            "reason": reason,
            "by": getattr(args, "by", None) or "user",
            "at": getattr(args, "at", None) or report.get("created_at") or "",
        }
        saved = _call("rebuild-report-save", sreq)
        lines.append(
            f"已保存重建报告：{saved.get('path')}（report_id={saved.get('report_id')} already={saved.get('already')} by={saved.get('by')} reason={saved.get('reason')}）"
        )
        result = {"report": report, "saved": saved}
    verdict = report.get("verdict")
    if verdict != "identical" and not bool(getattr(args, "json", False)):
        sys.stderr.write("\n".join(lines) + "\n")
    if verdict == "blocked":
        blockers = report.get("blockers") or []
        first = blockers[0] if blockers and isinstance(blockers[0], dict) else {}
        raise AppError(
            str(first.get("code") or "NF-RB-031"),
            message=str(first.get("message") or f"重建验证被阻断（verdict=blocked，{len(blockers)} 个 blocker）"),
            fix=str(first.get("fix") or "按 blockers[].fix 修复后重跑"),
            path=first.get("path"),
            result=result,
        )
    if verdict != "identical":
        bad = [e for e in report.get("entries") or [] if isinstance(e, dict) and e.get("state") != "equal"]
        sample = ", ".join(f"{e.get('kind')}:{e.get('path')}" for e in bad[:6])
        raise AppError(
            "NF-RB-030",
            message=f"重建验证未通过：verdict={verdict}；{len(bad)} 项 different/missing/extra：{sample}",
            fix="按 entries[].key/path/slot 与 first_diff.offset/line/old/new 定位差异；修因或重新交付后重跑，不要手改原交付冒充一致",
            path=(bad[0].get("relative_path") or bad[0].get("path")) if bad else "$",
            result=result,
        )
    return Outcome(result=result, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    target = args.target
    if target == "-":
        doc = _read_stdin_json("报告")
        report = _call("rebuild-report-show", {"report": doc})
    else:
        p = Path(target)
        if p.exists():
            req = {"report_path": str(p)}
        else:
            req = {"root": str(root), "id": target}
        report = _call("rebuild-report-show", req)
    if not isinstance(report, dict):
        raise AppError("NF-RB-017", message="rebuild-report-show 未返回报告对象", fix="升级/重建 nf-app-core")
    lines = _entry_detail_lines(report, args.entry) if getattr(args, "entry", None) else _report_lines(report)
    return Outcome(result=report, human="\n".join(lines))


def cmd_verify_report(args) -> Outcome:
    explicit_root = getattr(args, "root", None)
    root = Path(explicit_root).expanduser().resolve() if explicit_root else Path.cwd().resolve()
    target = args.target
    if target == "-":
        doc = _read_stdin_json("报告")
        req: dict[str, Any] = {"report": doc}
        if explicit_root:
            req["root"] = str(root)
    else:
        p = Path(target)
        if p.exists():
            req = {"report_path": str(p)}
            if explicit_root:
                req["root"] = str(root)
        else:
            req = {"root": str(root), "id": target}
    v = _call("rebuild-report-verify", req)
    if not isinstance(v, dict):
        raise AppError("NF-RB-016", message="rebuild-report-verify 未返回对象", fix="升级/重建 nf-app-core")
    lines = [
        f"报告复核：ok={v.get('ok')} valid={v.get('valid')} report_id={v.get('report_id')} report_verdict={v.get('report_verdict')}",
        f"  digest_match={v.get('digest_match')} id_match={v.get('id_match')} schema_ok={v.get('schema_ok')} summary_ok={v.get('summary_ok')} verdict_ok={v.get('verdict_ok')}",
        f"  report_digest={v.get('report_digest')}",
        f"  computed_digest={v.get('computed_digest')}",
        f"  entries_checked={v.get('entries_checked')} evidence_checked={v.get('evidence_checked')} verify_digest={v.get('verify_digest')}",
    ]
    for i in v.get("issues") or []:
        lines.append(f"  问题 [{i.get('code')}] {i.get('path')} · {i.get('message')} · fix: {i.get('fix')}")
    if not v.get("ok"):
        issues = v.get("issues") or []
        first = issues[0] if issues and isinstance(issues[0], dict) else {}
        raise AppError(
            str(first.get("code") or "NF-RB-019"),
            message=str(first.get("message") or "重建报告复核失败（被改/不自洽/基线已变）"),
            fix=str(first.get("fix") or "恢复原报告或重新 rebuild verify"),
            path=first.get("path"),
            result=v,
        )
    return Outcome(result=v, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    doc = _call("rebuild-report-list", {"root": str(root)})
    if not isinstance(doc, dict):
        raise AppError("NF-RB-016", message="rebuild-report-list 未返回对象", fix="升级/重建 nf-app-core")
    lines = [f"已保存重建报告：{doc.get('count')} 份（root={doc.get('root')}；目录 <root>/rebuild-reports/，旧报告不覆盖）"]
    for r in doc.get("reports") or []:
        lines.append(
            f"  {r.get('id')} · verdict={r.get('verdict')} · valid={r.get('valid')} issues={r.get('issues_count')} · order={r.get('order_id')} run={r.get('run_id')} · report_digest={r.get('report_digest')} · {r.get('created_at')} · {r.get('path')}"
        )
    if not doc.get("reports"):
        lines.append("  （暂无已保存报告；nf rebuild verify <order> --save --confirm --reason <原因> 保存）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] id={inv.get('id')} code={inv.get('code')} message={inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    root = _root(args)
    target = args.target
    if target == "-":
        doc = _read_stdin_json("报告")
    else:
        p = Path(target)
        if p.is_file():
            doc = _read_json_or_err(p)
        else:
            doc = _call("rebuild-report-show", {"root": str(root), "id": target})
    reason = (getattr(args, "reason", None) or "").strip()
    req: dict[str, Any] = {
        "root": str(root),
        "report": doc,
        "confirm": bool(getattr(args, "confirm", False)),
        "reason": reason,
        "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    saved = _call("rebuild-report-save", req)
    if not isinstance(saved, dict):
        raise AppError("NF-RB-016", message="rebuild-report-save 未返回对象", fix="升级/重建 nf-app-core")
    lines = [
        f"已保存重建报告 {saved.get('report_id')} → {saved.get('path')}（already={saved.get('already')} report_digest={saved.get('report_digest')} by={saved.get('by')} reason={saved.get('reason')} confirm={saved.get('confirm')}）"
    ]
    return Outcome(result=saved, human="\n".join(lines))


def _read_json_or_err(p: Path) -> Any:
    return _read_path_json(p, "报告")
