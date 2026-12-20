"""V7-81 schema-gen HTML form：从编译后的声明式 source 生成静态 HTML 表单（只生成 HTML，不含提交后端）。"""
from __future__ import annotations

import html as _html
from pathlib import Path
from typing import Any

from . import schema_gen as sg
from .errors import AppError

HTML_SCHEMA = "nf-schema-gen-form-html/1"


def _esc(value: Any) -> str:
    return _html.escape(str(value), quote=True)


def _attrs(field: dict) -> str:
    out = ['id="nf-f-' + _esc(field["name"]) + '"', 'name="' + _esc(field["name"]) + '"']
    c = field.get("constraints") or {}
    if "pattern" in c:
        out.append('pattern="' + _esc(c["pattern"]) + '"')
    if "minLength" in c:
        out.append('minlength="' + str(c["minLength"]) + '"')
    if "maxLength" in c:
        out.append('maxlength="' + str(c["maxLength"]) + '"')
    if "minimum" in c:
        out.append('min="' + str(c["minimum"]) + '"')
    if "maximum" in c:
        out.append('max="' + str(c["maximum"]) + '"')
    if field.get("required"):
        out.append("required")
    if field.get("description"):
        out.append('aria-describedby="nf-d-' + _esc(field["name"]) + '"')
    return " ".join(out)


def _field_html(field: dict) -> list[str]:
    name = field["name"]
    label = _esc(field.get("label") or name)
    req = " *" if field.get("required") else ""
    widget = field.get("widget") or "text"
    has_default = bool(field.get("has_default"))
    default = field.get("default")
    lines: list[str] = []
    if widget == "radio":
        lines.append('    <div class="nf-field nf-radio" role="radiogroup" aria-labelledby="nf-l-' + _esc(name) + '">')
        lines.append('      <span class="nf-label" id="nf-l-' + _esc(name) + '">' + label + req + "</span>")
        for opt in field.get("options") or []:
            val = "" if opt["value"] is None else str(opt["value"])
            checked = " checked" if has_default and str(default) == val else ""
            lines.append('      <label><input type="radio" name="' + _esc(name) + '" value="' + _esc(val) + '"'
                         + (" required" if field.get("required") else "") + checked + "> " + _esc(opt["label"]) + "</label>")
        if field.get("description"):
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(name) + '">' + _esc(field["description"]) + "</p>")
        lines.append("    </div>")
        return lines
    base = _attrs(field)
    if widget == "textarea":
        lines.append('    <div class="nf-field">')
        lines.append('      <label for="nf-f-' + _esc(name) + '">' + label + req + "</label>")
        body = _esc(default) if has_default and default is not None else ""
        lines.append("      <textarea " + base + ' rows="4">' + body + "</textarea>")
    elif widget == "select":
        lines.append('    <div class="nf-field">')
        lines.append('      <label for="nf-f-' + _esc(name) + '">' + label + req + "</label>")
        lines.append("      <select " + base + ">")
        for opt in field.get("options") or []:
            val = "" if opt["value"] is None else str(opt["value"])
            sel = " selected" if has_default and str(default) == val else ""
            lines.append('        <option value="' + _esc(val) + '"' + sel + ">" + _esc(opt["label"]) + "</option>")
        lines.append("      </select>")
    elif widget == "checkbox":
        checked = " checked" if has_default and default is True else ""
        lines.append('    <div class="nf-field nf-check">')
        lines.append('      <label><input type="checkbox" ' + base + ' value="true"' + checked + "> " + label + req + "</label>")
    else:
        itype = "email" if widget == "email" else ("number" if widget == "number" else "text")
        attrs = base
        if has_default and default is not None and itype in ("text", "email", "number"):
            attrs += ' value="' + _esc(default) + '"'
        lines.append('    <div class="nf-field">')
        lines.append('      <label for="nf-f-' + _esc(name) + '">' + label + req + "</label>")
        lines.append('      <input type="' + itype + '" ' + attrs + ">")
    if field.get("description"):
        lines.append('      <p class="nf-hint" id="nf-d-' + _esc(name) + '">' + _esc(field["description"]) + "</p>")
    lines.append("    </div>")
    return lines


