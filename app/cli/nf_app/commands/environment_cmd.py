"""V6-41 环境指纹 CLI：environment capture / show / diff / list / save / rebuild（nf-environment-fingerprint/1）。

- capture：采集 OS family/version、arch、core/runtime、locale、timezone、fonts[]（排序上限清单）、overrides、captured_at
  → nf-environment-fingerprint/1（environment_digest 可复算；不含完整环境变量/密钥）。--save 走 environment-save 写 op。
- show/list：显示指纹或已保存快照/运行环境（run-lock.environment）；list 列出快照 + runs 的环境摘要（坏/被改不静默跳过）。
- diff：两份指纹（env_id / JSON 文件 / run 目录 / stdin）字段级 old/new/equal/diff + fonts added/removed/changed + summary。
- rebuild：基于 V6-39 rebuild-verify 以 --locale / --timezone / --align-baseline 显式覆盖环境重跑，报告含新环境指纹、
  环境差异与 classification（environment_difference vs content_difference vs environment_only / identical / unclassified / blocked）。
  内容差异不直接判坏：exit 0 返回报告（blocked 仍 exit 1）；--save --confirm --reason 存重建报告。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from . import rebuild_cmd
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


def _read_json_text(raw: str, what: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-ENV-004", message=f"{what} JSON 解析失败：{exc}", fix="给合法 nf-environment-fingerprint/1 JSON 文件或 env_id", path=str(what)) from exc


def _load_json_file(p: Path, what: str) -> Any:
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-ENV-004", message=f"读不到{what}文件：{p}（{exc}）", fix="检查路径；env_id 用 nf environment list 查看") from exc
    return _read_json_text(raw, what)


def _extract_fp(doc: Any, what: str = "输入") -> dict:
    """从指纹对象 / 带 environment 的 run-lock / rebuild 报告 environment.rebuild 提取指纹。"""
    if isinstance(doc, dict):
        if doc.get("schema") == "nf-environment-fingerprint/1":
            return doc
        env = doc.get("environment")
        if isinstance(env, dict) and env.get("schema") == "nf-environment-fingerprint/1":
            return env
        if isinstance(env, dict) and isinstance(env.get("rebuild"), dict):
            return env["rebuild"]
    raise AppError(
        "NF-ENV-002",
        message=f"{what}不是 nf-environment-fingerprint/1（也不是带 environment 的 run-lock）",
        fix="给 nf environment capture 的输出、已保存 env_id、或 run 目录 / lock.json",
        path="$",
    )


def _fingerprint_from_target(root: Path, target: str) -> dict:
    """target: '-'（stdin）/ env_id / JSON 文件 / run 目录 / lock.json。"""
    if target == "-":
        return _extract_fp(_read_json_text(sys.stdin.read(), "stdin"), "stdin")
    p = Path(target)
    if p.is_dir():
        lp = p / "lock.json"
        if not lp.is_file():
            raise AppError("NF-ENV-003", message=f"目录里没有 lock.json：{p}", fix="给 run 目录（含 lock.json）或已保存 env_id", path=str(p))
        return _extract_fp(_load_json_file(lp, "lock.json"), str(lp))
    if p.is_file():
        return _extract_fp(_load_json_file(p, "环境指纹"), str(p))
    return _call("environment-show", {"root": str(root), "id": target})


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, ensure_ascii=False)


def _fp_lines(fp: dict) -> list[str]:
    osd = fp.get("os") or {}
    rt = fp.get("runtime") or {}
    fi = fp.get("fonts_info") or {}
    ov = fp.get("overrides") or {}
    fonts = fp.get("fonts") or []
    lines = [
        f"环境指纹 {fp.get('id')} · verification={fp.get('schema')} · environment_digest={fp.get('environment_digest')}",
        f"  captured_at={fp.get('captured_at')}",
        f"  os={osd.get('family')} {osd.get('version')} · arch={fp.get('arch')} · core={rt.get('core')}（runtime={_fmt(rt)}）",
        f"  locale={fp.get('locale')}（source={fp.get('locale_source')}） · timezone={fp.get('timezone')}（source={fp.get('timezone_source')}）",
        f"  overrides: locale={_fmt(ov.get('locale'))} timezone={_fmt(ov.get('timezone'))} source={ov.get('source')}",
        f"  fonts: available={_fmt(fi.get('available'))} source={fi.get('source')} returned={fi.get('returned')}/{fi.get('total')} limit={fi.get('limit')} truncated={_fmt(fi.get('truncated'))}"
        + (f" · reason={fi.get('reason')}" if fi.get("reason") else ""),
    ]
    names = [str(f.get("name", "")) for f in fonts[:24]]
    if names:
        tail = f" …（+{len(fonts) - len(names)}）" if len(fonts) > len(names) else ""
        lines.append("  fonts[]: " + ", ".join(names) + tail)
    else:
        lines.append("  fonts[]: （空" + ("：字体目录不可读，available=false" if fi.get("available") is False else "") + "）")
    return lines


def _diff_lines(d: dict) -> list[str]:
    sm = d.get("summary") or {}
    fonts = d.get("fonts") or {}
    lines = [
        f"环境差异 {d.get('id')} · equal={_fmt(d.get('equal'))} · state={sm.get('state')} · diff_digest={d.get('diff_digest')}",
        f"  old={d.get('old_id')} digest={d.get('old_digest')}",
        f"  new={d.get('new_id')} digest={d.get('new_digest')}",
        f"  summary: total={sm.get('total')} equal={sm.get('equal')} diff={sm.get('diff')} changed_fields={sm.get('changed_fields')} effective_changed_fields={sm.get('effective_changed_fields')}",
    ]
    for f in d.get("fields") or []:
        tag = "[DIFF]" if f.get("state") == "diff" else "[EQUAL]"
        lines.append(f"  {tag} {f.get('field')}: {_fmt(f.get('old'))} → {_fmt(f.get('new'))}")
    for key, label in (("added", "新增字体"), ("removed", "缺失字体"), ("changed", "变更字体")):
        arr = fonts.get(key) or []
        if arr:
            shown = ", ".join(str(x) for x in arr[:16])
            more = f" …（+{len(arr) - 16}）" if len(arr) > 16 else ""
            lines.append(f"  {label}: {shown}{more}")
    lines.append(f"  fonts: old_count={fonts.get('old_count')} new_count={fonts.get('new_count')} old_digest={fonts.get('old_digest')} new_digest={fonts.get('new_digest')}")
    return lines


def _list_lines(doc: dict) -> list[str]:
    lines = [
        f"环境指纹清单（root={doc.get('root')}）：快照 {doc.get('count')} 份 · runs {doc.get('runs_count')} 个 · invalid {len(doc.get('invalid') or [])} 个",
    ]
    for s in doc.get("snapshots") or []:
        lines.append(
            f"  [SNAPSHOT] {s.get('id')} · valid={s.get('valid')} issues={s.get('issues_count')} · os={s.get('os')} arch={s.get('arch')} core={s.get('core')} · locale={s.get('locale')} timezone={s.get('timezone')} · fonts={s.get('fonts_count')} · {s.get('captured_at')} · digest={s.get('environment_digest')} · {s.get('path')}"
        )
    if not doc.get("snapshots"):
        lines.append("  （暂无已保存快照；nf environment capture --save --root <root> --confirm --reason <原因> 保存）")
    for r in doc.get("runs") or []:
        if r.get("has_environment"):
            lines.append(
                f"  [RUN] {r.get('run_id')} · {r.get('run_dir')} · order={r.get('order_id')} · valid={r.get('valid')} · env={r.get('environment_id')} · locale={r.get('locale')} timezone={r.get('timezone')} · digest={r.get('environment_digest')}"
            )
        else:
            lines.append(f"  [RUN] {r.get('run_id')} · {r.get('run_dir')} · order={r.get('order_id')} · 未记录 environment（旧 run/显式换锁）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return lines


def cmd_capture(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    if getattr(args, "locale", None):
        req["locale"] = args.locale
    if getattr(args, "timezone", None):
        req["timezone"] = args.timezone
    if getattr(args, "fonts_limit", None) is not None:
        req["fonts_limit"] = int(args.fonts_limit)
    if getattr(args, "fonts_dir", None):
        req["fonts_dir"] = args.fonts_dir
    if getattr(args, "at", None):
        req["at"] = args.at
    save = bool(getattr(args, "save", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if save:
        if not bool(getattr(args, "confirm", False)):
            raise AppError("NF-ENV-005", message="保存环境指纹被拒绝：缺少显式 --confirm",
                           fix="先看 capture 输出的 env_id/environment_digest，再带 --save --confirm --reason <原因> 重试", path="$.confirm")
        if not reason:
            raise AppError("NF-ENV-006", message="保存环境指纹被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    fp = _call("environment-capture", req)
    if not isinstance(fp, dict) or fp.get("schema") != "nf-environment-fingerprint/1":
        raise AppError("NF-ENV-002", message="environment-capture 未返回 nf-environment-fingerprint/1", fix="升级/重建 nf-app-core")
    lines = _fp_lines(fp)
    result: Any = fp
    if save:
        sreq: dict[str, Any] = {
            "root": str(root),
            "fingerprint": fp,
            "confirm": True,
            "reason": reason,
            "by": getattr(args, "by", None) or "user",
            "at": getattr(args, "at", None) or fp.get("captured_at") or "",
        }
        saved = _call("environment-save", sreq)
        lines.append(
            f"已保存环境指纹：{saved.get('path')}（env_id={saved.get('env_id')} already={saved.get('already')} environment_digest={saved.get('environment_digest')} by={saved.get('by')} reason={saved.get('reason')}）"
        )
        result = {"fingerprint": fp, "saved": saved}
    return Outcome(result=result, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    if getattr(args, "run", None):
        rp = Path(args.run)
        run_dir = rp if rp.is_dir() else root / str(args.run)
        lp = run_dir / "lock.json"
        if not lp.is_file():
            raise AppError("NF-ENV-003", message=f"run 目录缺 lock.json：{lp}", fix="给 <root>/runs/<order>/<run> 或相对 run_dir；先 nf order show 看 runs", path=str(rp))
        lock = _load_json_file(lp, "lock.json")
        env = lock.get("environment") if isinstance(lock, dict) else None
        if not isinstance(env, dict):
            raise AppError("NF-ENV-003", message="该 run 的 lock.json 未记录 environment（旧 run 或显式换锁头）",
                           fix="对旧 run 重新 order run 生成带环境的 run-lock；或 nf environment capture 看当前环境", path=str(lp))
        fp = _call("environment-show", {"fingerprint": env})
    elif getattr(args, "target", None):
        t = args.target
        if t == "-":
            fp = _call("environment-show", {"fingerprint": _extract_fp(_read_json_text(sys.stdin.read(), "stdin"), "stdin")})
        else:
            p = Path(t)
            if p.is_dir():
                lp = p / "lock.json"
                if not lp.is_file():
                    raise AppError("NF-ENV-003", message=f"目录里没有 lock.json：{p}", fix="给 run 目录或 env_id", path=str(p))
                fp = _call("environment-show", {"fingerprint": _extract_fp(_load_json_file(lp, "lock.json"), str(lp))})
            elif p.is_file():
                fp = _call("environment-show", {"fingerprint": _extract_fp(_load_json_file(p, "环境指纹"), str(p))})
            else:
                fp = _call("environment-show", {"root": str(root), "id": t})
    else:
        raise AppError("NF-ENV-001", message="environment show 需要 env_id / 文件 / run 目录 / - / --run", fix="例如 nf environment show env_... --root D 或 --run runs/po_x/r1-01", path="$")
    if not isinstance(fp, dict):
        raise AppError("NF-ENV-002", message="environment-show 未返回指纹对象", fix="升级/重建 nf-app-core")
    return Outcome(result=fp, human="\n".join(_fp_lines(fp)))


def cmd_diff(args) -> Outcome:
    root = _root(args)
    old = _fingerprint_from_target(root, args.old)
    new = _fingerprint_from_target(root, args.new)
    d = _call("environment-diff", {"old": old, "new": new})
    if not isinstance(d, dict) or d.get("schema") != "nf-environment-diff/1":
        raise AppError("NF-ENV-002", message="environment-diff 未返回 nf-environment-diff/1", fix="升级/重建 nf-app-core")
    return Outcome(result=d, human="\n".join(_diff_lines(d)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    doc = _call("environment-list", {"root": str(root)})
    if not isinstance(doc, dict) or doc.get("schema") != "nf-environment-list/1":
        raise AppError("NF-ENV-002", message="environment-list 未返回 nf-environment-list/1", fix="升级/重建 nf-app-core")
    return Outcome(result=doc, human="\n".join(_list_lines(doc)))


def cmd_save(args) -> Outcome:
    root = _root(args)
    target = args.target
    if target == "-":
        fp = _extract_fp(_read_json_text(sys.stdin.read(), "stdin"), "stdin")
    else:
        p = Path(target)
        if p.is_file():
            fp = _extract_fp(_load_json_file(p, "环境指纹"), str(p))
        else:
            fp = _call("environment-show", {"root": str(root), "id": target})
    req: dict[str, Any] = {
        "root": str(root),
        "fingerprint": fp,
        "confirm": bool(getattr(args, "confirm", False)),
        "reason": (getattr(args, "reason", None) or "").strip(),
        "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    saved = _call("environment-save", req)
    if not isinstance(saved, dict):
        raise AppError("NF-ENV-002", message="environment-save 未返回对象", fix="升级/重建 nf-app-core")
    lines = [
        f"已保存环境指纹 {saved.get('env_id')} → {saved.get('path')}（already={saved.get('already')} environment_digest={saved.get('environment_digest')} captured_at={saved.get('captured_at')} by={saved.get('by')} reason={saved.get('reason')} confirm={saved.get('confirm')}）"
    ]
    return Outcome(result=saved, human="\n".join(lines))


def _env_report_lines(report: dict) -> list[str]:
    lines = list(rebuild_cmd._report_lines(report))
    env = report.get("environment") or {}
    lines.append(f"环境归类 classification={report.get('classification')} · comparison={env.get('comparison')} · effective_changed_fields={env.get('effective_changed_fields')}")
    lines.append(f"  原因：{env.get('reason')}")
    for key, label in (("baseline", "基线环境"), ("rebuild", "重跑环境")):
        fp = env.get(key)
        if isinstance(fp, dict):
            osd = fp.get("os") or {}
            fi = fp.get("fonts_info") or {}
            ov = fp.get("overrides") or {}
            lines.append(
                f"  {label}: {fp.get('id')} · digest={fp.get('environment_digest')} · os={osd.get('family')} {osd.get('version')} arch={fp.get('arch')} core={(fp.get('runtime') or {}).get('core')} · locale={fp.get('locale')} timezone={fp.get('timezone')} · fonts={fi.get('returned')}/{fi.get('total')} (truncated={fi.get('truncated')}) · overrides(locale={_fmt(ov.get('locale'))}, timezone={_fmt(ov.get('timezone'))}, source={ov.get('source')})"
            )
        else:
            lines.append(f"  {label}: （null：基线 run 未记录 environment）")
    diff = env.get("diff")
    if isinstance(diff, dict):
        for f in diff.get("fields") or []:
            if f.get("state") == "diff":
                lines.append(f"  [DIFF] {f.get('field')}: {_fmt(f.get('old'))} → {_fmt(f.get('new'))}")
        fonts = diff.get("fonts") or {}
        for key, label in (("added", "新增字体"), ("removed", "缺失字体"), ("changed", "变更字体")):
            arr = fonts.get(key) or []
            if arr:
                lines.append(f"  {label}: {', '.join(str(x) for x in arr[:16])}" + (f" …（+{len(arr) - 16}）" if len(arr) > 16 else ""))
        lines.append(f"  env diff: {diff.get('id')} · diff_digest={diff.get('diff_digest')} · summary={diff.get('summary')}")
    return lines


def cmd_rebuild(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "order_id": args.order_id}
    rebuild_cmd._run_req(args, req)
    if getattr(args, "locale", None):
        req["locale"] = args.locale
    if getattr(args, "timezone", None):
        req["timezone"] = args.timezone
    if getattr(args, "align_baseline", False):
        req["align_baseline"] = True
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
            raise AppError("NF-RB-021", message="保存重建报告被拒绝：缺少显式 --confirm",
                           fix="先看 environment rebuild 的报告 id/report_digest/verdict，再带 --save --confirm --reason <原因> 重试", path="$.confirm")
        if not reason:
            raise AppError("NF-RB-022", message="保存重建报告被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    report = _call("environment-rebuild", req)
    if not isinstance(report, dict) or report.get("schema") != "nf-rebuild-report/1":
        raise AppError("NF-RB-016", message="environment-rebuild 未返回 nf-rebuild-report/1", fix="升级/重建 nf-app-core")
    lines = rebuild_cmd._entry_detail_lines(report, args.entry) if getattr(args, "entry", None) else _env_report_lines(report)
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
        lines.append(f"已保存重建报告：{saved.get('path')}（report_id={saved.get('report_id')} already={saved.get('already')} by={saved.get('by')} reason={saved.get('reason')}）")
        result = {"report": report, "saved": saved}
    verdict = report.get("verdict")
    if verdict == "blocked":
        blockers = report.get("blockers") or []
        first = blockers[0] if blockers and isinstance(blockers[0], dict) else {}
        if not bool(getattr(args, "json", False)):
            sys.stderr.write("\n".join(lines) + "\n")
        raise AppError(
            str(first.get("code") or "NF-RB-031"),
            message=str(first.get("message") or f"环境重跑被阻断（verdict=blocked，{len(blockers)} 个 blocker）"),
            fix=str(first.get("fix") or "按 blockers[].fix 修复后重跑"),
            path=first.get("path"),
            result=result,
        )
    # 不同于 nf rebuild verify 的门禁语义：环境重跑以解释/归类为主，different 仍 exit 0（classification 标 environment_difference / content_difference）。
    return Outcome(result=result, human="\n".join(lines))
