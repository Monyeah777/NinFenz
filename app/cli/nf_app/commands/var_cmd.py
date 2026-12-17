"""V6-44 可变项声明 CLI：var resolve / show / list / usage / audit / diff / freeze / refresh（nf-runtime-variables/1）。

- resolve：按声明（--vars 文件或 --root runtime-variables/declaration.json）在当前 at/seed/env 下得到确定性清单（只读；不写盘）。
- show/list：显示清单（复算 digest/id 自洽，被改拒绝）/ 列 root 下快照 + active + runs lock.json.runtime_variables 摘要。
- usage：每个变量用于哪些 slot/path/artifact/anchor（给 --run 或目录目标时核验 artifact 是否存在）。
- audit：读 run 内容产物，按变量值实际出现位置对照 used_by：未声明→NF-VAR-020，声明 artifact 缺失→NF-VAR-021，声明了但未出现→NF-VAR-022。
- diff：两份清单变量级 diff（changed/added/removed/equal）。
- freeze/refresh：写 op（fs_write + edit + 统一 consent）：显式 confirm + 非空 reason；freeze 固定当前值（同配置幂等），
  refresh 显式重算（random draw+1；date/time 按 --at；不自动随机）；active.json 是 order run 自动采用的冻结清单。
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


def _read_json_text(raw: str, what: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-VAR-012", message=f"{what} JSON 解析失败：{exc}", fix="给合法 JSON（变量声明 / nf-runtime-variables/1）", path=str(what)) from exc


def _load_json_file(p: Path, what: str) -> Any:
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-VAR-003", message=f"读不到{what}文件：{p}（{exc}）", fix="检查路径；快照 id 用 nf var list --root D 查看") from exc
    return _read_json_text(raw, what)


def _vars_from_file(path: str) -> list:
    doc = _load_json_file(Path(path), "变量声明")
    return _vars_from_doc(doc)


def _vars_from_doc(doc: Any) -> list:
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict) and isinstance(doc.get("variables"), list):
        return doc["variables"]
    raise AppError("NF-VAR-004", message="变量声明必须是数组，或含 variables 数组的对象", fix="写 [{name,kind,used_by?,...}] 或 {\"variables\":[...]}", path="$.variables")


def _extract_manifest(doc: Any, what: str = "输入") -> dict:
    if isinstance(doc, dict):
        if doc.get("schema") == "nf-runtime-variables/1":
            return doc
        rv = doc.get("runtime_variables")
        if isinstance(rv, dict) and rv.get("schema") == "nf-runtime-variables/1":
            return rv
    raise AppError("NF-VAR-002", message=f"{what}不是 nf-runtime-variables/1（也不是带 runtime_variables 的 run-lock）",
                   fix="给 nf var resolve/freeze 的输出、已保存 rv_id（或 active）、或 run 目录 / lock.json", path="$")


def _manifest_from_target(root: Path, target: str | None, run_flag: str | None = None, *, want_dir: bool = False) -> tuple[dict, str | None]:
    """按目标取清单，返回 (manifest, run_dir_or_none)。"""
    if run_flag:
        rp = Path(run_flag)
        run_dir = rp if rp.is_dir() else (root / str(run_flag))
        lp = run_dir / "lock.json"
        if not lp.is_file():
            raise AppError("NF-VAR-003", message=f"run 目录缺 lock.json：{lp}", fix="给 <root>/runs/<order>/<run> 或相对 run_dir；先 nf order show 看 runs", path=str(rp))
        return _extract_manifest(_load_json_file(lp, "lock.json"), str(lp)), str(run_dir)
    if not target:
        raise AppError("NF-VAR-001", message="需要目标：rv_id / 清单 JSON / run 目录 / lock.json / - / --run", fix="例如 nf var show active --root D 或 nf var usage active --root D --run runs/po_x/r1-01", path="$")
    if target == "-":
        return _extract_manifest(_read_json_text(sys.stdin.read(), "stdin"), "stdin"), None
    p = Path(target)
    if p.is_dir():
        lp = p / "lock.json"
        if not lp.is_file():
            raise AppError("NF-VAR-003", message=f"目录里没有 lock.json：{p}", fix="给 run 目录（含 lock.json）、清单 JSON 或 rv_id", path=str(p))
        return _extract_manifest(_load_json_file(lp, "lock.json"), str(lp)), str(p)
    if p.is_file():
        return _extract_manifest(_load_json_file(p, "运行时变量清单"), str(p)), None
    m = _call("var-show", {"root": str(root), "id": target})
    if not isinstance(m, dict):
        raise AppError("NF-VAR-002", message="var-show 未返回清单对象", fix="升级/重建 nf-app-core")
    return m, None


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return str(v)


def _used_by_text(e: dict) -> str:
    parts = []
    for k in ("slot", "path", "artifact", "anchor"):
        if e.get(k) is not None:
            parts.append(f"{k}={e.get(k)}")
    return " · ".join(parts)


def _manifest_lines(m: dict) -> list[str]:
    lines = [
        f"运行时变量清单 {m.get('id')} · schema={m.get('schema')} · variables_digest={m.get('variables_digest')}",
        f"  captured_at={m.get('captured_at')} · revision={m.get('revision')} · 变量 {len(m.get('variables') or [])} 个（frozen={'全冻结' if all(v.get('frozen') for v in (m.get('variables') or [])) else '含未冻结'}）",
    ]
    for v in m.get("variables") or []:
        extra = []
        if v.get("timezone"):
            extra.append(f"timezone={v.get('timezone')}")
        if v.get("seed") is not None:
            extra.append(f"seed={v.get('seed')}")
        if v.get("draw") is not None:
            extra.append(f"draw={v.get('draw')}")
        if v.get("env"):
            extra.append(f"env={v.get('env')}")
        lines.append(f"  {v.get('name')} = {v.get('value')}  [{v.get('kind')} · frozen={_fmt(v.get('frozen'))} · source={v.get('source')}" + (" · " + " · ".join(extra) if extra else "") + "]")
        ub = v.get("used_by") or []
        if not ub:
            lines.append("      （未声明 used_by：若产物中实际使用该值，nf var audit 会报未记录用法 NF-VAR-020）")
        for e in ub:
            lines.append(f"      ↳ 用于 {_used_by_text(e)}")
    return lines


def _usage_lines(u: dict) -> list[str]:
    sm = u.get("summary") or {}
    lines = [
        f"变量使用位置（{u.get('id')} · variables_digest={u.get('variables_digest')} · artifact_checked={_fmt(u.get('artifact_checked'))}）",
        f"  变量 {sm.get('variables')} 个 · 位置 {sm.get('locations')} 个 · resolved={sm.get('resolved')} unresolved={sm.get('unresolved')} unverified={sm.get('unverified')}（无 artifact {sm.get('locations_without_artifact')}）",
    ]
    for loc in u.get("locations") or []:
        state = "未核验" if loc.get("resolved") is None else ("已定位" if loc.get("resolved") else "未找到")
        tail = ""
        if loc.get("reason"):
            tail += f" · reason={loc.get('reason')}"
        if loc.get("artifact_path"):
            tail += f" · {loc.get('artifact_path')}"
        loc_parts = []
        for k in ("slot", "path", "artifact", "anchor"):
            if loc.get(k) is not None:
                loc_parts.append(f"{k}={loc.get(k)}")
        lines.append(f"  {loc.get('variable')} = {loc.get('value')} → " + (" · ".join(loc_parts) or "（无定位符）") + f"  [{state}{tail}]")
    if not (u.get("locations") or []):
        lines.append("  （声明里没有任何 used_by 使用位置；这本身不是错误，但无法向用户展示哪里用了该变量）")
    return lines


def _audit_lines(a: dict) -> list[str]:
    sm = a.get("summary") or {}
    lines = [
        f"变量使用审计（{a.get('id')}）：verdict={a.get('verdict')} · run_dir={a.get('run_dir')} · 变量 {sm.get('variables')} 个 · 扫描产物 {sm.get('artifacts')} 个",
        f"  值出现 {sm.get('occurrences')} 次 · 已声明 {sm.get('reported')} · 未声明 {sm.get('unreported')} · artifact 缺失 {sm.get('unresolved')} · 声明但未出现 {sm.get('declared_missing')}",
    ]
    for m in a.get("matches") or []:
        lines.append(f"  [{'已声明' if m.get('declared') else '未声明'}] {m.get('variable')} 在 {m.get('artifact')} 出现 {m.get('occurrences')} 次")
    for i in a.get("issues") or []:
        lines.append(f"  [{i.get('code')}] {i.get('message')} · 修复：{i.get('fix')}")
    if a.get("verdict") == "not_checked":
        lines.append("  未检查：没有给 run 目录（用 --run 或 run 目录目标）→ 无法扫描产物；不是通过")
    return lines


def cmd_resolve(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    if getattr(args, "vars", None):
        req["variables"] = _vars_from_file(args.vars)
    else:
        req["root"] = str(root)
    if getattr(args, "at", None):
        req["at"] = args.at
    m = _call("var-resolve", req)
    if not isinstance(m, dict) or m.get("schema") != "nf-runtime-variables/1":
        raise AppError("NF-VAR-002", message="var-resolve 未返回 nf-runtime-variables/1", fix="升级/重建 nf-app-core")
    return Outcome(result=m, human="\n".join(_manifest_lines(m)))


def cmd_show(args) -> Outcome:
    root = _root(args)
    if getattr(args, "run", None):
        run_dir = Path(args.run)
        p = run_dir if run_dir.is_dir() else root / str(args.run)
        lp = p / "lock.json"
        if not lp.is_file():
            raise AppError("NF-VAR-003", message=f"run 目录缺 lock.json：{lp}", fix="给 <root>/runs/<order>/<run> 或相对 run_dir", path=str(run_dir))
        m = _call("var-show", {"lock": _load_json_file(lp, "lock.json")})
    elif getattr(args, "target", None):
        m, _rd = _manifest_from_target(root, args.target)
        m = _call("var-show", {"manifest": m})
    else:
        raise AppError("NF-VAR-001", message="var show 需要 rv_id / active / 清单文件 / run 目录 / - / --run", fix="例如 nf var show active --root D 或 --run <run_dir>", path="$")
    if not isinstance(m, dict):
        raise AppError("NF-VAR-002", message="var-show 未返回清单对象", fix="升级/重建 nf-app-core")
    return Outcome(result=m, human="\n".join(_manifest_lines(m)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    doc = _call("var-list", {"root": str(root)})
    if not isinstance(doc, dict) or doc.get("schema") != "nf-runtime-variables-list/1":
        raise AppError("NF-VAR-002", message="var-list 未返回 nf-runtime-variables-list/1", fix="升级/重建 nf-app-core")
    lines = [
        f"运行时变量清单库（root={doc.get('root')}）：快照 {doc.get('count')} 份 · active={doc.get('active_id')}（valid={_fmt(doc.get('active_valid'))}） · runs {doc.get('runs_count')} 个 · invalid {len(doc.get('invalid') or [])} 个",
    ]
    for s in doc.get("snapshots") or []:
        lines.append(f"  [SNAPSHOT] {s.get('id')} · valid={s.get('valid')} issues={s.get('issues_count')} · rev={s.get('revision')} · frozen_all={s.get('frozen_all')} · {s.get('captured_at')} · digest={s.get('variables_digest')} · {','.join(s.get('names') or [])} · {s.get('path')}")
    if not doc.get("snapshots"):
        lines.append("  （暂无已保存快照；nf var freeze --root <root> --vars <声明> --confirm --reason <原因>）")
    for r in doc.get("runs") or []:
        if r.get("has_runtime_variables"):
            lines.append(f"  [RUN] {r.get('run_id')} · {r.get('run_dir')} · order={r.get('order_id')} · valid={r.get('valid')} · rv={r.get('variables_id')} · names={','.join(r.get('names') or [])} · digest={r.get('variables_digest')}")
        else:
            lines.append(f"  [RUN] {r.get('run_id')} · {r.get('run_dir')} · order={r.get('order_id')} · 未记录 runtime_variables（旧 run/未冻结变量）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def _resolve_for_scan(args):
    """usage/audit 共用：manifest 来自 target（若给）；run_dir 来自 --run 或目录目标。"""
    root = _root(args)
    target = getattr(args, "target", None)
    run_flag = getattr(args, "run", None)
    run_dir = None
    m = None
    if target:
        m, tdir = _manifest_from_target(root, target)
        run_dir = tdir
    elif not run_flag:
        raise AppError("NF-VAR-001", message="需要目标（rv_id / active / 清单文件 / run 目录 / -）或 --run <run_dir>",
                       fix="例如 nf var usage active --root D --run runs/po_x/r1-01", path="$")
    if run_flag:
        rp = Path(run_flag)
        rd = rp if rp.is_dir() else (root / str(run_flag))
        if not rd.is_dir():
            raise AppError("NF-VAR-003", message=f"run 目录不存在：{rd}", fix="给 <root>/runs/<order>/<run> 或相对 run_dir；先 nf order show 看 runs", path=str(rp))
        run_dir = str(rd)
        if m is None:
            lp = rd / "lock.json"
            if not lp.is_file():
                raise AppError("NF-VAR-003", message=f"run 目录缺 lock.json：{lp}", fix="给 run 目录或显式 rv_id/清单文件", path=str(rp))
            m = _extract_manifest(_load_json_file(lp, "lock.json"), str(lp))
    req: dict[str, Any] = {"manifest": m}
    if run_dir:
        req["root"] = str(root)
        req["run_dir"] = run_dir
    return req


def cmd_usage(args) -> Outcome:
    req = _resolve_for_scan(args)
    u = _call("var-usage", req)
    if not isinstance(u, dict) or u.get("schema") != "nf-variable-usage/1":
        raise AppError("NF-VAR-002", message="var-usage 未返回 nf-variable-usage/1", fix="升级/重建 nf-app-core")
    return Outcome(result=u, human="\n".join(_usage_lines(u)))


def cmd_audit(args) -> Outcome:
    req = _resolve_for_scan(args)
    a = _call("var-audit", req)
    if not isinstance(a, dict) or a.get("schema") != "nf-variable-audit/1":
        raise AppError("NF-VAR-002", message="var-audit 未返回 nf-variable-audit/1", fix="升级/重建 nf-app-core")
    return Outcome(result=a, human="\n".join(_audit_lines(a)))


def cmd_diff(args) -> Outcome:
    root = _root(args)
    old, _ = _manifest_from_target(root, args.old)
    new, _ = _manifest_from_target(root, args.new)
    d = _call("var-diff", {"old": old, "new": new})
    if not isinstance(d, dict) or d.get("schema") != "nf-runtime-variables-diff/1":
        raise AppError("NF-VAR-002", message="var-diff 未返回 nf-runtime-variables-diff/1", fix="升级/重建 nf-app-core")
    lines = [
        f"运行时变量差异 {d.get('id')} · equal={_fmt(d.get('equal'))} · state={(d.get('summary') or {}).get('state')} · diff_digest={d.get('diff_digest')}",
        f"  old={d.get('old_id')} digest={d.get('old_digest')}",
        f"  new={d.get('new_id')} digest={d.get('new_digest')}",
        f"  summary: total={(d.get('summary') or {}).get('total')} equal={(d.get('summary') or {}).get('equal')} diff={(d.get('summary') or {}).get('diff')}",
    ]
    for v in d.get("variables") or []:
        tag = "[DIFF]" if v.get("state") == "diff" else "[EQUAL]"
        lines.append(f"  {tag} {v.get('name')}: changed_fields={','.join(v.get('changed_fields') or []) or '-'}")
    if d.get("added"):
        lines.append("  added: " + ", ".join(d.get("added") or []))
    if d.get("removed"):
        lines.append("  removed: " + ", ".join(d.get("removed") or []))
    return Outcome(result=d, human="\n".join(lines))


def _write_common(args) -> tuple[dict, str, str]:
    root = _root(args)
    confirm = bool(getattr(args, "confirm", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if not confirm:
        raise AppError("NF-VAR-005", message="冻结/刷新运行时变量被拒绝：缺少显式 --confirm",
                       fix="先 nf var resolve 看当前值/variables_digest，再带 --confirm --reason <原因> 重试", path="$.confirm")
    if not reason:
        raise AppError("NF-VAR-006", message="冻结/刷新运行时变量被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    req: dict[str, Any] = {"root": str(root), "confirm": True, "reason": reason,
                           "by": getattr(args, "by", None) or "user"}
    if getattr(args, "vars", None):
        req["variables"] = _vars_from_file(args.vars)
    if getattr(args, "at", None):
        req["at"] = args.at
    return req, str(root), reason


def _write_lines(r: dict) -> list[str]:
    lines = [
        f"运行时变量{('冻结' if r.get('action') == 'freeze' else '刷新')}：{r.get('id')} · changed={_fmt(r.get('changed'))} · already={_fmt(r.get('already'))} · revision={r.get('revision')}",
        f"  variables_digest={r.get('variables_digest')} · captured_at={r.get('captured_at')} · previous={r.get('previous_id')}",
        f"  已写 active={r.get('active_path')} · snapshot={r.get('snapshot_path')} · declaration={r.get('declaration_path')} · by={r.get('by')} · reason={r.get('reason')}",
    ]
    if r.get("changed") is False:
        lines.append("  值未变化（changed=false）：不伪造新值/新 digest；refresh 可用 --at 新时间或 random draw+1 得到新值；或说明时钟/环境值本来就相同。")
    m = r.get("manifest") if isinstance(r.get("manifest"), dict) else {}
    lines.extend(_manifest_lines(m))
    return lines


def cmd_freeze(args) -> Outcome:
    req, _root_s, _reason = _write_common(args)
    r = _call("var-freeze", req)
    if not isinstance(r, dict) or r.get("schema") != "nf-runtime-variables-operation/1":
        raise AppError("NF-VAR-002", message="var-freeze 未返回 nf-runtime-variables-operation/1", fix="升级/重建 nf-app-core")
    return Outcome(result=r, human="\n".join(_write_lines(r)))


def cmd_refresh(args) -> Outcome:
    req, _root_s, _reason = _write_common(args)
    r = _call("var-refresh", req)
    if not isinstance(r, dict) or r.get("schema") != "nf-runtime-variables-operation/1":
        raise AppError("NF-VAR-002", message="var-refresh 未返回 nf-runtime-variables-operation/1", fix="升级/重建 nf-app-core")
    return Outcome(result=r, human="\n".join(_write_lines(r)))
