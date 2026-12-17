"""V6-23 可复算数字（nf-computed-number/1）CLI：nf number ...。

只读面走 side_effect=none 的 core op（免 consent）：validate / eval / show / list / trace；
写面（save / render）必须 --confirm（MCP consent=true）并走 capability edit。
CLI 不另造 schema/摘要/求值规则：全部来自 nf-app-core，同一 value/formula/computed digest 与 MCP/Studio 一致。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    from . import order_cmd

    return order_cmd._root(args)


def _read_json_arg(path: str | None, what: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-CALC-012", message=f"读不到{what}文件：{path}（{exc}）",
                           fix="检查路径；或把 JSON 放进文件再用参数指定（- 表示 stdin）") from exc
    else:
        raise AppError("NF-E-003", message=f"缺少{what} JSON 文件", fix="给出公式/节点 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CALC-001", message=f"{what} JSON 解析失败：{exc}",
                       fix="检查 JSON 语法（UTF-8、无 BOM）；formula 必须是受限 AST（不是字符串表达式）") from exc


def _read_text_arg(path: str | None, what: str = "模板") -> str:
    if path == "-":
        return sys.stdin.read()
    if not path:
        raise AppError("NF-E-003", message=f"缺少{what}文件", fix="给出 markdown 模板文件路径（- 表示 stdin）")
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-CALC-014", message=f"读不到{what}文件：{path}（{exc}）",
                       fix="检查路径与编码（UTF-8）") from exc


def _formula_req(doc: Any) -> dict:
    """接受纯 formula AST 或完整 nf-computed-number/1 节点草稿：节点草稿发 node（保留 name/slot/formula）。"""
    if isinstance(doc, dict) and doc.get("schema") == "nf-computed-number/1" and isinstance(doc.get("formula"), dict):
        return {"node": doc}
    return {"formula": doc}


def _issues(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! [%s] %s: %s → %s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _common(req: dict, args, *, with_dataset: bool = True) -> None:
    for key in ("slot", "name", "description"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    ds = getattr(args, "dataset_id", None)
    if ds:
        req["dataset_id"] = ds
    if with_dataset:
        root = getattr(args, "root", None)
        if root:
            req["root"] = str(_root(args))


# ------------------------------------------------------------------ read ops

def cmd_validate(args) -> Outcome:
    doc = _read_json_arg(args.file, "formula")
    req: dict[str, Any] = _formula_req(doc)
    for key in ("slot", "name"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("number-validate", req)
    lines = ["valid=%s · evaluated=%s · formula_digest=%s" % (
        res.get("valid"), res.get("evaluated"), res.get("formula_digest"))]
    if res.get("formula_text"):
        lines.append("formula: " + res["formula_text"])
    if res.get("precision"):
        p = res["precision"]
        lines.append("precision: decimals=%s scale=%s rounding=%s grouping=%s" % (
            p.get("decimals"), p.get("scale"), p.get("rounding"), p.get("grouping")))
    if res.get("result"):
        r = res["result"]
        lines.append("result: value=%s display=%s unit=%s id=%s" % (
            r.get("value"), r.get("display"), res.get("unit"), res.get("id")))
    lines.extend(_issues(res.get("issues")))
    if not res.get("valid"):
        lines.append("未通过：fix 见每条 issue；不接受任意字符串/脚本表达式，只用受限 AST op。")
    elif not res.get("evaluated"):
        lines.append("结构合法（未给 root+slot/dataset 未求值）：加 --root D --slot S 可验证列/类型/where 并预览结果。")
    else:
        lines.append("通过：公式/列/类型/where/期间合法并已求值；nf number save 可落盘。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_eval(args) -> Outcome:
    doc = _read_json_arg(args.file, "formula")
    req: dict[str, Any] = _formula_req(doc)
    req["root"] = str(_root(args))
    for key in ("slot", "name", "description"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    res = core.call_ok("number-eval", req)
    node = res.get("node") or {}
    r = node.get("result") or {}
    lines = [
        "可复算数字 %s · name=%s · recomputable=%s" % (node.get("id"), node.get("name"), node.get("recomputable")),
        "formula: %s" % node.get("formula_text"),
        "result: value=%s display=%s unit=%s" % (r.get("value"), r.get("display"), node.get("unit")),
        "formula_digest=%s" % node.get("formula_digest"),
        "value_digest=%s" % node.get("value_digest"),
        "computed_digest=%s" % node.get("computed_digest"),
        "dataset_digest=%s" % node.get("dataset_digest"),
        "trace_digest=%s" % node.get("trace_digest"),
        "dependencies: columns=%s rows_used=%s null_rows=%s rows_scanned=%s" % (
            ",".join((node.get("dependencies") or {}).get("columns") or []),
            (node.get("dependencies") or {}).get("rows_used"), (node.get("dependencies") or {}).get("null_rows"),
            (node.get("dependencies") or {}).get("rows_scanned")),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = core.call_ok("number-show", {"root": str(_root(args)), "id": args.id})
    if not res.get("found"):
        return Outcome(result=res, human="未找到可复算数字节点 " + args.id)
    node = res.get("node")
    if not isinstance(node, dict):
        return Outcome(result=res, human="节点文件损坏：" + " ; ".join(_issues(res.get("issues"))))
    r = node.get("result") or {}
    lines = [
        "可复算数字 %s · name=%s · slot=%s · recomputable=%s" % (node.get("id"), node.get("name"), node.get("slot"), node.get("recomputable")),
        "formula: %s" % node.get("formula_text"),
        "result: value=%s display=%s unit=%s" % (r.get("value"), r.get("display"), node.get("unit")),
        "dataset_id=%s · dataset_digest=%s" % (node.get("dataset_id"), node.get("dataset_digest")),
        "formula_digest=%s" % node.get("formula_digest"),
        "value_digest=%s" % node.get("value_digest"),
        "computed_digest=%s" % node.get("computed_digest"),
        "trace_digest=%s" % node.get("trace_digest"),
        "stale=%s · slot_dataset_digest=%s · history=%d" % (
            res.get("stale"), res.get("slot_dataset_digest"), len(node.get("history") or [])),
        "path=%s" % res.get("path"),
    ]
    lines.extend(_issues(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "slot", None):
        req["slot"] = args.slot
    res = core.call_ok("number-list", req)
    lines = ["可复算数字（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for n in res.get("nodes") or []:
        r = n.get("result") or {}
        lines.append("- %s · %s · slot=%s · display=%s · value=%s · stale=%s · value_digest=%s · computed_digest=%s" % (
            n.get("id"), n.get("name"), n.get("slot"), r.get("display"), r.get("value"), n.get("stale"),
            (n.get("value_digest") or "")[:16], (n.get("computed_digest") or "")[:16]))
    if not res.get("nodes"):
        lines.append("（还没有可复算数字：nf number save <formula.json> --root D --slot S --name N --confirm）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_trace(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    for key in ("value_digest", "computed_digest"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    tr = core.call_ok("number-trace", req)
    ds = tr.get("dataset") or {}
    lines = [
        "回溯 %s · %s · slot=%s" % (tr.get("node_id"), tr.get("name"), tr.get("slot")),
        "formula: %s" % tr.get("formula_text"),
        "result: value=%s display=%s unit=%s" % ((tr.get("result") or {}).get("value"), (tr.get("result") or {}).get("display"), tr.get("unit")),
        "dataset: %s · dataset_digest=%s · contract_digest=%s · rows_digest=%s · row_count=%s" % (
            ds.get("dataset_id"), ds.get("dataset_digest"), ds.get("contract_digest"), ds.get("rows_digest"), ds.get("row_count")),
        "rows_scanned=%s · rows_used=%s · null_rows=%s" % (tr.get("rows_scanned"), tr.get("rows_used"), tr.get("null_rows")),
        "columns: " + ", ".join("%s:%s[%s]" % (c.get("name"), c.get("type"), ",".join(c.get("roles") or [])) for c in (tr.get("columns") or [])),
    ]
    for a in tr.get("aggregates") or []:
        lines.append("  agg %s %s column=%s where=%s rows_matched=%s rows_used=%s null_rows=%s%s" % (
            a.get("path"), a.get("op"), a.get("column"), json.dumps(a.get("where"), ensure_ascii=False, sort_keys=True),
            a.get("rows_matched"), a.get("rows_used"), a.get("null_rows"),
            (" period=" + str(a.get("period"))) if a.get("period") else ""))
    if tr.get("time"):
        lines.append("time: " + json.dumps(tr.get("time"), ensure_ascii=False, sort_keys=True))
    lines.extend([
        "formula_digest=%s" % tr.get("formula_digest"),
        "value_digest=%s" % tr.get("value_digest"),
        "computed_digest=%s" % tr.get("computed_digest"),
        "trace_digest=%s" % tr.get("trace_digest"),
    ])
    return Outcome(result=tr, human="\n".join(lines))


# ------------------------------------------------------------------ write ops

def cmd_save(args) -> Outcome:
    doc = _read_json_arg(args.file, "formula")
    req: dict[str, Any] = _formula_req(doc)
    req["root"] = str(_root(args))
    req["confirm"] = bool(getattr(args, "confirm", False))
    for key in ("name", "slot", "dataset_id", "description", "at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res = core.call_ok("number-save", req)
    r = res.get("result") or {}
    human = "已保存可复算数字 %s · already=%s · display=%s · value=%s · value_digest=%s · formula_digest=%s · path=%s" % (
        res.get("id"), res.get("already"), r.get("display"), r.get("value"), res.get("value_digest"),
        res.get("formula_digest"), res.get("path"))
    return Outcome(result=res, human=human)


def cmd_render(args) -> Outcome:
    md = _read_text_arg(args.file, "模板")
    req: dict[str, Any] = {
        "root": str(_root(args)), "out_dir": args.out, "markdown": md,
        "confirm": bool(getattr(args, "confirm", False)), "title": getattr(args, "title", None) or "NF 可复算数字",
    }
    if getattr(args, "formats", None):
        req["formats"] = [x.strip() for x in args.formats.split(",") if x.strip()]
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    if getattr(args, "manifest", False):
        req["manifest"] = True
    res = core.call_ok("number-render", req)
    lines = ["已渲染可复算数字：formats=%s · ast_digest=%s" % (",".join(res.get("formats") or []), res.get("ast_digest"))]
    for f in res.get("files") or []:
        lines.append("  %s · %s · bytes=%s · sha256=%s" % (f.get("format"), f.get("name"), f.get("bytes"), f.get("sha256")))
    for c in res.get("computed") or []:
        lines.append("  %s %s → display=%s value=%s value_digest=%s" % (c.get("id"), c.get("name"), c.get("display"), c.get("value"), c.get("value_digest")))
    lines.append("同一 computed-number AST → md/html/docx 都取同一 canonical display（不在各格式重新舍入/本地化）。")
    return Outcome(result=res, human="\n".join(lines))
