"""V7-26 引用重构（重命名/重编号）核心模块。

nf-refactor-doc/1 内容根（refactor-docs/*.json）→ nf-refactor-plan/1（预览只读零写、确定 plan_digest）
→ apply（--confirm + --by + 非空 --reason；校验 plan_digest/root_digest；全命中改写 + receipt/snapshot）
→ undo（恢复应用前全部内容文件精确字节；receipt/history 保留）。纯 Python；未接 Rust op/MCP/Studio。

kind 语义：
- id      ：主题 ID（topics[].id 定义；xrefs.from/to、section_refs.from、index[].topics[]、termrefs.topic、topics[].see_also[] 引用）
- section ：章节号（topics[].section 定义；section_refs.to、index[].sections[] 引用）
- term    ：术语（terms[].term 定义；index[].term、termrefs.term 引用；正文 blocks[].text 永不盲改）
external_refs（http/https）只列 external[] 不改；无法解析的结构化引用列 broken[] 不改。
"""
from __future__ import annotations

import base64
import copy
import datetime
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

DOC_SCHEMA = "nf-refactor-doc/1"
PLAN_SCHEMA = "nf-refactor-plan/1"
RECEIPT_SCHEMA = "nf-refactor-receipt/1"
UNDO_SCHEMA = "nf-refactor-undo/1"
APPLY_RESULT_SCHEMA = "nf-refactor-apply-result/1"
UNDO_RESULT_SCHEMA = "nf-refactor-undo-result/1"
SHOW_SCHEMA = "nf-refactor-show/1"
LIST_SCHEMA = "nf-refactor-list/1"
VERIFY_SCHEMA = "nf-refactor-verify/1"
RESULT_SCHEMA = "nf-refactor-result/1"

DOCS_DIR = "refactor-docs"
PLANS_DIR = "refactor-plans"
RECEIPTS_DIR = "refactor-receipts"
UNDOS_DIR = "refactor-undos"

KINDS = ("id", "section", "term")
ROLES = ("definition", "xref", "section_ref", "index_term", "index_ref", "termref", "see_also", "external_ref")
ROLE_ORDER = {r: i for i, r in enumerate(ROLES)}

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
SECTION_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*$")
URL_RE = re.compile(r"^https?://[^\s\x00-\x1f]+$")
PLAN_ID_RE = re.compile(r"^rfp_[0-9a-f]{16}$")
RECEIPT_ID_RE = re.compile(r"^rfa_[0-9a-f]{16}$")
UNDO_ID_RE = re.compile(r"^rfu_[0-9a-f]{16}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
SAFE_REL_RE = re.compile(r"^refactor-docs/[A-Za-z0-9_.-]+$")

MAX_ID = 64
MAX_SECTION = 24
MAX_TERM = 60
MAX_TITLE = 200
MAX_TEXT = 50000
MAX_LABEL = 80
MAX_REASON = 300
MAX_URL = 500
MAX_ATOMS = 5000

BLOCK_TYPES = ("para", "note", "quote")

DOC_KEYS = {"schema", "title", "topics", "xrefs", "section_refs", "index", "terms", "termrefs", "external_refs"}
TOPIC_KEYS = {"id", "section", "title", "blocks", "see_also"}
BLOCK_KEYS = {"type", "text"}
XREF_KEYS = {"from", "to"}
SREF_KEYS = {"from", "to"}
INDEX_KEYS = {"term", "topics", "sections"}
TERM_KEYS = {"term", "definition"}
TERMREF_KEYS = {"topic", "term"}
EXTERNAL_KEYS = {"from", "url"}

PLAN_KEYS = {"schema", "id", "kind", "old", "new", "root_digest", "targets", "definition_refs", "indexes",
             "external", "broken", "summary", "plan_digest"}
TARGET_KEYS = {"path", "before_digest", "after_digest", "occurrences"}
OCC_KEYS = {"pointer", "role", "old", "new", "before", "after"}
DEFREF_KEYS = {"path", "pointer"}
INDEX_HIT_KEYS = {"path", "pointer", "before", "after"}
EXTERNAL_HIT_KEYS = {"path", "pointer", "from", "url"}
BROKEN_HIT_KEYS = {"path", "pointer", "kind", "from", "target"}
SUMMARY_KEYS = {"targets", "occurrences", "definition_refs", "indexes", "external", "broken"}
BROKEN_KINDS = ("xref", "section_ref", "index_ref", "termref", "see_also")

RECEIPT_KEYS = {"schema", "id", "plan_id", "plan_digest", "kind", "old", "new", "root_digest", "result_digest",
                "result_tree_digest", "occurrences", "targets", "by", "at", "reason", "pre_state", "post_state",
                "receipt_digest"}
STATE_PRE_KEYS = {"tree_digest", "files"}
STATE_PRE_FILE_KEYS = {"path", "sha256", "content_b64"}
STATE_POST_FILE_KEYS = {"path", "sha256"}
TARGET_REF_KEYS = {"path", "before_digest", "after_digest", "occurrences"}

UNDO_KEYS = {"schema", "id", "receipt_id", "receipt_digest", "plan_id", "plan_digest", "restored_tree_digest",
             "undone_tree_digest", "restored_files", "undone_files", "by", "at", "reason", "undo_digest"}

APPLY_RESULT_KEYS = {"schema", "plan_id", "plan_digest", "receipt_id", "receipt_digest", "receipt_path", "plan_path",
                     "written", "already", "applied", "occurrences", "targets", "result_digest", "result_tree_digest",
                     "summary", "receipt"}
UNDO_RESULT_KEYS = {"schema", "receipt_id", "receipt_digest", "plan_id", "plan_digest", "undo_id", "undo_digest",
                    "undo_path", "undo", "written", "restored", "restored_tree_digest", "undone_tree_digest",
                    "restored_files", "receipt"}
SHOW_KEYS = {"schema", "target", "target_kind", "status", "plan", "receipt", "undo", "current_tree_digest",
             "show_digest"}
LIST_KEYS = {"schema", "docs", "plans", "receipts", "undos", "invalid", "counts", "list_digest"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "checks", "verify_digest"}

_FIX = {
    "NF-RF-001": "按 nf refactor --help 与 app/schema/refactor/*.schema.json 修正 kind/old/new、计划对象或 --by/--at/--reason；本次未写任何文件",
    "NF-RF-002": "检查 --root 与计划/回执/撤销 id；nf refactor list 查看已归档计划、回执与撤销记录；本次零写",
    "NF-RF-003": "源文档/回执状态已变化：重新 nf refactor preview 生成新计划，或先 nf refactor show/verify 核对当前状态；已应用的不可重复 apply/undo；本次零写",
    "NF-RF-004": "写操作显式给 --confirm、--by 与 --reason；new 标识符/术语/章节号不能与已有定义/引用冲突；本次零写",
    "NF-RF-005": "不要手改 refactor-plans/、refactor-receipts/、refactor-undos/ 或传入的 plan 对象；从可信副本恢复或重新 preview；fail-closed 零写、不自动修复",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix or _FIX[code], path=path, result=result)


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


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _valid_reason(v: Any) -> bool:
    if v is None:
        return True
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-RF-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-19T04:30:00Z），实际 {at!r}", path="$.at")
    return at


def _by_arg(by: Any) -> str:
    if by is None or by == "":
        _err("NF-RF-004", "apply 必须显式给出 --by（谁批准/执行本次引用重构；零写）", result={"written": False, "gate": "by"})
    if not _valid_label(by):
        _err("NF-RF-001", f"--by 非法（1..{MAX_LABEL} 字符、首尾无空白、无控制符），实际 {by!r}", path="$.by")
    return by


def _reason_arg(reason: Any, *, required: bool = True) -> str | None:
    if reason is None or reason == "":
        if required:
            _err("NF-RF-004", "apply 必须显式给出非空 --reason（本次引用重构的理由；零写）",
                 result={"written": False, "gate": "reason"})
        return None
    if not _valid_reason(reason):
        _err("NF-RF-001", f"--reason 非法（1..{MAX_REASON} 字符、首尾无空白、无控制符），实际 {reason!r}", path="$.reason")
    return reason


def _opt_label(v: Any, *, default: str = "user") -> str:
    if v is None or v == "":
        return default
    if not _valid_label(v):
        _err("NF-RF-001", f"--by 非法（1..{MAX_LABEL} 字符、首尾无空白、无控制符），实际 {v!r}", path="$.by")
    return v


# --------------------------------------------------------------------------- JSON input helpers

def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"重复键 {k!r}")
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError(f"不允许的 JSON 常量 {token}")


def _parse_json_input(text: str, *, what: str) -> Any:
    try:
        value = __import__("json").loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-RF-001", f"{what} 不是合法 JSON: {exc}", result={"invalid_json": str(exc)})
    try:
        canonical_bytes(value)
    except Exception as exc:  # noqa: BLE001
        _err("NF-RF-001", f"{what} 含不可 canonical 的值（浮点/非法类型）: {exc}")
    return value


