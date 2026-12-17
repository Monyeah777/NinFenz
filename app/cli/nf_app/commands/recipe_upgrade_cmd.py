"""V6-18 做法升级与迁移 CLI：recipe diff / upgrades / migrate preview|apply|stay|rollback|list|show|verify。

控制面只做读文件/参数整形与人类可读渲染；diff/preview/迁移/回滚/校验全部走核心 op，
与 Studio/MCP 共用同一 nf-recipe-diff/1 / nf-recipe-upgrades/1 / nf-recipe-migration/1 与 digest。
写操作必须 --confirm + --reason；旧 order/旧 recipe 永不原地改。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from ..io_utils import read_json
from .common import Outcome, now_iso


def _root(args) -> Path:
    from . import order_cmd

    return order_cmd._root(args)


def _at(args) -> str:
    return getattr(args, "at", None) or now_iso()


def _read_doc(path_text: str, what: str) -> dict:
    p = Path(path_text)
    if not p.is_file():
        raise AppError("NF-E-004", message=f"{what} 文件不存在: {p}", fix=f"给出存在的 {what} JSON 文件路径", path=str(p))
    try:
        doc = read_json(p)
    except AppError as exc:
        raise AppError("NF-MIG-001", message=f"{what} 读取失败（{p}）：{exc.message}", fix="按 nf-recipe/1 或 nf-assembly-plan/2 修正 JSON 后重试", path=str(p)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-MIG-001", message=f"{what} 顶层必须是 JSON object: {p}", fix="给合法 JSON object", path=str(p))
    return doc


def _parameters_arg(raw: Any) -> dict | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("{"):
        try:
            val = json.loads(text)
        except ValueError as exc:
            raise AppError("NF-MIG-025", message=f"--parameters 不是合法 JSON object：{exc}", fix='传 {\"参数\": 值} 或 @file.json') from exc
    else:
        p = Path(text)
        if not p.is_file():
            raise AppError("NF-MIG-025", message=f"--parameters 既不是 JSON object 也不是文件：{text}", fix='传 {\"参数\": 值} 或 @file.json', path=str(p))
        val = read_json(p)
    if not isinstance(val, dict):
        raise AppError("NF-MIG-025", message="--parameters 必须是 JSON object", fix='传 {\"参数\": 值}', path="$.parameters")
    return val


def _inventory_arg(args, root: Path) -> dict | None:
    explicit = getattr(args, "inventory", None)
    if explicit:
        return _read_doc(explicit, "inventory")
    p = root / "inventory.json"
    if p.is_file():
        return read_json(p)
    return None


def _preview_req(args, *, with_gates: bool = False) -> tuple[str, dict]:
    root = _root(args)
    new_recipe = _read_doc(args.to, "新 recipe")
    req: dict[str, Any] = {
        "root": str(root),
        "order_id": args.order_id,
        "new_recipe": new_recipe,
        "at": _at(args),
    }
    rev = getattr(args, "revision", None)
    if rev is not None:
        req["revision"] = int(rev)
    params = _parameters_arg(getattr(args, "parameters", None))
    if params is not None:
        req["parameters"] = params
    plan_path = getattr(args, "plan", None)
    if plan_path:
        req["plan"] = _read_doc(plan_path, "plan")
        inv = _inventory_arg(args, root)
        if inv is not None:
            req["inventory"] = inv
    if getattr(args, "inventory", None):
        req["inventory"] = _read_doc(args.inventory, "inventory")
    if with_gates:
        req["confirm"] = bool(getattr(args, "confirm", False))
        req["reason"] = getattr(args, "reason", "") or ""
        req["by"] = getattr(args, "by", None) or "user"
        req["expected_preview_digest"] = getattr(args, "expected_preview_digest", None) or ""
    return str(root), req


def _diff_human(diff: dict) -> str:
    sev = diff.get("severity") or {}
    lines = [
        f"recipe diff {diff.get('from', {}).get('recipe_id')} · {diff.get('from', {}).get('version')} → {diff.get('to', {}).get('version')}"
        f" · same={diff.get('same')} · same_version_diff_digest={diff.get('same_version_diff_digest')}",
        f"from.digest={diff.get('from', {}).get('digest')}",
        f"to.digest={diff.get('to', {}).get('digest')}",
        f"breaking={sev.get('breaking')} · compatible={sev.get('compatible')} · reasons={','.join(sev.get('reasons') or []) or '-'}",
        f"diff_digest={diff.get('diff_digest')}",
    ]
    for c in diff.get("changes") or []:
        tag = "BREAKING" if c.get("breaking") else "ok"
        lines.append(
            f"  [{c.get('kind')} · {tag}] {c.get('path')} · reason={c.get('reason', '-')}"
            f" · old={json.dumps(c.get('old'), ensure_ascii=False)} → new={json.dumps(c.get('new'), ensure_ascii=False)}"
        )
    if not (diff.get("changes") or []):
        lines.append("  （无字段变更）")
    return "\n".join(lines)


def _upgrades_human(res: dict) -> str:
    rows = res.get("items") or []
    lines = [
        f"做法升级候选（只读；旧单不自动升级；新单才用新版）· items={res.get('total')}"
        f" · scanned_recipes={res.get('scanned_recipes')} · scanned_order_revisions={res.get('scanned_order_revisions')}"
    ]
    if not rows:
        lines.append("（没有可用升级候选）")
    for it in rows:
        tag = "同版本异 digest（不冒充同版）" if it.get("same_version_diff_digest") else str(it.get("semver_relation"))
        lines.append(
            f"  {it.get('recipe_id')} {it.get('from', {}).get('version')} ({str(it.get('from', {}).get('digest'))[:12]}…) → "
            f"{it.get('to', {}).get('version')} ({str(it.get('to', {}).get('digest'))[:12]}…) · {tag} · breaking={it.get('breaking')}"
            f" · affected={it.get('affected_count')} · diff_digest={it.get('diff_digest')}"
        )
        for a in it.get("affected") or []:
            lines.append(
                f"    - {a.get('order_id')}@r{a.get('revision')} state={a.get('state')} current={a.get('is_current')}"
                f" · canonical_digest={str(a.get('canonical_digest'))[:12]}…"
            )
    lines.append("下一步：nf recipe migrate preview <order_id> --to <new_recipe.json>（只读预览；apply 必须 --confirm --reason）")
    return "\n".join(lines)


def _preview_human(rec: dict) -> str:
    pv = rec.get("preview") or {}
    lines = [
        f"迁移预览（只读；不写盘）· {rec.get('id')} · state={rec.get('state')} · rollback_of={rec.get('rollback_of')}",
        f"order_ref={rec.get('order_ref', {}).get('order_id')}@r{rec.get('order_ref', {}).get('revision')}"
        f" · canonical_digest={rec.get('order_ref', {}).get('canonical_digest')}",
        f"from={rec.get('from', {}).get('recipe_id')}@{rec.get('from', {}).get('version')} digest={rec.get('from', {}).get('digest')}",
        f"to={rec.get('to', {}).get('recipe_id')}@{rec.get('to', {}).get('version')} digest={rec.get('to', {}).get('digest')}",
        f"impact={pv.get('impact')} · can_build={pv.get('can_build')} · dry_run_verdict={pv.get('dry_run_verdict')}",
        f"parameters_source={pv.get('parameters_source')} · parameters={json.dumps(pv.get('parameters'), ensure_ascii=False, sort_keys=True)}",
        f"effective_parameters={json.dumps(pv.get('effective_parameters'), ensure_ascii=False, sort_keys=True)} · defaulted={','.join(pv.get('defaulted') or []) or '-'}",
        f"diff_digest={rec.get('diff_digest')}",
        f"preview migration_digest={rec.get('migration_digest')}  ← apply/stay 的 --expected-preview-digest",
    ]
    for i in pv.get("param_issues") or []:
        lines.append(f"  param_issue {i.get('code')} · {i.get('path')} · {i.get('message')} · fix: {i.get('fix')}")
    for b in pv.get("blockers") or []:
        lines.append(f"  blocker {b.get('code')} · {b.get('path')} · {b.get('message')} · fix: {b.get('fix')}")
    lines.append("diff 明细：nf recipe diff <old_recipe.json> <new_recipe.json>；确认迁移: nf recipe migrate apply ... --expected-preview-digest <migration_digest> --confirm --reason <原因>；继续旧版: nf recipe migrate stay ...")
    return "\n".join(lines)


def _record_human(rec: dict) -> str:
    kinds = {"migrate": "迁移", "stay": "继续旧版（不变更）", "rollback": "回滚"}
    dec = rec.get("decision") or {}
    app = rec.get("applied") or {}
    nr = app.get("new_order_ref") or {}
    lines = [
        f"迁移记录 {rec.get('id')} · state={rec.get('state')} · kind={dec.get('kind')}（{kinds.get(str(dec.get('kind')), '')}）",
        f"by={dec.get('by')} · at={dec.get('at')} · reason={dec.get('reason')}",
        f"order_ref={rec.get('order_ref', {}).get('order_id')}@r{rec.get('order_ref', {}).get('revision')}"
        f" · from={rec.get('from', {}).get('version')} → to={rec.get('to', {}).get('version')}",
    ]
    if nr:
        lines.append(
            f"new_order_ref={nr.get('order_id')}@r{nr.get('revision')} · canonical_digest={nr.get('canonical_digest')}"
            f" · release_digest={nr.get('release_digest')}"
        )
        lines.append(
            f"old_recipe_digest={app.get('old_recipe_digest')} · new_recipe_digest={app.get('new_recipe_digest')}"
            f" · old_lock_digest={app.get('old_lock_digest')} · new_lock_digest={app.get('new_lock_digest')}"
        )
        ver = app.get("verification") or {}
        lines.append(
            f"迁移后校验: param_ok={ver.get('param_ok')} · can_build={ver.get('can_build')} · dry_run_verdict={ver.get('dry_run_verdict')}"
        )
    lines.append(f"rollback_of={rec.get('rollback_of')} · rolled_back_by={rec.get('rolled_back_by')} · diff_digest={rec.get('diff_digest')}")
    lines.append(f"migration_digest={rec.get('migration_digest')}")
    lines.append("旧 revision/旧 recipe 原样保留；回滚是追加 reverse record + 新 revision（旧记录不删）。verify: nf recipe migrate verify <id>")
    return "\n".join(lines)


def cmd_recipe_diff(args) -> Outcome:
    old = _read_doc(args.old, "旧 recipe")
    new = _read_doc(args.new, "新 recipe")
    diff = core.call_ok("recipe-diff", {"from": old, "to": new})
    return Outcome(result=diff, human=_diff_human(diff))


def cmd_recipe_upgrades(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "recipe", None):
        req["recipe_id"] = args.recipe
    res = core.call_ok("recipe-upgrades", req)
    return Outcome(result=res, human=_upgrades_human(res))


def cmd_migrate_preview(args) -> Outcome:
    _root_dir, req = _preview_req(args)
    rec = core.call_ok("recipe-migration-preview", req)
    return Outcome(result=rec, human=_preview_human(rec))


def cmd_migrate_rollback_preview(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "migration_id": args.migration_id, "at": _at(args)}
    if getattr(args, "plan", None):
        req["plan"] = _read_doc(args.plan, "plan")
        inv = _inventory_arg(args, root)
        if inv is not None:
            req["inventory"] = inv
    rec = core.call_ok("recipe-migration-preview", req)
    return Outcome(result=rec, human=_preview_human(rec))


def cmd_migrate_apply(args) -> Outcome:
    _root_dir, req = _preview_req(args, with_gates=True)
    rec = core.call_ok("recipe-migration-migrate", req)
    return Outcome(result=rec, human=_record_human(rec))


def cmd_migrate_stay(args) -> Outcome:
    _root_dir, req = _preview_req(args, with_gates=True)
    rec = core.call_ok("recipe-migration-stay", req)
    return Outcome(result=rec, human=_record_human(rec))


def cmd_migrate_rollback(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root),
        "migration_id": args.migration_id,
        "confirm": bool(getattr(args, "confirm", False)),
        "reason": getattr(args, "reason", "") or "",
        "by": getattr(args, "by", None) or "user",
        "at": _at(args),
    }
    exp = getattr(args, "expected_preview_digest", None)
    if exp:
        req["expected_preview_digest"] = exp
    if getattr(args, "plan", None):
        req["plan"] = _read_doc(args.plan, "plan")
        inv = _inventory_arg(args, root)
        if inv is not None:
            req["inventory"] = inv
    rec = core.call_ok("recipe-migration-rollback", req)
    return Outcome(result=rec, human=_record_human(rec))


def cmd_migrate_list(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "order_id", None):
        req["order_id"] = args.order_id
    res = core.call_ok("recipe-migration-list", req)
    lines = [f"迁移记录（只读）· total={res.get('total')} · invalid={len(res.get('invalid') or [])}"]
    for r in res.get("items") or []:
        dec = r.get("decision") or {}
        nr = (r.get("applied") or {}).get("new_order_ref") or {}
        lines.append(
            f"  {r.get('id')} · state={r.get('state')} · kind={dec.get('kind')} · order={r.get('order_ref', {}).get('order_id')}"
            f"@r{r.get('order_ref', {}).get('revision')} → new_rev={nr.get('revision')} · rolled_back_by={r.get('rolled_back_by')}"
            f" · at={dec.get('at')} · reason={dec.get('reason')}"
        )
    for bad in res.get("invalid") or []:
        lines.append(f"  坏记录 {bad.get('file')}: {bad.get('error', {}).get('code')} {bad.get('error', {}).get('message')}")
    if not (res.get("items") or []):
        lines.append("（还没有迁移记录）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_migrate_show(args) -> Outcome:
    root = _root(args)
    rec = core.call_ok("recipe-migration-show", {"root": str(root), "migration_id": args.migration_id})
    return Outcome(result=rec, human=_record_human(rec))


def cmd_migrate_verify(args) -> Outcome:
    root = _root(args)
    rep = core.call_ok("recipe-migration-verify", {"root": str(root), "migration_id": args.migration_id})
    lines = [
        f"迁移记录复核 · {args.migration_id} · ok={rep.get('ok')} · verdict={rep.get('verdict')}",
        f"state={rep.get('state')} · digest_match={rep.get('digest_match')} · computed={rep.get('computed_migration_digest')}",
        f"checks={json.dumps(rep.get('checks') or {}, ensure_ascii=False, sort_keys=True)}",
    ]
    for it in rep.get("issues") or []:
        lines.append(f"  issue {it.get('code')} · {it.get('path')} · {it.get('message')} · fix: {it.get('fix')}")
    return Outcome(result=rep, human="\n".join(lines))
