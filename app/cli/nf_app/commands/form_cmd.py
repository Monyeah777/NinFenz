"""V6-29 交付形态注册表 CLI：nf form list/show/validate/check（全部只读，无写 op）。

- list/show 读 core 合并注册表（内置 longform/cards/qa + 已装域包 <root>/domain_packs/installed/*/forms/*.json）。
- validate 校验 nf-delivery-form/1 草稿（schema + required_units/order 一致 + target_formats/checks 白名单 + digest）。
- check 按已注册或内联形态校验交付单元：必备单元/顺序/目标格式 → nf-delivery-form-check/1（issues: code/path/unit_id/message/fix）。
- 新增形态只写数据：域包放 forms/<id>.json 即可（装包走已有 package/domain-pack 写闸 consent），本模块不写任何数据。
"""

from __future__ import annotations

import json
import os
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


def _req_root(args) -> dict[str, Any]:
    return {"root": str(_root(args))}


def _form_lines(f: dict, prefix: str = "form") -> list[str]:
    src = f.get("source") or {}
    lines = [
        "%s %s@%s · %s" % (prefix, f.get("id"), f.get("version"), f.get("title")),
        "  source: kind=%s pack=%s path=%s" % (src.get("kind"), src.get("pack_id"), src.get("path")),
        "  form_digest: %s" % f.get("form_digest"),
        "  target_formats: %s" % ", ".join(f.get("target_formats") or []),
        "  checks: %s" % ", ".join(f.get("checks") or []),
        "  units (order):",
    ]
    for u in f.get("units") or []:
        lines.append("    %s. %s · kind=%s · required=%s · min=%s max=%s" % (
            u.get("order"), u.get("id"), u.get("kind"), u.get("required"), u.get("min"), u.get("max")))
    return lines


def _issues_lines(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! [%s] path=%s unit=%s: %s -> 修：%s" % (
            it.get("code"), it.get("path"), it.get("unit_id", "-"), it.get("message"), it.get("fix")))
    return out


def cmd_list(args) -> Outcome:
    res = core.call_ok("form-list", _req_root(args))
    forms = res.get("forms") or []
    counts = res.get("counts") or {}
    lines = ["交付形态注册表：forms=%s conflicts=%s invalid=%s · registry_digest=%s" % (
        counts.get("forms"), counts.get("conflicts"), counts.get("invalid"), res.get("registry_digest"))]
    for s in res.get("summaries") or []:
        src = s.get("source") or {}
        lines.append("  %-16s %-8s %s  [%s%s] units=%s formats=%s digest=%s" % (
            s.get("id"), s.get("version"), s.get("title"), src.get("kind"),
            (":" + str(src.get("pack_id"))) if src.get("pack_id") not in (None, "builtin") else "",
            s.get("unit_count"), ",".join(s.get("target_formats") or []), str(s.get("form_digest"))[:16]))
    for c in res.get("conflicts") or []:
        lines.append("  CONFLICT %s [%s] %s -> %s" % (c.get("id"), c.get("kind"), c.get("message"), c.get("fix")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s path=%s [%s] %s -> %s" % (
            iv.get("id"), iv.get("path"), iv.get("code"), iv.get("message"), iv.get("fix")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.form_id
    if getattr(args, "version", None):
        req["version"] = args.version
    if getattr(args, "form_digest", None):
        req["form_digest"] = args.form_digest
    res = core.call_ok("form-show", req)
    lines = _form_lines(res.get("form") or {})
    lines.append("  registry_digest: %s" % res.get("registry_digest"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    doc = _read_json(args.file, "form 草稿")
    res = core.call_ok("form-validate", {"form": doc})
    lines = ["form 草稿 %s@%s：%s" % (res.get("id"), res.get("version"), "合法" if res.get("valid") else "不合法")]
    if res.get("form_digest"):
        lines.append("  form_digest: %s" % res.get("form_digest"))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_check(args) -> Outcome:
    req: dict[str, Any] = _req_root(args)
    if getattr(args, "form_file", None):
        req["form"] = _read_json(args.form_file, "内联 form")
    else:
        if not getattr(args, "form", None):
            raise AppError("NF-DF-006", message="form check 需要 --form <id> 或 --form-file <draft.json>",
                           fix="先 nf form list 看已注册形态，再 --form longform 等")
        req["id"] = args.form
        if getattr(args, "version", None):
            req["version"] = args.version
        if getattr(args, "form_digest", None):
            req["form_digest"] = args.form_digest
    if getattr(args, "delivery", None):
        d = _read_json(args.delivery, "delivery")
        if isinstance(d, list):
            req["units"] = d
        elif isinstance(d, dict):
            req["units"] = d.get("units") or []
            if d.get("formats") is not None:
                req["formats"] = d.get("formats")
            if d.get("target_formats") is not None and d.get("formats") is None:
                req["formats"] = d.get("target_formats")
        else:
            raise AppError("NF-DF-006", message="delivery 必须是数组或 {units,formats} 对象", fix="给 units 数组或 {units:[...], formats:[...]}")
    if getattr(args, "units", None):
        u = _read_json(args.units, "units")
        req["units"] = u.get("units") if isinstance(u, dict) else u
    if getattr(args, "formats", None):
        req["formats"] = [x.strip() for x in args.formats.split(",") if x.strip()]
    if "units" not in req:
        req["units"] = []
    res = core.call_ok("form-check", req)
    lines = ["交付校验 %s@%s：%s · check_digest=%s · form_digest=%s" % (
        res.get("form_id"), res.get("form_version"), "通过" if res.get("passed") else "不通过",
        res.get("check_digest"), res.get("form_digest"))]
    lines.append("  checked: %s · formats: %s" % (", ".join(res.get("checked") or []), ",".join(res.get("requested_formats") or [])))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))