def _scalar_html_value(value: Any) -> str:
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def _full_attrs(widget: str, constraints: dict, required: bool, id_value: str, name_value: str,
                description: str, ftype: str) -> str:
    out = ['id="' + _esc(id_value) + '"', 'name="' + _esc(name_value) + '"']
    if "pattern" in constraints:
        out.append('pattern="' + _esc(constraints["pattern"]) + '"')
    if "minLength" in constraints:
        out.append('minlength="' + str(constraints["minLength"]) + '"')
    if "maxLength" in constraints:
        out.append('maxlength="' + str(constraints["maxLength"]) + '"')
    if "minimum" in constraints:
        out.append('min="' + _esc(constraints["minimum"]) + '"')
    if "maximum" in constraints:
        out.append('max="' + _esc(constraints["maximum"]) + '"')
    if widget == "number":
        if "multipleOf" in constraints:
            out.append('step="' + _esc(constraints["multipleOf"]) + '"')
        elif ftype == "number":
            out.append('step="any"')
    if "format" in constraints:
        out.append('data-nf-format="' + _esc(constraints["format"]) + '"')
    if required:
        out.append("required")
    if description:
        out.append('aria-describedby="nf-d-' + _esc(id_value) + '"')
    return " ".join(out)


def _render_full_scalar(label: str, node: dict, name_value: str, id_value: str, required: bool) -> list[str]:
    widget = node.get("widget") or "text"
    constraints = node.get("constraints") or {}
    description = node.get("description") or ""
    options = node.get("options") or []
    has_default = "default" in node
    default = node.get("default")
    req = " *" if required else ""
    lines: list[str] = []
    if widget == "radio":
        lines.append('    <div class="nf-field nf-radio" role="radiogroup" aria-labelledby="nf-l-' + _esc(id_value) + '">')
        lines.append('      <span class="nf-label" id="nf-l-' + _esc(id_value) + '">' + _esc(label) + req + "</span>")
        for opt in options:
            val = _scalar_html_value(opt["value"])
            checked = " checked" if has_default and _scalar_html_value(default) == val else ""
            lines.append('      <label><input type="radio" name="' + _esc(name_value) + '" value="' + _esc(val) + '"'
                         + (" required" if required else "") + checked + "> " + _esc(opt["label"]) + "</label>")
        if description:
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
        lines.append("    </div>")
        return lines
    attrs = _full_attrs(widget, constraints, required, id_value, name_value, description, str(node.get("type", "")))
    if widget == "hidden":
        value = _scalar_html_value(default) if has_default else ""
        lines.append('    <input type="hidden" ' + attrs + ' value="' + _esc(value) + '">')
        return lines
    lines.append('    <div class="nf-field">')
    lines.append('      <label for="nf-f-' + _esc(id_value) + '">' + _esc(label) + req + "</label>")
    if widget == "textarea":
        body = _esc(default) if has_default and default is not None else ""
        lines.append("      <textarea " + attrs + ' rows="4">' + body + "</textarea>")
    elif widget == "select":
        lines.append("      <select " + attrs + ">")
        for opt in options:
            val = _scalar_html_value(opt["value"])
            sel = " selected" if has_default and _scalar_html_value(default) == val else ""
            lines.append('        <option value="' + _esc(val) + '"' + sel + ">" + _esc(opt["label"]) + "</option>")
        lines.append("      </select>")
    elif widget == "checkbox":
        checked = " checked" if has_default and default is True else ""
        lines.append('      <label><input type="checkbox" ' + attrs + ' value="true"' + checked + "> " + _esc(label) + req + "</label>")
    else:
        itype = "email" if widget == "email" else ("number" if widget == "number" else "text")
        if has_default and default is not None:
            attrs += ' value="' + _esc(default) + '"'
        lines.append('      <input type="' + itype + '" ' + attrs + ">")
    if description:
        lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
    lines.append("    </div>")
    return lines


