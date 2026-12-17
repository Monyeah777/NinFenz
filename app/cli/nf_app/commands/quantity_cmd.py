"""V6-27 量纲与数值格式（nf-quantity/1）CLI：nf quantity validate/render/parse/locales/units/date。

只读面全部走 core op（side_effect=none，免 consent）；render 仅内存六 target 同 display；
带 --out 落盘导出必须 --confirm（MCP consent=true）。CLI 不另造单位表/格式化/摘要规则：
单位解析、精度舍入、locale 显示、round-trip、digest 全部由 nf-app-core 计算。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _quantity_req(args) -> dict:
    inp = getattr(args, "input", None)
    if inp:
        raw = sys.stdin.read() if inp == "-" else Path(inp).read_text(encoding="utf-8")
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AppError("NF-QTY-001", message=f"quantity JSON 解析失败：{exc}",
                           fix="检查 JSON 语法；value 必须是十进制字符串，unit 必填") from exc
        if isinstance(doc, dict) and isinstance(doc.get("quantity"), dict):
            return {"quantity": doc["quantity"]}
        if isinstance(doc, dict) and ("value" in doc or doc.get("schema") == "nf-quantity/1"):
            return {"quantity": doc}
        if isinstance(doc, dict):
            return doc
        raise AppError("NF-QTY-001", message="quantity 输入必须是对象", fix="传 {value,unit,precision,locale} 或 nf-quantity/1 节点")
    req: dict[str, Any] = {}
    for key in ("value", "unit", "locale", "dimension"):
        val = getattr(args, key, None)
        if val is not None:
            req[key] = val
    prec: dict[str, Any] = {}
    if getattr(args, "decimals", None) is not None:
        prec["decimals"] = int(args.decimals)
    if getattr(args, "rounding", None):
        prec["rounding"] = args.rounding
    if getattr(args, "scale", None):
        prec["scale"] = args.scale
    if prec:
        req["precision"] = prec
    return req


def cmd_validate(args) -> Outcome:
    res = core.call_ok("quantity-validate", _quantity_req(args))
    q = res["quantity"]
    lines = [
        "quantity %s · valid=%s" % (q.get("id"), res.get("valid")),
        "value=%s · unit=%s · dimension=%s" % (q.get("value"), q.get("unit"), q.get("dimension")),
        "precision: decimals=%s rounding=%s scale=%s" % (
            (q.get("precision") or {}).get("decimals"), (q.get("precision") or {}).get("rounding"),
            (q.get("precision") or {}).get("scale")),
        "locale=%s · display=%s" % (q.get("locale"), q.get("display")),
        "value_digest=%s" % q.get("value_digest"),
        "display_digest=%s" % q.get("display_digest"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_parse(args) -> Outcome:
    req: dict[str, Any] = {"display": args.display, "locale": args.locale}
    if getattr(args, "rounding", None):
        req["rounding"] = args.rounding
    if getattr(args, "scale", None):
        req["scale"] = args.scale
    res = core.call_ok("quantity-parse", req)
    q = res["quantity"]
    rt = res["roundtrip"]
    lines = [
        "round-trip display_equal=%s · locale=%s" % (rt.get("display_equal"), res.get("locale")),
        "value=%s · unit=%s · decimals=%s · rounding=%s · scale=%s" % (
            q.get("value"), q.get("unit"), rt.get("decimals"), rt.get("rounding"), rt.get("scale")),
        "display=%s" % q.get("display"),
        "value_digest=%s" % q.get("value_digest"),
        "display_digest=%s" % q.get("display_digest"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_render(args) -> Outcome:
    req = _quantity_req(args)
    if getattr(args, "targets", None):
        req["targets"] = [t.strip() for t in args.targets.split(",") if t.strip()]
    if getattr(args, "title", None):
        req["title"] = args.title
    if getattr(args, "out", None):
        req["out_dir"] = args.out
        req["confirm"] = bool(getattr(args, "confirm", False))
    res = core.call_ok("quantity-render", req)
    q = res["quantity"]
    lines = [
        "quantity %s · display=%s · locale=%s" % (q.get("id"), q.get("display"), q.get("locale")),
        "value=%s · unit=%s · dimension=%s · precision=%s" % (
            q.get("value"), q.get("unit"), q.get("dimension"), json.dumps(q.get("precision"), ensure_ascii=False, sort_keys=True)),
        "value_digest=%s · display_digest=%s" % (q.get("value_digest"), q.get("display_digest")),
        "targets: " + ", ".join("%s=%s" % (t, (v or {}).get("display")) for t, v in (res.get("targets") or {}).items()),
    ]
    for f in res.get("files") or []:
        lines.append("file %s · %s · %s bytes · sha256=%s" % (f.get("target"), f.get("name"), f.get("bytes"), f.get("sha256")))
    if res.get("manifest_path"):
        lines.append("manifest=%s" % res.get("manifest_path"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_locales(args) -> Outcome:
    req = {"locale": args.locale} if getattr(args, "locale", None) else {}
    res = core.call_ok("quantity-locales", req)
    lines = ["locale 表 · version=%s · 未知 locale 一律 NF-QTY-009（不静默 fallback）" % res.get("version")]
    for l in res.get("locales") or []:
        lines.append("- %s · decimal=%r · group=%r · percent_space=%s · date=%s" % (
            l.get("locale"), l.get("decimal"), l.get("group"), l.get("percent_space"), l.get("date_pattern")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_units(args) -> Outcome:
    req = {"dimension": args.dimension} if getattr(args, "dimension", None) else {}
    res = core.call_ok("quantity-units", req)
    lines = ["UCUM 子集 · version=%s · 不做换算（no_conversion=%s）" % (res.get("version"), res.get("no_conversion")),
             "grammar: " + str(res.get("grammar"))]
    for u in res.get("units") or []:
        lines.append("- %s · display=%s · dimension=%s · prefixable=%s" % (
            u.get("code"), u.get("display"), u.get("dimension"), u.get("prefixable")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_date(args) -> Outcome:
    res = core.call_ok("quantity-date", {"value": args.value, "locale": args.locale})
    lines = ["%s · locale=%s · pattern=%s" % (res.get("kind"), res.get("locale"), res.get("pattern")),
             "value=%s · display=%s · timezone_changed=%s" % (res.get("value"), res.get("display"), res.get("timezone_changed"))]
    return Outcome(result=res, human="\n".join(lines))
