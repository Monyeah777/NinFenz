"""V7-31 重复内容合并：nf-duplicate-scan/1 扫描（exact/near 相似组）+ merge-to-shared + receipt/undo（纯 Python）。

模型：
  duplicate-docs/<doc_id>.json = nf-duplicate-doc/1 {schema,id,title,revision,blocks[],doc_digest}
    text block = {id,type:"para"|"note"|"quote"|"heading",text}
    ref block  = {id,type:"shared_block_ref",block_id,revision,digest}（合并后出现；解析到 V7-24 shared-blocks/ 的块版本）
  扫描（只读零写，永不改文档/不阻断保存）：
    normalization = NFKC + casefold + 空白折叠 + strip；token = CJK 逐字 + 其它字母数字词段；
    shingle = 连续 k 个 token（默认 3）；token 数 < min_tokens(默认 6) 的 tiny 文本不参与分组；
    exact 组 = 正规化后文本相同（similarity=1.0, ppm=1_000_000）；
    near 组 = 剩余文本按扫描序贪心 complete-linkage：新成员必须与组内每个成员 Jaccard >= threshold；
    组相似度 = 组内所有两两 Jaccard 的最小值；explain 给出 tokens/shingles 计数与每对 intersection/union/ppm。
  merge（须 --confirm + 具名 --by + 非空 --reason）：把一个组的所有出现块替换为 shared_block_ref，
    创建一个 V7-24 兼容共享块（shared-blocks/<sbl>.json + versions/<sbl>/v1.json，由 title 派生 id，body=首个出现的原文，
    revision=1，digest/history 与 V7-24 同式）；写 duplicate-scans|plans|receipts 存档；其他块原样不变；
    文档 revision+1 并重算 doc_digest，合并后的文档字节 = canonical JSON + LF。
  undo：校验 receipt/plan/scan/shared-block 证据；当前 root_digest 必须等于 receipt.post_state.root_digest；
    按 receipt.pre_state 的 base64 精确恢复全部文档原始字节；把本次新建的共享块当前/版本字节归档到
    duplicate-undos/<receipt_id>/ 并从 shared-blocks/ 移除（store 回到合并前）；receipt/plan/scan 保留。
  摘要函数 _dg：canonical 禁止浮点，similarity 浮点按固定 6 位小数映射为 {"$nf_dec":"0.600000"} 后参与 sha256；
    读取外部 JSON 时同样处理，所以相似度可复算且被摘要覆盖。
  篡改/损坏 → NF-DUP-004(exit3)；过期 → NF-DUP-005(exit3)；写闸/重复 → NF-DUP-003(exit1)；非法输入 → 001；目标缺失 → 002。
"""
from __future__ import annotations

import base64
import copy
import datetime
import json
import os
import re
import sys
import tempfile
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import shared_block as sb
from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError

DOC_SCHEMA = "nf-duplicate-doc/1"
SCAN_SCHEMA = "nf-duplicate-scan/1"
PLAN_SCHEMA = "nf-duplicate-plan/1"
RECEIPT_SCHEMA = "nf-duplicate-receipt/1"
UNDO_SCHEMA = "nf-duplicate-undo/1"
MERGE_SCHEMA = "nf-duplicate-merge-result/1"
UNDO_RESULT_SCHEMA = "nf-duplicate-undo-result/1"
SHOW_SCHEMA = "nf-duplicate-show/1"
LIST_SCHEMA = "nf-duplicate-list/1"
VERIFY_SCHEMA = "nf-duplicate-verify/1"

DOCS_DIR = "duplicate-docs"
SCANS_DIR = "duplicate-scans"
PLANS_DIR = "duplicate-plans"
RECEIPTS_DIR = "duplicate-receipts"
UNDOS_DIR = "duplicate-undos"
SHARED_BLOCKS_DIR = "shared-blocks"
SHARED_USES_DIR = "shared-block-uses"

METHOD_NAME = "nf-dup-shingle-jaccard/1"
NORMALIZATION = "NFKC+casefold+whitespace-collapse+strip"
TOKENIZATION = "cjk-char+unicode-word-runs"
EXACT_RULE = "normalized-text-equal"
NEAR_RULE = "greedy-complete-linkage-jaccard"
SCORE_RULE = "min-pairwise-jaccard"
DEFAULT_SHINGLE = 3
DEFAULT_THRESHOLD_PPM = 600000
DEFAULT_MIN_TOKENS = 6

DOC_ID_RE = re.compile(r"^doc_[a-z0-9][a-z0-9_-]{0,40}$")
BLOCK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SCAN_ID_RE = re.compile(r"^dup_[0-9a-f]{16}$")
PLAN_ID_RE = re.compile(r"^dpl_[0-9a-f]{16}$")
RECEIPT_ID_RE = re.compile(r"^drc_[0-9a-f]{16}$")
UNDO_ID_RE = re.compile(r"^dru_[0-9a-f]{16}$")
GROUP_ID_RE = re.compile(r"^dg_[0-9a-f]{16}$")
OCC_ID_RE = re.compile(r"^occ_[0-9a-f]{12}$")
POINTER_RE = re.compile(r"^/blocks/[0-9]+$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

MAX_TITLE = 200
MAX_TEXT = 20000
MAX_REASON = 200
MAX_LABEL = 80
MAX_DOCS = 500
MAX_BLOCKS_PER_DOC = 5000
MAX_TOTAL_OCCURRENCES = 20000
PREVIEW_CHARS = 120
TEXT_TYPES = ("para", "note", "quote", "heading")
SCAN_TYPES = ("para", "note", "quote")

DOC_KEYS = {"schema", "id", "title", "revision", "blocks", "doc_digest"}
TEXT_BLOCK_KEYS = {"id", "type", "text"}
REF_BLOCK_KEYS = {"id", "type", "block_id", "revision", "digest"}
METHOD_KEYS = {"name", "normalization", "tokenization", "shingle", "threshold", "threshold_ppm", "min_tokens",
                "exact", "near", "score"}
INPUT_KEYS = {"path", "sha256", "bytes"}
OCC_KEYS = {"id", "doc_id", "path", "pointer", "block_id", "digest", "text", "preview"}
EXPLAIN_KEYS = {"method", "members", "pairs"}
MEMBER_KEYS = {"occurrence", "digest", "tokens", "shingles"}
PAIR_KEYS = {"a", "b", "intersection", "union", "jaccard_ppm"}
GROUP_KEYS = {"id", "kind", "similarity", "similarity_ppm", "occurrences", "explain"}
COUNTS_KEYS = {"documents", "blocks", "groups", "groups_exact", "groups_near", "occurrences", "skipped_tiny",
               "skipped_refs"}
SCAN_KEYS = {"schema", "id", "root_digest", "method", "inputs", "groups", "counts", "scan_digest"}
PLAN_KEYS = {"schema", "id", "scan_id", "scan_digest", "root_digest", "method", "group_id", "group", "title",
             "block_id", "body", "body_digest", "body_sha256", "selected_occurrences", "summary", "plan_digest"}
PLAN_SUMMARY_KEYS = {"occurrences", "documents", "kind", "similarity_ppm"}
BLOCK_KEYS = {"schema", "id", "title", "body", "revision", "digest", "history"}
BLOCK_HISTORY_KEYS = {"revision", "previous_digest", "by", "at", "changed", "reason"}
OLD_NEW_KEYS = {"sha256", "bytes", "doc_digest", "revision"}
REPLACED_KEYS = {"occurrence", "pointer", "block_id", "before_digest", "after_ref"}
CHANGE_KEYS = {"path", "doc_id", "old", "new", "replaced"}
PRE_DOC_KEYS = {"path", "doc_id", "sha256", "bytes", "doc_digest", "content_b64"}
POST_DOC_KEYS = {"path", "doc_id", "sha256", "bytes", "doc_digest"}
PRE_STATE_KEYS = {"root_digest", "docs"}
POST_STATE_KEYS = {"root_digest", "docs"}
RECEIPT_KEYS = {"schema", "id", "plan_id", "plan_digest", "scan_id", "scan_digest", "root_digest", "group",
                "shared_block", "changes", "replaced", "pre_state", "post_state", "by", "at", "reason",
                "receipt_digest"}
ARCHIVED_KEYS = {"id", "digest", "revision", "archive_path", "version_archive_path"}
UNDO_KEYS = {"schema", "id", "receipt_id", "receipt_digest", "plan_id", "plan_digest", "scan_id", "scan_digest",
             "restored_root_digest", "archived_shared_block", "by", "at", "reason", "undo_digest"}
MERGE_RESULT_KEYS = {"schema", "merged", "plan_id", "plan_digest", "scan_id", "scan_digest", "receipt_id",
                     "receipt_digest", "scan_path", "plan_path", "receipt_path", "group_id", "block", "changes",
                     "summary", "pre_root_digest", "post_root_digest", "merge_digest"}
MERGE_BLOCK_KEYS = {"id", "title", "revision", "digest", "path"}
MERGE_CHANGE_KEYS = {"path", "old_sha256", "new_sha256", "old_doc_digest", "new_doc_digest", "replaced"}
MERGE_SUMMARY_KEYS = {"occurrences", "kind", "similarity_ppm", "documents_changed", "blocks_replaced"}
UNDO_RESULT_KEYS = {"schema", "undone", "receipt_id", "receipt_digest", "undo_id", "undo_digest", "undo_path",
                    "restored_root_digest", "files", "shared_block", "undo_result_digest"}
UNDO_FILE_KEYS = {"path", "sha256", "bytes"}
UNDO_BLOCK_KEYS = {"id", "digest", "revision", "archived", "archive_path", "version_archive_path"}
SHOW_KEYS = {"schema", "target", "target_kind", "status", "scan", "plan", "receipt", "undo",
             "current_root_digest", "show_digest"}
LIST_SCAN_KEYS = {"id", "scan_digest", "root_digest", "groups", "occurrences"}
LIST_PLAN_KEYS = {"id", "plan_digest", "scan_id", "group_id", "kind"}
LIST_RECEIPT_KEYS = {"id", "receipt_digest", "plan_id", "block_id", "by", "at"}
LIST_UNDO_KEYS = {"id", "undo_digest", "receipt_id", "by", "at"}
INVALID_KEYS = {"kind", "file", "message"}
LIST_KEYS = {"schema", "scans", "plans", "receipts", "undos", "invalid", "counts", "list_digest"}
LIST_COUNT_KEYS = {"scans", "plans", "receipts", "undos", "invalid"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "current_root_digest", "verify_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_COUNT_KEYS = {"scans", "plans", "receipts", "undos", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-DUP-004", message="重复内容合并存档被篡改或损坏：" + msg)


def _need(cond: Any, msg: str) -> None:
    if not cond:
        _tamper(msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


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
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_reason(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-DUP-001", "--at 必须是带时区的 ISO8601 时间（如 2026-12-19T09:50:00Z），实际 " + repr(at), path="$.at")
    return at


def _norm_values(value: Any) -> Any:
    """canonical 禁止浮点：把 similarity 等浮点按固定 6 位小数映射成标记对象再摘要。"""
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
        _err("NF-DUP-001", what + " 不是合法 JSON：" + str(exc))
    _check_no_nonfinite(value, what)
    return value


def _check_no_nonfinite(value: Any, what: str = "") -> None:
    if isinstance(value, float):
        if not (value == value and value not in (float("inf"), float("-inf"))):
            _err("NF-DUP-001", what + " 含非法数值（NaN/Inf）")
    elif isinstance(value, dict):
        for v in value.values():
            _check_no_nonfinite(v, what)
    elif isinstance(value, list):
        for v in value:
            _check_no_nonfinite(v, what)


def read_input_json(source: Any, *, what: str = "--plan") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-DUP-001", what + " 不能为空")
    if source == "-":
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(raw, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-DUP-002", what + " 文件不存在：" + raw)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-DUP-001", what + " 读取失败：" + str(exc))
    return _parse_json_input(text, what=what)


# --------------------------------------------------------------------------- tokenization / similarity
_CJK_RANGES = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x3040, 0x30FF), (0xAC00, 0xD7AF))


def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return any(a <= cp <= b for a, b in _CJK_RANGES)


def normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(norm.split())


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    out: list[str] = []
    buf: list[str] = []
    for ch in norm:
        if _is_cjk(ch):
            if buf:
                out.append("".join(buf))
                buf = []
            out.append(ch)
        elif ch.isalnum() or ch == "_":
            buf.append(ch)
        else:
            if buf:
                out.append("".join(buf))
                buf = []
    if buf:
        out.append("".join(buf))
    return out


def shingles(tokens: list[str], k: int) -> set[str]:
    if len(tokens) < k:
        return set()
    return {" ".join(tokens[i:i + k]) for i in range(len(tokens) - k + 1)}


def _jaccard(a: set[str], b: set[str]) -> tuple[int, int, int]:
    inter = len(a & b)
    union = len(a | b)
    ppm = (inter * 1_000_000) // union if union else 0
    return inter, union, ppm


def _parse_threshold(text: Any) -> int:
    """CLI --threshold 0..1 十进制字符串 → ppm 整数（最多 6 位小数）。"""
    if text is None:
        return DEFAULT_THRESHOLD_PPM
    try:
        dec = Decimal(str(text))
    except (InvalidOperation, ValueError):
        _err("NF-DUP-001", "--threshold 必须是 0..1 的十进制数，实际 " + repr(text), path="$.threshold")
    if dec < 0 or dec > 1 or dec.as_tuple().exponent < -6:
        _err("NF-DUP-001", "--threshold 必须在 0..1 且最多 6 位小数，实际 " + repr(text), path="$.threshold")
    return int(dec * 1_000_000)


def _method(threshold_ppm: Any, shingle: Any, min_tokens: Any) -> dict:
    if not _is_int(threshold_ppm) or not (0 <= threshold_ppm <= 1_000_000):
        _err("NF-DUP-001", "threshold_ppm 必须是 0..1000000 的整数，实际 " + repr(threshold_ppm), path="$.threshold")
    if not _is_int(shingle) or not (2 <= shingle <= 8):
        _err("NF-DUP-001", "shingle 必须是 2..8 的整数，实际 " + repr(shingle), path="$.shingle")
    if not _is_int(min_tokens) or not (2 <= min_tokens <= 200):
        _err("NF-DUP-001", "min_tokens 必须是 2..200 的整数，实际 " + repr(min_tokens), path="$.min_tokens")
    if min_tokens < shingle:
        _err("NF-DUP-001", "min_tokens（" + str(min_tokens) + "）不能小于 shingle（" + str(shingle) + "）：否则可分组文本没有 shingle", path="$.min_tokens")
    return {
        "name": METHOD_NAME,
        "normalization": NORMALIZATION,
        "tokenization": TOKENIZATION,
        "shingle": shingle,
        "threshold": threshold_ppm / 1_000_000.0,
        "threshold_ppm": threshold_ppm,
        "min_tokens": min_tokens,
        "exact": EXACT_RULE,
        "near": NEAR_RULE,
        "score": SCORE_RULE,
    }


# --------------------------------------------------------------------------- document validation / loading
def _validate_block_shape(block: Any, where: str, seen: set[str]) -> None:
    if not isinstance(block, dict):
        _err("NF-DUP-001", "block 必须是对象：" + where, path=where)
    btype = block.get("type")
    if btype == "shared_block_ref":
        if set(block) != REF_BLOCK_KEYS:
            _err("NF-DUP-001", where + " 共享块引用字段集合必须为 {id,type,block_id,revision,digest}", path=where)
        if not isinstance(block["block_id"], str) or not sb.BLOCK_ID_RE.fullmatch(block["block_id"]):
            _err("NF-DUP-001", where + ".block_id 必须为 sbl_<16hex>", path=where + "/block_id")
        if not _is_int(block["revision"]) or block["revision"] < 1:
            _err("NF-DUP-001", where + ".revision 必须是 >=1 的整数", path=where + "/revision")
        if not _hex64(block["digest"]):
            _err("NF-DUP-001", where + ".digest 必须为 64hex", path=where + "/digest")
    elif btype in TEXT_TYPES:
        if set(block) != TEXT_BLOCK_KEYS:
            _err("NF-DUP-001", where + " 文本块字段集合必须为 {id,type,text}", path=where)
        if not isinstance(block["text"], str) or not (1 <= len(block["text"]) <= MAX_TEXT) or not block["text"].strip() \
                or "\x00" in block["text"]:
            _err("NF-DUP-001", where + ".text 必须是 1..20000 字符的非空文本（无 NUL）", path=where + "/text")
    else:
        _err("NF-DUP-001", where + ".type 必须是 para|note|quote|heading|shared_block_ref，实际 " + repr(btype), path=where + "/type")
    bid = block.get("id")
    if not isinstance(bid, str) or not BLOCK_ID_RE.fullmatch(bid):
        _err("NF-DUP-001", where + ".id 非法（小写标识符）: " + repr(bid), path=where + "/id")
    if bid in seen:
        _err("NF-DUP-001", "block id 重复：" + bid, path=where + "/id")
    seen.add(bid)


def _validate_doc_shape(doc: Any, path: str) -> None:
    if not isinstance(doc, dict):
        _err("NF-DUP-001", "重复文档顶层必须是对象：" + path, path=path)
    if set(doc) != DOC_KEYS:
        _err("NF-DUP-001", path + " 字段集合必须为 {schema,id,title,revision,blocks,doc_digest}，实际 "
             + str(sorted(str(k) for k in doc)), path=path)
    if doc["schema"] != DOC_SCHEMA:
        _err("NF-DUP-001", path + " schema 必须为 " + DOC_SCHEMA, path=path + "/schema")
    if not isinstance(doc["id"], str) or not DOC_ID_RE.fullmatch(doc["id"]):
        _err("NF-DUP-001", path + " id 必须为 doc_<小写标识符>", path=path + "/id")
    title = doc["title"]
    if not isinstance(title, str) or not (1 <= len(title) <= MAX_TITLE) or title != title.strip() or any(
            ch in title for ch in "\r\n\t\x00"):
        _err("NF-DUP-001", path + " title 非法（1..200 字符、首尾无空白、无控制符）", path=path + "/title")
    if not _is_int(doc["revision"]) or doc["revision"] < 1:
        _err("NF-DUP-001", path + " revision 必须是 >=1 的整数", path=path + "/revision")
    blocks = doc["blocks"]
    if not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS_PER_DOC:
        _err("NF-DUP-001", path + " blocks 必须是数组且 <= " + str(MAX_BLOCKS_PER_DOC) + " 块", path=path + "/blocks")
    seen: set[str] = set()
    for i, b in enumerate(blocks):
        _validate_block_shape(b, path + "/blocks/" + str(i), seen)
    if not _hex64(doc["doc_digest"]):
        _err("NF-DUP-001", path + " doc_digest 必须为 64hex", path=path + "/doc_digest")


def _doc_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "doc_digest"})


