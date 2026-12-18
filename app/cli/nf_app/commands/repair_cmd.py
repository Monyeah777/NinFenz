"""V7-15 自动修复候选 CLI：nf repair plan|list|show|accept|reject|undo|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import repair as rp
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


def _parse_json_arg(raw, flag: str):
    text = str(raw).strip()
    if not text:
        raise AppError("NF-RPR-006", message="--%s 为空；未写任何文件" % flag, fix="给 issues JSON 数组、@file.json 或文件路径", path="$")
    source = text
    if text.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-RPR-006", message="--%s 的 @文件不存在: %s；未写任何文件" % (flag, p), fix="检查 --%s @issues.json 路径" % flag, path="$")
        data = p.read_bytes()
        source = str(p)
    elif text[0] in "{[" or text == "null":
        data = text.encode("utf-8")
    else:
        p = Path(text)
        try:
            is_file = len(text) <= 240 and p.is_file()
        except OSError:
            is_file = False
        if not is_file:
            raise AppError("NF-RPR-006", message="--%s 不是合法 JSON 也不是存在的文件: %s；未写任何文件" % (flag, source), fix="传 JSON（如 --%s @issues.json）" % flag, path="$")
        data = p.read_bytes()
        source = str(p)
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-RPR-006", message="--%s 不是合法严格 JSON（或含浮点/重复键）: %s: %s；未写任何文件" % (flag, source, exc), fix="只含整数/字符串/布尔/null 的 JSON", path="$") from exc


def _cand_line(c: dict) -> str:
    pv = c["preview"]
    b = json.dumps(pv["before"], ensure_ascii=False)
    a = json.dumps(pv["after"], ensure_ascii=False)
    if len(b) > 90:
        b = b[:87] + "..."
    if len(a) > 90:
        a = a[:87] + "..."
    return "  [%s] %s %s · %s ← issue %s (%s)\n      why: %s\n      basis: %s · %s\n      preview: %s → %s · before_digest=%s after_digest=%s diff_digest=%s" % (
        c["state"], c["id"], c["kind"], c["target_path"], c["issue_ref"]["issue_id"], c["issue_ref"]["code"], c["why"],
        c["basis"]["kind"], c["basis"]["detail"], b, a, pv["before_digest"][:12], pv["after_digest"][:12], pv["diff_digest"][:12])


def _session_lines(session: dict) -> list[str]:
    lines = [
        "修复会话 %s · revision=%d · session_digest=%s" % (session["id"], session["revision"], session["session_digest"]),
        "target: %s · original_digest=%s · current_digest=%s" % (session["target"]["path"], session["target"]["digest"], session["current_digest"]),
        "issues=%d · candidates=%d · history=%d" % (len(session["issues"]), len(session["candidates"]), len(session["history"])),
    ]
    for c in session["candidates"]:
        lines.append(_cand_line(c))
    return lines


def cmd_plan(args) -> Outcome:
    issues = _parse_json_arg(args.issues, "issues")
    res = rp.plan_session(_root(args), args.target, issues, session_id=getattr(args, "id", None),
                          by=getattr(args, "by", None), at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    session = res["session"]
    lines = _session_lines(session)
    if res["status"] == "created":
        lines.append("status=created · written=true：只写 <root>/repair-sessions/（会话+原字节快照）；目标文件字节未变；先预览再 nf repair accept <sid> <cid> --confirm")
    else:
        lines.append("status=already · written=false：同目标同 issues 会话已存在，未重写；目标字节未变")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = rp.show_session(_root(args), ref=getattr(args, "ref", None), file_path=getattr(args, "file", None))
    lines = _session_lines(res["session"])
    lines.append("summary: " + ", ".join("%s=%d" % (k, v) for k, v in res["summary"]["states"].items() if v) + " · show_digest=" + res["show_digest"])
    lines.append("只读：未写任何文件；目标 freshness 已校验")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = rp.list_sessions(_root(args))
    lines = ["修复会话列表：count=%d · root=%s · list_digest=%s" % (res["count"], res["root"], res["list_digest"])]
    for row in res["sessions"]:
        if row["valid"]:
            states = ", ".join("%s=%d" % (k, v) for k, v in row["states"].items() if v)
            lines.append("  %s · revision=%s · candidates=%d · %s · target=%s" % (row["id"], row["revision"], row["candidates_count"], states, (row["target"] or {}).get("path")))
        else:
            lines.append("  %s · INVALID codes=%s · path=%s" % (row["id"], ",".join(row["codes"]), row["path"]))
    lines.append("只读：未写任何文件")
    return Outcome(result=res, human="\n".join(lines))


def cmd_accept(args) -> Outcome:
    res = rp.accept_candidate(_root(args), args.session_id, args.candidate_id, confirm=bool(getattr(args, "confirm", False)),
                              by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                              expect_revision=getattr(args, "expect_revision", None))
    session = res["session"]
    rc = res.get("receipt") or {}
    if res["status"] == "applied":
        lines = ["accept %s → applied · written=true · 只改 %s 一处" % (args.candidate_id, _candidate_path(session, args.candidate_id)),
                 "target digest: %s → %s · receipt_digest=%s" % (rc.get("target_before_digest"), rc.get("target_after_digest"), rc.get("receipt_digest")),
                 "snapshot: %s (sha256=%s)" % (rc.get("snapshot_path"), rc.get("snapshot_sha256"))]
    else:
        lines = ["accept %s → already applied（幂等：未重写目标/会话，written=false） · receipt_digest=%s" % (args.candidate_id, rc.get("receipt_digest"))]
    rc2 = res.get("recheck") or {}
    lines.append("recheck: after_digest=%s · resolved=%s · unresolved=%s · remaining_proposed=%d" % (
        rc2.get("after_digest"), ",".join(rc2.get("resolved_issue_ids", [])) or "-", ",".join(rc2.get("unresolved_issue_ids", [])) or "-", len(rc2.get("remaining_proposed", []))))
    lines.extend(_session_lines(session))
    return Outcome(result=res, human="\n".join(lines))


def _candidate_path(session: dict, cid: str) -> str:
    for c in session["candidates"]:
        if c["id"] == cid:
            return c["target_path"]
    return "?"


def cmd_reject(args) -> Outcome:
    res = rp.reject_candidate(_root(args), args.session_id, args.candidate_id, reason=getattr(args, "reason", None),
                              confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                              at=getattr(args, "at", None), expect_revision=getattr(args, "expect_revision", None))
    session = res["session"]
    if res["status"] == "rejected":
        lines = ["reject %s → rejected · written=true · reason=%r · 目标未改（target_unchanged=true）" % (args.candidate_id, res["reason"])]
    else:
        lines = ["reject %s → already rejected（同 by/reason 幂等，written=false）" % args.candidate_id]
    lines.extend(_session_lines(session))
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    res = rp.undo_session(_root(args), args.session_id, confirm=bool(getattr(args, "confirm", False)),
                          by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                          expect_revision=getattr(args, "expect_revision", None))
    lines = ["undo → %d 个 applied 候选恢复为 proposed · 目标写回原快照字节 · digest=%s" % (len(res["undone_candidate_ids"]), res["target"]["digest_after"]),
             "undone: " + ", ".join(res["undone_candidate_ids"]) + " · 历史保留（undone 事件）"]
    lines.extend(_session_lines(res["session"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = rp.verify_session(_root(args), ref=getattr(args, "ref", None), file_path=getattr(args, "file", None))
    lines = [
        "verify 修复会话：verified=%s · %s · candidates_checked=%d · applied_checked=%d" % (res["verified"], res["session_id"], res["candidates_checked"], res["applied_checked"]),
        "checks: " + ", ".join("%s=%s" % (k, v) for k, v in res["checks"].items()) + " · issues=%d" % len(res["issues"]),
        "session_digest=%s · verify_digest=%s" % (res["session_digest"], res["verify_digest"]),
    ]
    return Outcome(result=res, human="\n".join(lines))
