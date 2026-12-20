"""V7-83 style-pack CLI（纯 Python）：list/show/preview/apply/diff/export/import/verify/render-docx。"""
from __future__ import annotations

import json

from .. import style_pack as sp
from .common import Outcome

NL = chr(10)


def _root(args):
    return getattr(args, "root", None)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _token_lines(t: dict) -> list:
    return [
        "  font_family: " + t["font_family"],
        "  font_size_pt: " + str(t["font_size_pt"]) + "  line_height: " + sp._line_height_css(t["line_height"])
        + " (tokens.line_height=" + str(t["line_height"]) + ")  paragraph_spacing_pt: " + str(t["paragraph_spacing_pt"]),
        "  heading_sizes_pt: " + _j(t["heading_sizes_pt"]),
        "  margins_pt: " + _j(t["margins_pt"]),
        "  cover: " + _j(t["cover"]),
        "  colors: " + _j(t["colors"]),
        "  formats: " + ", ".join(sp.FORMATS),
    ]


def _preview_human(p: dict) -> str:
    lines = ["style-pack preview: " + p["style"]["id"] + "@" + p["style"]["version"]
             + " pack_digest=" + p["style"]["pack_digest"]]
    lines += _token_lines(p["tokens"])
    lines.append("  css_sha256_chars: " + str(len(p["css"])) + " preview_digest=" + p["preview_digest"])
    lines.append("--- CSS ---")
    lines.append(p["css"].rstrip(NL))
    lines.append("--- HTML sample ---")
    lines.append(p["html"].rstrip(NL))
    lines.append("result_digest: " + p["result_digest"])
    return NL.join(lines)


def cmd_list(args) -> Outcome:
    r = sp.list_packs(_root(args))
    lines = ["style-pack list: count=" + str(r["count"]) + " invalid=" + str(r["invalid_count"])]
    for p in r["packs"]:
        lines.append("  " + p["id"] + " " + p["version"] + " \"" + p["name"] + "\" font=" + p["font_family"]
                     + " size=" + str(p["font_size_pt"]) + "pt line_height=" + str(p["line_height"])
                     + " pack_digest=" + p["pack_digest"])
    for bad in r["invalid"]:
        lines.append("  invalid " + bad["file"] + ": " + bad["message"])
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_show(args) -> Outcome:
    r = sp.show(_root(args), args.style)
    lines = ["style-pack show: " + r["pack"]["id"] + "@" + r["pack"]["version"] + " name=\"" + r["pack"]["name"] + "\""
             + " state=" + r["state"] + " pack_digest=" + r["pack"]["pack_digest"],
             "  created_at: " + r["pack"]["created_at"] + " created_by: " + r["pack"]["created_by"]]
    if "description" in r["pack"]:
        lines.append("  description: " + r["pack"]["description"])
    lines.append(_preview_human(r["preview"]))
    return Outcome(result=r, human=NL.join(lines))


def cmd_preview(args) -> Outcome:
    r = sp.preview(_root(args), args.style)
    return Outcome(result=r, human=_preview_human(r))