def _check_doc_digest(doc: dict) -> None:
    _need(_doc_digest(doc) == doc["doc_digest"], "doc_digest 复算不符（重复文档内容被改）")


def _doc_rel(doc_id: str) -> str:
    return DOCS_DIR + "/" + doc_id + ".json"


def _docs_base(root: Path) -> Path:
    return Path(root) / DOCS_DIR


def _load_docs(root: Any) -> dict[str, tuple[dict, bytes]]:
    rootp = Path(root)
    base = _docs_base(rootp)
    if base.is_symlink() or not base.is_dir():
        _err("NF-DUP-002", "重复文档目录不存在：" + DOCS_DIR + "/（" + str(rootp) + "）；请放入 nf-duplicate-doc/1 文档")
    files = sorted(p for p in base.glob("*.json") if p.is_file() and not p.is_symlink())
    if not files:
        _err("NF-DUP-002", "没有重复文档：" + DOCS_DIR + "/*.json 为空；请放入 nf-duplicate-doc/1 文档")
    if len(files) > MAX_DOCS:
        _err("NF-DUP-001", "重复文档过多（" + str(len(files)) + " > " + str(MAX_DOCS) + "）")
    out: dict[str, tuple[dict, bytes]] = {}
    for p in files:
        rel = DOCS_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-DUP-002", "重复文档无法读取：" + rel + "（" + str(exc) + "）")
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except Exception as exc:  # noqa: BLE001
            _tamper("重复文档不是合法 UTF-8 JSON：" + rel + "（" + str(exc) + "）")
        _validate_doc_shape(doc, rel)
        _need(doc["id"] == p.stem, "重复文档文件名与 id 不符：" + rel + " vs " + str(doc.get("id")))
        _check_doc_digest(doc)
        out[rel] = (doc, raw)
    return out


def _root_digest(raws: dict[str, bytes]) -> str:
    return _dg({"schema": "nf-duplicate-root/1", "docs": [
        {"path": rel, "sha256": sha256_hex(raws[rel]), "bytes": len(raws[rel])} for rel in sorted(raws)]})


# --------------------------------------------------------------------------- scan engine
def _group_id(kind: str, occurrences: list[dict]) -> str:
    return "dg_" + _dg({"schema": "nf-duplicate-group-id/1", "kind": kind,
                        "occurrences": [[o["doc_id"], o["block_id"], o["pointer"], o["digest"]] for o in occurrences]})[:16]


