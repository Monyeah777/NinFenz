"""V6-60 我的动作（用户组合）CLI：nf my-action save/list/show/update/run。

- 所有命令直接调 Rust core 的 my-action-* op（同一 <root>/my-actions/ 存储）。
- save/update 是写 op（fs_write + edit + consent；需 --confirm + 非空 --reason；缺 confirm→NF-MA-004、空 reason→NF-MA-005，exit 3 零写）。
- show/list 只读零写；show 可用 --params/--param 预览有效参数（effective_args）与 write 标记。
- run 按步骤执行：先把已保存动作的参数化步骤经同一 core 分派层逐步执行；只读步骤直接执行；
  写步骤必须显式 --approve <step_id>（可多次）+ 环境变量 NF_CAPABILITY_GRANT 指向的会话 grant 允许该 op 能力桶，
  且该步有效参数里已显式 confirm=true / 非空 reason（op 契约要求时）——缺任一则该步 blocked、不继续、不自动补 consent/confirm。
  run 失败/被挡：CLI exit 1，error 为失败步的 code/message/fix（带 step/op），result 为完整 nf-my-action-run/1 记录。
"""
from __future__ import annotations

import json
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


def _load_spec(path: str) -> dict:
    if str(path).strip() == "-":
        text = __import__("sys").stdin.read()
    else:
        p = Path(path).expanduser()
        try:
            text = p.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise AppError("NF-MA-001", message="读不到动作规格文件：%s（%s）" % (p, exc),
                           fix="给 --file <action.json>（内容为 {name,description?,params?,steps}），或 - 读 stdin") from exc
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AppError("NF-MA-010", message="动作规格不是合法 JSON：%s" % exc,
                       fix="文件内容须为 JSON object {name,description?,params?,steps}") from exc
    if not isinstance(doc, dict):
        raise AppError("NF-MA-010", message="动作规格顶层必须是 JSON object",
                       fix="给 {name,description?,params?,steps}")
    return doc


def _parse_json_object(raw: str, what: str) -> dict:
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-MA-001", message="%s 不是合法 JSON：%s" % (what, exc),
                       fix='给 JSON object，例如 --params \'{"topic":"x"}\'') from exc
    if not isinstance(val, dict):
        raise AppError("NF-MA-001", message="%s 必须是 JSON object" % what, fix="给 {参数名: 值}")
    return val


def _collect_params(args) -> dict:
    """--params JSON 与可多次 --param k=v 合并（--param 覆盖 --params 同名键；v 先按 JSON 解析，失败当字符串）。"""
    out: dict[str, Any] = {}
    raw = getattr(args, "params", None)
    if raw:
        out.update(_parse_json_object(raw, "--params"))
    for pair in getattr(args, "param", None) or []:
        if "=" not in pair:
            raise AppError("NF-MA-001", message="--param 需要 name=value：%r" % pair,
                           fix="例如 --param topic=hello；复杂类型用 --params JSON")
        k, v = pair.split("=", 1)
        k = k.strip()
        if not k:
            raise AppError("NF-MA-001", message="--param 参数名为空：%r" % pair, fix="给 --param name=value")
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def _write_fields(req: dict, args) -> dict:
    req["confirm"] = bool(getattr(args, "confirm", False))
    req["reason"] = getattr(args, "reason", "") or ""
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "at", None):
        req["at"] = args.at
    return req


def _step_lines(res: dict) -> list[str]:
    lines: list[str] = []
    for s in res.get("steps") or []:
        mark = "WRITE" if s.get("write") else "read"
        parts = ["  [%d] %s op=%s %s status=%s" % (s.get("index"), s.get("id"), s.get("op"),
                                                   mark, s.get("status"))]
        if s.get("label"):
            parts.append("label=" + str(s.get("label")))
        if s.get("effective_args_digest"):
            parts.append("args_digest=" + str(s.get("effective_args_digest"))[:16] + "…")
        if s.get("result_digest"):
            parts.append("result_digest=" + str(s.get("result_digest"))[:16] + "…")
        err = s.get("error")
        if isinstance(err, dict):
            parts.append("error=%s: %s" % (err.get("code"), err.get("message")))
        lines.append(" · ".join(parts))
    return lines