def cmd_apply(args) -> Outcome:
    r = sp.apply(_root(args), args.doc, args.style, at=getattr(args, "at", None), by=getattr(args, "by", None),
                 expect_digest=getattr(args, "expect_digest", None))
    lines = ["style-pack apply: doc=" + r["doc_id"] + " format=" + r["doc_format"] + " -> " + r["style_ref"]["id"]
             + "@" + r["style_ref"]["version"],
             "  content_digest: " + r["content_digest"] + " (preserved=" + ("true" if r["content_preserved"] else "false")
             + ", source_modified=" + ("true" if r["source_modified"] else "false") + ")",
             "  words=" + str(r["words"]) + " chars=" + str(r["chars"]) + " blocks=" + str(r["blocks_count"])
             + " headings=" + str(r["headings_count"]),
             "  style_changed=" + ("true" if r["style_changed"] else "false") + " already=" + ("true" if r["already"] else "false")
             + " changed=" + ("true" if r["changed"] else "false"),
             "  css_chars=" + str(len(r["css"])) + " styled_html_chars=" + str(len(r["styled_html"]))
             + " styled_markdown_chars=" + str(len(r["styled_markdown"])),
             "  render_digest: " + r["render_digest"],
             "  state: " + r["state_path"] + " state_digest=" + r["state_digest"] + " history=" + str(r["history_count"]),
             "  applied_at=" + r["applied_at"] + " applied_by=" + r["applied_by"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_diff(args) -> Outcome:
    r = sp.diff(_root(args), args.style_a, args.style_b)
    lines = ["style-pack diff: " + r["left"]["id"] + "@" + r["left"]["version"] + " -> " + r["right"]["id"] + "@"
             + r["right"]["version"] + " no_changes=" + ("true" if r["no_changes"] else "false")
             + " changed=" + str(r["changed_count"]) + " meta_changes=" + str(len(r["meta_changes"]))]
    for ch in r["changed"]:
        lines.append("  ~ " + ch["path"] + ": " + _j(ch["old"]) + " -> " + _j(ch["new"]))
    for mc in r["meta_changes"]:
        lines.append("  * " + mc["path"] + ": " + _j(mc["old"]) + " -> " + _j(mc["new"]))
    if r["no_changes"]:
        lines.append("  no_changes: 两个样式包 tokens 与 name/version 相同")
    left, right = r["preview"]["left"], r["preview"]["right"]
    lines.append("--- LEFT preview " + r["left"]["id"] + "@" + r["left"]["version"] + " (css + sample) ---")
    lines.append(left["css"].rstrip(NL))
    lines.append(left["html"].rstrip(NL))
    lines.append("--- RIGHT preview " + r["right"]["id"] + "@" + r["right"]["version"] + " (css + sample) ---")
    lines.append(right["css"].rstrip(NL))
    lines.append(right["html"].rstrip(NL))
    lines.append("diff_digest: " + r["diff_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_export(args) -> Outcome:
    r = sp.export(_root(args), args.style, args.out)
    lines = ["style-pack export: " + r["style_id"] + "@" + r["style_version"] + " -> " + r["out"],
             "  pack_digest: " + r["pack_digest"],
             "  pack_sha256: " + r["pack_sha256"] + " bytes=" + str(r["bytes"]),
             "  export_digest: " + r["export_digest"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_import(args) -> Outcome:
    r = sp.import_pack(_root(args), args.file, expect_digest=getattr(args, "expect_digest", None))
    lines = ["style-pack import: " + r["style_id"] + "@" + r["style_version"] + " already=" + ("true" if r["already"] else "false"),
             "  pack_digest: " + r["pack_digest"] + " pack_sha256: " + r["pack_sha256"] + " bytes=" + str(r["bytes"]),
             "  written: " + (", ".join(r["written"]) if r["written"] else "(none)"),
             "  source_file: " + r["source_file"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_render_docx(args) -> Outcome:
    r = sp.render_docx(_root(args), args.style, args.doc, args.out, at=getattr(args, "at", None),
                       by=getattr(args, "by", None), expect_digest=getattr(args, "expect_digest", None))
    lines = ["style-pack render-docx: " + r["style_ref"]["id"] + "@" + r["style_ref"]["version"]
             + " -> " + r["out"],
             "  bytes=" + str(r["bytes"]) + " sha256=" + r["sha256"],
             "  content_digest: " + r["content_digest"] + " (preserved=" + ("true" if r["content_preserved"] else "false")
             + ", source_modified=" + ("true" if r["source_modified"] else "false") + ")",
             "  words=" + str(r["words"]) + " chars=" + str(r["chars"]) + " blocks=" + str(r["blocks_count"])
             + " headings=" + str(r["headings_count"]),
             "  parts: " + ", ".join(r["docx_parts"]) + " (zip_timestamp=" + r["zip_timestamp"] + ")",
             "  rendered_at=" + r["rendered_at"] + " rendered_by=" + r["rendered_by"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_verify(args) -> Outcome:
    r = sp.verify(_root(args), getattr(args, "style", None), getattr(args, "expect_digest", None))
    c = r["counts"]
    lines = ["style-pack verify: state=" + r["state"] + " verified=" + ("true" if r["verified"] else "false")
             + " packs=" + str(c["valid_packs"]) + "/" + str(c["packs"])
             + " docs=" + str(c["valid_docs"]) + "/" + str(c["docs"])
             + " stale_docs=" + str(c["stale_docs"]) + " invalid_docs=" + str(c["invalid_docs"])
             + " issues=" + str(c["issues"])]
    for p in r["packs"]:
        lines.append("  pack " + str(p["id"]) + " " + str(p["version"]) + " state=" + p["state"])
    for d in r["docs"]:
        lines.append("  doc " + str(d["doc_id"]) + " " + str(d["doc_format"]) + " style=" + str(d["style_id"])
                     + "@" + str(d["style_version"]) + " state=" + d["state"])
    for i in r["issues"]:
        lines.append("  issue [" + i["kind"] + "] " + i["code"] + ": " + i["message"])
    lines.append("state_digest: " + r["state_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))
