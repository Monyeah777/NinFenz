"""V7-84 数据源适配器（nf-data-source/1，纯 Python）。

把数据槽位接本地 CSV / JSON / SQLite 源：声明 schema（字段名/类型/必填/主键）与刷新方式
（manual | on_open | ttl_seconds），refresh 离线解析并按 schema 校验/类型转换，写
data-source-cache/<id>.json（state/rows/rows_digest/refreshed_at/expires_at/issues/reason/
cache_digest）；read 只在缓存 current 时返回 typed rows（TTL 过期 / 源文件变化 / 配置变化
一律 stale 要求 refresh，不静默旧数据）；源缺失/坏 CSV/坏 JSON/DB 缺表/查询错误 => state
disconnected + 清晰 reason，不崩不返回假数据，修复后 refresh 可回到 connected。
配置只允许 credential_ref=env:VAR 引用名，inline password/token/api_key/secret/dsn 明文键
在 add 时拒绝，环境变量值绝不写入配置/缓存/状态/错误/输出。
标准库 + canonical/errors；未接 Rust op / MCP / Studio / TUI。

约定：配置以 schema_version="nf-data-source/1" 标识版本，schema={fields,primary?} 是表 schema
（方案草图的 schema 键同时被版本与表 schema 使用，JSON 不能重名；其余产物沿用 schema=版本）。
"""
from __future__ import annotations

import csv
import datetime
import io
import json
import math
import os
import re
import sqlite3
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, loads_strict, sha256_hex
from .errors import AppError

NL = chr(10)
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])

CONFIG_SCHEMA = "nf-data-source/1"
CACHE_SCHEMA = "nf-data-source-cache/1"
ADD_SCHEMA = "nf-data-source-add/1"
LIST_SCHEMA = "nf-data-source-list/1"
SHOW_SCHEMA = "nf-data-source-show/1"
REFRESH_SCHEMA = "nf-data-source-refresh/1"
READ_SCHEMA = "nf-data-source-read/1"
STATUS_SCHEMA = "nf-data-source-status/1"
VERIFY_SCHEMA = "nf-data-source-verify/1"
REMOVE_SCHEMA = "nf-data-source-remove/1"
VERIFY_STATE_SCHEMA = "nf-data-source-verify-state/1"

SOURCES_DIR = "data-sources"
CACHE_DIR = "data-source-cache"
KINDS = ("csv", "json", "sqlite", "http-json", "http-csv")
HTTP_KINDS = ("http-json", "http-csv")
HTTP_TIMEOUT_DEFAULT = 5.0
HTTP_MAX_REDIRECTS = 3
TYPES = ("string", "integer", "number", "boolean")
POLICIES = ("manual", "on_open", "ttl")
STATES = ("connected", "invalid_schema", "disconnected", "stale", "not_refreshed")
PERSISTED_STATES = ("connected", "invalid_schema", "disconnected")
ISSUE_CODES = ("required_missing", "type_mismatch", "invalid_integer", "invalid_number",
               "invalid_boolean", "unexpected_field")

MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_ROWS = 2000
MAX_FIELDS = 64
MAX_ISSUES = 200

ID_RE = re.compile(r"^ds_[a-z0-9][a-z0-9_-]{2,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SLOT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]+$")
FIELD_RE = re.compile(r"^[^,\x00-\x1f\x7f]{1,64}$")
TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CRED_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]{0,63}$")
LOCATOR_RE = re.compile(r"^(?!.*(?:^|/)\.\.?(?:/|$))[^\\/:\x00-\x1f]+(?:/[^\\/:\x00-\x1f]+)*$")
BARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MACHINE_RE = re.compile(r"(^|[^a-z0-9])(ai|bot|assistant|auto|system|model|llm|machine|agent|robot|gpt|claude|deepseek)([^a-z0-9]|$)")
INT_RE = re.compile(r"^[+-]?[0-9]+$")
NUM_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
QUERY_FORBIDDEN = ("insert", "update", "delete", "drop", "alter", "create", "replace", "attach",
                   "detach", "pragma", "vacuum", "reindex", "analyze", "trigger", "begin", "commit",
                   "rollback", "savepoint", "release", "load_extension")
SECRET_WORDS = ("password", "passwd", "pwd", "token", "apikey", "secret", "dsn", "connectionstring")

CONFIG_KEYS = {"schema_version", "id", "name", "slot_id", "kind", "locator", "query", "table",
               "schema", "refresh", "credential_ref", "created_at", "created_by", "config_digest",
               "timeout_seconds", "max_bytes"}
CONFIG_REQUIRED = {"schema_version", "id", "name", "slot_id", "kind", "locator", "schema",
                   "refresh", "created_at", "created_by", "config_digest"}
CACHE_KEYS = {"schema", "source_id", "source_digest", "kind", "locator", "policy", "ttl_seconds",
              "state", "connected", "reason", "issues", "issue_count", "rows_seen", "row_count",
              "rows", "rows_digest", "refreshed_at", "expires_at", "source_sha256", "source_bytes",
              "credential_ref", "cache_digest"}
ISSUE_KEYS = {"row", "field", "code", "message"}