def _action_lines(rec: dict) -> list[str]:
    return [
        "action %s name=%s version=%s digest=%s" % (rec.get("id"), rec.get("name"), rec.get("version"),
                                                      rec.get("action_digest")),
        "  description: %s" % (rec.get("description") or "-"),
        "  by=%s created_at=%s updated_at=%s" % (rec.get("by"), rec.get("created_at"), rec.get("updated_at")),
    ]


def _op_lines(res: dict) -> list[str]:
    rec = res.get("record") or {}
    lines = [
        "my-action %s: action_id=%s name=%s version=%s previous_version=%s already=%s changed=%s" % (
            res.get("action"), res.get("action_id"), res.get("name"), res.get("version"),
            res.get("previous_version"), res.get("already"), res.get("changed")),
        "  action_digest=%s receipt_digest=%s" % (res.get("action_digest"), res.get("receipt_digest")),
        "  saved: %s ; history: %s" % (res.get("action_path"), ", ".join(
            "v%s" % h.get("version") for h in (res.get("history") or []))),
    ]
    lines.extend(_action_lines(rec))
    for i, s in enumerate(rec.get("steps") or []):
        lines.append("  step[%d] id=%s op=%s write=%s args=%s" % (
            i, s.get("id"), s.get("op"), "yes" if _step_is_write(rec, s) else "no",
            json.dumps(s.get("args") or {}, ensure_ascii=False, sort_keys=True)))
    return lines


def _step_is_write(rec: dict, step: dict) -> bool:
    # 写标记由 show 的 registry 分类给出；save/update 回执里若带 write 标记则用之，否则按 op 前缀无法可靠判断 → 查注册表。
    if isinstance(step.get("write"), bool):
        return bool(step.get("write"))
    try:
        from ..capability_contract import find_entry, load_registry

        entry = find_entry(load_registry(), step.get("op"))
        if entry is None:
            return False
        return not bool((entry.get("annotations") or {}).get("readOnlyHint"))
    except Exception:  # noqa: BLE001 - 展示辅助；真实写门由 core 判
        return False


