"""V7-22 人话日志 CLI：nf human-log show|export|verify|list（纯 Python）。

show 只读生成 nf-human-log/1 并默认输出人话（--expand 展开技术细节；--copy 仅 copy_text）；
export 写诊断包到数据根之外的新目录/.zip（必须 --confirm + 显式 --out，不覆盖、不改源）；
verify 支持 live 来源 id / 快照 .json / --pack 目录或 zip（tamper/stale fail-closed）；
list 只读列可用真实来源（orders + debug-sessions）。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import human_log as hl
from ..errors import AppError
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


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = hl.show_human_log(root, getattr(args, "target", None), kinds=getattr(args, "kind", None),
                            limit=getattr(args, "limit", None), expand=bool(getattr(args, "expand", False)))
    if getattr(args, "copy", False):
        human = res["document"]["copy_text"]
    else:
        human = hl.render_show_human(res)
    return Outcome(result=res, human=human)


def cmd_export(args) -> Outcome:
    root = _root(args)
    res = hl.export_human_log(root, getattr(args, "target", None), getattr(args, "out", None),
                              kinds=getattr(args, "kind", None), limit=getattr(args, "limit", None),
                              confirm=bool(getattr(args, "confirm", False)),
                              with_source_summary=bool(getattr(args, "with_source_summary", False)))
    lines = [
        "export 人话日志诊断包 · " + res["id"] + " · pack_id=" + res["pack_id"] + " · format=" + res["format"],
        "out: " + res["out"],
        "manifest_digest=" + res["manifest_digest"] + " · human_log_digest=" + res["human_log_digest"],
        "files: " + ", ".join(f["path"] + "(" + f["role"] + "," + str(f["bytes"]) + "B," + f["sha256"][:12] + "…)" for f in res["files"]),
        "entries=" + str(res["entry_count"]) + " · redactions=" + str(res["redaction_count"]) + " · verified=" + str(res["verified"]).lower(),
        "verify --pack " + res["out"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    target = getattr(args, "target", None)
    file_path = getattr(args, "file", None)
    pack = getattr(args, "pack", None)
    given = [x for x in (target, file_path, pack) if x]
    if len(given) != 1:
        raise AppError("NF-HL-001", message="verify 需要且只能给一个目标：来源 id、快照 --file <log.json> 或 --pack <目录|zip>",
                       fix="例如 nf human-log verify po_... | verify --file log.json | verify --pack ./hl-pack", path="$.target")
    kinds = getattr(args, "kind", None)
    limit = getattr(args, "limit", None)
    if pack:
        if kinds or limit is not None:
            raise AppError("NF-HL-001", message="verify --pack 不接受 --kind/--limit（包内记录自带 filter）",
                           fix="去掉过滤参数", path="$.kind")
        res = hl.verify_pack(pack)
    elif file_path:
        if kinds or limit is not None:
            raise AppError("NF-HL-001", message="verify --file 不接受 --kind/--limit（快照自带 filter）",
                           fix="去掉过滤参数；要按 kind/limit 校验来源请对来源 id 做 live verify", path="$.kind")
        res = hl.verify_snapshot(root, file_path)
    elif target and (str(target).lower().endswith(".json") or Path(str(target)).expanduser().is_file()):
        if kinds or limit is not None:
            raise AppError("NF-HL-001", message="verify <快照.json> 不接受 --kind/--limit（快照自带 filter）",
                           fix="去掉过滤参数", path="$.kind")
        res = hl.verify_snapshot(root, target)
    else:
        res = hl.verify_live(root, target, kinds=kinds, limit=limit)
    lines = [
        "verify 人话日志 · verified=" + str(res["verified"]).lower() + " · mode=" + res["mode"] + " · id=" + res["id"],
        "checks: " + ", ".join(k + "=" + str(v).lower() for k, v in res["checks"].items()),
        "human_log_digest=" + res["human_log_digest"] + " · source_digest=" + res["source_digest"],
        "entries=" + str(res["entries_checked"]) + " · refs_checked=" + str(res["refs_checked"])
        + " · redactions=" + str(res["redaction_count"]) + " · verify_digest=" + res["verify_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = hl.list_sources(root)
    lines = ["人话日志可用来源 · " + str(res["count"]) + " 个 · list_digest=" + res["list_digest"] + "（只读零写）"]
    for o in res["orders"]:
        lines.append("  order " + o["id"] + " · " + (o["title"] or "（标题未记录）"))
    for s in res["sessions"]:
        lines.append("  debug-session " + s["id"] + " · status=" + str(s["status"]))
    if not res["count"]:
        lines.append("  （空：未找到 orders/po_*.json 或 debug-sessions/dbg_*.json）")
    return Outcome(result=res, human="\n".join(lines))
