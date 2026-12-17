"""V6-19 引用影响面（谁在用）CLI：nf refs who-uses / verify / locate / save。

只读查询走 core reference-impact（同 report_digest）；保存报告是显式写 op（--confirm + capability/consent 闸）；
verify 对已保存报告复算 digest/index，stale 时给出当前重算结果；locate 用 V6-07 地址或 path: locator 定位字段。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from ..io_utils import read_json
from .common import Outcome


def _root(args) -> Path:
    from . import order_cmd

    return order_cmd._root(args)


def _split_target(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    if not raw:
        raise AppError("NF-REF-001", message="target 不能为空", fix="用 <kind>:<id>（如 module:mod-x / asset:pack:key）或 --kind/--id")
    if "=" in raw and ":" not in raw.split("=", 1)[0]:
        kind, ident = raw.split("=", 1)
    else:
        kind, sep, ident = raw.partition(":")
        if not sep:
            raise AppError("NF-REF-001", message="target 需形如 <kind>:<id>：%r" % (raw,), fix="如 module:mod-x、asset:key、template:tpl-x、constraint:A-01（配 --scope）")
    if not kind or not ident:
        raise AppError("NF-REF-001", message="target 需形如 <kind>:<id>：%r" % (raw,), fix="如 module:mod-x / asset:pack:key")
    return kind, ident


def _target(args) -> dict:
    pos = getattr(args, "target", None)
    kind = getattr(args, "kind", None)
    ident = getattr(args, "id", None)
    if pos:
        if kind or ident:
            raise AppError("NF-REF-001", message="target 位置参数与 --kind/--id 只能给一种", fix="只保留一种 target 写法")
        kind, ident = _split_target(pos)
    if not kind:
        raise AppError("NF-REF-001", message="缺 target（<kind>:<id> 或 --kind/--id）", fix="如 nf refs who-uses module:mod-x --root D")
    t: dict[str, Any] = {"kind": kind}
    if ident:
        t["id"] = ident
    for key in ("version", "digest", "scope"):
        val = getattr(args, key, None)
        if val:
            t[key] = val
    return t


def _who_human(rep: dict) -> str:
    t = rep.get("target") or {}
    sm = rep.get("summary") or {}
    head = "%s:%s" % (t.get("kind"), t.get("id"))
    if t.get("version"):
        head += "@" + str(t.get("version"))
    lines = ["谁在用 " + head + " · 受影响对象 %s · 位置 %s · unresolved %s" % (sm.get("affected_objects", 0), sm.get("locations", 0), sm.get("unresolved", 0))]
    by = sm.get("by_kind") or {}
    if by:
        lines.append("按类型：" + " · ".join("%s=%s" % (k, v) for k, v in sorted(by.items())))
    if not rep.get("affected"):
        lines.append("在本次扫描范围（scope=data_root）内没有找到 clean 引用；这不等同于无影响：见 coverage 与 unresolved。")
    for aff in rep.get("affected") or []:
        rev = "@%s" % aff.get("revision") if aff.get("revision") is not None else ""
        lines.append("- [%s] %s%s state=%s · %s 处 · %s" % (aff.get("kind"), aff.get("id"), rev, aff.get("state"), aff.get("locations_count"), aff.get("address") or aff.get("locator")))
        for loc in aff.get("locations") or []:
            lines.append("    · %s  via=%s  locator=%s" % (loc.get("path"), loc.get("via"), loc.get("locator")))
    cov = rep.get("coverage") or {}
    scanned = cov.get("scanned_by_kind") or {}
    lines.append("覆盖 scope=%s · complete=%s · %s" % (cov.get("scope"), cov.get("complete"), " ".join("%s:%s" % (k, v) for k, v in sorted(scanned.items()))))
    lines.append("未扫 kinds：" + ",".join(cov.get("not_scanned_kinds") or []))
    for f in (cov.get("failures") or []) + (cov.get("unsupported_shapes") or []):
        lines.append("  ! %s %s :: %s" % (f.get("kind"), f.get("file"), f.get("message")))
    un = rep.get("unresolved") or []
    if un:
        lines.append("unresolved / 可能漏报（%s）：" % len(un))
        for u in un:
            lines.append("  ? %s:%s %s raw=%s reason=%s possible_missing=%s fix=%s" % (u.get("source_kind"), u.get("source_id"), u.get("path"), json.dumps(u.get("raw"), ensure_ascii=False)[:120], u.get("reason"), u.get("possible_missing"), u.get("fix")))
    lines.append("report_digest=%s · index_digest=%s" % (rep.get("report_digest"), (rep.get("index") or {}).get("index_digest")))
    return "\n".join(lines)


def cmd_who_uses(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "target": _target(args)}
    if getattr(args, "at", None):
        req["at"] = args.at
    rep = core.call_ok("reference-impact", req)
    return Outcome(result=rep, human=_who_human(rep))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "report_file", None):
        p = Path(args.report_file)
        if not p.is_file():
            raise AppError("NF-REF-004", message="report 文件不存在：%s" % p, fix="给已保存的 reference-reports/ref_*.json 或只给 report_id（缺省从 root 找）")
        req["report"] = read_json(p)
    elif getattr(args, "report_id", None):
        req["report_id"] = args.report_id
    else:
        raise AppError("NF-REF-001", message="verify 需要 report_id 或 --file report.json", fix="nf refs verify ref_<16hex> --root D")
    res = core.call_ok("reference-impact-verify", req)
    lines = [
        "报告 %s · verdict=%s · ok=%s · digest_match=%s · stale=%s" % (res.get("report_id"), res.get("verdict"), res.get("ok"), res.get("digest_match"), res.get("stale")),
        "report_digest=%s computed=%s" % (res.get("report_digest"), res.get("computed_report_digest")),
        "index_digest saved=%s current=%s" % (res.get("saved_index_digest"), res.get("current_index_digest")),
    ]
    for i in res.get("issues") or []:
        lines.append("  ! %s %s: %s → %s" % (i.get("code"), i.get("path"), i.get("message"), i.get("fix")))
    cur = res.get("current") or {}
    if cur.get("schema") == "nf-reference-impact/1":
        lines.append("当前重算 affected_objects=%s report_digest=%s" % ((cur.get("summary") or {}).get("affected_objects"), cur.get("report_digest")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_locate(args) -> Outcome:
    root = _root(args)
    req = {"root": str(root), "locator": args.locator}
    res = core.call_ok("reference-impact-locate", req)
    if res.get("ok"):
        v = res.get("value")
        preview = json.dumps(v, ensure_ascii=False)
        if len(preview) > 500:
            preview = preview[:500] + "…"
        human = "\n".join([
            "已定位 %s:%s · %s · %s" % (res.get("source_kind"), res.get("source_id"), res.get("file"), res.get("json_pointer")),
            "address=%s (%s) · value_digest=%s" % (res.get("address"), res.get("address_kind"), res.get("value_digest")),
            "value=" + preview,
        ])
    else:
        first = (res.get("issues") or [{}])[0]
        human = "定位失败（%s）：%s\n修复：%s" % (first.get("code"), first.get("message"), first.get("fix"))
    return Outcome(result=res, human=human)


def cmd_save(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "target": _target(args), "confirm": bool(getattr(args, "confirm", False))}
    if getattr(args, "out", None):
        req["out_path"] = args.out
    if getattr(args, "at", None):
        req["at"] = args.at
    res = core.call_ok("reference-impact-save", req)
    saved = res.get("saved") or {}
    human = "\n".join([
        "已保存报告 %s → %s · %s bytes · sha256=%s%s" % (res.get("report_id"), saved.get("path"), saved.get("bytes"), saved.get("sha256"), " · already_saved" if res.get("already_saved") else ""),
        "report_digest=%s · 复核：nf refs verify %s --root %s" % (res.get("report_digest"), res.get("report_id"), root),
    ])
    return Outcome(result=res, human=human)

