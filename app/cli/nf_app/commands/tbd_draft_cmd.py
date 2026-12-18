"""V7-18 空槽草稿（TBD）CLI：nf tbd-draft create|show|fill|gate|finalize|reopen|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import tbd_draft as td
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
        raise AppError("NF-TBD-001", message=f"{flag} 为空；未写任何文件", fix=f"给 {flag} 合法 JSON、@file.json 或文件路径", path="$")
    if stripped.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-TBD-007", message=f"{flag} 的 @文件不存在：{p}；未写任何文件", fix=f"检查 {flag} 的路径", path=str(p))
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
            raise AppError("NF-TBD-001", message=f"{flag} 既不是合法 JSON 文本也不是存在的文件：{text}；未写任何文件", fix=f"给 JSON 文本、@file.json 或文件路径给 {flag}", path="$")
        data = p.read_bytes()
    try:
        return loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-TBD-001", message=f"{flag} 不是合法严格 JSON（禁浮点/重复键）：{exc}；未写任何文件", fix="只含整数/字符串/布尔/null 的严格 JSON", path="$") from exc


def _load_create_payload(args):
    pos = getattr(args, "draft_file", None)
    file_arg = getattr(args, "file", None)
    if pos is not None and file_arg is not None:
        raise AppError("NF-TBD-001", message="位置参数 draft 与 --file 不能同时给", fix="二选一：draft.json 或 --file draft.json", path="$")
    template_raw = getattr(args, "template", None)
    values_raw = getattr(args, "values", None)
    raw_file = file_arg or pos
    if raw_file is not None:
        if template_raw is not None or values_raw is not None:
            raise AppError("NF-TBD-001", message="草稿文件与 --template/--values 不能同时给", fix="二选一：draft.json（含 template/values）或 --template + --values", path="$")
        if raw_file == "-":
            try:
                data = sys.stdin.buffer.read()
            except OSError as exc:
                raise AppError("NF-TBD-007", message=f"读 stdin 失败：{exc}", fix="用文件或管道传 JSON") from exc
        else:
            p = Path(str(raw_file))
            if not p.is_file():
                raise AppError("NF-TBD-007", message=f"草稿文件不存在：{p}；未写任何文件", fix="检查 --file 路径", path=str(p))
            try:
                data = p.read_bytes()
            except OSError as exc:
                raise AppError("NF-TBD-007", message=f"草稿文件不可读：{p}: {exc}", fix="检查文件权限", path=str(p)) from exc
        try:
            return loads_strict(data)
        except JsonParseError as exc:
            raise AppError("NF-TBD-001", message=f"草稿文件不是合法严格 JSON：{exc}；未写任何文件", fix="给 {template, values} 的严格 JSON（禁浮点/重复键）", path=str(raw_file)) from exc
    if template_raw is None:
        raise AppError("NF-TBD-001", message="create 需要 --file/位置参数 draft.json，或 --template（可配 --values）", fix="示例：nf tbd-draft create --file draft.json --by alice，或 --template tpl.json --values values.json --by alice", path="$")
    payload = {"template": _parse_json_arg(template_raw, "--template")}
    if values_raw is not None:
        payload["values"] = _parse_json_arg(values_raw, "--values")
    return payload


def _by_from_args(args):
    by_json = getattr(args, "by_json", None)
    if by_json is not None:
        return _parse_json_arg(by_json, "--by-json")
    return getattr(args, "by", None)


def _load_target(args, root: Path):
    target = getattr(args, "target", None)
    file_arg = getattr(args, "file", None)
    stdin_bytes = None
    if target == "-" or file_arg == "-":
        stdin_bytes = sys.stdin.buffer.read()
    return target, file_arg, stdin_bytes


def _slot_lines(slots) -> list:
    out = []
    for s in slots:
        req = "必填" if s["required"] else "可选"
        if s["state"] == "tbd":
            out.append("  [tbd]    %s (%s) → %s" % (s["name"], req, s["placeholder"]))
        else:
            v = s["value"]
            shown = v if len(v) <= 80 else v[:77] + "..."
            out.append("  [filled] %s (%s) → %s" % (s["name"], req, shown))
    return out


def _gate_line(gate: dict) -> str:
    return "gate: deliverable=%s · blocked=%s · missing=[%s] · %s｜%s" % (
        str(gate["deliverable"]).lower(), str(gate["blocked"]).lower(), ", ".join(gate["missing_slots"]), gate["reason"], gate["fix"])


def _state_line(res: dict) -> str:
    return "draft_id=%s · revision=%s · draft=%s · status=%s · missing=[%s] · draft_digest=%s · rendered_digest=%s" % (
        res.get("draft_id") or res.get("id"), res["revision"], str(res["draft"]).lower(), res["status"], ", ".join(res["missing_slots"]), res["draft_digest"], res["rendered_digest"])


def _rendered_block(text: str, limit: int = 2000) -> list:
    shown = text if len(text) <= limit else text[:limit] + "…(truncated)"
    return ["rendered_text:"] + ["  | " + ln for ln in shown.split("\n")]


def _action_result(res: dict) -> Outcome:
    action = res["action"]
    if res["already"]:
        head = "%s → already（幂等，未重写）· written=false · changed=false · %s" % (action, _state_line(res))
    else:
        head = "%s → written=true · changed=true · %s → %s · changed_slots=[%s] · %s" % (
            action, res["previous_revision"], res["revision"], ", ".join(res["changed_slots"]), _state_line(res))
    lines = [head, "by=%s(%s) · at=%s · reason=%s · path=%s · rendered_path=%s" % (
        res["by"]["id"], res["by"]["kind"], res["at"], res["reason"] if res["reason"] is not None else "-", res["path"], res["rendered_path"])]
    lines.extend(_slot_lines(res["slots"]))
    if action == "fill" and res.get("incremental"):
        inc = res["incremental"]
        lines.append("incremental: target=%s · changed_slots=%s · unchanged_slots=%s · literal_segments_unchanged=%s · non_target_slots_unchanged=%s · rendered_segments changed=%d unchanged=%d%s" % (
            inc["target_slot"], inc["changed_slots"], inc["unchanged_slots"], str(inc["literal_segments_unchanged"]).lower(),
            str(inc["non_target_slots_unchanged"]).lower(), inc["changed_render_segments"], inc["unchanged_render_segments"],
            " · changes_truncated" if inc["changes_truncated"] else ""))
        for c in inc["changes"]:
            b = c["before"] if len(c["before"]) <= 60 else c["before"][:57] + "..."
            a = c["after"] if len(c["after"]) <= 60 else c["after"][:57] + "..."
            lines.append("  render segment #%d slot=%s: %s → %s" % (c["segment"], c["slot"], json.dumps(b, ensure_ascii=False), json.dumps(a, ensure_ascii=False)))
        lines.append("  rendered_digest: %s → %s · slots_digest: %s → %s" % (
            inc["rendered_digest_before"], inc["rendered_digest_after"], inc["slots_digest_before"], inc["slots_digest_after"]))
    if not res["already"]:
        lines.extend(_rendered_block(res["rendered_text"]))
    lines.append(_gate_line(res["gate"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_create(args) -> Outcome:
    root = _root(args)
    payload = _load_create_payload(args)
    res = td.create_draft(root, payload, by=_by_from_args(args), at=getattr(args, "at", None))
    return _action_result(res)


def cmd_fill(args) -> Outcome:
    root = _root(args)
    draft_id = getattr(args, "draft_id", None) or getattr(args, "id_opt", None)
    if getattr(args, "draft_id", None) and getattr(args, "id_opt", None) and args.draft_id != args.id_opt:
        raise AppError("NF-TBD-001", message="位置参数 draft 与 --id 不一致；未写任何文件", fix="只给一个 draft id", path="$.draft_id")
    res = td.fill_draft(root, draft_id, getattr(args, "slot", None), getattr(args, "value", None), by=_by_from_args(args), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    return _action_result(res)


def cmd_finalize(args) -> Outcome:
    root = _root(args)
    draft_id = getattr(args, "draft_id", None) or getattr(args, "id_opt", None)
    if getattr(args, "draft_id", None) and getattr(args, "id_opt", None) and args.draft_id != args.id_opt:
        raise AppError("NF-TBD-001", message="位置参数 draft 与 --id 不一致；未写任何文件", fix="只给一个 draft id", path="$.draft_id")
    res = td.finalize_draft(root, draft_id, confirm=bool(getattr(args, "confirm", False)), by=_by_from_args(args), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    return _action_result(res)


def cmd_reopen(args) -> Outcome:
    root = _root(args)
    draft_id = getattr(args, "draft_id", None) or getattr(args, "id_opt", None)
    if getattr(args, "draft_id", None) and getattr(args, "id_opt", None) and args.draft_id != args.id_opt:
        raise AppError("NF-TBD-001", message="位置参数 draft 与 --id 不一致；未写任何文件", fix="只给一个 draft id", path="$.draft_id")
    res = td.reopen_draft(root, draft_id, confirm=bool(getattr(args, "confirm", False)), by=_by_from_args(args), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    return _action_result(res)


def cmd_show(args) -> Outcome:
    root = _root(args)
    target, file_arg, stdin_bytes = _load_target(args, root)
    res = td.show_draft(root, target, file_arg, stdin_bytes)
    doc = res["document"]
    gate = res["gate"]
    ver = res["verify"]
    lines = [
        "show %s · %s · template=%s(%s) · template_ref=%s · history=%d · show_digest=%s（只读零写）" % (
            res["draft_id"], _state_line(doc), doc["template"]["id"], doc["template"]["digest"], doc["template_ref"] or "-", len(doc["history"]), res["show_digest"]),
        "template.body: %s" % json.dumps(doc["template"]["body"], ensure_ascii=False),
    ]
    lines.extend(_slot_lines(doc["slots"]))
    lines.extend(_rendered_block(doc["rendered_text"]))
    lines.append(_gate_line(gate))
    lines.append("verify: verified=%s · checks=%s · verify_digest=%s" % (str(ver["verified"]).lower(), json.dumps(ver["checks"], ensure_ascii=False, sort_keys=True), ver["verify_digest"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_gate(args) -> Outcome:
    root = _root(args)
    target, file_arg, stdin_bytes = _load_target(args, root)
    gate = td.gate_draft(root, target, file_arg, stdin_bytes)
    lines = [
        "gate %s · revision=%s · draft=%s · status=%s · deliverable=%s · blocked=%s · missing=[%s] · gate_digest=%s（只读零写）" % (
            gate["draft_id"], gate["revision"], str(gate["draft"]).lower(), gate["status"], str(gate["deliverable"]).lower(), str(gate["blocked"]).lower(),
            ", ".join(gate["missing_slots"]), gate["gate_digest"]),
        "required_missing=[%s] · optional_missing=[%s]" % (", ".join(gate["required_missing"]), ", ".join(gate["optional_missing"])),
        "reason: %s" % gate["reason"],
        "fix: %s" % gate["fix"],
        "delivery_receipt: compatible_with=%s · manifest_interface_checked=%s · receipt_issued=%s" % (
            gate["delivery_receipt"]["compatible_with"], str(gate["delivery_receipt"]["manifest_interface_checked"]).lower(), str(gate["delivery_receipt"]["receipt_issued"]).lower()),
        "delivery_manifest: %s" % (json.dumps(gate["delivery_manifest"], ensure_ascii=False) if gate["delivery_manifest"] else "null（blocked：不提供交付清单）"),
    ]
    return Outcome(result=gate, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    target, file_arg, stdin_bytes = _load_target(args, root)
    res = td.verify_draft(root, target, file_arg, stdin_bytes)
    art = res["rendered_artifact"]
    lines = [
        "verify %s · verified=%s · revision=%s · draft=%s · status=%s · missing=[%s] · history=%d" % (
            res["draft_id"], str(res["verified"]).lower(), res["revision"], str(res["draft"]).lower(), res["status"], ", ".join(res["missing_slots"]), res["history_count"]),
        "checks: " + ", ".join("%s=%s" % (k, "skipped" if v is None else str(v).lower()) for k, v in res["checks"].items()),
        "rendered_digest=%s · draft_digest=%s · verify_digest=%s" % (res["rendered_digest"], res["draft_digest"], res["verify_digest"]),
        "rendered_artifact: checked=%s · path=%s · exists=%s · digest_matches=%s · bytes=%s" % (
            str(art["checked"]).lower(), art["path"] or "-", str(art["exists"]).lower(), str(art["digest_matches"]).lower(), art["bytes"]),
    ]
    return Outcome(result=res, human="\n".join(lines))

