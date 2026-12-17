"""V6-21 对象类型可视化建模器 CLI：nf object-type list/show/validate/register · nf object ...。

只读面走 side_effect=none 的 core op（免 consent）；写面（object-type-register / object-instance-save /
object-instance-export / object-instance-delete）必须 --confirm（CLI）或 consent=true（MCP），走 capability edit。
CLI 不另造 schema/摘要规则：全部来自 nf-app-core，同一结果与 digest 与 MCP/Studio 一致。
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
            raise AppError("NF-OBJ-039", message=f"读不到{what}文件：{path}（{exc}）",
                           fix="检查路径；或把 JSON 放进文件再用参数指定") from exc
    else:
        raw = '{"fields": {}}'
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-OBJ-001", message=f"{what} JSON 解析失败：{exc}",
                       fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _issue_lines(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! %s %s: %s → %s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _type_line(t: dict) -> str:
    return "- %s@%s [%s] fields=%s type_digest=%s schema_digest=%s versions=%s path=%s" % (
        t.get("id"), t.get("version"), t.get("origin"), t.get("field_count"),
        (t.get("type_digest") or "")[:16], (t.get("schema_digest") or "")[:16],
        t.get("versions_count"), t.get("path"))


def _check_text(res: dict) -> str:
    lines = [
        "valid=%s · type=%s@%s · type_digest=%s · schema_digest=%s" % (
            res.get("valid"), res.get("type_id"), res.get("type_version"),
            res.get("type_digest"), res.get("schema_digest")),
    ]
    if res.get("instance_id"):
        lines.append("instance=%s · instance_digest=%s" % (res.get("instance_id"), res.get("instance_digest")))
    if res.get("defaulted"):
        lines.append("defaulted（应用了字段默认值，未确认）: " + ", ".join(res.get("defaulted") or []))
    if res.get("deferred_refs"):
        lines.append("deferred_refs（显式延后校验）: " + ", ".join(res.get("deferred_refs") or []))
    lines.append("effective fields: " + json.dumps(res.get("fields") or {}, ensure_ascii=False, sort_keys=True))
    lines.extend(_issue_lines(res.get("issues")))
    if not res.get("issues"):
        lines.append("无问题（通过同一编译 schema 校验）")
    return "\n".join(lines)


# ------------------------------------------------------------------ object-type

def cmd_type_list(args) -> Outcome:
    res = core.call_ok("object-type-list", {"root": str(_root(args))})
    lines = ["对象类型（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for t in res.get("types") or []:
        lines.append(_type_line(t))
    if not res.get("types"):
        lines.append("（还没有类型：nf object-type register <type.json> --confirm 注册一个 nf-object-type/1）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_type_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("object-type-show", req)
    if not res.get("found"):
        lines = ["未找到类型 %s（active_version=%s）" % (args.id, res.get("active_version"))]
        lines.extend(_issue_lines(res.get("issues")))
        return Outcome(result=res, human="\n".join(lines))
    t = res.get("type") or {}
    lines = [
        "%s@%s · %s · origin=%s · active_version=%s" % (t.get("id"), t.get("version"), t.get("title"), res.get("origin"), res.get("active_version")),
        "type_digest=%s" % res.get("type_digest"),
        "schema_digest=%s" % res.get("schema_digest"),
        "source=%s" % json.dumps(res.get("source") or {}, ensure_ascii=False, sort_keys=True),
        "fields:",
    ]
    for f in t.get("fields") or []:
        extra = []
        if f.get("required"):
            extra.append("required")
        if "default" in f:
            extra.append("default=%s" % json.dumps(f.get("default"), ensure_ascii=False))
        if f.get("enum"):
            extra.append("enum=%s" % ",".join(f.get("enum") or []))
        if f.get("ref"):
            extra.append("ref=%s" % json.dumps(f.get("ref"), ensure_ascii=False))
        for k in ("min_length", "max_length", "minimum", "maximum", "pattern"):
            if k in f:
                extra.append("%s=%s" % (k, f.get(k)))
        lines.append("  · %s (%s) %s [%s]" % (f.get("name"), f.get("label"), f.get("type"), " ".join(extra)))
    lines.append("versions: " + ", ".join("%s@%s(%s)" % (v.get("version"), (v.get("type_digest") or "")[:12], v.get("origin")) for v in res.get("versions") or []))
    lines.append("compiled JSON Schema:")
    lines.append(json.dumps(res.get("compiled") or {}, ensure_ascii=False, sort_keys=True, indent=1))
    lines.append("auto form controls: " + ", ".join("%s:%s%s" % (f.get("name"), f.get("control"), "*" if f.get("required") else "") for f in (res.get("form") or {}).get("fields") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_type_validate(args) -> Outcome:
    doc = _read_json_arg(args.file, "type")
    res = core.call_ok("object-type-validate", {"type": doc})
    lines = [
        "valid=%s · type_id=%s · version=%s" % (res.get("valid"), res.get("type_id"), res.get("type_version")),
        "type_digest=%s · schema_digest=%s" % (res.get("type_digest"), res.get("schema_digest")),
    ]
    lines.extend(_issue_lines(res.get("issues")))
    if res.get("valid"):
        lines.append("能编译为 JSON Schema 2020-12 子集 + 自动表单；用 nf object-type register <file> --confirm 保存。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_type_register(args) -> Outcome:
    doc = _read_json_arg(args.file, "type")
    req: dict[str, Any] = {"root": str(_root(args)), "type": doc, "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res = core.call_ok("object-type-register", req)
    human = "已注册 %s@%s（already=%s）· type_digest=%s · schema_digest=%s · path=%s" % (
        res.get("id"), res.get("version"), res.get("already"), res.get("type_digest"), res.get("schema_digest"), res.get("path"))
    return Outcome(result=res, human=human)


# ------------------------------------------------------------------ object instance

def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "type_id", None):
        req["type_id"] = args.type_id
    res = core.call_ok("object-instance-list", req)
    lines = ["对象实例（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for i in res.get("instances") or []:
        lines.append("- %s type=%s@%s state=%s instance_digest=%s path=%s" % (
            i.get("id"), i.get("type"), i.get("type_version"), i.get("state"), (i.get("instance_digest") or "")[:16], i.get("path")))
    if not res.get("instances"):
        lines.append("（还没有实例：nf object save --type <type_id> --file fields.json --confirm）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = core.call_ok("object-instance-show", {"root": str(_root(args)), "id": args.id})
    if not res.get("found"):
        return Outcome(result=res, human="\n".join(["未找到对象实例 " + args.id] + _issue_lines(res.get("issues"))))
    lines = [
        "对象 %s · type=%s@%s · valid=%s · stale=%s · active_version=%s" % (
            res.get("id"), (res.get("instance") or {}).get("type"), (res.get("instance") or {}).get("type_version"),
            res.get("valid"), res.get("stale"), res.get("active_version")),
        "instance_digest=%s · path=%s" % ((res.get("instance") or {}).get("instance_digest"), res.get("path")),
        "defaulted=%s" % (res.get("defaulted") or []),
        "fields: " + json.dumps((res.get("instance") or {}).get("fields") or {}, ensure_ascii=False, sort_keys=True),
    ]
    lines.extend(_issue_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def _fields_from_args(args) -> dict:
    doc = _read_json_arg(getattr(args, "file", None), "fields")
    if isinstance(doc, dict) and isinstance(doc.get("fields"), dict) and set(doc.keys()) <= {"fields"}:
        return doc["fields"]
    if not isinstance(doc, dict):
        raise AppError("NF-OBJ-001", message="fields 文件必须是 JSON object（字段名 → 值）", fix="例如 {\"title\": \"…\"}")
    return doc


def cmd_validate(args) -> Outcome:
    fields = _fields_from_args(args)
    req: dict[str, Any] = {"fields": fields}
    if getattr(args, "type_file", None):
        req["type"] = _read_json_arg(args.type_file, "type")
    else:
        if not getattr(args, "type_id", None):
            raise AppError("NF-E-003", message="object validate 需要 --type <type_id> 或 --type-file <nf-object-type JSON>",
                           fix="有 root 的类型用 --type；草稿类型用 --type-file")
        req["type_id"] = args.type_id
        req["root"] = str(_root(args))
        if getattr(args, "type_version", None):
            req["type_version"] = args.type_version
    if getattr(args, "defer_refs", False):
        req["defer_refs"] = True
    if getattr(args, "id", None):
        req["id"] = args.id
    res = core.call_ok("object-instance-validate", req)
    return Outcome(result=res, human=_check_text(res))


def cmd_save(args) -> Outcome:
    fields = _fields_from_args(args)
    req: dict[str, Any] = {"root": str(_root(args)), "type_id": args.type_id, "fields": fields,
                           "confirm": bool(getattr(args, "confirm", False))}
    for key in ("id", "type_version", "if_match_digest", "seed", "at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    if getattr(args, "upgrade", False):
        req["upgrade"] = True
    if getattr(args, "defer_refs", False):
        req["defer_refs"] = True
    res = core.call_ok("object-instance-save", req)
    human = "已保存 %s · type=%s@%s · already=%s · instance_digest=%s · defaulted=%s · path=%s" % (
        res.get("id"), res.get("type"), res.get("version"), res.get("already"),
        res.get("instance_digest"), res.get("defaulted"), res.get("path"))
    return Outcome(result=res, human=human)


def cmd_search(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "query": args.query}
    if getattr(args, "type_id", None):
        req["type_id"] = args.type_id
    if getattr(args, "field", None):
        req["field"] = args.field
    if getattr(args, "limit", None):
        req["limit"] = args.limit
    res = core.call_ok("object-instance-search", req)
    lines = ["搜索 %r（root=%s）· total=%d · count=%d" % (res.get("query"), res.get("root"), res.get("total", 0), res.get("count", 0))]
    for h in res.get("hits") or []:
        lines.append("- [%s] %s · type=%s · score=%s · fields=%s · path=%s · %s" % (
            "known" if h.get("type_known") else "unknown-type", h.get("id"), h.get("type"), h.get("score"),
            ",".join(h.get("matched_fields") or []), h.get("path"), h.get("snippet")))
    if not res.get("hits"):
        lines.append("（无命中；搜索按实例 type 元数据 + fields 名/值，子串不区分大小写，新类型无需额外配置）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_revalidate(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "type_id", None):
        req["type_id"] = args.type_id
    res = core.call_ok("object-instance-revalidate", req)
    lines = ["重验 count=%d · valid=%d · stale=%d · invalid=%d · missing_type=%d" % (
        res.get("count", 0), res.get("valid", 0), res.get("stale", 0), res.get("invalid", 0), res.get("missing_type", 0))]
    for r in res.get("results") or []:
        lines.append("- %s type=%s@%s state=%s latest_valid=%s current=%s %s" % (
            r.get("id"), r.get("type"), r.get("type_version"), r.get("state"), r.get("latest_valid"),
            r.get("current_type_version"), "latest_issues=%d" % len(r.get("latest_issues") or [])))
        lines.extend(_issue_lines(r.get("latest_issues") if r.get("state") == "stale" else r.get("issues")))
    for inv in res.get("invalid_files") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_export(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "out": args.out,
                           "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res = core.call_ok("object-instance-export", req)
    human = "已导出 %s → %s · schema_valid=%s · type_digest=%s · schema_digest=%s · instance_digest=%s" % (
        res.get("id"), res.get("out"), res.get("schema_valid"), res.get("type_digest"), res.get("schema_digest"), res.get("instance_digest"))
    return Outcome(result=res, human=human)


def cmd_delete(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by", "if_match_digest"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res = core.call_ok("object-instance-delete", req)
    human = "已删除对象实例 %s（path=%s）；指向它的 ref 会在重验时报 NF-OBJ-028（不静默有效）" % (res.get("id"), res.get("path"))
    return Outcome(result=res, human=human)


def cmd_verify_export(args) -> Outcome:
    doc = _read_json_arg(args.file, "export")
    req: dict[str, Any] = {"export": doc}
    if getattr(args, "type_file", None):
        req["type"] = _read_json_arg(args.type_file, "type")
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("object-export-verify", req)
    human = ("导出物独立校验 valid=%s · type=%s@%s · schema_digest=%s · instance_digest=%s\n" % (
        res.get("valid"), res.get("type_id"), res.get("type_version"), res.get("schema_digest"), res.get("instance_digest")))
    human += "\n".join(_issue_lines(res.get("issues")))
    if res.get("valid"):
        human += "\n通过：导出物含 type/type_version/type_digest/fields，可独立用该版本编译的 JSON Schema 验证。"
    return Outcome(result=res, human=human)
