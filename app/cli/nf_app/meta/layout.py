"""6.5 Layout / Renderer 协议：同一布局模型 → 屏幕/打印/HTML 同源树。

边界：不做任意 CSS/JS；PDF 仍由平台渲染器生成，但输入必须是本模块产出的
同一 `nf-layout-tree/1`（页面/字号/行高/块角色/目录），不在各端各写一套版式。
CJK 禁则/孤行控制是布局树里的声明，平台渲染器按能力执行。
"""

from __future__ import annotations

from typing import Any

from ..canonical import digest
from ..errors import AppError

_PAGE_SIZE = {
    "A4": (210, 297),
    "Letter": (216, 279),
    "Legal": (216, 356),
}


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _page(spec: dict[str, Any]) -> tuple[int, int]:
    page = spec.get("page") or {}
    size = str(page.get("size") or "A4")
    if size == "custom":
        width = int(page.get("width_mm") or 0)
        height = int(page.get("height_mm") or 0)
        if width <= 0 or height <= 0:
            raise AppError("NF-E-002", message="custom 页面必须给 width_mm/height_mm", path="$.page")
        return width, height
    if size not in _PAGE_SIZE:
        raise AppError("NF-E-002", message=f"未知页面尺寸: {size}", path="$.page.size")
    return _PAGE_SIZE[size]


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    width, height = _page(spec)
    margins = spec.get("margins") or {}
    for side in ("top", "bottom", "left", "right"):
        if int(margins.get(side, -1)) < 0:
            raise AppError("NF-E-002", message=f"margins.{side} 必须 >= 0", path=f"$.margins.{side}")
    content_w = width - int(margins["left"]) - int(margins["right"])
    content_h = height - int(margins["top"]) - int(margins["bottom"])
    if content_w <= 0 or content_h <= 0:
        raise AppError("NF-E-002", message="页边距吞掉了全部版心", path="$.margins")
    font = spec.get("font") or {}
    line_height = int(spec.get("line_height") or 150)
    if not 100 <= line_height <= 300:
        raise AppError("NF-E-002", message="line_height 必须在 100..300", path="$.line_height")
    flow = spec.get("flow") or {}
    cjk = spec.get("cjk") or {}
    outputs = list(spec.get("outputs") or ["screen", "pdf", "html"])
    return {
        "schema": "nf-layout-compiled/1",
        "page": {"size": (spec.get("page") or {}).get("size") or "A4", "width_mm": width, "height_mm": height},
        "margins": {k: int(margins[k]) for k in ("top", "bottom", "left", "right")},
        "content_mm": {"width": content_w, "height": content_h},
        "font": {"family": str(font.get("family") or "Noto Serif CJK SC"), "size_pt": int(font.get("size_pt") or 11)},
        "line_height": line_height,
        "toc": bool(spec.get("toc", False)),
        "header": spec.get("header"),
        "footer": spec.get("footer"),
        "flow": {
            "widow_orphan": bool(flow.get("widow_orphan", True)),
            "hyphenate": bool(flow.get("hyphenate", False)),
            "justify": bool(flow.get("justify", True)),
        },
        "cjk": {
            "line_break": str(cjk.get("line_break") or "strict"),
            "font_fallback": list(cjk.get("font_fallback") or ["Noto Serif CJK SC", "Noto Sans CJK SC"]),
        },
        "outputs": outputs,
    }


