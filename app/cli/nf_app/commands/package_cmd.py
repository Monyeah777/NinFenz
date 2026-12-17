"""V6-20 离线包源 CLI：nf package source list/show · installed · show · verify · install · upgrade · uninstall · audit。

只读面（source list/show、installed、show、verify、audit）走 side_effect=none 的 core op；
写面（install/upgrade/uninstall）必须 --confirm，走 fs_write + capability edit + consent 的 core op；
全程只读本地 folder/zip/installed，无 URL 抓取/网络。CLI/MCP/Studio 共享同一 core 结果与 digest。
"""

from __future__ import annotations

from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _root(args):
    from . import order_cmd

    return order_cmd._root(args)


def _trust(req: dict, args) -> dict:
    tr = getattr(args, "trust_root", None)
    if tr:
        req["trust_path"] = str(tr)
    return req


def _sig_text(sig: dict) -> str:
    sig = sig or {}
    signer = sig.get("signer") or "-"
    fp = sig.get("fingerprint")
    return "signature=%s signer=%s fingerprint=%s" % (
        sig.get("status", "unknown"), signer, (fp[:16] + "…") if fp else "-")


def _pkg_line(p: dict) -> str:
    extra = ""
    if p.get("origin") != "source":
        extra += " origin=%s" % p.get("origin")
    if p.get("install_id"):
        extra += " install_id=%s" % p.get("install_id")
    iv = p.get("installed_versions") or []
    if iv:
        extra += " installed=[%s]" % ",".join(iv)
    if p.get("upgrade_available"):
        extra += " UPGRADE_AVAILABLE"
    return "- %s@%s [%s] release=%s digest=%s tree=%s src=%s valid=%s installable=%s %s%s" % (
        p.get("id"), p.get("version"), p.get("kind"), p.get("release_version"),
        (p.get("digest") or "")[:16], (p.get("tree_digest") or "")[:16], p.get("source_path"),
        p.get("valid"), p.get("installable"), _sig_text(p.get("signature") or {}), extra)


def _detail_text(d: dict) -> str:
    if not d.get("found"):
        return "未找到包（context=%s）。用 nf package source list <源> 或 nf package installed 查看可用 id/version。" % d.get("context")
    pkg = d.get("package") or {}
    src = d.get("source") or {}
    lines = [
        "%s@%s [%s] release=%s digest=%s tree=%s" % (
            pkg.get("id"), pkg.get("version"), pkg.get("kind"), pkg.get("release_version"),
            pkg.get("digest"), pkg.get("tree_digest")),
        "title=%s · license=%s · created_at=%s" % (pkg.get("title"), pkg.get("license"), pkg.get("created_at")),
        "source: kind=%s location=%s digest=%s source_path=%s" % (
            src.get("kind"), src.get("location"), src.get("digest"), d.get("source_path")),
        "valid=%s installable=%s installed_versions=%s upgrade_available=%s" % (
            d.get("valid"), d.get("installable"), d.get("installed_versions"), d.get("upgrade_available")),
        _sig_text(d.get("signature") or {}),
    ]
    reqs = pkg.get("requires") or []
    if reqs:
        lines.append("requires: " + ", ".join("%s>=%s" % (r.get("id"), r.get("min")) for r in reqs))
    files = d.get("files") or []
    lines.append("files (%d):" % len(files))
    for f in files:
        lines.append("  · %s  %s  %s bytes" % (f.get("path"), f.get("sha256"), f.get("size")))
    for i in d.get("issues") or []:
        lines.append("  ! %s %s: %s → %s" % (i.get("code"), i.get("path"), i.get("message"), i.get("fix")))
    return "\n".join(lines)


