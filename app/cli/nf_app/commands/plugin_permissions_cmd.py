"""V6-66 plugin-permissions CLI：nf plugin-permissions validate/save/list/show/check/audit/verify。

只读：validate / list / show / audit / verify。
写：save（--confirm 才写 <root>/plugins/<id>.json）、check（--confirm 才写审计记录；allow/deny 都留痕）。
所有失败带 code/message/fix/path；错误码登记于 app/schema/error_codes.json（NF-PLGM-*）。
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import plugin_permissions as engine
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else Path.cwd().resolve()


def _convert(exc: engine.PluginPermissionError) -> AppError:
    return AppError(exc.code, message=exc.message, fix=exc.fix, path=exc.path, result=exc.result)


def _confirm(args, what: str) -> None:
    if not getattr(args, "confirm", False):
        raise AppError("NF-PLGM-010", message="%s 是写操作（save 写清单 / check 追加审计记录），必须显式 --confirm（缺省零写）" % what,
                       fix="确认清单内容、目标 --root 与本次 check 后加 --confirm 重跑；缺 --confirm 时不写清单、不写审计、不判 allow")


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _perms_human(perms: dict) -> str:
    return "permissions: read=%s write=%s exec=%s network=%s" % (
        _j(perms["read"]), _j(perms["write"]), _j(perms["exec"]), _j(perms["network"]))


def _perm_lines(perms: dict) -> list[str]:
    return ["  " + _perms_human(perms),
            "  默认策略 deny_by_default；未声明/缺 permissions = 四类全 [] = 全拒；越权与未知一律 deny"]


def cmd_validate(args) -> Outcome:
    try:
        body = engine.validate_manifest_file(args.file)
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    lines = ["manifest VALID %s · id=%s · digest=%s · path=%s" % (body["path"], body["plugin_id"], body["manifest_digest"], body["path"])]
    lines += _perm_lines(body["permissions"])
    return Outcome(result=body, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    _confirm(args, "nf plugin-permissions save")
    try:
        body = engine.save_manifest(_root(args), args.file)
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    lines = ["plugin manifest save %s · saved=%s already=%s · digest=%s · path=%s" % (
        body["plugin_id"], "true" if body["saved"] else "false", "true" if body["already"] else "false",
        body["manifest_digest"], body["path"])]
    lines += _perm_lines(body["permissions"])
    return Outcome(result=body, human="\n".join(lines))


def _list_lines(body: dict) -> list[str]:
    lines = ["plugin permissions @ %s · count=%d valid=%d invalid=%d · list_digest=%s" % (
        body["root"], body["count"], body["valid_count"], body["invalid_count"], body["list_digest"])]
    for e in body["plugins"]:
        if e["valid"]:
            lines.append("  %-20s valid  id=%s name=%s version=%s digest=%s" % (
                e["file"], e["id"], e["name"], e["version"], e["manifest_digest"][:16]))
            lines.append("       read=%s" % _j(e["permissions"]["read"]))
            lines.append("       write=%s" % _j(e["permissions"]["write"]))
            lines.append("       exec=%s" % _j(e["permissions"]["exec"]))
            lines.append("       network=%s" % _j(e["permissions"]["network"]))
        else:
            err = e["error"]
            lines.append("  %-20s INVALID %s at %s: %s" % (e["file"], err["code"], err["path"], err["message"]))
            lines.append("       fix: %s" % err["fix"])
    if not body["plugins"]:
        lines.append("  (无插件清单：nf plugin-permissions save --file <manifest.json> --root <root> --confirm；缺清单一律 deny)")
    return lines


def cmd_list(args) -> Outcome:
    try:
        body = engine.list_plugins(_root(args))
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human="\n".join(_list_lines(body)))


def cmd_show(args) -> Outcome:
    try:
        body = engine.show_plugin(_root(args), args.id)
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    m = body["manifest"]
    lines = ["plugin %s · name=%s · version=%s · digest=%s · path=%s" % (
        body["plugin_id"], m["name"], m["version"], body["manifest_digest"], body["path"])]
    lines += _perm_lines(body["permissions"])
    return Outcome(result=body, human="\n".join(lines))


def _decision_human(d: dict) -> str:
    lines = ["%s plugin=%s action=%s target=%s · matched_rule=%s · reason_code=%s" % (
        d["decision"].upper(), d["plugin_id"], d["action"], d["target"], d["matched_rule"], d["reason_code"]),
        "  reason: %s" % d["reason"],
        "  permission: action=%s target=%s · manifest_digest=%s · canonical_target=%s" % (
            d["action"], d["target"], d["manifest_digest"], d["canonical_target"]),
        "  audit: seq=%s record_digest=%s decision_digest=%s at=%s by=%s" % (
            d["audit_seq"], d["audit_record_digest"], d["decision_digest"], d["at"], d["by"])]
    if d["fix"]:
        lines.append("  fix: %s" % d["fix"])
    return "\n".join(lines)


def cmd_check(args) -> Outcome:
    _confirm(args, "nf plugin-permissions check")
    action = args.action
    raw = args.target
    if action == "exec" and getattr(args, "argv", None) is not None:
        raw = args.argv
    elif getattr(args, "argv", None) is not None:
        raise AppError("NF-PLGM-040", message="--argv 只用于 --action exec；其他 action 用 --target", fix="exec 用 --argv '<JSON 数组>'；read/write/network 用 --target '<值>'")
    if raw is None:
        raise AppError("NF-PLGM-040", message="check 缺少目标：需要 --target（exec 可用 --argv '<JSON 字符串数组>'）",
                       fix="例：--action read --target inputs/a.txt；--action exec --argv '[\"python\",\"tools/x.py\"]'；--action network --target 127.0.0.1:11434")
    try:
        decision = engine.check_permission(_root(args), args.plugin, action, raw, at=getattr(args, "at", None),
                                          by=getattr(args, "by", None) or "cli", record=True)
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    if decision["decision"] != "allow":
        raise AppError("NF-PLGM-020", message=decision["reason"], fix=decision["fix"], result=decision)
    return Outcome(result=decision, human=_decision_human(decision))


def _audit_human(body: dict, single: bool) -> str:
    lines = []
    if single and body["count"] == 1:
        r = body["records"][0]
        lines.append("audit record #%d · decision=%s · plugin=%s · action=%s · target=%s" % (r["seq"], r["decision"], r["plugin_id"], r["action"], r["target"]))
        lines.append("  matched_rule=%s · reason_code=%s · at=%s · by=%s" % (r["matched_rule"], r["reason_code"], r["at"], r["by"]))
        lines.append("  reason: %s" % r["reason"])
        if r["fix"]:
            lines.append("  fix: %s" % r["fix"])
        lines.append("  prev_digest=%s" % r["prev_digest"])
        lines.append("  record_digest=%s" % r["record_digest"])
        lines.append("  decision_digest=%s" % r["decision_digest"])
        return "\n".join(lines)
    lines.append("plugin audit @ %s · total=%d shown=%d truncated=%s · head_digest=%s · audit_digest=%s" % (
        body["root"], body["total"], body["count"], "true" if body["truncated"] else "false", body["head_digest"], body["audit_digest"]))
    for r in body["records"]:
        lines.append("  #%d %-5s %-7s %-20s target=%s rule=%s reason_code=%s at=%s" % (
            r["seq"], r["decision"], r["action"], r["plugin_id"], r["target"], r["matched_rule"], r["reason_code"], r["at"]))
        lines.append("       reason: %s" % r["reason"])
        if r["decision"] == "deny" and r["fix"]:
            lines.append("       fix: %s" % r["fix"])
        lines.append("       prev=%s record_digest=%s" % (r["prev_digest"][:16], r["record_digest"][:16]))
    if not body["records"]:
        lines.append("  (无审计记录；check --confirm 的 allow/deny 判定都会追加到 plugin-audit/events.jsonl)")
    return "\n".join(lines)


def cmd_audit(args) -> Outcome:
    try:
        body = engine.audit_records(_root(args), plugin=getattr(args, "plugin", None), action=getattr(args, "action", None),
                                   decision=getattr(args, "decision", None), seq=getattr(args, "seq", None),
                                   limit=getattr(args, "limit", 0), offset=getattr(args, "offset", 0))
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human=_audit_human(body, single=getattr(args, "seq", None) is not None))


def cmd_verify(args) -> Outcome:
    try:
        report = engine.verify_audit(_root(args))
    except engine.PluginPermissionError as exc:
        raise _convert(exc) from exc
    if not report["ok"]:
        first = report["issues"][0] if report["issues"] else {}
        raise AppError("NF-PLGM-030",
                       message="审计链校验失败（tamper/断链/坏记录）：issues=%d；首错 line=%s %s [%s]：%s" % (
                           len(report["issues"]), first.get("line"), first.get("seq"), first.get("code"), first.get("message")),
                       fix="按 report.issues 的 line/seq/code/path/message/fix 从可信备份恢复 plugin-audit/events.jsonl；审计只追加不可改",
                       path=first.get("path"), result=report)
    lines = ["plugin audit verify OK · records=%d · head_digest=%s · verify_digest=%s" % (
        report["records"], report["head_digest"], report["verify_digest"]),
        "  schema=nf-plugin-audit-verify/1 · ok=true · issues=0"]
    return Outcome(result=report, human="\n".join(lines))
