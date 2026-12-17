"""V6-45 槽位任务合同 CLI：nf slot-task slots / validate / create / show / list / submit / accept / verify / chain。

- 只读（不写 root）：slots / validate / show / list / submit / verify / chain。
- 写（core fs_write + capability edit + consent；缺 --confirm / 空 --reason → exit 3 零写）：
  create 写 <root>/slot-tasks/<task_id>.json（同合同幂等 already=true）；
  accept 先重算全部 schema+constraints+acceptance，不合则 exit 1 零写返回 rejected submission（issues path/fix）；
  全过才写 <root>/slot-task-submissions/<sub_id>.json + <root>/slot-task-acceptances/<acc_id>.json（唯一入稿凭证）。
- 模型元数据 --model-provider/--model-name/--model-id/--model-note 只进 submission（不进 task_digest；换模型不改任务）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome, now_iso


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
        raise AppError("NF-STASK-001", message=f"{what} 文件读不到：{path}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-STASK-001", message=f"{what} 不是合法 JSON：{exc}", fix="给合法 JSON 文件（nf-slot-task/1 草稿 / output JSON）", path=path) from exc


def _model(args) -> dict | None:
    m: dict[str, str] = {}
    for flag, key in (("model_provider", "provider"), ("model_name", "name"), ("model_id", "id"), ("model_note", "note")):
        v = getattr(args, flag, None)
        if isinstance(v, str) and v.strip():
            m[key] = v.strip()
    return m or None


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


def _slot_lines(slot: Any) -> list[str]:
    if not isinstance(slot, dict):
        return ["  slot: (未解析)"]
    gid = slot.get("graph_id")
    pid = slot.get("placement_id")
    where = f" graph={gid} placement={pid}" if slot.get("mode") == "placement" else ""
    return [
        f"  slot: mode={slot.get('mode')} form={slot.get('form_id')} unit={slot.get('unit_id')} path={slot.get('path')} template={slot.get('template_id')}{where}",
        f"        template_digest={slot.get('template_digest')} form_digest={slot.get('form_digest')} slot_digest={slot.get('slot_digest')}",
        f"        prompt: {slot.get('unit_prompt')}",
    ]


def cmd_slots(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "graph", None):
        req["graph_id"] = args.graph
    res = _call("slot-task-slots", req)
    lines = [
        f"可声明槽位 {res.get('count')} 个（template_units={res.get('counts', {}).get('template_units')} · placements={res.get('counts', {}).get('placements')} · graphs={res.get('counts', {}).get('graphs')}）· root={res.get('root')}",
        f"slots_digest={res.get('slots_digest')}",
    ]
    for s in res.get("slots") or []:
        lines.append(f"  [{s.get('mode')}] {s.get('form_id')}/{s.get('unit_id')} path={s.get('path')} template={s.get('template_id')} slot_digest={str(s.get('slot_digest'))[:16]}…")
    for g in res.get("graphs") or []:
        if g.get("valid"):
            lines.append(f"  projection graph {g.get('id')}: {g.get('placements')} placements（{g.get('path')}）")
        else:
            lines.append(f"  [无效 projection graph] {g.get('path')}: {g.get('error')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    root = _root(args)
    task = _read_json_arg(args.task_file, "槽位任务草稿")
    res = _call("slot-task-validate", {"task": task, "root": str(root)})
    lines = [f"槽位任务草稿：valid=true · task_id={res.get('task_id')} · task_digest={res.get('task_digest')}"]
    lines.extend(_slot_lines(res.get("slot")))
    lines.append(f"validate_digest={res.get('validate_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_create(args) -> Outcome:
    root = _root(args)
    task = _read_json_arg(args.task_file, "槽位任务草稿")
    req: dict[str, Any] = {
        "root": str(root), "task": task, "confirm": bool(getattr(args, "confirm", False)),
        "reason": getattr(args, "reason", None) or "", "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("slot-task-create", req)
    lines = [
        f"槽位任务已保存：task_id={res.get('task_id')} task_digest={res.get('task_digest')} path={res.get('task_path')} already={res.get('already')} changed={res.get('changed')}",
        f"  confirm=true by={res.get('by')} at={res.get('at')} reason={res.get('reason')}",
    ]
    lines.extend(_slot_lines(res.get("slot")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("slot-task-show", {"root": str(root), "id": args.task_id})
    lines = [
        f"槽位任务 {res.get('task_id')}：valid=true · task_digest={res.get('task_digest')} · source={res.get('source')} path={res.get('path')}",
        f"validate_digest={res.get('validate_digest')}",
    ]
    lines.extend(_slot_lines(res.get("slot")))
    lines.append("task: " + json.dumps(res.get("task"), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("slot-task-list", {"root": str(root)})
    lines = [f"槽位任务 {res.get('count')} 个 · root={res.get('root')} · list_digest={res.get('list_digest')}"]
    for t in res.get("tasks") or []:
        slot = t.get("slot") or {}
        lines.append(
            f"  {t.get('id')} [{('ACCEPTED' if t.get('accepted') else 'not-accepted')}] slot={slot.get('form_id')}/{slot.get('unit_id')}@{slot.get('path')} "
            f"submissions={t.get('submissions_count')} acceptance={t.get('acceptance_id')} title={t.get('title')}"
        )
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')}")
    return Outcome(result=res, human="\n".join(lines))


def _submission_human(res: dict) -> list[str]:
    lines = [
        f"submission {res.get('id')} · status={res.get('status')} · submission_digest={res.get('submission_digest')} · output_digest={res.get('output_digest')}",
        f"  task_id={res.get('task_id')} task_digest={res.get('task_digest')} model={json.dumps(res.get('model'), ensure_ascii=False)}",
    ]
    for c in res.get("checks") or []:
        lines.append(f"  check {c.get('id')} ({c.get('kind')}) [{c.get('verdict')}] {c.get('message')}")
    lines.extend(_issues_lines(res.get("issues")))
    lines.append(f"  issues={len(res.get('issues') or [])}（不通过时不能入稿 accepted；按 path/fix 修输出）")
    return lines


def cmd_submit(args) -> Outcome:
    root = _root(args)
    output = _read_json_arg(args.output_file, "output（AI 输出）")
    req: dict[str, Any] = {"root": str(root), "task_id": args.task_id, "output": output}
    model = _model(args)
    if model is not None:
        req["model"] = model
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("slot-task-submit", req)
    lines = ["只读判定（不写 root；入稿请用 slot-task accept --confirm --reason）"] + _submission_human(res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_accept(args) -> Outcome:
    root = _root(args)
    output = _read_json_arg(args.output_file, "output（AI 输出）")
    req: dict[str, Any] = {
        "root": str(root), "task_id": args.task_id, "output": output,
        "confirm": bool(getattr(args, "confirm", False)), "reason": getattr(args, "reason", None) or "",
        "by": getattr(args, "by", None) or "user",
    }
    model = _model(args)
    if model is not None:
        req["model"] = model
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("slot-task-accept", req)
    lines = [
        f"入稿（accepted）成功：acceptance_id={res.get('acceptance_id')} · acceptance_digest={res.get('acceptance_digest')} · already={res.get('already')} changed={res.get('changed')}",
        f"  task_id={res.get('task_id')} submission_id={res.get('submission_id')} submission_digest={res.get('submission_digest')}",
        f"  submission_path={res.get('submission_path')} acceptance_path={res.get('acceptance_path')} by={res.get('by')} at={res.get('at')} reason={res.get('reason')}",
    ]
    lines.extend(_slot_lines(res.get("slot")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "task_file", None):
        req["task"] = _read_json_arg(args.task_file, "任务 JSON")
    elif getattr(args, "submission_file", None):
        req["submission"] = _read_json_arg(args.submission_file, "submission JSON")
    elif getattr(args, "acceptance_file", None):
        req["acceptance"] = _read_json_arg(args.acceptance_file, "acceptance JSON")
    elif getattr(args, "target", None):
        req["task_id"] = args.target
    else:
        raise AppError("NF-STASK-001", message="slot-task verify 需要 <task_id>，或 --task-file / --submission-file / --acceptance-file 之一", fix="例：nf slot-task verify st_<16hex> --root D（整条链）；或 --submission-file sub.json 复核单条记录")
    res = _call("slot-task-verify", req)
    lines = [
        f"复核 {res.get('kind')}：ok={res.get('ok')} verdict={res.get('verdict')} id={res.get('id')} digest_match={res.get('digest_match')} schema_ok={res.get('schema_ok')} slot_resolves={res.get('slot_resolves')} stale={res.get('stale')} checked={res.get('checked')}",
        f"  digest={res.get('digest')} declared={res.get('declared_digest')}",
        f"  verify_digest={res.get('verify_digest')}",
    ]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_chain(args) -> Outcome:
    root = _root(args)
    res = _call("slot-task-chain", {"root": str(root), "task_id": args.task_id})
    lines = [
        f"槽位任务链 {res.get('task_id')}：accepted={res.get('accepted')} · task_digest={res.get('task_digest')} · chain_digest={res.get('chain_digest')}",
    ]
    lines.extend(_slot_lines(res.get("slot")))
    for s in res.get("submissions") or []:
        lines.append(f"  submission {s.get('id')} status={s.get('status')} valid={s.get('valid')} model={json.dumps(s.get('model'), ensure_ascii=False)} submitted_at={s.get('submitted_at')} ({s.get('path')})")
    acc = res.get("acceptance")
    if isinstance(acc, dict):
        lines.append(f"  acceptance {acc.get('id')} digest={acc.get('acceptance_digest')} submission={acc.get('submission_id')} by={acc.get('by')} accepted_at={acc.get('accepted_at')}")
    else:
        lines.append("  acceptance: (无 —— 尚未 accepted/入稿)")
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))