def cmd_source_list(args) -> Outcome:
    req: dict[str, Any] = {"source": args.source}
    _trust(req, args)
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("package-source-list", req)
    src = res.get("source") or {}
    lines = [
        "离线包源 [%s] %s · packages=%d · invalid=%d" % (
            src.get("kind"), src.get("location"), len(res.get("packages") or []), len(res.get("invalid") or [])),
        "source_digest=%s · trust_root_digest=%s" % (res.get("source_digest"), src.get("trust_root_digest")),
    ]
    for p in res.get("packages") or []:
        lines.append(_pkg_line(p))
    if not res.get("packages"):
        lines.append("（没有可列出的包：folder/zip 内需要 nf-package.json）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s: %s" % (inv.get("source_path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_source_show(args) -> Outcome:
    req: dict[str, Any] = {"source": args.source, "id": args.id}
    _trust(req, args)
    if getattr(args, "version", None):
        req["version"] = args.version
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("package-source-show", req)
    return Outcome(result=res, human=_detail_text(res))


def _installed_line(i: dict) -> str:
    sig = _sig_text(i.get("signature") or {})
    return "- %s@%s [%s] state=%s origin=%s managed=%s id=%s digest=%s src=%s %s path=%s" % (
        i.get("id"), i.get("version"), i.get("kind"), i.get("state"), i.get("origin"),
        i.get("managed"), i.get("install_id"), (i.get("digest") or "")[:16], i.get("source", {}).get("kind"),
        sig, i.get("path"))


def cmd_installed(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    _trust(req, args)
    if getattr(args, "source", None):
        req["source"] = args.source
    res = core.call_ok("package-installed-list", req)
    lines = ["已装包（root=%s）· count=%d · generated_at=%s" % (
        res.get("root"), len(res.get("installed") or []), res.get("generated_at"))]
    for i in res.get("installed") or []:
        lines.append(_installed_line(i))
    if not res.get("installed"):
        lines.append("（没有已装包）")
    ups = res.get("upgrades") or []
    if ups:
        lines.append("可升级（只提示，不自动安装；显式 nf package upgrade <id> --source <源> --confirm）：")
        for u in ups:
            lines.append("  ↑ %s %s → %s (release=%s) digest=%s installable=%s signature=%s" % (
                u.get("id"), u.get("from_version"), u.get("to_version"), u.get("release_version"),
                (u.get("to_digest") or "")[:16], u.get("installable"), u.get("signature_status")))
    for inv in res.get("invalid") or []:
        lines.append("  ! %s: %s" % (inv.get("source_path"), inv.get("message")))
    lines.append("旧单与旧锁不变；新版本只在新装/显式换锁后使用（nf lock change）。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    _trust(req, args)
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("package-installed-show", req)
    human = _detail_text(res)
    rec = res.get("record")
    if rec:
        human += "\nrecord: id=%s state=%s install_digest=%s installed_at=%s by=%s" % (
            rec.get("id"), (rec.get("installed") or {}).get("state"), rec.get("install_digest"),
            (rec.get("installed") or {}).get("at"), (rec.get("installed") or {}).get("by"))
    return Outcome(result=res, human=human)


def cmd_verify(args) -> Outcome:
    req: dict[str, Any] = {"id": args.id}
    _trust(req, args)
    if getattr(args, "version", None):
        req["version"] = args.version
    if getattr(args, "at", None):
        req["at"] = args.at
    src = getattr(args, "source", None)
    if src:
        req["source"] = src
        if getattr(args, "root", None):
            req["root"] = str(_root(args))
    else:
        req["root"] = str(_root(args))
    res = core.call_ok("package-verify", req)
    ch = res.get("checks") or {}
    lines = [
        "验包 %s@%s target=%s · verdict=%s · ok=%s" % (
            res.get("id"), res.get("version"), res.get("target"), res.get("verdict"), res.get("ok")),
        "digest=%s tree=%s" % (res.get("digest"), res.get("tree_digest")),
        "checks: manifest=%s files=%s tree=%s record=%s signature=%s" % (
            ch.get("manifest"), ch.get("files"), ch.get("tree"), ch.get("record"), ch.get("signature")),
        _sig_text(res.get("signature") or {}),
    ]
    for i in res.get("issues") or []:
        lines.append("  ! %s %s: %s → %s" % (i.get("code"), i.get("path"), i.get("message"), i.get("fix")))
    return Outcome(result=res, human="\n".join(lines))


def _op_text(res: dict) -> str:
    action = res.get("action")
    rec = res.get("record") or {}
    lines = []
    if action == "install":
        if res.get("already"):
            lines.append("已安装 %s@%s（幂等：同 id/version/digest 已存在，无新写入）" % (res.get("id"), res.get("version")))
        else:
            lines.append("已安装 %s@%s → %s（%s）" % (
                res.get("id"), res.get("version"), (rec.get("installed") or {}).get("path"), rec.get("id")))
    elif action == "upgrade":
        lines.append("已显式升级 %s %s → %s；旧版本保留在安装库（state=upgraded），旧单/旧锁不变" % (
            res.get("id"), res.get("from_version"), res.get("version")))
    elif action == "uninstall":
        rem = res.get("removed") or {}
        lines.append("已卸载 %s@%s：只删除该安装记录 %s 与它自己的文件（%d 个）；其它已装内容未动" % (
            res.get("id"), res.get("version"), rem.get("record_path"), len(rem.get("files") or [])))
    adv = res.get("lock_advisory") or {}
    if not adv.get("changed"):
        lines.append("lock_advisory: changed=false · " + str(adv.get("message")))
    if res.get("local_repo"):
        lines.append("local_repo=%s（派生视图，供 nf combine workbench catalog --repo 消费）" % res.get("local_repo"))
    deps = res.get("dependents") or []
    if deps:
        lines.append("依赖者：" + ", ".join("%s@%s" % (d.get("id"), d.get("version")) for d in deps))
    for w in res.get("warnings") or []:
        lines.append("  warn %s: %s → %s" % (w.get("code"), w.get("message"), w.get("fix")))
    audit = res.get("audit") or {}
    if audit:
        lines.append("audit event_digest=%s at=%s by=%s" % (audit.get("event_digest"), audit.get("at"), audit.get("by")))
    return "\n".join(lines)


def _write_req(args) -> dict:
    req: dict[str, Any] = {"root": str(_root(args)), "confirm": bool(getattr(args, "confirm", False))}
    _trust(req, args)
    for key in ("at", "by", "repo"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    return req


def cmd_install(args) -> Outcome:
    req = _write_req(args)
    req["source"] = args.source
    req["id"] = args.id
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("package-install", req)
    return Outcome(result=res, human=_op_text(res))


def cmd_upgrade(args) -> Outcome:
    req = _write_req(args)
    req["id"] = args.id
    req["source"] = args.source
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("package-upgrade", req)
    return Outcome(result=res, human=_op_text(res))


def cmd_uninstall(args) -> Outcome:
    req = _write_req(args)
    req["id"] = args.id
    if getattr(args, "version", None):
        req["version"] = args.version
    if getattr(args, "ack_dependents", False):
        req["ack_dependents"] = True
    res = core.call_ok("package-uninstall", req)
    return Outcome(result=res, human=_op_text(res))


def cmd_audit(args) -> Outcome:
    res = core.call_ok("package-audit-list", {"root": str(_root(args))})
    lines = ["审计（root=%s）· events=%d" % (res.get("root"), res.get("count", 0))]
    for ev in res.get("events") or []:
        pkg = ev.get("package") or {}
        lines.append("- %s %s %s@%s digest=%s event_digest=%s at=%s by=%s signature=%s" % (
            ev.get("action"), ev.get("install_id"), pkg.get("id"), pkg.get("version"),
            (pkg.get("digest") or "")[:16], ev.get("event_digest"), ev.get("at"), ev.get("by"),
            (ev.get("signature") or {}).get("status")))
    return Outcome(result=res, human="\n".join(lines))
