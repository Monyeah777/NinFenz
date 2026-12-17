"""V6-16 能力快照/依赖锁 CLI：lock show / verify / upgrades / change（核心 op run-lock-* 的统一控制面）。

纪律：升级提示只读（不改旧锁）；旧单按旧锁重建；缺旧件/同版本异内容/篡改 fail-closed；
换锁必须显式 --confirm + 非空 --reason，产生新 lock revision 记录，旧锁/旧 run 文件原样保留。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .. import core
from ..canonical import digest
from ..errors import AppError, envelope_from_core
from ..io_utils import read_json
from .common import Outcome, now_iso


def _root(args) -> Path:
    from . import order_cmd

    return order_cmd._root(args)


def _at(args) -> str:
    return getattr(args, "at", None) or now_iso()


def _call(op: str, req: dict) -> Any:
    env = core.call(op, req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    return env.get("result")


def _load_order(root: Path, order_id: str):
    from . import order_cmd

    path = order_cmd._order_path(root, order_id)
    return order_cmd._load_order(path)


def _read_json_obj(path: Path, code: str, what: str) -> dict:
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError(code, message=f"{what} 不是合法 JSON: {path}: {exc.message}",
                       fix="按对应 nf-run-lock* schema 修正该文件", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError(code, message=f"{what} 顶层必须是 JSON object: {path}",
                       fix="按对应 nf-run-lock* schema 修正该文件", path=str(path))
    return doc


def _catalog(root: Path, args) -> dict | None:
    explicit = getattr(args, "catalog", None)
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            raise AppError("NF-LOCK-014", message=f"catalog 文件不存在: {p}",
                           fix="给 --catalog 指向 nf-run-lock-catalog/1 JSON；或省略使用 <root>/catalog.json",
                           path=str(p))
    else:
        p = root / "catalog.json"
        if not p.is_file():
            return None
    return _read_json_obj(p, "NF-LOCK-014", "能力目录 catalog")


def _head(root: Path, order_id: str) -> dict | None:
    hp = root / "locks" / order_id / "head.json"
    if not hp.is_file():
        return None
    try:
        return _read_json_obj(hp, "NF-LOCK-026", "lock head")
    except AppError:
        return None


def _lock_revisions(root: Path, order_id: str) -> list[dict]:
    ldir = root / "locks" / order_id
    rows: list[dict] = []
    if not ldir.is_dir():
        return rows
    for p in sorted(ldir.glob("r*.json")):
        try:
            lock = _read_json_obj(p, "NF-LOCK-001", "运行锁")
        except AppError as exc:
            rows.append({"lock_revision": None, "lock_digest": None, "path": f"locks/{order_id}/{p.name}", "error": exc.message})
            continue
        name = p.stem
        try:
            rev = int(name[1:])
        except ValueError:
            rev = None
        rows.append({"lock_revision": rev, "lock_digest": lock.get("lock_digest"),
                     "path": f"locks/{order_id}/{p.name}"})
    rows.sort(key=lambda r: (r.get("lock_revision") is None, r.get("lock_revision") or 0))
    return rows


def _changes(root: Path, order_id: str) -> list[dict]:
    cdir = root / "locks" / order_id / "changes"
    out: list[dict] = []
    if not cdir.is_dir():
        return out
    for p in sorted(cdir.glob("r*.json")):
        try:
            out.append(_read_json_obj(p, "NF-LOCK-022", "换锁记录"))
        except AppError:
            continue
    return out


def _current_lock(root: Path, doc: dict, check: dict, order_id: str) -> dict:
    """当前锁 = 与当前 order 摘要匹配的 head（显式换锁目标）优先；否则最近一次带 lock.json 的 run。"""
    canonical = check.get("canonical_digest") or digest(doc)
    head = _head(root, order_id)
    if head is not None:
        if head.get("order_canonical_digest") == canonical and head.get("order_revision") == doc.get("revision"):
            rel = str(head.get("lock_path") or "")
            p = root / rel if rel else Path()
            if rel and p.is_file():
                lock = _read_json_obj(p, "NF-LOCK-001", "运行锁")
                return {"lock": lock, "source": "changed", "lock_path": rel, "head": head,
                        "lock_revision": head.get("lock_revision")}
    runs = [r for r in (doc.get("runs") or []) if isinstance(r, dict)]
    for ref in reversed(runs):
        rel = str(ref.get("run_dir") or "") + "/lock.json"
        p = root / rel
        if p.is_file():
            lock = _read_json_obj(p, "NF-LOCK-001", "运行锁")
            return {"lock": lock, "source": "run", "lock_path": rel, "head": None, "lock_revision": 1}
    raise AppError(
        "NF-LOCK-025",
        message=f"生产单 {order_id} 尚无运行锁（没有 run/lock.json，也没有换锁记录）",
        fix="先对该单 order run 生成锁；旧 run 没有锁不冒充有锁",
        path=f"locks/{order_id}",
    )


def _recipe_for(root: Path, order: dict) -> dict | None:
    """按 order.recipe 的 id/version/digest 精确找 recipe 快照；找不到返回 None（不猜版本）。"""
    ref = order.get("recipe")
    if not isinstance(ref, dict):
        return None
    rid, rver, rdg = ref.get("id"), ref.get("version"), ref.get("digest")
    rdir = root / "recipes"
    if not rid or not rver or not rdg or not rdir.is_dir():
        return None
    for p in sorted(rdir.glob("*.json")):
        try:
            doc = read_json(p)
        except AppError:
            continue
        if isinstance(doc, dict) and doc.get("id") == rid and doc.get("version") == rver:
            if digest(doc) == rdg:
                return doc
    return None


def _pre_run_order(order: dict) -> dict | None:
    """与 V6-10 derive_pre_run_order 同口径：run 前的 order 快照（去掉末条 run 与 run_recorded 事件）。"""
    runs = list(order.get("runs") or [])
    if not runs or not isinstance(runs[-1], dict):
        return None
    pre = copy.deepcopy(order)
    pre["runs"] = runs[:-1]
    hist = list(pre.get("history") or [])
    if not hist:
        return None
    ev = hist[-1]
    if not isinstance(ev, dict) or ev.get("action") != "run_recorded":
        return None
    if ev.get("detail") != runs[-1].get("run_dir"):
        return None
    hist = hist[:-1]
    if not hist:
        return None
    pre["history"] = hist
    pre["updated_at"] = hist[-1].get("at")
    return pre


def build_lock_for_run(root: Path, doc: dict, check: dict, plan: dict, at: str, used_extra: list[str] | None = None, input_lock: dict | None = None, environment: dict | None = None, runtime_variables: dict | None = None) -> dict:
    """order run 的锁准备：已有针对当前 order 摘要的显式换锁 head → 原样使用并校验；否则从当前声明构建新锁。
    缺旧件/同版本异内容/篡改 fail-closed（在写任何 run 文件之前；不自动换锁、不 fallback latest）。"""
    order_id = str(doc.get("id"))
    canonical = check.get("canonical_digest") or digest(doc)
    catalog = _catalog(root, _Args(root=str(root)))
    head = _head(root, order_id)
    if head is not None and head.get("order_canonical_digest") == canonical and head.get("order_revision") == doc.get("revision"):
        rel = str(head.get("lock_path") or "")
        p = root / rel if rel else Path()
        if not rel or not p.is_file():
            raise AppError("NF-LOCK-025", message="显式换锁 head 指向的锁文件缺失（head 损坏）",
                           fix="从 locks/<order>/changes 恢复原换锁记录；不要重解析最新代替", path=rel)
        lock = _read_json_obj(p, "NF-LOCK-001", "运行锁")
        req: dict[str, Any] = {"lock": lock, "order": doc, "root": str(root)}
        if catalog is not None:
            req["catalog"] = catalog
        report = _call("run-lock-verify", req)
        if not isinstance(report, dict) or not report.get("ok"):
            _raise_verify(report if isinstance(report, dict) else {})
        if input_lock is not None and lock.get("input_lock_digest") != input_lock.get("lock_digest"):
            raise AppError("NF-FPR-032",
                           message="显式换锁 head 的运行锁与当前输入指纹锁不一致（缺 input_lock_digest 或 digest 不同）",
                           fix="用同一 input_lock 经 run-lock-build 重新生成目标锁后显式换锁；旧锁不静默换输入指纹",
                           path="$.input_lock_digest")
        if runtime_variables is not None:
            hr = lock.get("runtime_variables") if isinstance(lock.get("runtime_variables"), dict) else None
            if hr is None or hr.get("variables_digest") != runtime_variables.get("variables_digest"):
                raise AppError("NF-VAR-010",
                               message="显式换锁 head 的运行锁与当前冻结的运行时变量清单不一致（缺 runtime_variables 或 variables_digest 不同）",
                               fix="用同一运行时变量清单经 run-lock-build 重新生成目标锁后显式换锁；旧锁不静默换运行时变量",
                               path="$.runtime_variables")
        return lock
    recipe = _recipe_for(root, doc)
    used = ["run-lock-build", "assemble-run"] + list(used_extra or [])
    req = {"order": doc, "plan": plan, "used": used, "at": at}
    if recipe is not None:
        req["recipe"] = recipe
    if catalog is not None:
        req["catalog"] = catalog
    if input_lock is not None:
        req["input_lock"] = input_lock
    if environment is not None:
        req["environment"] = environment  # V6-41：环境指纹（进 lock.environment → lock_digest）
    if runtime_variables is not None:
        req["runtime_variables"] = runtime_variables  # V6-44：已冻结运行时变量清单（进 lock.runtime_variables → lock_digest）
    lock = _call("run-lock-build", req)
    if not isinstance(lock, dict):
        raise AppError("NF-LOCK-001", message="run-lock-build 未返回对象锁", fix="升级/重建 nf-app-core")
    if catalog is not None:
        report = _call("run-lock-verify", {"lock": lock, "catalog": catalog, "root": str(root)})
        if not isinstance(report, dict) or not report.get("ok"):
            _raise_verify(report if isinstance(report, dict) else {})
    return lock


class _Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.catalog = None


def _raise_verify(report: dict) -> None:
    issues = report.get("issues") or []
    missing = report.get("missing") or []
    first = issues[0] if issues and isinstance(issues[0], dict) else {}
    code = first.get("code") or "NF-LOCK-002"
    msg = str(first.get("message") or "运行锁校验失败（fail-closed）")
    if missing:
        parts = []
        for m in missing[:8]:
            parts.append(f"{m.get('kind')}:{m.get('id')}@{m.get('version')} expected={m.get('expected_digest')} reason={m.get('reason')}")
        if len(missing) > 8:
            parts.append(f"…+{len(missing) - 8}")
        msg = f"{msg}；missing {len(missing)} 项（{', '.join(parts)}）"
    fix = str(first.get("fix") or "按 missing[].fix 恢复锁要求的精确旧内容；禁止 fallback 到 latest/近似版本")
    raise AppError(code, message=msg, fix=fix, path=first.get("path"), result=report)


def _upgrades(root: Path, lock: dict, catalog: dict | None) -> dict | None:
    if catalog is None:
        return None
    try:
        return _call("run-lock-upgrades", {"lock": lock, "catalog": catalog})
    except AppError as exc:
        return {"schema": "nf-run-lock-upgrades/1", "ok": False,
                "error": {"code": exc.code, "message": exc.message, "fix": exc.fix or ""}}


def _upgrade_line(u: dict) -> str:
    rel = str(u.get("semver_relation") or "unknown")
    change = str(u.get("change") or "upgrade")
    if change == "digest_drift":
        return (f"  [同版本异内容 不相容] {u.get('kind')}:{u.get('id')} {u.get('locked_version')} "
                f"锁={u.get('locked_digest')} ≠ catalog={u.get('current_digest')}")
    tag = "不相容 major" if rel == "major" else ("不相容 unknown" if rel == "unknown" else f"兼容 {rel}")
    return (f"  [{tag}] {u.get('kind')}:{u.get('id')} {u.get('locked_version')} → "
            f"{u.get('current_version')}（{str(u.get('locked_digest'))[:12]}… → {str(u.get('current_digest'))[:12]}…）")


def cmd_show(args) -> Outcome:
    root = _root(args)
    doc, check = _load_order(root, args.order_id)
    cur = _current_lock(root, doc, check, args.order_id)
    lock = cur["lock"]
    catalog = _catalog(root, args)
    up = _upgrades(root, lock, catalog)
    head = cur.get("head")
    result = {
        "schema": "nf-run-lock-show/1",
        "order_id": args.order_id,
        "order_revision": doc.get("revision"),
        "canonical_digest": check.get("canonical_digest"),
        "source": cur["source"],
        "lock_path": cur["lock_path"],
        "lock_revision": cur.get("lock_revision"),
        "lock_digest": lock.get("lock_digest"),
        "lock": lock,
        "head": head,
        "revisions": _lock_revisions(root, args.order_id),
        "changes": _changes(root, args.order_id),
        "upgrades": up,
        "catalog_checked": catalog is not None,
    }
    lines = [
        f"运行锁 {args.order_id} · revision {doc.get('revision')} · lock_digest={lock.get('lock_digest')}",
        f"来源: {'显式换锁记录 lock revision ' + str(cur.get('lock_revision')) if cur['source'] == 'changed' else '最近 run 快照'} · {cur['lock_path']}",
        f"packages ({len(lock.get('packages') or [])}):",
    ]
    for p in lock.get("packages") or []:
        extra = f" tree={p.get('tree')}" if p.get("tree") else ""
        lines.append(f"  {p.get('kind')}:{p.get('id')}@{p.get('version')} digest={p.get('digest')}{extra}")
    caps = lock.get("capabilities") or {}
    lines.append(f"capabilities: registry_digest={caps.get('registry_digest')} · used="
                 + ", ".join(f"{u.get('name')}" for u in (caps.get("used") or [])))
    tool = lock.get("tool") or {}
    lines.append(f"tool: nf_app_core={tool.get('nf_app_core')} · schema_set_digest={tool.get('schema_set_digest')}")
    for u in lock.get("unpinned") or []:
        lines.append(f"  未钉住（缺 digest，未入 packages）: {u.get('kind')}:{u.get('id')}@{u.get('version')} — {u.get('reason')}")
    revs = result["revisions"]
    if revs:
        lines.append(f"锁版本历史 ({len(revs)}):")
        for r in revs:
            lines.append(f"  lock revision {r.get('lock_revision')} · {r.get('lock_digest')} · {r.get('path')}")
    if up is not None and up.get("ok") is not False:
        rows = up.get("available_upgrades") or []
        lines.append(f"有可用升级（仅提示；不改旧锁；新单才用新版本）: {len(rows)} 项")
        for u in rows:
            lines.append(_upgrade_line(u))
        if not rows:
            lines.append("  没有可用升级")
    else:
        lines.append("可用升级：catalog 不存在或读取失败（不猜、不改锁）")
    return Outcome(result=result, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    target = args.target
    tp = Path(target)
    catalog = _catalog(root, args)
    req: dict[str, Any] = {"root": str(root)}
    if tp.is_file() and tp.suffix.lower() == ".json":
        lock = _read_json_obj(tp, "NF-LOCK-001", "运行锁")
        req["lock"] = lock
    else:
        doc, check = _load_order(root, target)
        cur = _current_lock(root, doc, check, target)
        req["lock"] = cur["lock"]
        req["order"] = doc
    if catalog is not None:
        req["catalog"] = catalog
    report = _call("run-lock-verify", req)
    if not isinstance(report, dict):
        raise AppError("NF-LOCK-001", message="run-lock-verify 未返回对象报告", fix="升级/重建 nf-app-core")
    lines = [
        f"运行锁校验 · ok={report.get('ok')} · verdict={report.get('verdict')} · lock_digest={report.get('lock_digest')}",
        f"复算 digest={report.get('computed_digest')} · digest_match={report.get('digest_match')} · "
        f"normalized={report.get('normalized')} · registry_match={report.get('registry_match')} · "
        f"catalog_checked={report.get('catalog_checked')} · content_checked={report.get('content_checked')} · "
        f"packages_checked={report.get('packages_checked')}",
    ]
    for m in report.get("missing") or []:
        lines.append(f"  缺件 {m.get('kind')}:{m.get('id')}@{m.get('version')} expected={m.get('expected_digest')} "
                     f"actual={m.get('actual_digest')} reason={m.get('reason')} · fix: {m.get('fix')}")
    for it in report.get("issues") or []:
        lines.append(f"  问题 {it.get('code')} · {it.get('path')} · {it.get('message')} · fix: {it.get('fix')}")
    if not report.get("ok"):
        _raise_verify(report)
    return Outcome(result=report, human="\n".join(lines))


def cmd_upgrades(args) -> Outcome:
    root = _root(args)
    doc, check = _load_order(root, args.order_id)
    cur = _current_lock(root, doc, check, args.order_id)
    lock = cur["lock"]
    catalog = _catalog(root, args)
    if catalog is None:
        raise AppError("NF-LOCK-014", message="没有 catalog：无法比较可用升级（catalog.json 不存在）",
                       fix="在 data root 放 catalog.json（nf-run-lock-catalog/1）或传 --catalog <file>",
                       path=str(root / "catalog.json"))
    report = _call("run-lock-upgrades", {"lock": lock, "catalog": catalog})
    if not isinstance(report, dict):
        raise AppError("NF-LOCK-001", message="run-lock-upgrades 未返回对象报告", fix="升级/重建 nf-app-core")
    rows = report.get("available_upgrades") or []
    lines = [
        f"可用升级（只读提示；advisory=true；changes_lock=false；不改旧锁）· lock_digest={report.get('lock_digest')}",
        f"registry_match={report.get('registry_match')} · catalog_digest={report.get('catalog_digest')} · 共 {len(rows)} 项",
    ]
    if not rows:
        lines.append("没有可用升级：当前 catalog 没有比锁定版本更新的版本")
    for u in rows:
        lines.append(_upgrade_line(u))
    lines.append("说明：升级只提示，不自动换锁；新单才用新版本；旧单仍按旧锁重建。换锁必须显式 nf lock change <order> --confirm --reason <原因>")
    return Outcome(result=report, human="\n".join(lines))


def _diff_lines(diff: dict) -> list[str]:
    lines: list[str] = []
    for a in diff.get("added") or []:
        lines.append(f"  + {a.get('kind')}:{a.get('id')}@{a.get('version')} digest={a.get('digest')}")
    for r in diff.get("removed") or []:
        lines.append(f"  - {r.get('kind')}:{r.get('id')}@{r.get('version')} digest={r.get('digest')}")
    for c in diff.get("changed") or []:
        before, after = c.get("before") or {}, c.get("after") or {}
        rel = c.get("semver_relation")
        tag = "不相容 major" if c.get("incompatible") else f"兼容 {rel}"
        lines.append(f"  ~ {c.get('kind')}:{c.get('id')} {before.get('version')} → {after.get('version')} [{tag}] "
                     f"{before.get('digest')} → {after.get('digest')}")
    if diff.get("capabilities_changed"):
        lines.append("  ~ capabilities 快照有变化")
    if diff.get("tool_changed"):
        lines.append("  ~ tool 声明有变化")
    if not lines:
        lines.append("  （无包差异：仅能力/工具/来源元数据变化）")
    return lines


def cmd_change(args) -> Outcome:
    root = _root(args)
    doc, check = _load_order(root, args.order_id)
    cur = _current_lock(root, doc, check, args.order_id)
    old_lock = cur["lock"]
    old_digest = old_lock.get("lock_digest")
    confirm = bool(getattr(args, "confirm", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if not confirm:
        raise AppError("NF-LOCK-020", message="换锁被拒绝：缺少显式 --confirm（换锁必须人工确认 old→new diff）",
                       fix="先看 lock show / lock upgrades 的 old→new diff，再带 --confirm --reason <原因> 重试",
                       path="$.confirm")
    if not reason:
        raise AppError("NF-LOCK-021", message="换锁被拒绝：--reason 为空（必须说明为什么换锁，写入 change 记录）",
                       fix="加 --reason <非空原因> 重试", path="$.reason")
    target = getattr(args, "to_lock", None)
    at = _at(args)
    new_lock: dict
    if target:
        p = Path(target)
        if not p.is_file():
            raise AppError("NF-LOCK-022", message=f"换锁目标文件不存在: {p}", fix="--to-lock 指向 nf-run-lock/1 JSON", path=str(p))
        new_lock = _read_json_obj(p, "NF-LOCK-022", "换锁目标锁")
    else:
        catalog = _catalog(root, args)
        if catalog is None:
            raise AppError("NF-LOCK-014", message="--to-latest 需要 catalog（catalog.json 不存在）",
                           fix="在 data root 放 catalog.json 或传 --catalog <file>；或改用 --to-lock <file>",
                           path=str(root / "catalog.json"))
        applied = _call("run-lock-apply-upgrades", {"lock": old_lock, "catalog": catalog, "at": at, "order": doc})
        if not isinstance(applied, dict) or not isinstance(applied.get("lock"), dict):
            raise AppError("NF-LOCK-022", message="run-lock-apply-upgrades 未返回对象锁", fix="升级/重建 nf-app-core")
        new_lock = applied["lock"]
    req: dict[str, Any] = {
        "root": str(root),
        "order_id": args.order_id,
        "new_lock": new_lock,
        "confirm": True,
        "reason": reason,
        "by": getattr(args, "by", None) or "user",
        "at": at,
    }
    if getattr(args, "expected_digest", None):
        req["expected_lock_digest"] = args.expected_digest
    rec = _call("run-lock-change", req)
    if not isinstance(rec, dict):
        raise AppError("NF-LOCK-022", message="run-lock-change 未返回 change 记录", fix="升级/重建 nf-app-core")
    result = {"change": rec, "old_lock_digest": rec.get("old_lock_digest"), "new_lock_digest": rec.get("new_lock_digest"),
              "diff": rec.get("diff"), "new_lock": new_lock,
              "lock_path": str(root / str(rec.get("lock_path") or "")),
              "change_path": str(root / str(rec.get("change_path") or ""))}
    lines = [
        f"显式换锁已记录 · {args.order_id} · revision {doc.get('revision')} · lock revision {rec.get('change_revision')}",
        f"old_lock_digest={rec.get('old_lock_digest')}",
        f"new_lock_digest={rec.get('new_lock_digest')}",
        f"by={rec.get('by')} · at={rec.get('at')} · reason={rec.get('reason')}",
        "diff:",
        *_diff_lines(rec.get("diff") or {}),
        f"新锁: {result['lock_path']} · change 记录: {result['change_path']}",
        f"旧锁保留: {cur['lock_path']}（旧 run 仍按旧锁重建）；下一次 order run 使用新锁；换锁后请重新 preflight（dry-run / can-build）",
    ]
    return Outcome(result=result, human="\n".join(lines))
