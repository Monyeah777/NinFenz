"""V6-54 最小读集路由 CLI：nf reading-set build/show/verify/list/gate/cites/save/attach。

- build（只读、零写）：按 V6-45 槽位任务（--task-id 或 --task-file）的 file refs/挂接约束包 + 声明路由索引
  （<root>/reading-index.json 或 --index/--index-file/--index-path）与 needs（task_kind/capabilities/route_ids/
  include_optional/max_tokens）生成 nf-reading-set/1：items（required）+ optional，每项 id/kind/path/digest/why/
  required/role/source/tokens，带 token_estimate 与 reading_set_digest/id；同输入同策略同 digest。
- verify（只读）：复核 schema/digest/id/重复 id/required 标志/path/token 求和 -> nf-reading-set-verify/1；ok=false 仍 exit 0。
- gate（只读）：--task-id（要求已 attach 读集，缺→blocked）/--set-id/--set-file 三选一；required 项必须存在/可读/
  digest 匹配/路径安全且至少 1 项；缺/坏/stale/无读集/无效→allowed=false status=blocked+missing+issues+fix，CLI exit 1；
  全过→allowed=true exit 0。同一核心 op 供 MCP/Studio/machine 面复用。
- cites（只读）：校验 output.citations（或显式 citations）只可引用本次读集 items/optional 的 item id；unknown/not_included
  给 NF-RDS-045/046 issue；报告 cited/unused/by_item/counts；空引用合法。
- save/attach（写 op，fs_write+edit+consent，需 --confirm --reason）：save 存 <root>/reading-sets/<id>.json（不可变）；
  attach 写 <root>/reading-set-attachments/<task_id>.json（任务→读集指针；换读集需再次显式 confirm+reason）。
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
    if raw is not None and file is not None:
        raise AppError("NF-RDS-001", message=f"--{what} 与 --{what}-file 只能给一个", fix=f"二选一；也可 --{what}-file - 读 stdin")
    if file is not None:
        try:
            raw = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-RDS-001", message=f"{what} 文件读不到：{file}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-RDS-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _set_lines(s: dict, title: str | None = None) -> list[str]:
    lines: list[str] = []
    if title:
        lines.append(title)
    lines.append(f"读集 id={s.get('id')} task_id={s.get('task_id')} task_digest={s.get('task_digest')} slot={s.get('slot', {}).get('form_id')}/{s.get('slot', {}).get('unit_id')}")
    lines.append(f"  reading_set_digest={s.get('reading_set_digest')} at={s.get('at')} by={s.get('by')}")
    te = s.get("token_estimate") or {}
    lines.append(f"  token_estimate={te.get('method')} v{te.get('version')} required={te.get('required')} optional={te.get('optional')} total={te.get('total')}")
    needs = s.get("needs") or {}
    lines.append(f"  needs.task_kind={needs.get('task_kind')} capabilities={needs.get('capabilities')} route_ids={needs.get('route_ids')} include_optional={needs.get('include_optional')} max_tokens={needs.get('max_tokens')}")
    ri = s.get("route_index")
    lines.append(f"  route_index={ri.get('id') if isinstance(ri, dict) else None} digest={ri.get('digest') if isinstance(ri, dict) else None} matched_routes={s.get('matched_routes')}")
    for it in s.get("items") or []:
        lines.append(f"  [REQUIRED:{it.get('role')}] {it.get('id')} · {it.get('kind')} · {it.get('path')} · tokens={it.get('tokens')} · digest={it.get('digest')} · source={it.get('source')}")
        lines.append(f"      why: {it.get('why')}")
    for it in s.get("optional") or []:
        lines.append(f"  [optional:{it.get('role')}] {it.get('id')} · {it.get('kind')} · {it.get('path')} · tokens={it.get('tokens')} · digest={it.get('digest')} · source={it.get('source')}")
        lines.append(f"      why: {it.get('why')}")
    for sk in s.get("skipped") or []:
        lines.append(f"  skipped {sk.get('field') or ''} id={sk.get('id')} kind={sk.get('kind')} path={sk.get('path')} reason={sk.get('reason')} · {sk.get('message') or ''}")
    return lines


def cmd_build(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "by": getattr(args, "by", None) or "local"}
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    task_obj = _read_json_arg(None, getattr(args, "task_file", None), "task-file")
    if task_obj is not None:
        req["task"] = task_obj
    needs = _read_json_arg(getattr(args, "needs", None), getattr(args, "needs_file", None), "needs")
    if needs is not None:
        req["needs"] = needs
    idx = _read_json_arg(getattr(args, "index", None), getattr(args, "index_file", None), "index")
    if idx is not None:
        req["index"] = idx
    if getattr(args, "index_path", None):
        req["index_path"] = args.index_path
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("reading-set-build", req)
    lines = _set_lines(res, f"已生成最小读集（只读，不落盘）：{res.get('id')}")
    lines.append(f"  保存：nf reading-set save --root {root} --set-file <build 输出 JSON> --confirm --reason R")
    lines.append(f"  挂接：nf reading-set save ... 后 nf reading-set attach --root {root} --task-id {res.get('task_id')} --set-id {res.get('id')} --confirm --reason R")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("reading-set-show", {"root": str(root), "reading_set_id": args.set_id})
    return Outcome(result=res, human="\n".join(_set_lines(res, f"读集详情（已复核）：{res.get('id')}")))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    if getattr(args, "set_file", None):
        req["reading_set"] = _read_json_arg(None, args.set_file, "set-file")
    elif getattr(args, "set_id", None):
        req["root"] = str(root)
        req["reading_set_id"] = args.set_id
    else:
        raise AppError("NF-RDS-001", message="reading-set verify 需要 --set-id 或 --set-file", fix="给 --root D --set-id rd_… 复核已存读集，或 --set-file file.json 复核内联读集")
    res = _call("reading-set-verify", req)
    lines = [
        f"读集复核 ok={res.get('ok')} source={res.get('source')} id={res.get('reading_set_id')}",
        f"  reading_set_digest={res.get('reading_set_digest')} · recomputed_digest={res.get('recomputed_digest')} · verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("reading-set-list", {"root": str(root)})
    lines = [f"已存读集 {res.get('count')} 份 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for s in res.get("sets") or []:
        lines.append(f"  {s.get('id')} task={s.get('task_id')} digest={s.get('reading_set_digest')} items={s.get('item_count')} optional={s.get('optional_count')} tokens={s.get('total_tokens')} at={s.get('at')} by={s.get('by')} path={s.get('path')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} id={i.get('id')} {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def _gate_lines(res: dict, title: str) -> list[str]:
    lines = [title]
    lines.append(f"  allowed={res.get('allowed')} status={res.get('status')} reason={res.get('reason')} source={res.get('source')}")
    lines.append(f"  task_id={res.get('task_id')} task_digest={res.get('task_digest')} reading_set_id={res.get('reading_set_id')} reading_set_digest={res.get('reading_set_digest')}")
    c = res.get("counts") or {}
    lines.append(f"  required={c.get('required')} ok={c.get('required_ok')} bad={c.get('required_bad')} · optional={c.get('optional')} ok={c.get('optional_ok')} bad={c.get('optional_bad')} · gate_digest={res.get('gate_digest')}")
    for it in res.get("items") or []:
        lines.append(f"  [REQUIRED {it.get('status')}] {it.get('id')} · {it.get('path')} · expected={it.get('recorded_digest')} actual={it.get('actual_digest')}")
    for it in res.get("optional") or []:
        lines.append(f"  [optional {it.get('status')}] {it.get('id')} · {it.get('path')} · expected={it.get('recorded_digest')} actual={it.get('actual_digest')}")
    for m in res.get("missing") or []:
        lines.append(f"  [MISSING] id={m.get('id')} path={m.get('path')} reason={m.get('reason')}: {m.get('message')} · fix: {m.get('fix')}")
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    if res.get("fix"):
        lines.append(f"  fix: {res.get('fix')}")
    return lines


def cmd_gate(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "set_file", None):
        req["reading_set"] = _read_json_arg(None, args.set_file, "set-file")
    elif getattr(args, "set_id", None):
        req["reading_set_id"] = args.set_id
    elif getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    else:
        raise AppError("NF-RDS-001", message="reading-set gate 需要 --task-id / --set-id / --set-file 之一", fix="按任务放行检查用 --task-id（需已 attach 读集）；按已存/内联读集用 --set-id/--set-file")
    res = _call("reading-set-gate", req)
    human = "\n".join(_gate_lines(res, f"读集门禁：allowed={res.get('allowed')}"))
    if not res.get("allowed"):
        first = (res.get("issues") or [{}])[0]
        miss = (res.get("missing") or [{}])[0]
        code = first.get("code") or "NF-RDS-055"
        msg = f"读集门禁阻断（allowed=false, status=blocked, reason={res.get('reason')}）：{miss.get('message') or first.get('message') or res.get('reason')}"
        raise AppError(code, message=msg, fix=res.get("fix") or miss.get("fix") or "先修读集缺失/过期项并重建读集", exit=1, result=res)
    return Outcome(result=res, human=human)


def cmd_cites(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    if getattr(args, "set_file", None):
        req["root"] = str(root)
        req["reading_set"] = _read_json_arg(None, args.set_file, "set-file")
    elif getattr(args, "set_id", None):
        req["root"] = str(root)
        req["reading_set_id"] = args.set_id
    else:
        raise AppError("NF-RDS-001", message="reading-set cites 需要 --set-id 或 --set-file", fix="给 --root D --set-id rd_… 或 --set-file reading-set.json")
    out_path = getattr(args, "output_file", None)
    if out_path == "-":
        raw = sys.stdin.read()
        try:
            req["output"] = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AppError("NF-RDS-044", message=f"output 不是合法 JSON：{exc}", fix="给包含 citations[] 的输出 JSON 文件（- 表示 stdin）") from exc
    elif out_path:
        req["output"] = _read_json_arg(None, out_path, "output-file")
    citations = _read_json_arg(getattr(args, "citations", None), getattr(args, "citations_file", None), "citations")
    if citations is not None:
        req["citations"] = citations
    res = _call("reading-set-cites", req)
    lines = [
        f"引用校验 ok={res.get('ok')} reading_set_id={res.get('reading_set_id')} digest={res.get('reading_set_digest')} output_digest={res.get('output_digest')}",
        f"  cites_digest={res.get('cites_digest')} · counts={json.dumps(res.get('counts') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  cited={res.get('cited')}",
        f"  unused={res.get('unused')}",
    ]
    for c in res.get("citations") or []:
        lines.append(f"  citation {c.get('item_id')}: {c.get('status')} path={c.get('path')} kind={c.get('kind')} required={c.get('required')}")
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    if not res.get("ok"):
        first = (res.get("issues") or [{}])[0]
        raise AppError(first.get("code") or "NF-RDS-045", message=f"引用校验不过：{first.get('message')}", fix=first.get("fix") or "引用只可来自读集 items/optional item id", exit=1, result=res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    root = _root(args)
    rs = _read_json_arg(None, args.set_file, "set-file")
    req: dict[str, Any] = {"root": str(root), "reading_set": rs, "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    res = _call("reading-set-save", req)
    lines = [
        f"已保存读集 {res.get('reading_set_id')} → {res.get('path')}（already={res.get('already')} changed={res.get('changed')}）",
        f"  reading_set_digest={res.get('reading_set_digest')} task_id={res.get('task_id')} task_digest={res.get('task_digest')}",
        f"  receipt_digest={res.get('receipt_digest')} · confirm=true by={res.get('by')} at={res.get('at')} reason={res.get('reason')}",
        f"  下一步：nf reading-set attach --root {root} --task-id {res.get('task_id')} --set-id {res.get('reading_set_id')} --confirm --reason R",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_attach(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "task_id": args.task_id, "reading_set_id": args.set_id,
                           "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    res = _call("reading-set-attach", req)
    lines = [
        f"已挂接读集 {res.get('reading_set_id')} → 任务 {res.get('task_id')}：{res.get('attachment_path')}（already={res.get('already')} changed={res.get('changed')}）",
        f"  reading_set_digest={res.get('reading_set_digest')} attachment_digest={res.get('attachment_digest')} previous_reading_set_id={res.get('previous_reading_set_id')}",
        f"  receipt_digest={res.get('receipt_digest')} · confirm=true by={res.get('by')} at={res.get('at')} reason={res.get('reason')}",
        f"  门禁：nf reading-set gate --root {root} --task-id {res.get('task_id')}",
    ]
    return Outcome(result=res, human="\n".join(lines))
