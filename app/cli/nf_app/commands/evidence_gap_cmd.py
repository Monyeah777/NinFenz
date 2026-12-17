"""V6-55 证据缺口提示 CLI：nf evidence-gap audit/show/list/link。

- audit（只读、零写）：对 candidate（--candidate-id）/ 已存 submission（--submission-id）/ 内联输出（--output-file/--text-file/--text）
  的 output.text 逐句/数字审计 → nf-evidence-gap-report/1：assertions[state supported|needs_evidence|invalid_evidence]、
  gaps[reason no_source|claim_missing|evidence_mismatch, path/offset/line/span, fix/fix_target]、summary、report_digest。
  无引用→needs_evidence（不当作事实）；引用未知/claim未核验→invalid_evidence(claim_missing)；ledger/evidence 被改→invalid_evidence(evidence_mismatch)；
  仅 source→claim→evidence 全链 valid（既有 nf-claim-ledger/1 claim-ledgers/ + claim-evidence/<sha256>.json）→supported。
- show（只读）：按 report_id 取回 evidence-gap-reports/<id>.json 并复核 schema/report_digest/id；被改→NF-EG-040。
- list（只读）：列已存报告与链接（可按 --candidate-id/--subject-id/--subject-kind/--status 过滤）；坏记录进 invalid 不静默跳过。
- link（写 op：fs_write + capability edit + consent，需 --confirm --reason）：把 gap 显式绑定到真实 verified claim；
  伪造/未知/未核验/缺 evidence → NF-EG-030/031/032 零写；绑定后重检 report（status/gap_count 可追）；同 gap 同 claim 幂等 already=true。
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
        raise AppError("NF-EG-001", message=f"{what} 文件读不到：{path}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-EG-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _read_text(path: str) -> str:
    try:
        return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-EG-001", message=f"文本文件读不到：{path}（{exc}）", fix="给存在的 UTF-8 文本文件路径，或 - 表示 stdin") from exc


def _subject_args(args, req: dict) -> None:
    """把 candidate/submission/内联 output/text 的选择装进 core 请求（四选一）。"""
    if getattr(args, "candidate_id", None):
        req["candidate_id"] = args.candidate_id
    elif getattr(args, "submission_id", None):
        req["submission_id"] = args.submission_id
    elif getattr(args, "output_file", None):
        req["output"] = _read_json(args.output_file, "output-file")
    elif getattr(args, "text_file", None):
        req["text"] = _read_text(args.text_file)
    elif getattr(args, "text", None) is not None:
        req["text"] = args.text
    if getattr(args, "subject_id", None):
        req["subject_id"] = args.subject_id


def _report_lines(rep: dict, title: str) -> list[str]:
    lines: list[str] = [title]
    sub = rep.get("subject") or {}
    lines.append(f"  report_id={rep.get('id')} status={rep.get('status')} ok={rep.get('ok')} report_digest={rep.get('report_digest')}")
    lines.append(f"  subject={sub.get('kind')}:{sub.get('id')} digest={sub.get('digest')} path={sub.get('path')} text_path={sub.get('text_path')} target={sub.get('target_path')}")
    sm = rep.get("summary") or {}
    lines.append(f"  total={sm.get('total')} supported={sm.get('supported')} needs_evidence={sm.get('needs_evidence')} invalid_evidence={sm.get('invalid_evidence')} gaps={sm.get('gaps')}")
    for a in rep.get("assertions") or []:
        sp = a.get("span") or {}
        lines.append(f"  [{a.get('state')}] {a.get('id')} {a.get('kind')} line={a.get('line')} span={sp.get('start')}..{sp.get('end')} cites={a.get('citations')} — {a.get('text')}")
        for r in a.get("claim_refs") or []:
            if r.get("valid"):
                lines.append(f"      ✓ {r.get('claim_id')} @ {r.get('ledger_path')} evidence={r.get('evidence_sha256')} source={r.get('source')} via={r.get('via')}")
            else:
                lines.append(f"      ✗ {r.get('raw')} invalid ({r.get('reason')}): {r.get('error')}")
    for g in rep.get("gaps") or []:
        t = g.get("fix_target") or {}
        lines.append(f"  [GAP] {g.get('id')} {g.get('reason')} line={g.get('line')} offset={g.get('offset')}..{g.get('end_offset')} path={g.get('path')} — {g.get('text')}")
        lines.append(f"      fix: {g.get('fix')}")
        lines.append(f"      jump: line={t.get('line')} span={t.get('span')} target={t.get('target_path')} record={t.get('record_path')} claim_ledgers={t.get('claim_ledgers_dir')} evidence_dir={t.get('evidence_dir')}")
        lines.append(f"      cmd: {t.get('link_cmd')}")
        lines.append(f"      recheck: {t.get('recheck_cmd')}")
    if rep.get("fix"):
        lines.append(f"  fix: {rep.get('fix')}")
    return lines


def cmd_audit(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    _subject_args(args, req)
    res = _call("evidence-gap-audit", req)
    human = "\n".join(_report_lines(res, f"证据缺口审计：{res.get('status')}（{res.get('summary', {}).get('gaps')} 处缺口）"))
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("evidence-gap-show", {"root": str(root), "report_id": args.report_id})
    return Outcome(result=res, human="\n".join(_report_lines(res, f"已存证据缺口报告（复核通过）：{res.get('id')}")))


def cmd_list(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    for attr, key in (("candidate_id", "candidate_id"), ("subject_id", "subject_id"), ("subject_kind", "subject_kind"), ("status", "status")):
        v = getattr(args, attr, None)
        if v:
            req[key] = v
    res = _call("evidence-gap-list", req)
    lines = [f"证据缺口报告/链接 {res.get('count')} 条（invalid {len(res.get('invalid') or [])}）· list_digest={res.get('list_digest')}"]
    for r in res.get("reports") or []:
        s = r.get("subject") or {}
        lines.append(f"  [REPORT] {r.get('report_id')} {r.get('status')} gaps={r.get('gap_count')} subject={s.get('kind')}:{s.get('id')} digest={r.get('report_digest')} path={r.get('path')}")
    for l in res.get("links") or []:
        s = l.get("subject") or {}
        lines.append(f"  [LINK] {l.get('link_id')} links={l.get('link_count')} subject={s.get('kind')}:{s.get('id')} digest={l.get('link_digest')} path={l.get('path')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_link(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "gap_id": args.gap_id, "claim_id": args.claim_id,
                           "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    _subject_args(args, req)
    if args.ledger_id:
        req["ledger_id"] = args.ledger_id
    if args.at:
        req["at"] = args.at
    res = _call("evidence-gap-link", req)
    lines = [
        f"已补源 link={res.get('link_id')} → {res.get('link_path')}（already={res.get('already')} changed={res.get('changed')}）",
        f"  gap={res.get('gap_id')} assertion={res.get('assertion_id')} claim={res.get('claim_ref', {}).get('claim_id')} ledger={res.get('claim_ref', {}).get('ledger_id')} evidence={res.get('claim_ref', {}).get('evidence_sha256')}",
        f"  重检 status={res.get('status')} gap_count={res.get('gap_count')} report_id={res.get('report_id')} report_digest={res.get('report_digest')} receipt_digest={res.get('receipt_digest')}",
    ]
    rep = res.get("report") or {}
    for g in rep.get("gaps") or []:
        lines.append(f"  [STILL GAP] {g.get('id')} {g.get('reason')} line={g.get('line')} — {g.get('text')} · fix: {g.get('fix')}")
    if res.get("status") == "all_supported":
        lines.append(f"  全部 supported → 可 nf candidate accept --root {root} --candidate-id <cd_…> --confirm --reason R")
    return Outcome(result=res, human="\n".join(lines))
