"""V6-50 供应商能力卡 / 模型无关路由 CLI：`nf provider save|show|list|validate` 与 `nf route plan|save|show|list|verify|attach-needs`。

- provider save（写 op，capability edit + consent）：归一化 nf-provider-capability/1 + provider_digest，
  存 <root>/provider-cards/<id>.json；同摘要幂等，改卡覆盖（新 digest，旧 route plan 将判过期）。
- provider show/list/validate（只读）：show 复核 schema/id/摘要（被改→NF-RTE-014）；list 把坏/被改/改名进 invalid；
  validate 给归一化 card + issues。
- route plan（只读）：从 `--needs` / `--request` / `--task-id` / `--recipe-path` 取模型无关 needs，
  扫全部 provider 能力卡 → nf-route-plan/1：candidates 永远列全部 local+online（含不合格）→ eligible/missing/score/why；
  chosen=最高分合格卡（score 降序/cost 升序/context_limit 降序/provider_id 升序），无合格→null；有无效卡→blocked/chosen=null。
- route save（写 op，capability edit + consent）：保存 <root>/route-plans/rp_<plan_digest[:16]>.json。
- route show/list/verify（只读）：verify 复核 plan_digest、catalog_digest（stale）并按 needs 重算。
- route attach-needs（写 op，需 --confirm --reason）：把 needs 挂到 task（新 task_digest/id 版本）或 recipe.provider_needs；
  换 provider 不改 provider_needs/任务或 recipe 做法。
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


def _read_json_file(path: str, what: str) -> Any:
    try:
        raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-RTE-001", message=f"{what} 文件读不到：{path}（{exc}）", fix=f"给存在的 JSON 文件路径（{what}），或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-RTE-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _card_lines(c: dict) -> list[str]:
    cost = c.get("cost") or {}
    lines = [
        f"provider 能力卡 {c.get('id')} · {c.get('name')} · [{c.get('kind')}] · version={c.get('version')} · provider_digest={c.get('provider_digest')}",
        f"  capabilities={c.get('capabilities')} · context_limit={c.get('context_limit')} tokens",
        f"  cost={cost.get('amount')} {cost.get('unit')} · privacy_level={c.get('privacy_level')} · offline={c.get('offline')} · availability={c.get('availability')}",
        f"  limits={c.get('limits')} · stats={json.dumps(c.get('stats') or {}, ensure_ascii=False, sort_keys=True)}",
    ]
    return lines


def _needs_line(n: dict) -> str:
    return (f"needs: required_capabilities={n.get('required_capabilities')} · min_context_tokens={n.get('min_context_tokens')} · "
            f"min_privacy_level={n.get('min_privacy_level')} · requires_offline={n.get('requires_offline')} · max_cost={n.get('max_cost')}")


def _fmt_need(x: dict) -> str:
    return f"need={x.get('need')} value={x.get('value')} required={x.get('required')} actual={x.get('actual')}"


def _plan_lines(plan: dict) -> list[str]:
    lines = [
        f"route plan {plan.get('id')} · plan_digest={plan.get('plan_digest')} · scoring={plan.get('scoring')} · catalog_digest={plan.get('catalog_digest')}",
        f"  source={json.dumps(plan.get('source'), ensure_ascii=False, sort_keys=True)} · needs_digest={plan.get('needs_digest')}",
        "  " + _needs_line(plan.get("needs") or {}),
        f"  {plan.get('summary')}",
        f"  routable={plan.get('routable')} blocked={plan.get('blocked')} candidate_count={plan.get('candidate_count')} eligible_count={plan.get('eligible_count')} local_count={plan.get('local_count')} online_count={plan.get('online_count')}",
        "  candidates（全部本地与在线 provider 永远列出，不合格也列出并说明缺项）:",
    ]
    for c in plan.get("candidates") or []:
        kind = str(c.get("kind", "")).upper()
        lines.append(f"  [{kind}] {c.get('provider_id')} · {c.get('name')} · eligible={c.get('eligible')} chosen={c.get('chosen')} score={c.get('score')} · provider_digest={c.get('provider_digest')}")
        lines.append(f"      capabilities={c.get('capabilities')} context_limit={c.get('context_limit')} tokens cost={(c.get('cost') or {}).get('amount')} privacy_level={c.get('privacy_level')} offline={c.get('offline')} availability={c.get('availability')}")
        met = c.get("met") or []
        missing = c.get("missing") or []
        lines.append("      met: " + ("; ".join(_fmt_need(m) for m in met) if met else "(无)"))
        if missing:
            for m in missing:
                lines.append(f"      MISSING: {_fmt_need(m)} · {m.get('message')}")
        else:
            lines.append("      missing: (无)")
        lines.append(f"      why: {c.get('why')}")
    chosen = plan.get("chosen")
    if chosen:
        lines.append(f"  chosen: {chosen.get('provider_id')} ({chosen.get('name')}) kind={chosen.get('kind')} score={chosen.get('score')} provider_digest={chosen.get('provider_digest')}")
    else:
        lines.append("  chosen: null（无 provider 被选中；不会静默 fallback 到其他 provider；缺项/阻断原因见上）")
    inv = plan.get("invalid_providers") or []
    if inv:
        lines.append(f"  invalid_providers={len(inv)}（存在无效/被改能力卡：fail-closed，blocked=true，chosen=null）:")
        for i in inv:
            lines.append(f"    [INVALID] {i.get('provider_id')} · {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return lines


def cmd_save(args) -> Outcome:
    root = _root(args)
    card = _read_json_file(args.card, "card")
    res = _call("provider-card-save", {"root": str(root), "card": card})
    lines = [f"已保存 provider 能力卡（<root>/provider-cards/{res.get('id')}.json）："] + _card_lines(res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("provider-card-show", {"root": str(root), "provider_id": args.id})
    return Outcome(result=res, human="\n".join(_card_lines(res)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("provider-card-list", {"root": str(root)})
    lines = [f"provider 能力卡 {res.get('count')} 张（local {res.get('local_count')} / online {res.get('online_count')}）· invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for p in res.get("providers") or []:
        lines.extend(_card_lines(p))
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('provider_id')} · {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    card_file = getattr(args, "card", None)
    card_id = getattr(args, "id", None)
    if card_file and card_id:
        raise AppError("NF-RTE-001", message="--card 与 --id 只能给一个", fix="内联校验给 --card file.json；已存卡校验给 --root D --id local_xxx")
    if card_file:
        req["card"] = _read_json_file(card_file, "card")
    elif card_id:
        req["root"] = str(root)
        req["provider_id"] = card_id
    else:
        raise AppError("NF-RTE-001", message="provider validate 需要 --card 或 --id", fix="给 --card file.json，或 --root D --id local_xxx")
    res = _call("provider-card-validate", req)
    lines = [f"provider 能力卡校验 ok={res.get('ok')} source={res.get('source')} provider_digest={res.get('provider_digest')} validate_digest={res.get('validate_digest')}"]
    if res.get("card"):
        lines.extend(_card_lines(res["card"]))
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('severity')}] {i.get('code')} @ {i.get('path')}: {i.get('message')}")
        lines.append(f"      fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def _route_req(args) -> tuple[str, dict]:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    given = 0
    if getattr(args, "needs", None):
        req["needs"] = _read_json_file(args.needs, "needs")
        given += 1
    if getattr(args, "request", None):
        req["request"] = _read_json_file(args.request, "request")
        given += 1
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
        given += 1
    if getattr(args, "recipe_path", None):
        req["recipe_path"] = args.recipe_path
        given += 1
    if given != 1:
        raise AppError("NF-RTE-001", message="需要且只能给 --needs / --request / --task-id / --recipe-path 之一", fix="--needs needs.json 或 --request req.json 或 --task-id st_… 或 --recipe-path recipes/x.json")
    return root, req


def cmd_route_plan(args) -> Outcome:
    _root_path, req = _route_req(args)
    res = _call("route-plan", req)
    return Outcome(result=res, human="\n".join(_plan_lines(res)))


def cmd_route_save(args) -> Outcome:
    root, req = _route_req(args)
    res = _call("route-save", req)
    lines = [f"已保存路线计划：<root>/route-plans/{res.get('id')}.json"] + _plan_lines(res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_route_show(args) -> Outcome:
    root = _root(args)
    res = _call("route-show", {"root": str(root), "plan_id": args.id})
    return Outcome(result=res, human="\n".join(_plan_lines(res)))


def cmd_route_list(args) -> Outcome:
    root = _root(args)
    res = _call("route-list", {"root": str(root)})
    lines = [f"路线计划 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for p in res.get("plans") or []:
        lines.append(f"  {p.get('id')} · plan_digest={p.get('plan_digest')} · chosen={p.get('chosen_provider_id')} · candidates={p.get('candidate_count')} eligible={p.get('eligible_count')} routable={p.get('routable')} blocked={p.get('blocked')} · needs_digest={p.get('needs_digest')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_route_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    plan_file = getattr(args, "plan", None)
    plan_id = getattr(args, "id", None)
    if plan_file and plan_id:
        raise AppError("NF-RTE-001", message="--plan 与 --id 只能给一个", fix="复核已存计划给 --id rp_…；复核内联计划给 --plan plan.json")
    if plan_file:
        req["plan"] = _read_json_file(plan_file, "plan")
    elif plan_id:
        req["plan_id"] = plan_id
    else:
        raise AppError("NF-RTE-001", message="route verify 需要 --id 或 --plan", fix="给 --root D --id rp_…，或 --plan plan.json")
    res = _call("route-verify", req)
    lines = [
        f"路线计划复核 ok={res.get('ok')} · source={res.get('source')} · plan_id={res.get('plan_id')}",
        f"  plan_digest={res.get('plan_digest')} · recomputed_plan_digest={res.get('recomputed_plan_digest')}",
        f"  current_catalog_digest={res.get('current_catalog_digest')} · stale={res.get('stale')} · verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('severity')}] {i.get('code')} @ {i.get('path')}: {i.get('message')}")
        lines.append(f"      fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_attach_needs(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "target": args.target, "needs": _read_json_file(args.needs, "needs"),
        "confirm": bool(getattr(args, "confirm", False)), "reason": getattr(args, "reason", None) or "",
        "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    if getattr(args, "recipe_path", None):
        req["recipe_path"] = args.recipe_path
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("provider-needs-attach", req)
    n = res.get("provider_needs") or {}
    lines = [
        f"provider_needs 已挂接：target={res.get('target_kind')} {res.get('previous_target_id')} -> {res.get('target_id')} already={res.get('already')} changed={res.get('changed')}",
        "  " + _needs_line(n),
        f"  needs_digest={res.get('needs_digest')} · target_path={res.get('target_path')} · target_digest={res.get('target_digest')}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} receipt_digest={res.get('receipt_digest')}",
        "  换 provider 不改 provider_needs / 任务合同摘要 / recipe 做法；更新 provider 能力卡后请重新 route plan。",
    ]
    if res.get("target_kind") == "task" and res.get("target_id") != res.get("previous_target_id"):
        lines.append(f"  新任务版本：{res.get('target_id')}（旧任务 {res.get('previous_target_id')} 不变；用新 task_id 做 route plan --task-id）")
    return Outcome(result=res, human="\n".join(lines))
