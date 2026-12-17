"""V6-46 候选区与真源隔离 CLI：nf candidate submit / list / show / diff / verify / accept / reject / revise / discard。

- 只读（不写 root）：list / show / diff / verify。
- 写（core fs_write + capability edit + consent；缺 confirm / 空 reason → exit 3 零写）：
  submit 只写 <root>/candidates/batches/<batch_id>.json（target 原字节不变）；
  accept 需 --confirm --reason，且 target baseline 仍匹配 + 输出校验通过，才写接受记录并把 output.text 应用到 target；
  reject / revise（带 output 则 revision+1 归档历史）/ discard（整批 pending/needs_revision 一次丢弃，accepted 保留）。
- 候选保留 origin：--actor / --model-provider / --model-name / --model-id / --model-note /
  --context-digest（或 --context-file/--context-json 自动算 sha256(canonical(context))）/ --input-ref 'kind:id:digest[:note]'。
"""

from __future__ import annotations

import hashlib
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


def _read_json_arg(path: str, what: str) -> Any:
    try:
        raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-CAND-001", message=f"{what} 文件读不到：{path}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CAND-001", message=f"{what} 不是合法 JSON：{exc}", fix="给合法 JSON 文件（输出对象 {\"text\": \"...\"} 或 origin JSON）", path=path) from exc


def _canon_digest(value: Any) -> str:
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AppError("NF-CAND-001", message=f"context 不能 canonical 序列化：{exc}", fix="context 用 JSON 值（无 NaN/Infinity）") from exc
    return hashlib.sha256(raw).hexdigest()


def _context(args) -> Any:
    cj = getattr(args, "context_json", None)
    cf = getattr(args, "context_file", None)
    if cj and cf:
        raise AppError("NF-CAND-001", message="--context-json 与 --context-file 只能给一个", fix="二选一；也可以只给 --context-digest")
    if cj is not None:
        try:
            return json.loads(cj)
        except json.JSONDecodeError as exc:
            raise AppError("NF-CAND-001", message=f"--context-json 不是合法 JSON：{exc}", fix="给合法 JSON（如 '{\"goal\":\"polish\"}'）") from exc
    if cf:
        return _read_json_arg(cf, "context 快照")
    return None


def _input_refs(args) -> list[dict]:
    refs: list[dict] = []
    for raw in getattr(args, "input_ref", None) or []:
        parts = str(raw).split(":", 3)
        if len(parts) < 3 or not parts[0].strip() or not parts[1].strip():
            raise AppError("NF-CAND-001", message=f"--input-ref 格式错：{raw!r}", fix="格式：kind:id:digest（64hex）[:note]，如 source:src_cost:<digest>")
        kind, rid, digest = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise AppError("NF-CAND-001", message=f"--input-ref digest 必须是 64 位小写 hex：{raw!r}", fix="digest 用 sha256 小写 hex（64 位）")
        ref: dict[str, Any] = {"kind": kind, "id": rid, "digest": digest}
        if len(parts) == 4 and parts[3].strip():
            ref["note"] = parts[3].strip()
        refs.append(ref)
    return refs


def _model(args) -> dict | None:
    m: dict[str, str] = {}
    for flag, key in (("model_provider", "provider"), ("model_name", "name"), ("model_id", "id"), ("model_note", "note")):
        v = getattr(args, flag, None)
        if isinstance(v, str) and v.strip():
            m[key] = v.strip()
    return m or None


def _origin(args) -> dict:
    ctx = _context(args)
    cd = (getattr(args, "context_digest", None) or "").strip()
    if not cd and ctx is not None:
        cd = _canon_digest(ctx)
    if not cd:
        raise AppError("NF-CAND-001", message="candidate submit 需要上下文摘要：--context-digest <64hex>，或 --context-file/--context-json（自动算 sha256(canonical(context))）", fix="候选保留模型上下文：给 --context-digest 或 --context-file context.json", path="$.origin.context_digest")
    origin: dict[str, Any] = {"actor": (args.actor or "").strip(), "context_digest": cd}
    model = _model(args)
    if model is not None:
        origin["model"] = model
    if ctx is not None:
        origin["context"] = ctx
    refs = _input_refs(args)
    if refs:
        origin["input_refs"] = refs
    return origin