def _render_full_bare(node: dict, label: str) -> list[str]:
    # 仅用于不需要展开子字段的标量/截断节点；带结构节点走 _render_full_node
    return _render_full_node(node, label, "", "", False)


def _render_full_node(node: dict, label: str, name_value: str, id_value: str, required: bool) -> list[str]:
    description = node.get("description") or ""
    node_type = node.get("type") or "any"
    label_esc = _esc(label or node_type)
    req = " *" if required else ""
    lines: list[str] = []
    if node.get("recursive") and not (node.get("fields") or node.get("items")):
        lines.append('    <fieldset class="nf-field nf-recursive" data-nf-ref="' + _esc(node.get("ref", "")) + '">')
        lines.append("      <legend>" + label_esc + req + "</legend>")
        if description:
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
        lines.append('      <p class="nf-recursive-note">递归引用 <code>' + _esc(node.get("ref", "")) + "</code>（静态表单展开已截断，完整结构见 form.json）</p>")
        lines.append("    </fieldset>")
        return lines
    fields = node.get("fields")
    variants = node.get("variants")
    allof = node.get("allOf")
    if variants is not None:
        mode = node_type if node_type in ("oneOf", "anyOf") else "oneOf"
        lines.append('    <fieldset class="nf-field nf-variants" id="nf-g-' + _esc(id_value) + '" data-nf-mode="' + _esc(mode) + '">')
        lines.append("      <legend>" + label_esc + req + "</legend>")
        if description:
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
        for i, variant in enumerate(variants):
            vlabel = "分支 " + str(i + 1) + " (" + str(variant.get("type", "any")) + ")"
            lines.append('      <fieldset class="nf-variant" data-nf-variant="' + str(i) + '">')
            lines.append("        <legend>" + _esc(vlabel) + "</legend>")
            lines.extend(_render_full_node(variant, vlabel, name_value, id_value + "-v" + str(i), False))
            lines.append("      </fieldset>")
        lines.append("    </fieldset>")
        return lines
    if allof is not None and fields is None:
        if node.get("widget") == "group" or node_type == "allOf":
            lines.append('    <fieldset class="nf-field nf-allof" id="nf-g-' + _esc(id_value) + '" data-nf-allof="' + str(len(allof)) + '">')
            lines.append("      <legend>" + label_esc + req + "</legend>")
            if description:
                lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
            for i, part in enumerate(allof):
                plabel = "allOf " + str(i + 1) + " (" + str(part.get("type", "any")) + ")"
                lines.append('      <fieldset class="nf-allof-part" data-nf-allof-part="' + str(i) + '">')
                lines.append("        <legend>" + _esc(plabel) + "</legend>")
                if part.get("fields") is not None:
                    lines.extend(_render_full_node(part, plabel, name_value, id_value + "-a" + str(i), False))
                else:
                    lines.extend(_render_full_scalar(plabel, part, name_value, id_value + "-a" + str(i), False))
                lines.append("      </fieldset>")
            lines.append("    </fieldset>")
            return lines
        lines.extend(_render_full_scalar(label, node, name_value, id_value, required))
        lines.append('    <p class="nf-hint nf-allof-note" data-nf-allof="' + str(len(allof)) + '">该字段由 allOf 组合约束；全部约束见 form.json / docs.md。</p>')
        return lines
    if "items" in node:
        lines.append('    <fieldset class="nf-field nf-array" id="nf-g-' + _esc(id_value) + '" data-nf-array="' + _esc(name_value or id_value) + '" data-nf-type="array">')
        lines.append("      <legend>" + label_esc + req + "</legend>")
        if description:
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
        lines.append('      <template data-nf-template="' + _esc(name_value or id_value) + '">')
        item = node.get("items") or {"type": "any", "widget": "text", "constraints": {}, "options": [], "description": ""}
        lines.extend(_render_full_node(item, "数组元素", (name_value or id_value) + "[]", id_value + "-item", False))
        lines.append("      </template>")
        lines.append('      <button type="button" class="nf-array-add" data-nf-add="' + _esc(name_value or id_value) + '">添加一项</button>')
        if node.get("contains") is not None:
            lines.append('      <p class="nf-hint nf-contains-note">数组需满足 contains 约束（见 form.json / docs.md）。</p>')
        lines.append("    </fieldset>")
        return lines
    if fields is not None:
        lines.append('    <fieldset class="nf-field nf-group" id="nf-g-' + _esc(id_value) + '" data-nf-type="object">')
        lines.append("      <legend>" + label_esc + req + "</legend>")
        if description:
            lines.append('      <p class="nf-hint" id="nf-d-' + _esc(id_value) + '">' + _esc(description) + "</p>")
        by_name = {f["name"]: f for f in fields}
        sections = node.get("sections") or [{"name": "General", "field_names": [f["name"] for f in fields]}]
        emitted: set = set()
        for sec in sections:
            lines.append('      <fieldset class="nf-section" data-nf-section="' + _esc(sec["name"]) + '">')
            lines.append("        <legend>" + _esc(sec["name"]) + "</legend>")
            for fname in sec.get("field_names") or []:
                child = by_name.get(fname)
                if child is None:
                    continue
                emitted.add(fname)
                child_name = (name_value + "[" + fname + "]") if name_value else fname
                lines.extend(_render_full_node(child, child.get("label") or fname, child_name, id_value + "-" + fname,
                                               bool(child.get("required"))))
            lines.append("      </fieldset>")
        for child in fields:
            if child["name"] in emitted:
                continue
            fname = child["name"]
            child_name = (name_value + "[" + fname + "]") if name_value else fname
            lines.extend(_render_full_node(child, child.get("label") or fname, child_name, id_value + "-" + fname,
                                           bool(child.get("required"))))
        if node.get("additionalProperties") is False:
            lines.append('      <p class="nf-hint nf-closed">不允许额外字段（additionalProperties=false）。</p>')
        elif node.get("additionalPropertiesSchema") is not None:
            lines.append('      <p class="nf-hint nf-open">允许额外字段，值的 schema 见 form.json 的 additionalPropertiesSchema。</p>')
        if node.get("patternProperties"):
            lines.append('      <p class="nf-hint nf-pattern-properties">存在按属性名正则校验的 patternProperties（见 form.json）。</p>')
        if node.get("propertyNames") is not None:
            lines.append('      <p class="nf-hint nf-property-names">属性名需满足 propertyNames 约束（见 form.json）。</p>')
        if allof is not None:
            lines.append('      <p class="nf-hint nf-allof-note" data-nf-allof="' + str(len(allof)) + '">该对象由 allOf 合并而来；全部约束见 form.json / docs.md。</p>')
        lines.append("    </fieldset>")
        return lines
    return _render_full_scalar(label, node, name_value, id_value, required)


