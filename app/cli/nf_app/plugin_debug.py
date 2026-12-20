"""V7-86 插件调试台（nf-plugin-debug-trace/1，纯 Python）。

记录扩展作者调试的插件调用 trace（capability/status/input/output/error/duration_ms），
默认可视/落盘/导出全部脱敏（敏感键递归替换 ***、字符串内敏感模式遮蔽，不提供 --reveal）；
导出脱敏 JSON/JSONL 日志带 marker/count/export_digest 可独立 verify；
replay 只允许已注册只读 capability handler，在系统临时目录隔离 scratch 中执行同一入参并记录
replay_digest/duration_ms/record_digest；产品 root（排除 plugin-debug 调试日志）字节摘要
before/after 必须相同；写能力/未知 capability/含已脱敏占位入参明确拒绝且不写任何记录；
trace/index/export/replay record 篡改与 stale 均 fail-closed。未接 Rust op / MCP / Studio。

标准库 + canonical/errors；磁盘 JSON 为 canonical 风格（sort_keys/compact/ensure_ascii=False，
允许有限浮点输入值），canonical JSON + LF。确定性摘要：digest(x)=sha256(json_bytes(x))；
无浮点时与 nf_app.canonical.digest 逐字节一致。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .canonical import sha256_hex
from .errors import AppError

NL = chr(10)
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])

TRACE_SCHEMA = "nf-plugin-debug-trace/1"
EVENT_VIEW_SCHEMA = "nf-plugin-debug-event-view/1"
VIEW_SCHEMA = "nf-plugin-debug-view/1"
TIMELINE_SCHEMA = "nf-plugin-debug-timeline/1"
SESSIONS_SCHEMA = "nf-plugin-debug-sessions/1"
RECORD_SCHEMA = "nf-plugin-debug-record/1"
INDEX_SCHEMA = "nf-plugin-debug-index/1"
EXPORT_LOG_SCHEMA = "nf-plugin-debug-export-log/1"
EXPORT_LINE_SCHEMA = "nf-plugin-debug-export-line/1"
EXPORT_SCHEMA = "nf-plugin-debug-export/1"
REPLAY_RECORD_SCHEMA = "nf-plugin-debug-replay-record/1"
REPLAY_SCHEMA = "nf-plugin-debug-replay/1"
VERIFY_SCHEMA = "nf-plugin-debug-verify/1"
CAPABILITIES_SCHEMA = "nf-plugin-debug-capabilities/1"
VERIFY_STATE_SCHEMA = "nf-plugin-debug-verify-state/1"
PRODUCT_DIGEST_SCHEMA = "nf-plugin-debug-product-digest/1"

REDACTION_POLICY = "nf-plugin-debug-redaction/1"
REDACTED_MARKER = "***"
EXPORT_MARKER = "NF-PLUGIN-DEBUG-EXPORT/1"
DEBUG_DIR = "plugin-debug"

SESSION_ID_RE = re.compile(r"^pdbg_[a-z0-9][a-z0-9_-]{2,40}$")
EVENT_ID_RE = re.compile(r"^evt_[a-z0-9][a-z0-9_-]{0,44}$")
REPLAY_ID_RE = re.compile(r"^pdr_[a-z0-9][a-z0-9_-]{2,44}$")
PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
BY_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")

MAX_EVENTS = 500
MAX_DURATION_MS = 86_400_000
MAX_ERROR_CHARS = 4000

EVENT_KEYS = ("id", "seq", "capability", "status", "input", "input_digest", "output", "error", "duration_ms", "at")
EVENT_REQUIRED = ("id", "seq", "capability", "status", "input", "input_digest", "duration_ms")
EVENT_RAW_KEYS = ("id", "seq", "capability", "status", "input", "output", "error", "duration_ms", "at")
TRACE_KEYS = ("schema", "id", "plugin", "events", "created_at", "created_by", "redaction", "trace_digest")
TRACE_REQUIRED = ("schema", "id", "plugin", "events", "created_at", "created_by", "redaction", "trace_digest")
PLUGIN_KEYS = ("id", "version")
INDEX_KEYS = ("schema", "sessions", "index_digest")
INDEX_ENTRY_KEYS = ("id", "plugin", "event_count", "ok_count", "error_count", "created_at", "created_by", "trace_digest")
EXPORT_LOG_KEYS = ("schema", "marker", "trace_id", "plugin", "created_at", "created_by", "trace_digest",
                   "count", "ok_count", "error_count", "total_duration_ms", "redacted", "redaction",
                   "events", "export_digest")
EXPORT_HEADER_KEYS = ("record_type", "schema", "marker", "trace_id", "plugin", "created_at", "created_by",
                      "trace_digest", "count", "ok_count", "error_count", "total_duration_ms", "redacted",
                      "redaction")
EXPORT_EVENT_KEYS = ("record_type", "event")
EXPORT_FOOTER_KEYS = ("record_type", "export_digest", "count", "trace_digest")
REPLAY_CORE_KEYS = ("schema", "id", "trace_id", "trace_digest", "event_id", "capability", "status", "input",
                    "input_digest", "output", "error", "replay_digest", "duration_ms", "at", "by", "handler",
                    "product_digest_before", "product_digest_after", "product_unchanged", "redacted",
                    "redaction", "record_digest")
REPLAY_REQUIRED = ("schema", "id", "trace_id", "trace_digest", "event_id", "capability", "status", "input",
                   "input_digest", "replay_digest", "duration_ms", "at", "by", "handler",
                   "product_digest_before", "product_digest_after", "product_unchanged", "redacted",
                   "redaction", "record_digest")
HANDLER_KEYS = ("name", "read_only", "handler_digest", "version")

_UNSET = object()


# ---------------------------------------------------------------- 基础：错误 / 摘要 / JSON
def _fail(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def _bad(message: str, path: str | None = None):
    _fail("NF-PDBG-001", message, path=path)


def _reject_constant(text: str):
    raise ValueError("禁止 NaN/Infinity: %s" % text)


def _pairs_hook(pairs: list):
    seen: set = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("重复键: %s" % key)
        seen.add(key)
    return dict(pairs)


def _parse_json_text(text: str, *, path: str | None = None, code: str = "NF-PDBG-001") -> Any:
    try:
        return json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        _fail(code, "JSON 非法: %s" % exc, path=path)


def _json_bytes(value: Any) -> bytes:
    """canonical 风格（sort_keys/compact/ensure_ascii=False），允许有限浮点输入值。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return sha256_hex(_json_bytes(value))


def _clone(value: Any) -> Any:
    return json.loads(_json_bytes(value))


def _posix(path: Path) -> str:
    return Path(path).as_posix()


def _root_path(root: str | Path | None) -> Path:
    if root is None:
        return Path.cwd().resolve()
    try:
        return Path(root).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        _bad("root 路径非法: %s" % exc, path=str(root))
        raise  # pragma: no cover


def _debug_dir(root: Path) -> Path:
    return root / DEBUG_DIR


def _traces_dir(root: Path) -> Path:
    return root / DEBUG_DIR / "traces"


def _trace_path(root: Path, session_id: str) -> Path:
    return _traces_dir(root) / (session_id + ".json")


def _index_path(root: Path) -> Path:
    return root / DEBUG_DIR / "index.json"


def _replays_dir(root: Path) -> Path:
    return root / DEBUG_DIR / "replays"


def _replay_path(root: Path, replay_id: str) -> Path:
    return _replays_dir(root) / (replay_id + ".json")


def _exports_dir(root: Path) -> Path:
    return root / DEBUG_DIR / "exports"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _norm_at(value: Any, label: str = "--at", *, default_now: bool = True) -> str:
    if value is None:
        if default_now:
            return _now()
        return None  # type: ignore[return-value]
    if not _valid_at(value):
        _bad("%s 必须为 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (label, value), path="$.at")
    return value


def _norm_by(value: Any, *, default: str = "cli") -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not BY_RE.fullmatch(value) or not value.strip():
        _bad("--by 必须为 1..80 字符的单行具名（不得含控制字符）")
    return value.strip()


def _check_session_id(value: Any) -> str:
    if not isinstance(value, str) or not SESSION_ID_RE.fullmatch(value):
        _bad("会话 id 非法（需 ^pdbg_[a-z0-9][a-z0-9_-]{2,40}$）: %r" % (value,))
    return value


def _check_event_id(value: Any) -> str:
    if not isinstance(value, str) or not EVENT_ID_RE.fullmatch(value):
        _bad("事件 id 非法（需 ^evt_[a-z0-9][a-z0-9_-]{0,44}$）: %r" % (value,))
    return value


def _check_plugin_id(value: Any) -> str:
    if not isinstance(value, str) or not PLUGIN_ID_RE.fullmatch(value) or len(value) > 80:
        _bad("plugin.id 非法（小写字母/数字/._-，1..80）: %r" % (value,))
    return value


def _check_version(value: Any) -> str:
    if not isinstance(value, str) or not VERSION_RE.fullmatch(value) or len(value) > 64:
        _bad("plugin.version 必须为 SemVer（如 1.2.0）: %r" % (value,))
    return value


def _check_capability(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 80 or not CAPABILITY_RE.fullmatch(value):
        _bad("capability 非法（小写字母开头，可含 . _ -，<=80）: %r" % (value,))
    return value


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nf-pdbg-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_json(path: Path, doc: Any) -> bytes:
    data = _json_bytes(doc) + NLB
    _atomic_write(path, data)
    return data


def _read_bytes(path: Path, what: str) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        _fail("NF-PDBG-002", "未找到%s: %s" % (what, path))
    except OSError as exc:
        _fail("NF-PDBG-001", "读取%s失败: %s (%s)" % (what, path, exc))


# ---------------------------------------------------------------- 脱敏
SENSITIVE_TERMS = ("token", "password", "passwd", "pwd", "secret", "apikey", "authorization",
                   "credential", "cookie", "privatekey", "accesskey", "clientsecret", "bearer",
                   "sessionkey", "signature")

_RE_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S)
_RE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{3,}\.[A-Za-z0-9_-]{3,}\.[A-Za-z0-9_-]{3,}\b")
_RE_AUTH_HEADER = re.compile(r"(?i)\b(authorization)\b(\s*[:=]\s*)(?:(bearer|basic|token)\s+)?([^\s,;&\"']+)")
_RE_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+([A-Za-z0-9._~+/=-]{4,})")
_RE_KEYS = re.compile(
    r"\b(?:sk-(?:live-|test-|proj-)?[A-Za-z0-9_-]{6,}|sk_(?:live|test)_[A-Za-z0-9]{6,}"
    r"|gh[pousr]_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}|xox[baprs]-[A-Za-z0-9-]{6,}"
    r"|AKIA[0-9A-Z]{10,}|AIza[0-9A-Za-z_-]{16,}|hf_[A-Za-z0-9]{8,}|glpat-[A-Za-z0-9_-]{8,}"
    r"|npm_[A-Za-z0-9]{8,}|pypi-[A-Za-z0-9_-]{8,})\b"
)
_RE_URLCRED = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)([^/\s@]+)(@)")
_RE_KV = re.compile(
    r"(?i)(?<![A-Za-z0-9_])([\"']?)(token|password|passwd|pwd|secret|api[_-]?key|apikey|credential|credentials"
    r"|cookie|access[_-]?key|private[_-]?key|client[_-]?secret|session[_-]?key|secret[_-]?key)\1"
    r"(\s*[:=]\s*)([\"']?)([^\s,;&}\]]{2,})\4"
)


