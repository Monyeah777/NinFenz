"""V6-56 人工确认点（恒真）CLI：nf human-confirm confirm/batch/show/list/verify/gate/gate-apply。

- confirm（写 op：fs_write + capability edit + consent；需 --confirm --reason + 具名人类 principal）：
  对单个 subject{kind,id,digest,path?} 写 nf-human-confirmation/1 到 <root>/human-confirmations/<hc_…>.json；
  principal{id,kind:"human",name,role?} 必须具名人类（machine/model/ai/bot/... 拒 NF-HC-002）；空 reason/无 digest 拒；
  同内容幂等 already=true；确认只增不改不覆盖、不删除。
- batch（写 op：同上，需 --confirm --reason；subjects 文件 + 显式 --subject-digest 列表或 --subject-digests-file）：
  必须显式列全每个 subject digest，与 subjects 一一对应；缺项/多项/重复/仅计数/一键全选 → NF-HC-020/021 零写；
  每项各自写一条 method=batch、batch_id 的确认记录（每项绑定同一具名人类）；写批次记录；同输入幂等。
- show（只读）：取回并复核单条确认记录（被改 → NF-HC-040）；verify（只读）：复核报告 ok/issues；
- list（只读）：列确认/批次，坏记录进 invalid 不静默跳过；可按 subject/principal/batch/method 过滤；
- gate（只读）：恒真门检查 export|deliver|mark-reviewed：AI-origin（显式 ai_origin、已知 AI kind、未知来源 fail-closed）
  必须匹配 subject kind+id+digest 的具名人类确认；否则 decision=blocked + missing；显式 ai_origin=false 的非 AI 免确认并给理由；
  accepted=true 旧接受不能绕过；确认记录被改 → blocked；
- gate-apply（写 op：fs_write + capability edit + consent；需 --confirm --reason）：gate=allow 才写
  <root>/human-gate-actions/hga_<…>.json 回执；blocked → NF-HC-030 零写。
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


def _read_json(path: str, what: str) -> Any:
    try:
        raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-HC-001", message=f"{what} 文件读不到：{path}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-HC-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _principal(args) -> dict:
    raw = getattr(args, "principal_json", None)
    if raw:
        return _read_json(raw, "principal-json")
    p: dict[str, Any] = {"id": getattr(args, "principal_id", None) or "", "kind": "human", "name": getattr(args, "principal_name", None) or ""}
    if getattr(args, "principal_role", None):
        p["role"] = args.principal_role
    return p


def _subject_from_args(args) -> dict | None:
    if not any(getattr(args, n, None) for n in ("subject_kind", "subject_id", "subject_digest", "subject_path")):
        return None
    s: dict[str, Any] = {"kind": getattr(args, "subject_kind", None) or "", "id": getattr(args, "subject_id", None) or ""}
    if getattr(args, "subject_digest", None):
        s["digest"] = args.subject_digest
    if getattr(args, "subject_path", None):
        s["path"] = args.subject_path
    if getattr(args, "ai_origin", False):
        s["ai_origin"] = True
    elif getattr(args, "non_ai", False):
        s["ai_origin"] = False
    return s


def _subjects_for_gate(args) -> list[dict]:
    out: list[dict] = []
    if getattr(args, "subject_json", None):
        v = _read_json(args.subject_json, "subject-json")
        out.extend(v if isinstance(v, list) else [v])
    if getattr(args, "subjects_file", None):
        v = _read_json(args.subjects_file, "subjects-file")
        if not isinstance(v, list):
            raise AppError("NF-HC-001", message="subjects-file 必须是 JSON 数组", fix="给 [{kind,id,digest,path?,ai_origin?}, ...]")
        out.extend(v)
    s = _subject_from_args(args)
    if s is not None:
        out.append(s)
    return out


def _subject_line(s: dict) -> str:
    return f"{s.get('kind')}:{s.get('id')} digest={s.get('digest')}" + (f" path={s.get('path')}" if s.get("path") else "")


def _op_lines(res: dict) -> list[str]:
    lines = [f"人工确认 {res.get('action')} 完成：count={res.get('count')} already={res.get('already')} changed={res.get('changed')}"]
    p = res.get("principal") or {}
    lines.append(f"  principal={p.get('id')} ({p.get('name')} / {p.get('role') or '-'}) kind={p.get('kind')} at={res.get('at')} reason={res.get('reason')}")
    for sid, spath in zip(res.get("confirmation_ids") or [], res.get("confirmation_paths") or []):
        lines.append(f"  confirmation {sid} → {spath}")
    for s in res.get("subjects") or []:
        lines.append(f"  subject {_subject_line(s)}")
    if res.get("batch_id"):
        lines.append(f"  batch_id={res.get('batch_id')} batch_path={res.get('batch_path')} batch_digest={res.get('batch_digest')}")
    lines.append(f"  receipt_digest={res.get('receipt_digest')}")
    return lines


def cmd_confirm(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "subject": _subject_from_args(args) or {}, "principal": _principal(args),
                           "reason": args.reason, "confirm": bool(args.confirm)}
    if args.at:
        req["at"] = args.at
    res = _call("human-confirm", req)
    return Outcome(result=res, human="\n".join(_op_lines(res)))


def cmd_batch(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "principal": _principal(args), "reason": args.reason, "confirm": bool(args.confirm)}
    if args.subjects_file:
        subjects = _read_json(args.subjects_file, "subjects-file")
    elif args.subjects_json:
        try:
            subjects = json.loads(args.subjects_json)
        except json.JSONDecodeError as exc:
            raise AppError("NF-HC-001", message=f"subjects-json 不是合法 JSON：{exc}", fix="给 JSON 数组") from exc
    else:
        subjects = None
    if subjects is not None:
        req["subjects"] = subjects
    digests: list[str] = list(args.subject_digest or [])
    if args.subject_digests_file:
        v = _read_json(args.subject_digests_file, "subject-digests-file")
        if not isinstance(v, list):
            raise AppError("NF-HC-020", message="subject-digests-file 必须是 JSON 数组", fix="逐项列全每个 subject 的 sha256 digest")
        digests.extend(str(x) for x in v)
    if args.subject_digests_json:
        try:
            v = json.loads(args.subject_digests_json)
        except json.JSONDecodeError as exc:
            raise AppError("NF-HC-020", message=f"subject-digests-json 不是合法 JSON：{exc}", fix="给 JSON 数组") from exc
        if isinstance(v, list):
            digests.extend(str(x) for x in v)
    if digests:
        req["subject_digests"] = digests
    if args.at:
        req["at"] = args.at
    res = _call("human-confirm-batch", req)
    return Outcome(result=res, human="\n".join(_op_lines(res)))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("human-confirm-show", {"root": str(root), "confirmation_id": args.confirmation_id})
    p = res.get("principal") or {}
    lines = [f"人工确认 {res.get('id')}（复核通过）",
             f"  subject {_subject_line(res.get('subject') or {})}",
             f"  principal id={p.get('id')} name={p.get('name')} role={p.get('role') or '-'} kind={p.get('kind')}",
             f"  at={res.get('at')} confirmed_by={res.get('confirmed_by')} method={res.get('method')} batch_id={res.get('batch_id')}",
             f"  reason={res.get('reason')}",
             f"  confirmation_digest={res.get('confirmation_digest')}"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = _call("human-confirm-verify", {"root": str(root), "confirmation_id": args.confirmation_id})
    lines = [f"人工确认复核 {res.get('confirmation_id')}：ok={res.get('ok')} ({len(res.get('issues') or [])} issues)",
             f"  digest={res.get('confirmation_digest')} recomputed={res.get('recomputed_digest')}",
             f"  principal={(res.get('principal') or {}).get('id')} at={res.get('at')} reason={res.get('reason')}",
             f"  verify_digest={res.get('verify_digest')}"]
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} {i.get('message')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    for attr in ("subject_id", "subject_kind", "subject_digest", "principal_id", "batch_id", "method"):
        v = getattr(args, attr, None)
        if v:
            req[attr] = v
    res = _call("human-confirm-list", req)
    lines = [f"人工确认记录 {res.get('count')} 条 · 批次 {len(res.get('batches') or [])} · invalid {res.get('invalid_count')} · ok={res.get('ok')} · list_digest={res.get('list_digest')}"]
    for c in res.get("confirmations") or []:
        p = c.get("principal") or {}
        lines.append(f"  [CONFIRM] {c.get('id')} {_subject_line(c.get('subject') or {})} by {p.get('name')} <{p.get('id')}> role={p.get('role') or '-'} at={c.get('at')} method={c.get('method')} reason={c.get('reason')}")
    for b in res.get("batches") or []:
        print_p = b.get("principal") or {}
        lines.append(f"  [BATCH] {b.get('batch_id')} by {print_p.get('name')} <{print_p.get('id')}> items={len(b.get('subject_digests') or [])} at={b.get('at')} path={b.get('path')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')}")
    return Outcome(result=res, human="\n".join(lines))


def _gate_lines(res: dict) -> list[str]:
    sm = res.get("summary") or {}
    lines = [f"人工确认门（{res.get('action')}）：decision={res.get('decision')} allowed={res.get('allowed')} blocked={res.get('blocked')} "
             f"total={sm.get('total')} ai_origin={sm.get('ai_origin')} confirmed={sm.get('confirmed')} missing={sm.get('missing')} non_ai={sm.get('non_ai')} invalid={sm.get('invalid')}",
             f"  gate_digest={res.get('gate_digest')} reasons={res.get('reasons')}"]
    for s in res.get("subjects") or []:
        sub = s.get("subject") or {}
        lines.append(f"  [{s.get('state')}] {_subject_line(sub)} ai_origin={s.get('ai_origin')} ({s.get('origin_reason')}) required={s.get('required')} reason={s.get('reason')}")
        for c in s.get("confirmations") or []:
            p = c.get("principal") or {}
            lines.append(f"      ✓ {c.get('confirmation_id')} by {p.get('name')} <{p.get('id')}> role={p.get('role') or '-'} at={c.get('at')} method={c.get('method')} reason={c.get('reason')}")
        lg = s.get("legacy")
        if lg:
            lines.append(f"      ✓ legacy {lg.get('confirmation_id')} by {lg.get('principal', {}).get('name')} at={lg.get('at')} reason={lg.get('reason')}")
        if s.get("state") in ("missing", "invalid_confirmation"):
            lines.append(f"      ✗ blocked：需具名人类显式 nf human-confirm --subject-kind {sub.get('kind')} --subject-id {sub.get('id')} --subject-digest {sub.get('digest')} --principal-id <人> --principal-name <名> --reason <原因> --confirm")
    for i in res.get("invalid_records") or []:
        lines.append(f"  [TAMPERED] {i.get('path')} {i.get('code')}: {i.get('message')}")
    return lines


def cmd_gate(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "action": args.action}
    subs = _subjects_for_gate(args)
    if subs:
        req["subjects"] = subs
    res = _call("human-gate", req)
    return Outcome(result=res, human="\n".join(_gate_lines(res)))


def cmd_gate_apply(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "action": args.action, "confirm": bool(args.confirm), "reason": args.reason}
    subs = _subjects_for_gate(args)
    if subs:
        req["subjects"] = subs
    if args.by:
        req["by"] = args.by
    if args.at:
        req["at"] = args.at
    res = _call("human-gate-apply", req)
    rec = res.get("credentials") if isinstance(res.get("credentials"), list) else res.get("confirmations")
    lines = [f"人工确认门放行 {res.get('action')}：id={res.get('id')} already={res.get('already')} at={res.get('at')} by={res.get('by')}",
             f"  reason={res.get('reason')} gate_digest={res.get('gate_digest')} action_digest={res.get('action_digest')}"]
    for s in res.get("subjects") or []:
        lines.append(f"  [ALLOW] {_subject_line(s)}")
    for c in res.get("confirmations") or []:
        if c.get("non_ai"):
            lines.append(f"  [NON-AI] {_subject_line(c.get('subject') or {})}：显式非 AI，免人工确认（记录理由）")
        elif c.get("confirmation_id"):
            lines.append(f"  [HUMAN] {c.get('confirmation_id')} for {_subject_line(c.get('subject') or {})}")
        elif c.get("legacy"):
            lines.append(f"  [HUMAN-LEGACY] {(c.get('legacy') or {}).get('confirmation_id')} for {_subject_line(c.get('subject') or {})}")
    return Outcome(result=res, human="\n".join(lines))
