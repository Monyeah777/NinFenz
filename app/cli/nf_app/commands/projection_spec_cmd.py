"""V6-35 形态投影声明 CLI：nf projection-spec validate/show/list/preview/apply。

- 读：validate/show/list/preview 只读（免 consent，零写盘）；写：apply 必须 --confirm（MCP consent=true）。
- 声明是纯数据 nf-projection-spec/1；模板只允许白名单 {placeholder}，不 eval。apply 经 V6-30 projection-create 生成 graph。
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
        out.append("  ! [%s] path=%s: %s -> 修：%s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _placement_lines(rows: list | None) -> list[str]:
    out: list[str] = []
    for p in rows or []:
        out.append("  %-16s %-8s %-9s %-24s src=%-10s rendered=%s" % (
            p.get("id") or p.get("placement_id"), p.get("form"), p.get("unit_id"), p.get("path"), p.get("source_id"), p.get("rendered")))
    return out


def _attach_sources(req: dict[str, Any], args) -> None:
    src_file = getattr(args, "sources", None)
    src_graph = getattr(args, "source_graph", None)
    if src_file:
        parsed = _read_json(src_file, "sources")
        if isinstance(parsed, list):
            req["sources"] = parsed
        elif isinstance(parsed, dict):
            if isinstance(parsed.get("sources"), list):
                req["sources"] = parsed["sources"]
            elif "kind" in parsed and "ref" in parsed:
                req["sources"] = [parsed]
            elif isinstance(parsed.get("source_graph"), str):
                req["source_graph"] = parsed["source_graph"]
            else:
                raise AppError("NF-E-003", message="--sources 文件需是数组或 {sources:[...]} / {source_graph:id} / {kind,ref}", fix="按 CLI.md V6-35 的 sources 形状给")
        else:
            raise AppError("NF-E-003", message="--sources 内容必须是数组或对象", fix="按 CLI.md V6-35 的 sources 形状给")
    if src_graph:
        req["source_graph"] = src_graph


def _optional_pass(req: dict[str, Any], args) -> None:
    for k in ("title", "graph_id", "at", "by"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    if getattr(args, "confirm", False):
        req["confirm"] = True


def cmd_validate(args) -> Outcome:
    spec = _read_json(args.spec_file, "projection-spec 声明")
    req: dict[str, Any] = {"spec": spec, "root": str(_root(args))}
    res = core.call_ok("projection-spec-validate", req)
    lines = ["projection-spec 校验：%s · issues=%s · spec=%s@%s · spec_digest=%s · rules=%s" % (
        "合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("spec_id"), res.get("spec_version"), res.get("spec_digest"), res.get("rules_count"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "id", None):
        req["id"] = args.id
    else:
        req["spec"] = _read_json(getattr(args, "spec_file", None), "projection-spec 声明")
    res = core.call_ok("projection-spec-show", req)
    src = res.get("source") or {}
    lines = ["projection-spec %s@%s · valid=%s · digest=%s · source=%s:%s" % (
        res.get("spec_id"), res.get("spec_version"), res.get("valid"), res.get("spec_digest"), src.get("kind"), src.get("path"))]
    lines.extend(_issues_lines(res.get("issues")))
    for r in (res.get("spec") or {}).get("rules") or []:
        lines.append("  rule %-12s %-16s -> %s/%s path=%s template=%s order=%s limit=%s" % (
            r.get("id"), r.get("source_kind"), r.get("form_id"), r.get("unit_id"), r.get("path"), r.get("template"), r.get("order"), r.get("limit")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = core.call_ok("projection-spec-list", {"root": str(_root(args))})
    lines = ["projection specs：%s（invalid=%s）· root=%s" % (res.get("count"), res.get("invalid_count"), res.get("root"))]
    for it in res.get("specs") or []:
        src = it.get("source") or {}
        lines.append("  %-24s v%-8s valid=%-5s rules=%s digest=%s source=%s:%s  %s" % (
            it.get("id"), it.get("version"), it.get("valid"), it.get("rules_count"), str(it.get("spec_digest") or "")[:12],
            src.get("kind"), src.get("path"), it.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_preview(args) -> Outcome:
    spec = _read_json(args.spec_file, "projection-spec 声明")
    req: dict[str, Any] = {"root": str(_root(args)), "spec": spec}
    _attach_sources(req, args)
    _optional_pass(req, args)
    req.pop("confirm", None)
    res = core.call_ok("projection-spec-preview", req)
    lines = ["projection-spec preview：%s · spec_digest=%s · graph=%s · graph_digest=%s · placements=%s · writes=0" % (
        "valid" if res.get("valid") else "invalid", res.get("spec_digest"), res.get("graph_id"), res.get("graph_digest"), res.get("placement_count"))]
    lines.extend(_placement_lines(res.get("placements")))
    lines.extend("  warn: " + str(w.get("message")) for w in res.get("warnings") or [])
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_apply(args) -> Outcome:
    spec = _read_json(args.spec_file, "projection-spec 声明")
    req: dict[str, Any] = {"root": str(_root(args)), "spec": spec}
    _attach_sources(req, args)
    _optional_pass(req, args)
    res = core.call_ok("projection-spec-apply", req)
    lines = ["projection-spec apply：%s · graph=%s · projection_digest=%s · spec_digest=%s · placements=%s" % (
        "already（幂等，未重写）" if res.get("already") else "created", res.get("graph_id"), res.get("projection_digest"), res.get("spec_digest"), res.get("placement_count"))]
    lines.extend(_placement_lines(res.get("placements") or (res.get("graph") or {}).get("placements")))
    lines.append("下一步：nf projection show %s --root %s；改 spec 再 apply 会派生新 graph id（旧 graph 不重写）" % (res.get("graph_id"), _root(args)))
    return Outcome(result=res, human="\n".join(lines))