def _sensitive_key(key: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", str(key).lower())
    if compact in ("auth", "authentication"):
        return True
    return any(term in compact for term in SENSITIVE_TERMS)


def _mask_kv(match: "re.Match[str]") -> str:
    quote1, word, sep, quote2 = match.group(1), match.group(2), match.group(3), match.group(4)
    return quote1 + word + quote1 + sep + quote2 + REDACTED_MARKER + quote2


def redact_text(text: str) -> str:
    """遮蔽字符串内嵌敏感模式；幂等。键名/普通文本保持不变。"""
    if not isinstance(text, str) or not text:
        return text
    out = _RE_PEM.sub(REDACTED_MARKER, text)
    out = _RE_JWT.sub(REDACTED_MARKER, out)
    out = _RE_AUTH_HEADER.sub(lambda m: m.group(1) + m.group(2) + ((m.group(3) + " ") if m.group(3) else "") + REDACTED_MARKER, out)
    out = _RE_BEARER.sub(lambda m: m.group(1) + " " + REDACTED_MARKER, out)
    out = _RE_KEYS.sub(REDACTED_MARKER, out)
    out = _RE_URLCRED.sub(lambda m: m.group(1) + REDACTED_MARKER + m.group(3), out)
    out = _RE_KV.sub(_mask_kv, out)
    return out


def redact_value(value: Any, key: str | None = None) -> Any:
    """递归脱敏：敏感键整个值 → ***；字符串 → redact_text；dict/list 递归。"""
    if key is not None and _sensitive_key(key):
        return REDACTED_MARKER
    if isinstance(value, dict):
        return {k: redact_value(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def contains_redacted_marker(value: Any) -> bool:
    if value == REDACTED_MARKER:
        return True
    if isinstance(value, dict):
        return any(contains_redacted_marker(v) for v in value.values())
    if isinstance(value, list):
        return any(contains_redacted_marker(v) for v in value)
    return False


# ---------------------------------------------------------------- 事件校验
def _validate_event(ev: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(ev, dict):
        return ["event 必须是对象"]
    extra = sorted(set(ev) - set(EVENT_KEYS))
    if extra:
        errs.append("event 含未知字段: " + ",".join(extra))
    for key in EVENT_REQUIRED:
        if key not in ev:
            errs.append("event 缺少字段: " + key)
    if errs:
        return errs
    if not isinstance(ev["id"], str) or not EVENT_ID_RE.fullmatch(ev["id"]):
        errs.append("event.id 非法")
    if not _is_int(ev["seq"]) or ev["seq"] < 1 or ev["seq"] > MAX_EVENTS:
        errs.append("event.seq 必须 1..%d 整数" % MAX_EVENTS)
    if not isinstance(ev["capability"], str) or len(ev["capability"]) > 80 or not CAPABILITY_RE.fullmatch(ev["capability"]):
        errs.append("event.capability 非法")
    status = ev["status"]
    if status not in ("ok", "error"):
        errs.append("event.status 必须 ok|error")
    if not _is_int(ev["duration_ms"]) or ev["duration_ms"] < 0 or ev["duration_ms"] > MAX_DURATION_MS:
        errs.append("event.duration_ms 必须 0..%d 整数" % MAX_DURATION_MS)
    if not isinstance(ev["input"], dict):
        errs.append("event.input 必须是对象")
    if not _is_hex64(ev["input_digest"]):
        errs.append("event.input_digest 必须 64 位小写 hex")
    elif isinstance(ev["input"], dict) and ev["input_digest"] != _digest(ev["input"]):
        errs.append("event.input_digest 与 input 摘要不符")
    if "at" in ev and not _valid_at(ev["at"]):
        errs.append("event.at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ")
    if status == "ok":
        if "output" not in ev:
            errs.append("status=ok 必须带 output")
        if "error" in ev:
            errs.append("status=ok 不得带 error")
    elif status == "error":
        if "error" not in ev or not isinstance(ev["error"], str) or not ev["error"].strip():
            errs.append("status=error 必须带非空 error 文本")
        elif len(ev["error"]) > MAX_ERROR_CHARS:
            errs.append("event.error 超过 %d 字符" % MAX_ERROR_CHARS)
        if "output" in ev:
            errs.append("status=error 不得带 output")
    if "output" in ev:
        try:
            _json_bytes(ev["output"])
        except (TypeError, ValueError):
            errs.append("event.output 必须是可序列化 JSON")
    return errs


def _validate_plugin(plugin: Any) -> list[str]:
    if not isinstance(plugin, dict):
        return ["plugin 必须是对象 {id,version}"]
    errs: list[str] = []
    if set(plugin) != set(PLUGIN_KEYS):
        errs.append("plugin 字段必须恰为 id/version")
        return errs
    if not isinstance(plugin["id"], str) or len(plugin["id"]) > 80 or not PLUGIN_ID_RE.fullmatch(plugin["id"]):
        errs.append("plugin.id 非法")
    if not isinstance(plugin["version"], str) or len(plugin["version"]) > 64 or not VERSION_RE.fullmatch(plugin["version"]):
        errs.append("plugin.version 必须为 SemVer")
    return errs


def _trace_problems(doc: Any, *, file_id: str | None = None) -> list[tuple[str, str]]:
    probs: list[tuple[str, str]] = []
    if not isinstance(doc, dict):
        return [("trace_schema_invalid", "trace 顶层必须是对象")]
    extra = sorted(set(doc) - set(TRACE_KEYS))
    if extra:
        probs.append(("trace_schema_invalid", "trace 含未知字段: " + ",".join(extra)))
    missing = [k for k in TRACE_REQUIRED if k not in doc]
    if missing:
        probs.append(("trace_schema_invalid", "trace 缺少字段: " + ",".join(missing)))
        return probs
    if doc["schema"] != TRACE_SCHEMA:
        probs.append(("trace_schema_invalid", "trace.schema 必须为 " + TRACE_SCHEMA))
    if not isinstance(doc["id"], str) or not SESSION_ID_RE.fullmatch(doc["id"]):
        probs.append(("trace_schema_invalid", "trace.id 非法"))
    elif file_id is not None and doc["id"] != file_id:
        probs.append(("trace_id_mismatch", "trace.id 与文件名不一致"))
    probs += [("trace_schema_invalid", m) for m in _validate_plugin(doc["plugin"])]
    if not _valid_at(doc["created_at"]):
        probs.append(("trace_schema_invalid", "trace.created_at 非法"))
    if not isinstance(doc["created_by"], str) or not BY_RE.fullmatch(doc["created_by"]):
        probs.append(("trace_schema_invalid", "trace.created_by 非法"))
    if doc["redaction"] != REDACTION_POLICY:
        probs.append(("trace_schema_invalid", "trace.redaction 必须为 " + REDACTION_POLICY))
    events = doc["events"]
    if not isinstance(events, list) or not (1 <= len(events) <= MAX_EVENTS):
        probs.append(("trace_schema_invalid", "trace.events 必须是 1..%d 项数组" % MAX_EVENTS))
    else:
        seen_ids: set = set()
        for i, ev in enumerate(events):
            for msg in _validate_event(ev):
                code = "trace_seq_invalid" if "seq" in msg else (
                    "trace_input_digest_mismatch" if "input_digest" in msg else "trace_schema_invalid")
                probs.append((code, "events[%d]: %s" % (i, msg)))
            if isinstance(ev, dict):
                if isinstance(ev.get("seq"), int) and ev.get("seq") != i + 1:
                    probs.append(("trace_seq_invalid", "events[%d].seq 必须为 %d（严格连续升序）" % (i, i + 1)))
                eid = ev.get("id")
                if isinstance(eid, str):
                    if eid in seen_ids:
                        probs.append(("trace_schema_invalid", "事件 id 重复: " + eid))
                    seen_ids.add(eid)
    td = doc["trace_digest"]
    if not _is_hex64(td):
        probs.append(("trace_digest_mismatch", "trace.trace_digest 必须 64 位小写 hex"))
    else:
        body = {k: v for k, v in doc.items() if k != "trace_digest"}
        try:
            expected = _digest(body)
        except (TypeError, ValueError) as exc:
            probs.append(("trace_schema_invalid", "trace 不可序列化: %s" % exc))
        else:
            if td != expected:
                probs.append(("trace_digest_mismatch", "trace_digest 与内容摘要不符（trace 被篡改）"))
    return probs


def _validate_index_doc(doc: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["index 顶层必须是对象"]
    if set(doc) != set(INDEX_KEYS):
        return ["index 字段必须恰为 " + ",".join(INDEX_KEYS)]
    if doc["schema"] != INDEX_SCHEMA:
        errs.append("index.schema 必须为 " + INDEX_SCHEMA)
    sessions = doc["sessions"]
    if not isinstance(sessions, list):
        return errs + ["index.sessions 必须是数组"]
    seen: set = set()
    for i, ent in enumerate(sessions):
        if not isinstance(ent, dict) or set(ent) != set(INDEX_ENTRY_KEYS):
            errs.append("index.sessions[%d] 字段必须恰为 %s" % (i, ",".join(INDEX_ENTRY_KEYS)))
            continue
        if not isinstance(ent["id"], str) or not SESSION_ID_RE.fullmatch(ent["id"]):
            errs.append("index.sessions[%d].id 非法" % i)
        elif ent["id"] in seen:
            errs.append("index 会话 id 重复: " + ent["id"])
        else:
            seen.add(ent["id"])
        errs += ["index.sessions[%d]: %s" % (i, m) for m in _validate_plugin(ent["plugin"])]
        if not _is_int(ent["event_count"]) or not (1 <= ent["event_count"] <= MAX_EVENTS):
            errs.append("index.sessions[%d].event_count 非法" % i)
        if not _is_int(ent["ok_count"]) or not _is_int(ent["error_count"]):
            errs.append("index.sessions[%d] ok/error count 非法" % i)
        elif _is_int(ent["event_count"]) and ent["ok_count"] + ent["error_count"] != ent["event_count"]:
            errs.append("index.sessions[%d] ok_count+error_count != event_count" % i)
        if not _valid_at(ent["created_at"]):
            errs.append("index.sessions[%d].created_at 非法" % i)
        if not isinstance(ent["created_by"], str) or not BY_RE.fullmatch(ent["created_by"]):
            errs.append("index.sessions[%d].created_by 非法" % i)
        if not _is_hex64(ent["trace_digest"]):
            errs.append("index.sessions[%d].trace_digest 非法" % i)
    if not _is_hex64(doc["index_digest"]):
        errs.append("index.index_digest 必须 64 位小写 hex")
    else:
        body = {k: v for k, v in doc.items() if k != "index_digest"}
        try:
            expected = _digest(body)
        except (TypeError, ValueError) as exc:
            errs.append("index 不可序列化: %s" % exc)
        else:
            if doc["index_digest"] != expected:
                errs.append("index_digest 与内容摘要不符（index 被篡改）")
    return errs


def _index_problems(raw: bytes | None) -> list[str]:
    if raw is None:
        return []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["index 非 UTF-8"]
    try:
        doc = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        return ["index JSON 非法: %s" % exc]
    errs = _validate_index_doc(doc)
    try:
        canonical = _json_bytes(doc) + NLB
    except (TypeError, ValueError) as exc:
        errs.append("index 不可序列化: %s" % exc)
    else:
        if raw != canonical:
            errs.append("index.json 必须为 canonical JSON + LF（无 BOM/CRLF/pretty）")
    return errs


def _load_index_strict(root: Path) -> dict | None:
    p = _index_path(root)
    if not p.exists():
        return None
    raw = _read_bytes(p, " index.json")
    errs = _index_problems(raw)
    if errs:
        _fail("NF-PDBG-003", "index.json 完整性校验失败: " + errs[0], path=str(p))
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_hook)


def _index_entry_from_doc(doc: dict) -> dict:
    events = doc["events"]
    ok = sum(1 for e in events if e["status"] == "ok")
    return {"id": doc["id"], "plugin": _clone(doc["plugin"]), "event_count": len(events), "ok_count": ok,
            "error_count": len(events) - ok, "created_at": doc["created_at"],
            "created_by": doc["created_by"], "trace_digest": doc["trace_digest"]}


def _entry_matches_doc(ent: dict, doc: dict) -> bool:
    return ent == _index_entry_from_doc(doc)


# ---------------------------------------------------------------- trace 读取 / 校验
def _inspect_trace_file(path: Path, *, file_id: str | None = None) -> dict:
    """返回 {"doc": Any|None, "raw": bytes|None, "problems": [(code,msg)]}，不抛错。"""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return {"doc": None, "raw": None, "problems": [("trace_missing", "无法读取 trace: %s" % exc)]}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"doc": None, "raw": raw, "problems": [("trace_schema_invalid", "trace 非 UTF-8")]}
    try:
        doc = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        return {"doc": None, "raw": raw, "problems": [("trace_invalid_json", "trace JSON 非法: %s" % exc)]}
    problems: list[tuple[str, str]] = []
    if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NLB):
        problems.append(("trace_not_canonical", "trace 必须 UTF-8 无 BOM + LF 结尾"))
    try:
        canonical = _json_bytes(doc) + NLB
    except (TypeError, ValueError) as exc:
        problems.append(("trace_not_canonical", "trace 不可序列化: %s" % exc))
    else:
        if raw != canonical:
            problems.append(("trace_not_canonical", "trace 必须为 canonical JSON + LF（无 pretty/多余空白）"))
    problems += _trace_problems(doc, file_id=file_id if file_id is not None else path.stem)
    return {"doc": doc, "raw": raw, "problems": problems}


def _load_trace_checked(root: Path, session_id: str) -> dict:
    _check_session_id(session_id)
    p = _trace_path(root, session_id)
    if not p.exists():
        _fail("NF-PDBG-002", "未找到会话 trace: %s（root=%s）" % (session_id, _posix(root)))
    insp = _inspect_trace_file(p, file_id=session_id)
    if insp["problems"]:
        codes = ",".join(sorted({c for c, _ in insp["problems"]}))
        _fail("NF-PDBG-003", "会话 %s trace 完整性校验失败 (%s): %s" % (session_id, codes, insp["problems"][0][1]),
              path=_posix(p))
    doc = insp["doc"]
    idx = _load_index_strict(root)
    if idx is None:
        _fail("NF-PDBG-004", "index.json 缺失：会话 %s 未登记为 current（fail-closed，不自动信任孤立 trace）" % session_id)
    ent = next((e for e in idx["sessions"] if e["id"] == session_id), None)
    if ent is None:
        _fail("NF-PDBG-004", "会话 %s 未在 index.json 登记（trace_unregistered / stale）" % session_id)
    if ent != _index_entry_from_doc(doc):
        _fail("NF-PDBG-004", "会话 %s 与 index.json 登记不一致（trace_stale：trace 在登记后被改动或重签）" % session_id)
    return doc


def _trace_files(root: Path) -> list[Path]:
    d = _traces_dir(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.glob("*.json") if p.is_file())


# ---------------------------------------------------------------- 写入：索引
def _write_trace_and_index(root: Path, doc: dict) -> tuple[Path, dict]:
    probs = _trace_problems(doc, file_id=doc.get("id"))
    if probs:
        _fail("NF-PDBG-003", "内部错误：待写入 trace 未通过校验: %s" % probs[0][1])
    idx = _load_index_strict(root)
    entries = list(idx["sessions"]) if idx else []
    entry = _index_entry_from_doc(doc)
    entries = [e for e in entries if e["id"] != doc["id"]] + [entry]
    entries.sort(key=lambda e: e["id"])
    idx_doc = {"schema": INDEX_SCHEMA, "sessions": entries}
    idx_doc["index_digest"] = _digest(idx_doc)
    trace_path = _trace_path(root, doc["id"])
    _write_json(trace_path, doc)
    _write_json(_index_path(root), idx_doc)
    return trace_path, idx_doc


def _new_session_id() -> str:
    seed = "%d|%d|%s" % (time.time_ns(), os.getpid(), _now())
    return "pdbg_" + sha256_hex(seed.encode("utf-8"))[:12]


def _new_replay_id() -> str:
    seed = "%d|%d|%s" % (time.time_ns(), os.getpid(), _now())
    return "pdr_" + sha256_hex(seed.encode("utf-8"))[:12]


def _make_event(*, event_id: str, seq: int, capability: str, status: str, input_obj: Any,
                output_value: Any, error: Any, duration_ms: Any, at: str | None) -> dict:
    """校验并脱敏一行原始事件（record / capture 共用）。"""
    _check_event_id(event_id)
    _check_capability(capability)
    if status not in ("ok", "error"):
        _bad("status 必须为 ok|error（实际 %r）" % (status,))
    if not _is_int(duration_ms) or duration_ms < 0 or duration_ms > MAX_DURATION_MS:
        _bad("duration_ms 必须为 0..%d 的整数（实际 %r；不接受浮点/bool）" % (MAX_DURATION_MS, duration_ms))
    if not _is_int(seq) or not (1 <= seq <= MAX_EVENTS):
        _bad("seq 必须为 1..%d 的整数" % MAX_EVENTS)
    if at is not None and not _valid_at(at):
        _bad("at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (at,))
    if input_obj is _UNSET or input_obj is None:
        input_obj = {}
    if not isinstance(input_obj, dict):
        _bad("input 必须是 JSON 对象（实际 %s）" % type(input_obj).__name__)
    try:
        _json_bytes(input_obj)
    except (TypeError, ValueError) as exc:
        _bad("input 不可序列化为 JSON: %s" % exc)
    redacted_input = redact_value(input_obj)
    ev: dict = {"id": event_id, "seq": seq, "capability": capability, "status": status,
                "input": redacted_input, "input_digest": _digest(redacted_input), "duration_ms": duration_ms}
    if status == "ok":
        if output_value is _UNSET:
            _bad("status=ok 必须提供 output")
        if error is not None:
            _bad("status=ok 不得提供 error")
        try:
            _json_bytes(output_value)
        except (TypeError, ValueError) as exc:
            _bad("output 不可序列化为 JSON: %s" % exc)
        ev["output"] = redact_value(output_value)
    else:
        if output_value is not _UNSET:
            _bad("status=error 不得提供 output")
        if not isinstance(error, str) or not error.strip():
            _bad("status=error 必须提供非空 error 文本")
        redacted_error = redact_text(error)
        if len(redacted_error) > MAX_ERROR_CHARS:
            _bad("error 脱敏后仍超过 %d 字符" % MAX_ERROR_CHARS)
        ev["error"] = redacted_error
    if at is not None:
        ev["at"] = at
    return ev


def _capture_events(raw_events: Any) -> list[dict]:
    if not isinstance(raw_events, list) or not (1 <= len(raw_events) <= MAX_EVENTS):
        _bad("events 必须是 1..%d 项数组" % MAX_EVENTS)
    out: list[dict] = []
    seen_ids: set = set()
    for i, raw in enumerate(raw_events):
        if not isinstance(raw, dict):
            _bad("events[%d] 必须是对象" % i)
        extra = sorted(set(raw) - set(EVENT_RAW_KEYS))
        if extra:
            _bad("events[%d] 含未知字段: %s（capture 草稿只接受 %s）" % (i, ",".join(extra), ",".join(EVENT_RAW_KEYS)))
        seq = raw.get("seq", i + 1)
        if seq != i + 1:
            _bad("events[%d].seq 必须为 %d（严格连续升序；实际 %r）" % (i, i + 1, seq))
        event_id = raw.get("id", "evt_%04d" % (i + 1))
        if not isinstance(event_id, str):
            _bad("events[%d].id 必须是字符串" % i)
        if event_id in seen_ids:
            _bad("events[%d].id 重复: %s" % (i, event_id))
        seen_ids.add(event_id)
        for key in ("capability", "status", "duration_ms"):
            if key not in raw:
                _bad("events[%d] 缺少字段: %s" % (i, key))
        status = raw["status"]
        ev = _make_event(event_id=event_id, seq=i + 1, capability=raw["capability"], status=status,
                         input_obj=raw.get("input", _UNSET), output_value=raw.get("output", _UNSET),
                         error=raw.get("error"), duration_ms=raw["duration_ms"], at=raw.get("at"))
        if "error" in raw and status == "ok":
            _bad("events[%d]: status=ok 不得带 error" % i)
        out.append(ev)
    return out


def record_event(root: str | Path | None, *, capability: str, status: str = "ok",
                 input_value: Any = _UNSET, output_value: Any = _UNSET, error: Any = None,
                 duration_ms: Any = 0, plugin_id: str | None = None, plugin_version: str | None = None,
                 session_id: str | None = None, event_id: str | None = None, at: str | None = None,
                 created_at: str | None = None, by: str | None = None) -> dict:
    root_p = _root_path(root)
    _check_capability(capability)
    if status not in ("ok", "error"):
        _bad("status 必须为 ok|error")
    at_s = _norm_at(at, "--at")
    by_s = _norm_by(by)
    if session_id is not None:
        _check_session_id(session_id)
    if plugin_id is not None:
        _check_plugin_id(plugin_id)
    if plugin_version is not None:
        _check_version(plugin_version)

    existing = _trace_path(root_p, session_id) if session_id is not None else None
    if existing is not None and existing.exists():
        doc = _load_trace_checked(root_p, session_id)  # 同时校验 index 登记 / 不 append 到篡改 trace
        if plugin_id is not None and plugin_id != doc["plugin"]["id"]:
            _fail("NF-PDBG-007", "会话 %s 属于插件 %s，与 --plugin %s 不一致" % (session_id, doc["plugin"]["id"], plugin_id))
        if plugin_version is not None and plugin_version != doc["plugin"]["version"]:
            _fail("NF-PDBG-007", "会话 %s 插件版本为 %s，与 --plugin-version %s 不一致" % (session_id, doc["plugin"]["version"], plugin_version))
        seq = len(doc["events"]) + 1
        if seq > MAX_EVENTS:
            _fail("NF-PDBG-001", "会话 %s 事件数已达上限 %d" % (session_id, MAX_EVENTS))
        eid = event_id or ("evt_%04d" % seq)
        if any(e["id"] == eid for e in doc["events"]):
            _fail("NF-PDBG-007", "会话 %s 已存在事件 id %s（append 不覆盖已有事件）" % (session_id, eid))
        ev = _make_event(event_id=eid, seq=seq, capability=capability, status=status,
                         input_obj=input_value, output_value=output_value, error=error,
                         duration_ms=duration_ms, at=at_s)
        doc = _clone(doc)
        doc["events"].append(ev)
        doc.pop("trace_digest", None)
        doc["trace_digest"] = _digest(doc)
        path, idx = _write_trace_and_index(root_p, doc)
        action = "append"
    else:
        if plugin_id is None or plugin_version is None:
            _bad("新会话必须提供 --plugin 与 --plugin-version")
        _check_plugin_id(plugin_id)
        _check_version(plugin_version)
        if session_id is None:
            session_id = _new_session_id()
        else:
            idx = _load_index_strict(root_p)
            if idx is not None and any(e["id"] == session_id for e in idx["sessions"]):
                _fail("NF-PDBG-004", "会话 %s 已登记于 index.json 但 trace 文件缺失（trace_missing / stale）" % session_id)
        created_s = _norm_at(created_at, "--created-at") if created_at is not None else at_s
        eid = event_id or "evt_0001"
        ev = _make_event(event_id=eid, seq=1, capability=capability, status=status,
                         input_obj=input_value, output_value=output_value, error=error,
                         duration_ms=duration_ms, at=at_s)
        doc = {"schema": TRACE_SCHEMA, "id": session_id, "plugin": {"id": plugin_id, "version": plugin_version},
               "events": [ev], "created_at": created_s, "created_by": by_s, "redaction": REDACTION_POLICY}
        doc["trace_digest"] = _digest(doc)
        path, idx = _write_trace_and_index(root_p, doc)
        action = "record"

    events = doc["events"]
    ok = sum(1 for e in events if e["status"] == "ok")
    result = {"schema": RECORD_SCHEMA, "action": action, "root": _posix(root_p), "session_id": doc["id"],
              "trace_path": _posix(path), "trace_digest": doc["trace_digest"], "event_count": len(events),
              "ok_count": ok, "error_count": len(events) - ok, "event": _clone(ev), "written": True,
              "redacted": True, "redaction": REDACTION_POLICY}
    result["result_digest"] = _digest(result)
    return result


def capture_session(root: str | Path | None, payload: Any, *, session_id: str | None = None) -> dict:
    """把完整 trace 草稿（可能含明文敏感值）脱敏后写入 store；永不覆盖已有会话。"""
    root_p = _root_path(root)
    if not isinstance(payload, dict):
        _bad("capture payload 顶层必须是对象")
    allowed = {"id", "plugin", "created_at", "created_by", "by", "events"}
    extra = sorted(set(payload) - allowed)
    if extra:
        _bad("capture payload 含未知字段: %s（只接受 %s）" % (",".join(extra), ",".join(sorted(allowed))))
    sid = session_id if session_id is not None else payload.get("id")
    if sid is None:
        sid = _new_session_id()
    _check_session_id(sid)
    plugin = payload.get("plugin")
    perrs = _validate_plugin(plugin)
    if perrs:
        _bad("capture payload " + perrs[0])
    created_at = _norm_at(payload.get("created_at"), "created_at") if payload.get("created_at") is not None else _now()
    created_by = _norm_by(payload.get("created_by", payload.get("by")), default="cli")
    tp = _trace_path(root_p, sid)
    if tp.exists():
        _fail("NF-PDBG-007", "会话 %s 已存在（capture 不覆盖已有 trace；如需继续记录用 record）" % sid)
    idx = _load_index_strict(root_p)
    if idx is not None and any(e["id"] == sid for e in idx["sessions"]):
        _fail("NF-PDBG-004", "会话 %s 已登记于 index.json 但 trace 文件缺失（trace_missing / stale）" % sid)
    events = _capture_events(payload.get("events"))
    doc = {"schema": TRACE_SCHEMA, "id": sid, "plugin": {"id": plugin["id"], "version": plugin["version"]},
           "events": events, "created_at": created_at, "created_by": created_by, "redaction": REDACTION_POLICY}
    doc["trace_digest"] = _digest(doc)
    path, _ = _write_trace_and_index(root_p, doc)
    ok = sum(1 for e in events if e["status"] == "ok")
    result = {"schema": RECORD_SCHEMA, "action": "capture", "root": _posix(root_p), "session_id": sid,
              "trace_path": _posix(path), "trace_digest": doc["trace_digest"], "event_count": len(events),
              "ok_count": ok, "error_count": len(events) - ok, "event": _clone(events[-1]), "written": True,
              "redacted": True, "redaction": REDACTION_POLICY}
    result["result_digest"] = _digest(result)
    return result


# ---------------------------------------------------------------- 查看：show / timeline
def _event_list(doc: dict) -> list[dict]:
    return [_clone(e) for e in doc["events"]]


def _counts(events: list[dict]) -> tuple[int, int, int]:
    ok = sum(1 for e in events if e["status"] == "ok")
    return ok, len(events) - ok, sum(int(e["duration_ms"]) for e in events)


def show_trace(root: str | Path | None, session_id: str) -> dict:
    root_p = _root_path(root)
    doc = _load_trace_checked(root_p, session_id)
    events = _event_list(doc)
    ok, err, total = _counts(events)
    core = {"schema": VIEW_SCHEMA, "trace_id": doc["id"], "plugin": _clone(doc["plugin"]),
            "created_at": doc["created_at"], "created_by": doc["created_by"], "trace_digest": doc["trace_digest"],
            "redacted": True, "redaction": REDACTION_POLICY, "events": events}
    result = dict(core)
    result.update({"count": len(events), "ok_count": ok, "error_count": err, "total_duration_ms": total,
                   "state": "current", "root": _posix(root_p), "session_path": _posix(_trace_path(root_p, session_id)),
                   "view_digest": _digest(core)})
    result["result_digest"] = _digest(result)
    return result


def timeline(root: str | Path | None, session_id: str) -> dict:
    root_p = _root_path(root)
    doc = _load_trace_checked(root_p, session_id)
    events = _event_list(doc)
    ok, err, total = _counts(events)
    result = {"schema": TIMELINE_SCHEMA, "trace_id": doc["id"], "plugin": _clone(doc["plugin"]),
              "created_at": doc["created_at"], "created_by": doc["created_by"], "trace_digest": doc["trace_digest"],
              "redacted": True, "redaction": REDACTION_POLICY, "count": len(events), "ok_count": ok,
              "error_count": err, "total_duration_ms": total, "entries": events, "state": "current",
              "root": _posix(root_p), "session_path": _posix(_trace_path(root_p, session_id))}
    result["result_digest"] = _digest(result)
    return result


def _session_item_skeleton(root_p: Path, sid: str) -> dict:
    return {"id": sid, "state": "current", "reason": None, "trace_digest": None, "event_count": None,
            "ok_count": None, "error_count": None, "plugin": None, "created_at": None, "created_by": None,
            "path": _posix(_trace_path(root_p, sid))}


def _fill_session_item(item: dict, doc: Any) -> None:
    if not isinstance(doc, dict):
        return
    if _is_hex64(doc.get("trace_digest")):
        item["trace_digest"] = doc["trace_digest"]
    if isinstance(doc.get("plugin"), dict) and not _validate_plugin(doc["plugin"]):
        item["plugin"] = _clone(doc["plugin"])
    if _valid_at(doc.get("created_at")):
        item["created_at"] = doc["created_at"]
    if isinstance(doc.get("created_by"), str) and BY_RE.fullmatch(doc["created_by"]):
        item["created_by"] = doc["created_by"]
    events = doc.get("events")
    if isinstance(events, list):
        item["event_count"] = len(events)
        item["ok_count"] = sum(1 for e in events if isinstance(e, dict) and e.get("status") == "ok")
        item["error_count"] = sum(1 for e in events if isinstance(e, dict) and e.get("status") == "error")


def sessions_list(root: str | Path | None) -> dict:
    root_p = _root_path(root)
    idx = _load_index_strict(root_p)
    entries = {e["id"]: e for e in idx["sessions"]} if idx else {}
    traces = _trace_files(root_p)
    trace_ids = {p.stem for p in traces}
    items: list[dict] = []
    for sid in sorted(set(entries) | trace_ids):
        item = _session_item_skeleton(root_p, sid)
        p = _trace_path(root_p, sid)
        insp = _inspect_trace_file(p, file_id=sid) if p.exists() else None
        if not p.exists():
            item["state"] = "stale"
            item["reason"] = "trace_missing"
            if sid in entries:
                ent = entries[sid]
                item["trace_digest"] = ent["trace_digest"]
                item["event_count"] = ent["event_count"]
                item["ok_count"] = ent["ok_count"]
                item["error_count"] = ent["error_count"]
                item["plugin"] = _clone(ent["plugin"])
                item["created_at"] = ent["created_at"]
                item["created_by"] = ent["created_by"]
        elif insp["problems"]:
            item["state"] = "invalid"
            item["reason"] = insp["problems"][0][0]
            _fill_session_item(item, insp["doc"])
        else:
            doc = insp["doc"]
            _fill_session_item(item, doc)
            ent = entries.get(sid)
            if idx is None:
                item["state"] = "stale"
                item["reason"] = "index_missing"
            elif ent is None:
                item["state"] = "stale"
                item["reason"] = "trace_unregistered"
            elif ent != _index_entry_from_doc(doc):
                item["state"] = "stale"
                item["reason"] = "trace_stale"
            else:
                item["state"] = "current"
        items.append(item)
    current = sum(1 for i in items if i["state"] == "current")
    stale = sum(1 for i in items if i["state"] == "stale")
    invalid = sum(1 for i in items if i["state"] == "invalid")
    result = {"schema": SESSIONS_SCHEMA, "root": _posix(root_p), "index_path": _posix(_index_path(root_p)),
              "index_present": idx is not None, "index_digest": idx["index_digest"] if idx else None,
              "sessions": items, "count": len(items), "current_count": current, "stale_count": stale,
              "invalid_count": invalid}
    result["list_digest"] = _digest(items)
    result["result_digest"] = _digest(result)
    return result


# ---------------------------------------------------------------- 只读 replay handlers 注册表
class HandlerInputError(ValueError):
    """已注册只读 handler 的确定性入参错误（replay 结果 status=error，可重现）。"""


def _h_debug_echo(inp: dict, ctx: dict) -> dict:
    return {"echo": _clone(inp.get("value"))}


def _h_text_stats(inp: dict, ctx: dict) -> dict:
    text = inp.get("text")
    if not isinstance(text, str):
        raise HandlerInputError("text.stats: input.text must be a string")
    if len(text) > 100000:
        raise HandlerInputError("text.stats: input.text is too long (max 100000 chars)")
    return {"chars": len(text), "words": len(text.split()), "lines": len(text.splitlines()),
            "sha256": sha256_hex(text.encode("utf-8"))}


def _h_json_canonicalize(inp: dict, ctx: dict) -> dict:
    if "value" not in inp:
        raise HandlerInputError("json.canonicalize: input.value is required")
    value = inp["value"]
    try:
        return {"canonical": _json_bytes(value).decode("utf-8"), "digest": _digest(value)}
    except (TypeError, ValueError) as exc:
        raise HandlerInputError("json.canonicalize: input.value is not JSON-serializable: %s" % exc)


def _h_collection_filter(inp: dict, ctx: dict) -> dict:
    items = inp.get("items")
    field = inp.get("field")
    if not isinstance(items, list):
        raise HandlerInputError("collection.filter: input.items must be a list")
    if not isinstance(field, str) or not field:
        raise HandlerInputError("collection.filter: input.field must be a non-empty string")
    if "equals" not in inp:
        raise HandlerInputError("collection.filter: input.equals is required")
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise HandlerInputError("collection.filter: input.items[%d] must be an object" % i)
    equals = inp["equals"]
    matched = [_clone(it) for it in items if it.get(field) == equals]
    return {"matched": matched, "count": len(matched)}


def _h_real_readonly(capability: str, inp: dict, ctx: dict) -> dict:
    from . import real_readonly_ops as _rro
    try:
        return _rro.run_readonly(capability, _clone(inp), root=ctx.get("root"))
    except _rro.OpRejected as exc:
        raise HandlerInputError(capability + ": " + str(exc))
    except _rro.OpInputError as exc:
        raise HandlerInputError(str(exc))


def _h_schema_gen_validate(inp: dict, ctx: dict) -> dict:
    return _h_real_readonly("schema-gen.validate", inp, ctx)


def _h_adapter_validate_package(inp: dict, ctx: dict) -> dict:
    return _h_real_readonly("adapter.validate-package", inp, ctx)


HANDLERS: dict[str, dict] = {
    "debug.echo": {"read_only": True, "version": "1", "run": _h_debug_echo,
                   "description": "纯函数：返回 {echo: input.value}，不读写任何文件"},
    "text.stats": {"read_only": True, "version": "1", "run": _h_text_stats,
                   "description": "纯函数：统计 input.text 的 chars/words/lines/sha256"},
    "json.canonicalize": {"read_only": True, "version": "1", "run": _h_json_canonicalize,
                          "description": "纯函数：对 input.value 输出 canonical 文本与 sha256 digest"},
    "collection.filter": {"read_only": True, "version": "1", "run": _h_collection_filter,
                          "description": "纯函数：按 input.field == input.equals 过滤 input.items"},
    "schema-gen.validate": {"read_only": True, "version": "1", "run": _h_schema_gen_validate,
                            "description": "受控真实只读：调用 V7-81 schema_gen.compile_schema+validate_instance 校验 input.source 与 input.value（不读写文件）"},
    "adapter.validate-package": {"read_only": True, "version": "1", "run": _h_adapter_validate_package,
                                 "description": "受控真实只读：调用 V6-64 adapter.validate_package 校验 input.package 契约包（不读写文件）"},
}

# 非只读能力：显式名单 + 名字里的写/副作用动词（只用于给出明确拒绝原因，永不执行）。
WRITE_CAPABILITIES = frozenset({
    "doc.write", "file.write", "file.delete", "file.save", "workspace-layout.save", "workspace-layout.switch",
    "workspace-layout.reset", "data-source.add", "data-source.remove", "data-source.refresh",
    "style-pack.apply", "style-pack.import", "extension.install", "extension.upgrade", "extension.rollback",
})
WRITE_VERBS = frozenset({"write", "save", "delete", "remove", "create", "update", "apply", "import", "install",
                         "upgrade", "rollback", "reset", "put", "patch", "post", "exec", "run", "emit", "send",
                         "refresh", "add", "set", "publish", "upload", "move", "rename"})


def capability_kind(capability: str) -> str:
    if capability in HANDLERS:
        return "read_only"
    low = str(capability).lower()
    parts = [p for p in re.split(r"[._\-]", low) if p]
    if low in WRITE_CAPABILITIES or any(p in WRITE_VERBS for p in parts):
        return "write"
    return "unknown"


def _handler_digest(name: str) -> str:
    h = HANDLERS[name]
    return _digest({"capability": name, "read_only": True, "version": h["version"], "description": h["description"]})


def _handler_info(name: str) -> dict:
    h = HANDLERS[name]
    return {"name": name, "read_only": True, "handler_digest": _handler_digest(name), "version": h["version"]}


def list_capabilities() -> dict:
    caps = []
    for name in sorted(HANDLERS):
        h = HANDLERS[name]
        caps.append({"capability": name, "read_only": True, "version": h["version"],
                     "description": h["description"], "handler_digest": _handler_digest(name)})
    result = {"schema": CAPABILITIES_SCHEMA, "capabilities": caps, "count": len(caps)}
    result["list_digest"] = _digest(caps)
    result["result_digest"] = _digest(result)
    return result


# ---------------------------------------------------------------- 产品摘要 / replay
def product_digest(root: str | Path) -> str:
    """产品 root 全部文件字节摘要，排除顶层 plugin-debug/ 调试日志目录。"""
    root_p = Path(root)
    files: list[dict] = []
    if root_p.is_dir():
        for p in sorted(root_p.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root_p).as_posix()
            if rel == DEBUG_DIR or rel.startswith(DEBUG_DIR + "/"):
                continue
            try:
                raw = p.read_bytes()
            except OSError as exc:
                _fail("NF-PDBG-006", "读取产品文件失败 %s: %s" % (rel, exc))
            files.append({"path": rel, "sha256": sha256_hex(raw), "bytes": len(raw)})
    return _digest({"schema": PRODUCT_DIGEST_SCHEMA, "files": files})


def _find_event(root_p: Path, event_id: str, session_id: str | None) -> tuple[dict, dict]:
    _check_event_id(event_id)
    if session_id is not None:
        doc = _load_trace_checked(root_p, session_id)
        ev = next((e for e in doc["events"] if e["id"] == event_id), None)
        if ev is None:
            _fail("NF-PDBG-002", "会话 %s 中未找到事件 %s" % (session_id, event_id))
        return doc, ev
    matches: list[tuple[dict, dict]] = []
    loaded = 0
    first_error: AppError | None = None
    for p in _trace_files(root_p):
        sid = p.stem
        if not SESSION_ID_RE.fullmatch(sid):
            continue
        try:
            doc = _load_trace_checked(root_p, sid)
        except AppError as exc:
            if first_error is None:
                first_error = exc
            continue
        loaded += 1
        for ev in doc["events"]:
            if ev["id"] == event_id:
                matches.append((doc, ev))
    if not matches:
        if loaded == 0 and first_error is not None:
            raise first_error
        _fail("NF-PDBG-002", "未在任何 current 会话中找到事件 %s（可用 sessions 查看；或显式给 SESSION）" % event_id)
    if len(matches) > 1:
        ids = ", ".join(m[0]["id"] for m in matches)
        _bad("事件 id %s 在多个会话中出现（%s）；请用 replay SESSION EVENT 或 --session 指定会话" % (event_id, ids))
    return matches[0]


def _handler_output_serializable(output: Any, capability: str) -> Any:
    try:
        return _clone(output)
    except (TypeError, ValueError) as exc:
        _fail("NF-PDBG-006", "replay handler %s 返回了不可序列化结果: %s" % (capability, exc))


def replay_event(root: str | Path | None, event_id: str, *, session_id: str | None = None,
                 by: str | None = None, at: str | None = None) -> dict:
    root_p = _root_path(root)
    doc, ev = _find_event(root_p, event_id, session_id)
    capability = ev["capability"]
    kind = capability_kind(capability)
    if kind == "write":
        _fail("NF-PDBG-005", "拒绝 replay：capability %r 是写/有副作用能力；调试台只重放已注册只读 capability（不执行写能力）" % capability,
              fix="用 nf plugin-debug capabilities 查看可重放只读能力；写能力请在正式通道经同意执行")
    if kind != "read_only":
        _fail("NF-PDBG-005", "拒绝 replay：capability %r 未注册为只读 replay handler（unknown capability）" % capability,
              fix="用 nf plugin-debug capabilities 查看已注册只读能力；未知能力不执行")
    if contains_redacted_marker(ev["input"]):
        _fail("NF-PDBG-005", "拒绝 replay：capability %r 的事件入参含已脱敏占位 %r，无法还原原始入参（trace 不保存明文，且不提供 --reveal）" % (capability, REDACTED_MARKER),
              fix="敏感入参不可重放；用不含敏感键的只读调用重新 record 后再 replay")
    at_s = _norm_at(at, "--at")
    by_s = _norm_by(by)
    handler = HANDLERS[capability]
    before = product_digest(root_p)
    scratch = tempfile.mkdtemp(prefix="nf-plugin-debug-scratch-")
    prev_cwd = os.getcwd()
    status = "ok"
    output: Any = None
    err_text: str | None = None
    try:
        os.chdir(scratch)
        t0 = time.perf_counter()
        try:
            output = handler["run"](_clone(ev["input"]), {"root": Path(scratch)})
        except HandlerInputError as exc:
            status = "error"
            err_text = redact_text(str(exc))[:MAX_ERROR_CHARS]
        elapsed = time.perf_counter() - t0
    finally:
        try:
            os.chdir(prev_cwd)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    duration_ms = max(0, int(round(elapsed * 1000)))
    if status == "ok":
        output = _handler_output_serializable(output, capability)
        replay_digest = _digest({"capability": capability, "input": ev["input"], "status": "ok", "output": output})
    else:
        replay_digest = _digest({"capability": capability, "input": ev["input"], "status": "error", "error": err_text})
    after = product_digest(root_p)
    if after != before:
        _fail("NF-PDBG-006", "replay 期间产品数据摘要变化，拒绝写 replay record（before=%s after=%s）" % (before, after),
              fix="replay handler 必须是只读纯函数；检查 root 下非 plugin-debug 文件是否被其他进程改动")
    record = {"schema": REPLAY_RECORD_SCHEMA, "id": _new_replay_id(), "trace_id": doc["id"],
              "trace_digest": doc["trace_digest"], "event_id": ev["id"], "capability": capability, "status": status,
              "input": _clone(ev["input"]), "input_digest": ev["input_digest"], "replay_digest": replay_digest,
              "duration_ms": duration_ms, "at": at_s, "by": by_s, "handler": _handler_info(capability),
              "product_digest_before": before, "product_digest_after": after, "product_unchanged": True,
              "redacted": True, "redaction": REDACTION_POLICY}
    if status == "ok":
        record["output"] = output
    else:
        record["error"] = err_text
    record["record_digest"] = _digest(record)
    record_path = _replay_path(root_p, record["id"])
    _write_json(record_path, record)
    result = dict(record)
    result["schema"] = REPLAY_SCHEMA
    result.update({"root": _posix(root_p), "record_path": _posix(record_path), "written": True})
    result["result_digest"] = _digest(result)
    return result


# ---------------------------------------------------------------- 导出
def _view_events(doc: dict) -> list[dict]:
    return _event_list(doc)


def _export_jsonl_bytes(header: dict, events: list[dict], footer: dict) -> bytes:
    lines = [_json_bytes(header).decode("utf-8")]
    for ev in events:
        lines.append(_json_bytes({"record_type": "event", "event": ev}).decode("utf-8"))
    lines.append(_json_bytes(footer).decode("utf-8"))
    return (NL.join(lines) + NL).encode("utf-8")


def export_trace(root: str | Path | None, session_id: str, *, out: str | Path | None = None,
                 fmt: str = "json") -> dict:
    root_p = _root_path(root)
    if fmt not in ("json", "jsonl"):
        _bad("--format 必须为 json 或 jsonl（实际 %r）" % (fmt,))
    doc = _load_trace_checked(root_p, session_id)
    events = _view_events(doc)
    ok, err, total = _counts(events)
    export_digest = _digest({"trace_digest": doc["trace_digest"], "count": len(events), "events": events})
    if fmt == "json":
        log = {"schema": EXPORT_LOG_SCHEMA, "marker": EXPORT_MARKER, "trace_id": doc["id"],
               "plugin": _clone(doc["plugin"]), "created_at": doc["created_at"], "created_by": doc["created_by"],
               "trace_digest": doc["trace_digest"], "count": len(events), "ok_count": ok, "error_count": err,
               "total_duration_ms": total, "redacted": True, "redaction": REDACTION_POLICY, "events": events,
               "export_digest": export_digest}
        data = _json_bytes(log) + NLB
    else:
        header = {"record_type": "header", "schema": EXPORT_LINE_SCHEMA, "marker": EXPORT_MARKER,
                  "trace_id": doc["id"], "plugin": _clone(doc["plugin"]), "created_at": doc["created_at"],
                  "created_by": doc["created_by"], "trace_digest": doc["trace_digest"], "count": len(events),
                  "ok_count": ok, "error_count": err, "total_duration_ms": total, "redacted": True,
                  "redaction": REDACTION_POLICY}
        footer = {"record_type": "footer", "export_digest": export_digest, "count": len(events),
                  "trace_digest": doc["trace_digest"]}
        data = _export_jsonl_bytes(header, events, footer)
    if out is None:
        out_path = _exports_dir(root_p) / (session_id + (".json" if fmt == "json" else ".jsonl"))
    else:
        out_path = Path(out).expanduser()
        if out_path.exists() and out_path.is_dir():
            _bad("--out 不能是目录: %s" % out_path)
        out_path = out_path.resolve()
    try:
        _atomic_write(out_path, data)
    except OSError as exc:
        _fail("NF-PDBG-006", "写导出文件失败: %s (%s)" % (out_path, exc))
    result = {"schema": EXPORT_SCHEMA, "format": fmt, "out": _posix(out_path), "bytes": len(data),
              "marker": EXPORT_MARKER, "trace_id": doc["id"], "trace_digest": doc["trace_digest"],
              "count": len(events), "ok_count": ok, "error_count": err, "total_duration_ms": total,
              "export_digest": export_digest, "redacted": True, "redaction": REDACTION_POLICY, "events": events}
    result["result_digest"] = _digest(result)
    return result


# ---------------------------------------------------------------- 导出文件校验
def _export_log_problems(doc: Any) -> list[tuple[str, str]]:
    probs: list[tuple[str, str]] = []
    if not isinstance(doc, dict):
        return [("export_invalid", "导出 JSON 顶层必须是对象")]
    if set(doc) != set(EXPORT_LOG_KEYS):
        return [("export_invalid", "导出 JSON 字段必须恰为 " + ",".join(EXPORT_LOG_KEYS))]
    if doc["schema"] != EXPORT_LOG_SCHEMA:
        probs.append(("export_invalid", "导出 schema 必须为 " + EXPORT_LOG_SCHEMA))
    if doc["marker"] != EXPORT_MARKER:
        probs.append(("export_invalid", "导出 marker 必须为 " + EXPORT_MARKER))
    if not isinstance(doc["trace_id"], str) or not SESSION_ID_RE.fullmatch(doc["trace_id"]):
        probs.append(("export_invalid", "导出 trace_id 非法"))
    probs += [("export_invalid", m) for m in _validate_plugin(doc["plugin"])]
    if not _valid_at(doc["created_at"]):
        probs.append(("export_invalid", "导出 created_at 非法"))
    if not isinstance(doc["created_by"], str) or not BY_RE.fullmatch(doc["created_by"]):
        probs.append(("export_invalid", "导出 created_by 非法"))
    if not _is_hex64(doc["trace_digest"]):
        probs.append(("export_invalid", "导出 trace_digest 非法"))
    if doc["redacted"] is not True or doc["redaction"] != REDACTION_POLICY:
        probs.append(("export_invalid", "导出必须 redacted=true 且 redaction=" + REDACTION_POLICY))
    events = doc["events"]
    if not isinstance(events, list) or not (1 <= len(events) <= MAX_EVENTS):
        probs.append(("export_invalid", "导出 events 必须是 1..%d 项数组" % MAX_EVENTS))
        return probs
    for i, ev in enumerate(events):
        for msg in _validate_event(ev):
            probs.append(("export_invalid", "events[%d]: %s" % (i, msg)))
        if isinstance(ev, dict) and ev.get("seq") != i + 1:
            probs.append(("export_invalid", "events[%d].seq 必须为 %d" % (i, i + 1)))
    ok = sum(1 for e in events if isinstance(e, dict) and e.get("status") == "ok")
    err = sum(1 for e in events if isinstance(e, dict) and e.get("status") == "error")
    total = sum(int(e["duration_ms"]) for e in events if isinstance(e, dict) and _is_int(e.get("duration_ms")))
    if not _is_int(doc["count"]) or doc["count"] != len(events):
        probs.append(("export_invalid", "导出 count 与 events 数不符"))
    if doc["ok_count"] != ok or doc["error_count"] != err:
        probs.append(("export_invalid", "导出 ok_count/error_count 与 events 不符"))
    if doc["total_duration_ms"] != total:
        probs.append(("export_invalid", "导出 total_duration_ms 与 events 不符"))
    if not _is_hex64(doc["export_digest"]):
        probs.append(("export_digest_mismatch", "导出 export_digest 必须 64 位小写 hex"))
    else:
        try:
            expected = _digest({"trace_digest": doc["trace_digest"], "count": doc["count"], "events": events})
        except (TypeError, ValueError) as exc:
            probs.append(("export_invalid", "导出不可序列化: %s" % exc))
        else:
            if doc["export_digest"] != expected:
                probs.append(("export_digest_mismatch", "export_digest 与导出内容摘要不符（导出文件被篡改）"))
    return probs


def _export_line_problems(lines: list[Any]) -> tuple[list[dict] | None, list[tuple[str, str]]]:
    probs: list[tuple[str, str]] = []
    if len(lines) < 3:
        return None, [("export_invalid", "JSONL 导出至少需要 header + 1 event + footer 三行")]
    header, middle, footer = lines[0], lines[1:-1], lines[-1]
    if not isinstance(header, dict) or set(header) != set(EXPORT_HEADER_KEYS):
        return None, [("export_invalid", "JSONL header 字段必须恰为 " + ",".join(EXPORT_HEADER_KEYS))]
    if not isinstance(footer, dict) or set(footer) != set(EXPORT_FOOTER_KEYS):
        return None, [("export_invalid", "JSONL footer 字段必须恰为 " + ",".join(EXPORT_FOOTER_KEYS))]
    if header.get("record_type") != "header" or footer.get("record_type") != "footer":
        probs.append(("export_invalid", "JSONL 首行必须 header、末行必须 footer"))
    if header["schema"] != EXPORT_LINE_SCHEMA or header["marker"] != EXPORT_MARKER:
        probs.append(("export_invalid", "JSONL header schema/marker 不符"))
    if not isinstance(header["trace_id"], str) or not SESSION_ID_RE.fullmatch(header["trace_id"]):
        probs.append(("export_invalid", "JSONL header trace_id 非法"))
    probs += [("export_invalid", m) for m in _validate_plugin(header["plugin"])]
    if not _valid_at(header["created_at"]):
        probs.append(("export_invalid", "JSONL header created_at 非法"))
    if not isinstance(header["created_by"], str) or not BY_RE.fullmatch(header["created_by"]):
        probs.append(("export_invalid", "JSONL header created_by 非法"))
    if not _is_hex64(header["trace_digest"]) or not _is_hex64(footer["trace_digest"]):
        probs.append(("export_invalid", "JSONL trace_digest 非法"))
    elif header["trace_digest"] != footer["trace_digest"]:
        probs.append(("export_invalid", "JSONL header/footer trace_digest 不一致"))
    if header["redacted"] is not True or header["redaction"] != REDACTION_POLICY:
        probs.append(("export_invalid", "JSONL header 必须 redacted=true 且 redaction=" + REDACTION_POLICY))
    events: list[dict] = []
    for i, rec in enumerate(middle):
        if not isinstance(rec, dict) or set(rec) != set(EXPORT_EVENT_KEYS) or rec.get("record_type") != "event":
            probs.append(("export_invalid", "JSONL 第 %d 行必须是 {record_type:event,event} 对象" % (i + 2)))
            continue
        ev = rec["event"]
        for msg in _validate_event(ev):
            probs.append(("export_invalid", "JSONL event[%d]: %s" % (i, msg)))
        if isinstance(ev, dict):
            events.append(ev)
            if ev.get("seq") != i + 1:
                probs.append(("export_invalid", "JSONL event[%d].seq 必须为 %d" % (i, i + 1)))
    if not events:
        probs.append(("export_invalid", "JSONL 导出没有任何事件"))
    ok = sum(1 for e in events if e.get("status") == "ok")
    err = sum(1 for e in events if e.get("status") == "error")
    total = sum(int(e["duration_ms"]) for e in events if _is_int(e.get("duration_ms")))
    count = header["count"]
    if not _is_int(count) or count != len(events) or footer["count"] != count:
        probs.append(("export_invalid", "JSONL count 与事件行数/页脚不符"))
    if header["ok_count"] != ok or header["error_count"] != err:
        probs.append(("export_invalid", "JSONL ok_count/error_count 与事件不符"))
    if header["total_duration_ms"] != total:
        probs.append(("export_invalid", "JSONL total_duration_ms 与事件不符"))
    if not _is_hex64(footer["export_digest"]):
        probs.append(("export_digest_mismatch", "JSONL export_digest 必须 64 位小写 hex"))
    else:
        try:
            expected = _digest({"trace_digest": header["trace_digest"], "count": count, "events": events})
        except (TypeError, ValueError) as exc:
            probs.append(("export_invalid", "JSONL 导出不可序列化: %s" % exc))
        else:
            if footer["export_digest"] != expected:
                probs.append(("export_digest_mismatch", "JSONL export_digest 与导出内容摘要不符（导出文件被篡改）"))
    return events, probs


def _inspect_export_file(path: Path) -> tuple[dict, list[tuple[str, str]]]:
    info = {"file": str(path), "format": "json" if path.suffix == ".jsonl" else "json", "trace_id": None,
            "count": None, "export_digest": None}
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return info, [("export_invalid", "无法读取导出文件: %s" % exc)]
    if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NLB):
        probs: list[tuple[str, str]] = [("export_not_canonical", "导出文件必须 UTF-8 无 BOM + LF 结尾")]
    else:
        probs = []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return info, probs + [("export_invalid", "导出文件非 UTF-8")]
    if path.suffix == ".jsonl":
        line_texts = text.split(NL)[:-1]
        docs: list[Any] = []
        if any(line == "" for line in line_texts):
            probs.append(("export_not_canonical", "JSONL 不允许空行"))
            line_texts = [line for line in line_texts if line]
        for i, line in enumerate(line_texts):
            try:
                obj = json.loads(line, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
            except (ValueError, RecursionError) as exc:
                return info, probs + [("export_invalid", "JSONL 第 %d 行 JSON 非法: %s" % (i + 1, exc))]
            if _json_bytes(obj).decode("utf-8") != line:
                probs.append(("export_not_canonical", "JSONL 第 %d 行不是 canonical 紧凑 JSON" % (i + 1)))
            docs.append(obj)
        if not docs:
            return info, probs + [("export_invalid", "JSONL 导出为空")]
        events, lprobs = _export_line_problems(docs)
        probs += lprobs
        if isinstance(docs[0], dict):
            info["trace_id"] = docs[0].get("trace_id") if isinstance(docs[0].get("trace_id"), str) else None
            info["count"] = docs[0].get("count") if _is_int(docs[0].get("count")) else None
        if isinstance(docs[-1], dict) and _is_hex64(docs[-1].get("export_digest")):
            info["export_digest"] = docs[-1]["export_digest"]
        return info, probs
    try:
        doc = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        return info, probs + [("export_invalid", "导出 JSON 非法: %s" % exc)]
    if _json_bytes(doc).decode("utf-8") + NL != text:
        probs.append(("export_not_canonical", "导出 JSON 必须为 canonical JSON + LF（无 pretty/多余空白）"))
    probs += _export_log_problems(doc)
    if isinstance(doc, dict):
        if isinstance(doc.get("trace_id"), str):
            info["trace_id"] = doc["trace_id"]
        if _is_int(doc.get("count")):
            info["count"] = doc["count"]
        if _is_hex64(doc.get("export_digest")):
            info["export_digest"] = doc["export_digest"]
    return info, probs


# ---------------------------------------------------------------- replay record 校验
def _replay_record_problems(doc: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["replay record 顶层必须是对象"]
    extra = sorted(set(doc) - set(REPLAY_CORE_KEYS))
    if extra:
        errs.append("replay record 含未知字段: " + ",".join(extra))
    missing = [k for k in REPLAY_REQUIRED if k not in doc]
    if missing:
        errs.append("replay record 缺少字段: " + ",".join(missing))
        return errs
    if doc["schema"] != REPLAY_RECORD_SCHEMA:
        errs.append("replay record schema 必须为 " + REPLAY_RECORD_SCHEMA)
    if not isinstance(doc["id"], str) or not REPLAY_ID_RE.fullmatch(doc["id"]):
        errs.append("replay record id 非法")
    if not isinstance(doc["trace_id"], str) or not SESSION_ID_RE.fullmatch(doc["trace_id"]):
        errs.append("replay record trace_id 非法")
    if not _is_hex64(doc["trace_digest"]):
        errs.append("replay record trace_digest 非法")
    if not isinstance(doc["event_id"], str) or not EVENT_ID_RE.fullmatch(doc["event_id"]):
        errs.append("replay record event_id 非法")
    if not isinstance(doc["capability"], str) or not CAPABILITY_RE.fullmatch(doc["capability"]):
        errs.append("replay record capability 非法")
    status = doc["status"]
    if status not in ("ok", "error"):
        errs.append("replay record status 必须 ok|error")
    if not isinstance(doc["input"], dict):
        errs.append("replay record input 必须是对象")
    elif doc["input_digest"] != _digest(doc["input"]):
        errs.append("replay record input_digest 与 input 不符")
    if not _is_hex64(doc["input_digest"]):
        errs.append("replay record input_digest 非法")
    if not _is_hex64(doc["replay_digest"]):
        errs.append("replay record replay_digest 非法")
    if not _is_int(doc["duration_ms"]) or not (0 <= doc["duration_ms"] <= MAX_DURATION_MS):
        errs.append("replay record duration_ms 非法")
    if not _valid_at(doc["at"]):
        errs.append("replay record at 非法")
    if not isinstance(doc["by"], str) or not BY_RE.fullmatch(doc["by"]):
        errs.append("replay record by 非法")
    handler = doc["handler"]
    if not isinstance(handler, dict) or set(handler) != set(HANDLER_KEYS):
        errs.append("replay record handler 字段必须恰为 " + ",".join(HANDLER_KEYS))
    else:
        if handler["name"] != doc["capability"]:
            errs.append("replay record handler.name 必须等于 capability")
        if handler["read_only"] is not True:
            errs.append("replay record handler.read_only 必须为 true")
        if not _is_hex64(handler["handler_digest"]):
            errs.append("replay record handler.handler_digest 非法")
        if not isinstance(handler["version"], str) or not handler["version"]:
            errs.append("replay record handler.version 非法")
    if not _is_hex64(doc["product_digest_before"]) or not _is_hex64(doc["product_digest_after"]):
        errs.append("replay record product digest 非法")
    elif doc["product_digest_before"] != doc["product_digest_after"]:
        errs.append("replay record product digest before/after 不同（产品数据被改动）")
    if doc["product_unchanged"] is not True:
        errs.append("replay record product_unchanged 必须为 true")
    if doc["redacted"] is not True or doc["redaction"] != REDACTION_POLICY:
        errs.append("replay record 必须 redacted=true 且 redaction=" + REDACTION_POLICY)
    if status == "ok":
        if "output" not in doc:
            errs.append("replay record status=ok 必须带 output")
        if "error" in doc:
            errs.append("replay record status=ok 不得带 error")
    elif status == "error":
        if "error" not in doc or not isinstance(doc["error"], str) or not doc["error"].strip():
            errs.append("replay record status=error 必须带非空 error")
        elif len(doc["error"]) > MAX_ERROR_CHARS:
            errs.append("replay record error 超过字符上限")
        if "output" in doc:
            errs.append("replay record status=error 不得带 output")
    if not _is_hex64(doc["record_digest"]):
        errs.append("replay record record_digest 非法")
    else:
        body = {k: v for k, v in doc.items() if k != "record_digest"}
        try:
            expected = _digest(body)
        except (TypeError, ValueError) as exc:
            errs.append("replay record 不可序列化: %s" % exc)
        else:
            if doc["record_digest"] != expected:
                errs.append("replay record record_digest 与内容摘要不符（记录被篡改）")
    return errs


def _replay_digest_for(doc: dict) -> str:
    if doc["status"] == "ok":
        return _digest({"capability": doc["capability"], "input": doc["input"], "status": "ok", "output": doc["output"]})
    return _digest({"capability": doc["capability"], "input": doc["input"], "status": "error", "error": doc["error"]})


def _rel_to_root(root_p: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root_p).as_posix()
    except (ValueError, OSError):
        return _posix(path)


def _verify_replays(root_p: Path, only_id: str | None) -> tuple[list[dict], list[dict]]:
    items: list[dict] = []
    issues: list[dict] = []
    d = _replays_dir(root_p)
    if only_id is not None:
        if not isinstance(only_id, str) or not REPLAY_ID_RE.fullmatch(only_id):
            _bad("replay id 非法: %r" % (only_id,))
        p = _replay_path(root_p, only_id)
        if not p.is_file():
            _fail("NF-PDBG-002", "未找到 replay 记录: %s" % only_id)
        files = [p]
    else:
        files = sorted(p for p in d.glob("*.json") if p.is_file()) if d.is_dir() else []
    for p in files:
        rel = _rel_to_root(root_p, p)
        item = {"file": rel, "id": p.stem if REPLAY_ID_RE.fullmatch(p.stem) else None, "trace_id": None,
                "event_id": None, "capability": None, "state": "current", "replay_digest": None,
                "record_digest": None}

        def add_issue(kind: str, code: str, msg: str) -> None:
            issues.append({"kind": kind, "code": code, "message": msg, "target": p.stem})
            if item["state"] == "current" or kind == "invalid":
                item["state"] = kind

        try:
            raw = p.read_bytes()
        except OSError as exc:
            add_issue("invalid", "replay_record_invalid", "无法读取 replay record: %s" % exc)
            items.append(item)
            continue
        probs: list[tuple[str, str]] = []
        if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NLB):
            probs.append(("replay_record_not_canonical", "replay record 必须 UTF-8 无 BOM + LF 结尾"))
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            add_issue("invalid", "replay_record_invalid", "replay record JSON 非法: %s" % exc)
            items.append(item)
            continue
        try:
            if _json_bytes(doc) + NLB != raw:
                probs.append(("replay_record_not_canonical", "replay record 必须为 canonical JSON + LF"))
        except (TypeError, ValueError) as exc:
            probs.append(("replay_record_invalid", "replay record 不可序列化: %s" % exc))
        rprobs = _replay_record_problems(doc)
        probs += [("replay_record_invalid", m) for m in rprobs]
        if isinstance(doc, dict):
            if isinstance(doc.get("id"), str):
                item["id"] = doc["id"]
            if p.stem != doc.get("id"):
                probs.append(("replay_record_invalid", "replay record 文件名与 id 不一致"))
            if isinstance(doc.get("trace_id"), str):
                item["trace_id"] = doc["trace_id"]
            if isinstance(doc.get("event_id"), str):
                item["event_id"] = doc["event_id"]
            if isinstance(doc.get("capability"), str):
                item["capability"] = doc["capability"]
            if _is_hex64(doc.get("replay_digest")):
                item["replay_digest"] = doc["replay_digest"]
            if _is_hex64(doc.get("record_digest")):
                item["record_digest"] = doc["record_digest"]
        # 即使结构有问题也尽量继续语义对账；只有 dict 且关键字段类型可用才做
        structural_ok = isinstance(doc, dict) and not rprobs
        if structural_ok:
            if _replay_digest_for(doc) != doc["replay_digest"]:
                probs.append(("replay_digest_mismatch", "replay_digest 与 capability/input/status/output|error 不符"))
            h = HANDLERS.get(doc["capability"])
            if h is None:
                probs.append(("handler_missing", "replay record 引用的只读 handler 已不存在: %s" % doc["capability"]))
            else:
                cur = _handler_info(doc["capability"])
                if doc["handler"]["handler_digest"] != cur["handler_digest"]:
                    probs.append(("handler_changed", "handler 已变更（handler_digest 与记录不符，旧 replay 结果需重放确认）"))
                else:
                    # 只读纯函数可安全复算：重签 output/status 而不同步真实 handler 结果的篡改也会被检出
                    try:
                        actual_out = h["run"](_clone(doc["input"]), {"root": None})
                        actual_status, actual_error = "ok", None
                    except HandlerInputError as exc:
                        actual_out, actual_status, actual_error = None, "error", redact_text(str(exc))[:MAX_ERROR_CHARS]
                    except Exception:
                        actual_out, actual_status, actual_error = None, "handler_error", None
                    if actual_status != doc["status"]:
                        probs.append(("replay_result_mismatch", "replay record 的 status 与只读 handler 复算结果不符"))
                    elif actual_status == "ok" and actual_out != doc["output"]:
                        probs.append(("replay_result_mismatch", "replay record 的 output 与只读 handler 复算结果不符"))
                    elif actual_status == "error" and actual_error != doc["error"]:
                        probs.append(("replay_result_mismatch", "replay record 的 error 与只读 handler 复算结果不符"))
            tp = _trace_path(root_p, doc["trace_id"])
            if not tp.is_file():
                probs.append(("replay_trace_missing", "replay record 引用的 trace 已缺失: %s" % doc["trace_id"]))
            else:
                insp = _inspect_trace_file(tp, file_id=doc["trace_id"])
                if insp["problems"]:
                    probs.append(("replay_trace_invalid", "replay record 引用的 trace 校验失败: %s" % insp["problems"][0][0]))
                else:
                    tdoc = insp["doc"]
                    # 注意：trace 之后合法 append 新事件会改变整份 trace_digest，因此 replay record 的 trace_digest
                    # 只作重放时溯源；校验以被重放事件仍存在且 capability/input/input_digest 一致为准。
                    tev = next((e for e in tdoc["events"] if e["id"] == doc["event_id"]), None)
                    if tev is None:
                        probs.append(("replay_event_missing", "replay record 引用的事件不存在: %s" % doc["event_id"]))
                    elif (tev["capability"] != doc["capability"] or tev["input"] != doc["input"]
                          or tev["input_digest"] != doc["input_digest"]):
                        probs.append(("replay_record_mismatch", "replay record 的 capability/input 与被重放事件不符"))
        stale_codes = {"handler_missing", "handler_changed", "replay_trace_missing", "replay_event_missing"}
        seen_codes: set = set()
        for code, msg in probs:
            if code in seen_codes:
                continue
            seen_codes.add(code)
            add_issue("stale" if code in stale_codes else "invalid", code, msg)
        items.append(item)
    return items, issues


# ---------------------------------------------------------------- verify 聚合
def _verify_sessions(root_p: Path) -> tuple[list[dict], list[dict]]:
    items: list[dict] = []
    issues: list[dict] = []
    idxp = _index_path(root_p)
    index_present = idxp.is_file()
    index_doc: dict | None = None
    index_invalid = False
    if index_present:
        try:
            raw = idxp.read_bytes()
        except OSError as exc:
            raw = None
            issues.append({"kind": "invalid", "code": "index_invalid", "message": "无法读取 index.json: %s" % exc,
                           "target": None})
            index_invalid = True
        if raw is not None:
            errs = _index_problems(raw)
            if errs:
                issues.append({"kind": "invalid", "code": "index_invalid", "message": errs[0], "target": None})
                index_invalid = True
            else:
                index_doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_hook)
    entries = {e["id"]: e for e in index_doc["sessions"]} if index_doc else {}
    traces = _trace_files(root_p)
    seen: set = set()
    for p in traces:
        sid = p.stem
        seen.add(sid)
        item = {"id": sid, "state": "current", "trace_digest": None, "event_count": None}
        if not SESSION_ID_RE.fullmatch(sid):
            issues.append({"kind": "invalid", "code": "trace_file_name_invalid",
                           "message": "trace 文件名不是合法会话 id: %s" % p.name, "target": sid})
            item["state"] = "invalid"
            items.append(item)
            continue
        insp = _inspect_trace_file(p, file_id=sid)
        if insp["doc"] is not None:
            _fill_verify_session_item(item, insp["doc"])
        if insp["problems"]:
            for code, msg in insp["problems"]:
                issues.append({"kind": "invalid", "code": code, "message": msg, "target": sid})
            item["state"] = "invalid"
        elif index_present and index_invalid:
            item["state"] = "stale"
        elif not index_present:
            issues.append({"kind": "stale", "code": "index_missing",
                           "message": "trace 存在但 index.json 缺失，无法确认 current（stale）", "target": sid})
            item["state"] = "stale"
        else:
            ent = entries.get(sid)
            if ent is None:
                issues.append({"kind": "stale", "code": "trace_unregistered",
                               "message": "trace 未在 index.json 登记（stale）", "target": sid})
                item["state"] = "stale"
            elif ent != _index_entry_from_doc(insp["doc"]):
                issues.append({"kind": "stale", "code": "trace_stale",
                               "message": "trace 与 index.json 登记不一致（trace 被改动或重签，stale）", "target": sid})
                item["state"] = "stale"
        items.append(item)
    if index_doc is not None:
        for ent in index_doc["sessions"]:
            sid = ent["id"]
            if sid in seen:
                continue
            issues.append({"kind": "stale", "code": "trace_missing",
                           "message": "index.json 登记的会话 trace 文件缺失（stale）", "target": sid})
            items.append({"id": sid, "state": "stale", "trace_digest": ent["trace_digest"],
                          "event_count": ent["event_count"]})
    items.sort(key=lambda it: it["id"])
    return items, issues


def _fill_verify_session_item(item: dict, doc: Any) -> None:
    if not isinstance(doc, dict):
        return
    if _is_hex64(doc.get("trace_digest")):
        item["trace_digest"] = doc["trace_digest"]
    if isinstance(doc.get("events"), list):
        item["event_count"] = len(doc["events"])


def _verify_exports(root_p: Path, only_path: Path | None) -> tuple[list[dict], list[dict]]:
    items: list[dict] = []
    issues: list[dict] = []
    if only_path is not None:
        files = [only_path]
    else:
        d = _exports_dir(root_p)
        files = sorted(p for p in d.glob("*") if p.is_file() and p.suffix in (".json", ".jsonl")) if d.is_dir() else []
    for p in files:
        rel = _rel_to_root(root_p, p)
        info, probs = _inspect_export_file(p)
        item = {"file": rel, "state": "current", "trace_id": info.get("trace_id"), "count": info.get("count"),
                "export_digest": info.get("export_digest")}
        seen_codes: set = set()
        for code, msg in probs:
            if code in seen_codes:
                continue
            seen_codes.add(code)
            issues.append({"kind": "invalid", "code": code, "message": msg, "target": rel})
            item["state"] = "invalid"
        items.append(item)
    return items, issues


def verify_store(root: str | Path | None = None, *, scope: str = "all", target: str | None = None) -> dict:
    root_p = _root_path(root)
    if scope not in ("all", "session", "replays", "replay", "export"):
        _bad("verify scope 非法: %r" % (scope,))
    sess_items: list[dict] = []
    replay_items: list[dict] = []
    export_items: list[dict] = []
    issues: list[dict] = []

    def take_sessions(only: str | None = None) -> None:
        all_items, all_issues = _verify_sessions(root_p)
        if only is not None:
            if not any(it["id"] == only for it in all_items):
                _fail("NF-PDBG-002", "未找到要 verify 的会话: %s" % only)
            sess_items.extend(it for it in all_items if it["id"] == only)
            issues.extend(i for i in all_issues if i.get("target") == only or i["code"] == "index_invalid")
        else:
            sess_items.extend(all_items)
            issues.extend(all_issues)

    if scope == "all":
        take_sessions()
        r_items, r_issues = _verify_replays(root_p, None)
        replay_items.extend(r_items)
        issues.extend(r_issues)
        e_items, e_issues = _verify_exports(root_p, None)
        export_items.extend(e_items)
        issues.extend(e_issues)
    elif scope == "session":
        if not isinstance(target, str) or not SESSION_ID_RE.fullmatch(target):
            _bad("verify SESSION 的会话 id 非法: %r" % (target,))
        take_sessions(target)
    elif scope == "replays":
        r_items, r_issues = _verify_replays(root_p, None)
        replay_items.extend(r_items)
        issues.extend(r_issues)
    elif scope == "replay":
        r_items, r_issues = _verify_replays(root_p, target)
        replay_items.extend(r_items)
        issues.extend(r_issues)
    elif scope == "export":
        if not isinstance(target, str) or not target:
            _bad("verify --export 需要文件路径")
        ep = Path(target).expanduser()
        if not ep.is_file():
            _fail("NF-PDBG-002", "未找到要 verify 的导出文件: %s" % target)
        e_items, e_issues = _verify_exports(root_p, ep)
        export_items.extend(e_items)
        issues.extend(e_issues)

    if scope == "export":
        scope_obj = {"kind": "export", "target": target}
    else:
        scope_obj = {"kind": scope, "target": target if scope in ("session", "replay") else None}
    counts = {"sessions": len(sess_items), "current_sessions": 0, "stale_sessions": 0, "invalid_sessions": 0,
              "replays": len(replay_items), "current_replays": 0, "stale_replays": 0, "invalid_replays": 0,
              "exports": len(export_items), "current_exports": 0, "stale_exports": 0, "invalid_exports": 0}
    for it in sess_items:
        counts[it["state"] + "_sessions"] += 1
    for it in replay_items:
        counts[it["state"] + "_replays"] += 1
    for it in export_items:
        counts[it["state"] + "_exports"] += 1
    if any(i["kind"] == "invalid" for i in issues):
        state = "invalid"
    elif any(i["kind"] == "stale" for i in issues):
        state = "stale"
    else:
        state = "current"
    state_digest = _digest({"schema": VERIFY_STATE_SCHEMA, "scope": scope_obj,
                            "sessions": [{"id": i["id"], "state": i["state"], "trace_digest": i["trace_digest"]} for i in sess_items],
                            "replays": [{"id": i["id"], "state": i["state"], "replay_digest": i["replay_digest"]} for i in replay_items],
                            "exports": [{"file": i["file"], "state": i["state"], "export_digest": i["export_digest"]} for i in export_items]})
    report = {"schema": VERIFY_SCHEMA, "root": _posix(root_p), "scope": scope_obj, "state": state,
              "valid": state == "current", "current": state == "current", "verified": state != "invalid",
              "counts": counts, "sessions": sess_items, "replays": replay_items, "exports": export_items,
              "issues": issues, "issue_count": len(issues), "state_digest": state_digest}
    report["result_digest"] = _digest(report)
    return report