def _issues_lines(issues: Any) -> list[str]:
    lines: list[str] = []
    for i in issues or []:
        if not isinstance(i, dict):
            continue
        rid = f" rule={i.get('rule_id')}" if i.get("rule_id") else ""
        lines.append(f"  [{i.get('severity', 'error')}] {i.get('code')} @ {i.get('path')}{rid}: {i.get('message')}")
        if i.get("fix"):
            lines.append(f"      fix: {i.get('fix')}")
    return lines


def _diff_lines(diff: Any, limit: int = 80) -> list[str]:
    if not isinstance(diff, dict):
        return ["  diff: (无有效 output.text —— 不能生成对照)"]
    stats = diff.get("stats") or {}
    lines = [f"  diff: algorithm={diff.get('algorithm')} exact={diff.get('exact')} changed={diff.get('changed')} +{stats.get('added')} -{stats.get('removed')} ={stats.get('equal')}"]
    n = 0
    for h in diff.get("hunks") or []:
        lines.append(f"  @@ -{h.get('a_start')},{h.get('a_count')} +{h.get('b_start')},{h.get('b_count')} @@")
        for ln in h.get("lines") or []:
            n += 1
            if n > limit:
                lines.append("  …（仅显示前 %d 行，完整见 --json / show）" % limit)
                return lines
            lines.append(f"  {ln.get('op')}{ln.get('text')}")
    return lines


