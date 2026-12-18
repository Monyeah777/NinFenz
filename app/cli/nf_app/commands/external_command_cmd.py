"""V6-67 external-command CLI：nf external-command validate/save/enable/disable/list/show/run。

只读：validate / list / show。写：save（--confirm 才写清单）、enable/disable（--confirm + 非空 --reason + --by 才写启用状态）、
run（默认 disabled 拒绝；显式 enable 后按 confirmation_level 可能要 --confirm + --reason；真实 spawn 的成败都写 run 记录）。
所有失败带 code/message/fix/path；错误码登记于 app/schema/error_codes.json（NF-EXTC-*）。
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import external_command as engine
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else Path.cwd().resolve()


def _convert(exc: engine.ExternalCommandError) -> AppError:
    return AppError(exc.code, message=exc.message, fix=exc.fix, path=exc.path, result=exc.result)


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _manifest_lines(m: dict) -> list[str]:
    return [
        "  id=%s name=%s digest=%s" % (m["id"], m["name"], m["command_digest"]),
        "  argv=%s (直接 spawn，shell=False，不拼 shell 字符串)" % _j(m["argv"]),
        "  cwd=%s timeout_ms=%s confirmation_level=%s" % (m["cwd"], m["timeout_ms"], m["confirmation_level"]),
        "  allowed_paths=%s order_ids=%s" % (_j(m["allowed_paths"]), _j(m["order_ids"])),
        "  enabled=false（默认关闭；启用状态另存 external-command-state/<id>.json，须显式 enable）",
    ]


def cmd_validate(args) -> Outcome:
    try:
        m = engine.validate_manifest_file(args.file, _root(args))
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    body = {"schema": engine.VALIDATE_SCHEMA, "valid": True, "path": str(Path(args.file).expanduser()),
            "command_id": m["id"], "command_digest": m["command_digest"], "manifest": m}
    lines = ["external command manifest VALID · id=%s · command_digest=%s" % (m["id"], m["command_digest"])] + _manifest_lines(m)
    return Outcome(result=body, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    if not getattr(args, "confirm", False):
        raise AppError("NF-EXTC-010", message="external-command save 是写操作（写 <root>/external-commands/<id>.json），必须显式 --confirm（缺省零写）",
                       fix="确认清单内容与目标 --root 后加 --confirm 重跑；缺 --confirm 不写清单")
    try:
        body = engine.save_manifest(_root(args), args.file)
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    m = body["manifest"]
    lines = ["external command save %s · saved=%s already=%s · digest=%s · path=%s" % (
        m["id"], "true" if body["saved"] else "false", "true" if body["already"] else "false", m["command_digest"], body["path"])] + _manifest_lines(m)
    return Outcome(result=body, human="\n".join(lines))


def _state_human(body: dict) -> str:
    op = body["operation"]
    lines = ["external command %s · id=%s · enabled=%s · enable_status=%s%s · digest=%s · path=%s" % (
        op, body["command_id"], "true" if body["enabled"] else "false", body["enable_status"],
        " · already=true" if body.get("already") else "", body["command_digest"], body["path"])]
    if body.get("enabled_by"):
        lines.append("  enabled_by=%s enabled_at=%s enable_reason=%s" % (body["enabled_by"], body["enabled_at"], body["enable_reason"]))
    if body.get("disabled_by"):
        lines.append("  disabled_by=%s disabled_at=%s disable_reason=%s" % (body["disabled_by"], body["disabled_at"], body["disable_reason"]))
    lines.append("  state_digest=%s" % body["state_digest"])
    return "\n".join(lines)


def cmd_enable(args) -> Outcome:
    try:
        body = engine.enable_command(_root(args), args.id, by=getattr(args, "by", "") or "", reason=getattr(args, "reason", "") or "",
                                    at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human=_state_human(body))


def cmd_disable(args) -> Outcome:
    try:
        body = engine.disable_command(_root(args), args.id, by=getattr(args, "by", "") or "", reason=getattr(args, "reason", "") or "",
                                     at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human=_state_human(body))


def _list_human(body: dict) -> list[str]:
    filt = body.get("filter") or {}
    lines = ["external commands @ %s · count=%d invalid=%d%s · list_digest=%s" % (
        body["root"], body["count"], body["invalid_count"], (" · order_id=" + filt["order_id"]) if filt.get("order_id") else "", body["list_digest"])]
    for c in body["commands"]:
        lines.append("  %-22s %-8s name=%s enabled=%s%s timeout_ms=%s confirm=%s order_ids=%s digest=%s" % (
            c["id"], c["enable_status"], c["name"], "true" if c["enabled"] else "false",
            (" by=" + str(c["enabled_by"]) + " at=" + str(c["enabled_at"])) if c["enabled"] else "",
            c["timeout_ms"], c["confirmation_level"], _j(c["order_ids"]), c["command_digest"][:16]))
        lines.append("       argv=%s cwd=%s path=%s" % (_j(c["argv"]), c["cwd"], c["path"]))
    for bad in body["invalid"]:
        err = bad["error"]
        lines.append("  INVALID %s %s at %s: %s" % (bad["file"], err["code"], err["path"], err["message"]))
        lines.append("       fix: %s" % err["fix"])
    if not body["commands"] and not body["invalid"]:
        lines.append("  (无外部命令声明：nf external-command save --file <manifest.json> --root <root> --confirm；默认关闭，须显式 enable)")
    return lines


def cmd_list(args) -> Outcome:
    try:
        body = engine.list_commands(_root(args), order_id=getattr(args, "order_id", None))
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human="\n".join(_list_human(body)))


def cmd_show(args) -> Outcome:
    try:
        body = engine.show_command(_root(args), args.id)
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    m = body["manifest"]
    lines = ["external command %s · enabled=%s · enable_status=%s · digest=%s · path=%s" % (
        m["id"], "true" if body["enabled"] else "false", body["enable_status"], m["command_digest"], body["command_path"])] + _manifest_lines(m)
    if body.get("enabled_by"):
        lines.append("  enabled_by=%s enabled_at=%s enable_reason=%s" % (body["enabled_by"], body["enabled_at"], body["enable_reason"]))
    if body.get("disabled_by"):
        lines.append("  disabled_by=%s disabled_at=%s disable_reason=%s" % (body["disabled_by"], body["disabled_at"], body["disable_reason"]))
    if body["enable_status"] == "command_changed_re_enable_required":
        lines.append("  命令/参数/schema 改动后旧启用已失效：须重新 enable（command_digest 不一致）")
    return Outcome(result=body, human="\n".join(lines))


def cmd_run(args) -> Outcome:
    raw = getattr(args, "stdin", None)
    if raw is None:
        stdin_value = {}
    else:
        try:
            stdin_value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AppError("NF-EXTC-023", message="--stdin 不是合法 JSON：%s" % exc,
                           fix='给 --stdin \'{"key":"value"}\'（单个 JSON 值，UTF-8）；未 spawn 子进程', path="$") from exc
    try:
        rec = engine.run_command(_root(args), args.id, stdin_value, list(getattr(args, "path", None) or []),
                                 confirm=bool(getattr(args, "confirm", False)), reason=getattr(args, "reason", "") or "",
                                 by=getattr(args, "by", "") or "cli", at=getattr(args, "at", None))
    except engine.ExternalCommandError as exc:
        raise _convert(exc) from exc
    lines = ["external command run OK · id=%s · status=%s · exit=%s · duration_ms=%s · run_id=%s" % (
        rec["command_id"], rec["status"], rec["exit_code"], rec["duration_ms"], rec["run_id"])]
    lines.append("  stdout_digest=%s stderr_digest=%s stderr_excerpt=%r" % (rec["stdout_digest"], rec["stderr_digest"], rec["stderr_excerpt"]))
    lines.append("  argv=%s cwd=%s verified_paths=%s" % (_j(rec["argv"]), rec["cwd"], _j(rec["paths"])))
    lines.append("  output=%s" % _j(rec["output"]))
    lines.append("  run_digest=%s" % rec["run_digest"])
    return Outcome(result=rec, human="\n".join(lines))

