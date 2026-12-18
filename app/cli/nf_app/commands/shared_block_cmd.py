"""V7-24 跨文档共享块 CLI（nf shared-block create|update|show|list|use|refs|resolve|notify|notifications|notification|verify）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import shared_block as sb
from .common import Outcome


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


def _target_text(t: dict) -> str:
    return t["kind"] + ":" + t["id"] + " @ " + t["path"] + "#" + (t["pointer"] or "")


def cmd_create(args) -> Outcome:
    root = _root(args)
    doc = sb.read_input_json(getattr(args, "file", None), what="--file")
    res = sb.create_block(root, doc, by=getattr(args, "by", None), at=getattr(args, "at", None))
    b = res["block"]
    lines = [
        ("已存在（幂等）：" if res["already"] else "已创建 ") + "共享块 " + b["id"] + " · " + b["title"]
        + " · revision " + str(b["revision"]),
        "path: " + res["path"] + " · block_digest=" + res["block_digest"],
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
        "next: nf shared-block use " + b["id"] + " --confirm ... 登记文档/订单引用；nf shared-block refs " + b["id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_update(args) -> Outcome:
    root = _root(args)
    patch = sb.read_input_json(getattr(args, "file", None), what="--file")
    res = sb.update_block(root, getattr(args, "target", None), patch, revision=getattr(args, "revision", None),
                          confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                          at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    b = res["block"]
    lines = [
        ("无变化（幂等）：" if res["already"] else "已更新 ") + "共享块 " + b["id"] + " · " + b["title"]
        + " · revision " + str(res["revision"]) + "（旧 revision " + str(res["previous_revision"]) + " 保留）",
        "path: " + res["path"] + " · block_digest=" + res["block_digest"],
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower()
        + " · latest_use_ids=" + (",".join(res["latest_use_ids"]) or "（无）")
        + " · pinned_use_ids=" + (",".join(res["pinned_use_ids"]) or "（无）"),
        "旧版本文件 shared-blocks/versions/" + b["id"] + "/v1..v" + str(res["revision"]) + ".json 保留；目标文档/订单未改",
        "next: nf shared-block notify " + b["id"] + " --confirm（生成变更通知/影响列表）；nf shared-block refs " + b["id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = sb.show_block(root, getattr(args, "target", None), revision=getattr(args, "revision", None))
    b = res["block"]
    lines = [
        "共享块 " + b["id"] + " · " + b["title"] + " · revision " + str(b["revision"])
        + "（当前 " + str(res["current_revision"]) + "；请求 " + str(res["requested_revision"]) + "）",
        "digest=" + b["digest"],
        "body:",
        b["body"],
        "history: " + "; ".join(
            "v" + str(h["revision"]) + " by=" + h["by"] + " at=" + h["at"] + " changed=" + ",".join(h["changed"])
            + (" reason=" + h["reason"] if h["reason"] else "") for h in res["history"]),
        "versions: " + ", ".join("v" + str(v["revision"]) + (("=" + v["digest"][:12] + "…") if v["current"] else "")
                                  for v in res["versions"]),
        "uses: latest=" + str(res["use_count"]["latest"]) + " pinned=" + str(res["use_count"]["pinned"]),
        "show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = sb.list_blocks(root)
    lines = ["共享块库 · " + str(res["count"]) + " 块 · invalid=" + str(res["invalid_count"])
             + " · list_digest=" + res["list_digest"] + "（只读零写）"]
    for b in res["blocks"]:
        lines.append("  " + b["id"] + " · " + b["title"] + " · rev " + str(b["revision"])
                     + " · uses=" + str(b["use_count"]) + " (latest=" + str(b["latest_count"])
                     + ", pinned=" + str(b["pinned_count"]) + ") · notifications=" + str(b["notification_count"]))
    for bad in res["invalid"]:
        lines.append("  invalid " + bad["file"] + " · " + bad["code"] + " · " + bad["message"])
    if not res["count"] and not res["invalid_count"]:
        lines.append("  （空）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_use(args) -> Outcome:
    root = _root(args)
    res = sb.use_block(root, getattr(args, "target", None), mode=getattr(args, "mode", "latest"),
                       revision=getattr(args, "revision", None), kind=getattr(args, "kind", None),
                       target_id=getattr(args, "target_id", None), path=getattr(args, "path", None),
                       pointer=getattr(args, "pointer", None), use_id=getattr(args, "use_id", None),
                       confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                       at=getattr(args, "at", None))
    u = res["use"]
    r = res["resolved"]
    lines = [
        "已登记 use " + u["id"] + " · mode=" + u["mode"]
        + (" · pinned_revision=" + str(u["pinned_revision"]) if u["mode"] == "pinned" else ""),
        "block: " + u["block_id"] + " · target: " + _target_text(u["target"]) + "（目标文件真实定位校验通过）",
        "resolved: revision " + str(r["revision"]) + " · digest=" + r["digest"] + " · title=" + r["title"],
        "use_digest=" + u["use_digest"] + " · path=" + res["path"] + " · created_by=" + u["created_by"]
        + " · at=" + u["at"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_refs(args) -> Outcome:
    root = _root(args)
    res = sb.refs_block(root, getattr(args, "target", None))
    b = res["block"]
    lines = ["共享块引用方 " + b["id"] + " · " + b["title"] + " · 当前 revision " + str(b["revision"])
             + " · digest=" + b["digest"],
             "count=" + str(res["count"]) + " · latest=" + str(res["latest_count"])
             + " · pinned=" + str(res["pinned_count"])]
    for u in res["uses"]:
        lines.append("  " + u["use_id"] + " · mode=" + u["mode"]
                     + (" → pinned rev " + str(u["pinned_revision"]) if u["mode"] == "pinned" else "")
                     + " · 解析 revision " + str(u["resolved_revision"])
                     + (" (=最新)" if u["is_current"] else " (旧版)")
                     + " · " + _target_text(u["target"]) + " · by=" + u["created_by"])
    cov = res["notification_coverage"]
    lines.append("通知覆盖: revision " + str(cov["revision"]) + " · notified=" + str(cov["notified"]).lower()
                 + (" · notification=" + cov["notification_id"] if cov["notification_id"] else ""))
    lines.append("refs_digest=" + res["refs_digest"] + "（只读零写；一处改后由 refs 看各引用方当前解析版本）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_resolve(args) -> Outcome:
    root = _root(args)
    res = sb.resolve_use(root, getattr(args, "use_id", None))
    u = res["use"]
    r = res["resolved"]
    lines = [
        "resolve use " + u["id"] + " · mode=" + u["mode"] + " · block=" + u["block_id"],
        "resolved revision " + str(r["revision"]) + " · digest=" + r["digest"] + " · is_current="
        + str(r["is_current"]).lower() + " · version_source=" + r["version_source"],
        "title: " + r["title"],
        "body:",
        r["body"],
        "target: " + _target_text(res["target"]) + " · target_digest=" + res["target"]["target_digest"]
        + " · verified=true",
        "resolve_digest=" + res["resolve_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_notify(args) -> Outcome:
    root = _root(args)
    res = sb.notify_block(root, getattr(args, "target", None), revision=getattr(args, "revision", None),
                          confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                          at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    n = res["notification"]
    imp = res["impact"]
    lines = [
        ("已存在（幂等）：" if res["already"] else "已生成通知 ") + n["id"] + " · block=" + n["block_id"]
        + " · new_revision=" + str(n["new_revision"]) + ("（previous=" + str(n["previous_revision"]) + "）"
                                                           if n["previous_revision"] is not None else ""),
        "message: " + n["message"],
        "at=" + n["at"] + " · by=" + n["by"] + " · reason=" + str(n["reason"])
        + " · notification_digest=" + n["notification_digest"],
        "affected latest uses (" + str(len(imp["affected"])) + "):",
    ]
    for a in imp["affected"]:
        lines.append("  " + a["use_id"] + " · rev " + str(a["old_revision"]) + " -> " + str(a["new_revision"])
                     + " · " + _target_text(a["target"]) + " · old=" + a["old_digest"][:12] + "… new="
                     + a["new_digest"][:12] + "…")
    if not imp["affected"]:
        lines.append("  （无 latest 引用受本次更新影响）")
    lines.append("unaffected (" + str(len(imp["unaffected"])) + "):")
    for a in imp["unaffected"]:
        lines.append("  " + a["use_id"] + " · mode=" + a["mode"] + " · 保持 revision " + str(a["revision"])
                     + " · digest=" + a["digest"][:12] + "… · " + _target_text(a["target"]))
    if not imp["unaffected"]:
        lines.append("  （无）")
    lines.append("路径=" + res["path"] + " · written=" + str(res["written"]).lower() + " · already="
                 + str(res["already"]).lower() + " · 目标文档/订单未被修改")
    lines.append("notify_digest=" + res["notify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_notifications(args) -> Outcome:
    root = _root(args)
    res = sb.list_notifications(root, getattr(args, "target", None))
    lines = ["共享块通知 · " + str(res["count"]) + " 条" + (" · block=" + res["block_id"] if res["block_id"] else "")]
    for n in res["notifications"]:
        lines.append("  " + n["id"] + " · block=" + n["block_id"] + " rev " + str(n["new_revision"])
                     + " · at=" + n["at"] + " · by=" + n["by"] + " · reason=" + str(n["reason"])
                     + " · affected=" + str(n["affected_count"]) + " · unaffected=" + str(n["unaffected_count"]))
    lines.append("coverage:")
    for c in res["coverage"]:
        lines.append("  " + c["block_id"] + " · revision " + str(c["revision"]) + " · notified="
                     + str(c["notified"]).lower() + (" · " + c["notification_id"] if c["notification_id"] else ""))
    lines.append("list_digest=" + res["list_digest"] + "（只读零写）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_notification(args) -> Outcome:
    root = _root(args)
    res = sb.show_notification(root, getattr(args, "notification_id", None))
    n = res["notification"]
    lines = [
        "通知 " + n["id"] + " · block=" + n["block_id"] + " · new_revision=" + str(n["new_revision"])
        + " · previous=" + str(n["previous_revision"]),
        "message: " + n["message"],
        "at=" + n["at"] + " · by=" + n["by"] + " · reason=" + str(n["reason"]),
        "affected=" + str(len(n["affected"])) + " · unaffected=" + str(len(n["unaffected"]))
        + " · registry_digest=" + n["registry_digest"],
        "checks: " + ", ".join(k + "=" + str(v).lower() for k, v in res["checks"].items()),
        "current_revision=" + str(res["current_revision"]) + " · is_current_revision="
        + str(res["is_current_revision"]).lower() + " · registry_current=" + str(res["registry_current"]).lower()
        + " · coverage_notification_id=" + str(res["coverage_notification_id"]),
        "stale_reasons: " + (", ".join(res["stale_reasons"]) or "（无）"),
        "notification_digest=" + n["notification_digest"] + " · show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = sb.verify(root, getattr(args, "target", None), current=bool(getattr(args, "current", False)))
    lines = [
        "verify 共享块 · verified=" + str(res["verified"]).lower() + " · scope=" + res["scope"]
        + (" · target=" + str(res["target"]) if res["target"] else "") + " · current_required="
        + str(res["current_required"]).lower(),
        "counts: " + ", ".join(k + "=" + str(v) for k, v in res["counts"].items()),
        "checks: " + ", ".join(k + "=" + str(v).lower() for k, v in res["checks"].items()),
    ]
    for u in res["uses"]:
        lines.append("  use " + u["id"] + " · block=" + u["block_id"] + " · mode=" + u["mode"]
                     + " · resolved rev " + str(u["resolved_revision"]) + " · target_verified=true")
    for n in res["notifications"]:
        lines.append("  notification " + n["id"] + " · block=" + n["block_id"] + " · new_revision="
                     + str(n["new_revision"]) + " · is_current_revision=" + str(n["is_current_revision"]).lower())
    for p in res["pending_notifications"]:
        lines.append("  pending notification · block=" + p["block_id"] + " · revision=" + str(p["revision"])
                     + " · registry_digest=" + p["registry_digest"])
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
