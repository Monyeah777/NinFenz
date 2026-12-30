"""V7-77 plugin-lifecycle CLI：nf plugin-lifecycle install|enable|disable|upgrade|ack|rollback|uninstall|show|list|history|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import plugin_lifecycle as pl
from .. import plugin_port_provider as ppp
from ..errors import AppError
from .common import Outcome

NL = chr(10)


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _bundles(args):
    return getattr(args, "bundles", None)


def _expect(args):
    return getattr(args, "expect_digest", None)


def _b(flag) -> str:
    return "true" if flag else "false"


def _render_action(r: dict) -> str:
    lines = [
        "plugin-lifecycle " + r["action"] + ": " + r["id"] + " changed=" + _b(r["changed"])
        + " already=" + _b(r["already"]) + " written=" + _b(r["written"]),
        "  state: " + str(r["from"]) + " -> " + r["to"] + "（status=" + r["status"] + "）",
        "  version: " + str(r["from_version"]) + " -> " + str(r["to_version"])
        + " active_version=" + str(r["active_version"]),
        "  reason: " + r["reason"] + "（by " + r["by"] + " at " + r["at"] + "）",
        "  config_preserved=" + _b(r["config_preserved"]) + " config_digest=" + r["config_digest"],
    ]
    notice = r.get("permission_notice")
    if notice:
        lines.append("  权限提醒: added=" + str(notice["added"]) + " removed=" + str(notice["removed"])
                     + " status=" + notice["status"])
        lines.append("  " + notice["message"])
    delta = r.get("permission_delta")
    if delta:
        lines.append("  permission_delta: added=" + str(delta["added"]) + " removed=" + str(delta["removed"])
                     + " changed=" + _b(delta["changed"]))
    pending = r.get("pending_upgrade")
    if pending:
        lines.append("  pending_upgrade: " + pending["from_version"] + " -> " + pending["to_version"]
                     + " added=" + str(pending["added"]) + " removed=" + str(pending["removed"])
                     + "（尚未生效；需人类 ack --confirm --by --reason）")
    tomb = r.get("tombstone")
    if tomb:
        lines.append("  tombstone: previous_status=" + tomb["previous_status"] + " previous_version="
                     + str(tomb["previous_version"]) + " reason=" + tomb["reason"] + " by=" + tomb["by"]
                     + " at=" + tomb["at"])
    lines.append("  consent: permissions=" + str(r["consent"]["permissions"]) + " granted_by="
                 + r["consent"]["granted_by"] + " granted_at=" + r["consent"]["granted_at"])
    lines.append("  history_count=" + str(r["history_count"]) + " record_digest=" + r["record_digest"])
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_show(r: dict) -> str:
    p = r["plugin"]
    lines = [
        "plugin-lifecycle show: " + p["id"] + " status=" + p["status"] + " active_version="
        + str(p["active_version"]),
        "  config_digest=" + p["config_digest"] + " history_count=" + str(len(p["history"]))
        + " versions=" + str([v["version"] for v in p["versions"]]),
        "  consent: permissions=" + str(p["consent"]["permissions"]) + " granted_by="
        + p["consent"]["granted_by"] + " granted_at=" + p["consent"]["granted_at"],
    ]
    if p["pending_upgrade"]:
        pend = p["pending_upgrade"]
        lines.append("  pending_upgrade: " + pend["from_version"] + " -> " + pend["to_version"]
                     + " added=" + str(pend["added"]) + " removed=" + str(pend["removed"]))
    if p["tombstone"]:
        lines.append("  tombstone: " + p["tombstone"]["reason"] + "（by " + p["tombstone"]["by"] + " at "
                     + p["tombstone"]["at"] + "）")
    lines.append("  record_digest=" + p["record_digest"])
    lines.append("show_digest: " + r["show_digest"])
    return NL.join(lines)


def _render_list(r: dict) -> str:
    lines = ["plugin-lifecycle list: count=" + str(r["count"])]
    for p in r["plugins"]:
        extra = ""
        if p["pending_to_version"]:
            extra = " pending_to=" + p["pending_to_version"]
        lines.append("  " + p["id"] + " status=" + p["status"] + " active_version="
                     + str(p["active_version"]) + extra + " history_count=" + str(p["history_count"])
                     + " record_digest=" + p["record_digest"])
    lines.append("list_digest: " + r["list_digest"])
    return NL.join(lines)


def _render_history(r: dict) -> str:
    lines = ["plugin-lifecycle history: " + r["id"] + " status=" + r["status"] + " active_version="
             + str(r["active_version"]) + " count=" + str(r["count"])]
    for e in r["history"]:
        delta = ""
        if e["permission_delta"]:
            d = e["permission_delta"]
            delta = " delta(+%s/-%s)" % (d["added"], d["removed"])
        lines.append("  #" + str(e["seq"]) + " " + e["at"] + " " + e["action"] + ": "
                     + str(e["from"]) + " -> " + e["to"] + " version " + str(e["from_version"]) + " -> "
                     + str(e["to_version"]) + " by=" + e["by"] + " reason=" + e["reason"] + delta)
    lines.append("  record_digest=" + r["record_digest"])
    lines.append("history_digest: " + r["history_digest"])
    return NL.join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = [
        "plugin-lifecycle verify: " + r["id"] + " state=" + r["state"] + " verified=" + _b(r["verified"])
        + " scope=" + r["scope"],
        "counts: issues=" + str(c["issues"]) + " invalid=" + str(c["invalid"]) + " stale=" + str(c["stale"])
        + " versions=" + str(c["versions"]) + " history=" + str(c["history"]),
        "issues:",
    ]
    for i in r["issues"]:
        lines.append("  - [" + i["kind"] + "] " + i["code"] + ": " + i["message"] + " (" + i["path"] + ")")
    lines.append("verify_digest: " + r["verify_digest"])
    return NL.join(lines)


def cmd_install(args) -> Outcome:
    rec = pl.install(_root(args), getattr(args, "id"), version=getattr(args, "version", None),
                     bundles=_bundles(args), config_file=getattr(args, "config", None),
                     config_json=getattr(args, "config_json", None), by=getattr(args, "by", None),
                     reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                     expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_enable(args) -> Outcome:
    rec = pl.enable(_root(args), getattr(args, "id"), bundles=_bundles(args), by=getattr(args, "by", None),
                    reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                    expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_disable(args) -> Outcome:
    rec = pl.disable(_root(args), getattr(args, "id"), bundles=_bundles(args), by=getattr(args, "by", None),
                     reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                     expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_upgrade(args) -> Outcome:
    rec = pl.upgrade(_root(args), getattr(args, "id"), getattr(args, "to"), bundles=_bundles(args),
                     by=getattr(args, "by", None), reason=getattr(args, "reason", None),
                     at=getattr(args, "at", None), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_ack(args) -> Outcome:
    rec = pl.ack(_root(args), getattr(args, "id"), confirm=bool(getattr(args, "confirm", False)),
                 by=getattr(args, "by", None), reason=getattr(args, "reason", None),
                 bundles=_bundles(args), at=getattr(args, "at", None), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_rollback(args) -> Outcome:
    rec = pl.rollback(_root(args), getattr(args, "id"), to_version=getattr(args, "to", None),
                      bundles=_bundles(args), by=getattr(args, "by", None),
                      reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                      expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_uninstall(args) -> Outcome:
    rec = pl.uninstall(_root(args), getattr(args, "id"), confirm=bool(getattr(args, "confirm", False)),
                       by=getattr(args, "by", None), reason=getattr(args, "reason", None),
                       bundles=_bundles(args), at=getattr(args, "at", None), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_action(rec))


def cmd_show(args) -> Outcome:
    rec = pl.show(_root(args), getattr(args, "id"), bundles=_bundles(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_show(rec))


def cmd_list(args) -> Outcome:
    rec = pl.list_plugins(_root(args), bundles=_bundles(args))
    return Outcome(result=rec, human=_render_list(rec))


def cmd_history(args) -> Outcome:
    rec = pl.history(_root(args), getattr(args, "id"), bundles=_bundles(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_history(rec))


def cmd_verify(args) -> Outcome:
    rec = pl.verify(_root(args), getattr(args, "id"), bundles=_bundles(args), expect_digest=_expect(args))
    return Outcome(result=rec, human=_render_verify(rec))


def _render_providers(r: dict) -> str:
    lines = ["plugin providers: count=%d unported=%d invalid=%d" % (
        len(r.get("providers") or []), len(r.get("unported") or []), len(r.get("invalid") or []))]
    for provider in r.get("providers") or []:
        lines.append("  %s kind=%s availability=%s side_effect=%s" % (
            provider.get("id"), provider.get("kind"), provider.get("availability"), provider.get("side_effect")))
    for pid in r.get("unported") or []:
        lines.append("  unported: %s（无 ports 声明）" % pid)
    return NL.join(lines)


def cmd_providers(args) -> Outcome:
    raw = getattr(args, "granted_permissions", None)
    granted = None if raw is None else [x.strip() for x in raw.split(",") if x.strip()]
    rec = ppp.installed_providers(_root(args), bundles=_bundles(args), granted_permissions=granted)
    return Outcome(result=rec, human=_render_providers(rec))


def cmd_port_exec(args) -> Outcome:
    """Route to one installed plugin provider, execute the sandbox and optionally reenter a candidate."""
    from .. import core, plugin_port_asset, plugin_port_invoke, plugin_sandbox
    root = _root(args)
    bundles = _bundles(args)
    raw_granted = getattr(args, "granted_permissions", None)
    granted = None if raw_granted is None else [x.strip() for x in raw_granted.split(",") if x.strip()]
    listing = ppp.installed_providers(root, bundles=bundles, granted_permissions=granted)
    plugin_id = getattr(args, "plugin_id")
    provider = next((p for p in listing["providers"]
                     if (p.get("adapter") or {}).get("plugin_id") == plugin_id), None)
    if provider is None:
        raise AppError("NF-PTR-022", message="已安装且启用、声明了 ports 的插件中找不到: " + str(plugin_id),
                       fix="检查 nf plugin-lifecycle providers；确认插件已安装/启用且该版本有 ports")
    manifest_path = pl.bundle_file(pl.resolve_bundles(bundles), plugin_id, provider["version"])
    try:
        manifest = pl.loads_strict(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AppError("NF-PTR-022", message="插件 bundle manifest 不可读: " + str(exc)) from exc
    contract = getattr(args, "contract")
    available_raw = getattr(args, "available", None)
    requirement = {"contract": contract, "allow_write": True}
    available = [x.strip() for x in available_raw.split(",") if x.strip()] if available_raw else []
    if available:
        requirement["available"] = available
    env = core.call("port-route", {"requirements": [requirement], "providers": [provider]})
    if not env.get("ok"):
        err = env.get("error") or {}
        raise AppError("NF-PTR-020", message="port-route 调用失败: " + str(err.get("message", "unknown")))
    plan = env.get("result")
    if not isinstance(plan, dict) or plan.get("routable") is not True:
        raise AppError("NF-PTR-021", message="插件 %s 不能满足 contract %s（或缺 requires/权限）" % (plugin_id, contract),
                       fix="检查 --contract / --available / --granted-permissions 与插件 ports", result=plan)
    selected = plugin_port_invoke.selected_plugin_contract(plan, manifest, granted_permissions=granted)
    if not selected.get("ok"):
        raise AppError("NF-PTR-022", message=str(selected.get("message")),
                       fix="检查插件 ports 与路由选择结果")
    try:
        request = plugin_sandbox._load_request_arg(getattr(args, "request"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise AppError("NF-E-003", message="插件请求 JSON 非法: " + str(exc)) from exc
    record = plugin_sandbox.run_plugin(getattr(args, "plugin_dir"), request,
                                       consent=bool(getattr(args, "consent", False)), root=root)
    reentry = None
    if record.get("status") == "ok" and getattr(args, "reenter_asset", False):
        asset = plugin_port_asset.candidate_from_record(manifest, record, selected["contract"])
        reentry = core.call_ok("asset-ledger-propose", {"root": str(root), "asset": asset})
    result = {"schema": "nf-plugin-port-exec/1", "plugin_id": plugin_id,
              "provider_id": provider["id"], "contract": selected["contract"],
              "route_plan_digest": plan.get("plan_digest"), "record": record, "reentry": reentry}
    lines = ["plugin port-exec: " + provider["id"] + " contract=" + selected["contract"],
             "  record status=" + str(record.get("status")),
             "  reentry=" + (str(reentry.get("id")) if isinstance(reentry, dict) else "none")]
    return Outcome(result=result, human=NL.join(lines))