def read_input_json(source: Any, *, what: str = "--plan") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON 解析；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-RF-001", f"{what} 不能为空")
    if source == "-":
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(source, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-RF-001", f"{what} 文件不存在: {raw}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-RF-001", f"{what} 读取失败: {exc}")
    return _parse_json_input(text, what=what)


def _write_new_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- validation: source docs

def _is_term(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TERM and v == v.strip() and not any(ord(ch) < 32 for ch in v)


def _is_id(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_ID and bool(ID_RE.fullmatch(v))


def _is_section(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_SECTION and bool(SECTION_RE.fullmatch(v))


def _is_url(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_URL and bool(URL_RE.fullmatch(v))


def _bad(msg: str, path: str):
    _err("NF-RF-001", f"源文档结构非法：{msg}", path=path)


def _check_keys(obj: Any, keys: set, required: set, path: str) -> None:
    if not isinstance(obj, dict):
        _bad(f"{path} 必须是对象", path)
    extra = set(obj) - keys
    if extra:
        _bad(f"{path} 含未知字段 {sorted(extra)}（closed）", path)
    missing = required - set(obj)
    if missing:
        _bad(f"{path} 缺字段 {sorted(missing)}", path)


def _validate_doc(doc: Any, path: str) -> None:
    _check_keys(doc, DOC_KEYS, {"schema", "title", "topics"}, "$")
    if doc["schema"] != DOC_SCHEMA:
        _bad(f"$.schema 必须为 {DOC_SCHEMA}", "$.schema")
    if not isinstance(doc["title"], str) or not (1 <= len(doc["title"]) <= MAX_TITLE) or not doc["title"].strip():
        _bad("title 必须是非空字符串（<=200）", "$.title")
    topics = doc["topics"]
    if not isinstance(topics, list) or len(topics) > MAX_ATOMS:
        _bad("topics 必须是数组", "$.topics")
    for i, tp in enumerate(topics):
        p = f"$.topics[{i}]"
        _check_keys(tp, TOPIC_KEYS, {"id", "section", "title", "blocks"}, p)
        if not _is_id(tp["id"]):
            _bad(f"topic id 非法（须匹配 {ID_RE.pattern}，<=64）", p + ".id")
        if not _is_section(tp["section"]):
            _bad("topic section 非法（如 1 / 1.2 / 2.10.3）", p + ".section")
        if not isinstance(tp["title"], str) or not tp["title"].strip() or len(tp["title"]) > MAX_TITLE:
            _bad("topic title 必须非空字符串", p + ".title")
        blocks = tp["blocks"]
        if not isinstance(blocks, list) or len(blocks) > 200:
            _bad("topic blocks 必须是数组（<=200）", p + ".blocks")
        for j, b in enumerate(blocks):
            bp = f"{p}.blocks[{j}]"
            _check_keys(b, BLOCK_KEYS, BLOCK_KEYS, bp)
            if b["type"] not in BLOCK_TYPES:
                _bad(f"block type 必须是 {BLOCK_TYPES} 之一", bp + ".type")
            if not isinstance(b["text"], str) or len(b["text"]) > MAX_TEXT:
                _bad("block text 必须是字符串（<=50000）", bp + ".text")
        if "see_also" in tp:
            sa = tp["see_also"]
            if not isinstance(sa, list) or len(sa) > MAX_ATOMS:
                _bad("see_also 必须是数组", p + ".see_also")
            for j, v in enumerate(sa):
                if not _is_id(v):
                    _bad("see_also 项必须是合法 topic id", f"{p}.see_also[{j}]")
    for key, item_keys, required in (("xrefs", XREF_KEYS, XREF_KEYS), ("section_refs", SREF_KEYS, SREF_KEYS),
                                     ("terms", TERM_KEYS, TERM_KEYS), ("termrefs", TERMREF_KEYS, TERMREF_KEYS),
                                     ("external_refs", EXTERNAL_KEYS, EXTERNAL_KEYS), ("index", INDEX_KEYS, {"term"})):
        if key not in doc:
            continue
        arr = doc[key]
        if not isinstance(arr, list) or len(arr) > MAX_ATOMS:
            _bad(f"{key} 必须是数组", f"$.{key}")
        for i, item in enumerate(arr):
            p = f"$.{key}[{i}]"
            _check_keys(item, item_keys, required, p)
            if key == "xrefs":
                if not _is_id(item["from"]):
                    _bad("xref.from 必须是合法 topic id", p + ".from")
                if not _is_id(item["to"]):
                    _bad("xref.to 必须是合法 topic id（外链请放 external_refs）", p + ".to")
            elif key == "section_refs":
                if not _is_id(item["from"]):
                    _bad("section_ref.from 必须是合法 topic id", p + ".from")
                if not _is_section(item["to"]):
                    _bad("section_ref.to 必须是合法章节号", p + ".to")
            elif key == "terms":
                if not _is_term(item["term"]):
                    _bad("terms[].term 非法（1..60 字符、首尾无空白、无控制符）", p + ".term")
                if not isinstance(item["definition"], str) or not item["definition"].strip() or len(item["definition"]) > 2000:
                    _bad("terms[].definition 必须非空字符串", p + ".definition")
            elif key == "termrefs":
                if not _is_id(item["topic"]):
                    _bad("termrefs[].topic 必须是合法 topic id", p + ".topic")
                if not _is_term(item["term"]):
                    _bad("termrefs[].term 非法", p + ".term")
            elif key == "external_refs":
                if not _is_id(item["from"]):
                    _bad("external_refs[].from 必须是合法 topic id", p + ".from")
                if not _is_url(item["url"]):
                    _bad("external_refs[].url 必须是 http(s) URL", p + ".url")
            elif key == "index":
                if not _is_term(item["term"]):
                    _bad("index[].term 非法", p + ".term")
                for sub, pat, label in (("topics", _is_id, "topic id"), ("sections", _is_section, "章节号")):
                    vals = item.get(sub, [])
                    if not isinstance(vals, list) or len(vals) > MAX_ATOMS:
                        _bad(f"index[].{sub} 必须是数组", f"{p}.{sub}")
                    for j, v in enumerate(vals):
                        if not pat(v):
                            _bad(f"index[].{sub}[{j}] 必须是合法 {label}", f"{p}.{sub}[{j}]")


def _validate_root_docs(docs: dict[str, dict]) -> None:
    seen_ids: dict[str, str] = {}
    seen_sections: dict[str, str] = {}
    seen_terms: dict[str, str] = {}
    for path in sorted(docs):
        doc = docs[path]
        for i, tp in enumerate(doc["topics"]):
            if tp["id"] in seen_ids:
                _bad(f"topic id 重复: {tp['id']!r}（另见 {seen_ids[tp['id']]}）", f"$.topics[{i}].id")
            seen_ids[tp["id"]] = f"{path}:$.topics[{i}].id"
            if tp["section"] in seen_sections:
                _bad(f"section 重复: {tp['section']!r}（另见 {seen_sections[tp['section']]}）", f"$.topics[{i}].section")
            seen_sections[tp["section"]] = f"{path}:$.topics[{i}].section"
        for i, tm in enumerate(doc.get("terms", [])):
            if tm["term"] in seen_terms:
                _bad(f"term 定义重复: {tm['term']!r}（另见 {seen_terms[tm['term']]}）", f"$.terms[{i}].term")
            seen_terms[tm["term"]] = f"{path}:$.terms[{i}].term"


# --------------------------------------------------------------------------- scanning

def _scan_doc(doc: dict, kind: str, target: str) -> list[tuple[str, str]]:
    """返回某文档中所有结构化字段值等于 target 的 (pointer, role)，按 (role 序, pointer) 排序。"""
    hits: list[tuple[str, str]] = []
    if kind == "id":
        for i, tp in enumerate(doc["topics"]):
            if tp["id"] == target:
                hits.append((f"$.topics[{i}].id", "definition"))
            for j, v in enumerate(tp.get("see_also", [])):
                if v == target:
                    hits.append((f"$.topics[{i}].see_also[{j}]", "see_also"))
        for i, x in enumerate(doc.get("xrefs", [])):
            if x["from"] == target:
                hits.append((f"$.xrefs[{i}].from", "xref"))
            if x["to"] == target:
                hits.append((f"$.xrefs[{i}].to", "xref"))
        for i, x in enumerate(doc.get("section_refs", [])):
            if x["from"] == target:
                hits.append((f"$.section_refs[{i}].from", "xref"))
        for i, ix in enumerate(doc.get("index", [])):
            for j, v in enumerate(ix.get("topics", [])):
                if v == target:
                    hits.append((f"$.index[{i}].topics[{j}]", "index_ref"))
        for i, tr in enumerate(doc.get("termrefs", [])):
            if tr["topic"] == target:
                hits.append((f"$.termrefs[{i}].topic", "termref"))
        for i, ex in enumerate(doc.get("external_refs", [])):
            if ex["from"] == target:
                hits.append((f"$.external_refs[{i}].from", "external_ref"))
    elif kind == "section":
        for i, tp in enumerate(doc["topics"]):
            if tp["section"] == target:
                hits.append((f"$.topics[{i}].section", "definition"))
        for i, x in enumerate(doc.get("section_refs", [])):
            if x["to"] == target:
                hits.append((f"$.section_refs[{i}].to", "section_ref"))
        for i, ix in enumerate(doc.get("index", [])):
            for j, v in enumerate(ix.get("sections", [])):
                if v == target:
                    hits.append((f"$.index[{i}].sections[{j}]", "index_ref"))
    elif kind == "term":
        for i, tm in enumerate(doc.get("terms", [])):
            if tm["term"] == target:
                hits.append((f"$.terms[{i}].term", "definition"))
        for i, ix in enumerate(doc.get("index", [])):
            if ix["term"] == target:
                hits.append((f"$.index[{i}].term", "index_term"))
        for i, tr in enumerate(doc.get("termrefs", [])):
            if tr["term"] == target:
                hits.append((f"$.termrefs[{i}].term", "termref"))
    hits.sort(key=lambda h: (ROLE_ORDER[h[1]], h[0]))
    return hits


def _known_values(docs: dict[str, dict], kind: str) -> set[str]:
    vals: set[str] = set()
    for doc in docs.values():
        if kind == "id":
            for tp in doc["topics"]:
                vals.add(tp["id"])
                vals.update(tp.get("see_also", []))
            for x in doc.get("xrefs", []):
                vals.add(x["from"])
                vals.add(x["to"])
            for x in doc.get("section_refs", []):
                vals.add(x["from"])
            for ix in doc.get("index", []):
                vals.update(ix.get("topics", []))
            for tr in doc.get("termrefs", []):
                vals.add(tr["topic"])
            for ex in doc.get("external_refs", []):
                vals.add(ex["from"])
        elif kind == "section":
            for tp in doc["topics"]:
                vals.add(tp["section"])
            for x in doc.get("section_refs", []):
                vals.add(x["to"])
            for ix in doc.get("index", []):
                vals.update(ix.get("sections", []))
        else:
            for tm in doc.get("terms", []):
                vals.add(tm["term"])
            for ix in doc.get("index", []):
                vals.add(ix["term"])
            for tr in doc.get("termrefs", []):
                vals.add(tr["term"])
    return vals


def _hash_files(file_map: dict[str, bytes]) -> list[dict]:
    return [{"path": p, "sha256": sha256_hex(file_map[p])} for p in sorted(file_map)]


def _tree_digest(files: list[dict]) -> str:
    return digest({"schema": "nf-refactor-tree/1", "files": [{"path": f["path"], "sha256": f["sha256"]} for f in files]})


def _docs_root_digest(file_map: dict[str, bytes]) -> str:
    docs = {p: b for p, b in file_map.items() if SAFE_REL_RE.fullmatch(p) and p.count("/") == 1}
    return digest({"schema": "nf-refactor-root/1", "files": _hash_files(docs)})


# --------------------------------------------------------------------------- pointer helpers

def _pointer_tokens(pointer: str) -> list[tuple[str, Any]]:
    if not isinstance(pointer, str) or not pointer.startswith("$."):
        _err("NF-RF-005", f"计划 occurrence pointer 非法: {pointer!r}")
    rest = pointer[2:]
    tokens: list[tuple[str, Any]] = []
    pos = 0
    tok_re = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[([0-9]+)\]")
    expect_key = True
    for m in tok_re.finditer(rest):
        if m.start() != pos:
            _err("NF-RF-005", f"计划 occurrence pointer 无法解析: {pointer!r}")
        pos = m.end()
        if m.group(1) is not None:
            if not expect_key:
                _err("NF-RF-005", f"计划 occurrence pointer 无法解析: {pointer!r}")
            tokens.append(("key", m.group(1)))
            expect_key = False
            if not rest[pos:].startswith(".") and not rest[pos:].startswith("[") and pos != len(rest):
                _err("NF-RF-005", f"计划 occurrence pointer 无法解析: {pointer!r}")
        else:
            tokens.append(("idx", int(m.group(2))))
            expect_key = False
        if rest[pos:].startswith("."):
            pos += 1
            expect_key = True
    if pos != len(rest) or not tokens or expect_key:
        _err("NF-RF-005", f"计划 occurrence pointer 无法解析: {pointer!r}")
    return tokens


def _pointer_set(doc: Any, pointer: str, expected: Any, new: Any) -> None:
    tokens = _pointer_tokens(pointer)
    cur = doc
    for kind, tok in tokens[:-1]:
        if kind == "key":
            if not isinstance(cur, dict) or tok not in cur:
                _err("NF-RF-005", f"计划 occurrence pointer 目标不存在: {pointer}")
            cur = cur[tok]
        else:
            if not isinstance(cur, list) or tok >= len(cur):
                _err("NF-RF-005", f"计划 occurrence pointer 目标不存在: {pointer}")
            cur = cur[tok]
    kind, tok = tokens[-1]
    if kind == "key":
        if not isinstance(cur, dict) or tok not in cur:
            _err("NF-RF-005", f"计划 occurrence pointer 目标不存在: {pointer}")
        if cur[tok] != expected:
            _err("NF-RF-005", f"计划 occurrence {pointer} 当前值 {cur[tok]!r} 与计划 old {expected!r} 不一致（篡改/过期）")
        cur[tok] = new
    else:
        if not isinstance(cur, list) or tok >= len(cur):
            _err("NF-RF-005", f"计划 occurrence pointer 目标不存在: {pointer}")
        if cur[tok] != expected:
            _err("NF-RF-005", f"计划 occurrence {pointer} 当前值 {cur[tok]!r} 与计划 old {expected!r} 不一致（篡改/过期）")
        cur[tok] = new


# --------------------------------------------------------------------------- plan computation

def _check_kind_args(kind: Any, old: Any, new: Any) -> None:
    if kind not in KINDS:
        _err("NF-RF-001", f"kind 必须是 {'|'.join(KINDS)} 之一，实际 {kind!r}", path="$.kind")
    if not isinstance(old, str) or not old:
        _err("NF-RF-001", "old 必须是非空字符串", path="$.old")
    if not isinstance(new, str) or not new:
        _err("NF-RF-001", "new 必须是非空字符串", path="$.new")
    if kind == "id":
        ok_old, ok_new, label = _is_id(old), _is_id(new), "topic id"
    elif kind == "section":
        ok_old, ok_new, label = _is_section(old), _is_section(new), "章节号"
    else:
        ok_old, ok_new, label = _is_term(old), _is_term(new), "术语"
    if not ok_old:
        _err("NF-RF-001", f"old 不是合法{label}: {old!r}", path="$.old")
    if not ok_new:
        _err("NF-RF-001", f"new 不是合法{label}: {new!r}", path="$.new")
    if old == new:
        _err("NF-RF-001", "old 与 new 相同，无需重构（拒绝生成空计划）", path="$.new")


def _validate_sources(file_map: dict[str, bytes]) -> dict[str, dict]:
    docs: dict[str, dict] = {}
    for p in sorted(file_map):
        if not SAFE_REL_RE.fullmatch(p):
            continue
        raw = file_map[p]
        try:
            obj = loads_strict(raw)
        except JsonParseError as exc:
            _err("NF-RF-001", f"源文档 {p} 不是合法 JSON: {exc}", path=p, result={"written": False})
        _validate_doc(obj, p)
        docs[p] = obj
    _validate_root_docs(docs)
    return docs


def plan_digest_of(plan: dict) -> str:
    return digest({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})


def receipt_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "receipt_digest"})


def undo_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "undo_digest"})


def receipt_id_for(plan_id: str, plan_digest: str, by: str, at: str, reason: str) -> str:
    return "rfa_" + digest({"schema": "nf-refactor-apply-id/1", "plan_id": plan_id, "plan_digest": plan_digest,
                            "by": by, "at": at, "reason": reason})[:16]


def undo_id_for(receipt_id: str, receipt_digest: str, by: str, at: str, reason: str) -> str:
    return "rfu_" + digest({"schema": "nf-refactor-undo-id/1", "receipt_id": receipt_id,
                            "receipt_digest": receipt_digest, "by": by, "at": at, "reason": reason})[:16]


def result_digest_for(plan_id: str, plan_digest: str, result_tree_digest: str, targets: list[dict]) -> str:
    return digest({"schema": RESULT_SCHEMA, "plan_id": plan_id, "plan_digest": plan_digest,
                   "result_tree_digest": result_tree_digest, "targets": targets})


def _compute_plan(file_map: dict[str, bytes], kind: Any, old: Any, new: Any) -> dict:
    _check_kind_args(kind, old, new)
    docs = _validate_sources(file_map)
    # 定义必须存在（id: topic id；section: topic section；term: terms[].term）
    definitions: list[tuple[str, str]] = []
    for path in sorted(docs):
        for ptr, role in _scan_doc(docs[path], kind, old):
            if role == "definition":
                definitions.append((path, ptr))
    if not definitions:
        label = {"id": "主题 ID", "section": "章节号", "term": "术语"}[kind]
        _err("NF-RF-002", f"old {label} {old!r} 在文档根中没有任何定义，无法重构（不生成计划、零写）",
             result={"defined": False, "written": False, "old": old, "kind": kind})
    # new 冲突：已作为定义或引用出现 → 拒绝
    if new in _known_values(docs, kind):
        _err("NF-RF-004", f"new {new!r} 已存在于文档根（已有定义或引用），冲突拒绝（不生成计划、零写）",
             result={"conflict": True, "written": False, "kind": kind, "new": new})
    targets: list[dict] = []
    definition_refs: list[dict] = []
    indexes: list[dict] = []
    total = 0
    for path in sorted(docs):
        doc = docs[path]
        hits = _scan_doc(doc, kind, old)
        if not hits:
            continue
        occurrences: list[dict] = []
        new_doc = copy.deepcopy(doc)
        for ptr, role in hits:
            _pointer_set(new_doc, ptr, old, new)
            occurrences.append({"pointer": ptr, "role": role, "old": old, "new": new, "before": old, "after": new})
            if role == "definition":
                definition_refs.append({"path": path, "pointer": ptr})
            elif role in ("index_term", "index_ref"):
                indexes.append({"path": path, "pointer": ptr, "before": old, "after": new})
        # 旧残留必须为 0；new 引用数须等于命中数（防漏改/错改）
        if _scan_doc(new_doc, kind, old):
            _err("NF-RF-005", f"内部自检失败：{path} 改写后仍残留 old {old!r}")
        if len(_scan_doc(new_doc, kind, new)) != len(hits):
            _err("NF-RF-005", f"内部自检失败：{path} 改写后 new {new!r} 命中数不一致")
        new_bytes = canonical_bytes(new_doc)
        targets.append({"path": path, "before_digest": sha256_hex(file_map[path]),
                        "after_digest": sha256_hex(new_bytes), "occurrences": occurrences})
        total += len(occurrences)
    external: list[dict] = []
    for path in sorted(docs):
        for i, ex in enumerate(docs[path].get("external_refs", [])):
            external.append({"path": path, "pointer": f"$.external_refs[{i}]", "from": ex["from"], "url": ex["url"]})
    ids = {tp["id"] for d in docs.values() for tp in d["topics"]}
    sections = {tp["section"] for d in docs.values() for tp in d["topics"]}
    terms = {tm["term"] for d in docs.values() for tm in d.get("terms", [])}
    broken: list[dict] = []
    for path in sorted(docs):
        d = docs[path]
        for i, x in enumerate(d.get("xrefs", [])):
            if x["to"] not in ids:
                broken.append({"path": path, "pointer": f"$.xrefs[{i}].to", "kind": "xref", "from": x["from"], "target": x["to"]})
        for i, x in enumerate(d.get("section_refs", [])):
            if x["to"] not in sections:
                broken.append({"path": path, "pointer": f"$.section_refs[{i}].to", "kind": "section_ref", "from": x["from"], "target": x["to"]})
        for i, ix in enumerate(d.get("index", [])):
            for j, v in enumerate(ix.get("topics", [])):
                if v not in ids:
                    broken.append({"path": path, "pointer": f"$.index[{i}].topics[{j}]", "kind": "index_ref", "from": ix["term"], "target": v})
            for j, v in enumerate(ix.get("sections", [])):
                if v not in sections:
                    broken.append({"path": path, "pointer": f"$.index[{i}].sections[{j}]", "kind": "index_ref", "from": ix["term"], "target": v})
        for i, tr in enumerate(d.get("termrefs", [])):
            if tr["term"] not in terms:
                broken.append({"path": path, "pointer": f"$.termrefs[{i}].term", "kind": "termref", "from": tr["topic"], "target": tr["term"]})
        for i, tp in enumerate(d.get("topics", [])):
            for j, v in enumerate(tp.get("see_also", [])):
                if v not in ids:
                    broken.append({"path": path, "pointer": f"$.topics[{i}].see_also[{j}]", "kind": "see_also", "from": tp["id"], "target": v})
    broken.sort(key=lambda b: (b["path"], b["pointer"]))
    summary = {"targets": len(targets), "occurrences": total, "definition_refs": len(definition_refs),
               "indexes": len(indexes), "external": len(external), "broken": len(broken)}
    plan = {
        "schema": PLAN_SCHEMA,
        "kind": kind,
        "old": old,
        "new": new,
        "root_digest": _docs_root_digest(file_map),
        "targets": targets,
        "definition_refs": definition_refs,
        "indexes": indexes,
        "external": external,
        "broken": broken,
        "summary": summary,
    }
    pd = plan_digest_of(plan)
    plan["plan_digest"] = pd
    plan["id"] = "rfp_" + pd[:16]
    return {k: plan[k] for k in ("schema", "id", "kind", "old", "new", "root_digest", "targets", "definition_refs",
                                 "indexes", "external", "broken", "summary", "plan_digest")}


def _check_plan_shape(plan: Any) -> None:
    def bad(msg: str, path: str = "$"):
        _err("NF-RF-001", f"plan 结构非法：{msg}", path=path)

    if not isinstance(plan, dict):
        bad("plan 必须是 JSON 对象")
    if set(plan) != PLAN_KEYS:
        bad(f"plan 顶层字段必须恰为 {sorted(PLAN_KEYS)}，实际 {sorted(plan)}")
    if plan["schema"] != PLAN_SCHEMA:
        bad(f"$.schema 必须为 {PLAN_SCHEMA}", "$.schema")
    if not isinstance(plan["id"], str) or not PLAN_ID_RE.fullmatch(plan["id"]):
        bad("$.id 必须 rfp_<16hex>", "$.id")
    if plan["kind"] not in KINDS:
        bad("$.kind 非法", "$.kind")
    if not isinstance(plan["old"], str) or not isinstance(plan["new"], str) or not plan["old"] or not plan["new"]:
        bad("$.old/$.new 必须非空字符串")
    for k in ("root_digest", "plan_digest"):
        if not _hex64(plan[k]):
            bad(f"$.{k} 必须 64 位小写 hex", f"$.{k}")
    if not isinstance(plan["targets"], list):
        bad("$.targets 必须是数组", "$.targets")
    for i, t in enumerate(plan["targets"]):
        tp = f"$.targets[{i}]"
        if not isinstance(t, dict) or set(t) != TARGET_KEYS:
            bad("target 字段必须恰为 path/before_digest/after_digest/occurrences", tp)
        if not isinstance(t["path"], str) or not SAFE_REL_RE.fullmatch(t["path"]):
            bad("target.path 必须是 refactor-docs/<name> 下的安全相对路径", tp + ".path")
        if not _hex64(t["before_digest"]) or not _hex64(t["after_digest"]):
            bad("target before_digest/after_digest 必须 64 位 hex", tp)
        if not isinstance(t["occurrences"], list):
            bad("target.occurrences 必须是数组", tp + ".occurrences")
        for j, o in enumerate(t["occurrences"]):
            op = f"{tp}.occurrences[{j}]"
            if not isinstance(o, dict) or set(o) != OCC_KEYS:
                bad("occurrence 字段必须恰为 pointer/role/old/new/before/after", op)
            if not isinstance(o["pointer"], str) or not o["pointer"].startswith("$."):
                bad("occurrence.pointer 非法", op + ".pointer")
            if o["role"] not in ROLES:
                bad("occurrence.role 非法", op + ".role")
            for k in ("old", "new", "before", "after"):
                if not isinstance(o[k], str):
                    bad(f"occurrence.{k} 必须字符串", op + "." + k)
    for key, keys in (("definition_refs", DEFREF_KEYS), ("indexes", INDEX_HIT_KEYS), ("external", EXTERNAL_HIT_KEYS),
                      ("broken", BROKEN_HIT_KEYS)):
        if not isinstance(plan[key], list):
            bad(f"$.{key} 必须是数组", f"$.{key}")
        for i, item in enumerate(plan[key]):
            if not isinstance(item, dict) or set(item) != keys:
                bad(f"{key}[{i}] 字段必须恰为 {sorted(keys)}", f"$.{key}[{i}]")
            for k, v in item.items():
                if not isinstance(v, str) or not v:
                    bad(f"{key}[{i}].{k} 必须非空字符串", f"$.{key}[{i}].{k}")
    if not isinstance(plan["summary"], dict) or set(plan["summary"]) != SUMMARY_KEYS:
        bad("summary 字段必须恰为 " + ",".join(sorted(SUMMARY_KEYS)), "$.summary")
    for k, v in plan["summary"].items():
        if not _is_int(v) or v < 0:
            bad(f"summary.{k} 必须非负整数", "$.summary." + k)


# --------------------------------------------------------------------------- filesystem helpers

def _docs_dir(root: Path) -> Path:
    return root / DOCS_DIR


def _content_bytes(root: Path) -> dict[str, bytes]:
    """refactor-docs/** 下全部普通文件（相对 root 的 POSIX 路径 → 原始字节）。缺目录返回空。"""
    base = _docs_dir(root)
    if not base.exists():
        return {}
    if base.is_symlink() or not base.is_dir():
        _err("NF-RF-001", f"{DOCS_DIR} 不是普通目录（拒绝 symlink/文件）", path=DOCS_DIR)
    out: dict[str, bytes] = {}
    stack = [base]
    while stack:
        cur = stack.pop()
        for child in sorted(cur.iterdir(), key=lambda p: p.name):
            if child.is_symlink():
                _err("NF-RF-001", f"{DOCS_DIR} 内不允许 symlink: {child.name}", path=DOCS_DIR)
            if child.is_dir():
                stack.append(child)
            elif child.is_file():
                rel = child.relative_to(root).as_posix()
                out[rel] = child.read_bytes()
    return dict(sorted(out.items()))


def _json_docs(file_map: dict[str, bytes]) -> dict[str, bytes]:
    return {p: b for p, b in file_map.items() if SAFE_REL_RE.fullmatch(p)}


def _state_files(file_map: dict[str, bytes]) -> list[dict]:
    return [{"path": p, "sha256": sha256_hex(file_map[p])} for p in sorted(file_map)]


def _state_digest(file_map: dict[str, bytes]) -> str:
    return _tree_digest(_state_files(file_map))


def _stored_load(path: Path, *, what: str) -> dict:
    """读取存储的 canonical JSON 记录；缺失 → NF-RF-002；非普通文件/非 canonical/坏 JSON → 005。"""
    if not path.exists() and not path.is_symlink():
        _err("NF-RF-002", f"{what} 不存在: {path.name}", result={"missing": what, "written": False})
    if path.is_symlink() or not path.is_file():
        _err("NF-RF-005", f"{what} 不是普通文件（疑似篡改）: {path.name}", result={"tamper": what})
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-RF-005", f"{what} 读取失败: {exc}", result={"tamper": what})
    try:
        obj = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-RF-005", f"{what} 不是合法 JSON: {exc}", result={"tamper": what})
    try:
        if canonical_bytes(obj) != raw:
            _err("NF-RF-005", f"{what} 不是 canonical JSON 字节（已重写/改动）", result={"tamper": what})
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        _err("NF-RF-005", f"{what} 不可 canonical: {exc}", result={"tamper": what})
    if not isinstance(obj, dict):
        _err("NF-RF-005", f"{what} 必须是 JSON 对象", result={"tamper": what})
    return obj


def _stored_try(path: Path) -> dict:
    """list 用：读取 canonical 存储记录，失败抛 AppError（由调用方收集 invalid）。"""
    return _stored_load(path, what=path.name)


def _receipt_paths(root: Path) -> list[Path]:
    d = root / RECEIPTS_DIR
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json")


def _plan_path(root: Path, plan_id: str) -> Path:
    return root / PLANS_DIR / (plan_id + ".json")


def _receipt_path(root: Path, receipt_id: str) -> Path:
    return root / RECEIPTS_DIR / (receipt_id + ".json")


def _undo_path(root: Path, receipt_id: str) -> Path:
    return root / UNDOS_DIR / (receipt_id + ".json")


def _find_receipt_for_plan(root: Path, plan_id: str) -> dict | None:
    for p in _receipt_paths(root):
        if p.stat().st_size > 2_000_000:
            continue
        try:
            rec = _stored_load(p, what="receipt")
        except AppError:
            continue
        if rec.get("plan_id") == plan_id:
            return rec
    return None


# --------------------------------------------------------------------------- shape checks: receipt / undo

def _check_state_files(files: Any, *, pre: bool, msg: str) -> None:
    if not isinstance(files, list):
        _err("NF-RF-005", f"{msg}：files 必须是数组", result={"tamper": msg})
    keys = STATE_PRE_FILE_KEYS if pre else STATE_POST_FILE_KEYS
    for i, f in enumerate(files):
        if not isinstance(f, dict) or set(f) != keys:
            _err("NF-RF-005", f"{msg}：files[{i}] 字段非法", result={"tamper": msg})
        if not isinstance(f["path"], str) or not SAFE_REL_RE.fullmatch(f["path"]):
            _err("NF-RF-005", f"{msg}：files[{i}].path 非法", result={"tamper": msg})
        if not _hex64(f["sha256"]):
            _err("NF-RF-005", f"{msg}：files[{i}].sha256 非法", result={"tamper": msg})
        if pre and (not isinstance(f["content_b64"], str) or not f["content_b64"]):
            _err("NF-RF-005", f"{msg}：files[{i}].content_b64 非法", result={"tamper": msg})


def _check_receipt_shape(rec: Any) -> None:
    def bad(msg: str):
        _err("NF-RF-005", f"receipt 结构非法（疑似篡改）：{msg}", result={"tamper": "receipt"})

    if not isinstance(rec, dict) or set(rec) != RECEIPT_KEYS:
        bad("字段集不符 closed receipt schema")
    if rec["schema"] != RECEIPT_SCHEMA:
        bad("schema")
    if not isinstance(rec["id"], str) or not RECEIPT_ID_RE.fullmatch(rec["id"]):
        bad("id")
    if not isinstance(rec["plan_id"], str) or not PLAN_ID_RE.fullmatch(rec["plan_id"]):
        bad("plan_id")
    if rec["kind"] not in KINDS:
        bad("kind")
    if not isinstance(rec["old"], str) or not isinstance(rec["new"], str):
        bad("old/new")
    for k in ("plan_digest", "root_digest", "result_digest", "result_tree_digest", "receipt_digest"):
        if not _hex64(rec[k]):
            bad(k)
    if not _is_int(rec["occurrences"]) or rec["occurrences"] < 1:
        bad("occurrences")
    if not isinstance(rec["targets"], list) or not rec["targets"]:
        bad("targets")
    for t in rec["targets"]:
        if not isinstance(t, dict) or set(t) != TARGET_REF_KEYS:
            bad("targets[]")
        if not isinstance(t["path"], str) or not SAFE_REL_RE.fullmatch(t["path"]):
            bad("targets[].path")
        if not _hex64(t["before_digest"]) or not _hex64(t["after_digest"]):
            bad("targets[] digest")
        if not _is_int(t["occurrences"]) or t["occurrences"] < 1:
            bad("targets[].occurrences")
    if not isinstance(rec["by"], str) or not _valid_label(rec["by"]):
        bad("by")
    if not isinstance(rec["at"], str) or not _valid_at(rec["at"]):
        bad("at")
    if not isinstance(rec["reason"], str) or not _valid_reason(rec["reason"]):
        bad("reason")
    pre = rec["pre_state"]
    if not isinstance(pre, dict) or set(pre) != STATE_PRE_KEYS or not _hex64(pre.get("tree_digest")):
        bad("pre_state")
    _check_state_files(pre["files"], pre=True, msg="pre_state")
    post = rec["post_state"]
    if not isinstance(post, dict) or set(post) != STATE_PRE_KEYS or not _hex64(post.get("tree_digest")):
        bad("post_state")
    _check_state_files(post["files"], pre=False, msg="post_state")


def _check_undo_shape(rec: Any) -> None:
    def bad(msg: str):
        _err("NF-RF-005", f"undo 记录结构非法（疑似篡改）：{msg}", result={"tamper": "undo"})

    if not isinstance(rec, dict) or set(rec) != UNDO_KEYS:
        bad("字段集不符 closed undo schema")
    if rec["schema"] != UNDO_SCHEMA:
        bad("schema")
    for k in ("id",):
        if not isinstance(rec[k], str) or not UNDO_ID_RE.fullmatch(rec[k]):
            bad(k)
    for k in ("receipt_id",):
        if not isinstance(rec[k], str) or not RECEIPT_ID_RE.fullmatch(rec[k]):
            bad(k)
    for k in ("plan_id",):
        if not isinstance(rec[k], str) or not PLAN_ID_RE.fullmatch(rec[k]):
            bad(k)
    for k in ("receipt_digest", "plan_digest", "restored_tree_digest", "undone_tree_digest", "undo_digest"):
        if not _hex64(rec[k]):
            bad(k)
    for k in ("restored_files", "undone_files"):
        if not _is_int(rec[k]) or rec[k] < 0:
            bad(k)
    if not isinstance(rec["by"], str) or not _valid_label(rec["by"]):
        bad("by")
    if not isinstance(rec["at"], str) or not _valid_at(rec["at"]):
        bad("at")
    if rec["reason"] is not None and (not isinstance(rec["reason"], str) or not _valid_reason(rec["reason"])):
        bad("reason")


# --------------------------------------------------------------------------- applying plan to a bytes map

def _apply_plan_to_map(file_map: dict[str, bytes], plan: dict) -> dict[str, bytes]:
    """按 plan 把 old→new 写入内存 file_map 副本；校验 before/after digest、旧残留 0、new 一致。"""
    out = dict(file_map)
    for t in plan["targets"]:
        path = t["path"]
        if path not in file_map:
            _err("NF-RF-003", f"target 文件缺失: {path}", result={"stale": True, "written": False, "path": path})
        raw = file_map[path]
        if sha256_hex(raw) != t["before_digest"]:
            _err("NF-RF-003", f"target {path} 字节摘要与计划 before_digest 不一致（stale）",
                 result={"stale": True, "written": False, "path": path})
        try:
            doc = loads_strict(raw)
        except JsonParseError as exc:
            _err("NF-RF-005", f"target {path} 不是合法 JSON: {exc}", result={"tamper": "target"})
        for occ in t["occurrences"]:
            _pointer_set(doc, occ["pointer"], occ["old"], occ["new"])
        if _scan_doc(doc, plan["kind"], plan["old"]):
            _err("NF-RF-005", f"改写后 {path} 仍残留 old {plan['old']!r}（防漏改自检失败）", result={"tamper": "residual"})
        if len(_scan_doc(doc, plan["kind"], plan["new"])) != len(t["occurrences"]):
            _err("NF-RF-005", f"改写后 {path} 的 new 引用数与计划命中数不一致", result={"tamper": "newrefs"})
        new_bytes = canonical_bytes(doc)
        if sha256_hex(new_bytes) != t["after_digest"]:
            _err("NF-RF-005", f"target {path} 改写后字节摘要与计划 after_digest 不一致（篡改/漏改）",
                 result={"tamper": "after_digest", "path": path})
        out[path] = new_bytes
    return out


def _decode_pre_state(rec: dict) -> dict[str, bytes]:
    pre = rec["pre_state"]
    files: dict[str, bytes] = {}
    for entry in pre["files"]:
        try:
            raw = base64.b64decode(entry["content_b64"], validate=True)
        except Exception:  # noqa: BLE001
            _err("NF-RF-005", "receipt.pre_state content_b64 无法解码（疑似篡改）", result={"tamper": "pre_state"})
        if sha256_hex(raw) != entry["sha256"]:
            _err("NF-RF-005", f"receipt.pre_state {entry['path']} 字节摘要不符（疑似篡改）", result={"tamper": "pre_state"})
        files[entry["path"]] = raw
    if _tree_digest(_state_files(files)) != pre["tree_digest"]:
        _err("NF-RF-005", "receipt.pre_state tree_digest 与 files 不一致（疑似篡改）", result={"tamper": "pre_state"})
    for entry in rec["post_state"]["files"]:
        if entry["path"] not in files:
            _err("NF-RF-005", f"receipt.post_state 含 pre_state 没有的路径 {entry['path']}（疑似篡改）", result={"tamper": "post_state"})
    if _tree_digest(rec["post_state"]["files"]) != rec["post_state"]["tree_digest"]:
        _err("NF-RF-005", "receipt.post_state tree_digest 与 files 不一致（疑似篡改）", result={"tamper": "post_state"})
    return files


def _validate_receipt_evidence(root: Path, rec: dict) -> tuple[dict, dict[str, bytes]]:
    """完整重算 receipt：自身摘要/id/result_digest、pre_state 解码、存档 plan、应用后 post_state。返回 (plan, pre_map)。"""
    _check_receipt_shape(rec)
    if receipt_digest_of(rec) != rec["receipt_digest"]:
        _err("NF-RF-005", "receipt_digest 与内容不一致（receipt 被改）", result={"tamper": "receipt_digest"})
    if rec["id"] != receipt_id_for(rec["plan_id"], rec["plan_digest"], rec["by"], rec["at"], rec["reason"]):
        _err("NF-RF-005", "receipt.id 与 plan/by/at/reason 派生不一致（receipt 被改）", result={"tamper": "receipt_id"})
    pre_map = _decode_pre_state(rec)
    plan_path = _plan_path(root, rec["plan_id"])
    if not plan_path.exists() and not plan_path.is_symlink():
        _err("NF-RF-005", f"receipt {rec['id']} 的存档 plan {rec['plan_id']} 缺失（被删/篡改）", result={"tamper": "plan_missing"})
    plan = _stored_load(plan_path, what="plan archive")
    _check_plan_shape(plan)
    if plan_digest_of(plan) != plan["plan_digest"] or plan["id"] != "rfp_" + plan["plan_digest"][:16]:
        _err("NF-RF-005", "存档 plan 的 plan_digest/id 不一致（被改）", result={"tamper": "plan"})
    if plan["plan_digest"] != rec["plan_digest"] or plan["id"] != rec["plan_id"]:
        _err("NF-RF-005", "存档 plan 与 receipt.plan_digest/plan_id 不一致", result={"tamper": "plan"})
    if plan["kind"] != rec["kind"] or plan["old"] != rec["old"] or plan["new"] != rec["new"]:
        _err("NF-RF-005", "存档 plan kind/old/new 与 receipt 不一致", result={"tamper": "plan"})
    recomputed = _compute_plan(_json_docs(pre_map), plan["kind"], plan["old"], plan["new"])
    if recomputed != plan:
        _err("NF-RF-005", "存档 plan 与 pre_state 源文档重新计算不一致（被改/漏改）", result={"tamper": "plan_recompute"})
    expected_post = _apply_plan_to_map(pre_map, plan)
    post_files = _state_files(expected_post)
    if post_files != rec["post_state"]["files"]:
        _err("NF-RF-005", "receipt.post_state 与按 plan 应用 pre_state 的结果不一致（疑似篡改）", result={"tamper": "post_state"})
    if _tree_digest(post_files) != rec["result_tree_digest"]:
        _err("NF-RF-005", "receipt.result_tree_digest 与 post_state 不一致", result={"tamper": "result_tree_digest"})
    expected_targets = [{"path": t["path"], "before_digest": t["before_digest"], "after_digest": t["after_digest"],
                         "occurrences": len(t["occurrences"])} for t in plan["targets"]]
    if rec["targets"] != expected_targets:
        _err("NF-RF-005", "receipt.targets 与存档 plan 不一致", result={"tamper": "targets"})
    if rec["occurrences"] != plan["summary"]["occurrences"]:
        _err("NF-RF-005", "receipt.occurrences 与 plan.summary 不一致", result={"tamper": "occurrences"})
    if rec["root_digest"] != plan["root_digest"]:
        _err("NF-RF-005", "receipt.root_digest 与 plan.root_digest 不一致", result={"tamper": "root_digest"})
    rd = result_digest_for(rec["plan_id"], rec["plan_digest"], rec["result_tree_digest"], rec["targets"])
    if rd != rec["result_digest"]:
        _err("NF-RF-005", "receipt.result_digest 与内容不一致", result={"tamper": "result_digest"})
    return plan, pre_map


def _load_undo(root: Path, receipt_id: str, *, required_shape: bool = True) -> dict | None:
    p = _undo_path(root, receipt_id)
    if not p.exists() and not p.is_symlink():
        return None
    rec = _stored_load(p, what="undo")
    _check_undo_shape(rec)
    if undo_digest_of(rec) != rec["undo_digest"]:
        _err("NF-RF-005", "undo_digest 与 undo 记录内容不一致（被改）", result={"tamper": "undo_digest"})
    return rec


def _check_undo_binding(undo: dict, receipt: dict) -> None:
    if (undo["receipt_id"] != receipt["id"] or undo["receipt_digest"] != receipt["receipt_digest"]
            or undo["plan_id"] != receipt["plan_id"] or undo["plan_digest"] != receipt["plan_digest"]
            or undo["restored_tree_digest"] != receipt["pre_state"]["tree_digest"]
            or undo["undone_tree_digest"] != receipt["post_state"]["tree_digest"]
            or undo["restored_files"] != len(receipt["pre_state"]["files"])
            or undo["undone_files"] != len(receipt["post_state"]["files"])):
        _err("NF-RF-005", "undo 记录与 receipt 不一致（疑似篡改）", result={"tamper": "undo_binding"})
    if undo["id"] != undo_id_for(undo["receipt_id"], undo["receipt_digest"], undo["by"], undo["at"], undo["reason"]):
        _err("NF-RF-005", "undo.id 与 receipt/by/at/reason 派生不一致（被改）", result={"tamper": "undo_id"})


# --------------------------------------------------------------------------- public: preview

def preview(root: Path | str, kind: Any, old: Any, new: Any) -> dict:
    """只读零写：扫描真实内容根 refactor-docs/*.json，输出 nf-refactor-plan/1（确定 plan_digest）。"""
    root = Path(root)
    files = _content_bytes(root)
    return _compute_plan(_json_docs(files), kind, old, new)


# --------------------------------------------------------------------------- public: apply

def apply(root: Path | str, plan: Any = None, *, kind: Any = None, old: Any = None, new: Any = None,
          confirm: bool = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    """应用计划：必须 confirm + 非空 by + 非空 reason；校验 plan 摘要/过期/冲突/篡改后写全部命中 + receipt/snapshot。"""
    root = Path(root)
    if not confirm:
        _err("NF-RF-004", "apply 必须显式 --confirm（确认已预览并应用全部命中；零写）",
             result={"written": False, "gate": "confirm"})
    by_s = _by_arg(by)
    reason_s = _reason_arg(reason, required=True)
    at_s = _at_arg(at)

    current: dict | None = None
    if isinstance(plan, str) and _hex64(plan):
        if kind is None and old is None and new is None:
            _err("NF-RF-001", "--plan 为 plan_digest 时必须同时给 --kind/--old/--new 以复算当前计划", result={"written": False})
        current = preview(root, kind, old, new)
        if current["plan_digest"] != plan:
            _err("NF-RF-003", "plan_digest 与当前源复算的计划不一致（计划过期；零写）",
                 result={"stale": True, "written": False, "current_plan_digest": current["plan_digest"]})
        plan = current
    elif plan is not None:
        _check_plan_shape(plan)
        pd = plan_digest_of(plan)
        if pd != plan["plan_digest"] or plan["id"] != "rfp_" + pd[:16]:
            _err("NF-RF-005", "传入 plan 的 plan_digest/id 与内容不一致（被篡改；零写）",
                 result={"tamper": "plan_digest", "written": False})
        _existing0 = _find_receipt_for_plan(root, plan["id"])
        if _existing0 is not None:
            _err("NF-RF-003", f"该计划 {plan['id']} 已应用（receipt {_existing0.get('id')} 已存在），不可重复 apply；零写",
                 result={"already_applied": True, "written": False, "receipt_id": _existing0.get("id")})
        current = preview(root, plan["kind"], plan["old"], plan["new"])
    else:
        if kind is None or old is None or new is None:
            _err("NF-RF-001", "apply 需要 --plan <plan.json|->、64 位 plan_digest，或 --kind/--old/--new", result={"written": False})
        current = preview(root, kind, old, new)
        plan = current

    # 已应用过同 plan → 拒绝（重复 apply 零写）
    existing = _find_receipt_for_plan(root, current["id"])
    if existing is not None:
        _err("NF-RF-003", f"该计划 {current['id']} 已应用（receipt {existing.get('id')} 已存在），不可重复 apply；零写",
             result={"already_applied": True, "written": False, "receipt_id": existing.get("id")})

    if current["plan_digest"] != plan["plan_digest"]:
        # 传入了摘要自洽但与当前源复算不同的 plan（被重签篡改）或源已变
        cur_files = _content_bytes(root)
        if plan.get("root_digest") != _docs_root_digest(_json_docs(cur_files)):
            _err("NF-RF-003", "源文档在 preview 之后已变化（root_digest 不一致，计划过期；零写）",
                 result={"stale": True, "written": False, "expected_root_digest": plan.get("root_digest"),
                         "current_root_digest": _docs_root_digest(_json_docs(cur_files))})
        _err("NF-RF-005", "传入 plan 与当前源重新计算的计划不一致（疑似篡改；零写）",
             result={"tamper": "plan_vs_source", "written": False})

    if plan["root_digest"] != current["root_digest"]:
        _err("NF-RF-003", "源文档在 preview 之后已变化（root_digest 不一致，计划过期；零写）",
             result={"stale": True, "written": False, "expected_root_digest": plan["root_digest"],
                     "current_root_digest": current["root_digest"]})

    pre_map = _content_bytes(root)
    if _docs_root_digest(_json_docs(pre_map)) != plan["root_digest"]:
        _err("NF-RF-003", "内容根在 apply 校验时发生变化（stale；零写）",
             result={"stale": True, "written": False})
    post_map = _apply_plan_to_map(pre_map, plan)
    post_files = _state_files(post_map)
    post_tree_digest = _tree_digest(post_files)
    pre_files = _state_files(pre_map)
    pre_tree_digest = _tree_digest(pre_files)
    targets_ref = [{"path": t["path"], "before_digest": t["before_digest"], "after_digest": t["after_digest"],
                    "occurrences": len(t["occurrences"])} for t in plan["targets"]]
    result_digest = result_digest_for(plan["id"], plan["plan_digest"], post_tree_digest, targets_ref)
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "id": receipt_id_for(plan["id"], plan["plan_digest"], by_s, at_s, reason_s),
        "plan_id": plan["id"],
        "plan_digest": plan["plan_digest"],
        "kind": plan["kind"],
        "old": plan["old"],
        "new": plan["new"],
        "root_digest": plan["root_digest"],
        "result_digest": result_digest,
        "result_tree_digest": post_tree_digest,
        "occurrences": plan["summary"]["occurrences"],
        "targets": targets_ref,
        "by": by_s,
        "at": at_s,
        "reason": reason_s,
        "pre_state": {"tree_digest": pre_tree_digest,
                      "files": [{"path": p, "sha256": sha256_hex(pre_map[p]),
                                 "content_b64": base64.b64encode(pre_map[p]).decode("ascii")} for p in sorted(pre_map)]},
        "post_state": {"tree_digest": post_tree_digest, "files": post_files},
    }
    receipt["receipt_digest"] = receipt_digest_of(receipt)
    receipt_path = _receipt_path(root, receipt["id"])
    plan_path = _plan_path(root, plan["id"])
    # 归档 plan（若已存在必须字节一致，否则 tamper）
    if plan_path.exists():
        old_bytes = plan_path.read_bytes()
        if old_bytes != canonical_bytes(plan):
            _err("NF-RF-005", "refactor-plans 下已有同名 plan 但字节不一致（疑似篡改；零写）", result={"tamper": "plan_archive"})
    # 写目标文件（每个原子替换）→ 写 plan 归档 → 写 receipt
    for t in plan["targets"]:
        _write_new_file(root / t["path"], post_map[t["path"]])
    actual_after = _content_bytes(root)
    if _state_files(actual_after) != post_files:
        _err("NF-RF-005", "写入后内容根状态与预期不一致（并发修改/漏写；请 verify）", result={"tamper": "post_write"})
    _write_new_file(plan_path, canonical_bytes(plan))
    _write_new_file(receipt_path, canonical_bytes(receipt))
    return {
        "schema": APPLY_RESULT_SCHEMA,
        "plan_id": plan["id"],
        "plan_digest": plan["plan_digest"],
        "receipt_id": receipt["id"],
        "receipt_digest": receipt["receipt_digest"],
        "receipt_path": f"{RECEIPTS_DIR}/{receipt['id']}.json",
        "plan_path": f"{PLANS_DIR}/{plan['id']}.json",
        "written": True,
        "already": False,
        "applied": True,
        "occurrences": receipt["occurrences"],
        "targets": targets_ref,
        "result_digest": result_digest,
        "result_tree_digest": post_tree_digest,
        "summary": plan["summary"],
        "receipt": receipt,
    }


# --------------------------------------------------------------------------- public: undo

def undo(root: Path | str, target: Any, *, confirm: bool = False, by: Any = None, at: Any = None,
         reason: Any = None, expect_receipt_digest: Any = None) -> dict:
    """一键撤销：仅当当前内容树精确等于该 receipt 的 post_state 时，恢复 pre_state 全部文件原始字节。"""
    root = Path(root)
    if not confirm:
        _err("NF-RF-004", "undo 必须显式 --confirm（确认一键撤销；零写）", result={"written": False, "gate": "confirm"})
    by_s = _opt_label(by)
    at_s = _at_arg(at)
    reason_s = _reason_arg(reason, required=False)
    if expect_receipt_digest is not None and not _hex64(expect_receipt_digest):
        _err("NF-RF-001", "--expect-receipt-digest 必须是 64 位小写 hex", path="$.expect_receipt_digest")
    if not isinstance(target, str) or not target:
        _err("NF-RF-001", "undo 目标必须 rfa_<16hex> 或 rfp_<16hex>", path="$.target")
    receipt = None
    if RECEIPT_ID_RE.fullmatch(target):
        p = _receipt_path(root, target)
        if not p.exists() and not p.is_symlink():
            _err("NF-RF-002", f"receipt {target} 不存在", result={"missing": "receipt"})
        receipt = _stored_load(p, what="receipt")
    elif PLAN_ID_RE.fullmatch(target):
        for p in _receipt_paths(root):
            r = _stored_load(p, what="receipt")
            if r.get("plan_id") == target:
                receipt = r
                break
        if receipt is None:
            _err("NF-RF-002", f"计划 {target} 没有已应用 receipt（尚未 apply 或已被清理）", result={"missing": "receipt"})
    else:
        _err("NF-RF-001", f"undo 目标非法（须 rfa_<16hex> 或 rfp_<16hex>）: {target!r}", path="$.target")
    assert receipt is not None
    _check_receipt_shape(receipt)
    if receipt_digest_of(receipt) != receipt["receipt_digest"]:
        _err("NF-RF-005", "receipt_digest 与内容不一致（receipt 被改；零写）", result={"tamper": "receipt_digest"})
    if receipt["id"] != target and RECEIPT_ID_RE.fullmatch(target):
        _err("NF-RF-005", "receipt 文件名与 id 不一致（被改）", result={"tamper": "receipt_id"})
    if expect_receipt_digest is not None and expect_receipt_digest != receipt["receipt_digest"]:
        _err("NF-RF-003", "expect_receipt_digest 与 receipt 不符（stale/拿错回执；零写）",
             result={"stale": True, "written": False})
    undo_existing = _load_undo(root, receipt["id"])
    if undo_existing is not None:
        _err("NF-RF-003", f"receipt {receipt['id']} 已撤销（重复 undo 拒绝；零写）",
             result={"already_undone": True, "written": False, "undo_id": undo_existing.get("id")})
    # 完整重算 receipt 证据（tamper → 005）
    _plan, pre_map = _validate_receipt_evidence(root, receipt)
    cur_map = _content_bytes(root)
    cur_files = _state_files(cur_map)
    if cur_files != receipt["post_state"]["files"]:
        changed = sorted({f["path"] for f in cur_files} ^ {f["path"] for f in receipt["post_state"]["files"]} |
                         {a["path"] for a, b in zip(cur_files, receipt["post_state"]["files"])
                          if a["path"] == b["path"] and a["sha256"] != b["sha256"]})
        _err("NF-RF-003", "应用后内容文档/内容树已被改动（或已被后续重构叠加），不能一键 undo（stale；零写）",
             result={"stale": True, "written": False, "changed": changed or ["(content-tree)"]})
    # 恢复：写 pre_state 全部文件原始字节（含非 canonical/空白差异），删除 post 有而 pre 无的文件
    for p, raw in sorted(pre_map.items()):
        _write_new_file(root / p, raw)
    for p in sorted(set(cur_map) - set(pre_map)):
        try:
            (root / p).unlink()
        except OSError as exc:
            _err("NF-RF-005", f"恢复时无法删除新增文件 {p}: {exc}", result={"tamper": "restore"})
    restored = _content_bytes(root)
    expected_pre = [{"path": f["path"], "sha256": f["sha256"]} for f in receipt["pre_state"]["files"]]
    if _state_files(restored) != expected_pre:
        _err("NF-RF-005", "undo 恢复后内容树与 pre_state 不一致（疑似并发修改/篡改）", result={"tamper": "restore"})
    undo_rec = {
        "schema": UNDO_SCHEMA,
        "id": undo_id_for(receipt["id"], receipt["receipt_digest"], by_s, at_s, reason_s),
        "receipt_id": receipt["id"],
        "receipt_digest": receipt["receipt_digest"],
        "plan_id": receipt["plan_id"],
        "plan_digest": receipt["plan_digest"],
        "restored_tree_digest": receipt["pre_state"]["tree_digest"],
        "undone_tree_digest": receipt["post_state"]["tree_digest"],
        "restored_files": len(receipt["pre_state"]["files"]),
        "undone_files": len(receipt["post_state"]["files"]),
        "by": by_s,
        "at": at_s,
        "reason": reason_s,
    }
    undo_rec["undo_digest"] = undo_digest_of(undo_rec)
    undo_path = _undo_path(root, receipt["id"])
    _write_new_file(undo_path, canonical_bytes(undo_rec))
    return {
        "schema": UNDO_RESULT_SCHEMA,
        "receipt_id": receipt["id"],
        "receipt_digest": receipt["receipt_digest"],
        "plan_id": receipt["plan_id"],
        "plan_digest": receipt["plan_digest"],
        "undo_id": undo_rec["id"],
        "undo_digest": undo_rec["undo_digest"],
        "undo_path": f"{UNDOS_DIR}/{receipt['id']}.json",
        "undo": undo_rec,
        "written": True,
        "restored": True,
        "restored_tree_digest": receipt["pre_state"]["tree_digest"],
        "undone_tree_digest": receipt["post_state"]["tree_digest"],
        "restored_files": undo_rec["restored_files"],
        "receipt": receipt,
    }


# --------------------------------------------------------------------------- status helper

def _tuple_files(files: list[dict]) -> list[tuple[str, str]]:
    return [(f["path"], f["sha256"]) for f in files]


def _undone_reachable(receipt: dict, target: list, all_receipts: dict[str, dict], undo_by_receipt: dict[str, dict]) -> bool:
    """已撤销 receipt 的状态可达：从 receipt.pre_state 出发，经其他已撤销 receipt 的 post→pre 回退到当前内容树。"""
    cur = _tuple_files(receipt["pre_state"]["files"])
    seen: set[str] = set()
    while True:
        if cur == target:
            return True
        nxt = None
        for rid in sorted(undo_by_receipt):
            r = all_receipts.get(rid)
            if r is not None and r["id"] not in seen and _tuple_files(r["post_state"]["files"]) == cur:
                nxt = r
                break
        if nxt is None:
            return False
        seen.add(nxt["id"])
        cur = _tuple_files(nxt["pre_state"]["files"])


def _receipt_status(receipt: dict, undo_rec: dict | None, current_files: list[dict], all_receipts: dict[str, dict],
                    undo_by_receipt: dict[str, dict] | None = None) -> str:
    cur = [(f["path"], f["sha256"]) for f in current_files]
    pre = [(f["path"], f["sha256"]) for f in receipt["pre_state"]["files"]]
    post = [(f["path"], f["sha256"]) for f in receipt["post_state"]["files"]]
    if undo_rec is not None:
        if cur == pre:
            return "undone"
        if undo_by_receipt is not None and _undone_reachable(receipt, cur, all_receipts, undo_by_receipt):
            return "undone"
        return "stale"
    if cur == post:
        return "applied"
    # 后续重构叠加：沿 pre_tree_digest == 当前 post_tree_digest 的后继 receipt 追踪
    seen = {receipt["id"]}
    cur_rec = receipt
    while True:
        nxt = None
        for rid, r in all_receipts.items():
            if rid in seen:
                continue
            if r["pre_state"]["tree_digest"] == cur_rec["post_state"]["tree_digest"]:
                nxt = r
                break
        if nxt is None:
            break
        seen.add(nxt["id"])
        cur_rec = nxt
        if [(f["path"], f["sha256"]) for f in nxt["post_state"]["files"]] == cur:
            return "applied"
        if [(f["path"], f["sha256"]) for f in nxt["pre_state"]["files"]] == cur:
            return "applied"
    if cur == [(f["path"], f["sha256"]) for f in cur_rec["post_state"]["files"]]:
        return "applied"
    return "stale"


# --------------------------------------------------------------------------- public: show / list / verify

def show(root: Path | str, target: Any) -> dict:
    """只读零写：显示存档 plan（rfp_...）或 receipt（rfa_...），并校验其摘要与国家/撤销状态。"""
    root = Path(root)
    if not isinstance(target, str) or not target:
        _err("NF-RF-001", "show 目标必须 rfp_<16hex> 或 rfa_<16hex>", path="$.target")
    plan = None
    receipt = None
    undo_rec = None
    if PLAN_ID_RE.fullmatch(target):
        target_kind = "plan"
        plan = _stored_load(_plan_path(root, target), what="plan archive")
        _check_plan_shape(plan)
        if plan_digest_of(plan) != plan["plan_digest"] or plan["id"] != target:
            _err("NF-RF-005", "存档 plan 的 plan_digest/id 与内容不一致（被改）", result={"tamper": "plan"})
        if not _plan_path(root, target).name == plan["id"] + ".json":
            _err("NF-RF-005", "plan 文件名与 id 不一致", result={"tamper": "plan"})
        found = [r for r in (_stored_load(p, what="receipt") for p in _receipt_paths(root)) if r.get("plan_id") == target]
        if found:
            receipt = found[0]
            _validate_receipt_evidence(root, receipt)
            undo_rec = _load_undo(root, receipt["id"])
            if undo_rec is not None:
                _check_undo_binding(undo_rec, receipt)
    elif RECEIPT_ID_RE.fullmatch(target):
        target_kind = "receipt"
        receipt = _stored_load(_receipt_path(root, target), what="receipt")
        if receipt.get("id") != target:
            _err("NF-RF-005", "receipt 文件名与 id 不一致（被改）", result={"tamper": "receipt_id"})
        plan, _pre = _validate_receipt_evidence(root, receipt)
        undo_rec = _load_undo(root, receipt["id"])
        if undo_rec is not None:
            _check_undo_binding(undo_rec, receipt)
    else:
        _err("NF-RF-001", f"show 目标非法（须 rfp_<16hex> 或 rfa_<16hex>）: {target!r}", path="$.target")
    cur_map = _content_bytes(root)
    cur_files = _state_files(cur_map)
    if receipt is None:
        status = "planned"
    else:
        all_r: dict[str, dict] = {}
        undo_map: dict[str, dict] = {}
        for p in _receipt_paths(root):
            try:
                r = _stored_load(p, what="receipt")
                _check_receipt_shape(r)
                if receipt_digest_of(r) == r["receipt_digest"]:
                    all_r[r["id"]] = r
            except AppError:
                continue
        for rid in sorted(all_r):
            u_r = _load_undo(root, rid)
            if u_r is not None:
                undo_map[rid] = u_r
        status = _receipt_status(receipt, undo_rec, cur_files, all_r, undo_map)
    out = {
        "schema": SHOW_SCHEMA,
        "target": target,
        "target_kind": target_kind,
        "status": status,
        "plan": plan,
        "receipt": receipt,
        "undo": undo_rec,
        "current_tree_digest": _tree_digest(cur_files),
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_all(root: Path | str) -> dict:
    """只读零写：扫描 docs/plans/receipts/undos；坏对象进 invalid（不静默跳过）；空 root 不建目录。"""
    root = Path(root)
    invalid: list[dict] = []
    docs_out: list[dict] = []
    plans_out: list[dict] = []
    receipts_out: list[dict] = []
    undos_out: list[dict] = []

    def bad(file: str, exc: AppError) -> None:
        invalid.append({"file": file, "code": exc.code, "message": exc.message or ""})

    # docs
    try:
        cmap = _content_bytes(root)
    except AppError as exc:
        bad(DOCS_DIR, exc)
        cmap = {}
    for p in sorted(_json_docs(cmap)):
        try:
            obj = loads_strict(cmap[p])
            _validate_doc(obj, p)
            _validate_root_docs({p: obj})
            docs_out.append({"path": p, "sha256": sha256_hex(cmap[p]), "title": obj["title"],
                             "topics": len(obj["topics"])})
        except AppError as exc:
            bad(p, exc)
        except JsonParseError as exc:
            bad(p, AppError("NF-RF-001", message=f"{p} 不是合法 JSON: {exc}"))
    cur_files = _state_files(cmap)

    # plans
    pl_dir = root / PLANS_DIR
    if pl_dir.is_dir():
        for p in sorted(x for x in pl_dir.iterdir() if x.is_file() and x.suffix == ".json"):
            try:
                rec = _stored_load(p, what="plan archive")
                _check_plan_shape(rec)
                if plan_digest_of(rec) != rec["plan_digest"] or rec["id"] != "rfp_" + rec["plan_digest"][:16] or p.name != rec["id"] + ".json":
                    _err("NF-RF-005", f"plan {p.name} 摘要/id/文件名不一致")
                plans_out.append({"id": rec["id"], "kind": rec["kind"], "old": rec["old"], "new": rec["new"],
                                  "targets": rec["summary"]["targets"], "occurrences": rec["summary"]["occurrences"],
                                  "plan_digest": rec["plan_digest"]})
            except AppError as exc:
                bad(f"{PLANS_DIR}/{p.name}", exc)
    # receipts + undos
    all_receipts: dict[str, dict] = {}
    rc_dir = root / RECEIPTS_DIR
    if rc_dir.is_dir():
        for p in sorted(x for x in rc_dir.iterdir() if x.is_file() and x.suffix == ".json"):
            try:
                rec = _stored_load(p, what="receipt")
                _check_receipt_shape(rec)
                if receipt_digest_of(rec) != rec["receipt_digest"] or p.name != rec["id"] + ".json":
                    _err("NF-RF-005", f"receipt {p.name} 摘要/id/文件名不一致")
                all_receipts[rec["id"]] = rec
            except AppError as exc:
                bad(f"{RECEIPTS_DIR}/{p.name}", exc)
    undo_by_receipt: dict[str, dict] = {}
    un_dir = root / UNDOS_DIR
    if un_dir.is_dir():
        for p in sorted(x for x in un_dir.iterdir() if x.is_file() and x.suffix == ".json"):
            try:
                rec = _stored_load(p, what="undo")
                _check_undo_shape(rec)
                if undo_digest_of(rec) != rec["undo_digest"] or p.name != rec["receipt_id"] + ".json":
                    _err("NF-RF-005", f"undo {p.name} 摘要/文件名不一致")
                undo_by_receipt[rec["receipt_id"]] = rec
                undos_out.append({"id": rec["id"], "receipt_id": rec["receipt_id"], "undo_digest": rec["undo_digest"],
                                  "by": rec["by"], "at": rec["at"], "reason": rec["reason"]})
            except AppError as exc:
                bad(f"{UNDOS_DIR}/{p.name}", exc)
    for rid in sorted(all_receipts):
        rec = all_receipts[rid]
        undo_rec = undo_by_receipt.get(rid)
        if undo_rec is not None and undo_rec["receipt_digest"] != rec["receipt_digest"]:
            bad(f"{UNDOS_DIR}/{rid}.json", AppError("NF-RF-005", message="undo.receipt_digest 与 receipt 不一致"))
            continue
        status = _receipt_status(rec, undo_rec, cur_files, all_receipts, undo_by_receipt)
        receipts_out.append({"id": rec["id"], "plan_id": rec["plan_id"], "plan_digest": rec["plan_digest"],
                             "receipt_digest": rec["receipt_digest"], "by": rec["by"], "at": rec["at"],
                             "reason": rec["reason"], "status": status, "occurrences": rec["occurrences"]})
    for rid in sorted(undo_by_receipt):
        if rid not in all_receipts:
            bad(f"{UNDOS_DIR}/{rid}.json", AppError("NF-RF-005", message="undo 指向的 receipt 不存在"))
    out = {
        "schema": LIST_SCHEMA,
        "docs": docs_out,
        "plans": plans_out,
        "receipts": receipts_out,
        "undos": undos_out,
        "invalid": invalid,
        "counts": {"docs": len(docs_out), "plans": len(plans_out), "receipts": len(receipts_out),
                   "undos": len(undos_out), "invalid": len(invalid)},
    }
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


def verify(root: Path | str, target: Any = None) -> dict:
    """只读零写 fail-closed：全量重算 docs/plans/receipts/undos；tamper→005；stale→003；缺失→002。"""
    root = Path(root)
    cur_map = _content_bytes(root)
    cur_files = _state_files(cur_map)
    docs = _validate_sources(_json_docs(cur_map))
    checks: list[str] = ["docs:valid", f"docs:count={len(docs)}"]

    all_receipts: dict[str, dict] = {}
    receipt_order: list[str] = []
    for p in _receipt_paths(root):
        rec = _stored_load(p, what="receipt")
        if p.name != rec.get("id", "") + ".json":
            _err("NF-RF-005", f"receipt 文件名 {p.name} 与 id 不一致", result={"tamper": "receipt_filename"})
        all_receipts[rec["id"]] = rec
        receipt_order.append(rec["id"])

    if target is not None:
        if not isinstance(target, str) or not (PLAN_ID_RE.fullmatch(target) or RECEIPT_ID_RE.fullmatch(target)):
            _err("NF-RF-001", f"verify 目标非法（缺省全量，或 rfp_<16hex>/rfa_<16hex>）: {target!r}", path="$.target")
        if PLAN_ID_RE.fullmatch(target):
            if not _plan_path(root, target).exists():
                _err("NF-RF-002", f"计划 {target} 不存在于 refactor-plans", result={"missing": "plan"})
            sel = [rid for rid in receipt_order if all_receipts[rid]["plan_id"] == target]
            scope = {"kind": "plan", "id": target}
        else:
            if target not in all_receipts:
                if not _receipt_path(root, target).exists():
                    _err("NF-RF-002", f"receipt {target} 不存在", result={"missing": "receipt"})
                _stored_load(_receipt_path(root, target), what="receipt")  # 抛 tamper/结构错误
                raise AssertionError("unreachable")
            sel = [target]
            scope = {"kind": "receipt", "id": target}
    else:
        sel = list(receipt_order)
        scope = {"kind": "all", "id": None}

    undo_by_receipt: dict[str, dict] = {}
    d = root / UNDOS_DIR
    if d.is_dir():
        for p in sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json"):
            rec = _stored_load(p, what="undo")
            _check_undo_shape(rec)
            if p.name != rec["receipt_id"] + ".json":
                _err("NF-RF-005", f"undo 文件名 {p.name} 与 receipt_id 不一致", result={"tamper": "undo_filename"})
            undo_by_receipt[rec["receipt_id"]] = rec
    for rid in sorted(undo_by_receipt):
        if rid not in all_receipts:
            _err("NF-RF-005", f"undo {rid} 指向不存在的 receipt（孤立/被删）", result={"tamper": "orphan_undo"})

    applied = 0
    undone = 0
    for rid in sorted(all_receipts):
        rec = all_receipts[rid]
        _validate_receipt_evidence(root, rec)
        undo_rec = undo_by_receipt.get(rid)
        if undo_rec is not None:
            if undo_digest_of(undo_rec) != undo_rec["undo_digest"]:
                _err("NF-RF-005", f"undo {undo_rec['id']} 摘要不一致（被改）", result={"tamper": "undo_digest"})
            _check_undo_binding(undo_rec, rec)
        if rid not in sel:
            continue
        status = _receipt_status(rec, undo_rec, cur_files, all_receipts, undo_by_receipt)
        if status == "stale":
            _err("NF-RF-003", f"receipt {rid} 的应用结果不是当前内容树（应用后被改动/破坏，stale）",
                 result={"stale": True, "receipt_id": rid, "written": False})
        if undo_rec is not None:
            undone += 1
            checks.append(f"receipt:{rid}:undone")
        else:
            applied += 1
            checks.append(f"receipt:{rid}:applied")

    # 未被任何 receipt 覆盖的内容文件也允许存在（普通文档）；存档 plan 全部校验
    plans_count = 0
    pd = root / PLANS_DIR
    if pd.is_dir():
        for p in sorted(x for x in pd.iterdir() if x.is_file() and x.suffix == ".json"):
            plan = _stored_load(p, what="plan archive")
            _check_plan_shape(plan)
            if plan_digest_of(plan) != plan["plan_digest"] or plan["id"] != "rfp_" + plan["plan_digest"][:16] or p.name != plan["id"] + ".json":
                _err("NF-RF-005", f"plan {p.name} 摘要/id/文件名不一致（被改）", result={"tamper": "plan"})
            plans_count += 1
    for rid in sorted(all_receipts):
        if not _plan_path(root, all_receipts[rid]["plan_id"]).exists():
            _err("NF-RF-005", f"receipt {rid} 的存档 plan 缺失（被删/篡改）", result={"tamper": "plan_missing"})
    if scope["kind"] == "plan" and target not in {p.stem for p in pd.iterdir() if p.is_file()}:
        _err("NF-RF-002", f"计划 {target} 不存在", result={"missing": "plan"})
    out = {
        "schema": VERIFY_SCHEMA,
        "verified": True,
        "scope": scope,
        "counts": {"docs": len(docs), "plans": plans_count, "receipts": len(all_receipts),
                   "undos": len(undo_by_receipt), "applied": applied, "undone": undone},
        "checks": checks,
    }
    out["verify_digest"] = digest({k: v for k, v in out.items() if k != "verify_digest"})
    return out
