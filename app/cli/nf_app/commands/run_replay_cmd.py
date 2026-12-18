"""V7-19 运行重放 CLI：nf run-replay replay|show|list|diff|promote|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import run_replay as rr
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


def _read_json_arg(raw, flag: str):
    text = str(raw)
    stripped = text.strip()
    if not stripped:
        raise AppError("NF-RRP-001", message=f"{flag} 为空；未写任何文件", fix=f"给 {flag} 合法 JSON、@file.json 或文件路径", path="$")
    if stripped == "-":
        data = sys.stdin.buffer.read()
    elif stripped.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-RRP-005", message=f"{flag} 的 @文件不存在：{p}；未写任何文件", fix=f"检查 {flag} 的路径", path=str(p))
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
            raise AppError("NF-RRP-001", message=f"{flag} 既不是合法 JSON 文本也不是存在的文件：{text}；未写任何文件", fix=f"给 JSON 文本、@file.json 或文件路径给 {flag}", path="$")
        data = p.read_bytes()
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-RRP-001", message=f"{flag} 不是合法严格 JSON（禁浮点/重复键）：{exc}；未写任何文件", fix="只含整数/字符串/布尔/null 的严格 JSON", path="$") from exc


def _jsonish(raw, flag: str):
    """--old/--new：优先严格 JSON（"text"/123/true/null/{...}）；若不像 JSON 则按原始字符串。"""
    text = str(raw)
    stripped = text.strip()
    if stripped.startswith("@"):
        return _read_json_arg(raw, flag)
    try:
        return loads_strict(stripped)
    except JsonParseError:
        return text


def _change_from_args(args) -> dict:
    raw_change = getattr(args, "change", None)
    kind = getattr(args, "kind", None)
    path = getattr(args, "path", None)
    old = getattr(args, "old", None)
    new = getattr(args, "new", None)
    flag_given = any(v is not None for v in (kind, path, old, new))
    if raw_change is not None and flag_given:
        raise AppError("NF-RRP-002", message="--change 与 --kind/--path/--old/--new 不能同时给（只允许一个 change）", fix="二选一：--change change.json，或四个 flags", path="$.change")
    if raw_change is not None:
        change = _read_json_arg(raw_change, "--change")
        if not isinstance(change, dict):
            raise AppError("NF-RRP-002", message="--change 必须是单个对象 {kind,path,old,new}；数组/多 change 拒绝（未写任何文件）", fix="一次 replay 只允许一个 change", path="$.change")
        return change
    if not all(v is not None for v in (kind, path, old, new)):
        raise AppError("NF-RRP-002", message="replay 需要恰好一个 change：--kind slot|param --path PATH --old OLD --new NEW（或 --change FILE|JSON）", fix="示例：--kind slot --path $.slot_values.SLT-01 --old \"旧值\" --new \"新值\"", path="$.change")
    return {"kind": kind, "path": path, "old": _jsonish(old, "--old"), "new": _jsonish(new, "--new")}


def _by_from_args(args):
    by_json = getattr(args, "by_json", None)
    if by_json is not None:
        return _read_json_arg(by_json, "--by-json")
    return getattr(args, "by", None)


def cmd_replay(args) -> Outcome:
    root = _root(args)
    change = _change_from_args(args)
    res = rr.replay_run(root, run=getattr(args, "run"), change=change, by=getattr(args, "by", None) or "user",
                        at=getattr(args, "at", None), parent_digest=getattr(args, "parent_digest", None))
    rec = res["replay"]
    ch = rec["change"]
    lines = [
        "replay %s · already=%s · written=%s · one change %s %s: %s → %s" % (
            rec["id"], str(res["already"]).lower(), str(res["written"]).lower(), ch["kind"], ch["path"],
            json.dumps(ch["old"], ensure_ascii=False), json.dumps(ch["new"], ensure_ascii=False)),
        "parent: %s · %s · digest=%s（只读未改）" % (rec["parent"]["run_id"], rec["parent"]["path"], rec["parent"]["digest"]),
        "child: %s · %s · status=%s · digest=%s · outputs_digest=%s" % (
            rec["child"]["run_id"], rec["child"]["path"], rec["child"]["status"], rec["child"]["digest"], rec["child"]["outputs_digest"]),
        "lineage: %s → %s · replay_digest=%s" % (rec["parent"]["run_id"], rec["child"]["run_id"], rec["replay_digest"]),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = rr.show_replay(root, getattr(args, "replay_id", None))
    rec = res["document"]
    ch = rec["change"]
    lines = [
        "show %s · replay_digest=%s · show_digest=%s（只读零写）" % (res["replay_id"], rec["replay_digest"], res["show_digest"]),
        "parent: %s · %s · digest=%s · verified=%s" % (res["parent"]["run_id"], res["parent"]["path"], res["parent"]["digest"], str(res["parent"]["verified"]).lower()),
        "child: %s · %s · status=%s · digest=%s · verified=%s" % (res["child"]["run_id"], res["child"]["path"], res["child"]["status"], res["child"]["digest"], str(res["child"]["verified"]).lower()),
        "change: %s %s: %s → %s" % (ch["kind"], ch["path"], json.dumps(ch["old"], ensure_ascii=False), json.dumps(ch["new"], ensure_ascii=False)),
        "lineage: %s → %s" % (res["lineage"][0], res["lineage"][1]),
        "official: is_official=%s · scope=%s · pointer=%s" % (str(res["official"]["is_official"]).lower(), res["official"]["scope"], (res["official"]["pointer"] or {}).get("promotion_id") or "-"),
        "promotions: %d · verify checks=%s" % (len(res["promotions"]), json.dumps(res["verify"]["checks"], ensure_ascii=False, sort_keys=True)),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = rr.list_replays(root, order=getattr(args, "order", None))
    lines = ["list replays=%d invalid=%d officials=%d invalid_officials=%d · list_digest=%s（只读零写）" % (
        res["count"], res["invalid_count"], len(res["officials"]), len(res["invalid_officials"]), res["list_digest"])]
    for r in res["replays"]:
        ch = r["change"]
        lines.append("  %s · parent=%s → child=%s · %s %s · at=%s by=%s" % (
            r["id"], r["parent_run_id"], r["child_run_id"], ch["kind"], ch["path"], r["at"], r["by"]))
    for r in res["officials"]:
        lines.append("  official[%s] → %s · replay=%s · promotion=%s · previous=%s" % (
            r["scope"], r["run_id"], r["replay_id"], r["promotion_id"], r["previous_run_id"] or "-"))
    for bad in res["invalid"]:
        lines.append("  INVALID replay %s: %s %s" % (bad["file"], bad["code"], bad["message"]))
    for bad in res["invalid_officials"]:
        lines.append("  INVALID official %s: %s %s" % (bad["file"], bad["code"], bad["message"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_diff(args) -> Outcome:
    root = _root(args)
    res = rr.diff_replay(root, getattr(args, "replay_id", None))
    ch = res["change"]
    out = res["outputs"]
    result = out["result"]
    steps = out["steps"]
    lines = [
        "diff %s · changed=%s · diff_digest=%s（只读零写）" % (res["replay_id"], str(res["changed"]).lower(), res["diff_digest"]),
        "change: %s %s: %s → %s" % (ch["kind"], ch["path"], json.dumps(ch["old"], ensure_ascii=False), json.dumps(ch["new"], ensure_ascii=False)),
        "result.md: changed=%s · occurrences=%d · %s → %s" % (str(result["changed"]).lower(), result["occurrences"], result["old_digest"][:16], result["new_digest"][:16]),
    ]
    for block in result["text_diff"]:
        lines.append("  text %s: -%s +%s" % (block["op"], json.dumps(block["old_lines"], ensure_ascii=False), json.dumps(block["new_lines"], ensure_ascii=False)))
    lines.append("steps: changed=%d unchanged=%d total=%d" % (steps["changed_count"], steps["unchanged_count"], steps["total"]))
    for st in steps["changed"]:
        for f in st["fields"]:
            lines.append("  %s: %s: %s → %s" % (st["step"], f["path"], json.dumps(f["old"], ensure_ascii=False), json.dumps(f["new"], ensure_ascii=False)))
    lines.append("outputs_digest: %s → %s" % (out["old_outputs_digest"], out["new_outputs_digest"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_promote(args) -> Outcome:
    root = _root(args)
    res = rr.promote_replay(root, getattr(args, "replay_id", None), confirm=bool(getattr(args, "confirm", False)),
                            by=_by_from_args(args), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    promo = res["promotion"]
    ptr = res["official"]
    lines = [
        "promote %s · already=%s · written=%s · promotion=%s" % (res["replay_id"], str(res["already"]).lower(), str(res["written"]).lower(), promo["id"]),
        "official[%s]: %s → %s · run=%s · run_digest=%s · previous_run_id=%s" % (
            ptr["scope"], "promotion", ptr["promotion_id"], ptr["run_id"], ptr["run_digest"], ptr.get("previous_run_id") or "-"),
        "by: %s <%s> · at=%s · reason=%s" % (promo["by"]["name"], promo["by"]["id"], promo["at"], promo["reason"]),
        "promotion_digest=%s · official_digest=%s · history=%d（旧 promotion/旧 run 保留可查）" % (promo["promotion_digest"], ptr["official_digest"], len(ptr["history"])),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = rr.verify_replay(root, getattr(args, "replay_id", None))
    lines = [
        "verify %s · verified=%s · issues=%d · verify_digest=%s（只读零写）" % (res["replay_id"], str(res["verified"]).lower(), len(res["issues"]), res["verify_digest"]),
        "checks: " + ", ".join("%s=%s" % (k, str(v).lower()) for k, v in res["checks"].items()),
        "parent_digest=%s · child_digest=%s · outputs_digest=%s" % (res["parent_digest"], res["child_digest"], res["outputs_digest"]),
        "diff_digest=%s · promotions_checked=%d · is_official=%s" % (res["diff_digest"], res["promotions_checked"], str(res["is_official"]).lower()),
    ]
    return Outcome(result=res, human="\n".join(lines))
