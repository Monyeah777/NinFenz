"""V7-20 多做法并排对照 CLI：nf recipe-standoff create|show|list|compare|select|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import recipe_standoff as rs
from ..canonical import JsonParseError, loads_strict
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


def _read_json_text(raw, flag: str):
    text = str(raw)
    stripped = text.strip()
    if not stripped:
        raise AppError("NF-RSO-001", message=f"{flag} 为空；未写任何文件", fix=f"给 {flag} 合法 JSON 或 JSON 文件路径", path="$")
    data: bytes | None = None
    if stripped == "-":
        data = sys.stdin.buffer.read()
    elif stripped.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-RSO-005", message=f"{flag} 的 @文件不存在：{p}；未写任何文件", fix=f"检查 {flag} 的路径", path=str(p))
        data = p.read_bytes()
    elif stripped[0] in "{[":
        data = stripped.encode("utf-8")
    else:
        p = Path(text)
        try:
            is_file = len(text) <= 400 and p.is_file()
        except OSError:
            is_file = False
        if not is_file:
            raise AppError("NF-RSO-001", message=f"{flag} 既不是合法 JSON 文本也不是存在的文件：{text}；未写任何文件", fix=f"给 JSON 文本或 JSON 文件路径给 {flag}", path="$")
        data = p.read_bytes()
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-RSO-001", message=f"{flag} 不是合法严格 JSON（禁浮点/重复键）：{exc}；未写任何文件", fix="只含整数/字符串/布尔/null 的严格 JSON", path="$") from exc


def _draft_from_args(args):
    pos = getattr(args, "draft_file", None)
    opt = getattr(args, "file", None)
    if pos is not None and opt is not None and str(pos) != str(opt):
        raise AppError("NF-RSO-001", message="draft 位置参数与 --file 不能同时给不同值；未写任何文件", fix="只给 draft.json 或 --file draft.json 之一", path="$")
    raw = opt if opt is not None else pos
    if raw is None:
        raise AppError("NF-RSO-001", message="create 需要 draft JSON（位置参数 draft.json、--file draft.json 或 -）", fix="例如：nf recipe-standoff --root <root> create draft.json --by alice", path="$")
    return _read_json_text(raw, "draft")


def _by_from_args(args):
    by_json = getattr(args, "by_json", None)
    if by_json is not None:
        return _read_json_text(by_json, "--by-json")
    return getattr(args, "by", None)


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def cmd_create(args) -> Outcome:
    root = _root(args)
    draft = _draft_from_args(args)
    res = rs.create_standoff(root, draft, by=_by_from_args(args), at=getattr(args, "at", None))
    lines = [
        "recipe-standoff %s · already=%s · written=%s · columns=%s · rows=%d (equal=%d different=%d unresolved=%d) · scoring=false ranking=false" % (
            res["id"], str(res["already"]).lower(), str(res["written"]).lower(), ",".join(res["columns"]),
            res["row_count"], res["equal_count"], res["different_count"], res["unresolved_count"]),
        "order: %s · base_inputs_digest=%s · alternatives: %s" % (
            res["order_id"], res["base_inputs_digest"],
            ", ".join("%s=%s(%s)" % (a["id"], a["label"], a["run"]["path"]) for a in res["standoff"]["alternatives"])),
        "path: %s · standoff_digest=%s · selection_status=%s" % (res["path"], res["standoff_digest"], res["selection_status"]),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = rs.show_standoff(root, getattr(args, "standoff_id", None))
    rec = res["standoff"]
    sel = rec["selection"]
    lines = [
        "show %s · standoff_digest=%s · show_digest=%s（只读零写）" % (res["id"], rec["standoff_digest"], res["show_digest"]),
        "order: %s · base_inputs_digest=%s · scoring=false · ranking=false" % (rec["order_id"], rec["base_inputs_digest"]),
        "alternatives: %s" % ", ".join("%s=%s · run=%s · recipe=%s@%s" % (a["id"], a["label"], a["run"]["path"], a["recipe"]["id"], a["recipe"]["version"]) for a in rec["alternatives"]),
        "comparison: columns=%s rows=%d equal=%d different=%d unresolved=%d" % (
            ",".join(rec["comparison"]["columns"]), rec["comparison"]["row_count"], rec["comparison"]["equal_count"],
            rec["comparison"]["different_count"], rec["comparison"]["unresolved_count"]),
        "selection: %s · history=%d" % (
            ("alt_id=%s by=%s at=%s selection_digest=%s previous=%s reason=%s" % (
                sel["alt_id"], sel["by"]["name"], sel["at"], sel["selection_digest"], sel["previous"] or "-", sel["reason"])) if sel else "unselected（未自动选择）",
            len(rec["history"])),
        "verify: verified=%s · checks=%s" % (str(res["verify"]["verified"]).lower(), ",".join("%s=%s" % (k, str(v).lower()) for k, v in res["verify"]["checks"].items())),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = rs.list_standoffs(root)
    lines = ["list standoffs=%d invalid=%d · list_digest=%s（只读零写）" % (res["count"], res["invalid_count"], res["list_digest"])]
    for r in res["records"]:
        lines.append("  %s · order=%s · columns=%s · rows=%d different=%d · selection=%s(%s) · history=%d · at=%s by=%s" % (
            r["id"], r["order_id"], ",".join(r["columns"]), r["row_count"], r["different_count"],
            r["selection_status"], r["selected_alt_id"] or "-", r["history_count"], r["at"], r["by"]["name"]))
    for bad in res["invalid"]:
        lines.append("  INVALID %s: %s %s" % (bad["path"], bad["code"], bad["reason"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_compare(args) -> Outcome:
    root = _root(args)
    res = rs.compare_standoff(root, getattr(args, "standoff_id", None))
    lines = [
        "compare %s · order=%s · columns=%s · rows=%d equal=%d different=%d unresolved=%d · scoring=false · ranking=false · selection=%s%s" % (
            res["id"], res["order_id"], ",".join(res["columns"]), res["row_count"], res["equal_count"],
            res["different_count"], res["unresolved_count"], res["selection_status"],
            ("(" + res["selected_alt_id"] + ")") if res["selected_alt_id"] else ""),
    ]
    for row in res["rows"]:
        if row["equal"]:
            continue
        vals = " | ".join("%s=%s" % (c, _js(row["values"][c])) for c in res["columns"])
        diff = row.get("diff") or {}
        refs = ",".join(sorted({r["alt"] for r in row["source_refs"]}))
        lines.append("  %s [%s] %s: %s · source_refs=%d(%s)" % (
            "UNRESOLVED" if row["status"] == "unresolved" else "DIFF", row["dimension"], row["path"], vals, len(row["source_refs"]), refs))
        if diff.get("kind") == "text":
            for pair in diff.get("pairs", []):
                for blk in pair["blocks"]:
                    lines.append("    text %s↔%s %s: -%s +%s" % (pair["left"], pair["right"], blk["op"], _js(blk["old_lines"]), _js(blk["new_lines"])))
    lines.append("  equal rows: %d（每行同样带 source_refs 证据）" % res["equal_count"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_select(args) -> Outcome:
    root = _root(args)
    res = rs.select_standoff(root, getattr(args, "standoff_id", None), getattr(args, "alt_id", None),
                             confirm=bool(getattr(args, "confirm", False)), reason=getattr(args, "reason", None),
                             by=_by_from_args(args), at=getattr(args, "at", None))
    cur = res["selection"]
    lines = [
        "select %s · alt=%s · already=%s · written=%s · changed=%s" % (
            res["id"], res["alt_id"], str(res["already"]).lower(), str(res["written"]).lower(), str(res["changed"]).lower()),
        "by: %s <%s> · at=%s · reason=%s · previous=%s" % (cur["by"]["name"], cur["by"]["id"], cur["at"], cur["reason"], cur["previous"] or "-"),
        "selection_digest=%s · history=%d · alternatives=%d（其他备选全部保留，不自动选优）" % (
            cur["selection_digest"], res["history_count"], res["alternative_count"]),
        "standoff_digest=%s · path=%s" % (res["standoff_digest"], res["path"]),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = rs.verify_standoff(root, getattr(args, "standoff_id", None))
    lines = [
        "verify %s · verified=%s · issues=%d · verify_digest=%s（只读零写）" % (
            res["id"], str(res["verified"]).lower(), len(res["issues"]), res["verify_digest"]),
        "checks: " + ", ".join("%s=%s" % (k, str(v).lower()) for k, v in res["checks"].items()),
        "standoff_digest=%s · order=%s · base_inputs_digest=%s · alternatives=%d · history=%d" % (
            res["standoff_digest"], res["order_id"], res["base_inputs_digest"], res["alternative_count"], res["history_count"]),
        "scoring=false · ranking=false · selection_digest=%s" % (res["selection_digest"] or "-"),
    ]
    return Outcome(result=res, human="\n".join(lines))