def _preview_text(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= PREVIEW_CHARS else one[:PREVIEW_CHARS - 1] + "…"


def _scan_from_docs(docs: dict[str, tuple[dict, bytes]], method: dict) -> dict:
    inputs = [{"path": rel, "sha256": sha256_hex(raw), "bytes": len(raw)} for rel, (_d, raw) in sorted(docs.items())]
    raws = {rel: raw for rel, (_d, raw) in docs.items()}
    root_digest = _root_digest(raws)
    k = method["shingle"]
    min_tokens = method["min_tokens"]
    threshold_ppm = method["threshold_ppm"]
    blocks = 0
    skipped_tiny = 0
    skipped_refs = 0
    cands: list[dict] = []
    for rel in sorted(docs):
        doc, _raw = docs[rel]
        doc_id = doc["id"]
        for idx, b in enumerate(doc["blocks"]):
            blocks += 1
            btype = b["type"]
            if btype == "shared_block_ref":
                skipped_refs += 1
                continue
            if btype not in SCAN_TYPES:
                continue  # heading 是结构标题，不参与重复正文分组
            text = b["text"]
            tokens = tokenize(text)
            if len(tokens) < min_tokens:
                skipped_tiny += 1
                continue
            text_digest = sha256_hex(text.encode("utf-8"))
            pointer = "/blocks/" + str(idx)
            occ_id = "occ_" + _dg({"schema": "nf-duplicate-occ-id/1", "doc_id": doc_id, "pointer": pointer,
                                   "digest": text_digest})[:12]
            cands.append({
                "rel": rel, "idx": idx, "doc_id": doc_id, "block_id": b["id"], "pointer": pointer,
                "digest": text_digest, "text": text, "norm": normalize_text(text), "tokens": len(tokens),
                "shingles": shingles(tokens, k),
                "occ": {"id": occ_id, "doc_id": doc_id, "path": rel, "pointer": pointer, "block_id": b["id"],
                        "digest": text_digest, "text": text, "preview": _preview_text(text)},
            })
    if len(cands) > MAX_TOTAL_OCCURRENCES:
        _err("NF-DUP-001", "可分组文本块过多（" + str(len(cands)) + " > " + str(MAX_TOTAL_OCCURRENCES) + "）")

    def make_group(kind: str, members: list[int]) -> dict:
        occs = [cands[i]["occ"] for i in members]
        pair_rows: list[dict] = []
        min_ppm = 1_000_000
        for ai in range(len(members)):
            for bi in range(ai + 1, len(members)):
                a = cands[members[ai]]
                b = cands[members[bi]]
                inter, union, ppm = _jaccard(a["shingles"], b["shingles"])
                pair_rows.append({"a": a["occ"]["id"], "b": b["occ"]["id"], "intersection": inter,
                                  "union": union, "jaccard_ppm": ppm})
                if ppm < min_ppm:
                    min_ppm = ppm
        sim_ppm = 1_000_000 if kind == "exact" else min_ppm
        _need(sim_ppm == 1_000_000 if kind == "exact" else sim_ppm >= threshold_ppm,
              "内部相似度计算错误（" + kind + " 组分数低于阈值）")
        return {
            "id": _group_id(kind, occs),
            "kind": kind,
            "similarity": sim_ppm / 1_000_000.0,
            "similarity_ppm": sim_ppm,
            "occurrences": occs,
            "explain": {
                "method": "jaccard(shingle_sets)",
                "members": [{"occurrence": cands[i]["occ"]["id"], "digest": cands[i]["digest"],
                             "tokens": cands[i]["tokens"], "shingles": len(cands[i]["shingles"])} for i in members],
                "pairs": pair_rows,
            },
        }

    by_norm: dict[str, list[int]] = {}
    for i, c in enumerate(cands):
        by_norm.setdefault(c["norm"], []).append(i)
    exact_members = sorted([m for m in by_norm.values() if len(m) >= 2], key=lambda m: m[0])
    assigned: set[int] = set()
    groups: list[dict] = []
    for members in exact_members:
        assigned.update(members)
        groups.append(make_group("exact", members))
    remaining = [i for i in range(len(cands)) if i not in assigned]
    for pos, i in enumerate(remaining):
        if i in assigned:
            continue
        members = [i]
        assigned.add(i)
        for j in remaining[pos + 1:]:
            if j in assigned:
                continue
            ok = True
            for m in members:
                inter, union, _ppm = _jaccard(cands[j]["shingles"], cands[m]["shingles"])
                if inter * 1_000_000 < threshold_ppm * union:
                    ok = False
                    break
            if ok:
                members.append(j)
                assigned.add(j)
        if len(members) >= 2:
            groups.append(make_group("near", members))
    occurrences = sum(len(g["occurrences"]) for g in groups)
    counts = {
        "documents": len(inputs),
        "blocks": blocks,
        "groups": len(groups),
        "groups_exact": sum(1 for g in groups if g["kind"] == "exact"),
        "groups_near": sum(1 for g in groups if g["kind"] == "near"),
        "occurrences": occurrences,
        "skipped_tiny": skipped_tiny,
        "skipped_refs": skipped_refs,
    }
    scan_obj = {
        "schema": SCAN_SCHEMA, "id": "", "root_digest": root_digest, "method": method, "inputs": inputs,
        "groups": groups, "counts": counts, "scan_digest": "",
    }
    scan_obj["id"] = "dup_" + _dg({k2: v for k2, v in scan_obj.items() if k2 not in ("id", "scan_digest")})[:16]
    scan_obj["scan_digest"] = _dg({k2: v for k2, v in scan_obj.items() if k2 != "scan_digest"})
    return scan_obj


def scan(root: Any, *, threshold_ppm: Any = DEFAULT_THRESHOLD_PPM, shingle: Any = DEFAULT_SHINGLE,
         min_tokens: Any = DEFAULT_MIN_TOKENS) -> dict:
    """只读零写扫描 duplicate-docs/ 全部文档，返回 nf-duplicate-scan/1；不建目录、不改任何文件。"""
    method = _method(threshold_ppm, shingle, min_tokens)
    docs = _load_docs(root)
    return _scan_from_docs(docs, method)


# --------------------------------------------------------------------------- shape validators
def _check_method_shape(m: Any) -> None:
    _need(isinstance(m, dict) and set(m) == METHOD_KEYS, "method 字段集合不符")
    _need(m["name"] == METHOD_NAME, "method.name 不符")
    _need(m["normalization"] == NORMALIZATION, "method.normalization 不符")
    _need(m["tokenization"] == TOKENIZATION, "method.tokenization 不符")
    _need(m["exact"] == EXACT_RULE and m["near"] == NEAR_RULE and m["score"] == SCORE_RULE, "method 规则名不符")
    _need(_is_int(m["shingle"]) and 2 <= m["shingle"] <= 8, "method.shingle 非法")
    _need(_is_int(m["min_tokens"]) and 2 <= m["min_tokens"] <= 200 and m["min_tokens"] >= m["shingle"],
          "method.min_tokens 非法")
    _need(_is_int(m["threshold_ppm"]) and 0 <= m["threshold_ppm"] <= 1_000_000, "method.threshold_ppm 非法")
    _need(_is_num(m["threshold"]) and 0 <= m["threshold"] <= 1, "method.threshold 非法")
    _need(round(m["threshold"] * 1_000_000) == m["threshold_ppm"], "method.threshold 与 threshold_ppm 不一致")


def _check_occurrence_shape(o: Any, where: str) -> None:
    _need(isinstance(o, dict) and set(o) == OCC_KEYS, where + " 字段集合不符")
    _need(isinstance(o["id"], str) and bool(OCC_ID_RE.fullmatch(o["id"])), where + ".id 非法")
    _need(isinstance(o["doc_id"], str) and bool(DOC_ID_RE.fullmatch(o["doc_id"])), where + ".doc_id 非法")
    _need(o["path"] == _doc_rel(o["doc_id"]), where + ".path 必须为 duplicate-docs/<doc_id>.json")
    _need(isinstance(o["pointer"], str) and bool(POINTER_RE.fullmatch(o["pointer"])), where + ".pointer 非法")
    _need(isinstance(o["block_id"], str) and bool(BLOCK_ID_RE.fullmatch(o["block_id"])), where + ".block_id 非法")
    _need(isinstance(o["digest"], str) and bool(HEX64_RE.fullmatch(o["digest"])), where + ".digest 非法")
    _need(isinstance(o["text"], str) and 1 <= len(o["text"]) <= MAX_TEXT, where + ".text 非法")
    _need(sha256_hex(o["text"].encode("utf-8")) == o["digest"], where + ".digest 与 text 不符")
    _need(isinstance(o["preview"], str) and o["preview"] == _preview_text(o["text"]), where + ".preview 不符")
    _need(o["id"] == "occ_" + _dg({"schema": "nf-duplicate-occ-id/1", "doc_id": o["doc_id"],
                                   "pointer": o["pointer"], "digest": o["digest"]})[:12], where + ".id 不能由内容复算")


def _check_group_shape(g: Any, where: str) -> None:
    _need(isinstance(g, dict) and set(g) == GROUP_KEYS, where + " 字段集合不符")
    _need(g["kind"] in ("exact", "near"), where + ".kind 必须是 exact|near")
    occs = g["occurrences"]
    _need(isinstance(occs, list) and len(occs) >= 2, where + ".occurrences 至少 2 项")
    occ_ids: set[str] = set()
    for i, o in enumerate(occs):
        _check_occurrence_shape(o, where + ".occurrences[" + str(i) + "]")
        _need(o["id"] not in occ_ids, where + " occurrence id 重复")
        occ_ids.add(o["id"])
    order = [(o["doc_id"], o["block_id"], o["pointer"], o["digest"]) for o in occs]
    _need(order == sorted(order, key=lambda t: (t[0], int(t[2].split("/")[-1]))), where + " occurrences 顺序非法")
    _need(g["id"] == _group_id(g["kind"], occs), where + ".id 不能由内容复算")
    _need(_is_int(g["similarity_ppm"]) and 0 <= g["similarity_ppm"] <= 1_000_000, where + ".similarity_ppm 非法")
    _need(_is_num(g["similarity"]) and 0 <= g["similarity"] <= 1, where + ".similarity 必须在 0..1")
    _need(round(g["similarity"] * 1_000_000) == g["similarity_ppm"], where + ".similarity 与 similarity_ppm 不一致")
    if g["kind"] == "exact":
        _need(g["similarity_ppm"] == 1_000_000, where + " exact 组 similarity 必须为 1")
        for o in occs:
            _need(normalize_text(o["text"]) == normalize_text(occs[0]["text"]), where + " exact 组文本正规化后不相同")
    ex = g["explain"]
    _need(isinstance(ex, dict) and set(ex) == EXPLAIN_KEYS, where + ".explain 字段集合不符")
    _need(ex["method"] == "jaccard(shingle_sets)", where + ".explain.method 不符")
    _need(isinstance(ex["members"], list) and len(ex["members"]) == len(occs), where + ".explain.members 长度不符")
    for i, m in enumerate(ex["members"]):
        _need(isinstance(m, dict) and set(m) == MEMBER_KEYS, where + ".explain.members[" + str(i) + "] 字段集合不符")
        _need(m["occurrence"] == occs[i]["id"] and m["digest"] == occs[i]["digest"], where + " explain.members 与 occurrences 不符")
        _need(_is_int(m["tokens"]) and m["tokens"] >= 1 and _is_int(m["shingles"]) and m["shingles"] >= 1,
              where + " explain.members tokens/shingles 非法")
    want_pairs = len(occs) * (len(occs) - 1) // 2
    _need(isinstance(ex["pairs"], list) and len(ex["pairs"]) == want_pairs, where + ".explain.pairs 数量不符")
    for i, p in enumerate(ex["pairs"]):
        _need(isinstance(p, dict) and set(p) == PAIR_KEYS, where + ".explain.pairs[" + str(i) + "] 字段集合不符")
        _need(_is_int(p["intersection"]) and p["intersection"] >= 0 and _is_int(p["union"]) and p["union"] >= 0,
              where + " explain.pairs intersection/union 非法")
        _need(_is_int(p["jaccard_ppm"]) and 0 <= p["jaccard_ppm"] <= 1_000_000, where + " explain.pairs jaccard_ppm 非法")
    _need(ex["pairs"] and min(p["jaccard_ppm"] for p in ex["pairs"]) == g["similarity_ppm"],
          where + " similarity_ppm 必须等于两两 Jaccard 最小值")


def _check_scan_shape(scan_obj: Any) -> None:
    _need(isinstance(scan_obj, dict) and set(scan_obj) == SCAN_KEYS, "扫描结果字段集合不符")
    _need(scan_obj["schema"] == SCAN_SCHEMA, "扫描结果 schema 不符")
    _need(isinstance(scan_obj["id"], str) and bool(SCAN_ID_RE.fullmatch(scan_obj["id"])), "扫描 id 非法")
    _need(isinstance(scan_obj["root_digest"], str) and bool(HEX64_RE.fullmatch(scan_obj["root_digest"])),
          "扫描 root_digest 非法")
    _check_method_shape(scan_obj["method"])
    inputs = scan_obj["inputs"]
    _need(isinstance(inputs, list) and len(inputs) >= 1, "扫描 inputs 必须非空")
    seen_paths: set[str] = set()
    for i, inp in enumerate(inputs):
        _need(isinstance(inp, dict) and set(inp) == INPUT_KEYS, "inputs[" + str(i) + "] 字段集合不符")
        _need(isinstance(inp["path"], str) and inp["path"].startswith(DOCS_DIR + "/") and inp["path"].endswith(".json")
              and "/" not in inp["path"][len(DOCS_DIR) + 1:], "inputs[" + str(i) + "].path 非法")
        _need(isinstance(inp["sha256"], str) and bool(HEX64_RE.fullmatch(inp["sha256"])), "inputs sha256 非法")
        _need(_is_int(inp["bytes"]) and inp["bytes"] >= 1, "inputs bytes 非法")
        _need(inp["path"] not in seen_paths, "inputs path 重复")
        seen_paths.add(inp["path"])
    _need([i["path"] for i in inputs] == sorted(i["path"] for i in inputs), "inputs 必须按 path 升序")
    _need(scan_obj["root_digest"] == _dg({"schema": "nf-duplicate-root/1", "docs": inputs}),
          "root_digest 与 inputs 不符")
    groups = scan_obj["groups"]
    _need(isinstance(groups, list), "groups 必须是数组")
    seen_g: set[str] = set()
    seen_o: set[str] = set()
    for i, g in enumerate(groups):
        _check_group_shape(g, "groups[" + str(i) + "]")
        _need(g["id"] not in seen_g, "group id 重复")
        seen_g.add(g["id"])
        for o in g["occurrences"]:
            _need(o["id"] not in seen_o, "occurrence id 在扫描中重复")
            _need(o["path"] in seen_paths, "occurrence path 不在 inputs 中")
            seen_o.add(o["id"])
    c = scan_obj["counts"]
    _need(isinstance(c, dict) and set(c) == COUNTS_KEYS, "counts 字段集合不符")
    for k2, v in c.items():
        _need(_is_int(v) and v >= 0, "counts." + k2 + " 必须是非负整数")
    _need(c["documents"] == len(inputs), "counts.documents 与 inputs 不符")
    _need(c["groups"] == len(groups) == c["groups_exact"] + c["groups_near"], "counts.groups 不符")
    _need(c["groups_exact"] == sum(1 for g in groups if g["kind"] == "exact"), "counts.groups_exact 不符")
    _need(c["groups_near"] == sum(1 for g in groups if g["kind"] == "near"), "counts.groups_near 不符")
    _need(c["occurrences"] == sum(len(g["occurrences"]) for g in groups), "counts.occurrences 不符")
    _need(scan_obj["scan_digest"] == _dg({k2: v for k2, v in scan_obj.items() if k2 != "scan_digest"}),
          "scan_digest 复算不符")
    _need(scan_obj["id"] == "dup_" + _dg({k2: v for k2, v in scan_obj.items() if k2 not in ("id", "scan_digest")})[:16],
          "扫描 id 不能由内容复算")


def _build_block(plan: dict, by: str, at: str, reason: str) -> dict:
    block = {
        "schema": sb.SCHEMA, "id": plan["block_id"], "title": plan["title"], "body": plan["body"], "revision": 1,
        "digest": None,
        "history": [{"revision": 1, "previous_digest": None, "by": by, "at": at, "changed": ["body"],
                     "reason": reason}],
    }
    block["digest"] = digest({k: v for k, v in block.items() if k != "digest"})
    return block


def _make_plan(scan_obj: dict, group_id: Any) -> dict:
    _check_scan_shape(scan_obj)
    group = next((g for g in scan_obj["groups"] if g["id"] == group_id), None)
    _need(group is not None, "计划引用的组不存在于扫描结果：" + repr(group_id))
    title = "duplicate merge " + group["id"]
    body = group["occurrences"][0]["text"]
    plan = {
        "schema": PLAN_SCHEMA, "id": "", "scan_id": scan_obj["id"], "scan_digest": scan_obj["scan_digest"],
        "root_digest": scan_obj["root_digest"], "method": copy.deepcopy(scan_obj["method"]), "group_id": group["id"],
        "group": copy.deepcopy(group), "title": title, "block_id": sb.block_id_for_title(title), "body": body,
        "body_digest": _dg(body), "body_sha256": sha256_hex(body.encode("utf-8")),
        "selected_occurrences": [o["id"] for o in group["occurrences"]],
        "summary": {"occurrences": len(group["occurrences"]),
                    "documents": len({o["doc_id"] for o in group["occurrences"]}),
                    "kind": group["kind"], "similarity_ppm": group["similarity_ppm"]},
        "plan_digest": "",
    }
    plan["id"] = "dpl_" + _dg({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})[:16]
    plan["plan_digest"] = _dg({k: v for k, v in plan.items() if k != "plan_digest"})
    return plan


def _check_plan_shape(plan: Any) -> None:
    _need(isinstance(plan, dict) and set(plan) == PLAN_KEYS, "计划字段集合不符")
    _need(plan["schema"] == PLAN_SCHEMA, "计划 schema 不符")
    _need(isinstance(plan["id"], str) and bool(PLAN_ID_RE.fullmatch(plan["id"])), "计划 id 非法")
    _need(isinstance(plan["scan_id"], str) and bool(SCAN_ID_RE.fullmatch(plan["scan_id"])), "计划 scan_id 非法")
    _need(isinstance(plan["scan_digest"], str) and bool(HEX64_RE.fullmatch(plan["scan_digest"])), "计划 scan_digest 非法")
    _need(isinstance(plan["root_digest"], str) and bool(HEX64_RE.fullmatch(plan["root_digest"])), "计划 root_digest 非法")
    _check_method_shape(plan["method"])
    _check_group_shape(plan["group"], "plan.group")
    _need(plan["group_id"] == plan["group"]["id"], "plan.group_id 与 group.id 不符")
    _need(plan["title"] == "duplicate merge " + plan["group_id"], "plan.title 必须由 group_id 派生")
    _need(plan["block_id"] == sb.block_id_for_title(plan["title"]), "plan.block_id 必须由 title 派生")
    _need(plan["body"] == plan["group"]["occurrences"][0]["text"], "plan.body 必须等于组内首个出现的原文")
    _need(plan["body_digest"] == _dg(plan["body"]), "plan.body_digest 不符")
    _need(plan["body_sha256"] == sha256_hex(plan["body"].encode("utf-8")), "plan.body_sha256 不符")
    _need(plan["selected_occurrences"] == [o["id"] for o in plan["group"]["occurrences"]],
          "plan.selected_occurrences 与 group.occurrences 不符")
    s = plan["summary"]
    _need(isinstance(s, dict) and set(s) == PLAN_SUMMARY_KEYS, "plan.summary 字段集合不符")
    _need(s["occurrences"] == len(plan["group"]["occurrences"]), "plan.summary.occurrences 不符")
    _need(s["documents"] == len({o["doc_id"] for o in plan["group"]["occurrences"]}), "plan.summary.documents 不符")
    _need(s["kind"] == plan["group"]["kind"] and s["similarity_ppm"] == plan["group"]["similarity_ppm"],
          "plan.summary kind/similarity_ppm 不符")
    _need(plan["plan_digest"] == _dg({k: v for k, v in plan.items() if k != "plan_digest"}), "plan_digest 复算不符")
    _need(plan["id"] == "dpl_" + _dg({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})[:16],
          "计划 id 不能由内容复算")


def _check_shared_block(block: Any, where: str = "shared_block") -> None:
    _need(isinstance(block, dict) and set(block) == BLOCK_KEYS, where + " 字段集合不符")
    try:
        sb._validate_block(block, code="NF-DUP-004")
    except AppError as exc:
        if exc.code == "NF-DUP-004":
            raise
        _tamper(where + " 校验失败：" + str(exc.message))


def _check_pre_state_shape(pre: Any) -> None:
    _need(isinstance(pre, dict) and set(pre) == PRE_STATE_KEYS, "pre_state 字段集合不符")
    _need(isinstance(pre["root_digest"], str) and bool(HEX64_RE.fullmatch(pre["root_digest"])), "pre_state.root_digest 非法")
    docs = pre["docs"]
    _need(isinstance(docs, list) and len(docs) >= 1, "pre_state.docs 必须非空")
    seen: set[str] = set()
    for i, d in enumerate(docs):
        w = "pre_state.docs[" + str(i) + "]"
        _need(isinstance(d, dict) and set(d) == PRE_DOC_KEYS, w + " 字段集合不符")
        _need(isinstance(d["path"], str) and d["path"].startswith(DOCS_DIR + "/") and d["path"].endswith(".json")
              and "/" not in d["path"][len(DOCS_DIR) + 1:], w + ".path 非法")
        _need(isinstance(d["doc_id"], str) and bool(DOC_ID_RE.fullmatch(d["doc_id"])), w + ".doc_id 非法")
        _need(d["path"] == _doc_rel(d["doc_id"]), w + ".path 与 doc_id 不符")
        _need(isinstance(d["sha256"], str) and bool(HEX64_RE.fullmatch(d["sha256"])), w + ".sha256 非法")
        _need(_is_int(d["bytes"]) and d["bytes"] >= 1, w + ".bytes 非法")
        _need(isinstance(d["doc_digest"], str) and bool(HEX64_RE.fullmatch(d["doc_digest"])), w + ".doc_digest 非法")
        _need(isinstance(d["content_b64"], str) and len(d["content_b64"]) >= 1, w + ".content_b64 非法")
        _need(d["path"] not in seen, "pre_state.docs path 重复")
        seen.add(d["path"])
    _need([d["path"] for d in docs] == sorted(d["path"] for d in docs), "pre_state.docs 必须按 path 升序")
    _need(pre["root_digest"] == _dg({"schema": "nf-duplicate-root/1",
                                    "docs": [{"path": d["path"], "sha256": d["sha256"], "bytes": d["bytes"]} for d in docs]}),
          "pre_state.root_digest 与 docs 不符")


def _check_post_state_shape(post: Any) -> None:
    _need(isinstance(post, dict) and set(post) == POST_STATE_KEYS, "post_state 字段集合不符")
    _need(isinstance(post["root_digest"], str) and bool(HEX64_RE.fullmatch(post["root_digest"])), "post_state.root_digest 非法")
    docs = post["docs"]
    _need(isinstance(docs, list) and len(docs) >= 1, "post_state.docs 必须非空")
    seen: set[str] = set()
    for i, d in enumerate(docs):
        w = "post_state.docs[" + str(i) + "]"
        _need(isinstance(d, dict) and set(d) == POST_DOC_KEYS, w + " 字段集合不符")
        _need(isinstance(d["path"], str) and d["path"].startswith(DOCS_DIR + "/") and d["path"].endswith(".json")
              and "/" not in d["path"][len(DOCS_DIR) + 1:], w + ".path 非法")
        _need(isinstance(d["doc_id"], str) and bool(DOC_ID_RE.fullmatch(d["doc_id"])), w + ".doc_id 非法")
        _need(d["path"] == _doc_rel(d["doc_id"]), w + ".path 与 doc_id 不符")
        _need(isinstance(d["sha256"], str) and bool(HEX64_RE.fullmatch(d["sha256"])), w + ".sha256 非法")
        _need(_is_int(d["bytes"]) and d["bytes"] >= 1, w + ".bytes 非法")
        _need(isinstance(d["doc_digest"], str) and bool(HEX64_RE.fullmatch(d["doc_digest"])), w + ".doc_digest 非法")
        _need(d["path"] not in seen, "post_state.docs path 重复")
        seen.add(d["path"])
    _need([d["path"] for d in docs] == sorted(d["path"] for d in docs), "post_state.docs 必须按 path 升序")
    _need(post["root_digest"] == _dg({"schema": "nf-duplicate-root/1",
                                     "docs": [{"path": d["path"], "sha256": d["sha256"], "bytes": d["bytes"]} for d in docs]}),
          "post_state.root_digest 与 docs 不符")


def _check_archived_shape(a: Any, receipt_id: str) -> None:
    _need(isinstance(a, dict) and set(a) == ARCHIVED_KEYS, "archived_shared_block 字段集合不符")
    _need(isinstance(a["id"], str) and bool(sb.BLOCK_ID_RE.fullmatch(a["id"])), "archived_shared_block.id 非法")
    _need(isinstance(a["digest"], str) and bool(HEX64_RE.fullmatch(a["digest"])), "archived_shared_block.digest 非法")
    _need(a["revision"] == 1, "archived_shared_block.revision 必须为 1")
    _need(a["archive_path"] == UNDOS_DIR + "/" + receipt_id + "/shared-block.json", "archive_path 非法")
    _need(a["version_archive_path"] == UNDOS_DIR + "/" + receipt_id + "/shared-block-v1.json",
          "version_archive_path 非法")


def _check_receipt_shape(rec: Any) -> None:
    _need(isinstance(rec, dict) and set(rec) == RECEIPT_KEYS, "回执字段集合不符")
    _need(rec["schema"] == RECEIPT_SCHEMA, "回执 schema 不符")
    _need(isinstance(rec["id"], str) and bool(RECEIPT_ID_RE.fullmatch(rec["id"])), "回执 id 非法")
    _need(isinstance(rec["plan_id"], str) and bool(PLAN_ID_RE.fullmatch(rec["plan_id"])), "回执 plan_id 非法")
    for k in ("plan_digest", "scan_digest", "root_digest"):
        _need(isinstance(rec[k], str) and bool(HEX64_RE.fullmatch(rec[k])), "回执 " + k + " 非法")
    _need(isinstance(rec["scan_id"], str) and bool(SCAN_ID_RE.fullmatch(rec["scan_id"])), "回执 scan_id 非法")
    _check_group_shape(rec["group"], "receipt.group")
    _check_shared_block(rec["shared_block"], "receipt.shared_block")
    _need(rec["shared_block"]["id"] == sb.block_id_for_title("duplicate merge " + rec["group"]["id"]),
          "回执 shared_block.id 与 group 不符")
    _need(rec["shared_block"]["body"] == rec["group"]["occurrences"][0]["text"],
          "回执 shared_block.body 与 group 首个出现原文不符")
    _need(rec["shared_block"]["revision"] == 1 and rec["shared_block"]["schema"] == sb.SCHEMA,
          "回执 shared_block 必须是 revision 1 的 nf-shared-block/1")
    _need(_valid_label(rec["by"]), "回执 by 非法")
    _need(_valid_at(rec["at"]), "回执 at 非法")
    _need(_valid_reason(rec["reason"]), "回执 reason 非法")
    changes = rec["changes"]
    _need(isinstance(changes, list) and len(changes) >= 1, "回执 changes 必须非空")
    seen: set[str] = set()
    total = 0
    for i, ch in enumerate(changes):
        w = "receipt.changes[" + str(i) + "]"
        _need(isinstance(ch, dict) and set(ch) == CHANGE_KEYS, w + " 字段集合不符")
        _need(isinstance(ch["path"], str) and ch["path"].startswith(DOCS_DIR + "/") and ch["path"].endswith(".json")
              and "/" not in ch["path"][len(DOCS_DIR) + 1:], w + ".path 非法")
        _need(isinstance(ch["doc_id"], str) and bool(DOC_ID_RE.fullmatch(ch["doc_id"])), w + ".doc_id 非法")
        _need(ch["path"] == _doc_rel(ch["doc_id"]), w + ".path 与 doc_id 不符")
        _need(ch["path"] not in seen, w + ".path 重复")
        seen.add(ch["path"])
        for side in ("old", "new"):
            s = ch[side]
            _need(isinstance(s, dict) and set(s) == OLD_NEW_KEYS, w + "." + side + " 字段集合不符")
            _need(isinstance(s["sha256"], str) and bool(HEX64_RE.fullmatch(s["sha256"])), w + "." + side + ".sha256 非法")
            _need(isinstance(s["doc_digest"], str) and bool(HEX64_RE.fullmatch(s["doc_digest"])), w + "." + side + ".doc_digest 非法")
            _need(_is_int(s["bytes"]) and s["bytes"] >= 1 and _is_int(s["revision"]) and s["revision"] >= 1,
                  w + "." + side + " bytes/revision 非法")
        _need(ch["new"]["revision"] == ch["old"]["revision"] + 1, w + " revision 必须 +1")
        _need(ch["old"]["sha256"] != ch["new"]["sha256"], w + " old/new sha256 不能相同")
        reps = ch["replaced"]
        _need(isinstance(reps, list) and len(reps) >= 1, w + ".replaced 必须非空")
        for j, r in enumerate(reps):
            rp = w + ".replaced[" + str(j) + "]"
            _need(isinstance(r, dict) and set(r) == REPLACED_KEYS, rp + " 字段集合不符")
            _need(isinstance(r["occurrence"], str) and bool(OCC_ID_RE.fullmatch(r["occurrence"])), rp + ".occurrence 非法")
            _need(isinstance(r["pointer"], str) and bool(POINTER_RE.fullmatch(r["pointer"])), rp + ".pointer 非法")
            _need(isinstance(r["block_id"], str) and bool(BLOCK_ID_RE.fullmatch(r["block_id"])), rp + ".block_id 非法")
            _need(isinstance(r["before_digest"], str) and bool(HEX64_RE.fullmatch(r["before_digest"])), rp + ".before_digest 非法")
            ref = r["after_ref"]
            _need(isinstance(ref, dict) and set(ref) == REF_BLOCK_KEYS, rp + ".after_ref 字段集合不符")
            _need(ref["id"] == r["block_id"] and ref["type"] == "shared_block_ref", rp + ".after_ref 身份不符")
            _need(ref["block_id"] == rec["shared_block"]["id"] and ref["revision"] == 1
                  and ref["digest"] == rec["shared_block"]["digest"], rp + ".after_ref 未指向本回执共享块")
            total += 1
    _need(_is_int(rec["replaced"]) and rec["replaced"] == total, "回执 replaced 计数不符")
    _need([c["path"] for c in changes] == sorted(c["path"] for c in changes), "回执 changes 必须按 path 升序")
    _check_pre_state_shape(rec["pre_state"])
    _check_post_state_shape(rec["post_state"])
    _need(rec["root_digest"] == rec["pre_state"]["root_digest"], "回执 root_digest 必须等于 pre_state.root_digest")
    _need(rec["post_state"]["root_digest"] != rec["root_digest"], "合并后 root_digest 不能与合并前相同")
    _need([d["path"] for d in rec["pre_state"]["docs"]] == [d["path"] for d in rec["post_state"]["docs"]],
          "回执 pre_state/post_state 文件集必须一致")
    _need(rec["receipt_digest"] == _dg({k: v for k, v in rec.items() if k != "receipt_digest"}), "receipt_digest 复算不符")
    _need(rec["id"] == "drc_" + _dg({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16],
          "回执 id 不能由内容复算")


def _check_undo_shape(u: Any) -> None:
    _need(isinstance(u, dict) and set(u) == UNDO_KEYS, "撤销记录字段集合不符")
    _need(u["schema"] == UNDO_SCHEMA, "撤销记录 schema 不符")
    _need(isinstance(u["id"], str) and bool(UNDO_ID_RE.fullmatch(u["id"])), "撤销记录 id 非法")
    _need(isinstance(u["receipt_id"], str) and bool(RECEIPT_ID_RE.fullmatch(u["receipt_id"])), "撤销 receipt_id 非法")
    _need(isinstance(u["plan_id"], str) and bool(PLAN_ID_RE.fullmatch(u["plan_id"])), "撤销 plan_id 非法")
    _need(isinstance(u["scan_id"], str) and bool(SCAN_ID_RE.fullmatch(u["scan_id"])), "撤销 scan_id 非法")
    for k in ("receipt_digest", "plan_digest", "scan_digest", "restored_root_digest"):
        _need(isinstance(u[k], str) and bool(HEX64_RE.fullmatch(u[k])), "撤销 " + k + " 非法")
    _check_archived_shape(u["archived_shared_block"], u["receipt_id"])
    _need(_valid_label(u["by"]) and _valid_at(u["at"]) and _valid_reason(u["reason"]), "撤销 by/at/reason 非法")
    _need(u["undo_digest"] == _dg({k: v for k, v in u.items() if k != "undo_digest"}), "undo_digest 复算不符")
    _need(u["id"] == "dru_" + _dg({k: v for k, v in u.items() if k not in ("id", "undo_digest")})[:16],
          "撤销 id 不能由内容复算")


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


def _write_new(path: Path, data: bytes) -> None:
    if path.exists():
        try:
            cur = path.read_bytes()
        except OSError as exc:
            _err("NF-DUP-004", "存档读取失败：" + str(exc))
        if cur == data:
            return
        _tamper("存档已存在且内容不同：" + path.name)
    _atomic_write(path, data)


def _archive_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"


def _load_stored_json(path: Path, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-DUP-002", what + " 不存在或无法读取：" + path.name + "（" + str(exc) + "）")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + path.name + "（" + str(exc) + "）")


def _json_files(root: Path, rel: str) -> list[Path]:
    base = root / rel
    return sorted(p for p in base.glob("*.json") if p.is_file() and not p.is_symlink()) if base.is_dir() else []


def _load_scan_archive(root: Path, scan_id: str, *, missing_code: str = "NF-DUP-002") -> tuple[dict, Path]:
    _need(isinstance(scan_id, str) and bool(SCAN_ID_RE.fullmatch(scan_id)), "扫描 id 非法：" + repr(scan_id))
    path = root / SCANS_DIR / (scan_id + ".json")
    if not path.is_file():
        _err(missing_code, "扫描存档不存在：" + scan_id + "（" + SCANS_DIR + "/" + scan_id + ".json）")
    scan_obj = _load_stored_json(path, "扫描存档")
    _check_scan_shape(scan_obj)
    _need(scan_obj["id"] == scan_id, "扫描存档文件名与 id 不符")
    return scan_obj, path


def _load_plan_archive(root: Path, plan_id: str, *, missing_code: str = "NF-DUP-002") -> tuple[dict, Path]:
    _need(isinstance(plan_id, str) and bool(PLAN_ID_RE.fullmatch(plan_id)), "计划 id 非法：" + repr(plan_id))
    path = root / PLANS_DIR / (plan_id + ".json")
    if not path.is_file():
        _err(missing_code, "合并计划存档不存在：" + plan_id + "（" + PLANS_DIR + "/" + plan_id + ".json）")
    plan = _load_stored_json(path, "合并计划")
    _check_plan_shape(plan)
    _need(plan["id"] == plan_id, "计划存档文件名与 id 不符")
    return plan, path


def _undo_path(root: Path, receipt_id: str) -> Path:
    return root / UNDOS_DIR / (receipt_id + ".json")


def _undo_for_receipt(root: Path, receipt_id: str) -> dict | None:
    path = _undo_path(root, receipt_id)
    if not path.is_file():
        return None
    u = _load_stored_json(path, "撤销记录")
    _check_undo_shape(u)
    _need(u["receipt_id"] == receipt_id, "撤销记录文件名必须为 receipt_id")
    return u


def _find_undo_by_id(root: Path, undo_id: str) -> tuple[dict, Path]:
    for p in _json_files(root, UNDOS_DIR):
        u = _load_stored_json(p, "撤销记录")
        _check_undo_shape(u)
        _need(p.stem == u["receipt_id"], "撤销记录文件名必须为 receipt_id")
        if u["id"] == undo_id:
            return u, p
    _err("NF-DUP-002", "撤销记录不存在：" + undo_id)
    raise AssertionError("unreachable")


def _load_block_from_disk(root: Path, block_id: str) -> dict:
    path = root / SHARED_BLOCKS_DIR / (block_id + ".json")
    if path.is_symlink() or not path.is_file():
        _tamper("共享块不存在：" + block_id + "（" + SHARED_BLOCKS_DIR + "/" + block_id + ".json）")
    try:
        rec = sb._load_block_file(root, path)
    except AppError as exc:
        _tamper("共享块校验失败：" + block_id + "（" + str(exc.message) + "）")
    return rec


def _uses_referencing(root: Path, block_id: str) -> list[str]:
    out: list[str] = []
    for p in _json_files(root, SHARED_USES_DIR):
        try:
            obj = json.loads(p.read_bytes().decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict) and obj.get("block_id") == block_id:
            out.append(p.stem)
    return sorted(out)


def _shared_block_expected_matches(root: Path, rec: dict) -> None:
    """合并后的共享块必须仍在 shared-blocks/ 且与回执内嵌记录逐字段/字节一致。"""
    block = _load_block_from_disk(root, rec["shared_block"]["id"])
    _need(block == rec["shared_block"], "shared-blocks 中共享块与回执内嵌记录不一致（共享块被改）")
    path = root / SHARED_BLOCKS_DIR / (block["id"] + ".json")
    _need(path.read_bytes() == canonical_bytes(rec["shared_block"]), "共享块当前字节与回执记录不一致")


def _archived_block_paths(root: Path, receipt_id: str) -> tuple[Path, Path]:
    d = root / UNDOS_DIR / receipt_id
    return d / "shared-block.json", d / "shared-block-v1.json"


def _check_archived_block(root: Path, rec: dict) -> None:
    bp, vp = _archived_block_paths(root, rec["id"])
    for p, what in ((bp, "shared-block.json"), (vp, "shared-block-v1.json")):
        if not p.is_file():
            _tamper("撤销归档缺少共享块副本：" + what + "（" + str(p) + "）")
    _need(bp.read_bytes() == canonical_bytes(rec["shared_block"]), "撤销归档 shared-block.json 与回执共享块不一致")
    _need(vp.read_bytes() == canonical_bytes(rec["shared_block"]), "撤销归档 shared-block-v1.json 与回执共享块不一致")


# --------------------------------------------------------------------------- receipt evidence / post build
def _decode_pre_state(rec: dict) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for d in rec["pre_state"]["docs"]:
        try:
            raw = base64.b64decode(d["content_b64"], validate=True)
        except Exception:  # noqa: BLE001
            _tamper("pre_state.content_b64 不是合法 base64：" + d["path"])
        _need(len(raw) == d["bytes"] and sha256_hex(raw) == d["sha256"], "pre_state 字节数/sha256 复算不符：" + d["path"])
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except Exception as exc:  # noqa: BLE001
            _tamper("pre_state 文档不是合法 UTF-8 JSON：" + d["path"] + "（" + str(exc) + "）")
        _validate_doc_shape(doc, d["path"])
        _need(doc["id"] == d["doc_id"], "pre_state doc_id 与文档不符")
        _check_doc_digest(doc)
        _need(doc["doc_digest"] == d["doc_digest"], "pre_state doc_digest 与文档不符")
        out[d["path"]] = raw
    return out


def _build_post(pre_raw: dict[str, bytes], rec_or_plan: dict) -> tuple[dict[str, bytes], list[dict]]:
    """按回执/计划把组内出现块替换为 shared_block_ref；返回 (post raws, changes)。不读盘。"""
    group = rec_or_plan["group"]
    block = rec_or_plan["shared_block"] if "shared_block" in rec_or_plan else None
    _need(block is not None, "内部错误：_build_post 需要带 shared_block 的 receipt/plan")
    ref_digest = block["digest"]
    block_id = block["id"]
    by_doc: dict[str, list[dict]] = {}
    for o in group["occurrences"]:
        by_doc.setdefault(o["path"], []).append(o)
    post: dict[str, bytes] = {}
    changes: list[dict] = []
    for rel in sorted(pre_raw):
        raw = pre_raw[rel]
        if rel not in by_doc:
            post[rel] = raw
            continue
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except Exception as exc:  # noqa: BLE001
            _tamper("pre_state 文档不是合法 JSON：" + rel + "（" + str(exc) + "）")
        _validate_doc_shape(doc, rel)
        _check_doc_digest(doc)
        old_digest = doc["doc_digest"]
        old_rev = doc["revision"]
        after = copy.deepcopy(doc)
        reps: list[dict] = []
        for o in sorted(by_doc[rel], key=lambda x: int(x["pointer"].split("/")[-1])):
            idx = int(o["pointer"].split("/")[-1])
            _need(0 <= idx < len(after["blocks"]), "occurrence pointer 越界：" + rel + o["pointer"])
            blk = after["blocks"][idx]
            _need(blk.get("type") in SCAN_TYPES, "occurrence 必须指向可扫描文本块：" + rel + o["pointer"])
            _need(blk.get("id") == o["block_id"], "occurrence block_id 与文档块不符：" + rel + o["pointer"])
            _need(blk.get("text") == o["text"], "occurrence text 与文档块不符：" + rel + o["pointer"])
            _need(sha256_hex(blk["text"].encode("utf-8")) == o["digest"], "occurrence digest 与块文本不符")
            ref = {"id": o["block_id"], "type": "shared_block_ref", "block_id": block_id, "revision": 1,
                   "digest": ref_digest}
            after["blocks"][idx] = ref
            reps.append({"occurrence": o["id"], "pointer": o["pointer"], "block_id": o["block_id"],
                         "before_digest": o["digest"], "after_ref": ref})
        after["revision"] = old_rev + 1
        after["doc_digest"] = _doc_digest(after)
        new_raw = _archive_bytes(after)
        post[rel] = new_raw
        changes.append({
            "path": rel, "doc_id": doc["id"],
            "old": {"sha256": sha256_hex(raw), "bytes": len(raw), "doc_digest": old_digest, "revision": old_rev},
            "new": {"sha256": sha256_hex(new_raw), "bytes": len(new_raw), "doc_digest": after["doc_digest"],
                    "revision": after["revision"]},
            "replaced": reps,
        })
    changes.sort(key=lambda c: c["path"])
    return post, changes


def _post_state_from_raws(post_raw: dict[str, bytes]) -> dict:
    docs = []
    for rel in sorted(post_raw):
        raw = post_raw[rel]
        doc = json.loads(raw.decode("utf-8"))
        docs.append({"path": rel, "doc_id": doc["id"], "sha256": sha256_hex(raw), "bytes": len(raw),
                     "doc_digest": doc["doc_digest"]})
    return {"root_digest": _root_digest(post_raw), "docs": docs}


def _receipt_evidence(rec: dict, plan: dict, scan_obj: dict) -> None:
    """复核回执与计划/扫描/共享块/前后快照的绑定；任何不一致 → tamper。"""
    _need(rec["plan_id"] == plan["id"] and rec["plan_digest"] == plan["plan_digest"], "回执与计划 id/digest 不符")
    _need(rec["scan_id"] == plan["scan_id"] == scan_obj["id"] and rec["scan_digest"] == plan["scan_digest"] == scan_obj["scan_digest"],
          "回执/计划/扫描的 scan id/digest 不符")
    _need(rec["root_digest"] == plan["root_digest"] == scan_obj["root_digest"], "回执/计划/扫描 root_digest 不符")
    _need(_make_plan(scan_obj, plan["group_id"]) == plan, "计划与扫描重算结果不一致（伪造/篡改计划）")
    _need(rec["group"] == plan["group"], "回执内嵌组与计划组不一致")
    want_block = _build_block(plan, rec["by"], rec["at"], rec["reason"])
    _need(rec["shared_block"] == want_block, "回执共享块记录与计划/by/at/reason 重算结果不一致")
    pre_raw = _decode_pre_state(rec)
    _need(_root_digest(pre_raw) == rec["root_digest"], "pre_state 文件集 root_digest 与回执不符")
    cur_scan = _scan_from_docs({rel: (json.loads(raw.decode("utf-8")), raw) for rel, raw in pre_raw.items()}, plan["method"])
    _need(cur_scan == scan_obj, "按 pre_state 重算的扫描结果与扫描存档不一致")
    post_raw, changes = _build_post(pre_raw, rec)
    _need(changes == rec["changes"], "按 pre_state+计划重算的 changes 与回执不一致")
    post_state = _post_state_from_raws(post_raw)
    _need(post_state == rec["post_state"], "按 pre_state+计划重算的 post_state 与回执不一致")
    _need(post_state["root_digest"] != rec["root_digest"], "post_state 必须不同于 pre_state")
    _need(rec["replaced"] == sum(len(c["replaced"]) for c in changes), "回执 replaced 与重算不符")


# --------------------------------------------------------------------------- merge
def _receipts_for_plan(root: Path, plan_id: str) -> list[Path]:
    out: list[Path] = []
    for p in _json_files(root, RECEIPTS_DIR):
        obj = _load_stored_json(p, "回执")
        if isinstance(obj, dict) and obj.get("plan_id") == plan_id:
            out.append(p)
    return out


def merge(root: Any, group_id: Any = None, *, plan: Any = None, confirm: bool = False, by: Any = None,
          at: Any = None, reason: Any = None, expect_scan_digest: Any = None, threshold_ppm: Any = DEFAULT_THRESHOLD_PPM,
          shingle: Any = DEFAULT_SHINGLE, min_tokens: Any = DEFAULT_MIN_TOKENS) -> dict:
    """显式合并一个重复组到新建共享块：须 --confirm + 具名 --by + 非空 --reason。"""
    if not confirm:
        _err("NF-DUP-003", "merge 必须显式带 --confirm（确认把该组出现改为共享块引用并创建共享块）；本次零写")
    if by is None or by == "":
        _err("NF-DUP-003", "merge 必须显式给出具名 --by（谁批准本次合并）；本次零写")
    if not _valid_label(by):
        _err("NF-DUP-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    if reason is None or reason == "":
        _err("NF-DUP-003", "merge 必须显式给出非空 --reason（本次合并的理由）；本次零写")
    if not _valid_reason(reason):
        _err("NF-DUP-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    at_s = _at_arg(at)
    if expect_scan_digest is not None and not _hex64(expect_scan_digest):
        _err("NF-DUP-001", "--expect-scan-digest 必须是 64 位小写 hex")
    rootp = Path(root)
    docs = _load_docs(rootp)
    if plan is not None:
        if group_id is not None:
            _err("NF-DUP-001", "不能同时给 --plan 与 --group")
        _check_plan_shape(plan)
        if expect_scan_digest is not None and plan["scan_digest"] != expect_scan_digest:
            _err("NF-DUP-005", "计划 scan_digest 与 --expect-scan-digest 不符（stale）：本次零写")
        prior_plan = _receipts_for_plan(rootp, plan["id"])
        if prior_plan:
            _err("NF-DUP-003", "该计划已合并过（回执 " + prior_plan[0].stem + "）；拒绝重复 merge，请先 undo 或重新 scan；本次零写")
        scan_obj = _scan_from_docs(docs, plan["method"])
        if scan_obj["root_digest"] != plan["root_digest"]:
            _err("NF-DUP-005", "计划已过期（stale）：当前重复文档摘要与计划 root_digest 不符（scan 后文档已变化）；请重新 scan；本次零写")
        _need(scan_obj["scan_digest"] == plan["scan_digest"] and scan_obj["id"] == plan["scan_id"],
              "计划 scan id/digest 与当前文档重算的扫描不符（伪造/篡改计划）")
        plan_obj = _make_plan(scan_obj, plan["group_id"])
        _need(plan_obj == plan, "计划内容与当前文档重算结果不一致（伪造/篡改计划）")
    else:
        if not isinstance(group_id, str) or not GROUP_ID_RE.fullmatch(group_id):
            _err("NF-DUP-002", "merge 需要 --group <dg_...>（或 --plan <JSON|FILE|->）；实际 " + repr(group_id))
        method = _method(threshold_ppm, shingle, min_tokens)
        scan_obj = _scan_from_docs(docs, method)
        if expect_scan_digest is not None and scan_obj["scan_digest"] != expect_scan_digest:
            _err("NF-DUP-005", "当前扫描 scan_digest 与 --expect-scan-digest 不符（stale）；请重新 scan；本次零写")
        if not any(g["id"] == group_id for g in scan_obj["groups"]):
            _err("NF-DUP-002", "当前扫描中没有该重复组：" + group_id + "（可能已合并或文档已变，请重新 scan）")
        plan_obj = _make_plan(scan_obj, group_id)
    prior = _receipts_for_plan(rootp, plan_obj["id"])
    if prior:
        _err("NF-DUP-003", "该计划已合并过（回执 " + prior[0].stem + "）；拒绝重复 merge，请先 undo 或重新 scan；本次零写")
    title = plan_obj["title"]
    bid = plan_obj["block_id"]
    block_path = rootp / SHARED_BLOCKS_DIR / (bid + ".json")
    if block_path.exists() or (rootp / SHARED_BLOCKS_DIR / "versions" / bid).exists():
        _err("NF-DUP-003", "目标共享块 " + bid + " 已存在，拒绝覆盖；请先确认是否已合并/清理冲突；本次零写")
    block = _build_block(plan_obj, by, at_s, reason)
    _check_shared_block(block)
    pre_raw = {rel: raw for rel, (_doc, raw) in docs.items()}
    post_raw, changes = _build_post(pre_raw, {"group": plan_obj["group"], "block_id": bid, "shared_block": block})
    _need(len(changes) >= 1, "计划选中的组没有可替换的文档块")
    rec = {
        "schema": RECEIPT_SCHEMA, "id": "", "plan_id": plan_obj["id"], "plan_digest": plan_obj["plan_digest"],
        "scan_id": plan_obj["scan_id"], "scan_digest": plan_obj["scan_digest"], "root_digest": plan_obj["root_digest"],
        "group": copy.deepcopy(plan_obj["group"]), "shared_block": block, "changes": changes,
        "replaced": sum(len(c["replaced"]) for c in changes),
        "pre_state": {"root_digest": plan_obj["root_digest"], "docs": [
            {"path": rel, "doc_id": docs[rel][0]["id"], "sha256": sha256_hex(pre_raw[rel]), "bytes": len(pre_raw[rel]),
             "doc_digest": docs[rel][0]["doc_digest"], "content_b64": base64.b64encode(pre_raw[rel]).decode("ascii")}
            for rel in sorted(pre_raw)]},
        "post_state": _post_state_from_raws(post_raw),
        "by": by, "at": at_s, "reason": reason, "receipt_digest": "",
    }
    rec["id"] = "drc_" + _dg({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16]
    rec["receipt_digest"] = _dg({k: v for k, v in rec.items() if k != "receipt_digest"})
    _check_receipt_shape(rec)
    _receipt_evidence(rec, plan_obj, scan_obj)  # 写前自检
    scan_path = rootp / SCANS_DIR / (plan_obj["scan_id"] + ".json")
    plan_path = rootp / PLANS_DIR / (plan_obj["id"] + ".json")
    receipt_path = rootp / RECEIPTS_DIR / (rec["id"] + ".json")
    _write_new(scan_path, _archive_bytes(scan_obj))
    _write_new(plan_path, _archive_bytes(plan_obj))
    vpath = rootp / SHARED_BLOCKS_DIR / "versions" / bid / "v1.json"
    block_bytes = canonical_bytes(block)
    _write_new(vpath, block_bytes)
    _write_new(block_path, block_bytes)
    for rel in sorted(post_raw):
        if post_raw[rel] != pre_raw[rel]:
            _atomic_write(rootp / rel, post_raw[rel])
    _write_new(receipt_path, _archive_bytes(rec))
    result = {
        "schema": MERGE_SCHEMA, "merged": True, "plan_id": plan_obj["id"], "plan_digest": plan_obj["plan_digest"],
        "scan_id": plan_obj["scan_id"], "scan_digest": plan_obj["scan_digest"], "receipt_id": rec["id"],
        "receipt_digest": rec["receipt_digest"], "scan_path": SCANS_DIR + "/" + plan_obj["scan_id"] + ".json",
        "plan_path": PLANS_DIR + "/" + plan_obj["id"] + ".json", "receipt_path": RECEIPTS_DIR + "/" + rec["id"] + ".json",
        "group_id": plan_obj["group_id"],
        "block": {"id": bid, "title": title, "revision": block["revision"], "digest": block["digest"],
                  "path": SHARED_BLOCKS_DIR + "/" + bid + ".json"},
        "changes": [{"path": c["path"], "old_sha256": c["old"]["sha256"], "new_sha256": c["new"]["sha256"],
                     "old_doc_digest": c["old"]["doc_digest"], "new_doc_digest": c["new"]["doc_digest"],
                     "replaced": len(c["replaced"])} for c in changes],
        "summary": {"occurrences": len(plan_obj["group"]["occurrences"]), "kind": plan_obj["group"]["kind"],
                    "similarity_ppm": plan_obj["group"]["similarity_ppm"], "documents_changed": len(changes),
                    "blocks_replaced": rec["replaced"]},
        "pre_root_digest": plan_obj["root_digest"], "post_root_digest": rec["post_state"]["root_digest"],
        "merge_digest": "",
    }
    result["merge_digest"] = _dg({k: v for k, v in result.items() if k != "merge_digest"})
    return result


# --------------------------------------------------------------------------- receipt state / undo
def _receipt_state(root: Path, rec: dict, undo_rec: dict | None, cur_root: str | None) -> str:
    """返回 applied|undone|stale；顺带对共享块当前/归档状态做 fail-closed 校验（tamper 004）。"""
    bid = rec["shared_block"]["id"]
    if undo_rec is not None:
        _check_archived_block(root, rec)
        if (root / SHARED_BLOCKS_DIR / (bid + ".json")).exists():
            # 撤销后共享块文件不应仍在；若仍在且被改，_load_block_from_disk 会报 tamper
            try:
                _load_block_from_disk(root, bid)
            except AppError:
                raise
            return "stale"
        return "undone" if cur_root == rec["root_digest"] else "stale"
    _shared_block_expected_matches(root, rec)
    return "applied" if cur_root == rec["post_state"]["root_digest"] else "stale"


def undo(root: Any, target: Any, *, confirm: bool = False, by: Any = None, at: Any = None, reason: Any = None,
         expect_receipt_digest: Any = None) -> dict:
    """撤销一次合并：当前文档字节必须仍等于 receipt.post_state；精确恢复 pre_state 全部字节并归档共享块。"""
    if not confirm:
        _err("NF-DUP-003", "undo 必须显式带 --confirm（确认恢复 receipt.pre_state 记录的原始字节并归档新建共享块）；本次零写")
    if expect_receipt_digest is not None and not _hex64(expect_receipt_digest):
        _err("NF-DUP-001", "--expect-receipt-digest 必须是 64 位小写 hex")
    if not isinstance(target, str) or not RECEIPT_ID_RE.fullmatch(target):
        _err("NF-DUP-001", "undo 目标必须是合并回执 id（drc_...），实际 " + repr(target))
    by_s = "user" if by is None or by == "" else by
    if not _valid_label(by_s):
        _err("NF-DUP-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    at_s = _at_arg(at)
    reason_s = ("undo " + target) if reason is None or reason == "" else reason
    if not _valid_reason(reason_s):
        _err("NF-DUP-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    rootp = Path(root)
    rec, _rp, plan, scan_obj = _load_receipt_archive(rootp, target)
    if expect_receipt_digest is not None and rec["receipt_digest"] != expect_receipt_digest:
        _err("NF-DUP-005", "回执摘要与 --expect-receipt-digest 不符（stale）：实际 " + rec["receipt_digest"] + "；本次零写")
    if _undo_path(rootp, rec["id"]).is_file():
        _err("NF-DUP-003", "该回执已撤销过（撤销记录 " + UNDOS_DIR + "/" + rec["id"] + ".json 已存在）；拒绝重复 undo；本次零写")
    docs = _load_docs(rootp)
    cur_raw = {rel: raw for rel, (_d, raw) in docs.items()}
    cur_root = _root_digest(cur_raw)
    if cur_root != rec["post_state"]["root_digest"]:
        _err("NF-DUP-005", "当前重复文档摘要不等于 receipt.post_state.root_digest（合并后又被修改）→ stale，拒绝 undo；本次零写")
    bid = rec["shared_block"]["id"]
    _shared_block_expected_matches(rootp, rec)
    uses = _uses_referencing(rootp, bid)
    if uses:
        _err("NF-DUP-005", "共享块 " + bid + " 已被 shared-block-uses 引用（" + ", ".join(uses[:4]) + "）→ stale，拒绝 undo；本次零写")
    vdir = rootp / SHARED_BLOCKS_DIR / "versions" / bid
    if vdir.is_dir() and sorted(p.name for p in vdir.iterdir()) != ["v1.json"]:
        _tamper("共享块版本目录多余/缺失文件：" + str(vdir.name))
    pre_raw = _decode_pre_state(rec)
    _need(sorted(pre_raw) == sorted(cur_raw), "回执 pre_state 文件集与当前重复文档不一致")
    post_expected, _ch = _build_post(pre_raw, rec)
    _need(post_expected == cur_raw, "当前文档字节与按 pre_state 重算的合并后字节不一致")
    bp, vp = _archived_block_paths(rootp, rec["id"])
    block_raw = (rootp / SHARED_BLOCKS_DIR / (bid + ".json")).read_bytes()
    vraw = (vdir / "v1.json").read_bytes()
    _need(block_raw == canonical_bytes(rec["shared_block"]) and vraw == canonical_bytes(rec["shared_block"]),
          "共享块/版本字节与回执内嵌记录不一致")
    undo_rec = {
        "schema": UNDO_SCHEMA, "id": "", "receipt_id": rec["id"], "receipt_digest": rec["receipt_digest"],
        "plan_id": rec["plan_id"], "plan_digest": rec["plan_digest"], "scan_id": rec["scan_id"],
        "scan_digest": rec["scan_digest"], "restored_root_digest": rec["root_digest"],
        "archived_shared_block": {"id": bid, "digest": rec["shared_block"]["digest"], "revision": rec["shared_block"]["revision"],
                                  "archive_path": UNDOS_DIR + "/" + rec["id"] + "/shared-block.json",
                                  "version_archive_path": UNDOS_DIR + "/" + rec["id"] + "/shared-block-v1.json"},
        "by": by_s, "at": at_s, "reason": reason_s, "undo_digest": "",
    }
    undo_rec["id"] = "dru_" + _dg({k: v for k, v in undo_rec.items() if k not in ("id", "undo_digest")})[:16]
    undo_rec["undo_digest"] = _dg({k: v for k, v in undo_rec.items() if k != "undo_digest"})
    _check_undo_shape(undo_rec)
    # 写序：归档共享块副本 → 精确恢复文档字节 → 从 shared-blocks/ 移除本次新建块 → 写 undo 记录
    _write_new(bp, block_raw)
    _write_new(vp, vraw)
    for rel in sorted(pre_raw):
        if cur_raw[rel] != pre_raw[rel]:
            _atomic_write(rootp / rel, pre_raw[rel])
    (vdir / "v1.json").unlink()
    try:
        vdir.rmdir()
    except OSError:
        pass
    (rootp / SHARED_BLOCKS_DIR / (bid + ".json")).unlink()
    _write_new(_undo_path(rootp, rec["id"]), _archive_bytes(undo_rec))
    result = {
        "schema": UNDO_RESULT_SCHEMA, "undone": True, "receipt_id": rec["id"], "receipt_digest": rec["receipt_digest"],
        "undo_id": undo_rec["id"], "undo_digest": undo_rec["undo_digest"], "undo_path": UNDOS_DIR + "/" + rec["id"] + ".json",
        "restored_root_digest": rec["root_digest"],
        "files": [{"path": rel, "sha256": sha256_hex(pre_raw[rel]), "bytes": len(pre_raw[rel])} for rel in sorted(pre_raw)],
        "shared_block": {"id": bid, "digest": rec["shared_block"]["digest"], "revision": 1, "archived": True,
                         "archive_path": undo_rec["archived_shared_block"]["archive_path"],
                         "version_archive_path": undo_rec["archived_shared_block"]["version_archive_path"]},
        "undo_result_digest": "",
    }
    result["undo_result_digest"] = _dg({k: v for k, v in result.items() if k != "undo_result_digest"})
    return result


def _load_receipt_archive(root: Path, receipt_id: str) -> tuple[dict, Path, dict, dict]:
    _need(isinstance(receipt_id, str) and bool(RECEIPT_ID_RE.fullmatch(receipt_id)), "回执 id 非法：" + repr(receipt_id))
    path = root / RECEIPTS_DIR / (receipt_id + ".json")
    if not path.is_file():
        _err("NF-DUP-002", "合并回执存档不存在：" + receipt_id)
    rec = _load_stored_json(path, "合并回执")
    _check_receipt_shape(rec)
    _need(rec["id"] == receipt_id, "回执存档文件名与 id 不符")
    plan, _pp = _load_plan_archive(root, rec["plan_id"], missing_code="NF-DUP-004")
    scan_obj, _sp = _load_scan_archive(root, rec["scan_id"], missing_code="NF-DUP-004")
    _receipt_evidence(rec, plan, scan_obj)
    return rec, path, plan, scan_obj


# --------------------------------------------------------------------------- show / list
def _kind_of(target: Any) -> tuple[str, str]:
    if not isinstance(target, str) or not target.strip():
        _err("NF-DUP-001", "缺少扫描/计划/回执/撤销 id")
    t = target.strip()
    for d in (SCANS_DIR, PLANS_DIR, RECEIPTS_DIR, UNDOS_DIR):
        if t.startswith(d + "/") and t.endswith(".json") and "/" not in t[len(d) + 1:]:
            t = t[len(d) + 1:-5]
            break
    if SCAN_ID_RE.fullmatch(t):
        return "scan", t
    if PLAN_ID_RE.fullmatch(t):
        return "plan", t
    if RECEIPT_ID_RE.fullmatch(t):
        return "receipt", t
    if UNDO_ID_RE.fullmatch(t):
        return "undo", t
    _err("NF-DUP-001", "无法识别的 id（需要 dup_/dpl_/drc_/dru_ 前缀）：" + repr(target))
    raise AssertionError("unreachable")


def _current_scan(root: Path, method: dict) -> dict | None:
    try:
        docs = _load_docs(root)
    except AppError as exc:
        if exc.code == "NF-DUP-002":
            return None
        raise
    return _scan_from_docs(docs, method)


def _receipts_for_plan_checked(root: Path, plan_id: str) -> list[tuple[dict, Path]]:
    out: list[tuple[dict, Path]] = []
    for p in _json_files(root, RECEIPTS_DIR):
        rec = _load_stored_json(p, "合并回执")
        _check_receipt_shape(rec)
        _need(p.stem == rec["id"], "回执存档文件名与 id 不符")
        if rec["plan_id"] == plan_id:
            out.append((rec, p))
    return out


def _receipts_for_scan_checked(root: Path, scan_id: str) -> list[dict]:
    out: list[dict] = []
    for p in _json_files(root, RECEIPTS_DIR):
        rec = _load_stored_json(p, "合并回执")
        _check_receipt_shape(rec)
        _need(p.stem == rec["id"], "回执存档文件名与 id 不符")
        if rec["scan_id"] == scan_id:
            out.append(rec)
    return out


def _current_root_or_none(root: Path) -> tuple[dict[str, bytes] | None, str | None]:
    try:
        docs = _load_docs(root)
    except AppError as exc:
        if exc.code == "NF-DUP-002":
            return None, None
        raise
    raw = {rel: b for rel, (_d, b) in docs.items()}
    return raw, _root_digest(raw)


def show(root: Any, target: Any) -> dict:
    rootp = Path(root)
    kind, tid = _kind_of(target)
    cur_raw, cur_root = _current_root_or_none(rootp)
    out: dict[str, Any] = {"schema": SHOW_SCHEMA, "target": tid, "target_kind": kind, "status": "stale",
                           "scan": None, "plan": None, "receipt": None, "undo": None,
                           "current_root_digest": cur_root, "show_digest": ""}
    if kind == "scan":
        scan_obj, _sp = _load_scan_archive(rootp, tid)
        cur = _current_scan(rootp, scan_obj["method"])
        out["scan"] = scan_obj
        if cur is not None and cur == scan_obj:
            out["status"] = "current"
        else:
            state = "stale"
            for ref_rec in _receipts_for_scan_checked(rootp, tid):
                undo_rec = _undo_for_receipt(rootp, ref_rec["id"])
                st = _receipt_state(rootp, ref_rec, undo_rec, cur_root)
                if st == "applied":
                    state = "applied"
                    break
                if st == "undone":
                    state = "undone"
            out["status"] = state
    elif kind == "plan":
        plan, _pp = _load_plan_archive(rootp, tid)
        scan_obj, _sp = _load_scan_archive(rootp, plan["scan_id"], missing_code="NF-DUP-004")
        _need(_make_plan(scan_obj, plan["group_id"]) == plan, "计划与扫描重算结果不一致（伪造/篡改计划）")
        out["plan"] = plan
        out["scan"] = scan_obj
        recs = _receipts_for_plan_checked(rootp, tid)
        if recs:
            _need(len(recs) == 1, "同一计划存在多个回执")
            rec, _rp, _pl, _sc = _load_receipt_archive(rootp, recs[0][0]["id"])
            undo_rec = _undo_for_receipt(rootp, rec["id"])
            st = _receipt_state(rootp, rec, undo_rec, cur_root)
            out["receipt"] = rec
            out["undo"] = undo_rec
            out["status"] = st
        else:
            cur = _current_scan(rootp, plan["method"])
            out["status"] = "preview" if cur is not None and cur == scan_obj else "stale"
    elif kind == "receipt":
        rec, _rp, plan, scan_obj = _load_receipt_archive(rootp, tid)
        undo_rec = _undo_for_receipt(rootp, rec["id"])
        out.update({"receipt": rec, "plan": plan, "scan": scan_obj, "undo": undo_rec})
        out["status"] = _receipt_state(rootp, rec, undo_rec, cur_root)
    else:
        undo_rec, _up = _find_undo_by_id(rootp, tid)
        rec, _rp, plan, scan_obj = _load_receipt_archive(rootp, undo_rec["receipt_id"])
        _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_id"] == rec["plan_id"]
              and undo_rec["plan_digest"] == rec["plan_digest"] and undo_rec["scan_id"] == rec["scan_id"]
              and undo_rec["scan_digest"] == rec["scan_digest"], "撤销记录与回执/计划/扫描绑定不符")
        _check_archived_block(rootp, rec)
        bid = rec["shared_block"]["id"]
        block_present = (rootp / SHARED_BLOCKS_DIR / (bid + ".json")).exists()
        out.update({"undo": undo_rec, "receipt": rec, "plan": plan, "scan": scan_obj})
        out["status"] = "undone" if (cur_root == rec["root_digest"] and not block_present) else "stale"
    out["show_digest"] = _dg({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_all(root: Any) -> dict:
    rootp = Path(root)
    invalid: list[dict] = []
    scans: list[dict] = []
    plans: list[dict] = []
    receipts: list[dict] = []
    undos: list[dict] = []
    for p in _json_files(rootp, SCANS_DIR):
        try:
            obj = _load_stored_json(p, "扫描存档")
            _check_scan_shape(obj)
            _need(p.stem == obj["id"], "扫描存档文件名与 id 不符")
            scans.append({"id": obj["id"], "scan_digest": obj["scan_digest"], "root_digest": obj["root_digest"],
                          "groups": obj["counts"]["groups"], "occurrences": obj["counts"]["occurrences"]})
        except AppError as exc:
            invalid.append({"kind": "scan", "file": SCANS_DIR + "/" + p.name, "message": str(exc.message)})
    for p in _json_files(rootp, PLANS_DIR):
        try:
            obj = _load_stored_json(p, "合并计划")
            _check_plan_shape(obj)
            _need(p.stem == obj["id"], "计划存档文件名与 id 不符")
            plans.append({"id": obj["id"], "plan_digest": obj["plan_digest"], "scan_id": obj["scan_id"],
                          "group_id": obj["group_id"], "kind": obj["group"]["kind"]})
        except AppError as exc:
            invalid.append({"kind": "plan", "file": PLANS_DIR + "/" + p.name, "message": str(exc.message)})
    for p in _json_files(rootp, RECEIPTS_DIR):
        try:
            obj = _load_stored_json(p, "合并回执")
            _check_receipt_shape(obj)
            _need(p.stem == obj["id"], "回执存档文件名与 id 不符")
            receipts.append({"id": obj["id"], "receipt_digest": obj["receipt_digest"], "plan_id": obj["plan_id"],
                             "block_id": obj["shared_block"]["id"], "by": obj["by"], "at": obj["at"]})
        except AppError as exc:
            invalid.append({"kind": "receipt", "file": RECEIPTS_DIR + "/" + p.name, "message": str(exc.message)})
    for p in _json_files(rootp, UNDOS_DIR):
        try:
            obj = _load_stored_json(p, "撤销记录")
            _check_undo_shape(obj)
            _need(p.stem == obj["receipt_id"], "撤销记录文件名必须为 receipt_id")
            undos.append({"id": obj["id"], "undo_digest": obj["undo_digest"], "receipt_id": obj["receipt_id"],
                          "by": obj["by"], "at": obj["at"]})
        except AppError as exc:
            invalid.append({"kind": "undo", "file": UNDOS_DIR + "/" + p.name, "message": str(exc.message)})
    out = {"schema": LIST_SCHEMA, "scans": scans, "plans": plans, "receipts": receipts, "undos": undos,
           "invalid": invalid,
           "counts": {"scans": len(scans), "plans": len(plans), "receipts": len(receipts), "undos": len(undos),
                      "invalid": len(invalid)}, "list_digest": ""}
    out["list_digest"] = _dg({k: v for k, v in out.items() if k != "list_digest"})
    return out


# --------------------------------------------------------------------------- verify
def _verify_result(kind: str, target: str | None, counts: dict, items: list[dict], checks: list[str],
                   cur_root: str | None) -> dict:
    out = {"schema": VERIFY_SCHEMA, "verified": True, "scope": {"kind": kind, "target": target}, "counts": counts,
           "items": items, "checks": checks, "current_root_digest": cur_root, "verify_digest": ""}
    out["verify_digest"] = _dg({k: v for k, v in out.items() if k != "verify_digest"})
    return out


def _zero_counts(**kw) -> dict:
    out = {"scans": 0, "plans": 0, "receipts": 0, "undos": 0, "stale": 0, "invalid": 0}
    out.update(kw)
    return out


def _validate_external_scan(rootp: Path, scan_obj: Any) -> tuple[dict, str]:
    _check_scan_shape(scan_obj)
    docs = _load_docs(rootp)
    cur = _scan_from_docs(docs, scan_obj["method"])
    if cur["root_digest"] != scan_obj["root_digest"]:
        _err("NF-DUP-005", "扫描已过期（stale）：当前 duplicate-docs 摘要与扫描 root_digest 不符；请重新 scan")
    _need(cur == scan_obj, "扫描内容与当前文档重算结果不一致（伪造/篡改扫描）")
    return {"kind": "scan", "id": scan_obj["id"], "digest": scan_obj["scan_digest"], "state": "current"}, _root_digest(
        {rel: b for rel, (_d, b) in docs.items()})


def _validate_external_plan(rootp: Path, plan: Any) -> tuple[dict, str]:
    _check_plan_shape(plan)
    docs = _load_docs(rootp)
    cur = _scan_from_docs(docs, plan["method"])
    if cur["root_digest"] != plan["root_digest"]:
        _err("NF-DUP-005", "合并计划已过期（stale）：当前 duplicate-docs 摘要与计划 root_digest 不符；请重新 scan")
    _need(_make_plan(cur, plan["group_id"]) == plan, "计划与当前文档重算结果不一致（伪造/篡改计划）")
    return {"kind": "plan", "id": plan["id"], "digest": plan["plan_digest"], "state": "preview"}, cur["root_digest"]


def _verify_all(rootp: Path) -> dict:
    scans: dict[str, dict] = {}
    plans: dict[str, dict] = {}
    receipts: dict[str, tuple[dict, dict, dict]] = {}
    undos: dict[str, dict] = {}
    for p in _json_files(rootp, SCANS_DIR):
        obj = _load_stored_json(p, "扫描存档")
        _check_scan_shape(obj)
        _need(p.stem == obj["id"], "扫描存档文件名与 id 不符")
        scans[obj["id"]] = obj
    for p in _json_files(rootp, PLANS_DIR):
        obj = _load_stored_json(p, "合并计划")
        _check_plan_shape(obj)
        _need(p.stem == obj["id"], "计划存档文件名与 id 不符")
        _need(obj["scan_id"] in scans, "计划引用的扫描存档缺失：" + obj["scan_id"])
        _need(_make_plan(scans[obj["scan_id"]], obj["group_id"]) == obj, "计划与扫描存档重算结果不一致")
        plans[obj["id"]] = obj
    for p in _json_files(rootp, RECEIPTS_DIR):
        rec = _load_stored_json(p, "合并回执")
        _check_receipt_shape(rec)
        _need(p.stem == rec["id"], "回执存档文件名与 id 不符")
        _need(rec["plan_id"] in plans, "回执引用的计划存档缺失：" + rec["plan_id"])
        _need(rec["scan_id"] in scans, "回执引用的扫描存档缺失：" + rec["scan_id"] )
        _receipt_evidence(rec, plans[rec["plan_id"]], scans[rec["scan_id"]])
        receipts[rec["id"]] = (rec, plans[rec["plan_id"]], scans[rec["scan_id"]])
    for p in _json_files(rootp, UNDOS_DIR):
        u = _load_stored_json(p, "撤销记录")
        _check_undo_shape(u)
        _need(p.stem == u["receipt_id"], "撤销记录文件名必须为 receipt_id")
        _need(u["receipt_id"] in receipts, "撤销记录引用的回执缺失：" + u["receipt_id"])
        rec = receipts[u["receipt_id"]][0]
        _need(u["receipt_digest"] == rec["receipt_digest"] and u["plan_id"] == rec["plan_id"]
              and u["plan_digest"] == rec["plan_digest"] and u["scan_id"] == rec["scan_id"]
              and u["scan_digest"] == rec["scan_digest"] and u["restored_root_digest"] == rec["root_digest"]
              and u["archived_shared_block"]["id"] == rec["shared_block"]["id"]
              and u["archived_shared_block"]["digest"] == rec["shared_block"]["digest"], "撤销记录与回执绑定不符")
        _check_archived_block(rootp, rec)
        undos[u["id"]] = u
    _, cur_root = _current_root_or_none(rootp)
    cur_scan_cache: dict[str, dict | None] = {}
    rec_state: dict[str, str] = {}
    for rid, (rec, _pl, _sc) in receipts.items():
        undo_rec = next((u for u in undos.values() if u["receipt_id"] == rid), None)
        rec_state[rid] = _receipt_state(rootp, rec, undo_rec, cur_root)
    plan_state: dict[str, str] = {}
    for plid, plan in plans.items():
        recs = [(rid, rec) for rid, (rec, _pl, _sc) in receipts.items() if rec["plan_id"] == plid]
        _need(len(recs) <= 1, "同一计划存在多个回执")
        if recs:
            plan_state[plid] = rec_state[recs[0][0]]
        else:
            md = _dg(plan["method"])
            if md not in cur_scan_cache:
                cur_scan_cache[md] = _current_scan(rootp, plan["method"])
            cur = cur_scan_cache[md]
            plan_state[plid] = "preview" if cur is not None and cur == scans[plan["scan_id"]] else "stale"
    scan_state: dict[str, str] = {}
    for sid, s in scans.items():
        ref_recs = [rid for rid, (rec, _pl, _sc) in receipts.items() if rec["scan_id"] == sid]
        ref_states = [rec_state[rid] for rid in ref_recs]
        md = _dg(s["method"])
        if md not in cur_scan_cache:
            cur_scan_cache[md] = _current_scan(rootp, s["method"])
        cur = cur_scan_cache[md]
        if "applied" in ref_states:
            scan_state[sid] = "applied"
        elif "undone" in ref_states and cur == s:
            scan_state[sid] = "current"
        else:
            scan_state[sid] = "current" if cur is not None and cur == s else "stale"
    undo_state: dict[str, str] = {}
    for uid, u in undos.items():
        undo_state[uid] = "undone" if rec_state[u["receipt_id"]] == "undone" else "stale"
    items: list[dict] = []
    for sid in sorted(scans):
        items.append({"kind": "scan", "id": sid, "digest": scans[sid]["scan_digest"], "state": scan_state[sid]})
    for pid in sorted(plans):
        items.append({"kind": "plan", "id": pid, "digest": plans[pid]["plan_digest"], "state": plan_state[pid]})
    for rid in sorted(receipts):
        items.append({"kind": "receipt", "id": rid, "digest": receipts[rid][0]["receipt_digest"], "state": rec_state[rid]})
    for uid in sorted(undos):
        items.append({"kind": "undo", "id": uid, "digest": undos[uid]["undo_digest"], "state": undo_state[uid]})
    stale = sum(1 for it in items if it["state"] == "stale")
    counts = _zero_counts(scans=len(scans), plans=len(plans), receipts=len(receipts), undos=len(undos), stale=stale)
    checks = ["scans_closed_digest", "plans_bound_to_scans", "receipts_evidence_pre_post", "shared_blocks_match",
              "undos_archive_block", "current_state"]
    return _verify_result("all", None, counts, items, checks, cur_root)


def verify(root: Any, target: Any = None, scan: Any = None, plan: Any = None) -> dict:
    """只读 fail-closed：全量/单个归档/外部 scan/plan；tamper → 004，目标 stale → 005；全量 stale 计入 counts。"""
    if target is not None and (scan is not None or plan is not None):
        _err("NF-DUP-001", "verify 不能同时给 TARGET 与 --scan/--plan")
    if scan is not None and plan is not None:
        _err("NF-DUP-001", "verify 不能同时给 --scan 与 --plan")
    rootp = Path(root)
    if scan is not None:
        item, cur_root = _validate_external_scan(rootp, scan)
        counts = _zero_counts(scans=1)
        return _verify_result("scan_input", None, counts, [item], ["scan_closed_digest", "recomputed_from_current_docs"], cur_root)
    if plan is not None:
        item, cur_root = _validate_external_plan(rootp, plan)
        counts = _zero_counts(plans=1)
        return _verify_result("plan_input", None, counts, [item], ["plan_closed_digest", "plan_bound_to_scan",
                              "recomputed_from_current_docs"], cur_root)
    if target is None:
        return _verify_all(rootp)
    kind, tid = _kind_of(target)
    _, cur_root = _current_root_or_none(rootp)
    if kind == "scan":
        scan_obj, _sp = _load_scan_archive(rootp, tid)
        cur = _current_scan(rootp, scan_obj["method"])
        state = "current" if cur is not None and cur == scan_obj else "stale"
        extra_items: list[dict] = []
        counts = _zero_counts(scans=1)
        if state == "stale":
            for p in _json_files(rootp, RECEIPTS_DIR):
                rec = _load_stored_json(p, "合并回执")
                _check_receipt_shape(rec)
                if rec["scan_id"] != tid:
                    continue
                undo_rec = _undo_for_receipt(rootp, rec["id"])
                st = _receipt_state(rootp, rec, undo_rec, cur_root)
                if st in ("applied", "undone"):
                    state = st if st == "applied" else ("undone" if cur == scan_obj else "stale")
                    break
        if state == "stale":
            _err("NF-DUP-005", "扫描目标已过期（stale）：当前 duplicate-docs 与扫描 root_digest 不符；请重新 scan")
        extra_items.append({"kind": "scan", "id": tid, "digest": scan_obj["scan_digest"], "state": state})
        return _verify_result("scan", tid, counts, extra_items, ["scan_closed_digest", "current_state"], cur_root)
    if kind == "plan":
        plan_obj, _pp = _load_plan_archive(rootp, tid)
        scan_obj, _sp = _load_scan_archive(rootp, plan_obj["scan_id"], missing_code="NF-DUP-004")
        _need(_make_plan(scan_obj, plan_obj["group_id"]) == plan_obj, "计划与扫描存档重算结果不一致")
        recs = _receipts_for_plan_checked(rootp, tid)
        _need(len(recs) <= 1, "同一计划存在多个回执")
        counts = _zero_counts(plans=1)
        items: list[dict] = []
        if recs:
            rec, _rp, _pl, _sc = _load_receipt_archive(rootp, recs[0][0]["id"])
            undo_rec = _undo_for_receipt(rootp, rec["id"])
            st = _receipt_state(rootp, rec, undo_rec, cur_root)
            if st == "stale":
                _err("NF-DUP-005", "计划目标当前状态与该计划/回执记录不一致（stale）；请 show/verify 核对")
            state = st
        else:
            cur = _current_scan(rootp, plan_obj["method"])
            if cur is None or cur != scan_obj:
                _err("NF-DUP-005", "计划目标已过期（stale）：当前 duplicate-docs 与计划扫描不一致；请重新 scan")
            state = "preview"
        items.append({"kind": "plan", "id": tid, "digest": plan_obj["plan_digest"], "state": state})
        return _verify_result("plan", tid, counts, items, ["plan_closed_digest", "plan_bound_to_scan", "current_state"], cur_root)
    if kind == "receipt":
        rec, _rp, _pl, _sc = _load_receipt_archive(rootp, tid)
        undo_rec = _undo_for_receipt(rootp, rec["id"])
        st = _receipt_state(rootp, rec, undo_rec, cur_root)
        if st == "stale":
            _err("NF-DUP-005", "回执目标当前状态与 receipt.post_state/撤销记录不一致（stale）；请 show/verify 核对")
        counts = _zero_counts(receipts=1, undos=1 if undo_rec else 0)
        items = [{"kind": "receipt", "id": tid, "digest": rec["receipt_digest"], "state": st}]
        if undo_rec is not None:
            _need(undo_rec["receipt_digest"] == rec["receipt_digest"], "撤销记录与回执绑定不符")
            items.append({"kind": "undo", "id": undo_rec["id"], "digest": undo_rec["undo_digest"], "state": "undone"})
        checks = ["receipt_closed_digest", "receipt_evidence_pre_post", "shared_block_matches", "current_state"]
        return _verify_result("receipt", tid, counts, items, checks, cur_root)
    # undo target
    undo_rec, _up = _find_undo_by_id(rootp, tid)
    rec, _rp, plan, scan_obj = _load_receipt_archive(rootp, undo_rec["receipt_id"])
    _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_id"] == rec["plan_id"]
          and undo_rec["plan_digest"] == rec["plan_digest"] and undo_rec["scan_id"] == rec["scan_id"]
          and undo_rec["scan_digest"] == rec["scan_digest"] and undo_rec["restored_root_digest"] == rec["root_digest"]
          and undo_rec["archived_shared_block"]["id"] == rec["shared_block"]["id"]
          and undo_rec["archived_shared_block"]["digest"] == rec["shared_block"]["digest"], "撤销记录与回执绑定不符")
    _check_archived_block(rootp, rec)
    bid = rec["shared_block"]["id"]
    block_present = (rootp / SHARED_BLOCKS_DIR / (bid + ".json")).exists()
    if not (cur_root == rec["root_digest"] and not block_present):
        _err("NF-DUP-005", "撤销目标当前状态与该撤销记录不一致（stale）；current_root 必须等于撤销恢复的 root_digest 且共享块已归档")
    counts = _zero_counts(undos=1)
    items = [{"kind": "undo", "id": tid, "digest": undo_rec["undo_digest"], "state": "undone"}]
    return _verify_result("undo", tid, counts, items, ["undo_closed_digest", "archived_shared_block", "current_state"], cur_root)

