"""V6-48 上下文装配单 CLI：nf context assemble / show / list / verify。

- assemble（写 op，fs_write + capability edit + consent）：按 V6-45 槽位任务（task_id 或 task 内联）+ 显式 refs
  收集 document/block/constraint/evidence，按固定 token_estimate（nf-char-ceil-div4 v1）+ 显式 token_budget
  裁剪，生成 nf-context-manifest/1 并保存 <root>/context-manifests/<call_id>.json（同 call_id 同摘要幂等，
  不同内容 NF-CTX-005 冲突零写）。
- show（只读）：按 call_id 取回清单（即「AI 当时看到什么」：items/decisions/context_text/digest）；被改→NF-CTX-040。
- list（只读）：扫 <root>/context-manifests/*.json 列摘要；坏/被改的清单进 invalid，不静默跳过。
- verify（只读）：复核 schema、context_digest/id 复算、tokens_used==estimate(context_text)<=token_budget、
  items/decisions 对齐与 tokens/before/after 一致。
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


def _read_json_arg(raw: str | None, file: str | None, what: str) -> Any:
    if raw and file:
        raise AppError("NF-CTX-001", message=f"--{what} 与 --{what}-file 只能给一个", fix="二选一；也可 --" + what + "-file - 读 stdin")
    if file:
        try:
            raw = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-CTX-001", message=f"{what} 文件读不到：{file}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CTX-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _state(it: dict) -> str:
    if it.get("truncated"):
        return "truncated"
    return "included" if it.get("included") else "dropped"


def _manifest_lines(m: dict, title: str | None = None) -> list[str]:
    lines: list[str] = []
    if title:
        lines.append(title)
    lines.append(f"上下文装配单 id={m.get('id')} call_id={m.get('call_id')} task_id={m.get('task_id')}")
    te = m.get("token_estimate") or {}
    lines.append(
        f"  context_digest={m.get('context_digest')} task_digest={m.get('task_digest')}")
    lines.append(
        f"  token_budget={m.get('token_budget')} tokens_used={m.get('tokens_used')} strategy={m.get('strategy')} "
        f"token_estimate={te.get('method')} v{te.get('version')} at={m.get('at')} by={m.get('by')}")
    items = m.get("items") or []
    inc = sum(1 for it in items if it.get("included"))
    lines.append(f"  items={len(items)} included={inc} truncated={sum(1 for it in items if it.get('truncated'))} dropped={len(items) - inc} skipped={len(m.get('skipped') or [])}")
    for it in items:
        lines.append(
            f"  #{it.get('order')} [{it.get('kind')}] {it.get('ref')} {_state(it)} tokens={it.get('tokens')}/{it.get('full_tokens')} "
            f"reason={it.get('reason')} source={it.get('source')} path={it.get('path')}")
        lines.append(f"      digest={it.get('digest')} text_digest={it.get('text_digest')}")
    for d in m.get("decisions") or []:
        lines.append(
            f"  decision {d.get('item_ref')}: {d.get('action')} {d.get('before_tokens')}->{d.get('after_tokens')} reason={d.get('reason')}")
    for s in m.get("skipped") or []:
        lines.append(
            f"  skipped {s.get('field')} kind={s.get('kind')} id={s.get('id')} reason={s.get('reason')} path={s.get('path')} (task 绑定引用未物化为文本；显式 refs 可补)")
    lines.append("--- context_text（AI 当时看到什么）---")
    lines.append(m.get("context_text") or "")
    return lines


def cmd_assemble(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "call_id": args.call_id, "token_budget": int(args.token_budget),
        "by": getattr(args, "by", None) or "local",
    }
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    task_obj = _read_json_arg(None, getattr(args, "task_file", None), "task-file")
    if task_obj is not None:
        req["task"] = task_obj
    refs = _read_json_arg(getattr(args, "refs", None), getattr(args, "refs_file", None), "refs")
    if refs is not None:
        req["refs"] = refs
    if getattr(args, "strategy", None):
        req["strategy"] = args.strategy
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("context-assemble", req)
    lines = _manifest_lines(res, f"已保存上下文清单：context-assemble call_id={res.get('call_id')}（<root>/context-manifests/{res.get('call_id')}.json）")
    lines.append(f"  查看到时上下文：nf context show {res.get('call_id')} --root {root}")
    lines.append(f"  核验：nf context verify --root {root} --call {res.get('call_id')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("context-show", {"root": str(root), "call_id": args.call_id})
    return Outcome(result=res, human="\n".join(_manifest_lines(res, f"AI 当时看到什么（call_id={res.get('call_id')}）")))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("context-list", {"root": str(root)})
    lines = [f"上下文清单 {res.get('count')} 份 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for m in res.get("manifests") or []:
        lines.append(
            f"  {m.get('call_id')} id={m.get('id')} task={m.get('task_id')} tokens={m.get('tokens_used')}/{m.get('token_budget')} "
            f"items={m.get('item_count')} included={m.get('included_count')} truncated={m.get('truncated_count')} dropped={m.get('dropped_count')} "
            f"digest={m.get('context_digest')} at={m.get('at')} by={m.get('by')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "call", None):
        req["call_id"] = args.call
    res = _call("context-verify", req)
    lines = [f"上下文清单核验 ok={res.get('ok')} checked={res.get('checked')} verify_digest={res.get('verify_digest')}"]
    for m in res.get("manifests") or []:
        lines.append(f"  {'OK' if m.get('ok') else 'BAD'} {m.get('path')} call_id={m.get('call_id')} context_digest={m.get('context_digest')}")
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('code')}] {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))
