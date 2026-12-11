"""6.1 Block SDK：声明式自定义块的编译、预览、渲染与展开。

边界：
- 不执行脚本/网络；模板只做 `{{name}}` 字面替换。
- 自定义块不能覆盖内置类型（heading/paragraph/...）。
- 消费面（编辑器/导出）不在 Python 重造：`to_blocks` 调 core `draft-create`
  把渲染后的 Markdown 解析成内置块；未知块 fail-closed。
"""

from __future__ import annotations

import html
import re
from typing import Any

from ..errors import AppError

BUILTIN_TYPES = {
    "heading",
    "paragraph",
    "list",
    "quote",
    "code",
    "table",
    "image",
    "math",
    "diagram",
    "divider",
    "footnote",
}

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
_FORBIDDEN = ("{{#", "{{/", "{{>", "javascript:", "<script", "<?", "eval(")


def _placeholders(template: str, path: str) -> set[str]:
    for bad in _FORBIDDEN:
        if bad in template:
            raise AppError(
                "NF-E-002",
                message=f"块模板含不允许的语法: {bad}",
                path=path,
                fix="模板只允许 {{field}} 字面替换；不支持表达式/片段/脚本",
            )
    return set(_PLACEHOLDER.findall(template))


def _allowed_names(spec: dict[str, Any]) -> set[str]:
    names = {"text", "title", "id"}
    for field in spec.get("fields") or []:
        name = field.get("name")
        if isinstance(name, str):
            names.add(name)
    return names


def _sample_values(spec: dict[str, Any]) -> dict[str, str]:
    values = {str(k): str(v) for k, v in (spec.get("sample") or {}).items()}
    values.setdefault("title", str(spec.get("title") or "示例"))
    values.setdefault("text", "示例正文：这张卡片展示自定义块的内容。")
    for field in spec.get("fields") or []:
        name = field.get("name")
        if isinstance(name, str) and field.get("required") and name not in values:
            values[name] = f"示例{field.get('label') or name}"
    return values


def render_values(spec: dict[str, Any], values: dict[str, Any]) -> dict[str, str]:
    allowed = _allowed_names(spec)
    unknown = sorted(k for k in values if k not in allowed)
    if unknown:
        raise AppError(
            "NF-E-002",
            message=f"块值含未声明字段: {', '.join(unknown)}",
            path="$.values",
            fix="在 block-spec.fields 里声明字段，或删掉多余值",
        )
    merged = {str(field.get("name")): "" for field in spec.get("fields") or [] if field.get("name")}
    merged.setdefault("text", "")
    merged.setdefault("title", "")
    merged.update({str(k): str(v) for k, v in values.items()})
    missing = []
    for field in spec.get("fields") or []:
        name = field.get("name")
        if field.get("required") and not merged.get(str(name)):
            missing.append(str(name))
    if missing:
        raise AppError(
            "NF-E-002",
            message=f"块必填字段缺失: {', '.join(missing)}",
            path="$.values",
            fix="补齐 fields 中 required=true 的值",
        )
    return merged


def _substitute(template: str, values: dict[str, str], *, escape_html: bool) -> str:
    def repl(match: re.Match[str]) -> str:
        value = values.get(match.group(1), "")
        return html.escape(value, quote=False) if escape_html else value

    return _PLACEHOLDER.sub(repl, template)


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    """编译为可安装的声明式对象；不产生可执行代码。"""
    block_type = str(spec.get("type") or "")
    if block_type in BUILTIN_TYPES:
        raise AppError(
            "NF-E-002",
            message=f"不能覆盖内置块类型: {block_type}",
            path="$.type",
            fix="用新的自定义 type",
        )
    fields = list(spec.get("fields") or [])
    names = _allowed_names(spec)
    templates = {"md": str((spec.get("exports") or {}).get("md") or "")}
    for fmt in ("html", "docx"):
        value = (spec.get("exports") or {}).get(fmt)
        if value:
            templates[fmt] = str(value)
    if not templates["md"]:
        raise AppError("NF-E-002", message="exports.md 不能为空", path="$.exports.md")
    for fmt, text in templates.items():
        used = _placeholders(text, f"$.exports.{fmt}")
        undeclared = sorted(used - names)
        if undeclared:
            raise AppError(
                "NF-E-002",
                message=f"exports.{fmt} 引用了未声明字段: {', '.join(undeclared)}",
                path=f"$.exports.{fmt}",
                fix="在 fields 声明，或用内置占位 text/title",
            )
    used = _placeholders(str(spec.get("template") or ""), "$.template")
    undeclared = sorted(used - names)
    if undeclared:
        raise AppError(
            "NF-E-002",
            message=f"template 引用了未声明字段: {', '.join(undeclared)}",
            path="$.template",
            fix="在 fields 声明，或用内置占位 text/title",
        )
    values = _sample_values(spec)
    escape = bool((spec.get("render") or {}).get("html_escape", True))
    preview_md = _substitute(templates["md"], values, escape_html=False)
    preview_html = _substitute(templates.get("html") or templates["md"], values, escape_html=escape)
    return {
        "schema": "nf-block-compiled/1",
        "type": block_type,
        "fields": fields,
        "template": spec.get("template"),
        "exports": templates,
        "placeholders": sorted(names),
        "a11y": spec.get("a11y") or {},
        "preview": {"md": preview_md, "html": preview_html},
        "max_instances": None,
    }


