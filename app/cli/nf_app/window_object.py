"""V7-71 多窗口冲突锁（Window object conflict lock）：nf-window-object/1 + nf-window-conflict/1。

乐观并发锁（compare-and-swap）：对象内容为 fields(字段文本) 快照，每次成功提交/采纳新版本都追加
history（含完整 content 快照、content_digest、prev_digest、change_digest 链）；窗口 open 记录
base_version/object_digest；commit 时若当前版本仍等于 base 则写新版本；若已被其它窗口先改
（stale base）则绝不覆盖当前对象，只新建 open conflict（保存 base/current/proposed 三份内容与
逐差异字段定位），并抛出 NF-WOB-006 提示冲突。resolve 必须具名人类 by + 非空 reason，choice
current 保持对象字节不变并标记 resolved；choice proposed 把 proposed 原样写成新版本并追加
history，冲突 resolution.result_version 指向新版本。纯 Python；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, canonical_text, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
OBJ_SCHEMA = "nf-window-object/1"
CONFLICT_SCHEMA = "nf-window-conflict/1"
SESSION_SCHEMA = "nf-window-session/1"
OP_SCHEMA = "nf-window-object-operation/1"
OPEN_SCHEMA = "nf-window-object-open/1"
SHOW_SCHEMA = "nf-window-object-show/1"
CONFLICTS_SCHEMA = "nf-window-object-conflicts/1"
CONFLICT_SHOW_SCHEMA = "nf-window-object-conflict-show/1"
VERIFY_SCHEMA = "nf-window-object-verify/1"
LIST_SCHEMA = "nf-window-object-list/1"
HISTORY_ENTRY_SCHEMA = "nf-window-history-entry/1"
OBJECT_ID_SCHEMA = "nf-window-object-id/1"
CONFLICT_ID_SCHEMA = "nf-window-conflict-id/1"
SCHEMA_FILES = {
    "object": "nf-window-object.schema.json",
    "conflict": "nf-window-conflict.schema.json",
    "session": "nf-window-session.schema.json",
    "operation": "nf-window-object-operation.schema.json",
    "open": "nf-window-object-open.schema.json",
    "show": "nf-window-object-show.schema.json",
    "conflicts": "nf-window-object-conflicts.schema.json",
    "conflict_show": "nf-window-object-conflict-show.schema.json",
    "verify": "nf-window-object-verify.schema.json",
    "list": "nf-window-object-list.schema.json",
}
OBJECTS_REL = "window-objects/objects"
CONFLICTS_REL = "window-conflicts"
SESSIONS_REL = "window-sessions"
MAX_CONTENT_BYTES = 1048576
MAX_FIELD_CHARS = 20000
MAX_FIELDS = 32
MAX_HISTORY = 2000
MAX_INPUT_BYTES = 1048576
MAX_RECORD_BYTES = 12 * 1024 * 1024
MAX_REASON = 500
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
OBJ_RE = re.compile(r"^wob_[0-9a-f]{16}$")
CONFLICT_RE = re.compile(r"^wcf_[0-9a-f]{16}$")
WINDOW_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
INT_RE = re.compile(r"^-?[0-9]{1,9}$")
MACHINE_TOKENS = {
    "ai", "bot", "model", "gpt", "llm", "agent", "machine", "auto", "system",
    "assistant", "claude", "openai", "chatgpt", "robot", "automation",
}
WOB_EXITS = {
    "NF-WOB-001": 1, "NF-WOB-002": 2, "NF-WOB-003": 3,
    "NF-WOB-004": 3, "NF-WOB-005": 1, "NF-WOB-006": 1,
}


# --------------------------------------------------------------------------- helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, path=path, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return False
    return True


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not _valid_at(at):
        _err("NF-WOB-001", "--at 必须是合法 ISO8601 UTC 时间（如 2026-12-19T14:00:00Z）：" + repr(at))
    return str(at)


def _valid_window(value: Any) -> bool:
    return isinstance(value, str) and bool(WINDOW_RE.fullmatch(value)) and value != "init"


def _norm_window(value: Any, flag: str = "--window") -> str:
    if not _valid_window(value):
        _err("NF-WOB-001", flag + " 非法（须 [A-Za-z0-9][A-Za-z0-9_.-]{0,31} 且不得为保留字 init）：" + repr(value))
    return str(value)


def _valid_name(value: Any) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= 80 and value.strip() == value
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value))


def _norm_name(value: Any) -> str:
    if not _valid_name(value):
        _err("NF-WOB-001", "--name 须为 1..80 字符、无首尾空白/控制字符：" + repr(value))
    return str(value)


def _human_by_ok(value: Any) -> bool:
    if not isinstance(value, str) or not (1 <= len(value) <= 80) or value.strip() != value:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return False
    low = value.lower()
    rest = low
    for prefix in ("human:", "human/", "human-", "human_"):
        if rest.startswith(prefix):
            rest = rest[len(prefix):]
            break
    if not rest or rest == "human":
        return False
    tokens = [t for t in re.split(r"[^a-z0-9]+", rest) if t]
    if not tokens:
        return False
    machine_token = re.compile(r"^(?:ai|bot|gpt|llm|agent|model|machine|auto|system|assistant|claude|openai|chatgpt|robot|automation|gemini|qwen|deepseek)[0-9]*$")
    if any(t in MACHINE_TOKENS or machine_token.fullmatch(t) for t in tokens):
        return False
    raw_tokens = [t for t in re.split(r"[^a-z0-9]+", low) if t]
    if any(t in MACHINE_TOKENS or machine_token.fullmatch(t) for t in raw_tokens):
        return False
    return True


def _norm_human_by(by: Any) -> str:
    if not _human_by_ok(by):
        _err("NF-WOB-005", "resolve 必须给具名人类 --by（如 human:alice；拒绝空值、裸 human、ai/bot/model/gpt/llm/agent/machine/auto/system 等机器/模型样身份）：" + repr(by))
    return str(by)


def _valid_reason(value: Any) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= MAX_REASON and value.strip() == value
            and bool(value.strip()) and not any(ch in value for ch in ("\x00", "\r")))


def _norm_reason(reason: Any) -> str:
    if isinstance(reason, str):
        reason = reason.strip()
    if not _valid_reason(reason):
        _err("NF-WOB-005", "resolve 必须给非空 --reason（1..500 字符，无首尾空白/控制字符）：" + repr(reason))
    return str(reason)


def _as_int(value: Any, name: str, *, allow_none: bool = False) -> int | None:
    if value is None:
        if allow_none:
            return None
        _err("NF-WOB-001", name + " 不能为空")
    if isinstance(value, bool):
        _err("NF-WOB-001", name + " 必须是整数：" + repr(value))
    if isinstance(value, int):
        return value
    if isinstance(value, str) and INT_RE.fullmatch(value.strip()):
        return int(value.strip())
    _err("NF-WOB-001", name + " 必须是整数：" + repr(value))
    return None


def _norm_hex(value: Any, name: str = "--expect-digest") -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not HEX64_RE.fullmatch(value):
        _err("NF-WOB-001", name + " 必须是 64 位小写十六进制 sha256：" + repr(value))
    return value


def _default_root() -> Path:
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


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else _default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "window_object" / file_name


@lru_cache(maxsize=None)
def _validator(key: str):
    from jsonschema import Draft202012Validator

    schema = loads_strict(_schema_path(SCHEMA_FILES[key]).read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    return "/" + "/".join(parts) if parts else "/"


def _schema_errors(obj: Any, key: str) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
    return [{"path": _fmt_err_path(e), "message": str(e.message)[:400]} for e in errs]


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _has_sep(ref: str) -> bool:
    return ("/" in ref) or (os.sep in ref) or ((os.altsep or "/") in ref)


def _preview_text(value: Any, limit: int = 160) -> str:
    if value is None:
        return "∅"
    if not isinstance(value, str):
        return repr(value)
    one = value.replace("\t", "\\t").replace(NL, "\\n")
    return one if len(one) <= limit else one[:limit] + "…"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp." + str(os.getpid()))
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- content / locations
def _content_problem(value: Any) -> str | None:
    if not isinstance(value, dict) or not value:
        return "content 必须是非空 JSON 对象（字段名 → 文本）"
    if len(value) > MAX_FIELDS:
        return "content 字段数超过上限 " + str(MAX_FIELDS)
    for k, v in value.items():
        if not isinstance(k, str) or not FIELD_RE.fullmatch(k):
            return "content 字段名非法（须 [A-Za-z0-9][A-Za-z0-9_.-]{0,31}）：" + repr(k)
        if not isinstance(v, str):
            return "content 字段 " + k + " 的值必须是字符串（fields 文本）"
        if len(v) > MAX_FIELD_CHARS:
            return "content 字段 " + k + " 超过 " + str(MAX_FIELD_CHARS) + " 字符上限"
        if "\r" in v or "\x00" in v or v.startswith("\ufeff"):
            return "content 字段 " + k + " 禁止 CR/NUL/BOM"
    try:
        if len(canonical_bytes(value)) > MAX_CONTENT_BYTES:
            return "content canonical 字节数超过 " + str(MAX_CONTENT_BYTES)
    except Exception as exc:
        return "content 不可 canonical：" + str(exc)
    return None


def _norm_content(raw: Any, where: str = "content") -> dict:
    problem = _content_problem(raw)
    if problem is not None:
        _err("NF-WOB-001", where + " 非法：" + problem)
    return {k: raw[k] for k in sorted(raw)}


def _check_content(value: Any, issues: list[dict], base: str) -> None:
    problem = _content_problem(value)
    if problem is not None:
        issues.append(_issue("content_invalid", "integrity", problem, base))


def _line_range(text: Any) -> dict | None:
    if not isinstance(text, str):
        return None
    return {"start": 1, "end": len(text.split("\n"))}


def build_locations(base: dict, current: dict, proposed: dict) -> list[dict]:
    """逐差异字段定位：每个 base/current/proposed 不全相同的字段一条 location。"""
    locations: list[dict] = []
    for field in sorted(set(base) | set(current) | set(proposed)):
        b, c, p = base.get(field), current.get(field), proposed.get(field)
        if b == c == p:
            continue
        locations.append({
            "path": "/content/" + field,
            "field": field,
            "base": b,
            "current": c,
            "proposed": p,
            "line_ranges": {"base": _line_range(b), "current": _line_range(c), "proposed": _line_range(p)},
        })
    return locations


# --------------------------------------------------------------------------- digests / ids
def _entry_digest(entry: dict) -> str:
    return digest({
        "schema": HISTORY_ENTRY_SCHEMA,
        "version": entry["version"], "window": entry["window"], "base_version": entry["base_version"],
        "at": entry["at"], "content": entry["content"], "content_digest": entry["content_digest"],
        "prev_digest": entry["prev_digest"], "source": entry["source"], "conflict_id": entry["conflict_id"],
    })


def _make_entry(version: int, window: str, base_version: int, at: str, content: dict,
                prev_digest: str | None, source: str, conflict_id: str | None) -> dict:
    entry: dict[str, Any] = {
        "version": version, "window": window, "base_version": base_version, "at": at,
        "content": content, "content_digest": digest(content), "prev_digest": prev_digest,
        "source": source, "conflict_id": conflict_id,
    }
    entry["change_digest"] = _entry_digest(entry)
    return entry


def _object_id(name: str, created_at: str, content_digest: str) -> str:
    return "wob_" + digest({
        "schema": OBJECT_ID_SCHEMA, "name": name, "created_at": created_at, "content_digest": content_digest,
    })[:16]


def _conflict_id(object_id: str, seq: int, base_version: int, current_version: int, window: str, proposed_digest: str) -> str:
    return "wcf_" + digest({
        "schema": CONFLICT_ID_SCHEMA, "object_id": object_id, "seq": seq,
        "base_version": base_version, "current_version": current_version,
        "window": window, "proposed_digest": proposed_digest,
    })[:16]


def _object_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "object_digest"})


def _conflict_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "conflict_digest"})


def _session_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "session_digest"})


def _object_path(rt: Path, object_id: str) -> Path:
    return rt / "window-objects" / "objects" / (object_id + ".json")


def _conflict_path(rt: Path, conflict_id: str) -> Path:
    return rt / CONFLICTS_REL / (conflict_id + ".json")


def _session_path(rt: Path, window: str) -> Path:
    return rt / SESSIONS_REL / (window + ".json")


# --------------------------------------------------------------------------- input parsing
def _read_input_bytes(path: Any, flag: str) -> bytes:
    if not isinstance(path, str) or not path or "\x00" in path:
        _err("NF-WOB-001", flag + " 不能为空")
    if path == "-":
        try:
            raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        except Exception as exc:
            _err("NF-WOB-002", flag + " 读取 stdin 失败：" + str(exc))
        raw = raw or b""
    else:
        p = Path(path).expanduser()
        if not p.is_file():
            _err("NF-WOB-002", flag + " 文件不存在或不是普通文件：" + path, path=path)
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-WOB-002", flag + " 文件不可读：" + path + "：" + str(exc), path=path)
    if len(raw) > MAX_INPUT_BYTES:
        _err("NF-WOB-001", flag + " 文件超过 " + str(MAX_INPUT_BYTES) + " 字节上限")
    if raw.startswith(b"\xef\xbb\xbf"):
        _err("NF-WOB-001", flag + " 禁止 UTF-8 BOM")
    return raw


def _read_content_file(path: Any, flag: str) -> dict:
    raw = _read_input_bytes(path, flag)
    try:
        data = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-WOB-001", flag + " 不是合法严格 JSON（禁 BOM/重复键/浮点/NaN）：" + str(exc))
    except Exception as exc:
        _err("NF-WOB-001", flag + " JSON 解析失败：" + str(exc))
    return _norm_content(data, flag)


# --------------------------------------------------------------------------- inspect / verify objects
def _check_object(doc: dict, issues: list[dict]) -> None:
    h = doc.get("history")
    if not isinstance(h, list) or not h:
        return
    if doc.get("version") != len(h):
        issues.append(_issue("version_history_mismatch", "integrity",
                             "version=" + repr(doc.get("version")) + " 与 history 长度 " + str(len(h)) + " 不符", "/version"))
    if not _valid_at(doc.get("created_at")):
        issues.append(_issue("created_at_invalid", "integrity", "created_at 不是合法 ISO8601 UTC 时间", "/created_at"))
    if not _valid_at(doc.get("updated_at")):
        issues.append(_issue("updated_at_invalid", "integrity", "updated_at 不是合法 ISO8601 UTC 时间", "/updated_at"))
    if not _valid_name(doc.get("name")):
        issues.append(_issue("name_invalid", "integrity", "name 须为 1..80 字符、无首尾空白/控制字符", "/name"))
    _check_content(doc.get("content"), issues, "/content")
    prev = None
    for i, e in enumerate(h):
        base = "/history/" + str(i)
        if not isinstance(e, dict):
            continue
        if e.get("version") != i + 1:
            issues.append(_issue("history_version_invalid", "integrity",
                                 "history[" + str(i) + "].version 必须等于 " + str(i + 1), base + "/version"))
        if not _valid_at(e.get("at")):
            issues.append(_issue("history_at_invalid", "integrity", "history[" + str(i) + "].at 不是合法 ISO8601 时间", base + "/at"))
        win = e.get("window")
        if not (win == "init" or _valid_window(win)):
            issues.append(_issue("history_window_invalid", "integrity", "history[" + str(i) + "].window 非法", base + "/window"))
        _check_content(e.get("content"), issues, base + "/content")
        try:
            if e.get("content_digest") != digest(e.get("content")):
                issues.append(_issue("content_digest_mismatch", "integrity",
                                     "history[" + str(i) + "].content_digest 与 content 复算不符", base + "/content_digest"))
        except Exception:
            issues.append(_issue("content_digest_mismatch", "integrity", "history[" + str(i) + "].content 不可摘要", base + "/content_digest"))
        src = e.get("source")
        if i == 0:
            if e.get("prev_digest") is not None:
                issues.append(_issue("prev_digest_invalid", "integrity", "init 条目 prev_digest 必须为 null", base + "/prev_digest"))
            if e.get("base_version") != 0:
                issues.append(_issue("base_version_invalid", "integrity", "init 条目 base_version 必须为 0", base + "/base_version"))
            if e.get("window") != "init":
                issues.append(_issue("history_init_invalid", "integrity", "init 条目 window 必须为 init", base + "/window"))
            if src != "init":
                issues.append(_issue("history_init_invalid", "integrity", "history[0].source 必须为 init", base + "/source"))
            if e.get("conflict_id") is not None:
                issues.append(_issue("conflict_id_invalid", "integrity", "init 条目 conflict_id 必须为 null", base + "/conflict_id"))
            if e.get("at") != doc.get("created_at"):
                issues.append(_issue("created_at_mismatch", "integrity", "created_at 必须等于 history[0].at", "/created_at"))
        else:
            if e.get("prev_digest") != prev:
                issues.append(_issue("prev_digest_mismatch", "integrity",
                                     "history[" + str(i) + "].prev_digest 必须等于上一条 change_digest", base + "/prev_digest"))
            if e.get("base_version") != i:
                issues.append(_issue("base_version_invalid", "integrity",
                                     "history[" + str(i) + "].base_version 必须等于 " + str(i), base + "/base_version"))
            if src not in ("commit", "resolve"):
                issues.append(_issue("history_source_invalid", "integrity", "history[" + str(i) + "].source 非法", base + "/source"))
            if e.get("window") == "init":
                issues.append(_issue("history_window_invalid", "integrity", "非 init 条目 window 不得为 init", base + "/window"))
            if src == "resolve":
                if not (isinstance(e.get("conflict_id"), str) and CONFLICT_RE.fullmatch(e["conflict_id"])):
                    issues.append(_issue("conflict_id_invalid", "integrity", "resolve 条目必须带 wcf_<16hex> conflict_id", base + "/conflict_id"))
            elif e.get("conflict_id") is not None:
                issues.append(_issue("conflict_id_invalid", "integrity", "commit 条目 conflict_id 必须为 null", base + "/conflict_id"))
        try:
            want = _entry_digest(e)
        except Exception:
            want = None
        if want != e.get("change_digest"):
            issues.append(_issue("change_digest_mismatch", "integrity",
                                 "history[" + str(i) + "].change_digest 不复算（条目被改）", base + "/change_digest"))
        prev = e.get("change_digest")
    last = h[-1]
    if isinstance(last, dict):
        if doc.get("version") != last.get("version"):
            issues.append(_issue("version_history_mismatch", "integrity", "对象 version 必须等于末条 history.version", "/version"))
        if doc.get("content") != last.get("content"):
            issues.append(_issue("current_content_mismatch", "integrity", "对象 content 必须等于末条 history.content", "/content"))
        if doc.get("updated_at") != last.get("at"):
            issues.append(_issue("updated_at_mismatch", "integrity", "updated_at 必须等于末条 history.at", "/updated_at"))
    try:
        want_id = _object_id(doc["name"], doc["created_at"], h[0]["content_digest"])
    except Exception:
        want_id = None
    if doc.get("id") != want_id:
        issues.append(_issue("object_id_mismatch", "integrity", "id 不是由 name/created_at/初始 content_digest 确定性派生", "/id"))
    try:
        want_dig = _object_digest(doc)
    except Exception:
        want_dig = None
    if doc.get("object_digest") != want_dig:
        issues.append(_issue("object_digest_mismatch", "integrity", "object_digest 不复算（对象记录被改）", "/object_digest"))


def _inspect_object(path: Path, root: Path) -> tuple[dict, Any]:
    item: dict[str, Any] = {"kind": "object", "path": _display_path(path, root), "id": None, "valid": False,
                            "state": "invalid", "digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("record_unreadable", "integrity", "无法读取对象记录：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_RECORD_BYTES:
            issues.append(_issue("record_too_large", "integrity", "对象记录超过大小上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("record_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("record_schema_invalid", "integrity", "对象记录根必须是对象", "/"))
        doc = None
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("object_digest"), str):
            item["digest"] = doc["object_digest"]
        errs = _schema_errors(doc, "object")
        for e in errs[:30]:
            issues.append(_issue("object_schema_invalid", "integrity", e["message"], e["path"]))
        if not errs:
            _check_object(doc, issues)
            if path.parent == (root / "window-objects" / "objects") and path.stem != doc.get("id"):
                issues.append(_issue("filename_mismatch", "integrity",
                                     "对象文件名 " + path.name + " 与记录 id " + repr(doc.get("id")) + " 不一致", "/id"))
    integrity = any(i["kind"] == "integrity" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else "current"
    return item, doc


def _locate_id_or_path(root: Path, ref: Any, *, kind: str) -> Path:
    label = kind.upper()
    id_re = OBJ_RE if kind == "object" else CONFLICT_RE
    id_prefix = "wob_" if kind == "object" else "wcf_"
    rel_dir = ("window-objects/objects" if kind == "object" else CONFLICTS_REL)
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref:
        _err("NF-WOB-001", label + " 不能为空：须给 " + id_prefix + "<16hex> id 或 --root 内记录文件路径")
    r = ref.strip()
    rt = root.resolve()
    if _has_sep(r) or r.endswith(".json"):
        p = Path(r).expanduser()
        cand = (p if p.is_absolute() else (root / p)).resolve()
        try:
            cand.relative_to(rt)
        except ValueError:
            _err("NF-WOB-001", label + " 文件路径必须位于 --root 内：" + repr(ref))
        return cand
    if not id_re.fullmatch(r):
        _err("NF-WOB-001", label + " 须为 " + id_prefix + "<16hex> id 或 --root 内记录文件路径：" + repr(ref))
    return rt / rel_dir / (r + ".json")


def _require_object(root: Path | str | None, ref: Any) -> tuple[Path, Path, dict, dict]:
    rt = _root(root)
    path = _locate_id_or_path(rt, ref, kind="object")
    if not path.is_file():
        _err("NF-WOB-002", "找不到窗口对象：" + repr(ref) + "（给 wob_ id 或 --root 内对象记录路径；先 init）")
    item, doc = _inspect_object(path, rt)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else {}
        _err("NF-WOB-003", "对象校验失败/被篡改，拒绝读取：[" + str(first.get("code")) + "] " + str(first.get("message")),
             path=first.get("path"), result=item)
    assert isinstance(doc, dict)
    return rt, path, doc, item


# --------------------------------------------------------------------------- inspect conflicts
def _check_conflict(doc: dict, issues: list[dict]) -> None:
    if not _valid_at(doc.get("created_at")):
        issues.append(_issue("created_at_invalid", "integrity", "created_at 不是合法 ISO8601 UTC 时间", "/created_at"))
    if not _valid_at(doc.get("current_at")):
        issues.append(_issue("current_at_invalid", "integrity", "current_at 不是合法 ISO8601 UTC 时间", "/current_at"))
    if not _valid_name(doc.get("object_name")):
        issues.append(_issue("object_name_invalid", "integrity", "object_name 须为 1..80 字符、无首尾空白/控制字符", "/object_name"))
    if not _valid_window(doc.get("window")):
        issues.append(_issue("window_invalid", "integrity", "window 非法", "/window"))
    if not _valid_window(doc.get("current_window")):
        issues.append(_issue("current_window_invalid", "integrity", "current_window 非法", "/current_window"))
    bv, cv = doc.get("base_version"), doc.get("current_version")
    if not (isinstance(bv, int) and not isinstance(bv, bool) and bv >= 1):
        issues.append(_issue("base_version_invalid", "integrity", "base_version 须为 >=1 整数", "/base_version"))
    if not (isinstance(cv, int) and not isinstance(cv, bool) and cv >= 1):
        issues.append(_issue("current_version_invalid", "integrity", "current_version 须为 >=1 整数", "/current_version"))
    elif isinstance(bv, int) and cv <= bv:
        issues.append(_issue("version_order_invalid", "integrity", "current_version 必须大于 base_version", "/current_version"))
    for name in ("base_content", "current_content", "proposed_content"):
        _check_content(doc.get(name), issues, "/" + name)
    for name in ("base_digest", "current_digest", "proposed_digest"):
        field = name.replace("_digest", "_content")
        try:
            if doc.get(name) != digest(doc.get(field)):
                issues.append(_issue(name + "_mismatch", "integrity", name + " 与 " + field + " 复算不符", "/" + name))
        except Exception:
            issues.append(_issue(name + "_mismatch", "integrity", field + " 不可摘要", "/" + name))
    try:
        want_locs = build_locations(doc["base_content"], doc["current_content"], doc["proposed_content"])
    except Exception:
        want_locs = None
    if doc.get("locations") != want_locs:
        issues.append(_issue("locations_mismatch", "integrity",
                             "locations 不复算（必须逐差异字段由 base/current/proposed 重建；字段/path/行范围/内容被改）", "/locations"))
    try:
        want_id = _conflict_id(doc["object_id"], doc["seq"], doc["base_version"], doc["current_version"], doc["window"], doc["proposed_digest"])
    except Exception:
        want_id = None
    if doc.get("id") != want_id:
        issues.append(_issue("conflict_id_mismatch", "integrity", "id 不是由 object_id/seq/base/current/window/proposed_digest 确定性派生", "/id"))
    status = doc.get("status")
    res = doc.get("resolution")
    if status == "open":
        if res is not None:
            issues.append(_issue("resolution_invalid", "integrity", "open 冲突的 resolution 必须为 null", "/resolution"))
    elif status == "resolved":
        if not isinstance(res, dict):
            issues.append(_issue("resolution_invalid", "integrity", "resolved 冲突必须有 resolution", "/resolution"))
        else:
            choice = res.get("choice")
            if choice not in ("current", "proposed"):
                issues.append(_issue("resolution_choice_invalid", "integrity", "resolution.choice 必须是 current|proposed", "/resolution/choice"))
            if not _human_by_ok(res.get("by")):
                issues.append(_issue("resolution_by_invalid", "integrity", "resolution.by 必须是具名人类（拒绝机器/模型样 by）", "/resolution/by"))
            if not _valid_reason(res.get("reason")):
                issues.append(_issue("resolution_reason_invalid", "integrity", "resolution.reason 必须非空（1..500，无首尾空白）", "/resolution/reason"))
            if not _valid_at(res.get("at")):
                issues.append(_issue("resolution_at_invalid", "integrity", "resolution.at 不是合法 ISO8601 时间", "/resolution/at"))
            rv = res.get("result_version")
            if choice == "current":
                if rv != cv:
                    issues.append(_issue("resolution_version_invalid", "integrity", "choice=current 时 result_version 必须等于 current_version", "/resolution/result_version"))
                if res.get("result_digest") != doc.get("current_digest"):
                    issues.append(_issue("resolution_digest_invalid", "integrity", "choice=current 时 result_digest 必须等于 current_digest", "/resolution/result_digest"))
            elif choice == "proposed":
                if rv != (cv + 1 if isinstance(cv, int) else None):
                    issues.append(_issue("resolution_version_invalid", "integrity", "choice=proposed 时 result_version 必须等于 current_version+1", "/resolution/result_version"))
                if res.get("result_digest") != doc.get("proposed_digest"):
                    issues.append(_issue("resolution_digest_invalid", "integrity", "choice=proposed 时 result_digest 必须等于 proposed_digest", "/resolution/result_digest"))
    else:
        issues.append(_issue("status_invalid", "integrity", "status 必须是 open|resolved", "/status"))
    try:
        want_dig = _conflict_digest(doc)
    except Exception:
        want_dig = None
    if doc.get("conflict_digest") != want_dig:
        issues.append(_issue("conflict_digest_mismatch", "integrity", "conflict_digest 不复算（冲突记录被改）", "/conflict_digest"))


def _load_object_cached(root: Path, object_id: str, cache: dict | None) -> tuple[Path, dict, Any] | None:
    if not isinstance(object_id, str) or not OBJ_RE.fullmatch(object_id):
        return None
    key = (str(root.resolve()), object_id)
    if cache is not None and key in cache:
        return cache[key]
    path = _object_path(root, object_id)
    if not path.is_file():
        res = None
    else:
        item, doc = _inspect_object(path, root)
        res = (path, item, doc)
    if cache is not None:
        cache[key] = res
    return res


def _check_conflict_object(doc: dict, obj: dict, issues: list[dict]) -> None:
    h = obj.get("history")
    cv = doc.get("current_version")
    bv = doc.get("base_version")
    if not isinstance(h, list) or not isinstance(cv, int) or not isinstance(bv, int) or cv < 1 or bv < 1:
        return
    if cv > len(h):
        issues.append(_issue("conflict_version_missing", "integrity", "对象 history 不存在 current_version=" + str(cv), "/current_version"))
        return
    if bv > len(h):
        issues.append(_issue("conflict_version_missing", "integrity", "对象 history 不存在 base_version=" + str(bv), "/base_version"))
        return
    be, ce = h[bv - 1], h[cv - 1]
    if not isinstance(be, dict) or be.get("content") != doc.get("base_content") or be.get("content_digest") != doc.get("base_digest"):
        issues.append(_issue("conflict_base_mismatch", "integrity", "冲突 base_content/base_digest 与对象 history[base_version] 不符", "/base_content"))
    if not isinstance(ce, dict) or ce.get("content") != doc.get("current_content") or ce.get("content_digest") != doc.get("current_digest"):
        issues.append(_issue("conflict_current_mismatch", "integrity", "冲突 current_content/current_digest 与对象 history[current_version] 不符", "/current_content"))
    if isinstance(ce, dict) and (ce.get("window") != doc.get("current_window") or ce.get("at") != doc.get("current_at")):
        issues.append(_issue("conflict_current_meta_mismatch", "integrity", "冲突 current_window/current_at 与对象 history[current_version] 不符", "/current_window"))
    if doc.get("status") == "open":
        if obj.get("version") != cv or obj.get("content") != doc.get("current_content"):
            issues.append(_issue("object_advanced", "stale",
                                 "对象已前进到 v" + str(obj.get("version")) + "（content 也已变），开放冲突针对 current v" + str(cv) + " 已过期；不可再 resolve",
                                 "/current_version"))
        return
    res = doc.get("resolution")
    if not isinstance(res, dict):
        return
    choice = res.get("choice")
    rv = res.get("result_version")
    if not isinstance(rv, int) or rv < 1 or rv > len(h):
        issues.append(_issue("resolution_version_mismatch", "integrity", "resolution.result_version 在对象 history 中不存在", "/resolution/result_version"))
        return
    re_ = h[rv - 1]
    if choice == "proposed":
        if not isinstance(re_, dict) or re_.get("content") != doc.get("proposed_content") or re_.get("content_digest") != doc.get("proposed_digest"):
            issues.append(_issue("resolution_result_mismatch", "integrity", "choice=proposed 的结果版本内容必须等于 proposed_content", "/resolution/result_version"))
        elif (re_.get("source") != "resolve" or re_.get("conflict_id") != doc.get("id")
              or re_.get("window") != doc.get("window") or re_.get("at") != res.get("at")):
            issues.append(_issue("resolution_history_mismatch", "integrity",
                                 "choice=proposed 的结果版本必须是 source=resolve、conflict_id/window/at 与本冲突一致的 history 条目",
                                 "/resolution/result_version"))
    if obj.get("version", 0) < cv:
        issues.append(_issue("object_version_behind", "integrity", "对象 version 小于冲突 current_version", "/current_version"))


def _inspect_conflict(path: Path, root: Path, objects_cache: dict | None = None) -> tuple[dict, Any]:
    item: dict[str, Any] = {"kind": "conflict", "path": _display_path(path, root), "id": None, "valid": False,
                            "state": "invalid", "digest": None, "issues": [], "object_id": None}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("record_unreadable", "integrity", "无法读取冲突记录：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_RECORD_BYTES:
            issues.append(_issue("record_too_large", "integrity", "冲突记录超过大小上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("record_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("record_schema_invalid", "integrity", "冲突记录根必须是对象", "/"))
        doc = None
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("object_id"), str):
            item["object_id"] = doc["object_id"]
        if isinstance(doc.get("conflict_digest"), str):
            item["digest"] = doc["conflict_digest"]
        errs = _schema_errors(doc, "conflict")
        for e in errs[:30]:
            issues.append(_issue("conflict_schema_invalid", "integrity", e["message"], e["path"]))
        if not errs:
            _check_conflict(doc, issues)
            if path.parent == (root / CONFLICTS_REL) and path.stem != doc.get("id"):
                issues.append(_issue("filename_mismatch", "integrity",
                                     "冲突文件名 " + path.name + " 与记录 id " + repr(doc.get("id")) + " 不一致", "/id"))
            found = _load_object_cached(root, doc.get("object_id"), objects_cache)
            if found is None:
                issues.append(_issue("object_missing", "stale", "冲突引用的对象不存在：" + str(doc.get("object_id")), "/object_id"))
            else:
                _opath, oitem, odoc = found
                if not oitem["valid"]:
                    issues.append(_issue("object_invalid", "integrity", "冲突引用的对象完整性校验失败（tamper/invalid）", "/object_id"))
                elif isinstance(odoc, dict):
                    _check_conflict_object(doc, odoc, issues)
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item, doc


def _require_conflict(root: Path | str | None, ref: Any, *, objects_cache: dict | None = None) -> tuple[Path, Path, dict, dict]:
    rt = _root(root)
    path = _locate_id_or_path(rt, ref, kind="conflict")
    if not path.is_file():
        _err("NF-WOB-002", "找不到冲突：" + repr(ref) + "（给 wcf_ id 或 --root 内冲突记录路径）")
    item, doc = _inspect_conflict(path, rt, objects_cache)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else {}
        _err("NF-WOB-003", "冲突校验失败/被篡改，拒绝读取：[" + str(first.get("code")) + "] " + str(first.get("message")),
             path=first.get("path"), result=item)
    if item["state"] == "stale":
        first = next(i for i in item["issues"] if i["kind"] == "stale")
        _err("NF-WOB-004", "冲突已 stale（对象已前进/缺失），拒绝读取或解决：[" + str(first.get("code")) + "] " + str(first.get("message")),
             path=first.get("path"), result=item)
    assert isinstance(doc, dict)
    return rt, path, doc, item


# --------------------------------------------------------------------------- inspect sessions
def _check_session(doc: dict, issues: list[dict]) -> None:
    if not _valid_at(doc.get("updated_at")):
        issues.append(_issue("updated_at_invalid", "integrity", "updated_at 不是合法 ISO8601 UTC 时间", "/updated_at"))
    if not _valid_window(doc.get("window")):
        issues.append(_issue("window_invalid", "integrity", "window 非法", "/window"))
    opens = doc.get("opens")
    if not isinstance(opens, dict) or not opens:
        issues.append(_issue("opens_invalid", "integrity", "opens 必须是非空对象", "/opens"))
        return
    for key in sorted(opens):
        base = "/opens/" + key
        e = opens[key]
        if not OBJ_RE.fullmatch(key):
            issues.append(_issue("open_key_invalid", "integrity", "opens 键必须是 wob_<16hex>", base))
        if not isinstance(e, dict):
            continue
        if e.get("object_id") != key:
            issues.append(_issue("open_object_id_mismatch", "integrity", "opens[" + key + "].object_id 必须等于键", base + "/object_id"))
        if not _valid_at(e.get("opened_at")):
            issues.append(_issue("opened_at_invalid", "integrity", "opened_at 不是合法 ISO8601 时间", base + "/opened_at"))
        bv = e.get("base_version")
        if not (isinstance(bv, int) and not isinstance(bv, bool) and bv >= 1):
            issues.append(_issue("base_version_invalid", "integrity", "base_version 须为 >=1 整数", base + "/base_version"))
    try:
        want = _session_digest(doc)
    except Exception:
        want = None
    if doc.get("session_digest") != want:
        issues.append(_issue("session_digest_mismatch", "integrity", "session_digest 不复算（会话记录被改）", "/session_digest"))


def _inspect_session(path: Path, root: Path, objects_cache: dict | None = None) -> tuple[dict, Any]:
    item: dict[str, Any] = {"kind": "session", "path": _display_path(path, root), "id": None, "valid": False,
                            "state": "invalid", "digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("record_unreadable", "integrity", "无法读取窗口会话：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_RECORD_BYTES:
            issues.append(_issue("record_too_large", "integrity", "窗口会话超过大小上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("record_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("record_schema_invalid", "integrity", "窗口会话根必须是对象", "/"))
        doc = None
    if isinstance(doc, dict):
        win = doc.get("window")
        if isinstance(win, str):
            item["id"] = win
        if isinstance(doc.get("session_digest"), str):
            item["digest"] = doc["session_digest"]
        errs = _schema_errors(doc, "session")
        for e in errs[:30]:
            issues.append(_issue("session_schema_invalid", "integrity", e["message"], e["path"]))
        if not errs:
            _check_session(doc, issues)
            if path.parent == (root / SESSIONS_REL) and path.stem != doc.get("window"):
                issues.append(_issue("filename_mismatch", "integrity",
                                     "会话文件名 " + path.name + " 与 window " + repr(doc.get("window")) + " 不一致", "/window"))
            opens = doc.get("opens") if isinstance(doc.get("opens"), dict) else {}
            for key in sorted(opens):
                e = opens[key]
                if not isinstance(e, dict):
                    continue
                found = _load_object_cached(root, key, objects_cache)
                base = "/opens/" + key
                if found is None:
                    issues.append(_issue("object_missing", "stale", "会话打开的对象不存在：" + key, base + "/object_id"))
                    continue
                _opath, oitem, odoc = found
                if not oitem["valid"]:
                    issues.append(_issue("object_invalid", "integrity", "会话引用的对象完整性校验失败", base + "/object_id"))
                    continue
                if not isinstance(odoc, dict):
                    continue
                bv = e.get("base_version")
                h = odoc.get("history")
                if not isinstance(bv, int) or not isinstance(h, list) or bv < 1 or bv > len(h):
                    issues.append(_issue("session_base_missing", "integrity", "会话 base_version=" + repr(bv) + " 在对象 history 中不存在", base + "/base_version"))
                    continue
                if h[bv - 1].get("content_digest") != e.get("content_digest"):
                    issues.append(_issue("session_base_mismatch", "integrity", "会话 content_digest 与对象 history[base_version] 不符", base + "/content_digest"))
                if bv == odoc.get("version") and e.get("object_digest") != odoc.get("object_digest"):
                    issues.append(_issue("session_object_digest_mismatch", "integrity", "会话 base 为当前版本时 object_digest 必须等于对象 object_digest", base + "/object_digest"))
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item, doc


def _load_session_for_write(rt: Path, window: str) -> dict | None:
    path = _session_path(rt, window)
    if not path.exists():
        return None
    if not path.is_file():
        _err("NF-WOB-003", "窗口会话落点不是普通文件，拒绝覆盖：" + _display_path(path, rt))
    item, doc = _inspect_session(path, rt)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else {}
        _err("NF-WOB-003", "窗口会话校验失败/被篡改，拒绝写入：[" + str(first.get("code")) + "] " + str(first.get("message")),
             path=first.get("path"), result=item)
    if item["state"] == "stale":
        first = next(i for i in item["issues"] if i["kind"] == "stale")
        _err("NF-WOB-004", "窗口会话已 stale（引用的对象缺失），拒绝写入：[" + str(first.get("code")) + "] " + str(first.get("message")),
             path=first.get("path"), result=item)
    assert isinstance(doc, dict)
    return doc


def _write_session(rt: Path, session: dict) -> Path:
    session = {k: v for k, v in session.items() if k != "session_digest"}
    session["session_digest"] = _session_digest(session)
    path = _session_path(rt, session["window"])
    _atomic_write(path, canonical_bytes(session) + bytes([10]))
    return path


def _expect_object(expect: Any, doc: dict, item: dict, what: str = "object_digest") -> None:
    if expect is not None and doc.get(what) != expect:
        _err("NF-WOB-004", "--expect-digest " + expect[:12] + "… 与当前 " + what + " " + str(doc.get(what))[:12] + "… 不符（stale，零写）", result=item)


# --------------------------------------------------------------------------- renderers
def _locs_text(conflict: dict) -> list[str]:
    lines: list[str] = []
    for loc in conflict["locations"]:
        lr = loc["line_ranges"]
        def _rg(x: Any) -> str:
            return "-" if x is None else str(x["start"]) + ".." + str(x["end"])
        lines.append("- " + loc["path"] + "（字段 " + loc["field"] + "） 行范围 base[" + _rg(lr["base"]) + "] current["
                     + _rg(lr["current"]) + "] proposed[" + _rg(lr["proposed"]) + "]")
        lines.append("    base: " + _preview_text(loc["base"]))
        lines.append("    current: " + _preview_text(loc["current"]))
        lines.append("    proposed: " + _preview_text(loc["proposed"]))
    if not lines:
        lines.append("(无明显字段差异：current 与 proposed 相同)")
    return lines


def render_conflict_prompt(conflict: dict, object_digest: str | None = None) -> str:
    cv = conflict["current_version"]
    lines = [
        "冲突！对象 " + conflict["object_id"] + "「" + conflict["object_name"] + "」当前 v" + str(cv)
        + "，窗口 " + conflict["window"] + " 仍基于 v" + str(conflict["base_version"]) + " 提交，已拒绝覆盖。",
        "发生时间/who：窗口 " + conflict["window"] + " 于 " + conflict["created_at"] + " 提交；当前 v" + str(cv)
        + " 由窗口 " + conflict["current_window"] + " 于 " + conflict["current_at"] + " 写入。",
        "已创建/复用冲突 " + conflict["id"] + "（seq=" + str(conflict["seq"]) + "，status=" + conflict["status"]
        + "）；对象保持 v" + str(cv) + (("，object_digest=" + object_digest) if object_digest else "") + "，未写入任何旧值。",
        "哪里冲突：逐差异字段定位 " + str(len(conflict["locations"])) + " 处：",
    ]
    lines.extend(_locs_text(conflict))
    lines.append("下一步（必须具名人类 + 非空原因）：nf window-object resolve " + conflict["id"]
                 + " --choice current|proposed --by human:<你> --reason \"<为什么这样选>\"")
    return NL.join(lines)


def render_conflict(conflict: dict, object_digest: str | None = None, extra: list[str] | None = None) -> str:
    lines = [render_conflict_prompt(conflict, object_digest)]
    res = conflict.get("resolution")
    if res is not None:
        lines.append("已解决：choice=" + res["choice"] + " · by=" + res["by"] + " · at=" + res["at"]
                     + " · reason=" + res["reason"] + " · result_version=v" + str(res["result_version"])
                     + " · result_digest=" + res["result_digest"])
    else:
        lines.append("状态：open（等待具名人类解决；current 与 proposed 都保存在冲突中，不丢任一方）")
    if extra:
        lines.extend(extra)
    lines.append("conflict_digest=" + conflict["conflict_digest"])
    return NL.join(lines)


def render_object_view(doc: dict, entry: dict, is_current: bool) -> str:
    lines = [
        "窗口对象 " + doc["id"] + "「" + doc["name"] + "」当前 v" + str(doc["version"]) + " · object_digest=" + doc["object_digest"]
        + " · created_at=" + doc["created_at"] + " · updated_at=" + doc["updated_at"],
        "查看版本 v" + str(entry["version"]) + "（" + ("当前" if is_current else "历史/旧版本") + "）· window=" + entry["window"]
        + " · base_version=" + str(entry["base_version"]) + " · at=" + entry["at"] + " · source=" + entry["source"]
        + " · conflict_id=" + str(entry["conflict_id"]) + " · content_digest=" + entry["content_digest"]
        + " · change_digest=" + entry["change_digest"] + " · prev_digest=" + str(entry["prev_digest"]),
    ]
    for field in sorted(entry["content"]):
        lines.append("字段 " + field + ": " + _preview_text(entry["content"][field], 240))
    lines.append("历史（全部可查）：")
    for e in doc["history"]:
        lines.append("  v" + str(e["version"]) + " · window=" + e["window"] + " · base_version=" + str(e["base_version"])
                     + " · source=" + e["source"] + " · at=" + e["at"] + " · content_digest=" + e["content_digest"]
                     + " · change_digest=" + e["change_digest"] + " · conflict_id=" + str(e["conflict_id"]))
    return NL.join(lines)


# --------------------------------------------------------------------------- init
def _build_operation(*, action: str, changed: bool, written: bool, object_path: str, obj: dict, conflict: dict | None,
                     conflict_path: str | None, choice: str | None = None, result_version: int | None = None) -> dict:
    out: dict[str, Any] = {
        "schema": OP_SCHEMA, "action": action, "changed": bool(changed), "written": bool(written),
        "object_id": obj["id"], "object_path": object_path, "object_version": obj["version"],
        "object_digest": obj["object_digest"],
        "conflict_id": conflict["id"] if conflict is not None else None,
        "conflict_path": conflict_path,
        "conflict_digest": conflict["conflict_digest"] if conflict is not None else None,
        "choice": choice, "result_version": result_version,
        "object": obj, "conflict": conflict, "human": "", "operation_digest": "",
    }
    out["operation_digest"] = digest({k: v for k, v in out.items() if k not in ("operation_digest", "human")})
    return out


def _seal_operation(out: dict) -> dict:
    out["operation_digest"] = digest({k: v for k, v in out.items() if k not in ("operation_digest", "human")})
    if not out["human"]:
        out["human"] = render_operation(out)
    return out


def render_operation(out: dict) -> str:
    action = out["action"]
    lines = [
        "window-object " + action + " · object=" + out["object_id"] + " v" + str(out["object_version"])
        + " · object_digest=" + out["object_digest"] + " · changed=" + str(out["changed"]).lower()
        + " · written=" + str(out["written"]).lower(),
    ]
    if out["conflict"] is not None:
        if action == "conflict":
            lines.append(render_conflict(out["conflict"], out["object_digest"]))
        else:
            lines.append(render_conflict(out["conflict"], out["object_digest"]))
    if action == "resolved":
        res = out["conflict"]["resolution"]
        lines.append("已按 choice=" + str(res["choice"]) + " 解决：" + out["conflict_id"] + " · by=" + res["by"]
                     + " · at=" + res["at"] + " · reason=" + res["reason"] + " · result_version=v"
                     + str(res["result_version"]) + " · 对象当前 v" + str(out["object_version"])
                     + " · 全部旧版本仍可 get --version N 查询" + " · object_digest=" + out["object_digest"])
        lines.append("conflict_digest=" + out["conflict_digest"])
    lines.append("operation_digest=" + out["operation_digest"])
    return NL.join(lines)


def init(root: Path | str | None, name: Any, content_path: Any, *, at: Any = None) -> dict:
    rt = _root(root)
    at_ = _norm_at(at)
    name_ = _norm_name(name)
    content = _read_content_file(content_path, "--content")
    cd = digest(content)
    oid = _object_id(name_, at_, cd)
    entry = _make_entry(1, "init", 0, at_, content, None, "init", None)
    obj: dict[str, Any] = {
        "schema": OBJ_SCHEMA, "id": oid, "name": name_, "content": content, "version": 1,
        "created_at": at_, "updated_at": at_, "history": [entry], "object_digest": "",
    }
    obj["object_digest"] = _object_digest(obj)
    path = _object_path(rt, oid)
    rel = _display_path(path, rt)
    if path.exists():
        if not path.is_file():
            _err("NF-WOB-005", "同 id 对象落点不是普通文件，拒绝覆盖：" + rel, path=rel)
        try:
            existing = path.read_bytes()
        except OSError as exc:
            _err("NF-WOB-002", "既有对象记录不可读：" + rel + "：" + str(exc), path=rel)
        if existing != canonical_bytes(obj) + bytes([10]):
            _err("NF-WOB-005", "同 id 对象已存在且内容不同或已损坏，拒绝覆盖：" + oid + "（对象不可变，不覆盖；换 --at/--name/--content 或从备份恢复）", path=rel)
        action, changed, written = "already", False, False
    else:
        _atomic_write(path, canonical_bytes(obj) + bytes([10]))
        action, changed, written = "init", True, True
    out = _build_operation(action=action, changed=changed, written=written, object_path=rel, obj=obj,
                           conflict=None, conflict_path=None)
    out["human"] = ("window-object " + action + " · object=" + oid + "「" + name_ + "」 v1 · object_digest="
                    + obj["object_digest"] + " · path=" + rel + " · changed=" + str(changed).lower()
                    + " · written=" + str(written).lower())
    out = _seal_operation(out)
    return out


# --------------------------------------------------------------------------- open
def open_(root: Path | str | None, window: Any, object_ref: Any, *, at: Any = None, expect_digest: Any = None) -> dict:
    rt = _root(root)
    at_ = _norm_at(at)
    win = _norm_window(window)
    expect = _norm_hex(expect_digest)
    _rt, opath, obj, oitem = _require_object(rt, object_ref)
    _expect_object(expect, obj, oitem)
    session = _load_session_for_write(rt, win)
    last = obj["history"][-1]
    existing = session.get("opens", {}).get(obj["id"]) if session else None
    if (existing is not None and existing["base_version"] == obj["version"]
            and existing["content_digest"] == last["content_digest"]
            and existing["object_digest"] == obj["object_digest"]):
        action, changed, written = "already", False, False
        opened_at = existing["opened_at"]
    else:
        opened_at = at_
        if session is None:
            session = {"schema": SESSION_SCHEMA, "window": win, "opens": {}, "updated_at": at_, "session_digest": ""}
        session["opens"][obj["id"]] = {
            "object_id": obj["id"], "base_version": obj["version"], "content_digest": last["content_digest"],
            "object_digest": obj["object_digest"], "opened_at": opened_at,
        }
        session["updated_at"] = at_
        session = {k: v for k, v in session.items() if k != "session_digest"}
        session["session_digest"] = _session_digest(session)
        _write_session(rt, session)
        action, changed, written = "opened", True, True
    spath = _session_path(rt, win)
    out: dict[str, Any] = {
        "schema": OPEN_SCHEMA, "action": action, "changed": changed, "written": written, "window": win,
        "object_id": obj["id"], "object_path": _display_path(opath, rt), "session_path": _display_path(spath, rt),
        "base_version": session["opens"][obj["id"]]["base_version"],
        "content_digest": session["opens"][obj["id"]]["content_digest"],
        "object_digest": session["opens"][obj["id"]]["object_digest"],
        "opened_at": session["opens"][obj["id"]]["opened_at"], "session": session,
        "human": "", "open_digest": "",
    }
    out["open_digest"] = digest({k: v for k, v in out.items() if k not in ("open_digest", "human")})
    out["human"] = ("window-object " + action + " · window=" + win + " · object=" + obj["id"] + "「" + obj["name"]
                    + "」 base_version=v" + str(out["base_version"]) + " · content_digest=" + out["content_digest"]
                    + " · object_digest=" + out["object_digest"] + " · opened_at=" + out["opened_at"]
                    + " · changed=" + str(changed).lower() + " · written=" + str(written).lower()
                    + " · open_digest=" + out["open_digest"])
    return out


# --------------------------------------------------------------------------- commit / conflict
def _find_open_conflict(rt: Path, obj_id: str, base: int, current: int, window: str, proposed_digest: str) -> tuple[Path, dict] | None:
    d = rt / CONFLICTS_REL
    if not d.is_dir():
        return None
    for p in sorted(d.glob("*.json")):
        if not p.is_file():
            continue
        try:
            doc = loads_strict(p.read_bytes())
        except Exception:
            continue
        if not isinstance(doc, dict):
            continue
        if (doc.get("object_id") == obj_id and doc.get("status") == "open" and doc.get("resolution") is None
                and doc.get("base_version") == base and doc.get("current_version") == current
                and doc.get("window") == window and doc.get("proposed_digest") == proposed_digest):
            item, _ = _inspect_conflict(p, rt)
            if item["valid"] and item["state"] == "current":
                return p, doc
    return None


def _next_conflict_seq(rt: Path, obj_id: str) -> int:
    d = rt / CONFLICTS_REL
    seen: list[int] = []
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            try:
                doc = loads_strict(p.read_bytes())
            except Exception:
                continue
            if not isinstance(doc, dict) or doc.get("object_id") != obj_id:
                continue
            seq = doc.get("seq")
            if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 1:
                seen.append(seq)
    return (max(seen) + 1) if seen else 1


def commit(root: Path | str | None, window: Any, object_ref: Any, proposed_path: Any, *, at: Any = None,
           base_version: Any = None, expect_digest: Any = None) -> dict:
    rt = _root(root)
    at_ = _norm_at(at)
    win = _norm_window(window)
    expect = _norm_hex(expect_digest)
    proposed = _read_content_file(proposed_path, "--proposed")
    _rt, opath, obj, oitem = _require_object(rt, object_ref)
    _expect_object(expect, obj, oitem)
    session = _load_session_for_write(rt, win)
    sentry = session.get("opens", {}).get(obj["id"]) if session else None
    explicit = _as_int(base_version, "--base-version", allow_none=True) if base_version is not None else None
    if explicit is not None:
        if explicit < 1:
            _err("NF-WOB-001", "--base-version 必须是 >=1 的整数：" + repr(base_version))
        if sentry is not None and sentry["base_version"] != explicit:
            _err("NF-WOB-005", "窗口 " + win + " 当前会话 base_version=v" + str(sentry["base_version"])
                 + " 与 --base-version=v" + str(explicit) + " 不一致；请 reopen 刷新会话或不传 --base-version")
        base = explicit
    elif sentry is not None:
        base = sentry["base_version"]
    else:
        _err("NF-WOB-005", "窗口 " + win + " 尚未 open 对象 " + obj["id"] + "（无会话 base）；请先 nf window-object open --window "
             + win + " --object " + obj["id"] + "（或显式 --base-version）")
    current = obj["version"]
    if base > current:
        _err("NF-WOB-005", "base_version=v" + str(base) + " 超过对象当前 v" + str(current) + "，不是本对象历史版本")
    base_entry = obj["history"][base - 1]
    if base == current:
        if proposed == obj["content"]:
            _err("NF-WOB-005", "提议内容与当前 v" + str(current) + " 完全相同，无变化不提交（零写）")
        new_version = current + 1
        entry = _make_entry(new_version, win, current, at_, proposed, obj["history"][-1]["change_digest"], "commit", None)
        new_obj = copy.deepcopy(obj)
        new_obj["content"] = proposed
        new_obj["version"] = new_version
        new_obj["history"].append(entry)
        new_obj["updated_at"] = at_
        new_obj["object_digest"] = _object_digest(new_obj)
        new_bytes = canonical_bytes(new_obj) + bytes([10])
        write_session = False
        new_session = None
        if session is not None and sentry is not None:
            write_session = True
            new_session = copy.deepcopy(session)
            new_session["opens"][obj["id"]] = {
                "object_id": obj["id"], "base_version": new_version,
                "content_digest": entry["content_digest"], "object_digest": new_obj["object_digest"],
                "opened_at": sentry["opened_at"],
            }
            new_session["updated_at"] = at_
            new_session["session_digest"] = _session_digest(new_session)
        _atomic_write(opath, new_bytes)
        if write_session and new_session is not None:
            try:
                _write_session(rt, new_session)
            except Exception:
                _atomic_write(opath, canonical_bytes(obj) + bytes([10]))
                raise
        out = _build_operation(action="commit", changed=True, written=True, object_path=_display_path(opath, rt),
                               obj=new_obj, conflict=None, conflict_path=None)
        out["human"] = ("window-object commit · window=" + win + " · object=" + new_obj["id"] + "「" + new_obj["name"]
                        + "」 v" + str(current) + " → v" + str(new_version) + " · base_version=v" + str(base)
                        + " · content_digest=" + entry["content_digest"] + " · object_digest=" + new_obj["object_digest"]
                        + " · changed=true · written=true")
        return _seal_operation(out)
    # stale base: never write the object; create or reuse an open conflict holding all three contents.
    found = _find_open_conflict(rt, obj["id"], base, current, win, digest(proposed))
    if found is not None:
        cpath, conflict = found
        action_changed, action_written = False, False
    else:
        seq = _next_conflict_seq(rt, obj["id"])
        conflict: dict[str, Any] = {
            "schema": CONFLICT_SCHEMA, "id": _conflict_id(obj["id"], seq, base, current, win, digest(proposed)),
            "object_id": obj["id"], "object_name": obj["name"], "seq": seq, "window": win,
            "base_version": base, "current_version": current,
            "base_content": base_entry["content"], "current_content": obj["content"], "proposed_content": proposed,
            "base_digest": base_entry["content_digest"], "current_digest": obj["history"][-1]["content_digest"],
            "proposed_digest": digest(proposed),
            "current_window": obj["history"][-1]["window"], "current_at": obj["history"][-1]["at"],
            "locations": build_locations(base_entry["content"], obj["content"], proposed),
            "status": "open", "resolution": None, "created_at": at_, "conflict_digest": "",
        }
        conflict["conflict_digest"] = _conflict_digest(conflict)
        cpath = _conflict_path(rt, conflict["id"])
        if cpath.exists():
            try:
                existing = loads_strict(cpath.read_bytes()) if cpath.is_file() else None
            except Exception:
                existing = None
            if existing != conflict:
                _err("NF-WOB-005", "同 id 冲突文件已存在且内容不同或已损坏，拒绝覆盖：" + _display_path(cpath, rt), path=_display_path(cpath, rt))
            action_changed, action_written = False, False
        else:
            _atomic_write(cpath, canonical_bytes(conflict) + bytes([10]))
            action_changed, action_written = True, True
    cpath_rel = _display_path(cpath, rt)
    out = _build_operation(action="conflict", changed=action_changed, written=action_written,
                           object_path=_display_path(opath, rt), obj=obj, conflict=conflict, conflict_path=cpath_rel)
    prompt = render_conflict(conflict, obj["object_digest"])
    out["human"] = prompt
    out = _seal_operation(out)
    # _seal_operation overwrote human with render_operation if non-empty? It keeps non-empty human; ensure it is the prompt.
    out["human"] = prompt
    out["operation_digest"] = digest({k: v for k, v in out.items() if k not in ("operation_digest", "human")})
    _err("NF-WOB-006", prompt, path=cpath_rel, result=out)
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- get / list / conflicts / show
def get(root: Path | str | None, object_ref: Any, *, version: Any = None, expect_digest: Any = None) -> dict:
    rt = _root(root)
    expect = _norm_hex(expect_digest)
    _rt, opath, obj, oitem = _require_object(rt, object_ref)
    _expect_object(expect, obj, oitem)
    ver = _as_int(version, "--version", allow_none=True) if version is not None else obj["version"]
    if ver is None or ver < 1 or ver > obj["version"]:
        _err("NF-WOB-001", "--version 必须在 1.." + str(obj["version"]) + " 之间：" + repr(version))
    entry = obj["history"][ver - 1]
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "id": obj["id"], "name": obj["name"], "object_path": _display_path(opath, rt),
        "state": "current", "verified": True, "current_version": obj["version"],
        "current_digest": obj["object_digest"], "selected_version": ver, "is_current": ver == obj["version"],
        "content": entry["content"], "content_digest": entry["content_digest"], "view_record": entry,
        "object": obj, "human": "", "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k not in ("show_digest", "human")})
    out["human"] = render_object_view(obj, entry, ver == obj["version"]) + NL + "show_digest=" + out["show_digest"]
    return out


def list_objects(root: Path | str | None = None) -> dict:
    rt = _root(root)
    entries: list[dict] = []
    d = rt / "window-objects" / "objects"
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_object(p, rt)
            entries.append({
                "id": item["id"], "name": doc.get("name") if isinstance(doc, dict) and isinstance(doc.get("name"), str) else None,
                "path": item["path"], "state": item["state"], "valid": item["valid"],
                "version": doc.get("version") if isinstance(doc, dict) and isinstance(doc.get("version"), int) else None,
                "object_digest": item["digest"],
                "updated_at": doc.get("updated_at") if isinstance(doc, dict) and isinstance(doc.get("updated_at"), str) else None,
                "issue_codes": [i["code"] for i in item["issues"]], "issues": item["issues"],
            })
    counts = {"objects": len(entries), "current": sum(1 for e in entries if e["state"] == "current"),
              "invalid": sum(1 for e in entries if e["state"] == "invalid")}
    out: dict[str, Any] = {"schema": LIST_SCHEMA, "root": rt.as_posix(), "count": len(entries),
                           "counts": counts, "objects": entries, "list_digest": ""}
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


def render_list(doc: dict) -> str:
    c = doc["counts"]
    lines = ["窗口对象 " + str(c["objects"]) + " 个 · current=" + str(c["current"]) + " invalid=" + str(c["invalid"])
             + " · list_digest=" + doc["list_digest"]]
    for e in doc["objects"]:
        lines.append("- " + str(e["id"]) + "「" + str(e["name"]) + "」v" + str(e["version"]) + " · state=" + e["state"]
                     + " · object_digest=" + str(e["object_digest"]) + " · " + e["path"])
        for i in e["issues"]:
            lines.append("    - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    return NL.join(lines)


def conflicts(root: Path | str | None = None, object_ref: Any = None, *, status: Any = None, expect_digest: Any = None) -> dict:
    rt = _root(root)
    expect = _norm_hex(expect_digest)
    status_ = "all" if status is None else status
    if status_ not in ("all", "open", "resolved"):
        _err("NF-WOB-001", "--status 只能是 all|open|resolved：" + repr(status))
    target_id: str | None = None
    if object_ref is not None:
        _rt, _opath, obj, oitem = _require_object(rt, object_ref)
        _expect_object(expect, obj, oitem)
        target_id = obj["id"]
    elif expect is not None:
        _err("NF-WOB-001", "conflicts 的 --expect-digest 只能与指定对象同用")
    cache: dict = {}
    d = rt / CONFLICTS_REL
    entries: list[dict] = []
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_conflict(p, rt, cache)
            oid = doc.get("object_id") if isinstance(doc, dict) and isinstance(doc.get("object_id"), str) else None
            if target_id is not None and oid != target_id:
                continue
            cstatus = doc.get("status") if isinstance(doc, dict) and doc.get("status") in ("open", "resolved") else None
            if status_ != "all" and cstatus != status_:
                continue
            if not item["valid"]:
                state = "invalid"
            elif cstatus == "open":
                state = "open" if item["state"] == "current" else "stale"
            else:
                state = "resolved" if item["state"] == "current" else "stale"
            prompt = None
            if isinstance(doc, dict) and state == "open":
                found = _load_object_cached(rt, oid, cache) if oid else None
                odig = found[2].get("object_digest") if found and isinstance(found[2], dict) else None
                prompt = render_conflict(doc, odig)
            entries.append({
                "id": item["id"], "conflict_path": item["path"], "object_id": oid,
                "object_name": doc.get("object_name") if isinstance(doc, dict) and isinstance(doc.get("object_name"), str) else None,
                "window": doc.get("window") if isinstance(doc, dict) and isinstance(doc.get("window"), str) else None,
                "base_version": doc.get("base_version") if isinstance(doc, dict) and isinstance(doc.get("base_version"), int) else None,
                "current_version": doc.get("current_version") if isinstance(doc, dict) and isinstance(doc.get("current_version"), int) else None,
                "conflict_status": cstatus, "state": state,
                "created_at": doc.get("created_at") if isinstance(doc, dict) and isinstance(doc.get("created_at"), str) else None,
                "conflict_digest": item["digest"], "issues": item["issues"],
                "conflict": doc if isinstance(doc, dict) else None, "prompt": prompt,
            })
    counts = {
        "total": len(entries), "open": sum(1 for e in entries if e["state"] == "open"),
        "resolved": sum(1 for e in entries if e["state"] == "resolved"),
        "stale": sum(1 for e in entries if e["state"] == "stale"),
        "invalid": sum(1 for e in entries if e["state"] == "invalid"),
    }
    out: dict[str, Any] = {
        "schema": CONFLICTS_SCHEMA, "root": rt.as_posix(), "object_id": target_id, "status_filter": status_,
        "count": len(entries), "counts": counts, "conflicts": entries, "human": "", "conflicts_digest": "",
    }
    out["conflicts_digest"] = digest({k: v for k, v in out.items() if k not in ("conflicts_digest", "human")})
    lines = ["窗口冲突 " + str(counts["total"]) + " 条 · open=" + str(counts["open"]) + " resolved=" + str(counts["resolved"])
             + " stale=" + str(counts["stale"]) + " invalid=" + str(counts["invalid"]) + " · status_filter=" + status_]
    for e in entries:
        lines.append("- " + str(e["id"]) + " · object=" + str(e["object_id"]) + "「" + str(e["object_name"]) + "」v"
                     + str(e["base_version"]) + "→v" + str(e["current_version"]) + " · window=" + str(e["window"])
                     + " · state=" + e["state"] + " · " + str(e["conflict_digest"]))
        if e["prompt"]:
            lines.append(e["prompt"])
        if e["issues"]:
            for i in e["issues"]:
                lines.append("    - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    lines.append("conflicts_digest=" + out["conflicts_digest"])
    out["human"] = NL.join(lines)
    return out


def show_conflict(root: Path | str | None, conflict_ref: Any, *, expect_digest: Any = None) -> dict:
    rt = _root(root)
    expect = _norm_hex(expect_digest)
    _rt, cpath, conflict, citem = _require_conflict(rt, conflict_ref)
    if expect is not None and conflict.get("conflict_digest") != expect:
        _err("NF-WOB-004", "--expect-digest " + expect[:12] + "… 与当前 conflict_digest " + str(conflict.get("conflict_digest"))[:12] + "… 不符（stale，零写）", result=citem)
    found = _load_object_cached(rt, conflict["object_id"], None)
    oversion = found[2].get("version") if found and isinstance(found[2], dict) else None
    out: dict[str, Any] = {
        "schema": CONFLICT_SHOW_SCHEMA, "id": conflict["id"], "conflict_path": _display_path(cpath, rt),
        "state": "current", "verified": True, "conflict": conflict, "object_version": oversion,
        "conflict_status": conflict["status"], "human": "", "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k not in ("show_digest", "human")})
    odig = found[2].get("object_digest") if found and isinstance(found[2], dict) else None
    out["human"] = render_conflict(conflict, odig, extra=["对象当前 v" + str(oversion) + " · 冲突文件 " + out["conflict_path"]]) + NL + "show_digest=" + out["show_digest"]
    return out


# --------------------------------------------------------------------------- resolve
def resolve(root: Path | str | None, conflict_ref: Any, choice: Any, *, by: Any = None, reason: Any = None,
            at: Any = None, expect_digest: Any = None) -> dict:
    rt = _root(root)
    if choice not in ("current", "proposed"):
        _err("NF-WOB-001", "--choice 只能是 current 或 proposed（保留当前版本 / 采纳提议写新版本）：" + repr(choice))
    by_ = _norm_human_by(by)
    reason_ = _norm_reason(reason)
    at_ = _norm_at(at)
    expect = _norm_hex(expect_digest)
    _rt, cpath, conflict, citem = _require_conflict(rt, conflict_ref)
    if expect is not None and conflict.get("conflict_digest") != expect:
        _err("NF-WOB-004", "--expect-digest " + expect[:12] + "… 与当前 conflict_digest " + str(conflict.get("conflict_digest"))[:12] + "… 不符（stale，零写）", result=citem)
    if conflict["status"] != "open":
        _err("NF-WOB-005", "冲突 " + conflict["id"] + " 已解决（status=resolved, choice=" + str((conflict.get("resolution") or {}).get("choice"))
             + "），不能重复 resolve（零写）；需要继续改请 reopen 后提交新提议", result=citem)
    _rt2, opath, obj, oitem = _require_object(rt, conflict["object_id"])
    if obj["version"] != conflict["current_version"] or obj["content"] != conflict["current_content"]:
        _err("NF-WOB-004", "对象 " + obj["id"] + " 已前进到 v" + str(obj["version"]) + "，该开放冲突针对 current v"
             + str(conflict["current_version"]) + " 已 stale，不能 resolve（零写，不覆盖更新版本）", result=citem)
    old_object_bytes = opath.read_bytes()
    old_conflict_bytes = cpath.read_bytes()
    if choice == "current":
        result_version = conflict["current_version"]
        result_digest = conflict["current_digest"]
        resolution: dict[str, Any] = {
            "choice": "current", "by": by_, "at": at_, "reason": reason_,
            "result_version": result_version, "result_digest": result_digest,
        }
        new_obj = obj
        new_conflict = copy.deepcopy(conflict)
        new_conflict["status"] = "resolved"
        new_conflict["resolution"] = resolution
        new_conflict["conflict_digest"] = _conflict_digest(new_conflict)
        _atomic_write(cpath, canonical_bytes(new_conflict) + bytes([10]))
    else:
        result_version = conflict["current_version"] + 1
        if result_version != obj["version"] + 1:
            _err("NF-WOB-004", "对象当前 v" + str(obj["version"]) + " 与冲突 current_version=v" + str(conflict["current_version"]) + " 不一致（stale，零写）")
        prev_entry = obj["history"][-1]
        entry = _make_entry(result_version, conflict["window"], obj["version"], at_, conflict["proposed_content"],
                            prev_entry["change_digest"], "resolve", conflict["id"])
        new_obj = copy.deepcopy(obj)
        new_obj["content"] = conflict["proposed_content"]
        new_obj["version"] = result_version
        new_obj["history"].append(entry)
        new_obj["updated_at"] = at_
        new_obj["object_digest"] = _object_digest(new_obj)
        resolution = {
            "choice": "proposed", "by": by_, "at": at_, "reason": reason_,
            "result_version": result_version, "result_digest": conflict["proposed_digest"],
        }
        new_conflict = copy.deepcopy(conflict)
        new_conflict["status"] = "resolved"
        new_conflict["resolution"] = resolution
        new_conflict["conflict_digest"] = _conflict_digest(new_conflict)
        _atomic_write(opath, canonical_bytes(new_obj) + bytes([10]))
        try:
            _atomic_write(cpath, canonical_bytes(new_conflict) + bytes([10]))
        except Exception:
            _atomic_write(opath, old_object_bytes)
            try:
                _atomic_write(cpath, old_conflict_bytes)
            except Exception:
                pass
            raise
    out = _build_operation(action="resolved", changed=True, written=True, object_path=_display_path(opath, rt),
                           obj=new_obj, conflict=new_conflict, conflict_path=_display_path(cpath, rt),
                           choice=choice, result_version=resolution["result_version"])
    out = _seal_operation(out)
    return out


# --------------------------------------------------------------------------- verify
def _inspect_target(rt: Path, ref: Any, cache: dict) -> tuple[dict, Any, str]:
    """Return (item, doc, digest_field) for a verify target ref."""
    r = ref.strip()
    if OBJ_RE.fullmatch(r):
        kind, path = "object", _object_path(rt, r)
    elif CONFLICT_RE.fullmatch(r):
        kind, path = "conflict", _conflict_path(rt, r)
    elif _has_sep(r) or r.endswith(".json"):
        p = Path(r).expanduser()
        cand = (p if p.is_absolute() else (rt / p)).resolve()
        try:
            cand.relative_to(rt.resolve())
        except ValueError:
            _err("NF-WOB-001", "verify 目标路径必须位于 --root 内：" + repr(ref))
        rel = cand.relative_to(rt.resolve()).as_posix()
        if rel.startswith("window-objects/objects/") and rel.endswith(".json"):
            kind = "object"
        elif rel.startswith(CONFLICTS_REL + "/") and rel.endswith(".json"):
            kind = "conflict"
        elif rel.startswith(SESSIONS_REL + "/") and rel.endswith(".json"):
            kind = "session"
        else:
            _err("NF-WOB-001", "无法从路径判断目标类型（须位于 window-objects/objects/、window-conflicts/ 或 window-sessions/ 下）：" + repr(ref))
        path = cand
    else:
        _err("NF-WOB-001", "verify 目标须为 wob_/wcf_ id 或 --root 内记录路径（window-sessions/<window>.json 可验会话）：" + repr(ref))
    if not path.is_file():
        _err("NF-WOB-002", "找不到 verify 目标：" + repr(ref), path=_display_path(path, rt))
    if kind == "object":
        item, doc = _inspect_object(path, rt)
        return item, doc, "object_digest"
    if kind == "conflict":
        item, doc = _inspect_conflict(path, rt, cache)
        return item, doc, "conflict_digest"
    item, doc = _inspect_session(path, rt, cache)
    return item, doc, "session_digest"


def verify(root: Path | str | None, ref: Any = None, *, expect_digest: Any = None) -> dict:
    rt = _root(root)
    if expect_digest is not None:
        expect = _norm_hex(expect_digest)
        if ref is None:
            _err("NF-WOB-001", "--expect-digest 只能与指定 verify 目标同用")
    else:
        expect = None
    cache: dict = {}
    items: list[dict] = []
    if ref is not None:
        item, doc, df = _inspect_target(rt, ref, cache)
        if expect is not None and isinstance(doc, dict) and doc.get(df) != expect:
            item["issues"].append(_issue("expected_digest_mismatch", "stale",
                                         "--expect-digest " + expect[:12] + "… 与当前 " + df + " " + str(doc.get(df))[:12] + "… 不符",
                                         "/" + df))
            if any(i["kind"] == "integrity" for i in item["issues"]):
                item["state"] = "invalid"
            else:
                item["state"] = "stale"
                item["valid"] = True
        items = [item]
        scope, target = "one", item["path"]
    else:
        scope, target = "all", None
        od = rt / "window-objects" / "objects"
        if od.is_dir():
            for p in sorted(od.glob("*.json")):
                if p.is_file():
                    item, _doc = _inspect_object(p, rt)
                    items.append(item)
        cd = rt / CONFLICTS_REL
        if cd.is_dir():
            for p in sorted(cd.glob("*.json")):
                if p.is_file():
                    item, _doc = _inspect_conflict(p, rt, cache)
                    items.append(item)
        sd = rt / SESSIONS_REL
        if sd.is_dir():
            for p in sorted(sd.glob("*.json")):
                if p.is_file():
                    item, _doc = _inspect_session(p, rt, cache)
                    items.append(item)
    counts = {
        "items": len(items),
        "current": sum(1 for i in items if i["state"] == "current"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "current")
    out: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": scope, "target": target, "state": state,
        "verified": state == "current", "counts": counts, "items": items, "verify_digest": "",
    }
    out["verify_digest"] = digest({k: v for k, v in out.items() if k != "verify_digest"})
    return out


def render_verify(doc: dict) -> str:
    c = doc["counts"]
    lines = ["window-object verify · " + doc["scope"] + " · " + doc["state"] + " · verified=" + str(doc["verified"]).lower()
             + " · items=" + str(c["items"]) + " current=" + str(c["current"]) + " stale=" + str(c["stale"])
             + " invalid=" + str(c["invalid"]) + " · verify_digest=" + doc["verify_digest"]]
    for it in doc["items"]:
        lines.append("- " + str(it["kind"]) + " " + str(it["id"]) + " · " + str(it["path"]) + " · state=" + it["state"]
                     + " · valid=" + str(it["valid"]).lower() + " · digest=" + str(it["digest"]))
        for i in it["issues"]:
            lines.append("    - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    return NL.join(lines)
