"""V6-38 输入指纹锁 CLI：input-lock build / show / verify / diff（nf-input-fingerprint-lock/1）。

只读：build/show/verify/diff（不写 root；--out 只在显式路径写一份锁文件）。
写：build --save --confirm --reason（core op input-lock-save，fs_write + capability edit + consent；存 root/input-locks/<order>/<lock_digest>.json + head）。
纪律：缺 digest/内容不符/文件缺失/坏路径/url 未抓取 → 核心直接失败，不自动填 digest；diff 按 slot（added/removed/changed/equal）
并由核心复算两份锁的 lock_digest；verify 不可归因时给首条 issue 码（失败非零）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from ..io_utils import read_json, write_json_atomic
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


def _texts(args) -> dict[str, str] | None:
    path = getattr(args, "inputs", None)
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        raise AppError("NF-FPR-001", message=f"--inputs 文件不存在: {p}", fix="给 --inputs 指向 {slot: text} JSON 文件")
    doc = read_json(p)
    if not isinstance(doc, dict):
        raise AppError("NF-FPR-001", message="--inputs 顶层必须是 JSON object（{slot: text}）", fix='传 {"SLT-01": "实际文本"}')
    for k, v in doc.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise AppError("NF-FPR-001", message="--inputs 必须是 {slot: string} JSON object", fix="slot 与文本都必须是字符串")
    return doc


def _lock_target(root: Path, target: str) -> tuple[dict, str]:
    """返回 (lock, 来源标签)。target: order id（已保存 head 或最新 run 的 input-lock.json）/ run 目录 / 锁 JSON 文件。"""
    p = Path(target)
    if p.is_dir():
        f = p / "input-lock.json"
        if not f.is_file():
            raise AppError("NF-FPR-023", message=f"run 目录没有 input-lock.json: {f}",
                           fix="给 order run 生成的 run 目录；旧 run 无输入锁不冒充有锁", path=str(f))
        try:
            doc = read_json(f)
        except AppError as exc:
            raise AppError("NF-FPR-016", message=f"input-lock.json 不是合法 JSON: {exc.message}",
                           fix="恢复原 input-lock.json；不要手改") from exc
        if not isinstance(doc, dict):
            raise AppError("NF-FPR-016", message="input-lock.json 顶层必须是 JSON object", fix="恢复原输入指纹锁")
        lock = _call("input-lock-show", {"lock": doc})
        return lock, str(f)
    if p.is_file():
        try:
            doc = read_json(p)
        except AppError as exc:
            raise AppError("NF-FPR-016", message=f"输入指纹锁不是合法 JSON: {exc.message}",
                           fix="给 nf-input-fingerprint-lock/1 JSON 文件") from exc
        if not isinstance(doc, dict):
            raise AppError("NF-FPR-016", message="输入指纹锁顶层必须是 JSON object", fix="给 nf-input-fingerprint-lock/1 JSON 文件")
        lock = _call("input-lock-show", {"lock": doc})
        return lock, str(p)
    lock = _call("input-lock-show", {"root": str(root), "order_id": target})
    # 来源标签只用于人读：先 head，后最新 run
    head = root / "input-locks" / target / "head.json"
    if head.is_file():
        try:
            h = read_json(head)
            if isinstance(h, dict) and isinstance(h.get("lock_path"), str):
                return lock, str(root / h["lock_path"])
        except AppError:
            pass
    return lock, f"order:{target}"


def _lock_lines(lock: dict) -> list[str]:
    entries = lock.get("entries") or []
    sm = lock.get("summary") or {}
    lines = [
        f"输入指纹锁 {lock.get('id')} · lock_digest={lock.get('lock_digest')} · order={lock.get('order_ref')}@r{lock.get('order_revision')}",
        f"summary: inputs={sm.get('inputs')} with_digest={sm.get('with_digest')} bytes_total={sm.get('bytes_total')} kinds={sm.get('by_kind')}",
    ]
    for e in entries:
        ds = f" dataset_digest={e.get('dataset_digest')}" if e.get("dataset_digest") else ""
        lines.append(
            f"  {e.get('slot')} [{e.get('kind')}] {e.get('bytes')}B digest={e.get('digest')}{ds} source={e.get('source')} uri={e.get('uri')}"
        )
    if not entries:
        lines.append("  （空输入清单：inputs=[]；空锁合法但 summary.inputs=0）")
    return lines


def cmd_build(args) -> Outcome:
    root = _root(args)
    texts = _texts(args)
    req: dict[str, Any] = {"root": str(root), "order_id": args.order_id, "at": _at(args)}
    if texts is not None:
        req["texts"] = texts
    lock = _call("input-lock-build", req)
    if not isinstance(lock, dict) or lock.get("schema") != "nf-input-fingerprint-lock/1":
        raise AppError("NF-FPR-016", message="input-lock-build 未返回 nf-input-fingerprint-lock/1", fix="升级/重建 nf-app-core")
    out_path = getattr(args, "out", None)
    if out_path:
        p = Path(out_path)
        write_json_atomic(p, lock, canonical=True)
    lines = _lock_lines(lock)
    if out_path:
        lines.append(f"已写出锁文件: {Path(out_path)}")
    result: dict[str, Any] = lock
    if getattr(args, "save", False):
        confirm = bool(getattr(args, "confirm", False))
        reason = (getattr(args, "reason", None) or "").strip()
        if not confirm:
            raise AppError("NF-FPR-030", message="保存输入指纹锁被拒绝：缺少显式 --confirm",
                           fix="先看 input-lock build 的锁与 lock_digest，再带 --save --confirm --reason <原因> 重试",
                           path="$.confirm")
        if not reason:
            raise AppError("NF-FPR-031", message="保存输入指纹锁被拒绝：--reason 为空",
                           fix="加 --reason <非空原因> 重试", path="$.reason")
        sreq: dict[str, Any] = {
            "root": str(root), "lock": lock, "confirm": True, "reason": reason,
            "at": _at(args), "by": getattr(args, "by", None) or "user",
        }
        if texts is not None:
            sreq["texts"] = texts
        saved = _call("input-lock-save", sreq)
        lines.append(f"已保存输入指纹锁: {saved.get('lock_path')}（head={saved.get('head_path')}，already={saved.get('already')}，by={saved.get('by')}，reason={saved.get('reason')}）")
        result = {**lock, "saved": saved}
    return Outcome(result=result, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    lock, source = _lock_target(root, args.target)
    lines = [*_lock_lines(lock), f"来源: {source}（只读）"]
    return Outcome(result=lock, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    target = args.target
    lock, source = _lock_target(root, target)
    texts = _texts(args)
    req: dict[str, Any] = {"lock": lock, "root": str(root)}
    # order id 目标 → 带当前 order 校验 order_ref/revision/槽位/声明 digest
    tpath = Path(target)
    if not tpath.exists():
        op = root / "orders" / f"{target}.json"
        if op.is_file():
            try:
                order = read_json(op)
                if isinstance(order, dict):
                    req["order"] = order
            except AppError:
                pass
    explicit_order = getattr(args, "order", None)
    if explicit_order:
        op = root / "orders" / f"{explicit_order}.json"
        if not op.is_file():
            raise AppError("NF-FPR-014", message=f"生产单不存在: {explicit_order}", fix="给 --order po_... 指向存在订单")
        req["order"] = read_json(op)
    if texts is not None:
        req["texts"] = texts
    report = _call("input-lock-verify", req)
    if not isinstance(report, dict):
        raise AppError("NF-FPR-020", message="input-lock-verify 未返回对象报告", fix="升级/重建 nf-app-core")
    lines = [
        f"输入指纹锁校验 · ok={report.get('ok')} · verdict={report.get('verdict')} · lock_digest={report.get('lock_digest')}",
        f"复算 digest={report.get('computed_digest')} · digest_match={report.get('digest_match')} · id_match={report.get('id_match')} · "
        f"normalized={report.get('normalized')} · schema_ok={report.get('schema_ok')} · content_checked={report.get('content_checked')} · entries_checked={report.get('entries_checked')}",
        f"来源: {source}（只读复核；给 root 时逐条实际内容重算，内联 text 需 --inputs）",
    ]
    for i in report.get("issues") or []:
        lines.append(f"  问题 {i.get('code')} · {i.get('path')} · {i.get('message')} · fix: {i.get('fix')}")
    if not report.get("ok"):
        issues = report.get("issues") or []
        first = issues[0] if issues and isinstance(issues[0], dict) else {}
        code = first.get("code") or "NF-FPR-020"
        raise AppError(code, message=str(first.get("message") or "输入指纹锁校验失败（fail-closed）"),
                       fix=str(first.get("fix") or "按 issues[].fix 修复输入/锁后重试"),
                       path=first.get("path"), result=report)
    return Outcome(result=report, human="\n".join(lines))


def _diff_lines(diff: dict) -> list[str]:
    sm = diff.get("summary") or {}
    lines = [
        f"输入指纹锁差异 · from={diff.get('from_id')} ({diff.get('from_lock')}) → to={diff.get('to_id')} ({diff.get('to_lock')})",
        f"summary: total={sm.get('total')} added={sm.get('added')} removed={sm.get('removed')} changed={sm.get('changed')} equal={sm.get('equal')}",
        f"diff_digest: {diff.get('diff_digest')}",
    ]
    state_label = {"added": "[ADDED]", "removed": "[REMOVED]", "changed": "[CHANGED]", "equal": "[EQUAL]"}
    for c in diff.get("changes") or []:
        st = c.get("state")
        lines.append(
            f"  {state_label.get(st, '[' + str(st).upper() + ']')} slot={c.get('slot')} "
            f"old_digest={c.get('old_digest')} ({c.get('old_bytes')}B) → new_digest={c.get('new_digest')} ({c.get('new_bytes')}B)"
        )
        if st == "changed":
            lines.append(f"    changed_fields={c.get('changed_fields')} old_source={(c.get('old') or {}).get('source')} new_source={(c.get('new') or {}).get('source')}")
    if not diff.get("changes"):
        lines.append("  （两份锁都是空输入清单）")
    return lines


def cmd_diff(args) -> Outcome:
    root = _root(args)
    old, old_src = _lock_target(root, args.from_target)
    new, new_src = _lock_target(root, args.to_target)
    diff = _call("input-lock-diff", {"from_lock": old, "to_lock": new})
    if not isinstance(diff, dict):
        raise AppError("NF-FPR-021", message="input-lock-diff 未返回对象差异", fix="升级/重建 nf-app-core")
    lines = _diff_lines(diff)
    lines.append(f"来源: from={old_src} · to={new_src}（按 slot 主键；old/new 完整 entry 含 digest/bytes）")
    return Outcome(result=diff, human="\n".join(lines))