def render_full_html(model: dict, digest6: str) -> str:
    form = sg.full_form_document(model, digest6)
    lines = [
        "<!DOCTYPE html>",
        "<!-- nf-schema-gen-form-html/1 source_digest=" + digest6 + " -->",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="nf-schema-id" content="' + _esc(model["id"]) + '">',
        '<meta name="nf-source-digest" content="' + _esc(digest6) + '">',
        '<meta name="nf-schema-dialect" content="full">',
        "<title>" + _esc(model["title"]) + " — nf form</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:48rem;margin:2rem auto;padding:0 1rem}",
        ".nf-field{margin:1rem 0}.nf-label,label{font-weight:600}.nf-hint{color:#555;font-size:.9em}",
        "fieldset{margin:1.5rem 0;border:1px solid #bbb;padding:1rem}input,select,textarea{width:100%;max-width:32rem}",
        ".nf-array,.nf-variants,.nf-variant,.nf-section,.nf-allof-part{margin:1rem 0}.nf-recursive{border-style:dashed}</style>",
        "</head>",
        "<body>",
        "<h1>" + _esc(model["title"]) + "</h1>",
        '<p class="nf-version">version ' + _esc(model["version"]) + " · schema " + _esc(model["id"]) + " · source_digest " + _esc(digest6) + "</p>",
        '<p class="nf-note">静态 HTML 表单（仅生成；不含提交后端；校验规则见 form.json / validator.py）。</p>',
    ]
    if model.get("description"):
        lines.append('<p class="nf-description">' + _esc(model["description"]) + "</p>")
    lines.append('<form method="post" action="" data-nf-no-backend="true" data-nf-schema-dialect="full">')
    by_name = {f["name"]: f for f in form["fields"]}
    for sec in form["sections"]:
        lines.append("  <fieldset>")
        lines.append("    <legend>" + _esc(sec["name"]) + "</legend>")
        for fname in sec["field_names"]:
            f = by_name.get(fname)
            if f is not None:
                lines.extend(_render_full_node(f, f.get("label") or fname, fname, fname, bool(f.get("required"))))
        lines.append("  </fieldset>")
    lines.append("</form>")
    lines.append("</body>")
    lines.append("</html>")
    return "\n".join(lines) + "\n"

