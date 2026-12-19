"""V7-57 项目记忆 · nf-project-memory-entry/1 纯 Python 引擎。

项目记忆 = 可追溯的 fact|term|decision 条目：
- add：仅接受具名 human + 真实本地 source（path/pointer/quote/digest 均可解析）、valid_from/valid_until；status=accepted；
- propose：登记为 proposed（source 可选，若给则须真实可解析），永不进入 context 事实；
- accept：proposed -> accepted，需要具名 human + 真实 source（条目已带或 accept 时补），accept 前再次校验 source；
- 同 key 不同 value 的 accepted（含 disputed 成员）自动标 disputed + conflict_group（pmc_），history 保留；
- resolve --winner ID --by human --reason TEXT：winner accepted（清 conflict_group，supersedes 记录败者），其余 disputed/accepted 冲突同 key 条目 superseded；
- refresh --at ISO：过期 accepted（valid_until < at）或 source 已不可解析的 accepted -> stale；revalidate 由具名 human 重新校验 source 并（必要时 --valid-until 延长）后 stale -> accepted；
- context --as-of ISO：仅 accepted 且 valid_from<=as_of<=valid_until 且 source 仍可解析的条目进入 items（带来源/有效期/entry_digest）；
  proposed/disputed/stale/superseded/未生效/已过期 全部排除并在 excluded 分列；context_digest 覆盖 items+excluded；
- verify 只读复算 closed schema/entry_digest/entry id 公式/来源/history 状态机/冲突组；source 文件被改 -> stale（NF-PMEM-004）；
- 纯 Python；不调用 AI/LLM/provider；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_json_atomic
from .paths import schema_dir

ENTRY_SCHEMA = "nf-project-memory-entry/1"
OPERATION_SCHEMA = "nf-project-memory-operation/1"
CONTEXT_SCHEMA = "nf-project-memory-context/1"
SHOW_SCHEMA = "nf-project-memory-show/1"
LIST_SCHEMA = "nf-project-memory-list/1"
SEARCH_SCHEMA = "nf-project-memory-search/1"
CONFLICT_SCHEMA = "nf-project-memory-conflict-check/1"
VERIFY_SCHEMA = "nf-project-memory-verify/1"
ENTRIES_DIR = "project-memory/entries"
SOURCES_DIR = "project-memory-sources"

ENTRY_ID_RE = re.compile(r"^pme_[0-9a-f]{16}$")
CONFLICT_GROUP_RE = re.compile(r"^pmc_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
SOURCE_PATH_RE = re.compile(r"^project-memory-sources/[A-Za-z0-9._/-]+$")
LINES_POINTER_RE = re.compile(r"^/lines/(0|[1-9][0-9]*)$")
HUMAN_RE = re.compile(r"^human:[^\s].{0,62}$")
STORED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
INPUT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INPUT_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$")

KINDS = ("fact", "term", "decision")
STATUSES = ("accepted", "proposed", "disputed", "stale", "superseded")
ACTIVE_STATUSES = ("accepted", "disputed")
ACTIONS = ("add", "propose", "accept", "conflict", "resolve", "superseded", "expire", "source_stale", "revalidate")
HUMAN_ACTIONS = ("add", "accept", "resolve", "revalidate", "superseded")
SYSTEM_ACTOR = {"conflict": "system:conflict-detection", "expire": "system:refresh", "source_stale": "system:refresh"}
ALLOWED_PAIRS: dict[str, tuple[tuple[Any, Any], ...]] = {
    "add": ((None, "accepted"),),
    "propose": ((None, "proposed"),),
    "accept": (("proposed", "accepted"),),
    "conflict": (("accepted", "disputed"),),
    "resolve": (("accepted", "accepted"), ("disputed", "accepted")),
    "superseded": (("accepted", "superseded"), ("disputed", "superseded")),
    "expire": (("accepted", "stale"),),
    "source_stale": (("accepted", "stale"),),
    "revalidate": (("stale", "accepted"),),
}

MAX_TEXT = 4000
MAX_VALUE = 2000
MAX_KEY = 64
MAX_POINTER = 240
MAX_QUOTE = 1000
MAX_PATH = 240
MAX_REASON = 300
MAX_DETAIL = 300
MAX_NAME = 64
MAX_QUERY = 200
MAX_HISTORY = 4000
HUMAN_RESERVED = {"ai", "bot", "assistant", "auto", "system", "model", "llm", "machine"}

STALE_CODES = {
    "expected_digest_mismatch", "source_missing", "source_digest_mismatch", "source_pointer_not_found",
    "source_quote_not_found", "source_not_text", "source_invalid_json", "source_invalid_utf8", "source_path_invalid",
}
CHECK_KEYS = ("schema", "entry_digest", "entry_id", "history", "source", "conflict", "expected_digest")

SCHEMA_FILES = {
    "entry": "nf-project-memory-entry.schema.json",
    "operation": "nf-project-memory-operation.schema.json",
    "context": "nf-project-memory-context.schema.json",
    "show": "nf-project-memory-show.schema.json",
    "list": "nf-project-memory-list.schema.json",
    "search": "nf-project-memory-search.schema.json",
    "conflict": "nf-project-memory-conflict-check.schema.json",
    "verify": "nf-project-memory-verify.schema.json",
}

_FIX = {
    "NF-PMEM-001": "按 nf memory --help 与 app/schema/project_memory/ closed schema 修正输入：kind=fact|term|decision；key 小写字母开头 [a-z0-9_.-]；--value/--statement 非空；accepted 需要真实本地 source（--source-path project-memory-sources/... --pointer P --quote Q [--digest HEX64]）与具名 human --by；时间戳 ISO8601（支持日期或带时区时间）",
    "NF-PMEM-002": "核对 --root 与条目引用：用 nf memory list / search 查看已有 pme_ id；缺文件从备份恢复；不存在/不可读/坏 JSON 的条目不能继续操作",
    "NF-PMEM-003": "不要手改 project-memory/entries/*.json 或 project-memory-sources/*；用 nf memory verify [ENTRY] 看 issues[].code/path 定位；被改条目/摘要/历史都会被检出；本工具不自动修复或重建",
    "NF-PMEM-004": "记忆条目或来源已 stale：--expect-digest 与当前存储摘要不一致（调用方旧版本）或 source 文件缺失/被改/quote 不符；verify 返回 state=stale exit3，写操作拒绝零写；对过期/来源变更用 nf memory refresh 标 stale，再 nf memory revalidate --by human 重新校验来源后生效",
    "NF-PMEM-005": "状态机/策略拒绝（零写）：仅 proposed 可 accept；仅 accepted 可 refresh 过期标 stale；仅 stale 可 revalidate；resolve 仅 accepted|disputed 且存在同 key 冲突条目；具名 human 与 reason 必填；条目已存在但内容不同不可覆盖",
}

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf memory --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- schema helpers
def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        doc = json.loads((schema_dir() / "project_memory" / SCHEMA_FILES[key]).read_text(encoding="utf-8"))
        v = Draft202012Validator(doc)
        _VALIDATORS[key] = v
    return v


def _epath(err: Any) -> str:
    out = ""
    for part in list(err.absolute_path):
        out += "/" + str(part).replace("~", "~0").replace("/", "~1")
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": "$" + _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


# --------------------------------------------------------------------------- primitive validation
def _text(value: Any, what: str, *, max_len: int, path: str, single_line: bool = False) -> str:
    if not isinstance(value, str):
        _err("NF-PMEM-001", what + " 必须是非空字符串", path=path)
    s = value.strip()
    if not s:
        _err("NF-PMEM-001", what + " 不能为空（拒绝空/纯空白）", path=path)
    if len(s) > max_len:
        _err("NF-PMEM-001", what + " 过长（<=" + str(max_len) + " 字符，实际 " + str(len(s)) + "）", path=path)
    if "\x00" in s:
        _err("NF-PMEM-001", what + " 不得含 NUL", path=path)
    if single_line and any(ch in s for ch in "\r\n"):
        _err("NF-PMEM-001", what + " 必须是单行文本（无换行）", path=path)
    return s


def _norm_human(by: Any, what: str = "--by") -> str:
    if not isinstance(by, str) or not by.strip():
        _err("NF-PMEM-001", what + " 必填：必须具名 human（如 --by alice 或 --by human:alice）", path="$.by")
    raw = by.strip()
    if len(raw) > MAX_NAME + 6:
        _err("NF-PMEM-001", what + " 过长（<=" + str(MAX_NAME) + " 字符）", path="$.by")
    low = raw.lower()
    if low.startswith("human:"):
        name = raw[6:].strip()
    else:
        for prefix in ("ai:", "bot:", "assistant:", "model:", "system:", "machine:", "llm:", "agent:", "auto:"):
            if low.startswith(prefix):
                _err("NF-PMEM-001", what + " 必须是具名人类，拒绝机器身份：" + raw[:40], path="$.by")
        name = raw
    if not name or len(name) > MAX_NAME:
        _err("NF-PMEM-001", what + " 的具名人物为空或过长（1.." + str(MAX_NAME) + "）", path="$.by")
    if any(ord(ch) < 32 for ch in name):
        _err("NF-PMEM-001", what + " 不得含控制字符", path="$.by")
    if name.lower() in HUMAN_RESERVED:
        _err("NF-PMEM-001", what + " 必须是具名人类，拒绝占位名/机器名：" + name, path="$.by")
    out = "human:" + name
    if not HUMAN_RE.match(out):
        _err("NF-PMEM-001", what + " 不是合法具名 human：" + raw[:40], path="$.by")
    return out


def _is_human(v: Any) -> bool:
    return isinstance(v, str) and bool(HUMAN_RE.match(v)) and v[6:].strip().lower() not in HUMAN_RESERVED


def _parse_iso(value: Any, what: str, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _err("NF-PMEM-001", what + " 必须是非空 ISO8601 日期或带时区时间", path=path)
    s = value.strip()
    if len(s) > 40:
        _err("NF-PMEM-001", what + " 过长（<=40）", path=path)
    try:
        if INPUT_DATE_RE.fullmatch(s):
            dt = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        elif INPUT_DT_RE.fullmatch(s):
            dt = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                _err("NF-PMEM-001", what + " 必须带时区（Z 或 +HH:MM）", path=path)
            dt = dt.astimezone(timezone.utc)
        else:
            _err("NF-PMEM-001", what + " 必须是 ISO8601 日期 YYYY-MM-DD 或带时区时间 YYYY-MM-DDTHH:MM:SSZ/+HH:MM", path=path)
    except ValueError:
        _err("NF-PMEM-001", what + " 不是合法 ISO8601 时间：" + s[:40], path=path)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _opt_iso(value: Any, what: str, path: str) -> str | None:
    if value is None:
        return None
    return _parse_iso(value, what, path)


def _is_stored_at(v: Any) -> bool:
    if not isinstance(v, str) or not STORED_AT_RE.fullmatch(v):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
        return True
    except ValueError:
        return False


def _stored_dt(v: str) -> datetime:
    return datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- source resolution
def _json_pointer_get(doc: Any, pointer: str) -> tuple[bool, Any]:
    if pointer == "":
        return True, doc
    cur = doc
    for raw in pointer[1:].split("/"):
        tok = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit() or (len(tok) > 1 and tok[0] == "0"):
                return False, None
            i = int(tok)
            if i >= len(cur):
                return False, None
            cur = cur[i]
        else:
            return False, None
    return True, cur


def _check_source_file(root: Path, source: dict) -> tuple[str, str | None]:
    """解析本地 source：返回 (ok|stale, reason_code|None)。只读。"""
    rel = source.get("path")
    if not isinstance(rel, str) or not SOURCE_PATH_RE.fullmatch(rel) or any(seg in ("", ".", "..") for seg in rel.split("/")):
        return "stale", "source_path_invalid"
    p = root / rel
    try:
        if p.is_symlink():
            return "stale", "source_path_invalid"
        resolved = p.resolve()
        resolved.relative_to(root.resolve())
    except (OSError, ValueError):
        return "stale", "source_path_invalid"
    try:
        if not p.is_file():
            return "stale", "source_missing"
        raw = p.read_bytes()
    except OSError:
        return "stale", "source_missing"
    if not isinstance(source.get("digest"), str) or sha256_hex(raw) != source["digest"]:
        return "stale", "source_digest_mismatch"
    pointer = source.get("pointer")
    quote = source.get("quote")
    if not isinstance(pointer, str) or not isinstance(quote, str):
        return "stale", "source_pointer_not_found"
    if rel.lower().endswith(".json"):
        try:
            doc = loads_strict(raw)
        except Exception:
            return "stale", "source_invalid_json"
        ok, node = _json_pointer_get(doc, pointer)
        if not ok:
            return "stale", "source_pointer_not_found"
        if not isinstance(node, str):
            return "stale", "source_not_text"
        if quote not in node:
            return "stale", "source_quote_not_found"
        return "ok", None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "stale", "source_invalid_utf8"
    m = LINES_POINTER_RE.fullmatch(pointer)
    if not m:
        return "stale", "source_pointer_not_found"
    lines = text.split("\n")
    i = int(m.group(1))
    if i >= len(lines):
        return "stale", "source_pointer_not_found"
    if quote not in lines[i]:
        return "stale", "source_quote_not_found"
    return "ok", None


def _has_source_args(source_args: Any) -> bool:
    if not isinstance(source_args, dict):
        return False
    return any(source_args.get(k) is not None for k in ("path", "pointer", "quote", "digest"))


def _resolve_input_source(root: Path, source_args: Any) -> dict:
    sa = source_args if isinstance(source_args, dict) else {}
    for k in ("path", "pointer", "quote"):
        if sa.get(k) is None:
            _err("NF-PMEM-001", "source 不完整：需要 --source-path/--pointer/--quote（--digest 可选；缺 --digest 按本地文件实际字节 sha256）", path="$.source/"+k)
    path = _text(sa.get("path"), "source.path", max_len=MAX_PATH, path="$.source/path", single_line=True)
    if not SOURCE_PATH_RE.fullmatch(path) or any(seg in ("", ".", "..") for seg in path.split("/")):
        _err("NF-PMEM-001", "source.path 必须是 project-memory-sources/ 下的相对路径（无 ..、无空段；.json/.txt/.md/.markdown）", path="$.source/path")
    pointer = _text(sa.get("pointer"), "source.pointer", max_len=MAX_POINTER, path="$.source/pointer", single_line=True)
    if not pointer.startswith("/") or any(ch in pointer for ch in " \t"):
        _err("NF-PMEM-001", "source.pointer 必须是以 / 开头的 JSON Pointer（文本源为 /lines/<n>，0 基）", path="$.source/pointer")
    quote = _text(sa.get("quote"), "source.quote", max_len=MAX_QUOTE, path="$.source/quote", single_line=True)
    p = root / path
    if p.is_symlink() or not p.is_file():
        _err("NF-PMEM-001", "source.path 不存在或不是普通文件（须为 --root 下真实本地文件）：" + path, path="$.source/path")
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-PMEM-001", "source.path 不可读：" + path + ": " + str(exc)[:160], path="$.source/path")
    actual = sha256_hex(raw)
    given = sa.get("digest")
    if given is None:
        dg = actual
    else:
        if not isinstance(given, str) or not HEX_RE.fullmatch(given):
            _err("NF-PMEM-001", "--digest 必须为 64 位小写 hex", path="$.source/digest")
        if given != actual:
            _err("NF-PMEM-001", "--digest 与本地 source 文件实际 sha256 不符（bad source，拒绝）：" + given + " != " + actual, path="$.source/digest")
        dg = given
    source = {"path": path, "pointer": pointer, "quote": quote, "digest": dg}
    st, reason = _check_source_file(root, source)
    if st != "ok":
        _err("NF-PMEM-001", "source 不可解析（" + str(reason) + "）：pointer/quote 必须能在真实本地 source 中定位（quote 为原文子串）", path="$.source/pointer")
    return source


# --------------------------------------------------------------------------- entry model
def entry_id_for(kind: str, key: str, value: str, statement: str) -> str:
    seed = {"schema": "nf-project-memory-id/1", "kind": kind, "key": key, "value": value, "statement": statement}
    return "pme_" + digest(seed)[:16]


def conflict_group_for(key: str) -> str:
    return "pmc_" + digest({"schema": "nf-project-memory-conflict-id/1", "key": key})[:16]


def _ev(seq: int, at: str, action: str, frm: str | None, to: str, by: str | None, detail: str | None = None) -> dict:
    return {"seq": seq, "at": at, "action": action, "from": frm, "to": to, "by": by, "detail": detail}


def _seal_entry(doc: dict) -> dict:
    doc["entry_digest"] = digest({k: v for k, v in doc.items() if k != "entry_digest"})
    iss = _schema_issues("entry", doc)
    if iss:  # pragma: no cover - engine guard
        _err("NF-PMEM-001", "条目自检 closed schema 失败：" + iss[0]["path"] + " " + iss[0]["reason"], path=iss[0]["path"])
    return doc


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _entry_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if ENTRY_ID_RE.fullmatch(s):
        return root / ENTRIES_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.exists():
            p = cand
    return p


def _load_entry(root: Path, ref: Any) -> tuple[Path, Any, str]:
    p = _entry_path(root, ref)
    if not p.is_file():
        _err("NF-PMEM-002", "记忆条目不存在或不是普通文件：" + str(p) + "（可用 nf memory list 查看已有 pme_ id）", path=str(ref))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-PMEM-002", "记忆条目不可读：" + str(p) + ": " + str(exc), path=str(ref))
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-PMEM-002", "记忆条目不是合法严格 JSON（可能被改/坏文件）：" + str(exc)[:200], path=str(ref))
    rel = _rel_inside(root, p) or str(p.resolve())
    return p, doc, rel


def _scan(root: Path) -> list[dict]:
    base = root / ENTRIES_DIR
    out: list[dict] = []
    if base.is_symlink() or not base.is_dir():
        return out
    for p in sorted(base.glob("*.json")):
        rel = ENTRIES_DIR + "/" + p.name
        rec: dict = {"path": p, "rel": rel, "doc": None, "error": None}
        if p.is_symlink() or not p.is_file():
            rec["error"] = "not_regular"
        else:
            try:
                raw = p.read_bytes()
            except OSError as exc:
                rec["error"] = "unreadable: " + str(exc)[:100]
            else:
                try:
                    doc = loads_strict(raw)
                except (JsonParseError, CanonicalError, ValueError) as exc:
                    rec["error"] = "bad_json: " + str(exc)[:120]
                else:
                    if isinstance(doc, dict):
                        rec["doc"] = doc
                    else:
                        rec["error"] = "not_object"
        out.append(rec)
    return out


def _write_entry(root: Path, rel: str, doc: dict) -> None:
    _seal_entry(doc)
    path = root / rel
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, doc, canonical=True)
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-PMEM-003", "写入记忆条目失败：" + str(exc)[:160], path=rel)
    if raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-PMEM-003", "记忆条目写入后字节/canonical 自检不符：" + rel, path=rel)


# --------------------------------------------------------------------------- integrity verification
def _verify_doc(root: Path, doc: Any, rel: str) -> tuple[list[dict], dict]:
    issues: list[dict] = []
    checks = {"schema": True, "entry_digest": True, "entry_id": True, "history": True, "source": True, "conflict": True}

    def add(cat: str, code: str, path: str, reason: str) -> None:
        issues.append({"code": code, "path": path, "reason": reason[:300]})
        if cat in checks:
            checks[cat] = False

    if not isinstance(doc, dict):
        add("schema", "schema_invalid", "$", "条目顶层必须是 JSON 对象")
        return issues, checks
    for it in _schema_issues("entry", doc):
        add("schema", it["code"], it["path"], it["reason"])
    # entry_digest
    if isinstance(doc.get("entry_digest"), str):
        try:
            calc = digest({k: v for k, v in doc.items() if k != "entry_digest"})
        except (CanonicalError, TypeError, ValueError):
            calc = None
        if calc != doc["entry_digest"]:
            add("entry_digest", "entry_digest_mismatch", "$.entry_digest", "entry_digest 复算不符（内容被改）")
    else:
        add("entry_digest", "entry_digest_mismatch", "$.entry_digest", "entry_digest 缺失或非字符串")
    # entry id
    if all(isinstance(doc.get(k), str) for k in ("kind", "key", "value", "statement")):
        exp = entry_id_for(doc["kind"], doc["key"], doc["value"], doc["statement"])
        if doc.get("id") != exp:
            add("entry_id", "entry_id_mismatch", "$.id", "id 与条目种子公式不符（期望 " + exp + "）")
    else:
        add("entry_id", "entry_id_mismatch", "$.id", "缺少计算 id 所需的 kind/key/value/statement")
    if rel.startswith(ENTRIES_DIR + "/") and rel.endswith(".json"):
        stem = rel[len(ENTRIES_DIR) + 1:-5]
        if doc.get("id") != stem:
            add("entry_id", "id_filename_mismatch", "$.id", "文件名与条目 id 不符：" + stem)
    # validity range
    vf = doc.get("valid_from")
    vu = doc.get("valid_until")
    if isinstance(vf, str) and isinstance(vu, str) and _is_stored_at(vf) and _is_stored_at(vu) and _stored_dt(vf) > _stored_dt(vu):
        add("schema", "validity_range_invalid", "$.valid_until", "valid_from 必须 <= valid_until")
    # history
    hist = doc.get("history")
    if not isinstance(hist, list) or not hist:
        add("history", "history_invalid", "$.history", "history 必须是非空数组")
        hist = []
    elif len(hist) > MAX_HISTORY:
        add("history", "history_too_long", "$.history", "history 超过上限 " + str(MAX_HISTORY))
    prev: Any = None
    accept_event: dict | None = None
    hist_ok = True
    for i, ev in enumerate(hist):
        ptr = "$.history[" + str(i) + "]"
        if not isinstance(ev, dict) or set(ev) != {"seq", "at", "action", "from", "to", "by", "detail"}:
            add("history", "history_shape_invalid", ptr, "history 项必须为 {seq,at,action,from,to,by,detail}")
            hist_ok = False
            continue
        if ev.get("seq") != i + 1:
            add("history", "history_seq_mismatch", ptr + "/seq", "history seq 必须从 1 连续递增")
        if not _is_stored_at(ev.get("at")):
            add("history", "history_at_invalid", ptr + "/at", "history.at 必须是规范 UTC 时间 YYYY-MM-DDTHH:MM:SSZ")
        act = ev.get("action")
        frm = ev.get("from")
        to = ev.get("to")
        by = ev.get("by")
        detail = ev.get("detail")
        if act not in ACTIONS:
            add("history", "history_action_invalid", ptr + "/action", "未知 history action：" + str(act)[:40])
            hist_ok = False
            prev = to
            continue
        if i == 0 and frm is not None:
            add("history", "history_from_mismatch", ptr + "/from", "首条 history.from 必须为 null")
        if i > 0 and frm != prev:
            add("history", "history_chain_mismatch", ptr + "/from", "history.from 必须等于上一条 to")
        if (frm, to) not in ALLOWED_PAIRS[act]:
            add("history", "history_transition_invalid", ptr, "非法状态转移：" + str(act) + " " + str(frm) + " -> " + str(to))
        if act in HUMAN_ACTIONS:
            if not _is_human(by):
                add("history", "history_by_not_human", ptr + "/by", act + " 必须由具名 human 给出（human:<name>）")
        elif act in SYSTEM_ACTOR:
            if by != SYSTEM_ACTOR[act]:
                add("history", "history_by_invalid", ptr + "/by", act + " 的 by 必须为 " + SYSTEM_ACTOR[act])
        elif act == "propose":
            if by is not None and not _is_human(by):
                add("history", "history_by_invalid", ptr + "/by", "propose.by 必须为 null 或具名 human")
        if detail is not None and (not isinstance(detail, str) or len(detail) > 500):
            add("history", "history_detail_invalid", ptr + "/detail", "history.detail 必须为 null 或 <=500 字符串")
        if act in ("add", "accept") and to == "accepted" and accept_event is None:
            accept_event = ev
        prev = to
    status = doc.get("status")
    ab = doc.get("accepted_by")
    aa = doc.get("accepted_at")
    if prev is not None and prev != status:
        add("history", "history_status_mismatch", "$.status", "末条 history.to 必须等于 entry.status")
    if status == "proposed":
        if ab is not None or aa is not None:
            add("history", "accepted_fields_mismatch", "$.accepted_by", "proposed 不得带 accepted_by/accepted_at")
    elif status in ("accepted", "disputed", "stale", "superseded"):
        if not _is_human(ab):
            add("history", "accepted_by_not_human", "$.accepted_by", "accepted/disputed/stale/superseded 必须带具名 human accepted_by")
        if not _is_stored_at(aa):
            add("history", "accepted_at_invalid", "$.accepted_at", "accepted_at 必须是规范 UTC 时间")
        if accept_event is None:
            add("history", "accept_event_missing", "$.history", "缺少 add/accept -> accepted 事件")
        elif accept_event.get("by") != ab or accept_event.get("at") != aa:
            add("history", "accepted_fields_mismatch", "$.accepted_by", "accepted_by/accepted_at 与首次接受事件不一致")
    # conflict_group consistency
    cg = doc.get("conflict_group")
    last = hist[-1] if hist and isinstance(hist[-1], dict) else None
    if status == "disputed":
        if not isinstance(cg, str) or not CONFLICT_GROUP_RE.fullmatch(cg):
            add("conflict", "conflict_group_missing", "$.conflict_group", "disputed 必须带 pmc_<16hex> conflict_group")
        elif isinstance(doc.get("key"), str) and cg != conflict_group_for(doc["key"]):
            add("conflict", "conflict_group_mismatch", "$.conflict_group", "conflict_group 必须等于由 key 派生的 pmc_ 组 id")
        if last is not None and last.get("action") != "conflict":
            add("conflict", "conflict_history_mismatch", "$.history", "disputed 的末条 history 必须是 conflict")
        if last is not None and isinstance(cg, str) and last.get("detail") != cg:
            add("conflict", "conflict_group_mismatch", "$.conflict_group", "末条 conflict history.detail 必须等于 conflict_group")
    elif status == "accepted":
        if cg is not None:
            add("conflict", "conflict_group_mismatch", "$.conflict_group", "accepted 的 conflict_group 必须为 null")
    elif status == "stale":
        if cg is not None:
            add("conflict", "conflict_group_mismatch", "$.conflict_group", "stale 的 conflict_group 必须为 null")
        if last is not None and last.get("action") not in ("expire", "source_stale"):
            add("history", "history_status_mismatch", "$.history", "stale 的末条 history 必须是 expire/source_stale")
    elif status == "superseded":
        if last is not None and last.get("action") != "superseded":
            add("history", "history_status_mismatch", "$.history", "superseded 的末条 history 必须是 superseded")
    elif status == "proposed":
        if cg is not None:
            add("conflict", "conflict_group_mismatch", "$.conflict_group", "proposed 的 conflict_group 必须为 null")
    # supersedes
    sup = doc.get("supersedes")
    if isinstance(sup, list):
        if len(set(x for x in sup if isinstance(x, str))) != len(sup):
            add("conflict", "supersedes_invalid", "$.supersedes", "supersedes 不得有重复")
        if doc.get("id") in sup:
            add("conflict", "supersedes_invalid", "$.supersedes", "条目不能 supersede 自己")
    # source resolution (only for entries claiming current accepted/disputed facts)
    src = doc.get("source")
    if status in ACTIVE_STATUSES:
        if isinstance(src, dict):
            st, reason = _check_source_file(root, src)
            if st != "ok":
                add("source", str(reason or "source_unresolved"), "$.source", "source 不可解析（" + str(reason) + "）：本地文件缺失/摘要不符/pointer 或 quote 不符")
        else:
            add("source", "source_missing", "$.source", "accepted/disputed 条目必须有可解析的真实本地 source")
    return issues, checks


def _summary_from_docs(docs: list[Any]) -> dict:
    s = {"entries": 0, "accepted": 0, "proposed": 0, "disputed": 0, "stale": 0, "superseded": 0, "issues": 0}
    for d in docs:
        s["entries"] += 1
        if isinstance(d, dict) and d.get("status") in STATUSES:
            s[d["status"]] += 1
    return s


def _build_report(scope: str, target: str, target_digest: str, issues: list[dict], checks: dict, summary: dict) -> dict:
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    stale = sum(1 for i in issues if i["code"] in STALE_CODES)
    state = "invalid" if hard else ("stale" if stale else "valid")
    summary = dict(summary)
    summary["issues"] = len(issues)
    rep: dict = {
        "schema": VERIFY_SCHEMA,
        "scope": scope,
        "target": target,
        "target_digest": target_digest,
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "summary": summary,
        "counts": {"errors": hard, "stale": stale},
        "checks": checks,
        "issues": issues,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def _verify_entry_doc(root: Path, doc: Any, rel: str, expect_digest: Any = None) -> dict:
    exp = None
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest):
            _err("NF-PMEM-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
        exp = expect_digest
    issues, checks = _verify_doc(root, doc, rel)
    checks["expected_digest"] = True
    target_digest = doc.get("entry_digest") if isinstance(doc, dict) and isinstance(doc.get("entry_digest"), str) else ""
    if exp is not None and exp != target_digest:
        issues = [{"code": "expected_digest_mismatch", "path": "$", "reason": "--expect-digest 与当前存储 entry_digest 不一致（调用方旧版本，stale）"}]
        checks = {k: True for k in CHECK_KEYS}
        checks["expected_digest"] = False
    return _build_report("entry", rel, target_digest, issues, checks, _summary_from_docs([doc]))


def _store_digest(recs: list[dict]) -> str:
    rows = []
    for rec in recs:
        doc = rec["doc"]
        rows.append({"path": rec["rel"], "entry_digest": doc.get("entry_digest") if isinstance(doc, dict) and isinstance(doc.get("entry_digest"), str) else ""})
    return digest(rows)


def _verify_store(root: Path, expect_digest: Any = None) -> dict:
    exp = None
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest):
            _err("NF-PMEM-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
        exp = expect_digest
    recs = _scan(root)
    issues: list[dict] = []
    checks = {k: True for k in CHECK_KEYS}
    docs: list[Any] = []
    for rec in recs:
        if rec["error"]:
            checks["schema"] = False
            issues.append({"code": "json_invalid", "path": rec["rel"], "reason": "条目文件不可读/非合法严格 JSON：" + str(rec["error"])[:200]})
            docs.append(None)
            continue
        doc = rec["doc"]
        docs.append(doc)
        di, dc = _verify_doc(root, doc, rec["rel"])
        for it in di:
            issues.append({"code": it["code"], "path": rec["rel"] + "#" + it["path"], "reason": it["reason"]})
        for k, v in dc.items():
            checks[k] = checks[k] and v
    groups: dict[str, list[tuple[dict, str]]] = {}
    for rec in recs:
        doc = rec["doc"]
        if isinstance(doc, dict) and doc.get("status") in ACTIVE_STATUSES and isinstance(doc.get("key"), str):
            groups.setdefault(doc["key"], []).append((doc, rec["rel"]))
    for key, members in sorted(groups.items()):
        vals = {d.get("value") for d, _ in members if isinstance(d.get("value"), str)}
        expected = conflict_group_for(key)
        flagged = all(d.get("status") == "disputed" and d.get("conflict_group") == expected for d, _ in members)
        if len(vals) > 1 and not flagged:
            checks["conflict"] = False
            issues.append({
                "code": "conflict_not_flagged",
                "path": ENTRIES_DIR + "/#key=" + key,
                "reason": "同 key 存在 " + str(len(vals)) + " 个不同值的 accepted/disputed 条目但未标 disputed：" + ", ".join(sorted(str(d.get("id") or "?") for d, _ in members)),
            })
    target_digest = _store_digest(recs)
    summary = _summary_from_docs(docs)
    checks["expected_digest"] = True
    if exp is not None and exp != target_digest:
        issues = [{"code": "expected_digest_mismatch", "path": "$", "reason": "--expect-digest 与当前存储 store_digest 不一致（调用方旧版本，stale）"}]
        checks = {k: True for k in CHECK_KEYS}
        checks["expected_digest"] = False
    return _build_report("store", str(root), target_digest, issues, checks, summary)


def _precheck_not_invalid(root: Path) -> None:
    rep = _verify_store(root)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PMEM-003", "记忆存储完整性校验失败（invalid），拒绝写入零写：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=rep)


# --------------------------------------------------------------------------- evidence & rendering
def _entry_line(e: dict) -> str:
    src = e.get("source")
    src_s = "source=" + str(src.get("path")) + "#" + str(src.get("pointer")) if isinstance(src, dict) else "source=null"
    return "- " + str(e.get("id")) + " [" + str(e.get("kind")) + "] " + str(e.get("key")) + " = " + str(e.get("value")) + " (" + str(e.get("status")) + ") " + src_s


def render_operation(res: dict) -> str:
    lines = ["memory " + str(res.get("action")) + "：" + str(len(res.get("changed") or [])) + " 条变更" + ("（幂等已存在）" if res.get("already") else "")]
    for c in res.get("changed") or []:
        lines.append("- " + str(c.get("id")) + " " + str(c.get("from")) + " -> " + str(c.get("to")) + " (" + str(c.get("entry_digest"))[:12] + ")")
    for e in res.get("entries") or []:
        lines.append(_entry_line(e))
    return "\n".join(lines)


def render_verify(rep: dict) -> str:
    lines = ["memory verify " + str(rep.get("scope")) + " " + str(rep.get("target")) + "：state=" + str(rep.get("state")) + " issues=" + str(len(rep.get("issues") or []))]
    for it in (rep.get("issues") or [])[:20]:
        lines.append("- " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    lines.append("target_digest=" + str(rep.get("target_digest")) + " verify_digest=" + str(rep.get("verify_digest")))
    return "\n".join(lines)


def render_show(res: dict) -> str:
    return "memory show " + str(res.get("entry_path")) + "：state=" + str(res.get("state")) + "\n" + _entry_line(res.get("entry") or {})


def render_list(res: dict) -> str:
    lines = ["memory list：共 " + str(res.get("count")) + "/" + str(res.get("total")) + " 条"]
    for r in res.get("entries") or []:
        lines.append("- " + str(r.get("id")) + " [" + str(r.get("kind")) + "] " + str(r.get("key")) + " = " + str(r.get("value")) + " (" + str(r.get("status")) + ", " + str(r.get("state")) + ")")
    return "\n".join(lines)


def render_search(res: dict) -> str:
    lines = ["memory search " + repr(res.get("query")) + "：命中 " + str(res.get("count")) + " 条"]
    for r in res.get("results") or []:
        lines.append("- " + str(r.get("id")) + " [" + str(r.get("kind")) + "] " + str(r.get("key")) + " = " + str(r.get("value")) + " (" + str(r.get("status")) + ") score=" + str(r.get("score")))
    return "\n".join(lines)


def render_conflict(res: dict) -> str:
    lines = ["memory conflict-check：clean=" + str(bool(res.get("clean"))) + " conflicts=" + str(len(res.get("conflicts") or [])) + " invalid=" + str(res.get("invalid"))]
    for c in res.get("conflicts") or []:
        lines.append("- key=" + str(c.get("key")) + " group=" + str(c.get("conflict_group")) + " values=" + str(c.get("values")) + " ids=" + str(c.get("entry_ids")) + " flagged=" + str(bool(c.get("flagged"))))
    return "\n".join(lines)


def render_context(ctx: dict) -> str:
    lines = ["memory context as_of=" + str(ctx.get("as_of")) + "：facts=" + str(len(ctx.get("items") or [])) + " context_digest=" + str(ctx.get("context_digest"))]
    for it in ctx.get("items") or []:
        lines.append(_entry_line(it) + " valid_from=" + str(it.get("valid_from")) + " valid_until=" + str(it.get("valid_until")))
    counts = ctx.get("counts") or {}
    lines.append("excluded: " + ", ".join(k + "=" + str(v) for k, v in counts.items() if k != "included"))
    return "\n".join(lines)


# --------------------------------------------------------------------------- reads
def verify(root: Path, ref: Any = None, *, expect_digest: Any = None) -> dict:
    if ref is None:
        rep = _verify_store(root, expect_digest)
        rep["human"] = render_verify(rep)
        return rep
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-PMEM-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    p = _entry_path(root, ref)
    if not p.is_file():
        _err("NF-PMEM-002", "记忆条目不存在或不是普通文件：" + str(p), path=str(ref))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-PMEM-002", "记忆条目不可读：" + str(p) + ": " + str(exc)[:160], path=str(ref))
    rel = _rel_inside(root, p) or str(p.resolve())
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        issues = [{"code": "json_invalid", "path": rel, "reason": "条目文件不是合法严格 JSON：" + str(exc)[:200]}]
        checks = {k: True for k in CHECK_KEYS}
        checks["schema"] = False
        checks["expected_digest"] = False
        rep = _build_report("entry", rel, "", issues, checks, _summary_from_docs([None]))
        rep["human"] = render_verify(rep)
        return rep
    rep = _verify_entry_doc(root, doc, rel, expect_digest)
    rep["human"] = render_verify(rep)
    return rep


def show(root: Path, ref: Any) -> dict:
    _p, doc, rel = _load_entry(root, ref)
    rep = _verify_entry_doc(root, doc, rel, None)
    res = {
        "schema": SHOW_SCHEMA,
        "state": rep["state"],
        "valid": rep["valid"],
        "stale": rep["stale"],
        "entry_path": rel,
        "entry": doc,
        "issues": rep["issues"],
        "checks": rep["checks"],
        "verify_digest": rep["verify_digest"],
    }
    res["human"] = render_show(res)
    return res


def _row(root: Path, rec: dict) -> tuple[dict, str]:
    if rec["error"]:
        stem = rec["path"].stem if rec["path"].name.endswith(".json") else ""
        return {"id": "", "entry_path": rec["rel"], "kind": None, "key": None, "value": None, "statement": None, "status": None,
                "valid_from": None, "valid_until": None, "accepted_by": None, "conflict_group": None, "state": "invalid", "issues_count": 1, "_stem": stem}, "invalid"
    doc = rec["doc"]
    issues, _checks = _verify_doc(root, doc, rec["rel"])
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    state = "invalid" if hard else ("stale" if issues else "valid")
    row = {
        "id": doc.get("id") if isinstance(doc.get("id"), str) else "",
        "entry_path": rec["rel"],
        "kind": doc.get("kind") if isinstance(doc.get("kind"), str) else None,
        "key": doc.get("key") if isinstance(doc.get("key"), str) else None,
        "value": doc.get("value") if isinstance(doc.get("value"), str) else None,
        "statement": doc.get("statement") if isinstance(doc.get("statement"), str) else None,
        "status": doc.get("status") if isinstance(doc.get("status"), str) else None,
        "valid_from": doc.get("valid_from") if isinstance(doc.get("valid_from"), str) else None,
        "valid_until": doc.get("valid_until") if isinstance(doc.get("valid_until"), str) else None,
        "accepted_by": doc.get("accepted_by") if isinstance(doc.get("accepted_by"), str) else None,
        "conflict_group": doc.get("conflict_group") if isinstance(doc.get("conflict_group"), str) else None,
        "state": state,
        "issues_count": len(issues),
        "_stem": rec["path"].stem,
    }
    return row, state


def list_entries(root: Path, *, kind: Any = None, status: Any = None, key: Any = None) -> dict:
    fkind = _filter_value(kind, "kind", KINDS)
    fstatus = _filter_value(status, "status", STATUSES)
    fkey = None
    if key is not None:
        fkey = _text(key, "--key", max_len=MAX_KEY, path="$.key", single_line=True)
    recs = _scan(root)
    rows: list[dict] = []
    summary = {"accepted": 0, "proposed": 0, "disputed": 0, "stale": 0, "superseded": 0, "valid": 0, "invalid": 0}
    for rec in recs:
        row, _state = _row(root, rec)
        if row["state"] == "invalid":
            summary["invalid"] += 1
        elif row["state"] == "valid":
            summary["valid"] += 1
        st = row.get("status")
        if st in STATUSES:
            summary[st] += 1
        if fkind is not None and row.get("kind") != fkind:
            continue
        if fstatus is not None and row.get("status") != fstatus:
            continue
        if fkey is not None and row.get("key") != fkey:
            continue
        row = {k: v for k, v in row.items() if not k.startswith("_")}
        rows.append(row)
    res = {"schema": LIST_SCHEMA, "count": len(rows), "total": len(recs), "entries": rows, "summary": summary,
           "filters": {"kind": fkind, "status": fstatus, "key": fkey}}
    res["human"] = render_list(res)
    return res


def _filter_value(value: Any, what: str, allowed: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        _err("NF-PMEM-001", "--" + what + " 必须是 " + "|".join(allowed) + " 之一", path="$." + what)
    return value


def search_entries(root: Path, query: Any, *, kind: Any = None, status: Any = None, key: Any = None) -> dict:
    q = _text(query, "QUERY", max_len=MAX_QUERY, path="$.query")
    ql = q.lower()
    fkind = _filter_value(kind, "kind", KINDS)
    fstatus = _filter_value(status, "status", STATUSES)
    fkey = _text(key, "--key", max_len=MAX_KEY, path="$.key", single_line=True) if key is not None else None
    recs = _scan(root)
    results: list[dict] = []
    for rec in recs:
        row, _state = _row(root, rec)
        if fkind is not None and row.get("kind") != fkind:
            continue
        if fstatus is not None and row.get("status") != fstatus:
            continue
        if fkey is not None and row.get("key") != fkey:
            continue
        k = (row.get("key") or "").lower()
        val = (row.get("value") or "").lower()
        stmt = (row.get("statement") or "").lower()
        ident = (row.get("id") or "").lower()
        path_l = (row.get("entry_path") or "").lower()
        score = 0
        if k == ql:
            score = max(score, 4)
        elif ql in k:
            score = max(score, 3)
        if ql in val:
            score = max(score, 2)
        if ql in stmt or ql in ident:
            score = max(score, 1)
        if row["state"] == "invalid" and ql in path_l:
            score = max(score, 1)
        if score <= 0:
            continue
        results.append({
            "id": row.get("id") or "", "entry_path": row.get("entry_path") or "", "kind": row.get("kind"),
            "key": row.get("key"), "value": row.get("value"), "statement": row.get("statement"),
            "status": row.get("status"), "score": score, "state": row["state"], "issues_count": row["issues_count"],
        })
    results.sort(key=lambda r: (-r["score"], r["entry_path"]))
    res = {"schema": SEARCH_SCHEMA, "query": q, "filters": {"kind": fkind, "status": fstatus, "key": fkey},
           "count": len(results), "total": len(recs), "results": results}
    res["human"] = render_search(res)
    return res


def conflict_check(root: Path) -> dict:
    recs = _scan(root)
    invalid = 0
    groups: dict[str, list[tuple[dict, str]]] = {}
    for rec in recs:
        if rec["error"]:
            invalid += 1
            continue
        doc = rec["doc"]
        if doc.get("status") in ACTIVE_STATUSES and isinstance(doc.get("key"), str):
            groups.setdefault(doc["key"], []).append((doc, rec["rel"]))
    conflicts: list[dict] = []
    for key, members in sorted(groups.items()):
        vals = sorted({d.get("value") for d, _ in members if isinstance(d.get("value"), str)})
        if len(vals) <= 1:
            continue
        ids = sorted(d.get("id") or "" for d, _ in members)
        groups_seen = {d.get("conflict_group") for d, _ in members if isinstance(d.get("conflict_group"), str)}
        all_disputed = all(d.get("status") == "disputed" for d, _ in members)
        expected = conflict_group_for(key)
        flagged = all_disputed and groups_seen == {expected}
        conflicts.append({"key": key, "conflict_group": expected if flagged else (next(iter(groups_seen)) if len(groups_seen) == 1 else None),
                          "entry_ids": ids, "values": vals, "flagged": flagged})
    flagged_n = sum(1 for c in conflicts if c["flagged"])
    res = {"schema": CONFLICT_SCHEMA, "clean": not conflicts and invalid == 0, "scanned": len(recs), "invalid": invalid,
           "conflicts": conflicts, "counts": {"conflicts": len(conflicts), "flagged": flagged_n, "unflagged": len(conflicts) - flagged_n, "invalid": invalid}}
    res["human"] = render_conflict(res)
    return res


def context(root: Path, as_of: Any = None) -> dict:
    as_of_s = now_iso() if as_of is None else _parse_iso(as_of, "--as-of", "$.as_of")
    rep = _verify_store(root)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PMEM-003", "记忆存储完整性校验失败（invalid），拒绝生成上下文（fail-closed）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=rep)
    recs = _scan(root)
    items: list[dict] = []
    excluded: dict[str, list[dict]] = {"proposed": [], "disputed": [], "stale": [], "superseded": [], "not_yet_valid": [], "expired": []}
    cutoff = _stored_dt(as_of_s)

    def ref(doc: dict, reason: str | None = None) -> dict:
        r = {"id": doc.get("id") if isinstance(doc.get("id"), str) else "", "kind": doc.get("kind") if isinstance(doc.get("kind"), str) else None,
             "key": doc.get("key") if isinstance(doc.get("key"), str) else None, "value": doc.get("value") if isinstance(doc.get("value"), str) else None,
             "status": doc.get("status") if isinstance(doc.get("status"), str) else None, "entry_digest": doc.get("entry_digest") if isinstance(doc.get("entry_digest"), str) else None}
        if reason is not None:
            r["reason"] = reason
        return r

    for rec in recs:
        doc = rec["doc"]
        st = doc.get("status")
        if st == "proposed":
            excluded["proposed"].append(ref(doc, "proposed_not_a_fact"))
        elif st == "disputed":
            excluded["disputed"].append(ref(doc, "conflict_unresolved"))
        elif st == "stale":
            excluded["stale"].append(ref(doc, "status_stale"))
        elif st == "superseded":
            excluded["superseded"].append(ref(doc, "superseded"))
        elif st == "accepted":
            src = doc.get("source")
            st_src, reason = _check_source_file(root, src) if isinstance(src, dict) else ("stale", "source_missing")
            if st_src != "ok":
                excluded["stale"].append(ref(doc, str(reason or "source_unresolved")))
                continue
            vf = doc.get("valid_from")
            vu = doc.get("valid_until")
            if isinstance(vf, str) and cutoff < _stored_dt(vf):
                excluded["not_yet_valid"].append(ref(doc, "before_valid_from"))
                continue
            if isinstance(vu, str) and cutoff > _stored_dt(vu):
                excluded["expired"].append(ref(doc, "after_valid_until"))
                continue
            items.append({
                "id": doc.get("id"), "kind": doc.get("kind"), "key": doc.get("key"), "value": doc.get("value"), "statement": doc.get("statement"),
                "status": "accepted", "source": src, "valid_from": vf, "valid_until": vu,
                "accepted_by": doc.get("accepted_by"), "accepted_at": doc.get("accepted_at"), "entry_digest": doc.get("entry_digest"),
            })
    order = {"fact": 0, "term": 1, "decision": 2}
    items.sort(key=lambda i: (order.get(str(i.get("kind")), 9), str(i.get("key")), str(i.get("id"))))
    for k in excluded:
        excluded[k].sort(key=lambda r: str(r.get("id")))
    counts = {"included": len(items), "proposed": len(excluded["proposed"]), "disputed": len(excluded["disputed"]), "stale": len(excluded["stale"]),
              "superseded": len(excluded["superseded"]), "not_yet_valid": len(excluded["not_yet_valid"]), "expired": len(excluded["expired"])}
    ctx_digest = digest({"schema": CONTEXT_SCHEMA, "as_of": as_of_s, "items": items, "excluded": excluded})
    res = {"schema": CONTEXT_SCHEMA, "as_of": as_of_s, "items": items, "excluded": excluded, "counts": counts, "context_digest": ctx_digest}
    res["human"] = render_context(res)
    return res


# --------------------------------------------------------------------------- writes
def _op(action: str, written: bool, already: bool, changed: list[dict], entries: list[dict], entry_id: str | None, conflict_group: str | None) -> dict:
    res = {"schema": OPERATION_SCHEMA, "action": action, "written": written, "already": already, "changed": changed, "entries": entries,
           "entry_id": entry_id, "conflict_group": conflict_group}
    res["human"] = render_operation(res)
    return res


def _change(doc: dict, rel: str, frm: str | None, to: str | None) -> dict:
    return {"id": doc.get("id") if isinstance(doc.get("id"), str) else "", "entry_path": rel, "from": frm, "to": to,
            "entry_digest": doc.get("entry_digest") if isinstance(doc.get("entry_digest"), str) else ""}


def _append_ev(doc: dict, at: str, action: str, frm: str | None, to: str, by: str | None, detail: str | None = None) -> None:
    hist = doc.get("history")
    if not isinstance(hist, list):
        hist = []
        doc["history"] = hist
    if len(hist) >= MAX_HISTORY:
        _err("NF-PMEM-005", "history 达上限 " + str(MAX_HISTORY) + " 条，拒绝继续追加（零写）", path="$.history")
    hist.append(_ev(len(hist) + 1, at, action, frm, to, by, detail))


def _flag_conflicts(root: Path, key: str, at: str) -> list[tuple[dict, str, str]]:
    """同 key 的 accepted/disputed 条目有 >1 个不同 value -> 全部 disputed + 同一 conflict_group。返回 [(doc, rel, from_status)]。"""
    members = []
    for rec in _scan(root):
        doc = rec["doc"]
        if isinstance(doc, dict) and doc.get("key") == key and doc.get("status") in ACTIVE_STATUSES:
            members.append((doc, rec["rel"]))
    if len({d.get("value") for d, _ in members}) <= 1:
        return []
    group = conflict_group_for(key)
    changed: list[tuple[dict, str, str]] = []
    for doc, rel in members:
        if doc.get("status") == "disputed" and doc.get("conflict_group") == group:
            continue
        frm = doc.get("status")
        doc["status"] = "disputed"
        doc["conflict_group"] = group
        _append_ev(doc, at, "conflict", frm, "disputed", SYSTEM_ACTOR["conflict"], group)
        _write_entry(root, rel, doc)
        changed.append((doc, rel, frm))
    return changed


def _core_equal(existing: dict, new: dict) -> bool:
    keys = ("schema", "id", "kind", "key", "value", "statement", "source", "valid_from", "valid_until", "accepted_by", "accepted_at")
    return all(existing.get(k) == new.get(k) for k in keys)


def _source_args(source_args: Any) -> dict:
    sa = source_args if isinstance(source_args, dict) else {}
    return {k: sa.get(k) for k in ("path", "pointer", "quote", "digest")}


def add(root: Path, kind: Any, key: Any, value: Any, statement: Any, source_args: Any, by: Any, *, at: Any = None,
        valid_from: Any = None, valid_until: Any = None) -> dict:
    if not isinstance(kind, str) or kind not in KINDS:
        _err("NF-PMEM-001", "kind 必须是 fact|term|decision 之一", path="$.kind")
    k = _valid_key(key)
    v = _text(value, "--value", max_len=MAX_VALUE, path="$.value")
    stmt = _text(statement, "--statement", max_len=MAX_TEXT, path="$.statement")
    if not _has_source_args(source_args):
        _err("NF-PMEM-001", "add 接受为 accepted 必须给真实本地 source：--source-path/--pointer/--quote（--digest 可选，给则须与文件 sha256 一致）", path="$.source")
    src = _resolve_input_source(root, source_args)
    who = _norm_human(by)
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    vf = _opt_iso(valid_from, "--valid-from", "$.valid_from")
    vu = _opt_iso(valid_until, "--valid-until", "$.valid_until")
    _check_range(vf, vu)
    eid = entry_id_for(kind, k, v, stmt)
    entry = {
        "schema": ENTRY_SCHEMA, "id": eid, "kind": kind, "key": k, "value": v, "statement": stmt, "status": "accepted",
        "source": src, "valid_from": vf, "valid_until": vu, "accepted_by": who, "accepted_at": at_s,
        "supersedes": [], "conflict_group": None, "history": [_ev(1, at_s, "add", None, "accepted", who, None)], "entry_digest": "",
    }
    _seal_entry(entry)
    _precheck_not_invalid(root)
    rel = ENTRIES_DIR + "/" + eid + ".json"
    path = root / rel
    if path.exists():
        _p, existing, _r = _load_entry(root, eid)
        if isinstance(existing, dict) and _core_equal(existing, entry):
            return _op("add", False, True, [], [existing], eid, existing.get("conflict_group") if isinstance(existing.get("conflict_group"), str) else None)
        _err("NF-PMEM-005", "同 id 的条目已存在且内容不同（同 kind/key/value/statement）：不覆盖；改内容请用 propose 新条目或 resolve/revalidate", path=rel)
    _write_entry(root, rel, entry)
    flag = _flag_conflicts(root, k, at_s)
    merged: dict[str, dict] = {eid: {"doc": entry, "rel": rel, "from": None}}
    for doc, r, frm in flag:
        merged[doc["id"]] = {"doc": doc, "rel": r, "from": None if doc["id"] == eid else frm}
    order = [eid] + [m for m in merged if m != eid]
    changed = [_change(merged[i]["doc"], merged[i]["rel"], merged[i]["from"], merged[i]["doc"]["status"]) for i in order if i in merged]
    entries = [merged[i]["doc"] for i in order if i in merged]
    cg = merged[eid]["doc"].get("conflict_group") if merged[eid]["doc"].get("status") == "disputed" else None
    return _op("add", True, False, changed, entries, eid, cg)


def _valid_key(key: Any) -> str:
    if not isinstance(key, str) or not KEY_RE.fullmatch(key.strip()):
        _err("NF-PMEM-001", "key 必须小写字母开头，仅 [a-z0-9_.-]，1..64 字符（如 limit.daily / term.project-memory / decision.storage）", path="$.key")
    return key.strip()


def _check_range(vf: str | None, vu: str | None) -> None:
    if vf is not None and vu is not None and _stored_dt(vf) > _stored_dt(vu):
        _err("NF-PMEM-001", "valid_from 必须 <= valid_until", path="$.valid_until")


def propose(root: Path, kind: Any, key: Any, value: Any, statement: Any, source_args: Any = None, by: Any = None, *,
            at: Any = None, valid_from: Any = None, valid_until: Any = None) -> dict:
    if not isinstance(kind, str) or kind not in KINDS:
        _err("NF-PMEM-001", "kind 必须是 fact|term|decision 之一", path="$.kind")
    k = _valid_key(key)
    v = _text(value, "--value", max_len=MAX_VALUE, path="$.value")
    stmt = _text(statement, "--statement", max_len=MAX_TEXT, path="$.statement")
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    vf = _opt_iso(valid_from, "--valid-from", "$.valid_from")
    vu = _opt_iso(valid_until, "--valid-until", "$.valid_until")
    _check_range(vf, vu)
    who: str | None = None
    if by is not None:
        who = _norm_human(by, "--by")
    src: dict | None = None
    if _has_source_args(source_args):
        src = _resolve_input_source(root, source_args)
    eid = entry_id_for(kind, k, v, stmt)
    entry = {
        "schema": ENTRY_SCHEMA, "id": eid, "kind": kind, "key": k, "value": v, "statement": stmt, "status": "proposed",
        "source": src, "valid_from": vf, "valid_until": vu, "accepted_by": None, "accepted_at": None,
        "supersedes": [], "conflict_group": None, "history": [_ev(1, at_s, "propose", None, "proposed", who, None)], "entry_digest": "",
    }
    _seal_entry(entry)
    _precheck_not_invalid(root)
    rel = ENTRIES_DIR + "/" + eid + ".json"
    path = root / rel
    if path.exists():
        _p, existing, _r = _load_entry(root, eid)
        if isinstance(existing, dict) and _core_equal(existing, entry):
            return _op("propose", False, True, [], [existing], eid, None)
        _err("NF-PMEM-005", "同 id 的条目已存在且内容不同（可能已 accept/resolve/stale）：不覆盖", path=rel)
    _write_entry(root, rel, entry)
    changed = [_change(entry, rel, None, "proposed")]
    return _op("propose", True, False, changed, [entry], eid, None)


def accept(root: Path, ref: Any, by: Any, *, at: Any = None, source_args: Any = None) -> dict:
    _p, doc, rel = _load_entry(root, ref)
    rep = _verify_entry_doc(root, doc, rel, None)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PMEM-003", "记忆条目完整性校验失败（invalid），拒绝 accept：" + str(first.get("code")) + " @ " + str(first.get("path")), result=rep)
    if not isinstance(doc, dict) or doc.get("status") != "proposed":
        _err("NF-PMEM-005", "仅 status=proposed 的条目可 accept（当前 " + str(doc.get("status") if isinstance(doc, dict) else None) + "）", path=rel)
    who = _norm_human(by)
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    _precheck_not_invalid(root)
    eid = doc["id"]
    if isinstance(doc.get("source"), dict):
        if _has_source_args(source_args):
            _err("NF-PMEM-001", "条目已带 source：accept 时不可再给 --source-path/--pointer/--quote/--digest（不接受改写来源）", path="$.source")
        st, reason = _check_source_file(root, doc["source"])
        if st != "ok":
            _err("NF-PMEM-001", "条目已有 source 不可解析（" + str(reason) + "）：accepted 必须有真实本地 source（bad source 拒绝）", path="$.source")
    else:
        if not _has_source_args(source_args):
            _err("NF-PMEM-001", "accept 需要真实本地 source：该 proposed 无 source，请给 --source-path/--pointer/--quote [--digest]", path="$.source")
        doc["source"] = _resolve_input_source(root, source_args)
    doc["status"] = "accepted"
    doc["accepted_by"] = who
    doc["accepted_at"] = at_s
    _append_ev(doc, at_s, "accept", "proposed", "accepted", who, None)
    _write_entry(root, rel, doc)
    key = doc["key"]
    flag = _flag_conflicts(root, key, at_s)
    merged: dict[str, dict] = {eid: {"doc": doc, "rel": rel, "from": "proposed"}}
    for d, r, frm in flag:
        merged[d["id"]] = {"doc": d, "rel": r, "from": "proposed" if d["id"] == eid else frm}
    order = [eid] + [m for m in merged if m != eid]
    changed = [_change(merged[i]["doc"], merged[i]["rel"], merged[i]["from"], merged[i]["doc"]["status"]) for i in order if i in merged]
    entries = [merged[i]["doc"] for i in order if i in merged]
    cg = merged[eid]["doc"].get("conflict_group") if merged[eid]["doc"].get("status") == "disputed" else None
    return _op("accept", True, False, changed, entries, eid, cg)


def resolve(root: Path, winner: Any, by: Any, reason: Any, *, at: Any = None) -> dict:
    _p, w, wrel = _load_entry(root, winner)
    rep = _verify_entry_doc(root, w, wrel, None)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PMEM-003", "记忆条目完整性校验失败（invalid），拒绝 resolve：" + str(first.get("code")) + " @ " + str(first.get("path")), result=rep)
    if rep["state"] == "stale":
        first = rep["issues"][0] if rep["issues"] else {"code": "stale", "path": "$", "reason": "source stale"}
        _err("NF-PMEM-004", "winner 的 source 已 stale（" + str(first.get("code")) + "）：先 refresh/revalidate 后再 resolve", result=rep)
    if not isinstance(w, dict) or w.get("status") not in ACTIVE_STATUSES:
        _err("NF-PMEM-005", "resolve --winner 必须是 accepted|disputed 条目（当前 " + str(w.get("status") if isinstance(w, dict) else None) + "）", path=wrel)
    who = _norm_human(by)
    why = _text(reason, "--reason", max_len=MAX_REASON, path="$.reason", single_line=True)
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    _precheck_not_invalid(root)
    wid = w["id"]
    wkey = w["key"]
    wval = w["value"]
    wcg = w.get("conflict_group") if isinstance(w.get("conflict_group"), str) else None
    peers: list[tuple[dict, str]] = []
    for rec in _scan(root):
        d = rec["doc"]
        if not isinstance(d, dict) or d.get("id") == wid:
            continue
        if d.get("status") not in ACTIVE_STATUSES or d.get("key") != wkey:
            continue
        same_val = d.get("value") == wval
        same_group = wcg is not None and d.get("conflict_group") == wcg
        if same_group or not same_val:
            peers.append((d, rec["rel"]))
    if not peers:
        _err("NF-PMEM-005", "没有与 winner 同 key 的冲突 accepted/disputed 条目可解决（key=" + str(wkey) + "）：只能解决有冲突的 key", path=wrel)
    changed_entries: dict[str, dict] = {}
    loser_ids: list[str] = []
    for d, rel in peers:
        frm = d["status"]
        d["status"] = "superseded"
        if d.get("conflict_group") is None and wcg is not None:
            d["conflict_group"] = wcg
        _append_ev(d, at_s, "superseded", frm, "superseded", who, "winner=" + wid + "; reason=" + why)
        _write_entry(root, rel, d)
        changed_entries[d["id"]] = {"doc": d, "rel": rel, "from": frm}
        loser_ids.append(d["id"])
    wfrm = w["status"]
    w["status"] = "accepted"
    w["conflict_group"] = None
    sup = set(w.get("supersedes") or []) | set(loser_ids)
    w["supersedes"] = sorted(sup)
    _append_ev(w, at_s, "resolve", wfrm, "accepted", who, why)
    _write_entry(root, wrel, w)
    changed_entries[wid] = {"doc": w, "rel": wrel, "from": wfrm}
    order = [wid] + sorted(k for k in changed_entries if k != wid)
    changed = [_change(changed_entries[i]["doc"], changed_entries[i]["rel"], changed_entries[i]["from"], changed_entries[i]["doc"]["status"]) for i in order]
    entries = [changed_entries[i]["doc"] for i in order]
    return _op("resolve", True, False, changed, entries, wid, None)


def refresh(root: Path, *, at: Any = None, ref: Any = None) -> dict:
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    cutoff = _stored_dt(at_s)
    recs = _scan(root)
    if ref is not None:
        _p, _doc, rel = _load_entry(root, ref)
        recs = [r for r in recs if r["rel"] == rel]
        if not recs:
            _err("NF-PMEM-002", "记忆条目不在 project-memory/entries/ 下（refresh 仅刷新自有存储条目）：" + rel, path=str(ref))
    _precheck_not_invalid(root)
    changed: list[dict] = []
    entries: list[dict] = []
    target_id: str | None = None
    for rec in recs:
        doc = rec["doc"]
        if not isinstance(doc, dict) or doc.get("status") != "accepted":
            continue
        if ref is not None:
            target_id = doc.get("id") if isinstance(doc.get("id"), str) else None
        frm = "accepted"
        vu = doc.get("valid_until")
        if isinstance(vu, str) and _is_stored_at(vu) and cutoff > _stored_dt(vu):
            doc["status"] = "stale"
            _append_ev(doc, at_s, "expire", frm, "stale", SYSTEM_ACTOR["expire"], "valid_until=" + vu)
            _write_entry(root, rec["rel"], doc)
            changed.append(_change(doc, rec["rel"], frm, "stale"))
            entries.append(doc)
            continue
        src = doc.get("source")
        st, reason = _check_source_file(root, src) if isinstance(src, dict) else ("stale", "source_missing")
        if st != "ok":
            doc["status"] = "stale"
            _append_ev(doc, at_s, "source_stale", frm, "stale", SYSTEM_ACTOR["source_stale"], str(reason or "source_unresolved"))
            _write_entry(root, rec["rel"], doc)
            changed.append(_change(doc, rec["rel"], frm, "stale"))
            entries.append(doc)
    if changed:
        return _op("refresh", True, False, changed, entries, target_id, None)
    return _op("refresh", False, False, [], [], target_id, None)


def revalidate(root: Path, ref: Any, by: Any, *, at: Any = None, valid_until: Any = None) -> dict:
    _p, doc, rel = _load_entry(root, ref)
    rep = _verify_entry_doc(root, doc, rel, None)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PMEM-003", "记忆条目完整性校验失败（invalid），拒绝 revalidate：" + str(first.get("code")) + " @ " + str(first.get("path")), result=rep)
    if not isinstance(doc, dict) or doc.get("status") != "stale":
        _err("NF-PMEM-005", "仅 status=stale 的条目可 revalidate（当前 " + str(doc.get("status") if isinstance(doc, dict) else None) + "）", path=rel)
    who = _norm_human(by)
    at_s = now_iso() if at is None else _parse_iso(at, "--at", "$.at")
    _precheck_not_invalid(root)
    vu = doc.get("valid_until")
    if valid_until is not None:
        vu = _parse_iso(valid_until, "--valid-until", "$.valid_until")
    vf = doc.get("valid_from")
    _check_range(vf if isinstance(vf, str) else None, vu if isinstance(vu, str) else None)
    cutoff = _stored_dt(at_s)
    if isinstance(vu, str) and cutoff > _stored_dt(vu):
        _err("NF-PMEM-005", "条目仍已过期（as-of " + at_s + " > valid_until " + vu + "）：用 --valid-until 给出 at 之后的有效期再 revalidate", path="$.valid_until")
    if isinstance(vf, str) and cutoff < _stored_dt(vf):
        _err("NF-PMEM-005", "条目尚未到 valid_from（" + vf + "），不能 revalidate 为当前生效", path="$.valid_from")
    src = doc.get("source")
    st, reason = _check_source_file(root, src) if isinstance(src, dict) else ("stale", "source_missing")
    if st != "ok":
        _err("NF-PMEM-005", "source 重新校验失败（" + str(reason) + "）：revalidate 需要 source 可解析（digest/pointer/quote 一致）；拒绝零写", path="$.source")
    eid = doc["id"]
    old_vu = doc.get("valid_until")
    detail = "valid_until=" + str(old_vu) + "->" + str(vu)
    doc["valid_until"] = vu
    doc["status"] = "accepted"
    doc["conflict_group"] = None
    _append_ev(doc, at_s, "revalidate", "stale", "accepted", who, detail[:500])
    _write_entry(root, rel, doc)
    flag = _flag_conflicts(root, doc["key"], at_s)
    merged: dict[str, dict] = {eid: {"doc": doc, "rel": rel, "from": "stale"}}
    for d, r, frm in flag:
        merged[d["id"]] = {"doc": d, "rel": r, "from": "stale" if d["id"] == eid else frm}
    order = [eid] + [m for m in merged if m != eid]
    changed = [_change(merged[i]["doc"], merged[i]["rel"], merged[i]["from"], merged[i]["doc"]["status"]) for i in order if i in merged]
    entries = [merged[i]["doc"] for i in order if i in merged]
    cg = merged[eid]["doc"].get("conflict_group") if merged[eid]["doc"].get("status") == "disputed" else None
    return _op("revalidate", True, False, changed, entries, eid, cg)
