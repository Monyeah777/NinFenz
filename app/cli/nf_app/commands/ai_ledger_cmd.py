"""V6-52 AI 运行史料 CLI：nf ai-ledger append/history/trace/verify/export。

- append（写 op，capability edit + consent）：从真实 V6-46 accepted candidate / V6-47 applied action / V6-51 accepted local-run
  构建并 append nf-ai-provenance/1 记录到 <root>/ai-ledger/ledger.json（append-only 链）；复核来源摘要与对象文件实际 sha256，
  缺对象/矛盾/未接受 fail-closed 零写；同来源同内容幂等 already；不同内容 NF-AIL-013。
- history（只读）：按 --object KIND:ID / --kind / --id / --path / --path-prefix / --digest / --task-id / --candidate-id /
  --action-id 过滤；同对象按 at 时序；--digest 匹配 subject.digest_before|digest_after|output_digest|context_digest|record_digest。
- trace（只读）：--record <aip_…|record_digest> 或过滤条件 → 每条记录一跳 subject 活文件摘要 / task / V6-48 context manifest
  （context_digest 复算 + proof）/ provider 能力卡 / candidate / action / acceptance；缺失给 missing/no_manifest/not_recorded。
- verify（只读）：复算 record_digest / entry_digest / prev 链 / seq / count / head_digest / ledger_digest；被改 ok=false + issues。
- export（写 op，capability edit + consent）：--format json|csv --out FILE 写实际文件 + FILE.manifest.json（digest/count 可复算），
  过滤生效；--out 不得落入 root 制品目录；不改原对象。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome

_FILTER_ATTRS = ("kind", "id", "path", "path_prefix", "digest", "task_id", "candidate_id", "action_id")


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


def _filters(args) -> dict[str, Any]:
    req: dict[str, Any] = {}
    obj = getattr(args, "object", None)
    if obj:
        if ":" not in obj:
            raise AppError("NF-AIL-001", message="--object 必须形如 KIND:ID（如 document:drafts/article.md 或 slot:st_…）",
                           fix="给 --object KIND:ID；或用 --kind 与 --id 分别指定")
        kind, sid = obj.split(":", 1)
        kind = kind.strip()
        sid = sid.strip()
        if not kind or not sid:
            raise AppError("NF-AIL-001", message="--object 的 KIND 与 ID 都不能为空", fix="给 --object KIND:ID（如 document:drafts/article.md）")
        req["kind"] = kind
        req["id"] = sid
    for attr in _FILTER_ATTRS:
        v = getattr(args, attr, None)
        if v is None or v == "":
            continue
        if attr in req and req[attr] != v:
            raise AppError("NF-AIL-001", message=f"--object 与 --{attr.replace('_', '-')} 冲突（{req[attr]!r} vs {v!r}）",
                           fix="只给一种筛选方式或在 --object / 单独参数间给一致的值")
        req[attr] = v
    return req


def _record_line(r: dict) -> str:
    subject = r.get("subject") or {}
    prov = r.get("provider") or {}
    usage = r.get("usage") or {}
    acc = r.get("acceptance")
    acc_s = "-"
    if isinstance(acc, dict):
        acc_s = f"{acc.get('accepted_by')}@{acc.get('accepted_at')} digest={acc.get('acceptance_digest')}"
    return (
        f"  #{r.get('ledger_seq')} {r.get('id')} · at={r.get('at')} · subject={subject.get('kind')}:{subject.get('id')} ({subject.get('path')}) "
        f"· {str(subject.get('digest_before'))[:12]}→{str(subject.get('digest_after'))[:12]} · provider={prov.get('id')}({prov.get('kind')}) "
        f"card={prov.get('card_id') or '-'} · model={r.get('model')} · prompt_version={r.get('prompt_version')} "
        f"· context_manifest_id={r.get('context_manifest_id') or '-'} context_digest={r.get('context_digest') or '-'} "
        f"· tokens={usage.get('prompt_tokens')}/{usage.get('completion_tokens')}/{usage.get('total_tokens')} cost={usage.get('cost')} {usage.get('unit')} src={usage.get('source')} "
        f"· output_digest={r.get('output_digest')} · candidate_id={r.get('candidate_id') or '-'} action_ids={','.join(r.get('action_ids') or []) or '-'} "
        f"· acceptance={acc_s} · source={r.get('source', {}).get('kind')}:{r.get('source', {}).get('id')} · record_digest={r.get('record_digest')}"
    )


def cmd_append(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "source_kind": args.source_kind, "source_id": args.source_id,
        "confirm": bool(args.confirm), "reason": args.reason, "by": args.by,
    }
    if args.at:
        req["at"] = args.at
    res = _call("ai-ledger-append", req)
    head = "已追加史料记录" if res.get("added") else "同来源同内容已有史料记录（幂等 already=true，未重复追加）"
    lines = [
        f"{head}：{res.get('record_id')} · seq={res.get('seq')} · count={res.get('count')} · ledger_digest={res.get('ledger_digest')} · head_digest={res.get('head_digest')}",
        _record_line(res.get("record") or {}),
        f"  append_digest={res.get('append_digest')} · at={res.get('at')} by={res.get('by')} reason={res.get('reason')}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    root = _root(args)
    filters = _filters(args)
    req: dict[str, Any] = {"root": str(root)}
    req.update(filters)
    res = _call("ai-ledger-history", req)
    sel = res.get("selection") or {}
    flt = ", ".join(f"{k}={v}" for k, v in sel.items() if v) or "（无过滤，全量）"
    lines = [
        f"AI 运行史料 {res.get('count')}/{res.get('total')} 条 · filters: {flt}",
        f"  ledger_digest={res.get('ledger_digest')} · head_digest={res.get('head_digest')} · list_digest={res.get('list_digest')}",
    ]
    for r in res.get("records") or []:
        lines.append(_record_line(r))
    return Outcome(result=res, human="\n".join(lines))


def cmd_trace(args) -> Outcome:
    root = _root(args)
    filters = _filters(args)
    req: dict[str, Any] = {"root": str(root)}
    req.update(filters)
    rid = getattr(args, "record", None) or getattr(args, "record_id", None)
    if rid:
        req["record_id"] = rid
    res = _call("ai-ledger-trace", req)
    lines = [
        f"AI 运行史料追源 {res.get('count')} 条 · ledger_digest={res.get('ledger_digest')} · head_digest={res.get('head_digest')} · trace_digest={res.get('trace_digest')}",
    ]
    for it in res.get("items") or []:
        r = it.get("record") or {}
        sl = it.get("subject_live") or {}
        task = it.get("task") or {}
        ctx = it.get("context") or {}
        prov = it.get("provider") or {}
        cand = it.get("candidate")
        act = it.get("action")
        acc = it.get("acceptance")
        lines.append(
            f"记录 {it.get('record_id')} · subject {r.get('subject', {}).get('kind')}:{r.get('subject', {}).get('id')} ({r.get('subject', {}).get('path')}) "
            f"live_exists={sl.get('exists')} live_digest={sl.get('digest')} matches_recorded_after={sl.get('matches_digest_after')} "
            f"· ledger seq={it.get('ledger', {}).get('seq')} verified={it.get('ledger', {}).get('verified')} entry_digest={it.get('ledger', {}).get('entry_digest')}"
        )
        lines.append(
            f"  task: status={task.get('status')} task_id={task.get('task_id')} task_digest={task.get('task_digest')} actual={task.get('actual_digest')} path={task.get('path')}"
        )
        lines.append(
            f"  context: status={ctx.get('status')} manifest_id={ctx.get('context_manifest_id')} call_id={ctx.get('call_id')} context_digest={ctx.get('context_digest')} "
            f"digest_matches={ctx.get('digest_matches')} manifest_path={ctx.get('manifest_path')} manifest_digest={ctx.get('manifest_digest')} · proof={ctx.get('proof')}"
        )
        lines.append(
            f"  provider: status={prov.get('status')} provider_id={prov.get('provider_id')} kind={prov.get('kind')} card_id={prov.get('card_id')} card_digest={prov.get('card_digest')} actual={prov.get('actual_digest')} path={prov.get('path')}"
        )
        lines.append(f"  candidate: {json.dumps(cand, ensure_ascii=False, sort_keys=True) if cand else '-'}")
        lines.append(f"  action: {json.dumps(act, ensure_ascii=False, sort_keys=True) if act else '-'}")
        lines.append(f"  acceptance: {json.dumps(acc, ensure_ascii=False, sort_keys=True) if acc else '-'}")
        lines.append(f"  trace_digest={it.get('trace_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = _call("ai-ledger-verify", {"root": str(root)})
    lines = [
        f"AI 运行史料账本复核 ok={res.get('ok')} · count={res.get('count')} · ledger_digest={res.get('ledger_digest')} · recomputed_ledger_digest={res.get('recomputed_ledger_digest')}",
        f"  head_digest={res.get('head_digest')} · recomputed_head_digest={res.get('recomputed_head_digest')} · verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_export(args) -> Outcome:
    root = _root(args)
    filters = _filters(args)
    req: dict[str, Any] = {
        "root": str(root), "out": args.out, "format": args.format,
        "confirm": bool(args.confirm), "reason": args.reason, "by": args.by,
    }
    req.update(filters)
    if args.at:
        req["at"] = args.at
    res = _call("ai-ledger-export", req)
    lines = [
        f"已导出 AI 运行史料 {res.get('count')} 条（format={res.get('format')}）：{res.get('file')}",
        f"  sha256(file)={res.get('file_sha256')} · export_digest={res.get('export_digest')} · manifest={res.get('manifest_file')} · manifest_digest={res.get('manifest_digest')}",
        f"  ledger_digest={res.get('ledger_digest')} · head_digest={res.get('head_digest')} · filters={json.dumps(res.get('filters') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  record_digests={json.dumps(res.get('record_digests') or [], ensure_ascii=False)} · by={res.get('by')} at={res.get('at')} reason={res.get('reason')}",
    ]
    return Outcome(result=res, human="\n".join(lines))
