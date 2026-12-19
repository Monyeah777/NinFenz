"""V7-80 review-pack CLI：nf review-pack export|show|read|annotate|import|merge|list|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import review_pack as rvp
from .common import Outcome

NL = chr(10)


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _b(flag) -> str:
    return "true" if flag else "false"


def _codes(issues) -> str:
    return ", ".join(i["code"] for i in issues) or "(none)"


def _render_export(r: dict) -> str:
    lines = [
        "review-pack export: " + r["package_id"] + " changed=" + _b(r["changed"]) + " already=" + _b(r["already"]) + " written=" + _b(r["written"]),
        "  title/doc: " + r["doc_id"] + " blocks=" + str(r["blocks_count"]) + " readonly=true source_editable=false",
        "  package: " + r["package_path"],
        "  view (可读 HTML，浏览器直接打开): " + r["html_path"],
        "  source: " + r["source"]["path"] + " sha256=" + r["source"]["file_sha256"] + " unchanged=" + _b(r["source"]["unchanged"]),
        "  pack_digest: " + r["pack_digest"],
        "  html_sha256: " + r["html_sha256"],
        "result_digest: " + r["result_digest"],
    ]
    return NL.join(lines)


def _render_show(r: dict) -> str:
    p = r["package"]
    sc = r["sidecar"]
    lines = [
        "review-pack show: " + p["id"] + " state=" + r["state"] + " readonly=true source_editable=false",
        "  title: " + p["title"] + "  doc: " + p["doc_id"] + " blocks=" + str(len(p["blocks"])),
        "  created_at=" + p["created_at"] + " by=" + p["by"],
        "  doc_digest: " + p["doc_digest"],
        "  pack_digest: " + p["pack_digest"],
        "  sidecar: state=" + sc["state"] + " annotations=" + str(sc["annotations_count"]),
        "  issues: " + _codes(r["issues"]),
    ]
    for b in p["blocks"]:
        lines.append("  [块 " + b["id"] + "] " + b["text"])
    lines.append("show_digest: " + r["show_digest"])
    return NL.join(lines)


def _render_annotate(r: dict) -> str:
    lines = [
        "review-pack annotate: " + r["annotation_id"] + " package=" + r["package_id"] + " changed=" + _b(r["changed"]) + " already=" + _b(r["already"]),
        "  block=" + r["annotation"]["block_id"] + " quote=" + r["annotation"]["quote"] + " by=" + r["annotation"]["by"] + " at=" + r["annotation"]["at"],
        "  sidecar: " + r["return_path"] + " annotations=" + str(r["annotations_count"]) + "（只写 sidecar，不改 package/真源）",
        "  return_digest: " + r["return_digest"],
        "result_digest: " + r["result_digest"],
    ]
    return NL.join(lines)


def _render_import(r: dict) -> str:
    c = r["counts"]
    lines = [
        "review-pack import: " + r["id"] + " package=" + r["package_id"] + " changed=" + _b(r["written"]) + " already=" + _b(r["already"]),
        "  annotations=" + str(c["annotations"]) + " resolved=" + str(c["resolved"]) + " unresolved=" + str(c["unresolved"]),
        "  return_digest: " + r["return_digest"],
    ]
    for g in r["anchors"]:
        if g["status"] == "resolved":
            lines.append("  [resolved] " + g["annotation_id"] + " -> block " + g["block_id"] + " offset=" + str(g["offset"]) + " occurrences=" + str(g["occurrences"]) + " quote_digest=" + g["quote_digest"])
        else:
            lines.append("  [unresolved:" + g["reason"] + "] " + g["annotation_id"] + " block=" + g["block_id"] + "（不乱挂，不合并）")
    lines.append("  imported_at: " + r["imported_at"])
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_merge(r: dict) -> str:
    lines = [
        "review-pack merge: import=" + r["import_id"] + " changed=" + _b(r["changed"]) + " already=" + _b(r["already"]) + " written=" + _b(r["written"]),
        "  merged: " + (", ".join(r["merged"]) or "(none)") + " | already_merged: " + (", ".join(r["already_merged"]) or "(none)"),
        "  skipped_unresolved: " + (", ".join(x["annotation_id"] + "(" + x["reason"] + ")" for x in r["skipped_unresolved"]) or "(none)"),
        "  store: " + str(r["store_path"]) + " merged_total=" + str(r["counts"]["merged_total"]),
        "  store_digest: " + str(r["store_digest"]),
        "  merged_at: " + r["merged_at"] + " merge_by: " + r["merge_by"] + " reason: " + r["reason"],
        "  merge_digest: " + r["merge_digest"],
        "result_digest: " + r["result_digest"],
    ]
    return NL.join(lines)


def _render_list(r: dict) -> str:
    c = r["counts"]
    lines = ["review-pack list: packages=" + str(c["packages"]) + " current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid_packages=" + str(c["invalid_packages"])
             + " imports=" + str(c["imports"]) + " stores=" + str(c["stores"]) + " merged_annotations=" + str(c["merged_annotations"])]
    for p in r["packages"]:
        lines.append("  package " + p["id"] + " state=" + p["state"] + " blocks=" + str(p["blocks_count"]) + " sidecar=" + str(p["sidecar_annotations"])
                     + " title=" + p["title"] + " pack_digest=" + p["pack_digest"])
    for bad in r["invalid_packages"]:
        lines.append("  invalid package " + bad["path"] + " [" + bad["code"] + "] " + bad["message"])
    for i in r["imports"]:
        lines.append("  import " + i["id"] + " state=" + i["state"] + " package=" + i["package_id"] + " resolved=" + str(i["resolved"]) + " unresolved=" + str(i["unresolved"]))
    for s in r["stores"]:
        lines.append("  store " + s["doc_id"] + " state=" + s["state"] + " annotations=" + str(s["annotations"]))
    lines.append("list_digest: " + r["list_digest"])
    return NL.join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = ["review-pack verify: state=" + r["state"] + " verified=" + _b(r["verified"]) + " scope=" + r["scope"]["kind"] + "/" + str(r["scope"]["target"]),
             "  counts: packages=" + str(c["packages"]) + " (current=" + str(c["valid_packages"]) + " stale=" + str(c["stale_packages"]) + " invalid=" + str(c["invalid_packages"]) + ")"
             + " imports=" + str(c["imports"]) + " stores=" + str(c["stores"]) + " merged=" + str(c["merged_annotations"]),
             "  issues: invalid=" + str(c["invalid"]) + " stale=" + str(c["stale"]),
             "  state_digest: " + str(r["state_digest"])]
    for i in r["issues"]:
        lines.append("    - [" + i["kind"] + "] " + i["code"] + ": " + i["message"] + " (" + i["path"] + ")")
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def cmd_export(args) -> Outcome:
    rec = rvp.export_doc(_root(args), getattr(args, "doc"), at=getattr(args, "at", None), by=getattr(args, "by", None))
    return Outcome(result=rec, human=_render_export(rec))


def cmd_show(args) -> Outcome:
    rec = rvp.show_package(_root(args), getattr(args, "package"))
    return Outcome(result=rec, human=_render_show(rec))


def cmd_read(args) -> Outcome:
    rec = rvp.read_package(_root(args), getattr(args, "package"), block_id=getattr(args, "block", None), fmt=getattr(args, "format", "text"))
    return Outcome(result=rec, human=rec["text"].rstrip(NL))


def cmd_annotate(args) -> Outcome:
    rec = rvp.annotate(_root(args), getattr(args, "package"), block_id=getattr(args, "block"), quote=getattr(args, "quote"),
                       comment=getattr(args, "comment"), by=getattr(args, "by"), at=getattr(args, "at", None), ann_id=getattr(args, "id", None))
    return Outcome(result=rec, human=_render_annotate(rec))


def cmd_import(args) -> Outcome:
    rec = rvp.import_return(_root(args), getattr(args, "package"), return_file=getattr(args, "return_file", None), at=getattr(args, "at", None))
    return Outcome(result=rec, human=_render_import(rec))


def cmd_merge(args) -> Outcome:
    rec = rvp.merge_import(_root(args), getattr(args, "import_ref"), confirm=bool(getattr(args, "confirm", False)),
                           by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    return Outcome(result=rec, human=_render_merge(rec))


def cmd_list(args) -> Outcome:
    rec = rvp.list_packs(_root(args))
    return Outcome(result=rec, human=_render_list(rec))


def cmd_verify(args) -> Outcome:
    rec = rvp.verify(_root(args), getattr(args, "target", None), getattr(args, "expect_digest", None))
    return Outcome(result=rec, human=_render_verify(rec))
