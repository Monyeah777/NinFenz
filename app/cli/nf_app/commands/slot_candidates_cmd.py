"""V7-17 槽位多候选比较 CLI：nf slot-candidates create|add-candidates|compare|show|verify|history|list|candidate-select（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import slot_candidates as sc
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
    text = str(raw)
    stripped = text.strip()
    if not stripped:
        raise AppError("NF-SCS-002", message=f"{flag} 为空；未写任何文件", fix=f"给 {flag} 合法 JSON、@file.json 或文件路径", path="$")
    if stripped.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-SCS-005", message=f"{flag} 的 @文件不存在：{p}；未写任何文件", fix=f"检查 {flag} 的路径", path=str(p))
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
            raise AppError("NF-SCS-002", message=f"{flag} 既不是合法 JSON 文本也不是存在的文件：{text}；未写任何文件", fix=f"给 JSON 文本、@file.json 或文件路径给 {flag}", path="$")
        data = p.read_bytes()
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-SCS-002", message=f"{flag} 不是合法严格 JSON（禁浮点/重复键）：{exc}；未写任何文件", fix="只含整数/字符串/布尔/null 的严格 JSON", path="$") from exc


def _load_draft(args) -> object:
    pos = getattr(args, "draft_file", None)
    file_arg = getattr(args, "file", None)
    if pos is not None and file_arg is not None:
        raise AppError("NF-SCS-002", message="位置参数 draft 与 --file 不能同时给", fix="二选一：draft.json 或 --file draft.json", path="$")
    raw_file = file_arg or pos
    slot_raw = getattr(args, "slot", None)
    cand_raw = getattr(args, "candidates", None)
    if raw_file is not None:
        if slot_raw is not None or cand_raw is not None:
            raise AppError("NF-SCS-002", message="--file/草稿文件 与 --slot/--candidates 不能同时给", fix="二选一：草稿文件或 --slot + --candidates", path="$")
        if raw_file == "-":
            try:
                data = sys.stdin.buffer.read()
            except OSError as exc:
                raise AppError("NF-SCS-005", message=f"读 stdin 失败：{exc}", fix="用文件或管道传 JSON") from exc
        else:
            p = Path(str(raw_file))
            if not p.is_file():
                raise AppError("NF-SCS-005", message=f"草稿文件不存在：{p}；未写任何文件", fix="检查 --file 路径", path=str(p))
            try:
                data = p.read_bytes()
            except OSError as exc:
                raise AppError("NF-SCS-005", message=f"草稿文件不可读：{p}: {exc}", fix="检查文件权限", path=str(p)) from exc
        try:
            return loads_strict(data)
        except JsonParseError as exc:
            raise AppError("NF-SCS-002", message=f"草稿文件不是合法严格 JSON：{exc}；未写任何文件", fix="给 {slot,candidates} 的严格 JSON（禁浮点/重复键）", path=str(raw_file)) from exc
    if slot_raw is None or cand_raw is None:
        raise AppError("NF-SCS-002", message="create 需要 --file/位置参数 draft.json，或同时给 --slot 与 --candidates", fix="示例：nf slot-candidates create --file draft.json --by alice", path="$")
    return {"slot": _parse_json_arg(slot_raw, "--slot"), "candidates": _parse_json_arg(cand_raw, "--candidates")}


def _load_target(args, root: Path):
    target = getattr(args, "target", None)
    file_arg = getattr(args, "file", None)
    stdin_bytes = None
    if target == "-" or file_arg == "-":
        stdin_bytes = sys.stdin.buffer.read()
    return sc.load_set_ref(root, target, file_arg, stdin_bytes=stdin_bytes)


def _slot_line(slot: dict) -> str:
    parts = []
    if slot.get("task_id"):
        parts.append("task=" + slot["task_id"])
    if slot.get("slot_id"):
        parts.append("slot=" + str(slot["slot_id"]))
    if slot.get("path"):
        parts.append("path=" + str(slot["path"]))
    if isinstance(slot.get("object_ref"), dict):
        parts.append("object=%s:%s" % (slot["object_ref"].get("kind"), slot["object_ref"].get("id")))
    return " · ".join(parts) or "(slot)"


def _col_human(col: dict) -> list:
    flag = "已选" if col["selected"] else "候选"
    src = col["source"]
    chk = col["source_check"]
    lines = [
        "  [%s] %s · %s · source=%s:%s · digest=%s · source_check=%s" % (
            col["id"], col["label"], flag, src.get("kind"), src.get("ref"), (src.get("digest") or "-")[:16], chk.get("status")),
        "    summary: %s" % col["summary"],
    ]
    if col["text"] is None:
        lines.append("    text: (无 text；value=%s)" % json.dumps(col["value"], ensure_ascii=False, sort_keys=True))
    else:
        lines.append("    text(%d字/%d词): %s" % (col["length"], col["word_count"], json.dumps(col["text"], ensure_ascii=False)))
    if col["notes"]:
        lines.append("    notes: %s" % " | ".join(col["notes"]))
    cs = col["checks_summary"]
    if col["checks"]:
        detail = ", ".join("%s=%s" % (c.get("rule"), "pass" if c.get("passed") else "fail") for c in col["checks"])
        lines.append("    checks(%d/%d passed): %s" % (cs["passed"], cs["total"], detail))
    else:
        lines.append("    checks: (无；不评分仍可比较)")
    return lines


def _comparison_human(cmp: dict, header: str) -> str:
    sel = cmp["selected_candidate_id"] or "-"
    lines = [
        "%s %s · %s · candidates=%d · state=%s · selection_status=%s · selected=%s · no_scores=true / auto_select=false（并排看，不评分不自动选最高）" % (
            header, cmp["set_id"], _slot_line(cmp["slot"]), cmp["candidate_count"], cmp["state"], cmp["selection_status"], sel),
        "dimensions: %s · 全列一致的维度: %s · comparison_digest=%s" % (", ".join(cmp["dimensions"]), ", ".join(cmp["agreement_fields"]) or "(none)", cmp["comparison_digest"]),
    ]
    for col in cmp["columns"]:
        lines.extend(_col_human(col))
    for pair in cmp["differences"]:
        if pair["fields"]:
            lines.append("  差异 [%s ↔ %s] %d 项:" % (pair["left"], pair["right"], pair["field_count"]))
            for f in pair["fields"]:
                old = json.dumps(f["old"], ensure_ascii=False, sort_keys=True)
                new = json.dumps(f["new"], ensure_ascii=False, sort_keys=True)
                if len(old) > 160:
                    old = old[:157] + "..."
                if len(new) > 160:
                    new = new[:157] + "..."
                lines.append("    %s: old=%s → new=%s" % (f["path"], old, new))
        else:
            lines.append("  差异 [%s ↔ %s] 0 项（所选维度相同）" % (pair["left"], pair["right"]))
    if cmp["state"] == "tie":
        lines.append("状态：未选择（%d 个候选并列，不评分不自动选最高）；显式选择：nf slot-candidates candidate-select %s --candidate <id> --by <具名人类> --reason <原因> --confirm" % (cmp["candidate_count"], cmp["set_id"]))
    else:
        lines.append("状态：已显式选择 %s（当前）；其他候选仍保留；可用 history 回看旧选" % sel)
    return "\n".join(lines)


def cmd_create(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(args)
    by = getattr(args, "by_json", None)
    if by is not None:
        by = _parse_json_arg(by, "--by-json")
    else:
        by = getattr(args, "by", None)
    res = sc.create_set(root, draft, by=by, at=getattr(args, "at", None))
    s = res["set"]
    lines = [
        "create → %s · written=%s · set_id=%s · path=%s · set_digest=%s" % (
            "already（幂等，未重写）" if res["already"] else "created", str(res["written"]).lower(), res["set_id"], res["path"], res["set_digest"]),
        "slot: %s" % _slot_line(s["slot"]),
        "candidates=%d · source_kinds=%s · selection_status=%s（未选，并列）" % (len(s["candidates"]), ",".join(sc._source_kinds(s["candidates"])), s["selection_status"]),
    ]
    for c in s["candidates"]:
        lines.append("  [%s] %s · source=%s:%s · digest=%s" % (c["id"], c["label"], c["source"]["kind"], c["source"]["ref"], c["source"]["digest"][:16]))
    lines.append("下一步：nf slot-candidates compare %s（并排比较；只读）" % res["set_id"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_add(args) -> Outcome:
    root = _root(args)
    raw_cands = getattr(args, "candidates", None)
    if raw_cands is None:
        raise AppError("NF-SCS-002", message="add-candidates 缺 --candidates <FILE|@file|JSON>", fix="给要追加的候选（单个对象或数组）；未写任何文件", path="$.candidates")
    raw = _parse_json_arg(raw_cands, "--candidates")
    set_id = getattr(args, "set", None) or getattr(args, "set_opt", None)
    if getattr(args, "set", None) and getattr(args, "set_opt", None) and args.set != args.set_opt:
        raise AppError("NF-SCS-002", message="位置参数 set 与 --set 不一致；未写任何文件", fix="只给一个 set id", path="$.set_id")
    res = sc.add_candidates(root, set_id, raw)
    s = res["set"]
    lines = [
        "add-candidates → written=true · added=%d: %s · set_id=%s · old_set_digest=%s → set_digest=%s" % (
            res["added_count"], ", ".join(res["added_ids"]), res["set_id"], res["old_set_digest"], res["set_digest"]),
        "candidates=%d · source_kinds=%s · selection_status=%s · 旧候选未删 · current_selection/history 未改" % (
            len(s["candidates"]), ",".join(sc._source_kinds(s["candidates"])), res["selection_status"]),
        "path=%s（只重写该 set 文件；原来源文件未改）" % res["path"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_compare(args) -> Outcome:
    root = _root(args)
    doc = _load_target(args, root)
    res = sc.compare_set_doc(root, doc)
    return Outcome(result=res, human=_comparison_human(res, "compare"))


def cmd_show(args) -> Outcome:
    root = _root(args)
    doc = _load_target(args, root)
    res = sc.show_set_doc(root, doc)
    s = res["set"]
    lines = [
        "show %s · created=%s · by=%s(%s) · set_digest=%s · show_digest=%s（只读零写）" % (
            res["set_id"], s["created"], s["by"]["id"], s["by"]["kind"], res["set_digest"], res["show_digest"]),
        _comparison_human(res["comparison"], "show"),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    doc = _load_target(args, root)
    res = sc.verify_set_doc(root, doc)
    lines = [
        "verify %s · verified=%s · set_digest=%s · verify_digest=%s" % (res["set_id"], res["verified"], res["set_digest"], res["verify_digest"]),
        "checks: " + ", ".join("%s=%s" % (k, v) for k, v in res["checks"].items()),
        "candidates=%d · selection_history=%d · selection_status=%s · current=%s" % (
            res["candidate_count"], res["selection_history_count"], res["selection_status"], res["current_candidate_id"] or "-"),
        "source_mismatch_count=%d（asset/input 对照真实文件 bytes sha256；ai_task/manual 仅声明摘要）" % res["source_mismatch_count"],
    ]
    for row in res["source_checks"]:
        lines.append("  source %s · status=%s · declared=%s · resolved=%s · matches=%s" % (
            row["candidate_id"], row["status"], (row["declared_digest"] or "-")[:16], (row["resolved_digest"] or "-")[:16], row["matches"]))
    lines.append("完整性已通过：closed schema/set_digest/候选 id 唯一/selection_digest 链/current=history 末条且 candidate_digest 匹配")
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    root = _root(args)
    doc = _load_target(args, root)
    res = sc.history_set_doc(root, doc)
    lines = [
        "history %s · status=%s · history=%d · current=%s · set_digest=%s · history_digest=%s（只读零写，旧选保留）" % (
            res["set_id"], res["selection_status"], len(res["history"]), res["current_selection_id"] or "-", res["set_digest"], res["history_digest"]),
    ]
    for rec, ent in zip(res["history"], res["entries"]):
        by = rec["by"]
        lines.append("  #%d %s %s · by=%s(%s) at=%s · reason=%s · previous=%s · selection_digest=%s · %s%s" % (
            ent["sequence"], "★current" if ent["is_current"] else "旧选", rec["candidate_id"], by.get("id"), by.get("kind"), rec["at"], rec["reason"],
            (rec["previous"] or "-")[:16], rec["selection_digest"][:16], "candidate_present=%s" % ent["candidate_present"],
            " · superseded_by=" + (ent["superseded_by"] or "-")[:16] if ent["superseded_by"] else ""))
    if not res["history"]:
        lines.append("  (无选择记录：未选/并列状态；state=tie)（只读零写，旧选保留）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = sc.list_sets(root)
    lines = ["slot-candidate-sets: count=%d invalid=%d root=%s list_digest=%s" % (res["count"], res["invalid_count"], res["root"], res["list_digest"])]
    for r in res["records"]:
        lines.append("  %s · candidates=%d kinds=%s · status=%s current=%s history=%d · by=%s created=%s · digest=%s" % (
            r["set_id"], r["candidate_count"], ",".join(r["source_kinds"]), r["selection_status"], r["current_candidate_id"] or "-", r["history_count"],
            r["by"]["id"], r["created"], r["set_digest"][:16]))
    for bad in res["invalid"]:
        lines.append("  INVALID %s · %s · %s" % (bad["path"], bad["code"], bad["reason"]))
    lines.append("只读零写：未建目录未改任何记录；坏文件列 invalid 不静默跳过")
    return Outcome(result=res, human="\n".join(lines))


def cmd_select(args) -> Outcome:
    root = _root(args)
    by = getattr(args, "by_json", None)
    if by is not None:
        by = _parse_json_arg(by, "--by-json")
    else:
        by = getattr(args, "by", None)
    set_id = getattr(args, "set", None) or getattr(args, "set_opt", None)
    if getattr(args, "set", None) and getattr(args, "set_opt", None) and args.set != args.set_opt:
        raise AppError("NF-SCS-002", message="位置参数 set 与 --set 不一致；未写任何文件", fix="只给一个 set id", path="$.set_id")
    res = sc.select_candidate(
        root, set_id, getattr(args, "candidate", None),
        confirm=bool(getattr(args, "confirm", False)), reason=getattr(args, "reason", None), by=by, at=getattr(args, "at", None),
    )
    if res["already"]:
        head = "candidate-select → already（当前已选同一 candidate_id，幂等：未追加记录、未写文件）"
    elif res["previous"] is None:
        head = "candidate-select → selected（首次选择，已追加 selection 记录）"
    else:
        head = "candidate-select → reselected（改选：追加新 selection 记录，旧选保留在 history）"
    rec = res["selection"]
    byp = rec["by"]
    lines = [
        head,
        "set_id=%s · candidate=%s (%s) · history=%d · other_candidates=%d 保留未删 · set_digest=%s" % (
            res["set_id"], rec["candidate_id"], res["candidate_label"], res["history_count"], res["other_candidates_count"], res["set_digest"]),
        "selected: by=%s(%s) at=%s reason=%s · previous=%s · selection_digest=%s" % (
            byp.get("id"), byp.get("kind"), rec["at"], rec["reason"], rec["previous"] or "-", rec["selection_digest"]),
        "written=%s changed=%s already=%s path=%s" % (str(res["written"]).lower(), str(res["changed"]).lower(), str(res["already"]).lower(), res["path"]),
        "下一步：nf slot-candidates history %s（回看旧选）/ compare %s（并排看仍旧有效）" % (res["set_id"], res["set_id"]),
    ]
    return Outcome(result=res, human="\n".join(lines))