def render_html(model: dict, digest6: str) -> str:
    if model.get("dialect") == "full":
        return render_full_html(model, digest6)
    by_name = {f["name"]: f for f in model["fields"]}
    lines = [
        "<!DOCTYPE html>",
        "<!-- nf-schema-gen-form-html/1 source_digest=" + digest6 + " -->",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="nf-schema-id" content="' + _esc(model["id"]) + '">',
        '<meta name="nf-source-digest" content="' + _esc(digest6) + '">',
        "<title>" + _esc(model["title"]) + " — nf form</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:48rem;margin:2rem auto;padding:0 1rem}",
        ".nf-field{margin:1rem 0}.nf-label,label{font-weight:600}.nf-hint{color:#555;font-size:.9em}",
        "fieldset{margin:1.5rem 0;border:1px solid #bbb;padding:1rem}input,select,textarea{width:100%;max-width:32rem}</style>",
        "</head>",
        "<body>",
        "<h1>" + _esc(model["title"]) + "</h1>",
        '<p class="nf-version">version ' + _esc(model["version"]) + " · schema " + _esc(model["id"]) + " · source_digest " + _esc(digest6) + "</p>",
        '<p class="nf-note">静态 HTML 表单（仅生成；不含提交后端；校验规则见 form.json / validator.py）。</p>',
    ]
    if model.get("description"):
        lines.append('<p class="nf-description">' + _esc(model["description"]) + "</p>")
    lines.append('<form method="post" action="" data-nf-no-backend="true">')
    for sec in model["sections"]:
        lines.append("  <fieldset>")
        lines.append("    <legend>" + _esc(sec["name"]) + "</legend>")
        for fname in sec["field_names"]:
            f = by_name.get(fname)
            if f is not None:
                lines.extend(_field_html(f))
        lines.append("  </fieldset>")
    lines.append("</form>")
    lines.append("</body>")
    lines.append("</html>")
    return "\n".join(lines) + "\n"


def form_html(*, project=None, source=None, out=None) -> dict:
    project_dir, source_path, out_dir, raw, model, digest6 = sg._load_inputs(project, source, None)
    text = render_html(model, digest6)
    data = text.encode("utf-8")
    res: dict[str, Any] = {
        "schema": HTML_SCHEMA,
        "id": model["id"],
        "title": model["title"],
        "version": model["version"],
        "source_digest": digest6,
        "html": text,
        "html_sha256": sg.sha256_hex(data),
        "html_bytes": len(data),
    }
    if out is not None:
        p = Path(out).expanduser()
        if p.exists() and p.is_dir():
            raise AppError("NF-SCG-001", message="HTML 表单 --out 不能是目录: %s" % p, path=str(p),
                           fix="给一个普通文件路径，如 --out form.html")
        sg._atomic_write(p, data)
        res["out"] = str(p.resolve())
    res["result_digest"] = sg._digest_lf(res)
    return res
