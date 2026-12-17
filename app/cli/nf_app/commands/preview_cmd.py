"""V6-37 形态专用预览 CLI：nf preview build/show/verify/source（全部只读）。

- build：内联 artifact（nf-projection-graph/1 → longform；nf-card-deck/1 → cards；nf-qa-set/1 → qa）
  或 root + 引用，生成 nf-form-preview/1（形态化 blocks / pages / list + source_links + export_parity + preview_html）。
- show：按 root 中真实 artifact（--graph/--deck/--qaset，可 --digest 读历史快照）生成同一预览。
- verify：复算 preview_digest/html digest/id、真实 export 可见文本 parity、stale、source anchor；valid=false 时照常返回报告（exit 0）。
- source：按 --item/--anchor 回源（root 时真实读 point/数字/图文件并复算 digest；缺失/过期给 state+issues，不造假链接）。
- 全部只读：零写用户数据根（export parity 只在系统临时目录，结束清理），免 consent；不联网、不执行脚本/eval。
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
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _read_json(path: str | None, what: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-E-004", message=f"读不到{what}文件：{path}（{exc}）", fix="检查路径；或把 JSON 放文件用 - 表 stdin") from exc
    else:
        raise AppError("NF-E-003", message=f"缺少{what}文件", fix="给出 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-E-002", message=f"{what} JSON 解析失败：{exc}", fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _issues_lines(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! [%s] %s %s: %s -> 修：%s" % (it.get("severity", "error"), it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _preview_lines(res: dict[str, Any], title: str = "形态专用预览") -> list[str]:
    v = res.get("view") or {}
    ep = res.get("export_parity") or {}
    art = res.get("artifact") or {}
    lines = [
        "%s：%s · form=%s@%s · view=%s items=%s pages=%s empty=%s" % (
            title, res.get("id"), res.get("form_id"), res.get("form_version"), v.get("kind"),
            v.get("item_count"), len(res.get("pages") or []), v.get("empty")),
        "  artifact: kind=%s id=%s digest=%s%s" % (
            art.get("kind"), art.get("id"), art.get("digest"),
            " (historical)" if art.get("historical") else ""),
        "  preview_digest=%s · preview_html_digest=%s" % (res.get("preview_digest"), res.get("preview_html_digest")),
        "  export_parity: format=%s aligned=%s preview_text=%s expected_text=%s export=%s file=%s bytes=%s" % (
            ep.get("format"), ep.get("aligned"), ep.get("preview_text_digest"), ep.get("expected_text_digest"),
            ep.get("export_digest"), (ep.get("export_file") or {}).get("name"), (ep.get("export_file") or {}).get("bytes")),
    ]
    if ep.get("aligned") is not True and ep.get("mismatch"):
        mm = ep.get("mismatch") or {}
        fd = mm.get("first_diff") or {}
        lines.append("  MISMATCH at_char=%s expected=%r actual=%r" % (fd.get("at_char"), fd.get("expected"), fd.get("actual")))
    if v.get("kind") == "pages":
        lines.append("  分页（page_capacity=%s · page_count=%s）：" % (v.get("page_capacity"), v.get("page_count")))
        for p in res.get("pages") or []:
            lines.append("    page %s/%s index=%s: %s" % (
                p.get("page_number"), p.get("page_count"), p.get("page_index"),
                " | ".join("%s[%s]" % (c.get("id"), c.get("role")) for c in p.get("items") or [])))
    for it in (res.get("items") or [])[:40]:
        if res.get("form_id") == "qa":
            lines.append("  [%s] %s · %s%r -> %s" % (
                it.get("status"), it.get("id"), "resolved=" + str(it.get("resolved")), it.get("question"), str(it.get("answer"))[:80]))
        elif res.get("form_id") == "cards":
            lines.append("  [p%s] %s · %-7s %r · %s" % (
                it.get("page_index"), it.get("id"), it.get("role"), it.get("title"), str(it.get("text") or "")[:60]))
        else:
            lines.append("  #%s %-9s %s" % (it.get("ordinal"), it.get("role"), str(it.get("text") or "")[:80]))
    if len(res.get("items") or []) > 40:
        lines.append("  … 其余 %s 项见 --json result.items" % (len(res.get("items") or []) - 40))
    if res.get("source_links"):
        lines.append("  source_links（锚点回源，anchor 唯一）：")
        for l in res["source_links"][:20]:
            lines.append("    [%s] %s/%s@v%s state=%s path=%s digest=%s" % (
                l.get("anchor"), l.get("kind"), l.get("ref"), l.get("version"), l.get("state"), l.get("path"), str(l.get("digest"))[:16]))
        if len(res["source_links"]) > 20:
            lines.append("    … 其余 %s 条见 --json result.source_links" % (len(res["source_links"]) - 20))
    lines.extend(_issues_lines(res.get("issues")))
    return lines


def _common_build_req(args) -> dict[str, Any]:
    req: dict[str, Any] = {"format": getattr(args, "format", None) or "md"}
    if getattr(args, "form", None):
        req["form_id"] = args.form
    if getattr(args, "page_capacity", None) is not None:
        req["page_capacity"] = args.page_capacity
    return req


def cmd_build(args) -> Outcome:
    req = _common_build_req(args)
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    doc = _read_json(args.file, "preview artifact")
    req["artifact"] = doc
    res = core.call_ok("preview-build", req)
    return Outcome(result=res, human="\n".join(_preview_lines(res, "形态专用预览（build）")))


def cmd_show(args) -> Outcome:
    req = _common_build_req(args)
    if getattr(args, "file", None):
        req["artifact"] = _read_json(args.file, "preview artifact")
    else:
        req["root"] = str(_root(args))
        art: dict[str, Any] | None = None
        if getattr(args, "graph", None):
            art = {"kind": "projection_graph", "id": args.graph}
        elif getattr(args, "deck", None):
            art = {"kind": "card_deck", "id": args.deck}
        elif getattr(args, "qaset", None):
            art = {"kind": "qa_set", "id": args.qaset}
        if art is None:
            raise AppError("NF-E-003", message="preview show 需要 <artifact.json>，或 --graph/--deck/--qaset 加 --root", fix="给内联 artifact 文件，或 --root D --graph proj_... / --deck deck_... / --qaset qaset_...")
        if getattr(args, "digest", None):
            art["digest"] = args.digest
        req["artifact"] = art
    res = core.call_ok("preview-show", req)
    return Outcome(result=res, human="\n".join(_preview_lines(res, "形态专用预览（show）")))


def cmd_verify(args) -> Outcome:
    doc = _read_json(args.file, "preview")
    req: dict[str, Any] = {"preview": doc}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    if getattr(args, "artifact", None):
        req["artifact"] = _read_json(args.artifact, "current artifact")
    elif getattr(args, "graph", None) or getattr(args, "deck", None) or getattr(args, "qaset", None):
        req["root"] = str(_root(args))
        if getattr(args, "graph", None):
            req["artifact"] = {"kind": "projection_graph", "id": args.graph}
        elif getattr(args, "deck", None):
            req["artifact"] = {"kind": "card_deck", "id": args.deck}
        else:
            req["artifact"] = {"kind": "qa_set", "id": args.qaset}
    res = core.call_ok("preview-verify", req)
    ep = res.get("export_parity") or {}
    lines = [
        "预览复核：%s · valid=%s · stale=%s · freshness_checked=%s" % (
            res.get("preview_id"), res.get("valid"), res.get("stale"), res.get("freshness_checked")),
        "  digest: recorded=%s computed=%s matches=%s · html matches=%s · id matches=%s" % (
            res.get("preview_digest_recorded"), res.get("preview_digest_computed"), res.get("preview_digest_matches"),
            res.get("preview_html_digest_matches"), res.get("id_matches")),
        "  parity: aligned=%s format=%s expected_text=%s export=%s digests_match=%s" % (
            ep.get("aligned"), ep.get("format"), ep.get("expected_text_digest"), ep.get("export_digest"), ep.get("digests_match")),
        "  current_artifact_digest=%s · current_preview_digest=%s · current_matches=%s" % (
            res.get("current_artifact_digest"), res.get("current_preview_digest"), res.get("current_matches")),
    ]
    lines.extend(_issues_lines(res.get("issues")))
    if not res.get("valid"):
        lines.append("结论：valid=false（预览不能当作与导出对齐的当前稿；按上面 issues 修）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_source(args) -> Outcome:
    doc = _read_json(args.file, "preview")
    req: dict[str, Any] = {"preview": doc}
    if getattr(args, "item", None):
        req["item_id"] = args.item
    if getattr(args, "anchor", None):
        req["anchor"] = args.anchor
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("preview-source", req)
    item = res.get("item") or {}
    lines = [
        "回源解析：preview=%s · anchor=%s · resolved=%s%s" % (
            res.get("preview_id"), res.get("anchor"), res.get("resolved"),
            (" · item=" + str(item.get("id"))) if item else ""),
    ]
    for l in res.get("links") or []:
        lines.append("  [%s] kind=%s ref=%s v%s state=%s path=%s locator=%s digest=%s" % (
            l.get("anchor"), l.get("kind"), l.get("ref"), l.get("version"), l.get("state"), l.get("path"), l.get("locator"), l.get("digest")))
        if l.get("excerpt") is not None:
            lines.append("      excerpt: %s" % str(l.get("excerpt"))[:160])
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))
