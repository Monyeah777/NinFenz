"""V6-42 样例回归集 CLI：nf regression suite validate/save/list/show · run · report show/verify/list/save · deliverable。

- suite：nf-regression-suite/1（包/做法绑定 + cases 输入 digest + expected digest/断言 + covers）。
- run：对每 case 真实调用既有 op（form-sample-verify/export、rebuild-verify、order-can-build ...），不假通过；
  逐例 pass/fail/skipped + expected/actual + assertions path/op/expected/actual/state + diff/first_diff；summary/report_digest 可复算。
  --changed <asset/path> 按 covers/输入文件依赖只选受影响 case，其余显式 skipped；无 covers → 显式 unknown 并按 fail-safe 重跑+warning。
- deliverable：包/做法无 suite、0 case、不可执行或版本不符 → deliverable=false + reason/fix。
- --save 走写 op（confirm + reason）；失败（verdict=failed）exit 1 且 result 仍带完整报告（看 diff/issues/first_diff）。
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


def _load_json_file(p: Path, what: str, code: str = "NF-REG-002") -> Any:
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError(code, message=f"读不到{what}文件：{p}（{exc}）", fix="检查路径；或先 nf regression suite list / report list 查看", path=str(p)) from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError(code, message=f"{what}不是合法 JSON：{p}（{exc}）", fix="给合法 JSON 文件或 -（stdin）", path=str(p)) from exc


def _read_stdin_json(what: str) -> Any:
    try:
        return json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        raise AppError("NF-REG-001", message=f"stdin 的{what}不是合法 JSON：{exc}", fix="给合法 JSON", path="-") from exc


def _load_suite_arg(value: str) -> dict:
    if value == "-":
        obj = _read_stdin_json("suite")
    else:
        obj = _load_json_file(Path(value), "suite", "NF-REG-002")
    if not isinstance(obj, dict):
        raise AppError("NF-REG-001", message="suite 必须是 JSON object", fix="给 nf-regression-suite/1 JSON 对象", path=value)
    return obj


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, ensure_ascii=False)


def _suite_lines(s: dict) -> list[str]:
    bind = []
    if s.get("pack_id"):
        bind.append(f"pack={s.get('pack_id')}@{s.get('pack_version')}")
    if s.get("recipe_id"):
        bind.append(f"recipe={s.get('recipe_id')}@{s.get('recipe_version')}")
    lines = [
        f"suite {s.get('id')} v{s.get('version')} · {s.get('schema')} · suite_digest={s.get('suite_digest')} · cases={len(s.get('cases') or [])} · {' '.join(bind) or '（未绑定 pack/recipe）'}",
    ]
    if s.get("title"):
        lines.append(f"  title: {s.get('title')}")
    for c in s.get("cases") or []:
        exp = c.get("expected") or {}
        inp = c.get("input") or {}
        lines.append(
            f"  [CASE] {c.get('id')} · kind={c.get('kind')} · op={inp.get('op')} · input_digest={str(c.get('input_digest'))[:16]}… · files={len(inp.get('files') or [])} · expected.exit={exp.get('exit')} · expected.digest={str(exp.get('digest'))[:16] if exp.get('digest') else None} · assertions={len(exp.get('assertions') or [])} · covers={c.get('covers') or []}"
        )
    return lines


def _issue_lines(issues: list, indent: str = "    ") -> list[str]:
    out = []
    for it in issues or []:
        if isinstance(it, dict):
            out.append(f"{indent}[ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}" + (f" · fix: {it.get('fix')}" if it.get('fix') else ""))
        else:
            out.append(f"{indent}[ISSUE] {it}")
    return out


def _case_lines(c: dict) -> list[str]:
    st = c.get("status")
    tag = {"pass": "[PASS]", "fail": "[FAIL]", "skipped": "[SKIP]", "error": "[ERROR]"}.get(st, f"[{st}]")
    actual = c.get("actual") or {}
    lines = []
    head = f"  {tag} {c.get('case_id')} · kind={c.get('kind')} · status={st}"
    if st == "skipped":
        head += f" · reason={c.get('skip_reason')}（未重跑）"
        lines.append(head)
        return lines
    head += f" · exit={actual.get('exit')} · digest={str(actual.get('digest'))[:16] if actual.get('digest') else None}…"
    if actual.get("error"):
        e = actual["error"]
        head += f" · child_error={e.get('code')}@{e.get('path')}"
    lines.append(head)
    checks = c.get("assertions") or []
    failed = [x for x in checks if x.get("state") == "fail"]
    lines.append(f"    checks: {len(checks) - len(failed)}/{len(checks)} pass" + (f" · failed={len(failed)}" if failed else ""))
    for chk in failed:
        lines.append(f"    [FAIL-CHECK] kind={chk.get('kind')} path={chk.get('path')} op={chk.get('op')} expected={_fmt(chk.get('expected'))} actual={_fmt(chk.get('actual'))}")
    d = c.get("diff")
    if isinstance(d, dict):
        lines.append(f"    diff: kind={d.get('kind')} path={d.get('path')} · {d.get('message', '')}")
    fd = c.get("first_diff")
    if isinstance(fd, dict):
        loc = fd.get("path")
        ex = fd.get("expected")
        ac = fd.get("actual")
        lines.append(f"    first_diff @ {loc} · expected={_fmt(ex)[:160]} · actual={_fmt(ac)[:160]}" + (f" · char_offset={fd.get('char_offset')}" if fd.get("char_offset") is not None else ""))
        if fd.get("expected_context") is not None or fd.get("actual_context") is not None:
            lines.append(f"      expected_context={_fmt(fd.get('expected_context'))}")
            lines.append(f"      actual_context={_fmt(fd.get('actual_context'))}")
    for it in c.get("issues") or []:
        if isinstance(it, dict):
            lines.append(f"    [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}")
    return lines


def _report_lines(rep: dict) -> list[str]:
    sm = rep.get("summary") or {}
    sel = rep.get("selection") or {}
    lines = [
        f"回归报告 {rep.get('id')} · {rep.get('schema')} · suite={rep.get('suite_id')}@{rep.get('suite_version')} · suite_digest={rep.get('suite_digest')}",
        f"  report_digest={rep.get('report_digest')} · created_at={rep.get('created_at')}",
        f"  verdict={sm.get('verdict')} · total={sm.get('total')} selected={sm.get('selected')} passed={sm.get('passed')} failed={sm.get('failed')} skipped={sm.get('skipped')} errors={sm.get('errors')} assertions={sm.get('assertions_total')} failed_assertions={sm.get('assertions_failed')}",
        f"  selection mode={sel.get('mode')} changed={sel.get('changed')} · affected={sel.get('affected')} · unaffected={sel.get('unaffected')} · unknown={sel.get('unknown')} · policy={sel.get('policy')}",
    ]
    for c in rep.get("cases") or []:
        lines.extend(_case_lines(c))
    for w in rep.get("warnings") or []:
        lines.append(f"  [WARN] {w.get('code')} · {w.get('case_id') or ''} · {w.get('message')}")
    return lines


def cmd_suite_validate(args) -> Outcome:
    suite = _load_suite_arg(args.file)
    out = _call("regression-suite-validate", {"suite": suite})
    lines = [
        f"suite 校验：{out.get('suite_id')} v{out.get('version')} · valid={_fmt(out.get('valid'))} · cases={out.get('case_count')} · 复算 suite_digest={out.get('suite_digest')}",
    ]
    for it in out.get("issues") or []:
        lines.append(f"  [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')} · fix: {it.get('fix')}")
        if it.get("expected") is not None or it.get("actual") is not None:
            lines.append(f"    expected={_fmt(it.get('expected'))} actual={_fmt(it.get('actual'))}")
    if out.get("valid"):
        lines.append("  valid=true：suites/cases/input_digest/expected/suite_digest 自洽")
    return Outcome(result=out, human="\n".join(lines))


def cmd_suite_save(args) -> Outcome:
    root = _root(args)
    suite = _load_suite_arg(args.file)
    req: dict[str, Any] = {"root": str(root), "suite": suite, "confirm": bool(getattr(args, "confirm", False)),
                           "reason": (getattr(args, "reason", None) or "").strip(), "by": getattr(args, "by", None) or "user"}
    if getattr(args, "at", None):
        req["at"] = args.at
    saved = _call("regression-suite-save", req)
    lines = [f"已保存 suite：{saved.get('path')}（suite_id={saved.get('suite_id')} version={saved.get('version')} already={saved.get('already')} case_count={saved.get('case_count')} suite_digest={saved.get('suite_digest')} by={saved.get('by')} reason={saved.get('reason')}）"]
    return Outcome(result=saved, human="\n".join(lines))


def cmd_suite_list(args) -> Outcome:
    root = _root(args)
    doc = _call("regression-suite-list", {"root": str(root)})
    lines = [f"回归 suite 清单（root={doc.get('root')}）：{doc.get('count')} 个 · invalid {len(doc.get('invalid') or [])} 个"]
    for s in doc.get("suites") or []:
        lines.append(f"  [SUITE] {s.get('id')} · valid={_fmt(s.get('valid'))} issues={s.get('issues_count')} · v{s.get('version')} · cases={s.get('case_count')} · pack={s.get('pack_id')}@{s.get('pack_version')} recipe={s.get('recipe_id')}@{s.get('recipe_version')} · digest={s.get('suite_digest')} · {s.get('path')}")
    if not doc.get("suites"):
        lines.append("  （暂无已保存 suite；nf regression suite save <suite.json> --root <root> --confirm --reason <原因> 保存）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_suite_show(args) -> Outcome:
    root = _root(args)
    target = args.target
    req: dict[str, Any] = {"root": str(root)}
    if target == "-":
        req["suite"] = _read_stdin_json("suite")
    else:
        p = Path(target)
        if p.is_file():
            req["path"] = str(p)
        else:
            req["id"] = target
    s = _call("regression-suite-show", req)
    return Outcome(result=s, human="\n".join(_suite_lines(s)))


def cmd_run(args) -> Outcome:
    root = _root(args)
    target = args.suite
    req: dict[str, Any] = {"root": str(root)}
    if target == "-":
        req["suite"] = _read_stdin_json("suite")
    else:
        p = Path(target)
        if p.is_file():
            req["suite_path"] = str(p)
        else:
            req["suite_id"] = target
    if getattr(args, "base_dir", None):
        req["base_dir"] = args.base_dir
    if getattr(args, "changed", None):
        req["changed"] = list(args.changed)
    if getattr(args, "case", None):
        req["case_ids"] = list(args.case)
    if getattr(args, "timeout_ms", None) is not None:
        req["timeout_ms"] = int(args.timeout_ms)
    if getattr(args, "at", None):
        req["at"] = args.at
    save = bool(getattr(args, "save", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if save:
        if not bool(getattr(args, "confirm", False)):
            raise AppError("NF-REG-008", message="保存回归报告被拒绝：缺少显式 --confirm", fix="先看 run 输出的 report id/report_digest 与 verdict，再带 --save --confirm --reason <原因> 重试", path="$.confirm")
        if not reason:
            raise AppError("NF-REG-009", message="保存回归报告被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    report = _call("regression-run", req)
    if not isinstance(report, dict) or report.get("schema") != "nf-regression-report/1":
        raise AppError("NF-REG-003", message="regression-run 未返回 nf-regression-report/1", fix="升级/重建 nf-app-core")
    lines = _report_lines(report)
    result: Any = report
    if save:
        sreq: dict[str, Any] = {"root": str(root), "report": report, "confirm": True, "reason": reason,
                                "by": getattr(args, "by", None) or "user", "at": getattr(args, "at", None) or report.get("created_at") or ""}
        saved = _call("regression-report-save", sreq)
        lines.append(f"已保存回归报告：{saved.get('path')}（report_id={saved.get('report_id')} already={saved.get('already')} by={saved.get('by')} reason={saved.get('reason')}）")
        result = {"report": report, "saved": saved}
    verdict = (report.get("summary") or {}).get("verdict")
    if verdict == "failed":
        sm = report.get("summary") or {}
        msg = f"回归失败：verdict=failed · passed={sm.get('passed')} failed={sm.get('failed')} errors={sm.get('errors')}；逐例看 cases[].diff / assertions / first_diff / issues"
        if not bool(getattr(args, "json", False)):
            sys.stderr.write("\n".join(lines) + "\n")
        raise AppError("NF-REG-015", message=msg, fix="按失败 case 的 diff.path / expected / actual / first_diff 与 issues[].path 修复；不得跳过、改期望或假通过", path="$", exit=1, result=result)
    return Outcome(result=result, human="\n".join(lines))


def _report_target_req(args) -> tuple[Path, dict]:
    root = _root(args)
    target = args.target
    req: dict[str, Any] = {"root": str(root)}
    if target == "-":
        req["report"] = _read_stdin_json("report")
    else:
        p = Path(target)
        if p.is_file():
            req["report_path"] = str(p)
        else:
            req["id"] = target
    return root, req


def cmd_report_show(args) -> Outcome:
    _, req = _report_target_req(args)
    report = _call("regression-report-show", req)
    return Outcome(result=report, human="\n".join(_report_lines(report)))


def cmd_report_verify(args) -> Outcome:
    _, req = _report_target_req(args)
    out = _call("regression-report-verify", req)
    lines = [
        f"回归报告复核 {out.get('report_id')} · valid={_fmt(out.get('valid'))} · digest_match={out.get('report_digest') == out.get('recomputed_digest')} · recomputed={out.get('recomputed_digest')} · verify_digest={out.get('verify_digest')}",
        f"  current={_fmt(out.get('current'))} · stale={_fmt(out.get('stale'))} · suite_found={_fmt(out.get('suite_found'))} · suite_digest_matches={_fmt(out.get('suite_digest_matches'))}",
    ]
    for it in out.get("issues") or []:
        lines.append(f"  [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}")
    if out.get("valid") and out.get("stale") is True:
        lines.append("  报告完整性通过，但 suite 已变更/缺失 → stale=true：旧报告仍是当时证据，不得冒充当前 suite 的结果")
    return Outcome(result=out, human="\n".join(lines))


def cmd_report_list(args) -> Outcome:
    root = _root(args)
    doc = _call("regression-report-list", {"root": str(root)})
    lines = [f"回归报告清单（root={doc.get('root')}）：{doc.get('count')} 份 · invalid {len(doc.get('invalid') or [])} 个"]
    for r in doc.get("reports") or []:
        lines.append(f"  [REPORT] {r.get('id')} · valid={_fmt(r.get('valid'))} issues={r.get('issues_count')} · verdict={r.get('verdict')} passed={r.get('passed')} failed={r.get('failed')} skipped={r.get('skipped')} total={r.get('total')} · suite={r.get('suite_id')} · digest={r.get('report_digest')} · {r.get('created_at')} · {r.get('path')}")
    if not doc.get("reports"):
        lines.append("  （暂无已保存报告；nf regression run <suite> --root <root> --save --confirm --reason <原因> 保存）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_report_save(args) -> Outcome:
    root = _root(args)
    target = args.file
    if target == "-":
        report = _read_stdin_json("report")
    else:
        report = _load_json_file(Path(target), "report", "NF-REG-012")
    req: dict[str, Any] = {"root": str(root), "report": report, "confirm": bool(getattr(args, "confirm", False)),
                           "reason": (getattr(args, "reason", None) or "").strip(), "by": getattr(args, "by", None) or "user"}
    if getattr(args, "at", None):
        req["at"] = args.at
    saved = _call("regression-report-save", req)
    lines = [f"已保存回归报告：{saved.get('path')}（report_id={saved.get('report_id')} report_digest={saved.get('report_digest')} already={saved.get('already')} verdict={saved.get('verdict')} by={saved.get('by')} reason={saved.get('reason')}）"]
    return Outcome(result=saved, human="\n".join(lines))


def cmd_deliverable(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    for k in ("pack_id", "pack_version", "recipe_id", "recipe_version", "suite_id"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    out = _call("regression-deliverable", req)
    lines = [
        f"交付门：deliverable={_fmt(out.get('deliverable'))} · target={out.get('target_type')} {out.get('target_id')}@{out.get('target_version')}（version_source={out.get('version_source')}）",
        f"  suite={out.get('suite_id')} v{out.get('suite_version')} · suite_digest={out.get('suite_digest')} · bound_version={out.get('suite_bound_version')} · cases_total={out.get('cases_total')} · cases_executable={out.get('cases_executable')}",
    ]
    if out.get("reason"):
        lines.append(f"  reason={out.get('reason')} · fix={out.get('fix')}")
    for r in out.get("reasons") or []:
        lines.append(f"  [REASON] {r.get('code')} · {r.get('path')} · {r.get('message')} · fix: {r.get('fix')}")
    if out.get("deliverable") is True:
        lines.append("  deliverable=true：绑定版本匹配、case>=1 且全部输入/期望可执行")
    return Outcome(result=out, human="\n".join(lines))