# ---------------------------------------------------------------- 基础
def _fail(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def _cfg_bad(message: str, path: str | None = None):
    _fail("NF-DSA-001", message, path=path)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_at(v: str) -> datetime.datetime:
    return datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def _fmt_at(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _fail("NF-DSA-001", "--at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (at,), path="$.at")
    return at


def _add_seconds(at: str, seconds: int) -> str:
    return _fmt_at(_parse_at(at) + datetime.timedelta(seconds=seconds))


def _norm_by(by: Any) -> str:
    if by is None:
        return "human:local"
    if not isinstance(by, str):
        _fail("NF-DSA-001", "--by 必须为具名人类（human:<name> 或 <name>）", path="$.by")
    v = by.strip()
    name = v[6:] if v.startswith("human:") else v
    if not BARE_RE.fullmatch(name):
        _fail("NF-DSA-001", "--by 非具名人类: %r（须 human:<name> 或 <name>，仅字母数字 . _ -）" % (by,), path="$.by")
    if MACHINE_RE.search(name.lower()):
        _fail("NF-DSA-001", "--by 拒绝机器/占位身份: %r；须具名人类" % (by,), path="$.by")
    return "human:" + name


def _norm_root(root: str | Path | None) -> Path:
    return Path(root if root is not None else ".").expanduser().resolve()


# ---------------------------------------------------------------- JSON / 摘要（number 允许有限浮点）
def _json_bytes(value: Any) -> bytes:
    """canonical 风格（sort_keys/compact/ensure_ascii=False），但允许有限浮点以承载 number 类型。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return sha256_hex(_json_bytes(value))


class _BadJson(ValueError):
    pass


def _check_finite(value: Any) -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _BadJson("禁止 NaN/Infinity")
    elif isinstance(value, dict):
        for v in value.values():
            _check_finite(v)
    elif isinstance(value, list):
        for v in value:
            _check_finite(v)


def _loads_data(raw: bytes) -> Any:
    """源数据/cache 用：允许有限浮点；禁 BOM/NaN/Infinity/重复键/非 UTF-8。"""
    if raw.startswith(BOM):
        raise _BadJson("禁止 UTF-8 BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _BadJson("非 UTF-8 输入: %s" % (exc,)) from exc

    def _pairs(pairs: list) -> dict:
        seen: set = set()
        for key, _ in pairs:
            if key in seen:
                raise _BadJson("重复键: %s" % key)
            seen.add(key)
        return dict(pairs)

    def _const(token: str) -> Any:
        raise _BadJson("禁止 NaN/Infinity: %s" % token)

    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_const)
    except _BadJson:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise _BadJson("JSON 语法错误: %s" % (exc,)) from exc
    _check_finite(value)
    return value


def _finalize(result: dict) -> dict:
    body = {k: v for k, v in result.items() if k != "result_digest"}
    body["result_digest"] = _digest(body)
    return body


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nf-data-source-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(str(tmp_path), str(path))
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _config_path(root: Path, source_id: str) -> Path:
    return root / SOURCES_DIR / (source_id + ".json")


def _cache_path(root: Path, source_id: str) -> Path:
    return root / CACHE_DIR / (source_id + ".json")


# ---------------------------------------------------------------- 秘密引用
def _secret_values(cfg: dict) -> list:
    """只读 env:VAR 的当前值到内存用于脱敏；绝不落盘/输出。"""
    ref = cfg.get("credential_ref")
    if isinstance(ref, str) and ref.startswith("env:"):
        val = os.environ.get(ref[4:])
        if val:
            return [val]
    return []


def _net_http():
    """延迟加载 opt-in HTTP 传输模块；本地 csv/json/sqlite 路径不触及它。"""
    return __import__((__package__ or "nf_app") + ".net_http", fromlist=["fetch"])


_HTTP_ERROR_CODES = {
    "timeout": "http_timeout",
    "response_too_large": "http_too_large",
    "truncated": "http_truncated",
    "unsafe_redirect": "http_unsafe_redirect",
    "too_many_redirects": "http_redirect_limit",
    "redirect_no_location": "http_redirect_invalid",
    "redirect_post_forbidden": "http_redirect_invalid",
    "invalid_url": "http_invalid_url",
    "unsupported_scheme": "http_invalid_url",
    "userinfo_forbidden": "http_invalid_url",
    "fragment_forbidden": "http_invalid_url",
    "query_forbidden": "http_invalid_url",
}


def _http_error_code(reason: Any) -> str:
    return _HTTP_ERROR_CODES.get(str(reason), "http_" + str(reason))


def _redact(text: Any, secrets: list) -> Any:
    if not isinstance(text, str) or not secrets:
        return text
    out = text
    for sec in secrets:
        if sec:
            out = out.replace(sec, "***")
    return out


def _secret_key(key: str) -> bool:
    if key == "credential_ref":
        return False
    norm = re.sub(r"[^a-z0-9]", "", key.lower())
    return any(word in norm for word in SECRET_WORDS)


def _reject_inline_secrets(value: Any, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str) and _secret_key(key):
                _fail("NF-DSA-001",
                      "配置含明文凭据字段 %s（path=%s.%s）；禁止 inline password/token/api_key/secret/dsn，"
                      "只允许 credential_ref: env:VAR 引用名" % (key, path, key),
                      path=path + "." + key)
            _reject_inline_secrets(child, path + "." + str(key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            _reject_inline_secrets(child, path + "[%d]" % i)


# ---------------------------------------------------------------- 配置校验
def _validate_field(fld: Any, idx: int) -> None:
    p = "$.schema.fields[%d]" % idx
    if not isinstance(fld, dict):
        _cfg_bad("schema.fields[%d] 必须为对象" % idx, p)
    allowed = {"name", "type", "required"}
    extra = set(fld) - allowed
    missing = {"name", "type"} - set(fld)
    if extra:
        _cfg_bad("schema.fields[%d] 含未知字段: %s" % (idx, ", ".join(sorted(extra))), p)
    if missing:
        _cfg_bad("schema.fields[%d] 缺少字段: %s" % (idx, ", ".join(sorted(missing))), p)
    name = fld["name"]
    if not isinstance(name, str) or not FIELD_RE.fullmatch(name) or name != name.strip():
        _cfg_bad("schema.fields[%d].name 非法: %r（1..64 字符，单行，无逗号/首尾空白）" % (idx, name), p + ".name")
    if fld["type"] not in TYPES:
        _cfg_bad("schema.fields[%d].type 未知类型 %r（仅 %s）" % (idx, fld["type"], "|".join(TYPES)), p + ".type")
    if "required" in fld and not isinstance(fld["required"], bool):
        _cfg_bad("schema.fields[%d].required 必须为布尔" % idx, p + ".required")


def _validate_query(query: Any) -> None:
    if not isinstance(query, str) or not (1 <= len(query) <= 2000) or any(ord(ch) < 32 and ch not in "\t\n" for ch in query):
        _cfg_bad("sqlite query 必须为 1..2000 字符的只读 SELECT 字符串", "$.query")
    if not re.match(r"(?is)^\s*select\b", query):
        _cfg_bad("sqlite query 仅允许只读 SELECT（实际开头非法）", "$.query")
    if ";" in query:
        _cfg_bad("sqlite query 不允许分号/多语句", "$.query")
    if "--" in query or "/*" in query:
        _cfg_bad("sqlite query 不允许注释", "$.query")
    for word in QUERY_FORBIDDEN:
        if re.search(r"(?i)\b" + word + r"\b", query):
            _cfg_bad("sqlite query 含禁止的写/管理关键字: %s（只读 SELECT）" % word, "$.query")


def _validate_refresh(rf: Any) -> None:
    if not isinstance(rf, dict):
        _cfg_bad("refresh 必须为对象 {policy, ttl_seconds?}", "$.refresh")
    if "policy" not in rf:
        _cfg_bad("refresh.policy 缺失（manual|on_open|ttl）", "$.refresh.policy")
    policy = rf["policy"]
    if policy not in POLICIES:
        _cfg_bad("refresh.policy 必须为 manual|on_open|ttl（实际 %r）" % (policy,), "$.refresh.policy")
    extra = set(rf) - {"policy", "ttl_seconds"}
    if extra:
        _cfg_bad("refresh 含未知字段: %s" % ", ".join(sorted(extra)), "$.refresh")
    if policy == "ttl":
        if "ttl_seconds" not in rf or not _is_int(rf["ttl_seconds"]) or not (1 <= rf["ttl_seconds"] <= 31536000):
            _cfg_bad("refresh.policy=ttl 时 ttl_seconds 必须为 1..31536000 的整数", "$.refresh.ttl_seconds")
    elif "ttl_seconds" in rf:
        _cfg_bad("refresh.policy=%s 不允许 ttl_seconds" % policy, "$.refresh.ttl_seconds")


def _validate_config(cfg: Any, *, check_digest: bool = True) -> None:
    """nf-data-source/1 的 closed 结构 + 语义校验；失败抛 NF-DSA-001。"""
    if not isinstance(cfg, dict):
        _cfg_bad("数据源配置顶层必须为对象")
    extra = set(cfg) - CONFIG_KEYS
    missing = CONFIG_REQUIRED - set(cfg)
    if extra:
        _cfg_bad("数据源配置含未知字段: %s" % ", ".join(sorted(extra)))
    if missing:
        _cfg_bad("数据源配置缺少字段: %s" % ", ".join(sorted(missing)))
    if cfg["schema_version"] != CONFIG_SCHEMA:
        _cfg_bad("schema_version 必须为 %r" % CONFIG_SCHEMA, "$.schema_version")
    if not isinstance(cfg["id"], str) or not ID_RE.fullmatch(cfg["id"]):
        _cfg_bad("id 非法: %r（须 ^ds_[a-z0-9][a-z0-9_-]{2,47}$）" % (cfg["id"],), "$.id")
    name = cfg["name"]
    if not isinstance(name, str) or not (1 <= len(name) <= 120) or not NAME_RE.fullmatch(name):
        _cfg_bad("name 必须为 1..120 单行无控制字符字符串", "$.name")
    if not isinstance(cfg["slot_id"], str) or not SLOT_RE.fullmatch(cfg["slot_id"]):
        _cfg_bad("slot_id 非法: %r（须字母数字开头，仅字母数字 . _ : -，1..80）" % (cfg["slot_id"],), "$.slot_id")
    kind = cfg["kind"]
    if kind not in KINDS:
        _cfg_bad("kind 必须为 %s 之一（实际 %r）" % ("|".join(KINDS), kind), "$.kind")
    loc = cfg["locator"]
    if kind in HTTP_KINDS:
        if not isinstance(loc, str) or not (1 <= len(loc) <= 2048):
            _cfg_bad("HTTP 源 locator 必须为 1..2048 字符的 http/https 绝对 URL", "$.locator")
        try:
            _net_http().validate_url(loc)
        except Exception as exc:
            _cfg_bad("HTTP 源 locator 非法: %s" % getattr(exc, "message", exc), "$.locator")
    elif not isinstance(loc, str) or not (1 <= len(loc) <= 300) or not LOCATOR_RE.fullmatch(loc):
        _cfg_bad("locator 必须为相对 root 的 POSIX 路径（禁绝对路径/反斜杠/../冒号/控制字符，1..300）: %r" % (loc,), "$.locator")
    for opt in ("timeout_seconds", "max_bytes"):
        if opt in cfg and kind not in HTTP_KINDS:
            _cfg_bad("%s 仅 http-json/http-csv 数据源可用" % opt, "$." + opt)
    if "timeout_seconds" in cfg:
        tv = cfg["timeout_seconds"]
        if not _is_int(tv) or not (1 <= tv <= 60):
            _cfg_bad("timeout_seconds 必须为 1..60 的整数", "$.timeout_seconds")
    if "max_bytes" in cfg:
        mv = cfg["max_bytes"]
        if not _is_int(mv) or not (1 <= mv <= MAX_SOURCE_BYTES):
            _cfg_bad("max_bytes 必须为 1..%d 的整数" % MAX_SOURCE_BYTES, "$.max_bytes")
    sch = cfg["schema"]
    if not isinstance(sch, dict):
        _cfg_bad("schema 必须为 {fields, primary?} 对象", "$.schema")
    sch_extra = set(sch) - {"fields", "primary"}
    if sch_extra:
        _cfg_bad("schema 含未知字段: %s" % ", ".join(sorted(sch_extra)), "$.schema")
    fields = sch.get("fields")
    if not isinstance(fields, list) or not (1 <= len(fields) <= MAX_FIELDS):
        _cfg_bad("schema.fields 必须为 1..%d 个字段的数组" % MAX_FIELDS, "$.schema.fields")
    for idx, fld in enumerate(fields):
        _validate_field(fld, idx)
    names = [f["name"] for f in fields]
    if len(set(names)) != len(names):
        dup = sorted({n for n in names if names.count(n) > 1})
        _cfg_bad("schema.fields 字段名重复: %s" % ", ".join(dup), "$.schema.fields")
    if "primary" in sch:
        if not isinstance(sch["primary"], str) or sch["primary"] not in names:
            _cfg_bad("schema.primary 必须为已声明字段名（实际 %r）" % (sch["primary"],), "$.schema.primary")
    has_table = "table" in cfg
    has_query = "query" in cfg
    if kind == "sqlite":
        if has_table == has_query:
            _cfg_bad("sqlite 配置必须恰有 table 或 query 之一（不能同时/都不给）", "$.kind")
        if has_table:
            if not isinstance(cfg["table"], str) or not TABLE_RE.fullmatch(cfg["table"]):
                _cfg_bad("table 非法: %r（须 ^[A-Za-z_][A-Za-z0-9_]*$）" % (cfg["table"],), "$.table")
        if has_query:
            _validate_query(cfg["query"])
    else:
        if has_table or has_query:
            _cfg_bad("%s 配置不允许 table/query（仅 sqlite 可用）" % kind, "$.kind")
    _validate_refresh(cfg["refresh"])
    if "credential_ref" in cfg:
        if not isinstance(cfg["credential_ref"], str) or not CRED_RE.fullmatch(cfg["credential_ref"]):
            _cfg_bad("credential_ref 仅允许 env:VAR 引用名（不存值；实际 %r）" % (cfg["credential_ref"],), "$.credential_ref")
    if not _valid_at(cfg["created_at"]):
        _cfg_bad("created_at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ", "$.created_at")
    cb = cfg["created_by"]
    if not isinstance(cb, str) or not cb.startswith("human:") or not BARE_RE.fullmatch(cb[6:]) or MACHINE_RE.search(cb[6:].lower()):
        _cfg_bad("created_by 必须为具名人类 human:<name>（拒绝机器/占位身份）", "$.created_by")
    if not _hex64(cfg["config_digest"]):
        _cfg_bad("config_digest 必须为 64 位小写十六进制 sha256", "$.config_digest")
    if check_digest:
        body = {k: v for k, v in cfg.items() if k != "config_digest"}
        if _digest(body) != cfg["config_digest"]:
            _cfg_bad("config_digest 与配置内容重算不符（被篡改）", "$.config_digest")


# ---------------------------------------------------------------- 源读取
class _Disconnected(Exception):
    def __init__(self, reason: str, sha: str | None = None, nbytes: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.sha = sha
        self.nbytes = nbytes


def _short(exc: BaseException, limit: int = 240) -> str:
    text = str(exc) or type(exc).__name__
    return text if len(text) <= limit else text[:limit] + "…"


def _resolve_source(root: Path, cfg: dict) -> Path:
    cand = root.joinpath(*cfg["locator"].split("/"))
    try:
        root_res = root.resolve()
        res = cand.resolve()
    except OSError:
        raise _Disconnected("source_unreadable: 无法解析源路径: " + cfg["locator"])
    if res != root_res and not res.is_relative_to(root_res):
        raise _Disconnected("locator_escape: locator 经符号链接越出 root: " + cfg["locator"])
    return cand


def _fingerprint(root: Path, cfg: dict) -> dict:
    if cfg["kind"] in HTTP_KINDS:
        # 远程源不在 status/verify 时联网；新鲜度由 state/TTL/显式 refresh 决定
        return {"kind": "remote", "reason": None}
    try:
        p = _resolve_source(root, cfg)
    except _Disconnected as d:
        return {"kind": "unreadable", "reason": d.reason}
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return {"kind": "missing", "reason": "source_missing: 源文件不存在: " + cfg["locator"]}
    except IsADirectoryError:
        return {"kind": "unreadable", "reason": "source_unreadable: 源路径是目录而非文件: " + cfg["locator"]}
    except PermissionError:
        return {"kind": "unreadable", "reason": "source_unreadable: 源文件不可读（权限）: " + cfg["locator"]}
    except OSError as exc:
        return {"kind": "unreadable", "reason": "source_unreadable: 源文件不可读: %s (%s)" % (cfg["locator"], exc.strerror or type(exc).__name__)}
    return {"kind": "ok", "sha": sha256_hex(raw), "bytes": len(raw)}


def _read_csv(raw: bytes, locator: str) -> list:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _Disconnected("source_encoding: 源文件不是合法 UTF-8: " + locator)
    if "\x00" in text:
        raise _Disconnected("csv_invalid: CSV 源含 NUL: " + locator)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        all_rows = list(reader)
    except csv.Error as exc:
        raise _Disconnected("csv_invalid: CSV 语法错误: %s" % _short(exc))
    if not all_rows:
        raise _Disconnected("csv_empty: CSV 为空（缺少表头）: " + locator)
    header = all_rows[0]
    if not header or any(not h.strip() for h in header):
        raise _Disconnected("csv_invalid: CSV 表头为空或含空列名: " + locator)
    if len(set(header)) != len(header):
        raise _Disconnected("csv_invalid: CSV 表头列名重复: " + locator)
    out = []
    for idx, row in enumerate(all_rows[1:]):
        if len(row) == 0:
            continue
        if len(row) != len(header):
            raise _Disconnected("csv_invalid: 第 %d 个数据行列数 %d 与表头列数 %d 不一致" % (idx + 1, len(row), len(header)))
        if len(out) >= MAX_ROWS:
            raise _Disconnected("row_limit_exceeded: CSV 数据行超过上限 %d" % MAX_ROWS)
        out.append(dict(zip(header, row)))
    return out


def _read_json(raw: bytes) -> list:
    try:
        data = _loads_data(raw)
    except _BadJson as exc:
        raise _Disconnected("json_invalid: %s" % _short(exc))
    if not isinstance(data, list):
        raise _Disconnected("json_not_array: JSON 顶层必须为对象数组")
    if len(data) > MAX_ROWS:
        raise _Disconnected("row_limit_exceeded: JSON 数据行超过上限 %d" % MAX_ROWS)
    out = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise _Disconnected("json_item_not_object: JSON 数组第 %d 项不是对象" % (i + 1))
        out.append(item)
    return out


def _qident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _read_sqlite(path: Path, cfg: dict, sha: str, nbytes: int) -> list:
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    except sqlite3.Error as exc:
        raise _Disconnected("db_open_error: 无法只读打开数据库: %s" % _short(exc), sha, nbytes)
    try:
        conn.row_factory = sqlite3.Row
        try:
            if "table" in cfg:
                table = cfg["table"]
                exists = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name=?", (table,)).fetchone()
                if exists is None:
                    raise _Disconnected("table_missing: 数据库缺少表/视图: %s" % table, sha, nbytes)
                cols = [f["name"] for f in cfg["schema"]["fields"]]
                have = {r["name"] for r in conn.execute("PRAGMA table_info(%s)" % _qident(table)).fetchall()}
                missing = [c for c in cols if c not in have]
                if missing:
                    raise _Disconnected("table_column_missing: 表 %s 缺少声明字段: %s" % (table, ", ".join(missing)), sha, nbytes)
                sql = "SELECT %s FROM %s" % (", ".join(_qident(c) for c in cols), _qident(table))
            else:
                sql = cfg["query"]
        except sqlite3.Error as exc:
            raise _Disconnected("db_invalid: 数据库文件损坏或不是 SQLite: %s" % _short(exc), sha, nbytes)
        try:
            cur = conn.execute(sql)
            rows = cur.fetchmany(MAX_ROWS + 1)
        except sqlite3.Error as exc:
            raise _Disconnected("query_error: SQLite 只读查询失败: %s" % _short(exc), sha, nbytes)
        if len(rows) > MAX_ROWS:
            raise _Disconnected("row_limit_exceeded: SQLite 结果行超过上限 %d" % MAX_ROWS, sha, nbytes)
        return [{k: r[k] for k in r.keys()} for r in rows]
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def _load_source(root: Path, cfg: dict) -> tuple:
    locator = cfg["locator"]
    kind = cfg["kind"]
    if kind in HTTP_KINDS:
        return _load_http_source(cfg)
    path = _resolve_source(root, cfg)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise _Disconnected("source_missing: 源文件不存在: " + locator)
    except IsADirectoryError:
        raise _Disconnected("source_unreadable: 源路径是目录而非文件: " + locator)
    except PermissionError:
        raise _Disconnected("source_unreadable: 源文件不可读（权限）: " + locator)
    except OSError as exc:
        raise _Disconnected("source_unreadable: 源文件不可读: %s (%s)" % (locator, exc.strerror or type(exc).__name__))
    sha = sha256_hex(raw)
    n = len(raw)
    if n > MAX_SOURCE_BYTES:
        raise _Disconnected("source_too_large: 源文件 %d 字节超过上限 %d" % (n, MAX_SOURCE_BYTES), sha, n)
    if kind == "csv":
        try:
            rows = _read_csv(raw, locator)
        except _Disconnected as d:
            d.sha = d.sha or sha
            d.nbytes = d.nbytes if d.nbytes is not None else n
            raise
    elif kind == "json":
        try:
            rows = _read_json(raw)
        except _Disconnected as d:
            d.sha = d.sha or sha
            d.nbytes = d.nbytes if d.nbytes is not None else n
            raise
    else:
        rows = _read_sqlite(path, cfg, sha, n)
    return rows, sha, n


def _load_http_source(cfg: dict) -> tuple:
    locator = cfg["locator"]
    kind = cfg["kind"]
    net = _net_http()
    timeout = float(cfg.get("timeout_seconds", HTTP_TIMEOUT_DEFAULT))
    max_bytes = int(cfg.get("max_bytes", MAX_SOURCE_BYTES))
    is_json = kind == "http-json"
    want = "application/json" if is_json else "text/csv"
    secrets = _secret_values(cfg)
    headers = {"Accept": want}
    ref = cfg.get("credential_ref")
    if isinstance(ref, str) and ref.startswith("env:"):
        val = os.environ.get(ref[4:])
        if not val:
            raise _Disconnected("credential_missing: 环境变量 %s 未设置（credential_ref 仅为引用名）" % ref[4:])
        headers["Authorization"] = "Bearer " + val
    try:
        resp = net.fetch("GET", locator, timeout=timeout, max_bytes=max_bytes, headers=headers,
                         max_redirects=HTTP_MAX_REDIRECTS, secret_values=secrets)
    except Exception as exc:
        status = getattr(exc, "status", None)
        msg = getattr(exc, "message", str(exc))
        if isinstance(status, int) and 400 <= status < 500:
            raise _Disconnected("http_4xx: GET %s 返回 HTTP %d" % (locator, status))
        if isinstance(status, int) and status >= 500:
            raise _Disconnected("http_5xx: GET %s 返回 HTTP %d" % (locator, status))
        raise _Disconnected("%s: %s" % (_http_error_code(getattr(exc, "reason", "error")), _redact(msg, secrets)))
    if not (200 <= resp.status < 300):
        if 400 <= resp.status < 500:
            raise _Disconnected("http_4xx: GET %s 返回 HTTP %d" % (locator, resp.status))
        if resp.status >= 500:
            raise _Disconnected("http_5xx: GET %s 返回 HTTP %d" % (locator, resp.status))
        raise _Disconnected("http_status: GET %s 返回非 2xx HTTP %d" % (locator, resp.status))
    ctype = resp.headers.get("content-type")
    media, _charset = net.parse_content_type(ctype)
    if is_json:
        ok_media = media in ("application/json", "text/json") or media.endswith("+json")
    else:
        ok_media = media in ("text/csv", "application/csv")
    if not ok_media:
        raise _Disconnected("http_content_type: 响应 Content-Type=%r 不符合 %s" % (ctype, want))
    try:
        text = net.decode_text(resp.body, ctype, default_encoding="utf-8")
    except Exception as exc:
        raise _Disconnected("http_encoding: %s" % _redact(getattr(exc, "message", str(exc)), secrets))
    raw = text.encode("utf-8")
    sha = sha256_hex(resp.body)
    n = len(resp.body)
    try:
        rows = _read_json(raw) if is_json else _read_csv(raw, locator)
    except _Disconnected as d:
        d.sha = d.sha or sha
        d.nbytes = d.nbytes if d.nbytes is not None else n
        raise
    return rows, sha, n


# ---------------------------------------------------------------- 行校验/类型转换
_MISSING = object()


def _validate_rows(cfg: dict, raw_rows: list, kind: str) -> tuple:
    fields = cfg["schema"]["fields"]
    names = [f["name"] for f in fields]
    allowed = set(names)
    issues: list = []
    total = {"n": 0}

    def add(row_no: int, field: str | None, code: str, message: str) -> None:
        total["n"] += 1
        if len(issues) < MAX_ISSUES:
            issues.append({"row": row_no, "field": field, "code": code, "message": message})

    rows: list = []
    for i, raw in enumerate(raw_rows):
        rn = i + 1
        row: dict = {}
        for key in raw:
            if key not in allowed:
                add(rn, str(key), "unexpected_field", "第 %d 行含未声明字段 %r" % (rn, key))
        for fld in fields:
            name = fld["name"]
            typ = fld["type"]
            req = bool(fld.get("required", False))
            v = raw.get(name, _MISSING)
            ok = True
            val: Any = None
            if kind in ("csv", "http-csv"):
                if v is _MISSING or v == "":
                    if req:
                        add(rn, name, "required_missing", "字段 %s 缺少必填值（第 %d 行）" % (name, rn))
                    continue
                if typ == "string":
                    val = v
                elif typ == "integer":
                    s = v.strip()
                    if INT_RE.fullmatch(s):
                        val = int(s)
                    else:
                        ok = False
                        add(rn, name, "invalid_integer", "字段 %s 期望 integer，实际 %r 无法解析（第 %d 行）" % (name, _short_str(v), rn))
                elif typ == "number":
                    s = v.strip()
                    if NUM_RE.fullmatch(s):
                        try:
                            d = Decimal(s)
                        except InvalidOperation:
                            d = None
                        if d is not None and d.is_finite():
                            fv = float(d)
                            if math.isfinite(fv):
                                val = int(d) if ("." not in s and "e" not in s.lower()) else fv
                            else:
                                ok = False
                        else:
                            ok = False
                    else:
                        ok = False
                    if not ok:
                        add(rn, name, "invalid_number", "字段 %s 期望 number，实际 %r 无法解析（第 %d 行）" % (name, _short_str(v), rn))
                else:
                    s = v.strip().lower()
                    if s == "true":
                        val = True
                    elif s == "false":
                        val = False
                    else:
                        ok = False
                        add(rn, name, "invalid_boolean", "字段 %s 期望 boolean（true/false），实际 %r 无法解析（第 %d 行）" % (name, _short_str(v), rn))
            else:
                if v is _MISSING or v is None:
                    if req:
                        add(rn, name, "required_missing", "字段 %s 缺少必填值（第 %d 行）" % (name, rn))
                    continue
                if typ == "string":
                    if isinstance(v, str):
                        val = v
                    else:
                        ok = False
                elif typ == "integer":
                    if _is_int(v):
                        val = v
                    else:
                        ok = False
                elif typ == "number":
                    if isinstance(v, (int, float)) and not isinstance(v, bool) and (not isinstance(v, float) or math.isfinite(v)):
                        val = v
                    else:
                        ok = False
                else:
                    if isinstance(v, bool):
                        val = v
                    elif kind == "sqlite" and _is_int(v) and v in (0, 1):
                        val = bool(v)
                    elif kind == "sqlite" and isinstance(v, str) and v.strip().lower() in ("true", "false"):
                        val = v.strip().lower() == "true"
                    else:
                        ok = False
                if not ok:
                    add(rn, name, "type_mismatch", "字段 %s 期望 %s，实际类型 %s 不符（第 %d 行）" % (name, typ, type(v).__name__, rn))
            if ok:
                row[name] = val
        rows.append(row)
    if total["n"] > 0:
        return [], issues, total["n"]
    return rows, [], 0


def _short_str(v: Any, limit: int = 60) -> str:
    text = str(v)
    return text if len(text) <= limit else text[:limit] + "…"


def _typed_value_ok(typ: str, v: Any) -> bool:
    if typ == "string":
        return isinstance(v, str)
    if typ == "integer":
        return _is_int(v)
    if typ == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and (not isinstance(v, float) or math.isfinite(v))
    if typ == "boolean":
        return isinstance(v, bool)
    return False


def _typed_rows_issues(cfg: dict, rows: list) -> list:
    fields = cfg["schema"]["fields"]
    names = {f["name"] for f in fields}
    required = {f["name"] for f in fields if f.get("required")}
    out: list = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            out.append("rows[%d] 非对象" % i)
            continue
        keys = set(row)
        if not required <= keys:
            out.append("rows[%d] 缺必填字段: %s" % (i, ",".join(sorted(required - keys))))
        if not keys <= names:
            out.append("rows[%d] 含未声明字段: %s" % (i, ",".join(sorted(keys - names))))
        for fld in fields:
            if fld["name"] in row and not _typed_value_ok(fld["type"], row[fld["name"]]):
                out.append("rows[%d].%s 类型不是 %s" % (i, fld["name"], fld["type"]))
    return out


# ---------------------------------------------------------------- cache 形状/语义
class _BadCache(ValueError):
    pass


def _cv(cond: bool, message: str) -> None:
    if not cond:
        raise _BadCache(message)


def _validate_issue_list(issues: Any) -> None:
    _cv(isinstance(issues, list) and len(issues) <= MAX_ISSUES, "issues 必须为 <=%d 项的数组" % MAX_ISSUES)
    for it in issues:
        _cv(isinstance(it, dict) and set(it) == ISSUE_KEYS, "issue 必须恰为 {row,field,code,message}")
        _cv(_is_int(it["row"]) and it["row"] >= 1, "issue.row 必须为 >=1 的整数")
        _cv(it["field"] is None or isinstance(it["field"], str), "issue.field 必须为字符串或 null")
        _cv(it["code"] in ISSUE_CODES, "issue.code 非法: %r" % (it["code"],))
        _cv(isinstance(it["message"], str), "issue.message 必须为字符串")


def _validate_cache_shape(c: Any) -> None:
    _cv(isinstance(c, dict), "cache 顶层必须为对象")
    _cv(set(c) == CACHE_KEYS, "cache 字段集合不符（缺/多字段）")
    _cv(c["schema"] == CACHE_SCHEMA, "cache.schema 必须为 %r" % CACHE_SCHEMA)
    _cv(isinstance(c["source_id"], str) and bool(ID_RE.fullmatch(c["source_id"])), "cache.source_id 非法")
    _cv(_hex64(c["source_digest"]), "cache.source_digest 非 hex64")
    _cv(c["kind"] in KINDS, "cache.kind 非法")
    if c["kind"] in HTTP_KINDS:
        loc_ok = isinstance(c["locator"], str) and 1 <= len(c["locator"]) <= 2048
        if loc_ok:
            try:
                _net_http().validate_url(c["locator"])
            except Exception:
                loc_ok = False
        _cv(loc_ok, "cache.locator 非法")
    else:
        _cv(isinstance(c["locator"], str) and bool(LOCATOR_RE.fullmatch(c["locator"])), "cache.locator 非法")
    _cv(c["policy"] in POLICIES, "cache.policy 非法")
    if c["policy"] == "ttl":
        _cv(_is_int(c["ttl_seconds"]) and 1 <= c["ttl_seconds"] <= 31536000, "cache.ttl_seconds 非法")
    else:
        _cv(c["ttl_seconds"] is None, "非 ttl 缓存 ttl_seconds 必须为 null")
    _cv(c["state"] in PERSISTED_STATES, "cache.state 非法: %r" % (c["state"],))
    _cv(isinstance(c["connected"], bool), "cache.connected 非布尔")
    _cv(c["connected"] == (c["state"] == "connected"), "cache.connected 与 state 不一致")
    _cv(c["reason"] is None or isinstance(c["reason"], str), "cache.reason 必须为字符串或 null")
    _validate_issue_list(c["issues"])
    _cv(_is_int(c["issue_count"]) and c["issue_count"] >= 0, "cache.issue_count 非法")
    _cv(_is_int(c["rows_seen"]) and c["rows_seen"] >= 0, "cache.rows_seen 非法")
    _cv(_is_int(c["row_count"]) and c["row_count"] >= 0, "cache.row_count 非法")
    _cv(isinstance(c["rows"], list), "cache.rows 必须为数组")
    _cv(_hex64(c["rows_digest"]), "cache.rows_digest 非 hex64")
    _cv(_valid_at(c["refreshed_at"]), "cache.refreshed_at 非 UTC 时间")
    _cv(c["expires_at"] is None or _valid_at(c["expires_at"]), "cache.expires_at 非 UTC 时间/null")
    _cv(c["source_sha256"] is None or _hex64(c["source_sha256"]), "cache.source_sha256 非 hex64/null")
    _cv(c["source_bytes"] is None or (_is_int(c["source_bytes"]) and c["source_bytes"] >= 0), "cache.source_bytes 非整数/null")
    _cv((c["source_sha256"] is None) == (c["source_bytes"] is None), "cache.source_sha256/source_bytes 必须同时为 null 或同时存在")
    _cv(c["credential_ref"] is None or (isinstance(c["credential_ref"], str) and bool(CRED_RE.fullmatch(c["credential_ref"]))), "cache.credential_ref 非法")
    _cv(_hex64(c["cache_digest"]), "cache.cache_digest 非 hex64")


def _validate_cache_semantics(cfg: dict, obj: dict, bound: bool) -> None:
    rf = cfg["refresh"]
    policy = rf["policy"]
    ttl = rf.get("ttl_seconds") if policy == "ttl" else None
    if bound:
        _cv(obj["kind"] == cfg["kind"] and obj["locator"] == cfg["locator"] and obj["policy"] == policy
            and obj["ttl_seconds"] == ttl and obj["credential_ref"] == cfg.get("credential_ref"),
            "缓存字段与配置绑定不一致（被篡改）")
        exp = _add_seconds(obj["refreshed_at"], ttl) if policy == "ttl" else None
        _cv(obj["expires_at"] == exp, "缓存 expires_at 与刷新策略/时间不一致（被篡改）")
    else:
        if obj["policy"] == "ttl":
            _cv(obj["ttl_seconds"] is not None and obj["expires_at"] == _add_seconds(obj["refreshed_at"], obj["ttl_seconds"]),
                "缓存 expires_at 与自身策略/时间不一致（被篡改）")
        else:
            _cv(obj["expires_at"] is None, "非 TTL 缓存不应有 expires_at")
    st = obj["state"]
    if st == "connected":
        _cv(obj["reason"] is None and obj["issue_count"] == 0 and obj["issues"] == [] and obj["rows_seen"] == obj["row_count"],
            "connected 缓存状态字段不自洽（被篡改）")
        _cv(obj["source_sha256"] is not None, "connected 缓存缺少 source_sha256")
        if bound:
            bad = _typed_rows_issues(cfg, obj["rows"])
            _cv(not bad, "缓存 rows 与 schema 不一致（被篡改）: %s" % (bad[0] if bad else ""))
    elif st == "invalid_schema":
        _cv(obj["rows"] == [] and obj["row_count"] == 0 and obj["rows_digest"] == _digest([]),
            "invalid_schema 缓存不应带 rows（被篡改）")
        _cv(bool(obj["reason"]) and obj["issue_count"] >= 1 and len(obj["issues"]) >= 1, "invalid_schema 缓存缺 reason/issues（被篡改）")
        _cv(obj["rows_seen"] >= 1, "invalid_schema 缓存 rows_seen 非法（被篡改）")
        _cv(len(obj["issues"]) == min(obj["issue_count"], MAX_ISSUES), "invalid_schema 缓存 issue_count 与 issues 数不符（被篡改）")
    else:
        _cv(obj["rows"] == [] and obj["row_count"] == 0 and obj["rows_digest"] == _digest([]),
            "disconnected 缓存不应带 rows（被篡改）")
        _cv(obj["issue_count"] == 0 and obj["issues"] == [] and obj["rows_seen"] == 0 and bool(obj["reason"]),
            "disconnected 缓存状态字段不自洽（被篡改）")


def _parse_config_bytes(raw: bytes, source_id: str) -> dict:
    rel = SOURCES_DIR + "/" + source_id + ".json"
    if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NLB):
        _fail("NF-DSA-003", "配置文件 %s 非 canonical JSON+LF（BOM/CR/缺尾 LF）或已被篡改" % rel)
    try:
        obj = loads_strict(raw)
    except JsonParseError as exc:
        _fail("NF-DSA-003", "配置文件 %s JSON 非法: %s" % (rel, _short(exc)))
    if not isinstance(obj, dict):
        _fail("NF-DSA-003", "配置文件 %s 顶层必须为对象" % rel)
    if _json_bytes(obj) + NLB != raw:
        _fail("NF-DSA-003", "配置文件 %s 非 canonical JSON+LF（被篡改）" % rel)
    try:
        _validate_config(obj)
    except AppError as exc:
        _fail("NF-DSA-003", "配置文件 %s 无效/被篡改: %s" % (rel, exc.message), path=exc.path)
    if obj["id"] != source_id:
        _fail("NF-DSA-003", "配置文件 %s 的 id=%r 与文件名不一致（被篡改）" % (rel, obj["id"]))
    return obj


def _load_config(root: Path, source_id: Any) -> dict:
    if not isinstance(source_id, str) or not ID_RE.fullmatch(source_id):
        _fail("NF-DSA-001", "数据源 id 非法: %r（须 ^ds_[a-z0-9][a-z0-9_-]{2,47}$）" % (source_id,))
    path = _config_path(root, source_id)
    if not path.is_file():
        _fail("NF-DSA-002", "数据源未找到: %s（%s/%s.json 不存在）" % (source_id, SOURCES_DIR, source_id))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _fail("NF-DSA-001", "配置文件不可读: %s/%s.json (%s)" % (SOURCES_DIR, source_id, _short(exc)))
    return _parse_config_bytes(raw, source_id)


def _load_cache(root: Path, source_id: str, cfg: dict) -> dict | None:
    path = _cache_path(root, source_id)
    rel = CACHE_DIR + "/" + source_id + ".json"
    if not path.exists():
        return None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _fail("NF-DSA-003", "缓存不可读: %s (%s)" % (rel, _short(exc)))
    if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NLB):
        _fail("NF-DSA-003", "缓存 %s 非 canonical JSON+LF（BOM/CR/缺尾 LF）或已被篡改" % rel)
    try:
        obj = _loads_data(raw)
    except _BadJson as exc:
        _fail("NF-DSA-003", "缓存 %s JSON 非法/被篡改: %s" % (rel, _short(exc)))
    if not isinstance(obj, dict):
        _fail("NF-DSA-003", "缓存 %s 顶层必须为对象" % rel)
    if _json_bytes(obj) + NLB != raw:
        _fail("NF-DSA-003", "缓存 %s 非 canonical JSON+LF（被篡改）" % rel)
    try:
        _validate_cache_shape(obj)
    except _BadCache as exc:
        _fail("NF-DSA-003", "缓存 %s 结构无效/被篡改: %s" % (rel, exc))
    if obj["source_id"] != source_id:
        _fail("NF-DSA-003", "缓存 %s source_id 不符（被篡改）" % rel)
    if _digest({k: v for k, v in obj.items() if k != "cache_digest"}) != obj["cache_digest"]:
        _fail("NF-DSA-003", "缓存 %s cache_digest 不符（被篡改）" % rel)
    if _digest(obj["rows"]) != obj["rows_digest"]:
        _fail("NF-DSA-003", "缓存 %s rows_digest 与 rows 不符（被篡改）" % rel)
    if obj["row_count"] != len(obj["rows"]):
        _fail("NF-DSA-003", "缓存 %s row_count 与 rows 数不符（被篡改）" % rel)
    bound = obj["source_digest"] == cfg["config_digest"]
    try:
        _validate_cache_semantics(cfg, obj, bound)
    except _BadCache as exc:
        _fail("NF-DSA-003", "缓存 %s 语义无效/被篡改: %s" % (rel, exc))
    return obj


def _cache_state(root: Path, cfg: dict, cache: dict | None, now: str) -> tuple:
    if cache is None:
        return "not_refreshed", "not_refreshed: 尚未 refresh（无缓存）", []
    if cache["source_digest"] != cfg["config_digest"]:
        return "stale", "config_changed: 配置在上次 refresh 后已变化，需要重新 refresh", []
    st = cache["state"]
    if st == "disconnected":
        return "disconnected", cache["reason"], []
    if st == "invalid_schema":
        return "invalid_schema", cache["reason"], cache["issues"]
    if cfg["refresh"]["policy"] == "ttl":
        exp = cache["expires_at"]
        if exp is None or exp <= now:
            return "stale", "ttl_expired: TTL 于 %s 过期（now=%s），需要 refresh" % (exp or "?", now), []
    fp = _fingerprint(root, cfg)
    if fp["kind"] == "remote":
        return "connected", None, []
    if fp["kind"] != "ok":
        return "disconnected", fp["reason"], []
    if fp["sha"] != cache["source_sha256"] or fp["bytes"] != cache["source_bytes"]:
        return "stale", "source_changed: 源文件在上次 refresh 后已变化（sha256/bytes 不符），需要 refresh", []
    return "connected", None, []


# ---------------------------------------------------------------- cache 构建
def _build_cache(root: Path, cfg: dict, now: str, secrets: list) -> dict:
    rows: list = []
    issues: list = []
    issue_count = 0
    rows_seen = 0
    reason = None
    state = "connected"
    src_sha = None
    src_bytes = None
    try:
        raw_rows, src_sha, src_bytes = _load_source(root, cfg)
        rows_seen = len(raw_rows)
        rows, issues, issue_count = _validate_rows(cfg, raw_rows, cfg["kind"])
        if issue_count > 0:
            state = "invalid_schema"
            rows = []
            reason = "schema_validation_failed: %d 个字段问题（源数据未通过 schema 校验）" % issue_count
            issues = [dict(it, message=_redact(it["message"], secrets)) for it in issues]
            rows_digest = _digest([])
        else:
            issue_count = 0
            issues = []
            rows_digest = _digest(rows)
    except _Disconnected as d:
        state = "disconnected"
        reason = _redact(d.reason, secrets)
        src_sha = d.sha
        src_bytes = d.nbytes
        rows = []
        rows_seen = 0
        issues = []
        issue_count = 0
        rows_digest = _digest([])
    rf = cfg["refresh"]
    policy = rf["policy"]
    ttl = rf.get("ttl_seconds") if policy == "ttl" else None
    expires_at = _add_seconds(now, ttl) if policy == "ttl" else None
    cache = {
        "schema": CACHE_SCHEMA,
        "source_id": cfg["id"],
        "source_digest": cfg["config_digest"],
        "kind": cfg["kind"],
        "locator": cfg["locator"],
        "policy": policy,
        "ttl_seconds": ttl,
        "state": state,
        "connected": state == "connected",
        "reason": reason,
        "issues": issues,
        "issue_count": issue_count,
        "rows_seen": rows_seen,
        "row_count": len(rows),
        "rows": rows,
        "rows_digest": rows_digest,
        "refreshed_at": now,
        "expires_at": expires_at,
        "source_sha256": src_sha,
        "source_bytes": src_bytes,
        "credential_ref": cfg.get("credential_ref"),
        "cache_digest": "",
    }
    cache["cache_digest"] = _digest({k: v for k, v in cache.items() if k != "cache_digest"})
    return cache


# ---------------------------------------------------------------- 报告
def _refresh_report(cache: dict) -> dict:
    return _finalize({
        "schema": REFRESH_SCHEMA,
        "source_id": cache["source_id"],
        "state": cache["state"],
        "connected": cache["connected"],
        "reason": cache["reason"],
        "issues": cache["issues"],
        "issue_count": cache["issue_count"],
        "rows_seen": cache["rows_seen"],
        "row_count": cache["row_count"],
        "rows_digest": cache["rows_digest"],
        "refreshed_at": cache["refreshed_at"],
        "expires_at": cache["expires_at"],
        "policy": cache["policy"],
        "ttl_seconds": cache["ttl_seconds"],
        "source_sha256": cache["source_sha256"],
        "source_bytes": cache["source_bytes"],
        "credential_ref": cache["credential_ref"],
        "config_digest": cache["source_digest"],
        "cache_digest": cache["cache_digest"],
        "cache_path": CACHE_DIR + "/" + cache["source_id"] + ".json",
    })


def _status_report(root: Path, cfg: dict, cache: dict | None, now: str) -> dict:
    if cache is None:
        state, reason, issues = "not_refreshed", "not_refreshed: 尚未 refresh（无缓存）", []
    else:
        state, reason, issues = _cache_state(root, cfg, cache, now)
    connected = state == "connected"
    if connected:
        reason = None
        issues = []
    rf = cfg["refresh"]
    return _finalize({
        "schema": STATUS_SCHEMA,
        "source_id": cfg["id"],
        "name": cfg["name"],
        "slot_id": cfg["slot_id"],
        "kind": cfg["kind"],
        "locator": cfg["locator"],
        "policy": rf["policy"],
        "ttl_seconds": rf.get("ttl_seconds") if rf["policy"] == "ttl" else None,
        "state": state,
        "connected": connected,
        "needs_refresh": not connected,
        "reason": reason,
        "issues": issues if state == "invalid_schema" else [],
        "issue_count": cache["issue_count"] if (cache is not None and state == "invalid_schema") else 0,
        "row_count": cache["row_count"] if cache is not None else 0,
        "rows_digest": cache["rows_digest"] if cache is not None else None,
        "refreshed_at": cache["refreshed_at"] if cache is not None else None,
        "expires_at": cache["expires_at"] if cache is not None else None,
        "source_sha256": cache["source_sha256"] if cache is not None else None,
        "credential_ref": cfg.get("credential_ref"),
        "config_digest": cfg["config_digest"],
        "cache_digest": cache["cache_digest"] if cache is not None else None,
        "evaluated_at": now,
    })


def _read_report(cfg: dict, cache: dict) -> dict:
    rf = cfg["refresh"]
    return _finalize({
        "schema": READ_SCHEMA,
        "source_id": cfg["id"],
        "name": cfg["name"],
        "slot_id": cfg["slot_id"],
        "kind": cfg["kind"],
        "locator": cfg["locator"],
        "policy": rf["policy"],
        "ttl_seconds": rf.get("ttl_seconds") if rf["policy"] == "ttl" else None,
        "state": "connected",
        "connected": True,
        "fields": cfg["schema"]["fields"],
        "primary": cfg["schema"].get("primary"),
        "rows": cache["rows"],
        "row_count": cache["row_count"],
        "rows_digest": cache["rows_digest"],
        "refreshed_at": cache["refreshed_at"],
        "expires_at": cache["expires_at"],
        "source_sha256": cache["source_sha256"],
        "credential_ref": cfg.get("credential_ref"),
        "config_digest": cfg["config_digest"],
        "cache_digest": cache["cache_digest"],
    })


# ---------------------------------------------------------------- 公共操作
def add_source(root: str | Path | None, config_file: str | Path, at: str | None = None, by: str | None = None) -> dict:
    rootp = _norm_root(root)
    at_norm = _norm_at(at) if at is not None else None
    by_norm = _norm_by(by) if by is not None else None
    path = Path(config_file).expanduser()
    if not path.is_file():
        _fail("NF-DSA-001", "--config 文件不存在或不是文件: %s" % (config_file,), path="$.config")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _fail("NF-DSA-001", "--config 文件不可读: %s (%s)" % (config_file, _short(exc)), path="$.config")
    try:
        draft = _loads_data(raw)
    except _BadJson as exc:
        _fail("NF-DSA-001", "配置 JSON 非法: %s" % _short(exc))
    if not isinstance(draft, dict):
        _cfg_bad("数据源配置顶层必须为对象")
    _reject_inline_secrets(draft)
    draft = dict(draft)
    allowed = CONFIG_KEYS
    extra = set(draft) - allowed
    if extra:
        _cfg_bad("数据源配置含未知字段: %s" % ", ".join(sorted(extra)))
    if "id" not in draft:
        _cfg_bad("数据源配置缺少字段: id")
    if "created_at" in draft:
        if not _valid_at(draft["created_at"]):
            _cfg_bad("created_at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ", "$.created_at")
    else:
        draft["created_at"] = at_norm or _now()
    if "created_by" in draft:
        try:
            draft["created_by"] = _norm_by(draft["created_by"])
        except AppError as exc:
            _cfg_bad("created_by 非法: %s" % exc.message, "$.created_by")
    else:
        draft["created_by"] = by_norm or "human:local"
    given_digest = draft.pop("config_digest", None)
    draft["config_digest"] = "0" * 64
    _validate_config(draft, check_digest=False)
    body = {k: v for k, v in draft.items() if k != "config_digest"}
    new_digest = _digest(body)
    if given_digest is not None:
        if not _hex64(given_digest):
            _cfg_bad("config_digest 必须为 64 位小写十六进制 sha256", "$.config_digest")
        if given_digest != new_digest:
            _cfg_bad("配置输入的 config_digest 与内容重算不符（被改/过期）", "$.config_digest")
    draft["config_digest"] = new_digest
    _validate_config(draft)
    target = _config_path(rootp, draft["id"])
    data = _json_bytes(draft) + NLB
    already = False
    if target.exists():
        try:
            existing = target.read_bytes()
        except OSError as exc:
            _fail("NF-DSA-001", "已有配置文件不可读: %s (%s)" % (SOURCES_DIR + "/" + draft["id"] + ".json", _short(exc)))
        if existing == data:
            already = True
        else:
            _fail("NF-DSA-007", "数据源 id 已存在且内容不同: %s（不静默覆盖）" % draft["id"])
    if not already:
        _atomic_write(target, data)
    return _finalize({
        "schema": ADD_SCHEMA,
        "action": "add",
        "id": draft["id"],
        "config_digest": draft["config_digest"],
        "config_path": SOURCES_DIR + "/" + draft["id"] + ".json",
        "already": already,
        "config": draft,
    })


def list_sources(root: str | Path | None) -> dict:
    rootp = _norm_root(root)
    now = _now()
    src_dir = rootp / SOURCES_DIR
    sources: list = []
    invalid: list = []
    if src_dir.is_dir():
        for p in sorted(src_dir.glob("*.json")):
            sid = p.stem
            try:
                cfg = _load_config(rootp, sid)
                cache = _load_cache(rootp, sid, cfg)
                st = _status_report(rootp, cfg, cache, now)
            except AppError as exc:
                invalid.append({"file": SOURCES_DIR + "/" + p.name, "code": exc.code, "message": exc.message})
                continue
            sources.append({
                "id": cfg["id"], "name": cfg["name"], "slot_id": cfg["slot_id"], "kind": cfg["kind"],
                "locator": cfg["locator"], "policy": cfg["refresh"]["policy"], "ttl_seconds": st["ttl_seconds"],
                "config_digest": cfg["config_digest"], "state": st["state"], "connected": st["connected"],
                "refreshed_at": st["refreshed_at"], "expires_at": st["expires_at"], "row_count": st["row_count"],
                "rows_digest": st["rows_digest"], "reason": st["reason"],
            })
    return _finalize({
        "schema": LIST_SCHEMA,
        "sources": sources,
        "invalid": invalid,
        "count": len(sources),
        "invalid_count": len(invalid),
        "list_digest": _digest(sources),
    })


def show_source(root: str | Path | None, source_id: str) -> dict:
    rootp = _norm_root(root)
    cfg = _load_config(rootp, source_id)
    cache = _load_cache(rootp, source_id, cfg)
    st = _status_report(rootp, cfg, cache, _now())
    return _finalize({"schema": SHOW_SCHEMA, "config": cfg, "status": st})


def remove_source(root: str | Path | None, source_id: str) -> dict:
    rootp = _norm_root(root)
    if not isinstance(source_id, str) or not ID_RE.fullmatch(source_id):
        _fail("NF-DSA-001", "数据源 id 非法: %r（须 ^ds_[a-z0-9][a-z0-9_-]{2,47}$）" % (source_id,))
    target = _config_path(rootp, source_id)
    if not target.exists():
        _fail("NF-DSA-002", "数据源未找到: %s" % source_id)
    try:
        target.unlink()
    except OSError as exc:
        _fail("NF-DSA-001", "无法删除配置文件: %s (%s)" % (SOURCES_DIR + "/" + source_id + ".json", _short(exc)))
    cachep = _cache_path(rootp, source_id)
    removed_cache = False
    if cachep.exists():
        try:
            cachep.unlink()
            removed_cache = True
        except OSError as exc:
            _fail("NF-DSA-001", "配置已删除但缓存删除失败: %s (%s)" % (CACHE_DIR + "/" + source_id + ".json", _short(exc)))
    return _finalize({
        "schema": REMOVE_SCHEMA,
        "id": source_id,
        "removed_config": True,
        "removed_cache": removed_cache,
    })


def refresh_source(root: str | Path | None, source_id: str, at: str | None = None) -> dict:
    rootp = _norm_root(root)
    cfg = _load_config(rootp, source_id)
    now = _norm_at(at)
    secrets = _secret_values(cfg)
    cache = _build_cache(rootp, cfg, now, secrets)
    _atomic_write(_cache_path(rootp, source_id), _json_bytes(cache) + NLB)
    return _refresh_report(cache)


def status_source(root: str | Path | None, source_id: str, at: str | None = None) -> dict:
    rootp = _norm_root(root)
    cfg = _load_config(rootp, source_id)
    now = _norm_at(at)
    cache = _load_cache(rootp, source_id, cfg)
    return _status_report(rootp, cfg, cache, now)


def read_source(root: str | Path | None, source_id: str, at: str | None = None) -> dict:
    rootp = _norm_root(root)
    cfg = _load_config(rootp, source_id)
    now = _norm_at(at)
    policy = cfg["refresh"]["policy"]
    cache: dict | None
    if policy == "on_open":
        secrets = _secret_values(cfg)
        cache = _build_cache(rootp, cfg, now, secrets)
        _atomic_write(_cache_path(rootp, source_id), _json_bytes(cache) + NLB)
    else:
        cache = _load_cache(rootp, source_id, cfg)
    if cache is not None:
        state, reason, _issues = _cache_state(rootp, cfg, cache, now)
    else:
        state, reason = "not_refreshed", "not_refreshed: 尚未 refresh（无缓存）"
    if state == "connected":
        return _read_report(cfg, cache)
    report = _status_report(rootp, cfg, cache, now)
    if state == "disconnected":
        _fail("NF-DSA-005", "数据源断连: %s" % (reason or ""), result=report)
    if state == "invalid_schema":
        _fail("NF-DSA-006", "源数据未通过 schema 校验: %s" % (reason or ""), result=report)
    _fail("NF-DSA-004", "数据源缓存已过期/需刷新: %s" % (reason or ""), result=report)


def verify_sources(root: str | Path | None, source_id: str | None = None, expect_digest: str | None = None,
                   at: str | None = None) -> dict:
    rootp = _norm_root(root)
    now = _norm_at(at)
    if expect_digest is not None and not _hex64(expect_digest):
        _fail("NF-DSA-001", "--expect-digest 必须为 64 位小写十六进制 sha256（实际 %r）" % (expect_digest,))
    src_dir = rootp / SOURCES_DIR
    cache_dir = rootp / CACHE_DIR
    config_files: dict = {}
    if src_dir.is_dir():
        for p in sorted(src_dir.glob("*.json")):
            config_files[p.stem] = p
    cache_files: dict = {}
    if cache_dir.is_dir():
        for p in sorted(cache_dir.glob("*.json")):
            cache_files[p.stem] = p
    all_mode = source_id is None
    if all_mode:
        ids = sorted(set(config_files) | set(cache_files))
    else:
        if not isinstance(source_id, str) or not ID_RE.fullmatch(source_id):
            _fail("NF-DSA-001", "数据源 id 非法: %r（须 ^ds_[a-z0-9][a-z0-9_-]{2,47}$）" % (source_id,))
        if source_id not in config_files and source_id not in cache_files:
            _fail("NF-DSA-002", "数据源未找到: %s（无配置/缓存）" % source_id)
        ids = [source_id]
    issues: list = []
    sources: list = []
    counts = {"configs": len(config_files) if all_mode else (1 if source_id in config_files else 0),
              "valid_configs": 0, "invalid_configs": 0,
              "caches": len(cache_files) if all_mode else (1 if source_id in cache_files else 0),
              "valid_caches": 0, "current": 0, "stale": 0, "invalid": 0, "issues": 0}
    for sid in ids:
        cfg = None
        cfg_error: AppError | None = None
        if sid in config_files:
            try:
                cfg = _load_config(rootp, sid)
            except AppError as exc:
                cfg_error = exc
        else:
            if all_mode:
                issues.append({"code": "orphan_cache", "kind": "invalid",
                               "message": "缓存 %s/%s.json 没有对应配置" % (CACHE_DIR, sid), "target": sid})
            continue
        if cfg_error is not None:
            counts["invalid_configs"] += 1
            issues.append({"code": "invalid_config", "kind": "invalid",
                           "message": cfg_error.message, "target": sid})
            continue
        counts["valid_configs"] += 1
        entry = {
            "id": sid, "name": cfg["name"], "slot_id": cfg["slot_id"], "kind": cfg["kind"],
            "locator": cfg["locator"], "policy": cfg["refresh"]["policy"],
            "ttl_seconds": cfg["refresh"].get("ttl_seconds") if cfg["refresh"]["policy"] == "ttl" else None,
            "state": "current", "connected": False, "reason": None,
            "config_digest": cfg["config_digest"], "cache_digest": None,
            "refreshed_at": None, "expires_at": None, "row_count": 0, "rows_digest": None,
        }
        if sid not in cache_files:
            entry["state"] = "stale"
            entry["reason"] = "not_refreshed: 尚未 refresh（无缓存）"
            issues.append({"code": "not_refreshed", "kind": "stale", "message": entry["reason"], "target": sid})
        else:
            try:
                cache = _load_cache(rootp, sid, cfg)
            except AppError as exc:
                entry["state"] = "invalid"
                entry["reason"] = "invalid_cache: %s" % exc.message
                issues.append({"code": "invalid_cache", "kind": "invalid", "message": exc.message, "target": sid})
            else:
                if cache is None:
                    cache = None
                if cache is None:
                    entry["state"] = "stale"
                    entry["reason"] = "not_refreshed: 尚未 refresh（无缓存）"
                    issues.append({"code": "not_refreshed", "kind": "stale", "message": entry["reason"], "target": sid})
                else:
                    counts["valid_caches"] += 1
                    entry["cache_digest"] = cache["cache_digest"]
                    entry["refreshed_at"] = cache["refreshed_at"]
                    entry["expires_at"] = cache["expires_at"]
                    entry["row_count"] = cache["row_count"]
                    entry["rows_digest"] = cache["rows_digest"]
                    st, reason, _issues = _cache_state(rootp, cfg, cache, now)
                    if st == "connected":
                        entry["state"] = "current"
                        entry["connected"] = True
                    else:
                        entry["state"] = "stale"
                        entry["reason"] = reason
                        code = reason.split(":", 1)[0] if reason else st
                        issues.append({"code": code, "kind": "stale", "message": reason or st, "target": sid})
        if entry["state"] == "current":
            counts["current"] += 1
        elif entry["state"] == "stale":
            counts["stale"] += 1
        else:
            counts["invalid"] += 1
        sources.append(entry)
    state = "invalid" if any(i["kind"] == "invalid" for i in issues) else ("stale" if any(i["kind"] == "stale" for i in issues) else "current")
    scope = {"kind": "all" if all_mode else "source", "target": None if all_mode else source_id}
    state_digest = _digest({
        "schema": VERIFY_STATE_SCHEMA,
        "scope": scope,
        "sources": [{k: s[k] for k in ("id", "state", "config_digest", "cache_digest")} for s in sources],
    })
    if expect_digest is not None and expect_digest != state_digest:
        issues.append({"code": "expect_digest_mismatch", "kind": "stale",
                       "message": "--expect-digest 与当前 state_digest 不符（期望 %s，实际 %s）" % (expect_digest, state_digest),
                       "target": scope["target"] or "all"})
        if state == "current":
            state = "stale"
    counts["issues"] = len(issues)
    report = _finalize({
        "schema": VERIFY_SCHEMA,
        "scope": scope,
        "state": state,
        "verified": state == "current",
        "counts": counts,
        "sources": sources,
        "issues": issues,
        "issue_count": len(issues),
        "state_digest": state_digest,
        "verified_at": now,
    })
    if state == "invalid":
        _fail("NF-DSA-003", "data-source verify 发现无效/被篡改项: %d 个 issue（state=invalid）" % len(issues), result=report)
    if state == "stale":
        _fail("NF-DSA-004", "data-source verify 发现过期/未刷新/断连项: %d 个 issue（state=stale）" % len(issues), result=report)
    return report

