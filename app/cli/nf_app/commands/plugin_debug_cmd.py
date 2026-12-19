"""V7-86 plugin-debug CLI（纯 Python）：record/capture/timeline/show/export/replay/sessions/verify/capabilities。"""
from __future__ import annotations

import json
from pathlib import Path

from .. import plugin_debug as pdbg
from ..errors import AppError
from .common import Outcome

NL = chr(10)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _root(args):
    return getattr(args, "root", None)


def _load_payload(path_text: str):
    path = Path(path_text).expanduser()
    if not path.is_file():
        raise AppError("NF-PDBG-002", message="未找到 capture payload 文件: %s" % path_text)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise AppError("NF-PDBG-001", message="读取 capture payload 失败: %s" % exc)
    if raw.startswith(pdbg.BOM):
        raise AppError("NF-PDBG-001", message="capture payload 不得带 UTF-8 BOM: %s" % path_text)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError("NF-PDBG-001", message="capture payload 非 UTF-8: %s" % exc)
    try:
        return pdbg._parse_json_text(text, path=path_text)
    except AppError:
        raise


def _load_json_arg(raw, label: str):
    """--input/--output 接受内联 JSON、@FILE 或 -（stdin）。返回 _UNSET 表示未给。"""
    if raw is None:
        return pdbg._UNSET
    text = raw
    if raw == "-":
        import sys
        text = sys.stdin.read()
    elif isinstance(raw, str) and raw.startswith("@"):
        p = Path(raw[1:]).expanduser()
        if not p.is_file():
            raise AppError("NF-PDBG-002", message="未找到 %s 文件: %s" % (label, raw[1:]))
        try:
            text = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AppError("NF-PDBG-001", message="读取 %s 文件失败: %s" % (label, exc))
    try:
        return pdbg._parse_json_text(text, path=label)
    except AppError as exc:
        raise AppError("NF-PDBG-001", message="%s JSON 非法: %s" % (label, exc.message))


def _event_line(ev: dict) -> str:
    head = "  #%d %s capability=%s status=%s duration_ms=%d" % (
        ev["seq"], ev["id"], ev["capability"], ev["status"], ev["duration_ms"])
    body = " input=" + _j(ev.get("input", {}))
    if ev["status"] == "ok":
        body += " output=" + _j(ev.get("output"))
    else:
        body += " error=" + str(ev.get("error"))
    body += " input_digest=" + str(ev.get("input_digest", ""))[:16]
    if "at" in ev:
        body += " at=" + str(ev["at"])
    return head + body


def _record_lines(r: dict) -> list[str]:
    return ["plugin-debug record: action=" + r["action"] + " session=" + r["session_id"]
            + " events=" + str(r["event_count"]) + " ok=" + str(r["ok_count"]) + " error=" + str(r["error_count"])
            + " trace_digest=" + r["trace_digest"],
            "  trace_path: " + r["trace_path"] + "  (redacted=" + ("true" if r["redacted"] else "false")
            + ", redaction=" + r["redaction"] + ", 明文不落盘)",
            _event_line(r["event"]),
            "result_digest: " + r["result_digest"]]


def cmd_record(args) -> Outcome:
    root = _root(args)
    payload = getattr(args, "payload", None)
    if payload:
        if getattr(args, "capability", None) is not None or getattr(args, "input", None) is not None \
                or getattr(args, "output", None) is not None or getattr(args, "error", None) is not None:
            raise AppError("NF-PDBG-001", message="--payload 整会话捕获不能与单事件参数混用")
        r = pdbg.capture_session(root, _load_payload(payload), session_id=getattr(args, "session", None))
        return Outcome(result=r, human=NL.join(_record_lines(r)))
    status = getattr(args, "status", None) or "ok"
    r = pdbg.record_event(
        root, capability=getattr(args, "capability", None), status=status,
        input_value=_load_json_arg(getattr(args, "input", None), "--input"),
        output_value=_load_json_arg(getattr(args, "output", None), "--output"),
        error=getattr(args, "error", None), duration_ms=getattr(args, "duration_ms", 0),
        plugin_id=getattr(args, "plugin", None), plugin_version=getattr(args, "plugin_version", None),
        session_id=getattr(args, "session", None), event_id=getattr(args, "event_id", None),
        at=getattr(args, "at", None), created_at=getattr(args, "created_at", None), by=getattr(args, "by", None))
    return Outcome(result=r, human=NL.join(_record_lines(r)))


