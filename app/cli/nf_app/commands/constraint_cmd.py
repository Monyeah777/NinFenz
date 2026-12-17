"""V6-49 约束包 CLI：nf constraint save / show / list / validate / eval / attach。

- save（写 op，capability edit + consent）：nf-constraint-pack/1 归一化+语义校验+pack_digest，存 <root>/constraint-packs/<id>/<version>.json（同 id+version 同 digest 幂等；不同 digest→NF-CPT-005 不可覆盖）。
- show / list / validate / eval（只读，零写 root）：取包/列包/校验/按规则判定（必需词/禁止词/必含字段/长度/语气/引用；违规带 rule_id/path/offset/line/column/context）。
- attach（写 op，需 --confirm --reason；capability edit + consent）：把 pinned {id,version,digest,disabled_rules?} 挂到 task（生成新 task_digest/id，旧任务文件不变）或 recipe（recipe.constraint_packs；写回同文件）。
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
        raise AppError("NF-CPT-001", message=f"{what} 文件读不到：{path}（{exc}）", fix=f"给存在的 JSON 文件路径（{what}），或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CPT-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _read_text_file(path: str) -> str:
    try:
        return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-CPT-001", message=f"text 文件读不到：{path}（{exc}）", fix="给存在的 UTF-8 文本文件路径，或 - 表示 stdin") from exc


def _rule_line(r: dict) -> str:
    params = json.dumps(r.get("params") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (f"  - rule {r.get('id')} [{r.get('level')}/{r.get('kind')}] enabled={r.get('enabled')} "
            f"message={r.get('message')} fix={r.get('fix')}\n      params={params}")


def _pack_lines(p: dict, title: str = "") -> list[str]:
    lines: list[str] = []
    if title:
        lines.append(title)
    lines.append(f"约束包 {p.get('id')}@{p.get('version')} · {p.get('title')} · pack_digest={p.get('pack_digest')}")
    rules = p.get("rules") or []
    lines.append(f"  rules={len(rules)} enabled={sum(1 for r in rules if r.get('enabled'))}")
    for r in rules:
        lines.append(_rule_line(r))
    return lines


def _violation_lines(report: dict) -> list[str]:
    lines: list[str] = []
    for v in report.get("violations") or []:
        if v.get("offset") is not None:
            loc = f"offset={v.get('offset')} line={v.get('line')} column={v.get('column')} match={v.get('match')!r}"
        else:
            loc = "无位置（缺失/结构类）"
        lines.append(
            f"  [{v.get('severity')}] {v.get('code')} pack={v.get('pack_id')}@{v.get('pack_version')} "
            f"rule={v.get('rule_id')} kind={v.get('rule_kind')} level={v.get('level')} path={v.get('path')} {loc}")
        lines.append(f"      {v.get('message')}")
        if v.get("expected") is not None or v.get("found") is not None:
            lines.append(f"      expected={v.get('expected')} found={v.get('found')}")
        if v.get("context") is not None:
            lines.append(f"      context: {v.get('context')}")
        if v.get("fix"):
            lines.append(f"      fix: {v.get('fix')}")
    return lines


def cmd_save(args) -> Outcome:
    root = _root(args)
    pack = _read_json_file(args.pack, "pack")
    res = _call("constraint-pack-save", {"root": str(root), "pack": pack})
    lines = _pack_lines(res, f"已保存约束包（<root>/constraint-packs/{res.get('id')}/{res.get('version')}.json）：")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "pack_id": args.pack_id}
    if getattr(args, "version", None):
        req["version"] = args.version
    res = _call("constraint-pack-show", req)
    return Outcome(result=res, human="\n".join(_pack_lines(res)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("constraint-pack-list", {"root": str(root)})
    lines = [f"约束包 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for p in res.get("packs") or []:
        lines.append(f"  {p.get('id')}@{p.get('version')} rules={p.get('rule_count')} enabled={p.get('enabled_rule_count')} digest={p.get('pack_digest')} · {p.get('title')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    pack_file = getattr(args, "pack", None)
    pack_id = getattr(args, "pack_id", None)
    if pack_file and pack_id:
        raise AppError("NF-CPT-001", message="--pack 与 --id 只能给一个", fix="内联校验给 --pack file.json；已存包校验给 --root D --id cp_xxx [--version V]")
    if pack_file:
        req["pack"] = _read_json_file(pack_file, "pack")
    elif pack_id:
        req["root"] = str(root)
        req["pack_id"] = pack_id
        if getattr(args, "version", None):
            req["version"] = args.version
    else:
        raise AppError("NF-CPT-001", message="constraint validate 需要 --pack 或 --id", fix="给 --pack file.json，或 --root D --id cp_xxx")
    res = _call("constraint-pack-validate", req)
    lines = [f"约束包校验 ok={res.get('ok')} source={res.get('source')} pack_digest={res.get('pack_digest')} validate_digest={res.get('validate_digest')}"]
    if res.get("pack"):
        lines.extend(_pack_lines(res["pack"]))
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('severity')}] {i.get('code')} @ {i.get('path')}: {i.get('message')}")
        lines.append(f"      fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_eval(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {}
    pack_file = getattr(args, "pack", None)
    pack_id = getattr(args, "pack_id", None)
    if pack_file and pack_id:
        raise AppError("NF-CPT-001", message="--pack 与 --id 只能给一个", fix="内联包用 --pack file.json；已存包用 --root D --id cp_xxx [--version V]")
    if pack_file:
        req["pack"] = _read_json_file(pack_file, "pack")
    elif pack_id:
        req["root"] = str(root)
        req["pack_id"] = pack_id
        if getattr(args, "version", None):
            req["version"] = args.version
        if getattr(args, "digest", None):
            req["digest"] = args.digest
    else:
        raise AppError("NF-CPT-001", message="constraint eval 需要 --pack 或 --id", fix="给 --pack file.json，或 --root D --id cp_xxx [--version V]")
    output_file = getattr(args, "output", None)
    text = getattr(args, "text", None)
    text_file = getattr(args, "text_file", None)
    if output_file and (text is not None or text_file):
        raise AppError("NF-CPT-001", message="--output 与 --text/--text-file 只能给一组", fix="结构化输出给 --output out.json；纯文本给 --text 或 --text-file")
    if output_file:
        req["output"] = _read_json_file(output_file, "output")
    elif text_file:
        req["text"] = _read_text_file(text_file)
    elif text is not None:
        req["text"] = text
    else:
        raise AppError("NF-CPT-001", message="constraint eval 需要 --output out.json 或 --text/--text-file", fix="给候选输出对象 --output out.json，或纯文本 --text '...' / --text-file text.txt")
    dis = getattr(args, "disable", None) or []
    if dis:
        req["disabled_rules"] = list(dis)
    res = _call("constraint-eval", req)
    c = res.get("counts") or {}
    lines = [f"约束判定 {'PASS' if res.get('passed') else 'FAIL'} · violations={c.get('violations')} errors={c.get('errors')} warnings={c.get('warnings')} rules_checked={c.get('rules_checked')} rules_disabled={c.get('rules_disabled')} truncated={res.get('truncated')} report_digest={res.get('report_digest')}"]
    for p in res.get("packs") or []:
        lines.append(f"  pack {p.get('id')}@{p.get('version')} digest={p.get('pack_digest')} rules={p.get('rule_count')} enabled={p.get('enabled_rule_count')}")
    for r in res.get("rules") or []:
        extra = f" disabled_by={r.get('disabled_by')}" if r.get("status") == "disabled" else ""
        lines.append(f"  rule {r.get('pack_id')}@{r.get('pack_version')} {r.get('rule_id')} [{r.get('level')}/{r.get('kind')}] {r.get('status')} violations={r.get('violations')}{extra}")
    lines.extend(_violation_lines(res))
    return Outcome(result=res, human="\n".join(lines))


def cmd_attach(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "target": args.target, "pack_id": args.pack_id,
        "confirm": bool(getattr(args, "confirm", False)), "reason": getattr(args, "reason", None) or "",
        "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "task_id", None):
        req["task_id"] = args.task_id
    if getattr(args, "recipe_path", None):
        req["recipe_path"] = args.recipe_path
    if getattr(args, "version", None):
        req["version"] = args.version
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    dis = getattr(args, "disable_rule", None) or []
    if dis:
        req["disabled_rules"] = list(dis)
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("constraint-attach", req)
    att = res.get("attachment") or {}
    lines = [
        f"约束包已挂接：target={res.get('target_kind')} {res.get('previous_target_id')} -> {res.get('target_id')} already={res.get('already')} changed={res.get('changed')}",
        f"  attachment: {att.get('id')}@{att.get('version')} digest={att.get('digest')} disabled_rules={att.get('disabled_rules')}",
        f"  target_path={res.get('target_path')} target_digest={res.get('target_digest')}",
        f"  by={res.get('by')} at={res.get('at')} reason={res.get('reason')} receipt_digest={res.get('receipt_digest')}",
    ]
    if res.get("target_kind") == "task" and res.get("target_id") != res.get("previous_target_id"):
        lines.append(f"  新任务版本：{res.get('target_id')}（旧任务 {res.get('previous_target_id')} 不变，旧引用仍钉住旧包版本/摘要）")
        lines.append(f"  候选提交用新 task_id：nf candidate submit ... --task-id {res.get('target_id')}")
    return Outcome(result=res, human="\n".join(lines))