def tree(envelope: dict[str, Any], blocks: list[dict[str, Any]], *, title: str = "") -> dict[str, Any]:
    """把块序列映射成布局树（屏幕/打印共用）；不渲染像素/PDF。"""
    compiled = envelope.get("compiled") or {}
    nodes = []
    toc = []
    page_no = 1
    for i, block in enumerate(blocks):
        btype = str(block.get("type") or "paragraph")
        role = {
            "heading": "heading",
            "paragraph": "body",
            "list": "list",
            "quote": "quote",
            "code": "code",
            "table": "table",
            "image": "figure",
            "footnote": "footnote",
            "divider": "rule",
        }.get(btype, "body")
        node = {
            "id": str(block.get("id") or f"b_{i + 1:02d}"),
            "role": role,
            "text": str(block.get("text") or ""),
            "level": int(block.get("level") or 1) if btype == "heading" else 0,
            "page": page_no,
            "keep_with_next": role == "heading",
        }
        nodes.append(node)
        if role == "heading":
            toc.append({"text": node["text"], "level": node["level"], "page": page_no})
    content = {
        "schema": "nf-layout-tree/1",
        "title": title,
        "page": compiled.get("page"),
        "margins": compiled.get("margins"),
        "content_mm": compiled.get("content_mm"),
        "font": compiled.get("font"),
        "line_height": compiled.get("line_height"),
        "flow": compiled.get("flow"),
        "cjk": compiled.get("cjk"),
        "toc": toc,
        "nodes": nodes,
    }
    content["tree_digest"] = digest(content)
    return content


def html(tree_doc: dict[str, Any]) -> str:
    """由布局树生成 HTML；页面参数写成内联样式，供屏幕/打印共用。"""
    page = tree_doc.get("page") or {}
    margins = tree_doc.get("margins") or {}
    font = tree_doc.get("font") or {}
    flow = tree_doc.get("flow") or {}
    cjk = tree_doc.get("cjk") or {}
    style = (
        f"@page {{ size: {page.get('width_mm')}mm {page.get('height_mm')}mm; "
        f"margin: {margins.get('top')}mm {margins.get('right')}mm {margins.get('bottom')}mm {margins.get('left')}mm; }}"
        f"body {{ font-family: {font.get('family')}; font-size: {font.get('size_pt')}pt; "
        f"line-height: {int(tree_doc.get('line_height') or 150) / 100:.2f}; "
        f"text-align: {'justify' if flow.get('justify') else 'start'}; "
        f"orphans: {2 if flow.get('widow_orphan') else 0}; widows: {2 if flow.get('widow_orphan') else 0}; "
        f"hyphens: {'auto' if flow.get('hyphenate') else 'manual'}; "
        f"line-break: {cjk.get('line_break') or 'strict'}; }}"
    )
    parts = [f"<!doctype html><html><head><meta charset=\"utf-8\"><style>{style}</style></head><body>"]
    parts.append(f"<article data-page=\"{page.get('size')}\">")
    if tree_doc.get("title"):
        parts.append(f"<h1>{_esc(tree_doc['title'])}</h1>")
    for node in tree_doc.get("nodes") or []:
        role = node.get("role")
        text = _esc(str(node.get("text") or ""))
        if role == "heading":
            level = max(1, min(6, int(node.get("level") or 1)))
            parts.append(f"<h{level} id=\"{_esc(str(node.get('id')))}\">{text}</h{level}>")
        elif role == "list":
            parts.append(f"<p class=\"list\">{text}</p>")
        elif role == "quote":
            parts.append(f"<blockquote>{text}</blockquote>")
        elif role == "code":
            parts.append(f"<pre><code>{text}</code></pre>")
        elif role == "rule":
            parts.append("<hr>")
        else:
            parts.append(f"<p id=\"{_esc(str(node.get('id')))}\">{text}</p>")
    parts.append("</article></body></html>")
    return "".join(parts)


def print_plan(tree_doc: dict[str, Any]) -> dict[str, Any]:
    """平台打印器的最小输入：同一布局树 → 页面/字体/块角色/分页提示。"""
    return {
        "schema": "nf-layout-print/1",
        "page": tree_doc.get("page"),
        "margins": tree_doc.get("margins"),
        "font": tree_doc.get("font"),
        "line_height": tree_doc.get("line_height"),
        "flow": tree_doc.get("flow"),
        "toc": tree_doc.get("toc"),
        "blocks": tree_doc.get("nodes"),
        "tree_digest": tree_doc.get("tree_digest"),
    }


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-layout-preview/1",
        "id": envelope.get("id"),
        "page": compiled.get("page"),
        "content_mm": compiled.get("content_mm"),
        "font": compiled.get("font"),
        "outputs": compiled.get("outputs"),
    }
