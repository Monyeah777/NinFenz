"""V6-28 数据输入映射表 CLI：nf mapping validate/save/list/show/preview/apply/archive/order-view。

只读面（validate/list/show/preview/order-view）走 side_effect=none 的 core op；写面（save/apply/archive）
必须 --confirm（MCP consent）。CLI 不另造 schema/digest：全部来自 nf-app-core，与 Studio/MCP 同一结果。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from ..io_utils import write_json_atomic
from . import dataset_cmd, order_cmd
from .common import Outcome


def _root(args) -> Path:
    return order_cmd._root(args)


def _read_json_arg(path: str | None, what: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-MAP-121", message=f"读不到{what}文件：{path}（{exc}）", fix="检查路径；或把 JSON 放进文件") from exc
    else:
        raise AppError("NF-MAP-121", message=f"缺少{what} JSON 文件", fix="给出 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-MAP-121", message=f"{what} JSON 解析失败：{exc}", fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _issues_human(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        loc = it.get("path")
        bits = []
        for k in ("source_column", "target_column", "column", "row", "line"):
            if it.get(k) is not None:
                bits.append(f"{k}={it.get(k)}")
        extra = (" " + " ".join(bits)) if bits else ""
        line = "  ! [%s] %s%s: %s -> %s" % (it.get("code"), loc, extra, it.get("message"), it.get("fix"))
        if it.get("suggestion"):
            line += "\n      suggestion: %s" % it.get("suggestion")
        out.append(line)
    return out


def _source_name(args) -> str | None:
    if getattr(args, "source_name", None):
        return args.source_name
    if getattr(args, "file", None) and args.file != "-":
        return Path(args.file).name
    return None


def _mapping_req(args) -> dict[str, Any]:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "mapping", None):
        req["mapping_id"] = args.mapping
    if getattr(args, "mapping_version", None) is not None:
        req["mapping_version"] = int(args.mapping_version)
    if getattr(args, "mapping_file", None):
        req["mapping"] = _read_json_arg(args.mapping_file, "mapping")
    if getattr(args, "recipe", None):
        req["recipe"] = _read_json_arg(args.recipe, "recipe")
    if getattr(args, "template", None):
        req["template"] = _read_json_arg(args.template, "template")
    if getattr(args, "default_mapping_id", None):
        dm: dict[str, Any] = {"id": args.default_mapping_id}
        if getattr(args, "default_mapping_version", None) is not None:
            dm["version"] = int(args.default_mapping_version)
        req["default_mapping"] = dm
    return req


def _data_req(args) -> dict[str, Any]:
    req = _mapping_req(args)
    req["text"] = dataset_cmd._read_text_arg(args.file)
    if getattr(args, "format", None):
        req["format"] = args.format
    src = _source_name(args)
    if src:
        req["source_name"] = src
    if getattr(args, "slot", None):
        req["slot"] = args.slot
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    return req


def cmd_validate(args) -> Outcome:
    doc = _read_json_arg(args.file, "mapping")
    req: dict[str, Any] = {"mapping": doc}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    if getattr(args, "contract_file", None):
        req["contract"] = _read_json_arg(args.contract_file, "contract")
    if getattr(args, "contract", None):
        req["contract_id"] = args.contract
    if getattr(args, "contract_version", None):
        req["contract_version"] = args.contract_version
    res = core.call_ok("mapping-validate", req)
    lines = ["valid=%s · mapping=%s@%s · contract=%s@%s · format=%s · extra_columns=%s" % (
        res.get("valid"), res.get("mapping_id"), res.get("mapping_version"), res.get("contract_id"),
        res.get("contract_version"), res.get("format"), res.get("extra_columns"))]
    lines.append("mapping_digest=%s · contract_digest=%s" % (res.get("mapping_digest"), res.get("contract_digest")))
    for col in res.get("mapping_columns") or []:
        lines.append("  %s -> %s (%s%s)" % (col.get("source"), col.get("target"), col.get("type"), ", required" if col.get("required") else ""))
    lines.extend(_issues_human(res.get("issues")))
    if res.get("valid"):
        lines.append("通过：target 都属于契约、required 全映射、source/target 唯一；用 nf mapping save <file> --root <数据根> --confirm 保存。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    doc = _read_json_arg(args.file, "mapping")
    req: dict[str, Any] = {"root": str(_root(args)), "mapping": doc, "confirm": bool(getattr(args, "confirm", False))}
    if getattr(args, "contract", None):
        req["contract_id"] = args.contract
    if getattr(args, "contract_version", None):
        req["contract_version"] = args.contract_version
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = dataset_cmd._call("mapping-save", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    lines = ["已保存映射 %s@%s · already=%s · mapping_digest=%s" % (
        res.get("mapping_id"), res.get("mapping_version"), res.get("already"), res.get("mapping_digest"))]
    lines.append("contract=%s@%s · contract_digest=%s" % (res.get("contract_id"), res.get("contract_version"), res.get("contract_digest")))
    lines.append("path=%s · latest=%s" % (res.get("path"), res.get("latest_path")))
    lines.append("改映射请升 version（旧版本保留可查；已归档的旧单不变）。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "contract", None):
        req["contract_id"] = args.contract
    res = core.call_ok("mapping-list", req)
    lines = ["映射预设 %d 个" % (res.get("count") or 0)]
    for m in res.get("mappings") or []:
        vers = ",".join("v%s" % v.get("version") for v in (m.get("versions") or []))
        lines.append("  %s@%s · %s · digest=%s · digest_ok=%s · contract=%s@%s · format=%s · extra=%s · columns=%s · versions=[%s]" % (
            m.get("id"), m.get("version"), m.get("name"), m.get("mapping_digest"), m.get("digest_ok"),
            m.get("contract_id"), m.get("contract_version"), m.get("format"), m.get("extra_columns"),
            m.get("column_count"), vers))
    for inv in res.get("invalid") or []:
        lines.append("  ! invalid %s: [%s] %s" % (inv.get("path"), inv.get("code"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.mapping_id}
    if getattr(args, "version", None) is not None:
        req["version"] = int(args.version)
    res = core.call_ok("mapping-show", req)
    if not res.get("found"):
        return Outcome(result=res, human="未找到映射 %s%s；已有 %s" % (
            args.mapping_id, ("@v%s" % args.version) if getattr(args, "version", None) is not None else "",
            res.get("available_ids")))
    doc = res.get("mapping") or {}
    lines = ["映射 %s@%s · %s · mapping_digest=%s (digest_ok=%s)" % (
        doc.get("id"), doc.get("version"), doc.get("name"), doc.get("mapping_digest"), res.get("digest_ok"))]
    lines.append("contract=%s@%s · contract_digest=%s · format=%s · extra_columns=%s" % (
        doc.get("contract_id"), doc.get("contract_version"), doc.get("contract_digest"), doc.get("format"), doc.get("extra_columns")))
    for col in res.get("mapping_columns") or []:
        lines.append("  %s -> %s (%s%s)" % (col.get("source"), col.get("target"), col.get("type"), ", required" if col.get("required") else ""))
    lines.append("versions: " + ", ".join("v%s(%s)" % (v.get("version"), (v.get("mapping_digest") or "")[:12]) for v in (res.get("versions") or [])))
    lines.extend(_issues_human(res.get("issues")))
    lines.append("path=%s" % res.get("path"))
    return Outcome(result=res, human="\n".join(lines))


def _preview_human(res: dict) -> str:
    lines = ["valid=%s · mapping=%s@%s (source=%s, overridden=%s) · mapping_digest=%s" % (
        res.get("valid"), res.get("mapping_id"), res.get("mapping_version"), res.get("mapping_source"),
        res.get("mapping_overridden"), res.get("mapping_digest"))]
    lines.append("contract=%s@%s · format=%s · extra_columns=%s · rows=%s" % (
        res.get("contract_id"), res.get("contract_version"), res.get("format"), res.get("extra_columns"), res.get("row_count")))
    lines.append("source_header_digest=%s · source_header=%s" % (res.get("source_header_digest"), res.get("source_header")))
    if res.get("extras_ignored"):
        lines.append("extras_ignored=%s" % res.get("extras_ignored"))
    if res.get("dataset_digest"):
        lines.append("dataset_digest=%s · rows_digest=%s · id=%s" % (res.get("dataset_digest"), res.get("rows_digest"), res.get("id")))
    for col in res.get("mapping_columns") or []:
        lines.append("  %s -> %s (%s%s)" % (col.get("source"), col.get("target"), col.get("type"), ", required" if col.get("required") else ""))
    lines.extend(_issues_human(res.get("issues")))
    return "\n".join(lines)


def cmd_preview(args) -> Outcome:
    req = _data_req(args)
    res = core.call_ok("mapping-preview", req)
    return Outcome(result=res, human=_preview_human(res))


def cmd_apply(args) -> Outcome:
    req = _data_req(args)
    req["confirm"] = bool(getattr(args, "confirm", False))
    res, exc = dataset_cmd._call("mapping-apply", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            human = "映射应用未通过校验（未落盘）：\n" + "\n".join(_issues_human(exc.result.get("issues")))
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    lines = ["已应用映射 %s@%s → %s · slot=%s · already=%s" % (
        res.get("mapping_id"), res.get("mapping_version"), res.get("id"), res.get("slot"), res.get("already"))]
    lines.append("mapping_digest=%s · mapping_source=%s · mapping_overridden=%s · default_mapping=%s" % (
        res.get("mapping_digest"), res.get("mapping_source"), res.get("mapping_overridden"), res.get("default_mapping")))
    lines.append("dataset_digest=%s · rows_digest=%s · row_count=%s · source_header_digest=%s" % (
        res.get("dataset_digest"), res.get("rows_digest"), res.get("row_count"), res.get("source_header_digest")))
    lines.append("path=%s · 已归档到 dataset.input_mapping（改映射不改旧 dataset）" % res.get("path"))
    return Outcome(result=res, human="\n".join(lines))


def _load_order(root: Path, order_id: str) -> tuple[Path, dict]:
    path = order_cmd._order_path(root, order_id)
    if not path.is_file():
        raise AppError("NF-MAP-123", message=f"生产单不存在：{path}", fix="nf order list 查看已有 id；先 nf order new 建单", path=str(path))
    return path, json.loads(path.read_text(encoding="utf-8"))


def cmd_archive(args) -> Outcome:
    root = _root(args)
    path, _doc = _load_order(root, args.order_id)
    with order_cmd._locked(order_cmd._orders_dir(root), args.order_id):
        doc = json.loads(path.read_text(encoding="utf-8"))
        # V6-28 归档是真实订单写入口：锁内重读，可选内容 CAS（--if-match-digest）与 order edit 同一判据；
        # 不传该参数时保持既有行为（锁内读-改-写，兼容旧调用）。
        expected_digest = getattr(args, "expected_digest", None)
        if expected_digest is not None:
            order_cmd._guard_expected_digest(order_cmd._check_order(doc), {"expected_digest": expected_digest})
        req: dict[str, Any] = {"root": str(root), "order": doc, "mapping_id": args.mapping,
                               "confirm": bool(getattr(args, "confirm", False))}
        if getattr(args, "mapping_version", None) is not None:
            req["mapping_version"] = int(args.mapping_version)
        if getattr(args, "slot", None):
            req["slot"] = args.slot
        if getattr(args, "dataset_id", None):
            req["dataset_id"] = args.dataset_id
        if getattr(args, "source_header_digest", None):
            req["source_header_digest"] = args.source_header_digest
        for key in ("at", "by"):
            val = getattr(args, key, None)
            if val:
                req[key] = val
        res, exc = dataset_cmd._call("mapping-archive", req)
        if exc is not None:
            raise exc
        from .. import order_freeze as _freeze
        _freeze.guard_order_write(root, args.order_id, doc, res["order"], op="mapping-archive")
        write_json_atomic(path, res["order"], canonical=True)
    lines = ["已归档输入映射到生产单 %s（already=%s）：%s@%s · mapping_digest=%s · slot=%s" % (
        args.order_id, res.get("already"), res.get("mapping_id"), res.get("mapping_version"),
        res.get("mapping_digest"), res.get("slot"))]
    lines.append("archive: columns=%s · source_header_digest=%s · dataset_id=%s" % (
        res["archive"].get("columns"), res["archive"].get("source_header_digest"), res["archive"].get("dataset_id")))
    lines.append("path=%s · 旧单归档随 order.input_mappings 保存；改 preset 不改旧单" % path)
    return Outcome(result=res, human="\n".join(lines))


def cmd_order_view(args) -> Outcome:
    root = _root(args)
    _path, doc = _load_order(root, args.order_id)
    res = core.call_ok("mapping-order-view", {"root": str(root), "order": doc})
    lines = ["生产单 %s · 归档映射 %d 条 · valid=%s · legacy_without_mapping=%s" % (
        args.order_id, res.get("count") or 0, res.get("valid"), res.get("legacy_without_mapping"))]
    for e in res.get("entries") or []:
        lines.append("  slot=%s · %s@%s · mapping_digest=%s · state=%s · columns=%s" % (
            e.get("slot"), e.get("mapping_id"), e.get("mapping_version"), e.get("mapping_digest"),
            e.get("state"), e.get("mapping_columns")))
    if res.get("slots_without_mapping"):
        lines.append("slots_without_mapping=%s" % res.get("slots_without_mapping"))
    lines.extend(_issues_human(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))
