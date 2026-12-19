"""V7-32 冲突内容并列对照：nf-fact-claims/1 输入 + nf-fact-conflict/1 并列报告 + nf-fact-resolution/1 显式权威选择（纯 Python）。

模型：
  fact-claims/<fcd_id>.json = nf-fact-claims/1 {schema,id,fact_key,label,claims[],doc_digest}
    claim = {id,value:{number}|{text},display,source{kind,ref,path,pointer,quote,digest},by?,at?,stance?}
    source.path 指向 root 下 fact-sources/ 的真实文档（.json 用 RFC6901 JSON Pointer 取字符串节点；
    .txt/.md 用 /lines/<0-based 行号>）；quote 必须是对应节点/行里的原文子串；
    source.digest = 来源文档原始字节的 sha256（不是 canonical）；任何字节改动都会让该 claim 的 source_status=stale。
  build/show 只读：把同一 fact_key 的全部 claims 按 id 并列，comparison 给出逐 claim values、
    rows（display / value.number / value.text 三行比较，逐 claim 值+equal+distinct）与 differences；
    conflict = 任一比较行不全等；conflict_digest 覆盖 {schema,id,fact_key,label,claims,comparison,conflict}；
    report_digest 覆盖整份 nf-fact-conflict/1（含 resolution/history/state）。
  select（须 --confirm + 具名 human:<name> --by + 非空 --reason + 存在的 --claim）：
    写 fact-resolutions/<fct_id>.json = nf-fact-resolution/1 {schema,conflict_id,fact_key,report(内容快照),current,history[],resolution_digest}；
    receipt = {claim_id,by,at,reason,previous(null|上一份 resolution_digest),conflict_digest,resolution_digest}；
    同一 claim 且内容未变 → 幂等（不追加历史、不写）；换选/内容已变后再确认 → 追加新 receipt（previous 链）。
    不删任何 claim、不改 fact-claims、不改 fact-sources、不改来源文档；其他版本仍在 report.claims 可查。
  state：无历史→unresolved；current.conflict_digest == 当前内容 conflict_digest → resolved；否则 stale。
  tamper→NF-FCT-004(exit3)；stale→NF-FCT-005(exit3)；写闸（缺 confirm/非 human by/缺 reason/缺 claim）→NF-FCT-003(exit1)；
  非法输入→NF-FCT-001(exit1)；不存在→NF-FCT-002(exit2)。
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import digest, sha256_hex
from .errors import AppError

CLAIMS_SCHEMA = "nf-fact-claims/1"
CONFLICT_SCHEMA = "nf-fact-conflict/1"
RESOLUTION_SCHEMA = "nf-fact-resolution/1"
SELECT_SCHEMA = "nf-fact-select-result/1"
LIST_SCHEMA = "nf-fact-conflict-list/1"
HISTORY_SCHEMA = "nf-fact-history/1"
VERIFY_SCHEMA = "nf-fact-verify/1"

CLAIMS_DIR = "fact-claims"
SOURCES_DIR = "fact-sources"
RESOLUTIONS_DIR = "fact-resolutions"

FACT_ID_RE = re.compile(r"^fct_[0-9a-f]{16}$")
CLAIM_ID_RE = re.compile(r"^cl_[a-z0-9][a-z0-9_-]{0,40}$")
CLAIMS_DOC_ID_RE = re.compile(r"^fcd_[a-z0-9][a-z0-9_-]{0,40}$")
FACT_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
SOURCE_PATH_RE = re.compile(r"^fact-sources/[A-Za-z0-9_./-]+\.(json|txt|md|markdown)$")
HUMAN_RE = re.compile(r"^human:[^\s\x00-\x1f\x7f]{1,60}$")
LINES_POINTER_RE = re.compile(r"^/lines/(0|[1-9][0-9]{0,5})$")

MAX_LABEL = 120
MAX_DISPLAY = 300
MAX_REF = 200
MAX_QUOTE = 500
MAX_REASON = 300
MAX_TEXT = 1000
MAX_CLAIM_DOCS = 1000
MAX_CLAIMS_PER_FACT = 200

CLAIMS_DOC_KEYS = {"schema", "id", "fact_key", "label", "claims", "doc_digest"}
CLAIM_KEYS_REQUIRED = {"id", "value", "display", "source"}
CLAIM_KEYS_OPTIONAL = {"by", "at", "stance"}
CLAIM_INPUT_KEYS = CLAIM_KEYS_REQUIRED | CLAIM_KEYS_OPTIONAL
SOURCE_KEYS = {"kind", "ref", "path", "pointer", "quote", "digest"}
SOURCE_KINDS = ("doc", "order", "message", "record")
STANCES = ("asserted", "proposed", "reported")
REPORT_CLAIM_KEYS = CLAIM_INPUT_KEYS | {"source_status", "source_issue"}
REPORT_CLAIM_REQUIRED = CLAIM_KEYS_REQUIRED | {"source_status", "source_issue"}
SOURCE_STATUSES = ("ok", "stale")
SOURCE_ISSUES = ("missing", "digest-mismatch", "pointer-not-found", "not-text", "quote-not-found",
                 "source-invalid-json", "source-invalid-utf8")
ROW_KEYS = {"path", "values", "equal", "distinct"}
COLUMN_KEYS = {"key", "label"}
COLUMNS = [
    {"key": "claim_id", "label": "claim"},
    {"key": "value", "label": "value"},
    {"key": "display", "label": "display"},
    {"key": "source", "label": "source"},
    {"key": "source_status", "label": "source status"},
]
ROW_PATHS = ("display", "value.number", "value.text")
COMPARISON_KEYS = {"columns", "values", "rows", "differences", "equal", "why"}
CONTENT_KEYS = {"schema", "id", "fact_key", "label", "claims", "comparison", "conflict", "conflict_digest"}
REPORT_KEYS = CONTENT_KEYS | {"resolution", "history", "state", "report_digest"}
STATE_VALUES = ("unresolved", "resolved", "stale")
RECEIPT_KEYS = {"claim_id", "by", "at", "reason", "previous", "conflict_digest", "resolution_digest"}
RESOLUTION_KEYS = {"schema", "conflict_id", "fact_key", "report", "current", "history", "resolution_digest"}
SELECT_KEYS = {"schema", "selected", "idempotent", "action", "conflict_id", "fact_key", "claim_id", "receipt",
               "receipt_digest", "history_count", "previous", "resolution_path", "conflict_digest", "report",
               "select_digest"}
SELECT_ACTIONS = ("selected", "reselect", "reaffirm", "idempotent")
LIST_KEYS = {"schema", "facts", "invalid", "counts", "list_digest"}
LIST_FACT_KEYS = {"conflict_id", "fact_key", "label", "claims", "conflict", "state", "current_claim_id",
                  "current_by", "history", "conflict_digest"}
LIST_INVALID_KEYS = {"kind", "file", "message"}
LIST_COUNT_KEYS = {"facts", "conflicts", "resolved", "stale", "unresolved", "invalid"}
HISTORY_KEYS = {"schema", "conflict_id", "fact_key", "state", "current", "history", "current_conflict_digest",
                "history_digest"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "verify_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_SCOPE_KINDS = ("all", "fact", "report_input")
VERIFY_COUNT_KEYS = {"facts", "resolutions", "conflicts", "resolved", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}
VERIFY_CHECKS = ["facts-closed", "claims-doc-digest", "sources-quote-resolved", "comparison-recomputable",
                 "conflict-digest", "report-snapshot-closed", "resolution-receipt-digest", "history-chain",
                 "resolution-digest"]


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-FCT-004", message="冲突对照/权威选择存档被篡改或损坏：" + msg)


def _need(cond: Any, msg: str) -> None:
    if not cond:
        _tamper(msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _valid_label(v: Any, max_len: int = MAX_LABEL) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= max_len and v.strip() != "" and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_display(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_DISPLAY and v.strip() != "" and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_reason(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_human(v: Any) -> bool:
    return isinstance(v, str) and bool(HUMAN_RE.fullmatch(v))


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-FCT-001", "--at 必须是带时区的 ISO8601 时间（如 2026-12-19T10:05:00+08:00），实际 " + repr(at), path="$.at")
    return at


def _norm_values(value: Any) -> Any:
    """canonical 禁止浮点：把 number 浮点按固定 6 位小数映射成标记对象再摘要。"""
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return {"$nf_dec": format(value, ".6f")}
    if isinstance(value, list):
        return [_norm_values(x) for x in value]
    if isinstance(value, dict):
        return {str(k): _norm_values(v) for k, v in value.items()}
    raise TypeError("不可摘要的值类型: " + type(value).__name__)


def _dg(value: Any) -> str:
    return digest(_norm_values(value))


def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("重复键 " + repr(k))
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError("不允许的 JSON 常量 " + token)


def _parse_json_input(text: str, *, what: str) -> Any:
    try:
        value = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-FCT-001", what + " 不是合法 JSON：" + str(exc))
    _check_no_nonfinite(value, what)
    return value


def _check_no_nonfinite(value: Any, what: str = "") -> None:
    if isinstance(value, float):
        if not (value == value and value not in (float("inf"), float("-inf"))):
            _err("NF-FCT-001", what + " 含非法数值（NaN/Inf）")
    elif isinstance(value, dict):
        for v in value.values():
            _check_no_nonfinite(v, what)
    elif isinstance(value, list):
        for v in value:
            _check_no_nonfinite(v, what)


def read_input_json(source: Any, *, what: str = "--report") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-FCT-001", what + " 不能为空")
    if source == "-":
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(raw, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-FCT-002", what + " 文件不存在：" + raw)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-FCT-001", what + " 读取失败：" + str(exc))
    return _parse_json_input(text, what=what)


# --------------------------------------------------------------------------- storage helpers
def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _archive_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"


def _load_stored_json(path: Path, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-FCT-002", what + " 不存在或无法读取：" + path.name + "（" + str(exc) + "）")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + path.name + "（" + str(exc) + "）")


# --------------------------------------------------------------------------- shape validators (input → 001)
def _validate_value(v: Any, where: str) -> None:
    if not isinstance(v, dict) or len(v) != 1:
        _err("NF-FCT-001", where + " 必须是只含 number 或 text 之一的单键对象", path=where)
    if "number" in v:
        n = v["number"]
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            _err("NF-FCT-001", where + ".number 必须是整数或有限小数（非 bool）", path=where + "/number")
        if isinstance(n, float) and not (n == n and abs(n) != float("inf")):
            _err("NF-FCT-001", where + ".number 不能是 NaN/Inf", path=where + "/number")
        if isinstance(n, int) and not (-10 ** 15 <= n <= 10 ** 15):
            _err("NF-FCT-001", where + ".number 超出 ±10^15", path=where + "/number")
        if isinstance(n, float) and abs(n) > 10 ** 15:
            _err("NF-FCT-001", where + ".number 超出 ±10^15", path=where + "/number")
    elif "text" in v:
        t = v["text"]
        if not isinstance(t, str) or not (1 <= len(t) <= MAX_TEXT) or not t.strip() or "\x00" in t:
            _err("NF-FCT-001", where + ".text 必须是 1.." + str(MAX_TEXT) + " 字符的非空文本（无 NUL）", path=where + "/text")
    else:
        _err("NF-FCT-001", where + " 的值键必须是 number 或 text", path=where)


def _validate_source_shape(s: Any, where: str) -> None:
    if not isinstance(s, dict):
        _err("NF-FCT-001", where + " 必须是对象", path=where)
    if set(s) != SOURCE_KEYS:
        _err("NF-FCT-001", where + " 字段集合必须为 {kind,ref,path,pointer,quote,digest}，实际 " + str(sorted(map(str, s))), path=where)
    if s["kind"] not in SOURCE_KINDS:
        _err("NF-FCT-001", where + ".kind 必须是 doc|order|message|record，实际 " + repr(s["kind"]), path=where + "/kind")
    if not isinstance(s["ref"], str) or not (1 <= len(s["ref"]) <= MAX_REF) or not s["ref"].strip() or any(
            ch in s["ref"] for ch in "\r\n\t\x00"):
        _err("NF-FCT-001", where + ".ref 必须是 1.." + str(MAX_REF) + " 字符非空引用（无控制符）", path=where + "/ref")
    path = s["path"]
    parts = path.split("/") if isinstance(path, str) else []
    if not isinstance(path, str) or not SOURCE_PATH_RE.fullmatch(path) or len(parts) < 2 or any(
            seg in ("", ".", "..") for seg in parts[1:]):
        _err("NF-FCT-001", where + ".path 必须是 fact-sources/ 下的相对路径（无 ..、无空段；.json|.txt|.md|.markdown）",
             path=where + "/path")
    ptr = s["pointer"]
    if not isinstance(ptr, str) or not (1 <= len(ptr) <= 240) or not ptr.startswith("/") or any(
            ch in ptr for ch in " \t\r\n\x00"):
        _err("NF-FCT-001", where + ".pointer 必须是以 / 开头的 JSON Pointer（无空白控制符，<=240）", path=where + "/pointer")
    q = s["quote"]
    if not isinstance(q, str) or not (1 <= len(q) <= MAX_QUOTE) or not q.strip() or any(
            ch in q for ch in "\r\n\x00"):
        _err("NF-FCT-001", where + ".quote 必须是 1.." + str(MAX_QUOTE) + " 字符的非空单行原文（无 NUL）", path=where + "/quote")
    if not _hex64(s["digest"]):
        _err("NF-FCT-001", where + ".digest 必须为 64 位小写 hex（来源文档原始字节 sha256）", path=where + "/digest")


def _validate_claim_shape(c: Any, where: str) -> None:
    if not isinstance(c, dict):
        _err("NF-FCT-001", where + " 必须是对象", path=where)
    missing = CLAIM_KEYS_REQUIRED - set(c)
    extra = set(c) - CLAIM_INPUT_KEYS
    if missing or extra:
        _err("NF-FCT-001", where + " 字段非法：缺 " + str(sorted(missing)) + "，多 " + str(sorted(extra)), path=where)
    if not isinstance(c["id"], str) or not CLAIM_ID_RE.fullmatch(c["id"]):
        _err("NF-FCT-001", where + ".id 必须为 cl_<小写标识符>，实际 " + repr(c["id"]), path=where + "/id")
    _validate_value(c["value"], where + "/value")
    if not _valid_display(c["display"]):
        _err("NF-FCT-001", where + ".display 必须 1.." + str(MAX_DISPLAY) + " 字符、非空、无控制符", path=where + "/display")
    _validate_source_shape(c["source"], where + "/source")
    if "by" in c and not _valid_label(c["by"], 80):
        _err("NF-FCT-001", where + ".by 必须 1..80 字符、首尾无空白、无控制符", path=where + "/by")
    if "at" in c and not _valid_at(c["at"]):
        _err("NF-FCT-001", where + ".at 必须是带时区 ISO8601", path=where + "/at")
    if "stance" in c and c["stance"] not in STANCES:
        _err("NF-FCT-001", where + ".stance 必须是 asserted|proposed|reported", path=where + "/stance")


def _validate_claims_doc_shape(doc: Any, rel: str) -> None:
    if not isinstance(doc, dict):
        _err("NF-FCT-001", "claims 文档顶层必须是对象：" + rel, path=rel)
    if set(doc) != CLAIMS_DOC_KEYS:
        _err("NF-FCT-001", rel + " 字段集合必须为 {schema,id,fact_key,label,claims,doc_digest}，实际 "
             + str(sorted(map(str, doc))), path=rel)
    if doc["schema"] != CLAIMS_SCHEMA:
        _err("NF-FCT-001", rel + " schema 必须为 " + CLAIMS_SCHEMA, path=rel + "/schema")
    if not isinstance(doc["id"], str) or not CLAIMS_DOC_ID_RE.fullmatch(doc["id"]):
        _err("NF-FCT-001", rel + " id 必须为 fcd_<小写标识符>", path=rel + "/id")
    if not isinstance(doc["fact_key"], str) or not FACT_KEY_RE.fullmatch(doc["fact_key"]):
        _err("NF-FCT-001", rel + " fact_key 非法（小写字母开头，[a-z0-9_.-]{1,63}）", path=rel + "/fact_key")
    if not _valid_label(doc["label"]):
        _err("NF-FCT-001", rel + " label 必须 1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符", path=rel + "/label")
    claims = doc["claims"]
    if not isinstance(claims, list) or not (1 <= len(claims) <= MAX_CLAIMS_PER_FACT):
        _err("NF-FCT-001", rel + " claims 必须是 1.." + str(MAX_CLAIMS_PER_FACT) + " 条数组", path=rel + "/claims")
    seen: set[str] = set()
    for i, c in enumerate(claims):
        _validate_claim_shape(c, rel + "/claims/" + str(i))
        if c["id"] in seen:
            _err("NF-FCT-001", rel + " claim id 重复：" + c["id"], path=rel + "/claims/" + str(i) + "/id")
        seen.add(c["id"])
    if not _hex64(doc["doc_digest"]):
        _err("NF-FCT-001", rel + " doc_digest 必须为 64 位小写 hex", path=rel + "/doc_digest")


def _claims_doc_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "doc_digest"})


def _load_claim_docs(root: Any) -> dict[str, tuple[dict, bytes]]:
    rootp = Path(root)
    base = rootp / CLAIMS_DIR
    if base.is_symlink():
        _tamper("fact-claims/ 不能是符号链接")
    if not base.is_dir():
        return {}
    files = sorted(p for p in base.glob("*.json") if p.is_file() and not p.is_symlink())
    if len(files) > MAX_CLAIM_DOCS:
        _err("NF-FCT-001", "claims 文档过多（" + str(len(files)) + " > " + str(MAX_CLAIM_DOCS) + "）")
    out: dict[str, tuple[dict, bytes]] = {}
    for p in files:
        rel = CLAIMS_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-FCT-002", "claims 文档无法读取：" + rel + "（" + str(exc) + "）")
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except Exception as exc:  # noqa: BLE001
            _tamper("claims 文档不是合法 UTF-8 JSON：" + rel + "（" + str(exc) + "）")
        _validate_claims_doc_shape(doc, rel)
        _need(doc["id"] == p.stem, "claims 文档文件名与 id 不符：" + rel + " vs " + str(doc.get("id")))
        _need(_claims_doc_digest(doc) == doc["doc_digest"], "claims 文档 doc_digest 复算不符（内容被改）：" + rel)
        out[rel] = (doc, raw)
    return out


def _index_facts(docs: dict[str, tuple[dict, bytes]]) -> dict[str, dict]:
    facts: dict[str, dict] = {}
    for rel in sorted(docs):
        doc, _raw = docs[rel]
        key = doc["fact_key"]
        ent = facts.setdefault(key, {"label": doc["label"], "claims": [], "docs": []})
        if ent["label"] != doc["label"]:
            _err("NF-FCT-001", "同一 fact_key " + key + " 的 label 不一致：" + rel + " 给 " + repr(doc["label"])
                 + "，之前为 " + repr(ent["label"]), path=rel + "/label")
        ids = {c["id"] for c in ent["claims"]}
        for c in doc["claims"]:
            if c["id"] in ids:
                _err("NF-FCT-001", "同一 fact_key " + key + " 下 claim id 重复：" + c["id"] + "（" + rel + "）",
                     path=rel + "/claims")
            ids.add(c["id"])
            ent["claims"].append(copy.deepcopy(c))
            if len(ent["claims"]) > MAX_CLAIMS_PER_FACT:
                _err("NF-FCT-001", "fact_key " + key + " 下 claims 过多（> " + str(MAX_CLAIMS_PER_FACT) + "）")
        ent["docs"].append(rel)
    return facts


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


def _check_source(rootp: Path, source: dict) -> tuple[str, str | None]:
    """解析来源 path/pointer/quote/digest：返回 (ok|stale, issue|None)。missing/改动/定位失败 → stale。"""
    rel = source["path"]
    p = rootp / rel
    try:
        if p.is_symlink() or not p.is_file():
            return "stale", "missing"
        raw = p.read_bytes()
    except OSError:
        return "stale", "missing"
    if sha256_hex(raw) != source["digest"]:
        return "stale", "digest-mismatch"
    if rel.endswith(".json"):
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except Exception:  # noqa: BLE001
            return "stale", "source-invalid-json"
        ok, node = _json_pointer_get(doc, source["pointer"])
        if not ok:
            return "stale", "pointer-not-found"
        if not isinstance(node, str):
            return "stale", "not-text"
        if source["quote"] not in node:
            return "stale", "quote-not-found"
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "stale", "source-invalid-utf8"
        m = LINES_POINTER_RE.fullmatch(source["pointer"])
        if not m:
            return "stale", "pointer-not-found"
        lines = text.split("\n")
        i = int(m.group(1))
        if i >= len(lines):
            return "stale", "pointer-not-found"
        if source["quote"] not in lines[i]:
            return "stale", "quote-not-found"
    return "ok", None


# --------------------------------------------------------------------------- comparison / content
def _conflict_id(fact_key: str) -> str:
    return "fct_" + _dg({"schema": "nf-fact-conflict-id/1", "fact_key": fact_key})[:16]


def _eq_key(v: Any) -> str:
    return _dg({"v": v})


def _row(path: str, values: dict[str, Any]) -> dict:
    keys = list(values)
    distinct = len({_eq_key(values[k]) for k in keys})
    return {"path": path, "values": {k: values[k] for k in keys}, "equal": distinct <= 1, "distinct": distinct}


def _comparison_for(claims: list[dict]) -> dict:
    ids = [c["id"] for c in claims]
    values: dict[str, Any] = {cid: copy.deepcopy(c["value"]) for cid, c in zip(ids, claims)}
    rows = [
        _row("display", {c["id"]: c["display"] for c in claims}),
        _row("value.number", {c["id"]: copy.deepcopy(c["value"].get("number")) for c in claims}),
        _row("value.text", {c["id"]: copy.deepcopy(c["value"].get("text")) for c in claims}),
    ]
    differences = [r for r in rows if not r["equal"]]
    equal = len(differences) == 0
    n = len(claims)
    if equal:
        why = str(n) + " claims agree on display, value.number and value.text"
    else:
        why = (str(n) + " claims; " + str(len(differences)) + " of " + str(len(rows))
               + " compared fields differ: " + "; ".join(r["path"] + " distinct=" + str(r["distinct"]) for r in differences))
    return {
        "columns": copy.deepcopy(COLUMNS),
        "values": values,
        "rows": rows,
        "differences": differences,
        "equal": equal,
        "why": why,
    }


def _make_content(rootp: Path, fact_key: str, label: str, input_claims: list[dict]) -> dict:
    claims_out: list[dict] = []
    for cl in sorted(input_claims, key=lambda c: c["id"]):
        status, issue = _check_source(rootp, cl["source"])
        c = copy.deepcopy(cl)
        c["source_status"] = status
        c["source_issue"] = issue
        claims_out.append(c)
    comparison = _comparison_for(claims_out)
    content = {
        "schema": CONFLICT_SCHEMA,
        "id": _conflict_id(fact_key),
        "fact_key": fact_key,
        "label": label,
        "claims": claims_out,
        "comparison": comparison,
        "conflict": not comparison["equal"],
    }
    content["conflict_digest"] = _dg(content)
    return content


def _facts_and_key(rootp: Path, target: Any) -> tuple[str, dict]:
    if not isinstance(target, str) or not target.strip():
        _err("NF-FCT-001", "目标不能为空（fact_key 或 fct_<16hex>）")
    docs = _load_claim_docs(rootp)
    facts = _index_facts(docs)
    if target.startswith("fct_"):
        if not FACT_ID_RE.fullmatch(target):
            _err("NF-FCT-001", "冲突 id 必须为 fct_<16hex>，实际 " + repr(target))
        for key in sorted(facts):
            if _conflict_id(key) == target:
                return key, facts
        _err("NF-FCT-002", "未知 fact-conflict id：" + target + "（当前 fact-claims 中没有对应事实）")
    if not FACT_KEY_RE.fullmatch(target):
        _err("NF-FCT-001", "fact_key 非法（小写字母开头，[a-z0-9_.-]{1,63}）：" + repr(target))
    if target not in facts:
        _err("NF-FCT-002", "未知 fact_key：" + target + "（当前已知：" + ", ".join(sorted(facts)) + "）")
    return target, facts


# --------------------------------------------------------------------------- content / report / receipt validators
def _check_report_claim(c: Any) -> None:
    _need(isinstance(c, dict) and set(c) <= REPORT_CLAIM_KEYS and REPORT_CLAIM_REQUIRED <= set(c),
          "report.claims 条目字段集合不符")
    try:
        _validate_claim_shape({k: c[k] for k in c if k not in ("source_status", "source_issue")}, "report.claims")
    except AppError as exc:
        _tamper("report.claims 条目不合法：" + str(exc.message))
    _need(c["source_status"] in SOURCE_STATUSES, "report.claims.source_status 非法")
    _need((c["source_issue"] is None) == (c["source_status"] == "ok"),
          "report.claims.source_issue 与 source_status 不一致")
    _need(c["source_issue"] is None or c["source_issue"] in SOURCE_ISSUES, "report.claims.source_issue 非法")


def _check_content(c: Any) -> None:
    _need(isinstance(c, dict) and set(c) == CONTENT_KEYS, "冲突报告内容字段集合不符")
    _need(c["schema"] == CONFLICT_SCHEMA, "冲突报告 schema 不符")
    _need(isinstance(c["fact_key"], str) and bool(FACT_KEY_RE.fullmatch(c["fact_key"])), "冲突报告 fact_key 非法")
    _need(c["id"] == _conflict_id(c["fact_key"]), "冲突报告 id 与 fact_key 派生不符")
    _need(_valid_label(c["label"]), "冲突报告 label 非法")
    claims = c["claims"]
    _need(isinstance(claims, list) and 1 <= len(claims) <= MAX_CLAIMS_PER_FACT, "冲突报告 claims 数量非法")
    ids: list[str] = []
    for cl in claims:
        _check_report_claim(cl)
        ids.append(cl["id"])
    _need(len(ids) == len(set(ids)), "冲突报告 claim id 重复")
    _need(ids == sorted(ids), "冲突报告 claims 必须按 id 升序")
    expected = _comparison_for(claims)
    _need(c["comparison"] == expected, "冲突报告 comparison 不能由 claims 复算（被改/伪造）")
    _need(c["conflict"] is (not expected["equal"]), "冲突报告 conflict 与 comparison.equal 不一致")
    _need(_hex64(c["conflict_digest"]) and c["conflict_digest"] == _dg({k: v for k, v in c.items() if k != "conflict_digest"}),
          "conflict_digest 复算不符")


def _check_receipt(r: Any) -> None:
    _need(isinstance(r, dict) and set(r) == RECEIPT_KEYS, "resolution receipt 字段集合不符")
    _need(isinstance(r["claim_id"], str) and bool(CLAIM_ID_RE.fullmatch(r["claim_id"])), "receipt.claim_id 非法")
    _need(_valid_human(r["by"]), "receipt.by 必须是具名 human:<name>")
    _need(_valid_at(r["at"]), "receipt.at 非法")
    _need(_valid_reason(r["reason"]), "receipt.reason 非法")
    _need(r["previous"] is None or _hex64(r["previous"]), "receipt.previous 非法")
    _need(_hex64(r["conflict_digest"]), "receipt.conflict_digest 非法")
    _need(_hex64(r["resolution_digest"]) and r["resolution_digest"] == _dg({k: v for k, v in r.items() if k != "resolution_digest"}),
          "receipt.resolution_digest 复算不符")


def _check_resolution(arch: Any, expected_id: str | None = None) -> None:
    _need(isinstance(arch, dict) and set(arch) == RESOLUTION_KEYS, "resolution 存档字段集合不符")
    _need(arch["schema"] == RESOLUTION_SCHEMA, "resolution schema 不符")
    _need(isinstance(arch["fact_key"], str) and bool(FACT_KEY_RE.fullmatch(arch["fact_key"])), "resolution fact_key 非法")
    _need(arch["conflict_id"] == _conflict_id(arch["fact_key"]), "resolution conflict_id 与 fact_key 派生不符")
    if expected_id is not None:
        _need(arch["conflict_id"] == expected_id, "resolution 文件名与 conflict_id 不符")
    rep = arch["report"]
    _check_content(rep)
    _need(rep["id"] == arch["conflict_id"] and rep["fact_key"] == arch["fact_key"], "resolution.report 与 conflict_id/fact_key 不符")
    history = arch["history"]
    _need(isinstance(history, list) and 1 <= len(history) <= MAX_CLAIMS_PER_FACT * 4, "resolution.history 必须是非空数组")
    for i, r in enumerate(history):
        _check_receipt(r)
        if i == 0:
            _need(r["previous"] is None, "history[0].previous 必须为 null")
        else:
            _need(r["previous"] == history[i - 1]["resolution_digest"], "history previous 链不符（history[" + str(i) + "]）")
        _need(r["claim_id"] in {c["id"] for c in rep["claims"]}, "history[" + str(i) + "].claim_id 不在快照 claims 中")
    _need(arch["current"] == history[-1], "resolution.current 必须等于 history[-1]")
    _need(arch["current"]["conflict_digest"] == rep["conflict_digest"], "current.conflict_digest 与快照 conflict_digest 不符")
    _need(_hex64(arch["resolution_digest"]) and arch["resolution_digest"] == _dg({k: v for k, v in arch.items() if k != "resolution_digest"}),
          "resolution_digest 复算不符")


def _check_full_report(rep: Any) -> None:
    _need(isinstance(rep, dict) and set(rep) == REPORT_KEYS, "nf-fact-conflict/1 字段集合不符")
    content = {k: rep[k] for k in CONTENT_KEYS}
    _check_content(content)
    history = rep["history"]
    _need(isinstance(history, list), "report.history 必须是数组")
    resolution = rep["resolution"]
    for i, r in enumerate(history):
        _check_receipt(r)
        if i == 0:
            _need(r["previous"] is None, "report.history[0].previous 必须为 null")
        else:
            _need(r["previous"] == history[i - 1]["resolution_digest"], "report.history previous 链不符")
        _need(r["claim_id"] in {c["id"] for c in content["claims"]}, "report.history claim_id 不在 claims 中")
    if history:
        _need(resolution == history[-1], "report.resolution 必须等于 history[-1]")
        expected_state = "resolved" if resolution["conflict_digest"] == content["conflict_digest"] else "stale"
    else:
        _need(resolution is None, "report.resolution 无 history 时必须为 null")
        expected_state = "unresolved"
    _need(rep["state"] == expected_state, "report.state 与 resolution/内容不一致")
    _need(_hex64(rep["report_digest"]) and rep["report_digest"] == _dg({k: v for k, v in rep.items() if k != "report_digest"}),
          "report_digest 复算不符")


def _resolution_path(rootp: Path, conflict_id: str) -> Path:
    return rootp / RESOLUTIONS_DIR / (conflict_id + ".json")


def _load_resolution(rootp: Path, conflict_id: str) -> dict | None:
    path = _resolution_path(rootp, conflict_id)
    if path.is_symlink():
        _tamper("resolution 存档不能是符号链接：" + conflict_id)
    if not path.exists():
        return None
    if not path.is_file():
        _tamper("resolution 存档不是普通文件：" + conflict_id)
    arch = _load_stored_json(path, "resolution 存档")
    _check_resolution(arch, expected_id=conflict_id)
    return arch


def _overlay_report(content: dict, arch: dict | None) -> dict:
    report = copy.deepcopy(content)
    if arch is None:
        report["resolution"] = None
        report["history"] = []
        report["state"] = "unresolved"
    else:
        report["resolution"] = copy.deepcopy(arch["current"])
        report["history"] = copy.deepcopy(arch["history"])
        report["state"] = "resolved" if arch["current"]["conflict_digest"] == content["conflict_digest"] else "stale"
    report["report_digest"] = _dg(report)
    return report


# --------------------------------------------------------------------------- public: build / show / history / list
def build(root: Any, fact_key: Any) -> dict:
    """只读零写：按当前 fact-claims/fact-sources 重算 nf-fact-conflict/1（含已有 resolution 状态）。"""
    rootp = Path(root)
    key, facts = _facts_and_key(rootp, fact_key)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    arch = _load_resolution(rootp, content["id"])
    return _overlay_report(content, arch)


def show(root: Any, target: Any) -> dict:
    """只读：show <fct_...|fact_key> → nf-fact-conflict/1；resolution 过期只返回 state=stale（不报错）。"""
    rootp = Path(root)
    key, facts = _facts_and_key(rootp, target)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    arch = _load_resolution(rootp, content["id"])
    return _overlay_report(content, arch)


def history(root: Any, target: Any) -> dict:
    """只读：显式选择历史（receipt 链）；无选择 → state=unresolved/history=[]。"""
    rootp = Path(root)
    key, facts = _facts_and_key(rootp, target)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    arch = _load_resolution(rootp, content["id"])
    if arch is None:
        cur = None
        hist: list = []
        state = "unresolved"
        cur_cd = None
    else:
        cur = copy.deepcopy(arch["current"])
        hist = copy.deepcopy(arch["history"])
        state = "resolved" if cur["conflict_digest"] == content["conflict_digest"] else "stale"
        cur_cd = content["conflict_digest"]
    res = {
        "schema": HISTORY_SCHEMA,
        "conflict_id": content["id"],
        "fact_key": key,
        "state": state,
        "current": cur,
        "history": hist,
        "current_conflict_digest": cur_cd,
    }
    res["history_digest"] = _dg(res)
    return res


def list_all(root: Any) -> dict:
    """只读：所有事实并列摘要 + resolution 状态；坏 resolution 存档进 invalid[] 不静默跳过；空 root 返回空清单不建目录。"""
    rootp = Path(root)
    docs = _load_claim_docs(rootp)
    facts = _index_facts(docs)
    out_facts: list[dict] = []
    invalid: list[dict] = []
    known: set[str] = set()
    for key in sorted(facts):
        content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
        fid = content["id"]
        known.add(fid)
        arch: dict | None = None
        try:
            arch = _load_resolution(rootp, fid)
        except AppError as exc:
            invalid.append({"kind": "resolution", "file": RESOLUTIONS_DIR + "/" + fid + ".json",
                            "message": str(exc.message)})
        state = "unresolved"
        cur_claim = None
        cur_by = None
        hist_n = 0
        if arch is not None:
            state = "resolved" if arch["current"]["conflict_digest"] == content["conflict_digest"] else "stale"
            cur_claim = arch["current"]["claim_id"]
            cur_by = arch["current"]["by"]
            hist_n = len(arch["history"])
        out_facts.append({
            "conflict_id": fid,
            "fact_key": key,
            "label": content["label"],
            "claims": len(content["claims"]),
            "conflict": content["conflict"],
            "state": state,
            "current_claim_id": cur_claim,
            "current_by": cur_by,
            "history": hist_n,
            "conflict_digest": content["conflict_digest"],
        })
    resdir = rootp / RESOLUTIONS_DIR
    if resdir.is_dir():
        for p in sorted(resdir.glob("*.json")):
            if not p.is_file() or p.is_symlink() or p.stem in known:
                continue
            invalid.append({"kind": "resolution", "file": RESOLUTIONS_DIR + "/" + p.name,
                            "message": "孤立的 resolution 存档：当前 fact-claims 中没有对应事实"})
    counts = {
        "facts": len(out_facts),
        "conflicts": sum(1 for f in out_facts if f["conflict"]),
        "resolved": sum(1 for f in out_facts if f["state"] == "resolved"),
        "stale": sum(1 for f in out_facts if f["state"] == "stale"),
        "unresolved": sum(1 for f in out_facts if f["state"] == "unresolved"),
        "invalid": len(invalid),
    }
    res = {"schema": LIST_SCHEMA, "facts": out_facts, "invalid": invalid, "counts": counts}
    res["list_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- public: select
def select(root: Any, target: Any, claim_id: Any = None, *, confirm: bool = False, by: Any = None,
           at: Any = None, reason: Any = None, expect_conflict_digest: Any = None) -> dict:
    """显式选权威：须 confirm + 具名 human:<name> by + 非空 reason + 存在 claim；同 id 幂等，换选追加 history。"""
    if not confirm:
        _err("NF-FCT-003", "select 必须显式带 --confirm（确认把选定 claim 记为权威版本）；本次零写")
    if by is None or by == "":
        _err("NF-FCT-003", "select 必须显式给出具名 --by（human:<name>）；本次零写")
    if isinstance(by, str) and (not by.strip() or not by.startswith("human:") or len(by) <= len("human:")):
        _err("NF-FCT-003", "--by 必须是具名 human:<name>（只接受人工显式选择，拒绝非 human）；本次零写")
    if not _valid_human(by):
        _err("NF-FCT-001", "--by 非法：必须为 human:<name>（name 1..60 字符、无空白/控制符），实际 " + repr(by), path="$.by")
    if reason is None or reason == "":
        _err("NF-FCT-003", "select 必须显式给出非空 --reason（为何以该版本为准）；本次零写")
    if not _valid_reason(reason):
        _err("NF-FCT-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason),
             path="$.reason")
    if claim_id is None or claim_id == "":
        _err("NF-FCT-003", "select 必须显式给出 --claim <claim_id>（要选为权威的版本）；本次零写")
    if not isinstance(claim_id, str) or not CLAIM_ID_RE.fullmatch(claim_id):
        _err("NF-FCT-001", "--claim 必须为 cl_<小写标识符>，实际 " + repr(claim_id), path="$.claim")
    at_s = _at_arg(at)
    if expect_conflict_digest is not None and not _hex64(expect_conflict_digest):
        _err("NF-FCT-001", "--expect-conflict-digest 必须是 64 位小写 hex")
    rootp = Path(root)
    key, facts = _facts_and_key(rootp, target)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    if expect_conflict_digest is not None and content["conflict_digest"] != expect_conflict_digest:
        _err("NF-FCT-005", "当前 conflict_digest 与 --expect-conflict-digest 不符（事实/来源已变，stale）：请重新 show；本次零写")
    if claim_id not in {c["id"] for c in content["claims"]}:
        _err("NF-FCT-002", "candidate claim 不存在：" + claim_id + "（当前可选：" + ", ".join(c["id"] for c in content["claims"]) + "）；本次零写")
    arch = _load_resolution(rootp, content["id"])
    if arch is not None and arch["current"]["claim_id"] == claim_id and arch["current"]["conflict_digest"] == content["conflict_digest"]:
        receipt = copy.deepcopy(arch["current"])
        hist = copy.deepcopy(arch["history"])
        action = "idempotent"
        idem = True
    else:
        if arch is None:
            action = "selected"
        elif arch["current"]["claim_id"] == claim_id:
            action = "reaffirm"
        else:
            action = "reselect"
        idem = False
        previous = arch["current"]["resolution_digest"] if arch is not None else None
        receipt = {
            "claim_id": claim_id,
            "by": by,
            "at": at_s,
            "reason": reason,
            "previous": previous,
            "conflict_digest": content["conflict_digest"],
        }
        receipt["resolution_digest"] = _dg(receipt)
        _check_receipt(receipt)
        hist = (copy.deepcopy(arch["history"]) if arch is not None else []) + [copy.deepcopy(receipt)]
        new_arch = {
            "schema": RESOLUTION_SCHEMA,
            "conflict_id": content["id"],
            "fact_key": key,
            "report": copy.deepcopy(content),
            "current": copy.deepcopy(receipt),
            "history": copy.deepcopy(hist),
        }
        new_arch["resolution_digest"] = _dg(new_arch)
        _check_resolution(new_arch, expected_id=content["id"])
        _atomic_write(_resolution_path(rootp, content["id"]), _archive_bytes(new_arch))
    report = copy.deepcopy(content)
    report["resolution"] = copy.deepcopy(receipt)
    report["history"] = copy.deepcopy(hist)
    report["state"] = "resolved"
    report["report_digest"] = _dg(report)
    res = {
        "schema": SELECT_SCHEMA,
        "selected": True,
        "idempotent": idem,
        "action": action,
        "conflict_id": content["id"],
        "fact_key": key,
        "claim_id": claim_id,
        "receipt": copy.deepcopy(receipt),
        "receipt_digest": receipt["resolution_digest"],
        "history_count": len(hist),
        "previous": receipt["previous"],
        "resolution_path": RESOLUTIONS_DIR + "/" + content["id"] + ".json",
        "conflict_digest": content["conflict_digest"],
        "report": report,
    }
    res["select_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- public: verify
def _verify_digest(res: dict) -> dict:
    res["verify_digest"] = _dg({k: v for k, v in res.items() if k != "verify_digest"})
    return res


def _fact_item(content: dict) -> dict:
    stale = any(c["source_status"] != "ok" for c in content["claims"])
    state = "stale_source" if stale else ("conflict" if content["conflict"] else "consistent")
    return {"kind": "fact", "id": content["id"], "digest": content["conflict_digest"], "state": state}


def _verify_all(rootp: Path) -> dict:
    docs = _load_claim_docs(rootp)
    facts = _index_facts(docs)
    items: list[dict] = []
    counts = {"facts": 0, "resolutions": 0, "conflicts": 0, "resolved": 0, "stale": 0, "invalid": 0}
    known: set[str] = set()
    for key in sorted(facts):
        content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
        fid = content["id"]
        known.add(fid)
        fi = _fact_item(content)
        items.append(fi)
        counts["facts"] += 1
        if content["conflict"]:
            counts["conflicts"] += 1
        if fi["state"] == "stale_source":
            counts["stale"] += 1
        arch = _load_resolution(rootp, fid)
        if arch is not None:
            rstate = "resolved" if arch["current"]["conflict_digest"] == content["conflict_digest"] else "stale"
            items.append({"kind": "resolution", "id": fid, "digest": arch["resolution_digest"], "state": rstate})
            counts["resolutions"] += 1
            if rstate == "resolved":
                counts["resolved"] += 1
            else:
                counts["stale"] += 1
    resdir = rootp / RESOLUTIONS_DIR
    if resdir.is_dir():
        for p in sorted(resdir.glob("*.json")):
            if not p.is_file() or p.is_symlink() or p.stem in known:
                continue
            arch = _load_stored_json(p, "resolution 存档")
            _check_resolution(arch, expected_id=p.stem)
            items.append({"kind": "resolution", "id": p.stem, "digest": arch["resolution_digest"], "state": "stale"})
            counts["resolutions"] += 1
            counts["stale"] += 1
    res = {"schema": VERIFY_SCHEMA, "verified": True, "scope": {"kind": "all", "target": None},
           "counts": counts, "items": items, "checks": list(VERIFY_CHECKS)}
    return _verify_digest(res)


def _verify_target(rootp: Path, target: Any) -> dict:
    key, facts = _facts_and_key(rootp, target)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    arch = _load_resolution(rootp, content["id"])
    items = [_fact_item(content)]
    counts = {"facts": 1, "resolutions": 0, "conflicts": 1 if content["conflict"] else 0, "resolved": 0, "stale": 0, "invalid": 0}
    if items[0]["state"] == "stale_source":
        counts["stale"] += 1
    if arch is not None:
        rstate = "resolved" if arch["current"]["conflict_digest"] == content["conflict_digest"] else "stale"
        items.append({"kind": "resolution", "id": content["id"], "digest": arch["resolution_digest"], "state": rstate})
        counts["resolutions"] = 1
        if rstate == "resolved":
            counts["resolved"] = 1
        else:
            counts["stale"] += 1
            _err("NF-FCT-005", "resolution 已 stale：当前事实内容（claims/来源引文/来源文档）的 conflict_digest 与选定时的不符；"
                 "旧选择仅作历史（nf fact-conflict history / show），请重新 show 后显式 select")
    res = {"schema": VERIFY_SCHEMA, "verified": True, "scope": {"kind": "fact", "target": target},
           "counts": counts, "items": items, "checks": list(VERIFY_CHECKS)}
    return _verify_digest(res)


def _verify_report_input(rootp: Path, rep: Any) -> dict:
    _check_full_report(rep)
    key = rep["fact_key"]
    docs = _load_claim_docs(rootp)
    facts = _index_facts(docs)
    if key not in facts:
        _err("NF-FCT-005", "报告引用的 fact_key 已不在当前 fact-claims（stale）：" + key)
    content = _make_content(rootp, key, facts[key]["label"], facts[key]["claims"])
    if content["conflict_digest"] != rep["conflict_digest"]:
        _err("NF-FCT-005", "报告已 stale：当前重算的 conflict_digest 与传入报告不符（claims/来源引文/来源文档已变）")
    arch = _load_resolution(rootp, content["id"])
    if arch is None:
        if rep["history"]:
            _tamper("传入报告含 resolution/history，但当前没有 resolution 存档（伪造/已删）")
    else:
        if rep["resolution"] != arch["current"] or rep["history"] != arch["history"]:
            _err("NF-FCT-005", "传入报告的 resolution/history 与当前 resolution 存档不一致（stale）")
    if rep["state"] == "stale":
        _err("NF-FCT-005", "传入报告自身为 state=stale（其 resolution 的 conflict_digest 已与当前内容不符）；"
             "报告完整可查（nf fact-conflict show/history），但不能作为当前权威选择被 verify 通过")
    fi = _fact_item(content)
    items = [{"kind": "report_input", "id": rep["id"], "digest": rep["report_digest"], "state": "current"}, fi]
    counts = {"facts": 1, "resolutions": 1 if arch is not None else 0, "conflicts": 1 if content["conflict"] else 0,
              "resolved": 1 if (arch is not None and rep["state"] == "resolved") else 0, "stale": 0, "invalid": 0}
    res = {"schema": VERIFY_SCHEMA, "verified": True, "scope": {"kind": "report_input", "target": rep["id"]},
           "counts": counts, "items": items, "checks": list(VERIFY_CHECKS)}
    return _verify_digest(res)


def verify(root: Any, target: Any = None, *, report: Any = None) -> dict:
    """只读 fail-closed：all=校验全部事实+resolution 存档（stale 计入 counts.stale 不报错）；
    target=<fct_...|fact_key>=校验存档+当前状态（stale→NF-FCT-005）；report=校验外部 nf-fact-conflict/1（tamper→004、stale→005）。"""
    rootp = Path(root)
    if target is not None and report is not None:
        _err("NF-FCT-001", "verify 不能同时给 TARGET 与 --report")
    if report is not None:
        return _verify_report_input(rootp, report)
    if target is None:
        return _verify_all(rootp)
    return _verify_target(rootp, target)

