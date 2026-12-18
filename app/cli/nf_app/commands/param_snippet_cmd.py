"""V7-23 带参片段库 CLI（nf param-snippet create|update|show|list|render|expand|insert|export|verify|references）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import param_snippet as ps
from ..errors import AppError
from .common import Outcome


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


def _load_values(args):
    raw = getattr(args, "values", None)
    values = None
    if raw is not None:
        stripped = raw.lstrip()
        if raw == "-" or raw.startswith("@") or (not stripped.startswith("{") and Path(raw).expanduser().is_file()):
            values = ps._read_input_json(raw, what="--values", code="NF-PSN-001")
        else:
            values = ps._parse_json_text(raw, what="--values", code="NF-PSN-001")
        if not isinstance(values, dict):
            raise AppError("NF-PSN-001", message="--values 必须是 JSON 对象 {name: value}",
                           fix='例如 --values \'{"product":"星图","count":3}\' 或 --param product=星图 --param count=3',
                           path="$.values")
    params: dict[str, str] = {}
    for item in getattr(args, "param", None) or []:
        if "=" not in item:
            raise AppError("NF-PSN-001", message=f"--param 需 NAME=VALUE，实际: {item!r}",
                           fix="例如 --param product=星图 --param count=3", path="$.param")
        k, v = item.split("=", 1)
        if not ps.PARAM_NAME_RE.fullmatch(k):
            raise AppError("NF-PSN-001", message=f"--param 参数名非法: {k!r}",
                           fix="参数名需 [A-Za-z_][A-Za-z0-9_]{0,39}", path="$.param")
        if k in params:
            raise AppError("NF-PSN-001", message=f"--param 重复: {k}", fix="每个参数只传一次", path="$.param")
        params[k] = v
    return values, (params or None)


def cmd_create(args) -> Outcome:
    root = _root(args)
    doc = ps._read_input_json(getattr(args, "file", None), what="--file", code="NF-PSN-001")
    res = ps.create_snippet(root, doc, by=getattr(args, "by", None) or "user")
    sn = res["snippet"]
    lines = [
        ("已存在（幂等）" if res["already"] else "已创建") + " 片段 " + sn["id"] + " · " + sn["name"]
        + " · revision " + str(sn["revision"]),
        "path: " + res["path"] + " · snippet_digest=" + res["snippet_digest"],
        "params: " + ", ".join(p["name"] + ("" if p["required"] else "=" + json.dumps(p.get("default"), ensure_ascii=False)
                                               if "default" in p else "?") for p in sn["params"]) if sn["params"] else "params: （无）",
        "references: " + (", ".join(res["references"]) if res["references"] else "（无）"),
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_update(args) -> Outcome:
    root = _root(args)
    patch = ps._read_input_json(getattr(args, "file", None), what="--file", code="NF-PSN-001")
    res = ps.update_snippet(root, getattr(args, "target", None), patch,
                            revision=getattr(args, "revision", None), confirm=bool(getattr(args, "confirm", False)),
                            by=getattr(args, "by", None) or "user")
    sn = res["snippet"]
    lines = [
        ("无变化（幂等）" if res["already"] else "已更新") + " 片段 " + sn["id"] + " · " + sn["name"]
        + " · revision " + str(sn["revision"]) + "（旧 revision " + str(res["previous_revision"]) + " 保留）",
        "path: " + res["path"] + " · snippet_digest=" + res["snippet_digest"],
        "previous_digest=" + str(res["previous_digest"]) + " · 旧版本文件 param-snippets/versions/" + sn["id"] + "/ 保留",
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
        "父/引用者在下次 render/expand/export 自动取新内容: nf param-snippet references " + sn["id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = ps.show_snippet(root, getattr(args, "target", None), revision=getattr(args, "revision", None))
    sn = res["snippet"]
    lines = [
        "片段 " + sn["id"] + " · " + sn["name"] + " · revision " + str(sn["revision"])
        + "（当前 " + str(res["current_revision"]) + "）",
        "snippet_digest=" + sn["snippet_digest"],
        "params: " + ("; ".join(p["name"] + "/" + p["type"] + ("/必填" if p["required"] else "/默认=" + json.dumps(p.get("default"), ensure_ascii=False))
                               for p in sn["params"]) or "（无）"),
        "references: " + (", ".join(sn["references"]) or "（无）"),
        "body:",
        sn["body"],
        "history: " + "; ".join("v" + str(h["revision"]) + " by=" + h["by"] + " changed=" + ",".join(h["changed"])
                                for h in sn["history"]),
    ]
    if res["missing_children"]:
        lines.append("missing_children: " + ", ".join(res["missing_children"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = ps.list_snippets(root)
    lines = ["带参片段库 · " + str(res["count"]) + " 个片段 · invalid=" + str(res["invalid_count"])
             + " · list_digest=" + res["list_digest"] + "（只读零写）"]
    for s in res["snippets"]:
        lines.append("  " + s["id"] + " · " + s["name"] + " · rev " + str(s["revision"])
                     + " · params=" + str(s["param_count"]) + " · refs=" + str(s["reference_count"]))
    for bad in res["invalid"]:
        lines.append("  invalid " + bad["file"] + " · " + bad["code"] + " · " + bad["message"])
    if not res["count"] and not res["invalid_count"]:
        lines.append("  （空）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_render(args) -> Outcome:
    root = _root(args)
    values, params = _load_values(args)
    res = ps.render_snippet(root, getattr(args, "target", None), values=values, cli_params=params)
    return Outcome(result=res, human=res["text"])


def cmd_expand(args) -> Outcome:
    root = _root(args)
    values, params = _load_values(args)
    res = ps.render_snippet(root, getattr(args, "target", None), values=values, cli_params=params)
    if getattr(args, "copy", False):
        return Outcome(result=res, human=res["text"])
    lines = ["展开 " + res["root"]["name"] + "（" + res["root"]["snippet_id"] + " rev " + str(res["root"]["revision"])
             + "）· nodes=" + str(res["node_count"]) + " · depth=" + str(res["depth"])
             + " · expansion_digest=" + res["expansion_digest"]]
    for t in res["trace"]:
        pad = "  " * t["depth"]
        vals = ", ".join(n + "=" + json.dumps(v, ensure_ascii=False) for n, v in t["values"].items())
        lines.append(pad + "#" + str(t["seq"]) + " " + t["name"] + " (" + t["snippet_id"] + " rev " + str(t["revision"])
                     + " · " + t["snippet_digest"][:12] + "…) [" + vals + "]"
                     + (" · defaults=" + ",".join(t["defaults_used"]) if t["defaults_used"] else ""))
    lines.append("unresolved: [] · text_digest=" + res["text_digest"])
    lines.append("---- text ----")
    lines.append(res["text"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_insert(args) -> Outcome:
    root = _root(args)
    values, params = _load_values(args)
    res = ps.insert_snippet(root, getattr(args, "target", None), getattr(args, "out", None),
                            values=values, cli_params=params, confirm=bool(getattr(args, "confirm", False)))
    lines = [
        ("已存在相同内容（幂等）" if res["already"] else "已插入") + " " + res["name"] + " rev " + str(res["revision"])
        + " → " + res["out"],
        "text_digest=" + res["text_digest"] + " · text_bytes=" + str(res["text_bytes"])
        + " · expansion_digest=" + res["expansion_digest"],
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_export(args) -> Outcome:
    root = _root(args)
    values, params = _load_values(args)
    res = ps.export_snippet(root, getattr(args, "target", None), getattr(args, "out", None),
                            values=values, cli_params=params, confirm=bool(getattr(args, "confirm", False)))
    lines = [
        "已导出展开包 " + res["export_id"] + " → " + res["out"],
        "root: " + res["snippet_id"] + " rev " + str(res["revision"]) + " · snippet_digest=" + res["snippet_digest"],
        "expansion_digest=" + res["expansion_digest"] + " · manifest_digest=" + res["manifest_digest"],
        "files: " + ", ".join(f["path"] + "(" + f["role"] + "," + str(f["bytes"]) + "B," + f["sha256"][:12] + "…)"
                              for f in res["files"]),
        "text_bytes=" + str(res["text_bytes"]) + " · stale=" + str(res["stale"]).lower()
        + " · verified=" + str(res["verified"]).lower() + " · written=" + str(res["written"]).lower(),
        "verify: nf param-snippet verify " + res["export_id"] + "（旧快照保留；源更新后默认 verify 仍自包含通过但 stale=true，--current 拒绝）",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = ps.verify_target(root, getattr(args, "target", None), require_current=bool(getattr(args, "current", False)))
    lines = [
        "verify · verified=" + str(res["verified"]).lower() + " · mode=" + res["mode"] + " · stale=" + str(res["stale"]).lower(),
        "snippet: " + res["snippet_id"] + " rev " + str(res["revision"]) + " · snippet_digest=" + res["snippet_digest"],
    ]
    if res["mode"] == "export":
        lines.append("export_id=" + str(res["export_id"]) + " · manifest_digest=" + str(res["manifest_digest"])
                     + " · expansion_digest=" + str(res["expansion_digest"]))
        for x in res["live"] or []:
            lines.append("  source " + x["snippet_id"] + " frozen=rev" + str(x["frozen_revision"])
                         + " current=" + ("rev" + str(x["current_revision"]) if x["current_revision"] is not None else "缺失")
                         + " · current=" + str(x["current"]).lower())
    else:
        lines.append("missing_children: " + (", ".join(res["missing_children"]) or "（无）"))
    lines.append("checks: " + ", ".join(k + "=" + str(v).lower() for k, v in res["checks"].items()))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_references(args) -> Outcome:
    root = _root(args)
    res = ps.references_snippet(root, getattr(args, "target", None))
    t = res["target"]
    lines = [
        "引用关系 · " + t["name"] + " (" + t["snippet_id"] + " rev " + str(t["revision"]) + ")",
        "children: " + (", ".join(c["name"] + "(" + c["snippet_id"] + ")" if c["exists"] else c["snippet_id"] + "(缺失)"
                                   for c in res["children"]) or "（无）"),
        "direct_parents: " + (", ".join(p["name"] + "(" + p["snippet_id"] + ")" for p in res["direct_parents"]) or "（无）"),
        "transitive_parents: " + (", ".join(p["name"] + "(" + p["snippet_id"] + ")" for p in res["transitive_parents"]) or "（无）"),
        "invalid=" + str(len(res["invalid"])) + " · references_digest=" + res["references_digest"] + "（只读零写）",
    ]
    return Outcome(result=res, human="\n".join(lines))