def cmd_submit(args) -> Outcome:
    root = _root(args)
    outputs = [_read_json_arg(p, "候选输出") for p in args.outputs]
    req: dict[str, Any] = {"root": str(root), "target": args.target, "outputs": outputs, "origin": _origin(args), "by": args.by}
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    if getattr(args, "labels", None):
        req["labels"] = args.labels
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "evidence_gap", False):
        req["evidence_gap"] = True
    res = _call("candidate-submit", req)
    lines = [
        f"候选已写入候选区（target 未改动）：batch_id={res.get('batch_id')} batch_digest={res.get('batch_digest')} already={res.get('already')} changed={res.get('changed')}",
        f"  candidates={','.join(res.get('candidate_ids') or [])} labels={json.dumps([it.get('label') for it in (res.get('batch') or {}).get('items') or []], ensure_ascii=False)}",
        f"  target={(res.get('batch') or {}).get('target', {}).get('path')} baseline_digest={(res.get('batch') or {}).get('target', {}).get('baseline_digest')}",
        f"  origin: actor={(res.get('batch') or {}).get('origin', {}).get('actor')} model={json.dumps((res.get('batch') or {}).get('origin', {}).get('model'), ensure_ascii=False)} context_digest={(res.get('batch') or {}).get('origin', {}).get('context_digest')}",
    ]
    for it in (res.get("batch") or {}).get("items") or []:
        lines.append(f"  {it.get('candidate_id')} [{it.get('label')}] status={it.get('status')} output_digest={it.get('output_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("candidate-list", {"root": str(root)})
    lines = [f"候选 {res.get('count')} 个（批次 {len(res.get('batches') or [])}）· root={res.get('root')} · list_digest={res.get('list_digest')}"]
    for c in res.get("candidates") or []:
        lines.append(f"  {c.get('candidate_id')} [{c.get('status')}] rev={c.get('revision')} batch={c.get('batch_id')} target={c.get('target_path')} model={c.get('provider')}/{c.get('model_name')} label={c.get('label')}")
    for b in res.get("batches") or []:
        lines.append(f"  batch {b.get('batch_id')} status={b.get('status')} counts={json.dumps(b.get('counts'), ensure_ascii=False)} digest={str(b.get('batch_digest'))[:16]}…")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    target = args.target.strip()
    req: dict[str, Any] = {"root": str(root)}
    if target.startswith("cb_"):
        req["batch_id"] = target
    else:
        req["candidate_id"] = target
    res = _call("candidate-show", req)
    lines = [f"候选视图 kind={res.get('kind')} valid={res.get('valid')} batch_id={res.get('batch_id')} batch_digest={res.get('batch_digest')}"]
    if res.get("kind") == "candidate":
        it = res.get("candidate") or {}
        lines.append(f"  {it.get('candidate_id')} status={it.get('status')} revision={it.get('revision')} target={res.get('target', {}).get('path') if isinstance(res.get('target'), dict) else None}")
        lines.append(f"  output_digest={it.get('output_digest')} after_digest={it.get('after_digest')} acceptance_id={it.get('acceptance_id')} applied_digest={it.get('applied_digest')}")
        lines.append(f"  current_target_digest={res.get('current_target_digest')} stale={res.get('current_target_digest') != (res.get('target') or {}).get('baseline_digest')}")
        lines.extend(_diff_lines(res.get("diff")))
        val = it.get("validation") or {}
        lines.append(f"  validation: valid={val.get('valid')} task_checked={val.get('task_checked')} issues={len(val.get('issues') or [])}")
        lines.extend(_issues_lines(val.get("issues")))
        hist = res.get("history") or []
        lines.append(f"  history: {len(hist)} 个旧 revision" + ("".join(f" [#{h.get('revision')} {h.get('status')} {str(h.get('output_digest'))[:12]}…]" for h in hist)))
        if res.get("acceptance"):
            lines.append(f"  acceptance: {res.get('acceptance', {}).get('acceptance_id')} valid={res.get('acceptance_valid')} digest={res.get('acceptance', {}).get('acceptance_digest')}")
    else:
        for it in (res.get("batch") or {}).get("items") or []:
            lines.append(f"  {it.get('candidate_id')} [{it.get('label')}] status={it.get('status')} rev={it.get('revision')} output_digest={it.get('output_digest')}")
    lines.extend(_issues_lines(res.get("issues")))
    lines.append(f"show_digest={res.get('show_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_diff(args) -> Outcome:
    root = _root(args)
    res = _call("candidate-diff", {"root": str(root), "candidate_id": args.candidate_id})
    lines = [
        f"候选 {res.get('candidate_id')} 对目标 {res.get('target_path')} 的对照：status={res.get('status')} revision={res.get('revision')} stale={res.get('stale')} changed={res.get('changed')}",
        f"  baseline_digest={res.get('baseline_digest')} after_digest={res.get('after_digest')} current_target_digest={res.get('current_target_digest')}",
        "  --- before（target baseline 快照）",
    ]
    for ln in str(res.get("before") or "").splitlines():
        lines.append("  | " + ln)
    lines.append("  --- after（候选 output.text）")
    for ln in str(res.get("after") if res.get("after") is not None else "(无有效 text)").splitlines():
        lines.append("  | " + ln)
    lines.extend(_diff_lines(res.get("diff")))
    lines.append(f"diff_digest={res.get('diff_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    target = (getattr(args, "target", None) or "").strip()
    if target.startswith("cb_"):
        req["batch_id"] = target
    elif target:
        req["candidate_id"] = target
    res = _call("candidate-verify", req)
    lines = [f"候选核验：ok={res.get('ok')} checked={res.get('checked')} verify_digest={res.get('verify_digest')}"]
    for b in res.get("batches") or []:
        lines.append(f"  batch {b.get('batch_id')} valid={b.get('valid')} digest_match={b.get('batch_digest_match')} path={b.get('path')}")
        for it in b.get("items") or []:
            lines.append(f"    {it.get('candidate_id')} [{it.get('status')}] valid={it.get('valid')} digest_match={it.get('item_digest_match')} target==baseline:{it.get('target_matches_baseline')} target==applied:{it.get('target_matches_applied')} acceptance_ok={it.get('acceptance_ok')}")
        lines.extend(_issues_lines(b.get("issues")))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_accept(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "candidate_id": args.candidate_id,
        "confirm": bool(getattr(args, "confirm", False)), "reason": getattr(args, "reason", None) or "",
        "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "batch_id", None):
        req["batch_id"] = args.batch_id
    env = core.call("candidate-accept", req)
    res = env.get("result") if isinstance(env, dict) else None
    if not (isinstance(env, dict) and env.get("ok") is True):
        if isinstance(res, dict) and res.get("status") == "needs_evidence":
            rep = res.get("gap_report") or {}
            lines = [
                f"证据缺口未补：accept 被阻断为 needs_evidence（未入稿、target 不变）：candidate_id={res.get('candidate_id')} changed={res.get('changed')} applied={res.get('applied')}",
                f"  gap_report: report_id={rep.get('id')} status={rep.get('status')} ok={rep.get('ok')} report_digest={rep.get('report_digest')} summary={json.dumps(rep.get('summary') or {}, ensure_ascii=False)}",
            ]
            for g in rep.get("gaps") or []:
                t = g.get("fix_target") or {}
                lines.append(f"  [GAP] {g.get('id')} {g.get('reason')} line={g.get('line')} span={t.get('span')} — {g.get('text')}")
                lines.append(f"      fix: {g.get('fix')}")
                lines.append(f"      cmd: {t.get('link_cmd')}")
            lines.append(f"  fix: {res.get('fix')}")
            raise AppError("NF-EG-010", message=f"证据缺口未补：accept 被阻断为 needs_evidence（{len(rep.get('gaps') or [])} 处缺口）；target 未改、未入稿", fix=res.get("fix") or "按 gap_report.gaps[].fix 补真实 claim 后重试", exit=1, result=res)
        err = envelope_from_core(env)
        if err is not None:
            raise err
    lines = [
        f"候选已接受并应用到目标：candidate_id={res.get('candidate_id')} status={res.get('status')} applied={res.get('applied')} already={res.get('already')} changed={res.get('changed')}",
        f"  acceptance_id={res.get('acceptance_id')} acceptance_digest={res.get('acceptance_digest')} acceptance_path={res.get('acceptance_path')}",
        f"  target={(res.get('target') or {}).get('path')} baseline_digest={(res.get('target') or {}).get('baseline_digest')} applied_digest={res.get('applied_digest')}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} batch_digest={res.get('batch_digest')}",
    ]
    lines.extend(_diff_lines(res.get("diff")))
    lines.append(f"receipt_digest={res.get('receipt_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def _decision_req(args, action: str) -> dict:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "reason": getattr(args, "reason", None) or "", "by": getattr(args, "by", None) or "user",
    }
    if action == "discard":
        req["batch_id"] = args.batch_id
    else:
        req["candidate_id"] = args.candidate_id
        if getattr(args, "batch_id", None):
            req["batch_id"] = args.batch_id
    if getattr(args, "at", None):
        req["at"] = args.at
    return req


def cmd_reject(args) -> Outcome:
    res = _call("candidate-reject", _decision_req(args, "reject"))
    lines = [
        f"候选已拒绝（不进源）：candidate_id={res.get('candidate_id')} status={res.get('status')} already={res.get('already')} changed={res.get('changed')}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} receipt_digest={res.get('receipt_digest')}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_revise(args) -> Outcome:
    root = _root(args)
    req = _decision_req(args, "revise")
    if getattr(args, "output_file", None):
        req["output"] = _read_json_arg(args.output_file, "修订后的候选输出")
    res = _call("candidate-revise", req)
    lines = [
        f"候选再改：candidate_id={res.get('candidate_id')} status={res.get('status')} revision={res.get('revision')} history={res.get('history_count')} already={res.get('already')} changed={res.get('changed')}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} output_digest={(res.get('candidate') or {}).get('output_digest')}",
    ]
    lines.extend(_diff_lines(res.get("diff")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_discard(args) -> Outcome:
    res = _call("candidate-discard", _decision_req(args, "discard"))
    lines = [
        f"整批丢弃：batch_id={res.get('batch_id')} already={res.get('already')} changed={res.get('changed')}",
        f"  discarded={','.join(res.get('discarded_ids') or []) or '(无)'}",
        f"  kept={','.join(res.get('kept_ids') or []) or '(无)'} accepted_kept={','.join(res.get('accepted_ids') or []) or '(无)'}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} batch_digest={res.get('batch_digest')}",
    ]
    return Outcome(result=res, human="\n".join(lines))