def render(spec: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """渲染一份实例（md/html/docx 模板）；返回字符串，不写盘。"""
    if spec.get("schema") == "nf-meta-compiled/1":
        spec = spec.get("spec") or {}
    merged = render_values(spec, values)
    exports = spec.get("exports") or {}
    escape = bool((spec.get("render") or {}).get("html_escape", True))
    out = {
        "schema": "nf-block-render/1",
        "type": spec.get("type"),
        "md": _substitute(str(exports.get("md") or ""), merged, escape_html=False),
    }
    if exports.get("html"):
        out["html"] = _substitute(str(exports["html"]), merged, escape_html=escape)
    if exports.get("docx"):
        out["docx"] = _substitute(str(exports["docx"]), merged, escape_html=False)
    return out


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    previews = compiled.get("preview") or {}
    return {
        "schema": "nf-block-preview/1",
        "id": envelope.get("id"),
        "type": compiled.get("type"),
        "md": previews.get("md"),
        "html": previews.get("html"),
    }


def to_blocks(spec: dict[str, Any], values: dict[str, Any], *, title: str | None = None) -> list[dict[str, Any]]:
    """把一份自定义块实例渲染成内置块（供编辑器插入/导出前展开）。

    解析 Markdown 交给真实 core `draft-create`，不在 Python 造第二套块解析。
    """
    from .. import core as nf_core

    rendered = render(spec, values)
    result = nf_core.call_ok("draft-create", {"title": title or str(values.get("title") or "自定义块"), "text": rendered["md"]})
    blocks = result.get("blocks")
    if not isinstance(blocks, list):
        raise AppError("NF-E-005", message="draft-create 没有返回 blocks", fix="核对 core 版本")
    # 只保留内置块；未知类型原样返回会让 core 再次拒绝，这里显式失败。
    for block in blocks:
        if block.get("type") in BUILTIN_TYPES:
            continue
        if block.get("type") == "section":
            block["type"] = "heading"
        else:
            raise AppError(
                "NF-E-002",
                message=f"自定义块渲染出未知块类型: {block.get('type')}",
                fix="让 exports.md 只使用标准 Markdown 结构",
            )
    return blocks


def expand_draft(draft: dict[str, Any], specs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """把 draft 中的自定义块替换成内置块；未知自定义类型 fail-closed。

    `specs` 以 block type 或 spec id 为键。块的取值来自 block 的 title/text/data。
    """
    blocks = draft.get("blocks")
    if not isinstance(blocks, list):
        raise AppError("NF-E-002", message="draft.blocks 必须是数组", path="$.blocks")
    out_blocks: list[dict[str, Any]] = []
    for i, block in enumerate(blocks):
        btype = str(block.get("type") or "")
        spec = specs.get(btype) or specs.get(str(block.get("spec_id") or ""))
        if btype in BUILTIN_TYPES or spec is None:
            if btype and btype not in BUILTIN_TYPES and btype != "section":
                raise AppError(
                    "NF-E-002",
                    message=f"草稿含未安装的自定义块类型: {btype}",
                    path=f"$.blocks[{i}].type",
                    fix="先安装对应 nf-block-spec，或把块改回内置类型",
                )
            out_blocks.append(block)
            continue
        values = dict(block.get("data") or {})
        values.setdefault("text", block.get("text", ""))
        if block.get("title"):
            values.setdefault("title", block.get("title"))
        expanded = to_blocks(spec, values, title=block.get("title"))
        for j, child in enumerate(expanded):
            child["id"] = f"b_{i + 1:02d}{j + 1:02d}"
        out_blocks.extend(expanded)
    out = dict(draft)
    out["blocks"] = out_blocks
    return out