def cmd_capture(args) -> Outcome:
    r = pdbg.capture_session(_root(args), _load_payload(args.payload),
                             session_id=getattr(args, "session_opt", None))
    return Outcome(result=r, human=NL.join(_record_lines(r)))


def cmd_show(args) -> Outcome:
    r = pdbg.show_trace(_root(args), args.session)
    lines = ["plugin-debug show: session=" + r["trace_id"] + " plugin=" + r["plugin"]["id"] + "@" + r["plugin"]["version"]
             + " events=" + str(r["count"]) + " ok=" + str(r["ok_count"]) + " error=" + str(r["error_count"])
             + " total_duration_ms=" + str(r["total_duration_ms"]) + " redacted=true",
             "  created_at=" + r["created_at"] + " created_by=" + r["created_by"] + " trace_digest=" + r["trace_digest"],
             "  redaction=" + r["redaction"] + " marker=***（默认脱敏；不提供 --reveal，明文不落盘）"]
    lines += [_event_line(ev) for ev in r["events"]]
    lines.append("view_digest: " + r["view_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_timeline(args) -> Outcome:
    sid = getattr(args, "session", None) or getattr(args, "session_opt", None)
    if not sid:
        raise AppError("NF-PDBG-001", message="timeline 需要 SESSION（位置参数或 --session）")
    r = pdbg.timeline(_root(args), sid)
    lines = ["plugin-debug timeline: session=" + r["trace_id"] + " plugin=" + r["plugin"]["id"] + "@" + r["plugin"]["version"]
             + " events=" + str(r["count"]) + " ok=" + str(r["ok_count"]) + " error=" + str(r["error_count"])
             + " total_duration_ms=" + str(r["total_duration_ms"]) + " redacted=true",
             "  trace_digest=" + r["trace_digest"] + " redaction=" + r["redaction"]]
    lines += [_event_line(ev) for ev in r["entries"]]
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_export(args) -> Outcome:
    fmt = "jsonl" if getattr(args, "jsonl", False) else (getattr(args, "format", None) or "json")
    r = pdbg.export_trace(_root(args), args.session, out=getattr(args, "out", None), fmt=fmt)
    lines = ["plugin-debug export: format=" + r["format"] + " trace=" + r["trace_id"] + " events=" + str(r["count"])
             + " bytes=" + str(r["bytes"]) + " marker=" + r["marker"],
             "  out: " + r["out"],
             "  export_digest: " + r["export_digest"] + " trace_digest: " + r["trace_digest"],
             "  redacted=true redaction=" + r["redaction"] + "（导出内容默认脱敏；无 --reveal）",
             "  verify: nf plugin-debug verify --export " + r["out"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def _resolve_replay_target(args) -> tuple[str, str | None]:
    target = getattr(args, "target", None)
    event_pos = getattr(args, "event", None)
    session_opt = getattr(args, "session_opt", None)
    event_opt = getattr(args, "event_opt", None)
    if not target:
        raise AppError("NF-PDBG-001", message="replay 需要 EVENT 或 SESSION EVENT")
    if event_pos is not None:
        if session_opt is not None or event_opt is not None:
            raise AppError("NF-PDBG-001", message="replay SESSION EVENT 不能同时给 --session/--event")
        return event_pos, target
    if event_opt is not None:
        if session_opt is not None:
            raise AppError("NF-PDBG-001", message="--session 与 --event 二选一（或 SESSION EVENT 两个位置参数）")
        return event_opt, target
    if target.startswith("pdbg_") and ":" in target:
        sid, eid = target.split(":", 1)
        return eid, sid
    if session_opt is not None:
        return target, session_opt
    return target, None


def cmd_replay(args) -> Outcome:
    event_id, session_id = _resolve_replay_target(args)
    r = pdbg.replay_event(_root(args), event_id, session_id=session_id,
                          by=getattr(args, "by", None), at=getattr(args, "at", None))
    lines = ["plugin-debug replay: event=" + r["event_id"] + " session=" + r["trace_id"] + " capability=" + r["capability"]
             + " status=" + r["status"] + " replay_digest=" + r["replay_digest"],
             "  input=" + _j(r["input"])]
    if r["status"] == "ok":
        lines.append("  output=" + _j(r.get("output")))
    else:
        lines.append("  error=" + str(r.get("error")))
    lines += ["  duration_ms=" + str(r["duration_ms"]) + " product_unchanged=true"
              + " product_digest_before=" + r["product_digest_before"] + " product_digest_after=" + r["product_digest_after"],
              "  handler=" + r["handler"]["name"] + " read_only=true version=" + r["handler"]["version"]
              + " handler_digest=" + r["handler"]["handler_digest"],
              "  record: " + r["record_path"] + " record_digest=" + r["record_digest"],
              "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_sessions(args) -> Outcome:
    r = pdbg.sessions_list(_root(args))
    lines = ["plugin-debug sessions: count=" + str(r["count"]) + " current=" + str(r["current_count"])
             + " stale=" + str(r["stale_count"]) + " invalid=" + str(r["invalid_count"])
             + " index_present=" + ("true" if r["index_present"] else "false")]
    for it in r["sessions"]:
        pl = (it["plugin"]["id"] + "@" + it["plugin"]["version"]) if it.get("plugin") else "-"
        lines.append("  " + it["id"] + " state=" + it["state"] + ((" reason=" + it["reason"]) if it.get("reason") else "")
                     + " plugin=" + pl + " events=" + str(it.get("event_count"))
                     + " trace_digest=" + str(it.get("trace_digest")))
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def _verify_lines(r: dict) -> list[str]:
    lines = ["plugin-debug verify [" + r["scope"]["kind"] + "]: state=" + r["state"] + " valid="
             + ("true" if r["valid"] else "false") + " verified=" + ("true" if r["verified"] else "false")]
    c = r["counts"]
    lines.append("  counts: sessions=%d(current=%d stale=%d invalid=%d) replays=%d(current=%d stale=%d invalid=%d)"
                 " exports=%d(current=%d invalid=%d)"
                 % (c["sessions"], c["current_sessions"], c["stale_sessions"], c["invalid_sessions"],
                    c["replays"], c["current_replays"], c["stale_replays"], c["invalid_replays"],
                    c["exports"], c["current_exports"], c["invalid_exports"]))
    for it in r["sessions"]:
        lines.append("  session " + it["id"] + " state=" + it["state"] + " trace_digest=" + str(it["trace_digest"]))
    for it in r["replays"]:
        lines.append("  replay " + str(it["id"]) + " state=" + it["state"] + " capability=" + str(it["capability"])
                     + " replay_digest=" + str(it["replay_digest"]))
    for it in r["exports"]:
        lines.append("  export " + it["file"] + " state=" + it["state"] + " export_digest=" + str(it["export_digest"]))
    for i in r["issues"]:
        lines.append("  [" + i["kind"] + "/" + i["code"] + "] " + i["message"] + ((" @ " + i["target"]) if i.get("target") else ""))
    lines.append("state_digest: " + r["state_digest"] + " result_digest: " + r["result_digest"])
    return lines


def cmd_verify(args) -> Outcome:
    session = getattr(args, "session", None)
    export_f = getattr(args, "export", None)
    replay_id = getattr(args, "replay", None)
    replays = bool(getattr(args, "replays", False))
    all_flag = bool(getattr(args, "all", False))
    chosen = sum(1 for x in (session is not None, export_f is not None, replay_id is not None, replays, all_flag) if x)
    if chosen > 1:
        raise AppError("NF-PDBG-001", message="verify 的 SESSION/--all/--replays/--replay/--export 只能选一个")
    if export_f is not None:
        scope, target = "export", export_f
    elif replay_id is not None:
        scope, target = "replay", replay_id
    elif replays:
        scope, target = "replays", None
    elif session is not None:
        scope, target = "session", session
    else:
        scope, target = "all", None
    report = pdbg.verify_store(_root(args), scope=scope, target=target)
    if report["state"] != "current":
        code = "NF-PDBG-003" if report["state"] == "invalid" else "NF-PDBG-004"
        first = report["issues"][0] if report["issues"] else {"code": "unknown", "message": report["state"]}
        raise AppError(code, message="plugin-debug verify state=%s: %s: %s" % (
            report["state"], first.get("code", "unknown"), first.get("message", "")), result=report)
    return Outcome(result=report, human=NL.join(_verify_lines(report)))


def cmd_capabilities(args) -> Outcome:
    r = pdbg.list_capabilities()
    lines = ["plugin-debug capabilities: count=" + str(r["count"]) + "（仅这些已注册只读 replay handler 可重放；写/未知能力拒绝）"]
    for c in r["capabilities"]:
        lines.append("  " + c["capability"] + " read_only=true version=" + c["version"]
                     + " handler_digest=" + c["handler_digest"] + " — " + c["description"])
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))