def cmd_save(args) -> Outcome:
    spec = _load_spec(args.file)
    req: dict[str, Any] = {"root": str(_root(args)), "action": spec}
    _write_fields(req, args)
    res = _call("my-action-save", req)
    lines = ["已保存我的动作："] + _op_lines(res)
    lines.append("查看：nf my-action show %s --root %s [--params JSON]" % (res.get("name"), req["root"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_update(args) -> Outcome:
    spec = _load_spec(args.file)
    req: dict[str, Any] = {"root": str(_root(args)), "action": spec}
    if getattr(args, "name", None):
        req["name"] = args.name
    if getattr(args, "id", None):
        req["id"] = args.id
    if getattr(args, "expected_version", None) is not None:
        req["expected_version"] = args.expected_version
    _write_fields(req, args)
    res = _call("my-action-update", req)
    lines = ["已更新我的动作（保留旧版本历史）："] + _op_lines(res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = _call("my-action-list", {"root": str(_root(args))})
    lines = ["我的动作：count=%s total=%s invalid=%s list_digest=%s" % (
        res.get("count"), res.get("total"), res.get("invalid_count"), res.get("list_digest"))]
    for a in res.get("actions") or []:
        lines.append("  %s  name=%s  v%s  digest=%s  参数=%s 步骤=%s 写步骤=%s  by=%s  path=%s" % (
            a.get("id"), a.get("name"), a.get("version"), str(a.get("action_digest"))[:16] + "…",
            a.get("param_count"), a.get("step_count"), a.get("write_step_count"), a.get("by"), a.get("path")))
    for bad in res.get("invalid") or []:
        lines.append("  INVALID %s: %s %s" % (bad.get("path"), bad.get("code"), bad.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "name", None):
        req["name"] = args.name
    if getattr(args, "id", None):
        req["id"] = args.id
    if getattr(args, "version", None) is not None:
        req["version"] = args.version
    params = _collect_params(args)
    if params:
        req["params"] = params
    res = _call("my-action-show", req)
    rec = res.get("action") or {}
    lines = ["我的动作详情："] + _action_lines(rec)
    p = res.get("params") or {}
    lines.append("  params: provided=%s effective=%s missing=%s unknown=%s" % (
        json.dumps(p.get("provided"), ensure_ascii=False, sort_keys=True),
        json.dumps(p.get("effective"), ensure_ascii=False, sort_keys=True),
        p.get("missing"), p.get("unknown")))
    for it in p.get("issues") or []:
        lines.append("  PARAM ISSUE %s @ %s: %s" % (it.get("code"), it.get("path"), it.get("message")))
    for s in res.get("steps") or []:
        lines.append("  [%d] step id=%s op=%s write=%s capability=%s valid=%s%s" % (
            s.get("index"), s.get("id"), s.get("op"), "yes" if s.get("write") else "no",
            s.get("capability"), s.get("valid"), (" label=" + str(s.get("label"))) if s.get("label") else ""))
        lines.append("      args=%s" % json.dumps(s.get("args"), ensure_ascii=False, sort_keys=True))
        lines.append("      effective_args=%s digest=%s" % (
            json.dumps(s.get("effective_args"), ensure_ascii=False, sort_keys=True), s.get("effective_args_digest")))
        if s.get("unresolved"):
            lines.append("      unresolved=%s" % ",".join(s.get("unresolved") or []))
        for it in s.get("issues") or []:
            lines.append("      ISSUE %s @ %s: %s" % (it.get("code"), it.get("path"), it.get("message")))
    lines.append("all_valid=%s source=%s version=%s show_digest=%s" % (
        res.get("all_valid"), res.get("source"), res.get("version"), res.get("show_digest")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_run(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "name", None):
        req["name"] = args.name
    if getattr(args, "id", None):
        req["id"] = args.id
    if getattr(args, "version", None) is not None:
        req["version"] = args.version
    params = _collect_params(args)
    if params:
        req["params"] = params
    approve = []
    for a in getattr(args, "approve", None) or []:
        for part in str(a).split(","):
            part = part.strip()
            if part and part not in approve:
                approve.append(part)
    if approve:
        req["approve_steps"] = approve
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("my-action-run", req)
    lines = ["我的动作执行：%s v%s status=%s 已完成=%s 未执行=%s run_digest=%s" % (
        res.get("action_name"), res.get("action_version"), res.get("status"),
        ",".join(res.get("completed_steps") or []) or "-",
        ",".join(res.get("pending_steps") or []) or "-", res.get("run_digest"))]
    lines.extend(_step_lines(res))
    err = res.get("error")
    if isinstance(err, dict):
        lines.append("  ERROR step=%s index=%s op=%s %s: %s" % (
            err.get("step_id"), err.get("step_index"), err.get("op"), err.get("code"), err.get("message")))
        lines.append("  FIX %s" % err.get("fix"))
    if res.get("status") == "succeeded":
        return Outcome(result=res, human="\n".join(lines))
    # blocked / failed → exit 1，保留完整 run record 于 result
    err = res.get("error") or {}
    code = err.get("code") if isinstance(err.get("code"), str) else "NF-MA-040"
    raise AppError(code, message="我的动作执行 %s：步骤 %s(%s) %s：%s" % (
        res.get("status"), err.get("step_id"), err.get("op"), code, err.get("message")),
        fix=err.get("fix"), exit=1, result=res)