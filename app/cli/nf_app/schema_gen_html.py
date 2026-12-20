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


def render_html(model: dict, digest6: str) -> str:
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
