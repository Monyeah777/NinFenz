"""V7-30 大纲拖拽双向同步：nf-outline-doc/1 有序章节树 move-preview / move-apply / undo（纯 Python）。

模型：
  nf-outline-doc/1 {schema,id,title,revision,sections[],xrefs[],history[],doc_digest}
  section = {id:"sec-<编号>",number:"1.1",title,children[],blocks[]}
  block = {id,type:"heading"|"para"|"note"|"quote",text}；每个 section 首块必须是 heading，
          heading.text == "<number> <title>"（编号/正文标题双向同步由 move 重算）。
  xref = {id,from:<block id>,to:<section id>,label:"<target.number> <target.title>"}

一次确定性 move（from 源章节 -> 新父 parent(null=顶层)/index，先 detach 再 insert）：
  * 重算整棵树层级编号 (1, 1.1, 1.1.1 ...)，ID 由编号派生 sec-<number>；
  * 所有受影响 section 的 id/number、正文 heading 块 text、所有 xref.to/label 一并更新；
  * 非 heading 正文块多重集不变（content_hash_before == content_hash_after）。
preview 只读零写；apply 须 --confirm + 具名 --by + 非空 --reason + 计划仍对应当前文档字节；
写新 revision + history + receipt(pre_state 旧原文 base64 快照) + 旧版本归档；undo 精确恢复
移动前原始字节/revision，receipt/plan/undo 记录保留；篡改 NF-OL-004(exit 3)，过期 NF-OL-005(exit 3)。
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
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError

DOC_SCHEMA = "nf-outline-doc/1"
PREVIEW_SCHEMA = "nf-outline-move-preview/1"
RECEIPT_SCHEMA = "nf-outline-move-receipt/1"
UNDO_SCHEMA = "nf-outline-move-undo/1"
APPLY_SCHEMA = "nf-outline-move-apply-result/1"
UNDO_RESULT_SCHEMA = "nf-outline-move-undo-result/1"
SHOW_SCHEMA = "nf-outline-show/1"
LIST_SCHEMA = "nf-outline-list/1"
VERIFY_SCHEMA = "nf-outline-verify/1"
CREATE_SCHEMA = "nf-outline-doc-create-result/1"

DOCS_DIR = "outline-docs"
VERSIONS_DIR = "outline-docs/versions"
PLANS_DIR = "outline-plans"
RECEIPTS_DIR = "outline-receipts"
UNDOS_DIR = "outline-undos"

DOC_ID_RE = re.compile(r"^outl_[a-z0-9][a-z0-9_-]{0,40}$")
SEC_ID_RE = re.compile(r"^sec-([1-9][0-9]*(?:\.[1-9][0-9]*)*)$")
NUMBER_RE = re.compile(r"^[1-9][0-9]*(?:\.[1-9][0-9]*)*$")
BLOCK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
PLAN_ID_RE = re.compile(r"^omp_[0-9a-f]{16}$")
RECEIPT_ID_RE = re.compile(r"^omr_[0-9a-f]{16}$")
UNDO_ID_RE = re.compile(r"^omu_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

MAX_TITLE = 200
MAX_TEXT = 20000
MAX_LABEL = 200
MAX_REASON = 300
MAX_DEPTH = 32
MAX_SECTIONS = 2000
MAX_BLOCKS = 6000

BLOCK_TYPES = ("heading", "para", "note", "quote")
CONTENT_TYPES = ("para", "note", "quote")

DOC_KEYS = {"schema", "id", "title", "revision", "sections", "xrefs", "history", "doc_digest"}
SECTION_KEYS = {"id", "number", "title", "children", "blocks"}
BLOCK_KEYS = {"id", "type", "text"}
XREF_KEYS = {"id", "from", "to", "label"}
HISTORY_KEYS = {"revision", "action", "plan_id", "receipt_id", "from", "from_after", "parent_before", "parent_after",
                "index", "by", "at", "reason", "previous_digest"}

TREE_KEYS = {"id", "number", "title", "children"}
TO_KEYS = {"parent", "parent_after", "index"}
PREVIEW_KEYS = {"schema", "id", "doc_id", "base_revision", "base_doc_digest", "base_doc_sha256", "from", "from_after",
                "to", "before_tree", "after_tree", "numbering_changes", "id_changes", "xref_changes",
                "body_heading_changes", "content_hash_before", "content_hash_after", "block_counts_before",
                "block_counts_after", "summary", "preview_digest"}
NUMBERING_CHANGE_KEYS = {"id_before", "id_after", "title", "number_before", "number_after"}
ID_CHANGE_KEYS = {"id_before", "id_after"}
XREF_CHANGE_KEYS = {"id", "from", "to_before", "to_after", "label_before", "label_after"}
HEADING_CHANGE_KEYS = {"block_id", "section_before", "section_after", "text_before", "text_after"}
COUNT_KEYS = {"heading", "para", "note", "quote"}
SUMMARY_KEYS = {"sections", "numbering_changes", "id_changes", "xref_changes", "body_heading_changes",
                "content_blocks", "content_preserved", "xrefs", "xrefs_resolved"}

PRE_STATE_KEYS = {"path", "sha256", "bytes", "content_b64"}
POST_STATE_KEYS = {"path", "sha256", "bytes", "doc_digest", "revision"}
RECEIPT_KEYS = {"schema", "id", "plan_id", "plan_digest", "doc_id", "preview", "pre_state", "post_state",
                "old_version_path", "changes", "by", "at", "reason", "receipt_digest"}
CHANGE_KEYS = {"path", "before_sha256", "after_sha256"}
UNDO_KEYS = {"schema", "id", "receipt_id", "receipt_digest", "plan_id", "plan_digest", "doc_id", "restored_revision",
             "restored_doc_digest", "restored_sha256", "restored_bytes", "by", "at", "reason", "undo_digest"}
APPLY_RESULT_KEYS = {"schema", "applied", "plan_id", "plan_digest", "receipt_id", "receipt_digest", "plan_path",
                     "receipt_path", "doc_id", "revision", "doc_path", "old_version_path", "changes", "summary",
                     "post_doc_digest", "post_doc_sha256", "apply_digest"}
UNDO_RESULT_KEYS = {"schema", "undone", "receipt_id", "receipt_digest", "undo_id", "undo_digest", "undo_path",
                    "doc_id", "restored_revision", "restored_doc_digest", "restored_sha256", "restored_bytes",
                    "files", "undo_result_digest"}
FILE_KEYS = {"path", "sha256", "bytes"}
SHOW_KEYS = {"schema", "target", "target_kind", "status", "doc", "plan", "receipt", "undo", "current_doc_digest",
             "current_doc_sha256", "show_digest"}
LIST_DOC_KEYS = {"id", "title", "revision", "doc_digest", "sha256", "sections", "xrefs"}
LIST_PLAN_KEYS = {"id", "plan_digest", "doc_id", "from", "from_after", "parent", "index", "status"}
LIST_RECEIPT_KEYS = {"id", "receipt_digest", "plan_id", "doc_id", "by", "at", "status"}
LIST_UNDO_KEYS = {"id", "undo_digest", "receipt_id", "doc_id", "by", "at", "status"}
INVALID_KEYS = {"kind", "file", "message"}
LIST_KEYS = {"schema", "docs", "plans", "receipts", "undos", "invalid", "counts", "list_digest"}
COUNT_KEYS_LIST = {"docs", "plans", "receipts", "undos", "invalid"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "verify_digest"}
VERIFY_COUNT_KEYS = {"docs", "plans", "receipts", "undos", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-OL-004", message="大纲文档/计划/回执/撤销被篡改或存档损坏：" + msg)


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


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _valid_reason(v: Any, limit: int = MAX_REASON) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= limit and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _valid_title(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TITLE and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-OL-001", "--at 必须是带时区的 ISO8601 时间（如 2026-12-19T09:30:00Z），实际 " + repr(at), path="$.at")
    return at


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
        _err("NF-OL-001", what + " 不是合法 JSON：" + str(exc))
    try:
        canonical_bytes(value)
    except Exception as exc:  # noqa: BLE001
        _err("NF-OL-001", what + " 含不可 canonical 的值（浮点/非法类型）：" + str(exc))
    return value


def read_input_json(source: Any, *, what: str = "--plan") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-OL-001", what + " 不能为空")
    if source == "-":
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(source, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-OL-002", what + " 文件不存在：" + raw)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-OL-001", what + " 读取失败：" + str(exc))
    return _parse_json_input(text, what=what)


# --------------------------------------------------------------------------- document validation (NF-OL-001)
def _doc_bad(path: str, msg: str):
    _err("NF-OL-001", "大纲文档结构非法：" + msg, path=path)


def _validate_doc_shape(doc: Any, path: str = "outline-docs/<id>.json") -> None:
    if not isinstance(doc, dict):
        _doc_bad(path, "顶层必须是对象")
    if set(doc) != DOC_KEYS:
        _doc_bad(path, "字段集合必须为 {schema,id,title,revision,sections,xrefs,history,doc_digest}，实际 "
                 + str(sorted(str(k) for k in doc)))
    if doc.get("schema") != DOC_SCHEMA:
        _doc_bad(path + "/schema", "schema 必须为 " + DOC_SCHEMA)
    did = doc.get("id")
    if not isinstance(did, str) or not DOC_ID_RE.fullmatch(did):
        _doc_bad(path + "/id", "id 必须匹配 ^outl_[a-z0-9][a-z0-9_-]{0,40}$")
    if not _valid_title(doc.get("title")):
        _doc_bad(path + "/title", "title 必须是 1..200 单行非空字符串")
    rev = doc.get("revision")
    if not _is_int(rev) or rev < 1:
        _doc_bad(path + "/revision", "revision 必须是 >=1 整数")
    if not _hex64(doc.get("doc_digest")):
        _doc_bad(path + "/doc_digest", "doc_digest 必须是 64 位小写 hex")

    state = {"sections": 0, "blocks": 0, "sec_ids": set(), "block_ids": set()}
    by_id: dict[str, dict] = {}

    def walk(nodes: Any, prefix: str | None, depth: int, where: str) -> None:
        if depth > MAX_DEPTH:
            _doc_bad(where, "章节树深度超过 " + str(MAX_DEPTH))
        if not isinstance(nodes, list):
            _doc_bad(where, "children/sections 必须是数组")
        for i, node in enumerate(nodes):
            w = where + "/" + str(i)
            state["sections"] += 1
            if state["sections"] > MAX_SECTIONS:
                _doc_bad(w, "章节数超过 " + str(MAX_SECTIONS))
            if not isinstance(node, dict) or set(node) != SECTION_KEYS:
                _doc_bad(w, "section 字段集合必须为 {id,number,title,children,blocks}")
            number = str(i + 1) if prefix is None else prefix + "." + str(i + 1)
            if node.get("number") != number:
                _doc_bad(w + "/number", "number 与树位置派生编号不符（应为 " + number + "）")
            if node.get("id") != "sec-" + number:
                _doc_bad(w + "/id", "id 必须由编号派生为 sec-" + number)
            if node.get("id") in state["sec_ids"]:
                _doc_bad(w + "/id", "section id 重复：" + str(node.get("id")))
            state["sec_ids"].add(node.get("id"))
            if not _valid_title(node.get("title")):
                _doc_bad(w + "/title", "title 必须是 1..200 单行非空字符串")
            blocks = node.get("blocks")
            if not isinstance(blocks, list) or not blocks:
                _doc_bad(w + "/blocks", "blocks 必须是非空数组（首块为 heading）")
            heading_seen = False
            for j, blk in enumerate(blocks):
                bw = w + "/blocks/" + str(j)
                state["blocks"] += 1
                if state["blocks"] > MAX_BLOCKS:
                    _doc_bad(bw, "块数超过 " + str(MAX_BLOCKS))
                if not isinstance(blk, dict) or set(blk) != BLOCK_KEYS:
                    _doc_bad(bw, "block 字段集合必须为 {id,type,text}")
                bid = blk.get("id")
                if not isinstance(bid, str) or not BLOCK_ID_RE.fullmatch(bid):
                    _doc_bad(bw + "/id", "block id 必须匹配 ^[a-z][a-z0-9_]{1,47}$")
                if bid in state["block_ids"]:
                    _doc_bad(bw + "/id", "block id 重复：" + bid)
                state["block_ids"].add(bid)
                btype = blk.get("type")
                if btype not in BLOCK_TYPES:
                    _doc_bad(bw + "/type", "block type 必须属于 " + str(list(BLOCK_TYPES)))
                text = blk.get("text")
                if not isinstance(text, str) or not (1 <= len(text) <= MAX_TEXT) or "\x00" in text:
                    _doc_bad(bw + "/text", "text 必须是 1.." + str(MAX_TEXT) + " 非空字符串")
                if j == 0:
                    if btype != "heading":
                        _doc_bad(bw + "/type", "每个 section 的首块必须是 heading（正文标题与大纲双向同步）")
                    heading_seen = True
                    if text != number + " " + node.get("title"):
                        _doc_bad(bw + "/text", "heading.text 必须等于编号 + 空格 + 标题（" + number + " " + str(node.get("title")) + "）")
                elif btype == "heading":
                    _doc_bad(bw + "/type", "每个 section 只能有一个 heading 且必须为首块")
            if not heading_seen:
                _doc_bad(w + "/blocks", "缺少 heading 首块")
            by_id[node["id"]] = {"number": number, "title": node["title"]}
            walk(node.get("children"), number, depth + 1, w + "/children")

    walk(doc.get("sections"), None, 1, path + "/sections")

    xrefs = doc.get("xrefs")
    if not isinstance(xrefs, list):
        _doc_bad(path + "/xrefs", "xrefs 必须是数组")
    xr_ids: set[str] = set()
    for i, xr in enumerate(xrefs):
        w = path + "/xrefs/" + str(i)
        if not isinstance(xr, dict) or set(xr) != XREF_KEYS:
            _doc_bad(w, "xref 字段集合必须为 {id,from,to,label}")
        xid = xr.get("id")
        if not isinstance(xid, str) or not BLOCK_ID_RE.fullmatch(xid) or xid in xr_ids:
            _doc_bad(w + "/id", "xref id 必须唯一且匹配 ^[a-z][a-z0-9_]{1,47}$")
        xr_ids.add(xid)
        if xr.get("from") not in state["block_ids"]:
            _doc_bad(w + "/from", "xref.from 必须引用已有 block id：" + str(xr.get("from")))
        if xr.get("to") not in by_id:
            _doc_bad(w + "/to", "xref.to 必须引用已有 section id：" + str(xr.get("to")))
        target = by_id[xr["to"]]
        want_label = target["number"] + " " + target["title"]
        if xr.get("label") != want_label:
            _doc_bad(w + "/label", "xref.label 必须等于目标编号 + 空格 + 标题（" + want_label + "）")
        if not _valid_label(xr.get("label")):
            _doc_bad(w + "/label", "xref.label 非法")

    history = doc.get("history")
    if not isinstance(history, list):
        _doc_bad(path + "/history", "history 必须是数组")
    if len(history) != rev - 1:
        _doc_bad(path + "/history", "history 长度必须等于 revision-1（revision=" + str(rev) + "）")
    for i, h in enumerate(history):
        w = path + "/history/" + str(i)
        if not isinstance(h, dict) or set(h) != HISTORY_KEYS:
            _doc_bad(w, "history 条目字段集合不符（closed）")
        if h.get("revision") != i + 2 or not _is_int(h.get("revision")):
            _doc_bad(w + "/revision", "history.revision 必须按序等于 " + str(i + 2))
        if h.get("action") != "move":
            _doc_bad(w + "/action", "history.action 必须为 move")
        if not isinstance(h.get("plan_id"), str) or not PLAN_ID_RE.fullmatch(h["plan_id"]):
            _doc_bad(w + "/plan_id", "history.plan_id 非法")
        if not isinstance(h.get("receipt_id"), str) or not RECEIPT_ID_RE.fullmatch(h["receipt_id"]):
            _doc_bad(w + "/receipt_id", "history.receipt_id 非法")
        for key in ("from", "from_after"):
            if not isinstance(h.get(key), str) or not SEC_ID_RE.fullmatch(h[key]):
                _doc_bad(w + "/" + key, "history." + key + " 必须是 sec-<编号>")
        for key in ("parent_before", "parent_after"):
            if h.get(key) is not None and (not isinstance(h[key], str) or not SEC_ID_RE.fullmatch(h[key])):
                _doc_bad(w + "/" + key, "history." + key + " 必须是 null 或 sec-<编号>")
        if not _is_int(h.get("index")) or h["index"] < 0:
            _doc_bad(w + "/index", "history.index 必须是非负整数")
        if not _valid_label(h.get("by")):
            _doc_bad(w + "/by", "history.by 非法")
        if not _valid_at(h.get("at")):
            _doc_bad(w + "/at", "history.at 非法")
        if not _valid_reason(h.get("reason")):
            _doc_bad(w + "/reason", "history.reason 非法")
        if not _hex64(h.get("previous_digest")):
            _doc_bad(w + "/previous_digest", "history.previous_digest 必须是 64 位小写 hex")


def _doc_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "doc_digest"})


def _check_doc_digest(doc: dict) -> None:
    _need(_doc_digest(doc) == doc["doc_digest"], "doc_digest 复算不符（文档内容被改）")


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
            _err("NF-OL-004", "存档读取失败：" + str(exc))
        if cur == data:
            return
        _tamper("存档已存在且内容不同：" + path.name)
    _atomic_write(path, data)


def _archive_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


def _load_stored_json(path: Path, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-OL-002", what + " 不存在或无法读取：" + path.name + "（" + str(exc) + "）")
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + path.name + "（" + str(exc) + "）")


def _doc_rel(doc_id: str) -> str:
    return DOCS_DIR + "/" + doc_id + ".json"


def _doc_path(root: Path, doc_id: str) -> Path:
    return root / DOCS_DIR / (doc_id + ".json")


def _load_doc(root: Path, doc_id: Any) -> tuple[dict, bytes, str]:
    if not isinstance(doc_id, str) or not DOC_ID_RE.fullmatch(doc_id):
        _err("NF-OL-001", "非法大纲文档 id（需要 outl_...）：" + repr(doc_id), path="$.doc")
    path = _doc_path(Path(root), doc_id)
    if not path.is_file():
        _err("NF-OL-002", "大纲文档不存在：" + doc_id + "（" + _doc_rel(doc_id) + "）")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-OL-002", "大纲文档无法读取：" + str(exc))
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        _tamper("大纲文档不是合法 UTF-8 JSON：" + _doc_rel(doc_id) + "（" + str(exc) + "）")
    _validate_doc_shape(doc, _doc_rel(doc_id))
    if doc["id"] != doc_id:
        _tamper("大纲文档文件名与 id 不符：" + doc_id + " != " + str(doc["id"]))
    _check_doc_digest(doc)
    return doc, raw, _doc_rel(doc_id)


def _resolve_doc_id(root: Path, doc_id: Any, *, from_id: Any = None) -> str:
    if doc_id is not None:
        if not isinstance(doc_id, str) or not DOC_ID_RE.fullmatch(doc_id):
            _err("NF-OL-001", "非法 --doc（需要 outl_...）：" + repr(doc_id), path="$.doc")
        return doc_id
    base = Path(root) / DOCS_DIR
    ids: list[str] = []
    if base.is_dir():
        for p in sorted(base.glob("*.json")):
            if p.is_file() and DOC_ID_RE.fullmatch(p.stem):
                ids.append(p.stem)
    if not ids:
        _err("NF-OL-002", "没有大纲文档：" + DOCS_DIR + "/*.json 不存在；请先放入 nf-outline-doc/1 文档")
    if len(ids) == 1:
        return ids[0]
    hint = ("；from=" + str(from_id)) if from_id else ""
    _err("NF-OL-001", "存在多个大纲文档（" + ", ".join(ids[:6]) + "）；请用 --doc 指定" + hint)
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- move engine
def _norm_parent(parent: Any) -> str | None:
    if parent is None:
        return None
    if isinstance(parent, str) and parent in ("root", ""):
        return None
    if isinstance(parent, str) and SEC_ID_RE.fullmatch(parent):
        return parent
    _err("NF-OL-001", "parent 必须是已有章节 id（sec-<编号>）或 root/null，实际 " + repr(parent), path="$.to.parent")
    raise AssertionError("unreachable")


def _tree_view(sections: list) -> list:
    return [{"id": s["id"], "number": s["number"], "title": s["title"], "children": _tree_view(s["children"])}
            for s in sections]


def _id_tree(sections: list) -> list:
    return [[s["id"], _id_tree(s["children"])] for s in sections]


def _locate(sections: list, target_id: str):
    def rec(nodes: list, parent_node: dict | None):
        for i, node in enumerate(nodes):
            if node["id"] == target_id:
                return nodes, i, parent_node
            got = rec(node["children"], node)
            if got is not None:
                return got
        return None
    return rec(sections, None)


def _find_section(sections: list, target_id: str) -> dict | None:
    got = _locate(sections, target_id)
    if got is None:
        return None
    return got[0][got[1]]


def _subtree_ids(node: dict) -> set[str]:
    out = {node["id"]}
    for ch in node["children"]:
        out |= _subtree_ids(ch)
    return out


def _content_blocks(sections: list) -> list[dict]:
    out: list[dict] = []

    def walk(nodes: list) -> None:
        for n in nodes:
            for b in n["blocks"]:
                if b["type"] != "heading":
                    out.append({"id": b["id"], "type": b["type"], "text": b["text"]})
            walk(n["children"])

    walk(sections)
    return out


def _content_hash(sections: list) -> str:
    blocks = _content_blocks(sections)
    ordered = sorted(blocks, key=lambda b: canonical_bytes(b))
    return digest(ordered)


def _block_counts(sections: list) -> dict:
    out = {t: 0 for t in BLOCK_TYPES}

    def walk(nodes: list) -> None:
        for n in nodes:
            for b in n["blocks"]:
                out[b["type"]] += 1
            walk(n["children"])

    walk(sections)
    return out


def _move_sections(doc: dict, from_id: Any, parent: Any, index: Any) -> dict:
    """纯函数：对 doc 的 sections/xrefs 的深拷贝执行确定性 move 并重算编号/ID/heading/xref。"""
    if not isinstance(from_id, str) or not SEC_ID_RE.fullmatch(from_id):
        _err("NF-OL-001", "from 必须是合法的章节 id（sec-<编号>），实际 " + repr(from_id), path="$.from")
    parent_id = _norm_parent(parent)
    if not _is_int(index):
        _err("NF-OL-001", "index 必须是整数（插入位置，0 基；先 detach 再 insert），实际 " + repr(index), path="$.to.index")
    if index < 0:
        _err("NF-OL-001", "index 不能为负：" + str(index), path="$.to.index")

    sections = copy.deepcopy(doc["sections"])
    xrefs = copy.deepcopy(doc["xrefs"])
    before_tree = _tree_view(sections)
    before_ids = _id_tree(sections)

    loc = _locate(sections, from_id)
    if loc is None:
        _err("NF-OL-001", "from 章节不存在：" + from_id, path="$.from")
    src_list, src_idx, _src_parent = loc
    src_node = src_list[src_idx]
    sub_ids = _subtree_ids(src_node)
    if parent_id is not None:
        if parent_id in sub_ids:
            _err("NF-OL-001", "非法 move（环）：不能把 " + from_id + " 移入自身或自己的后代（parent=" + parent_id + "）",
                 path="$.to.parent")
        if _find_section(sections, parent_id) is None:
            _err("NF-OL-001", "父章节不存在：" + parent_id, path="$.to.parent")

    moved = src_list.pop(src_idx)
    target_list = sections if parent_id is None else _find_section(sections, parent_id)["children"]
    if index > len(target_list):
        _err("NF-OL-001", "index 越界：" + str(index) + " 超出可插入位置 0.." + str(len(target_list))
             + "（先 detach 源节点后计）", path="$.to.index")
    target_list.insert(index, moved)

    if _id_tree(sections) == before_ids:
        _err("NF-OL-001", "no-op：移动前后章节顺序与层级完全相同（from=" + from_id + " parent="
             + str(parent_id) + " index=" + str(index) + "）；无需 apply", path="$.to")

    infos: list[dict] = []
    by_new_id: dict[str, dict] = {}

    def walk(nodes: list, prefix: str | None, depth: int) -> None:
        if depth > MAX_DEPTH:
            _err("NF-OL-001", "章节树深度超过 " + str(MAX_DEPTH))
        for i, node in enumerate(nodes):
            number = str(i + 1) if prefix is None else prefix + "." + str(i + 1)
            old_id = node["id"]
            old_number = old_id[4:]
            hd = node["blocks"][0]
            old_text = hd["text"]
            node["number"] = number
            node["id"] = "sec-" + number
            new_text = number + " " + node["title"]
            hd["text"] = new_text
            infos.append({"id_before": old_id, "id_after": node["id"], "number_before": old_number,
                          "number_after": number, "title": node["title"], "block_id": hd["id"],
                          "text_before": old_text, "text_after": new_text})
            by_new_id[node["id"]] = node
            walk(node["children"], number, depth + 1)

    walk(sections, None, 1)

    old_to_new = {it["id_before"]: it["id_after"] for it in infos}
    numbering_changes = [{"id_before": it["id_before"], "id_after": it["id_after"], "title": it["title"],
                          "number_before": it["number_before"], "number_after": it["number_after"]}
                         for it in infos if it["number_before"] != it["number_after"]]
    id_changes = [{"id_before": it["id_before"], "id_after": it["id_after"]}
                  for it in infos if it["id_before"] != it["id_after"]]
    heading_changes = [{"block_id": it["block_id"], "section_before": it["id_before"],
                        "section_after": it["id_after"], "text_before": it["text_before"],
                        "text_after": it["text_after"]}
                       for it in infos if it["text_before"] != it["text_after"]]

    xref_changes: list[dict] = []
    for xr in xrefs:
        to_before = xr["to"]
        label_before = xr["label"]
        if to_before not in old_to_new:
            _tamper("xref.to 引用了不存在的章节：" + str(to_before))
        to_after = old_to_new[to_before]
        target = by_new_id[to_after]
        label_after = target["number"] + " " + target["title"]
        if to_after != to_before or label_after != label_before:
            xref_changes.append({"id": xr["id"], "from": xr["from"], "to_before": to_before, "to_after": to_after,
                                 "label_before": label_before, "label_after": label_after})
        xr["to"] = to_after
        xr["label"] = label_after

    before_tree = _tree_view(doc["sections"])
    after_tree = _tree_view(sections)
    content_before = _content_hash(doc["sections"])
    content_after = _content_hash(sections)
    counts_before = _block_counts(doc["sections"])
    counts_after = _block_counts(sections)
    if content_before != content_after or counts_before != counts_after:
        _err("NF-OL-001", "内部校验失败：move 造成正文内容块丢失（content_hash/counts 不一致）")

    # 校验 after 编号派生与 xref 可解析（自洽复查，fail-closed）
    def check_tree(nodes: list, prefix: str | None, ids: set) -> None:
        for i, node in enumerate(nodes):
            number = str(i + 1) if prefix is None else prefix + "." + str(i + 1)
            if node["number"] != number or node["id"] != "sec-" + number:
                _err("NF-OL-001", "内部校验失败：编号/ID 重算不一致")
            if node["blocks"][0]["text"] != number + " " + node["title"]:
                _err("NF-OL-001", "内部校验失败：正文 heading 未同步")
            ids.add(node["id"])
            check_tree(node["children"], number, ids)

    after_ids: set[str] = set()
    check_tree(sections, None, after_ids)
    for xr in xrefs:
        if xr["to"] not in after_ids:
            _err("NF-OL-001", "内部校验失败：move 后 xref 无法解析：" + xr["id"])

    summary = {
        "sections": len(infos),
        "numbering_changes": len(numbering_changes),
        "id_changes": len(id_changes),
        "xref_changes": len(xref_changes),
        "body_heading_changes": len(heading_changes),
        "content_blocks": len(_content_blocks(sections)),
        "content_preserved": True,
        "xrefs": len(xrefs),
        "xrefs_resolved": len(xrefs),
    }
    return {
        "sections": sections, "xrefs": xrefs, "before_tree": before_tree, "after_tree": after_tree,
        "numbering_changes": numbering_changes, "id_changes": id_changes, "xref_changes": xref_changes,
        "body_heading_changes": heading_changes, "content_hash_before": content_before,
        "content_hash_after": content_after, "block_counts_before": counts_before,
        "block_counts_after": counts_after, "summary": summary,
        "from_after": old_to_new[from_id],
        "parent_before": parent_id,
        "parent_after": old_to_new[parent_id] if parent_id is not None else None,
    }


def _preview_from_doc(doc: dict, raw: bytes, from_id: Any, parent: Any, index: Any) -> tuple[dict, dict]:
    mr = _move_sections(doc, from_id, parent, index)
    plan = {
        "schema": PREVIEW_SCHEMA,
        "id": "",
        "doc_id": doc["id"],
        "base_revision": doc["revision"],
        "base_doc_digest": doc["doc_digest"],
        "base_doc_sha256": sha256_hex(raw),
        "from": from_id,
        "from_after": mr["from_after"],
        "to": {"parent": mr["parent_before"], "parent_after": mr["parent_after"], "index": index},
        "before_tree": mr["before_tree"],
        "after_tree": mr["after_tree"],
        "numbering_changes": mr["numbering_changes"],
        "id_changes": mr["id_changes"],
        "xref_changes": mr["xref_changes"],
        "body_heading_changes": mr["body_heading_changes"],
        "content_hash_before": mr["content_hash_before"],
        "content_hash_after": mr["content_hash_after"],
        "block_counts_before": mr["block_counts_before"],
        "block_counts_after": mr["block_counts_after"],
        "summary": mr["summary"],
        "preview_digest": "",
    }
    plan["id"] = "omp_" + digest({k: v for k, v in plan.items() if k not in ("id", "preview_digest")})[:16]
    plan["preview_digest"] = digest({k: v for k, v in plan.items() if k != "preview_digest"})
    return plan, mr


def _history_entry(base_doc: dict, plan: dict, receipt_id: str, by: str, at: str, reason: str) -> dict:
    return {"revision": base_doc["revision"] + 1, "action": "move", "plan_id": plan["id"],
            "receipt_id": receipt_id, "from": plan["from"], "from_after": plan["from_after"],
            "parent_before": plan["to"]["parent"], "parent_after": plan["to"]["parent_after"],
            "index": plan["to"]["index"], "by": by, "at": at, "reason": reason,
            "previous_digest": base_doc["doc_digest"]}


def receipt_id_for(plan_id: str, plan_digest: str, by: str, at: str, reason: str) -> str:
    return "omr_" + digest({"plan_id": plan_id, "plan_digest": plan_digest, "by": by, "at": at,
                            "reason": reason})[:16]


def undo_id_for(receipt_id: str, receipt_digest: str, by: str, at: str, reason: str) -> str:
    return "omu_" + digest({"receipt_id": receipt_id, "receipt_digest": receipt_digest, "by": by, "at": at,
                            "reason": reason})[:16]


def _build_after_doc(base_doc: dict, plan: dict, mr: dict, receipt_id: str, by: str, at: str,
                     reason: str) -> tuple[dict, bytes]:
    after = copy.deepcopy(base_doc)
    after["sections"] = mr["sections"]
    after["xrefs"] = mr["xrefs"]
    after["revision"] = base_doc["revision"] + 1
    after["history"] = copy.deepcopy(base_doc["history"]) + [_history_entry(base_doc, plan, receipt_id, by, at, reason)]
    after.pop("doc_digest", None)
    after["doc_digest"] = digest(after)
    new_raw = canonical_bytes(after) + b"\n"
    return after, new_raw


# --------------------------------------------------------------------------- plan / receipt / undo closed-shape checks (tamper => NF-OL-004)
def _need_obj(obj: Any, keys: set, where: str) -> None:
    _need(isinstance(obj, dict), where + " 必须是对象")
    _need(set(obj) == keys, where + " 字段集合不符（closed）：实际 " + str(sorted(str(k) for k in obj))
         + " 期望 " + str(sorted(keys)))


def _need_sec(v: Any, where: str) -> None:
    _need(isinstance(v, str) and SEC_ID_RE.fullmatch(v), where + " 必须是 sec-<编号>，实际 " + repr(v))


def _need_tree(nodes: Any, where: str) -> None:
    def rec(items: Any, w: str, depth: int) -> None:
        _need(isinstance(items, list), w + " 必须是数组")
        _need(depth <= MAX_DEPTH + 1, w + " 层级过深")
        _need(len(items) <= MAX_SECTIONS, w + " 节点过多")
        for i, n in enumerate(items):
            nw = w + "[" + str(i) + "]"
            _need_obj(n, TREE_KEYS, nw)
            _need(isinstance(n["id"], str) and SEC_ID_RE.fullmatch(n["id"]), nw + ".id 非法")
            _need(isinstance(n["number"], str) and NUMBER_RE.fullmatch(n["number"]), nw + ".number 非法")
            _need(_valid_title(n["title"]), nw + ".title 非法")
            rec(n["children"], nw + ".children", depth + 1)
    rec(nodes, where, 1)


def _check_preview_shape(plan: Any) -> None:
    _need_obj(plan, PREVIEW_KEYS, "计划 preview")
    _need(plan["schema"] == PREVIEW_SCHEMA, "计划 schema 必须为 " + PREVIEW_SCHEMA)
    _need(isinstance(plan["id"], str) and PLAN_ID_RE.fullmatch(plan["id"]), "计划 id 非法")
    _need(isinstance(plan["doc_id"], str) and DOC_ID_RE.fullmatch(plan["doc_id"]), "计划 doc_id 非法")
    _need(_is_int(plan["base_revision"]) and plan["base_revision"] >= 1, "计划 base_revision 非法")
    for k in ("base_doc_digest", "base_doc_sha256", "content_hash_before", "content_hash_after", "preview_digest"):
        _need(_hex64(plan[k]), "计划 " + k + " 必须是 64 位小写 hex")
    _need_sec(plan["from"], "计划 from")
    _need_sec(plan["from_after"], "计划 from_after")
    _need_obj(plan["to"], TO_KEYS, "计划 to")
    _need(plan["to"]["parent"] is None or (isinstance(plan["to"]["parent"], str) and SEC_ID_RE.fullmatch(plan["to"]["parent"])),
          "计划 to.parent 必须是 null 或 sec-<编号>")
    _need(plan["to"]["parent_after"] is None or (isinstance(plan["to"]["parent_after"], str) and SEC_ID_RE.fullmatch(plan["to"]["parent_after"])),
          "计划 to.parent_after 必须是 null 或 sec-<编号>")
    _need(_is_int(plan["to"]["index"]) and plan["to"]["index"] >= 0, "计划 to.index 必须是非负整数")
    _need_tree(plan["before_tree"], "计划 before_tree")
    _need_tree(plan["after_tree"], "计划 after_tree")
    _need(isinstance(plan["numbering_changes"], list) and len(plan["numbering_changes"]) <= MAX_SECTIONS, "numbering_changes 非法")
    for i, row in enumerate(plan["numbering_changes"]):
        w = "numbering_changes[" + str(i) + "]"
        _need_obj(row, NUMBERING_CHANGE_KEYS, w)
        _need_sec(row["id_before"], w + ".id_before")
        _need_sec(row["id_after"], w + ".id_after")
        _need(_valid_title(row["title"]), w + ".title 非法")
        _need(isinstance(row["number_before"], str) and NUMBER_RE.fullmatch(row["number_before"]), w + ".number_before 非法")
        _need(isinstance(row["number_after"], str) and NUMBER_RE.fullmatch(row["number_after"]), w + ".number_after 非法")
    _need(isinstance(plan["id_changes"], list) and len(plan["id_changes"]) <= MAX_SECTIONS, "id_changes 非法")
    for i, row in enumerate(plan["id_changes"]):
        w = "id_changes[" + str(i) + "]"
        _need_obj(row, ID_CHANGE_KEYS, w)
        _need_sec(row["id_before"], w + ".id_before")
        _need_sec(row["id_after"], w + ".id_after")
    _need(isinstance(plan["xref_changes"], list) and len(plan["xref_changes"]) <= MAX_BLOCKS, "xref_changes 非法")
    for i, row in enumerate(plan["xref_changes"]):
        w = "xref_changes[" + str(i) + "]"
        _need_obj(row, XREF_CHANGE_KEYS, w)
        _need(isinstance(row["id"], str) and BLOCK_ID_RE.fullmatch(row["id"]), w + ".id 非法")
        _need(isinstance(row["from"], str) and BLOCK_ID_RE.fullmatch(row["from"]), w + ".from 非法")
        _need_sec(row["to_before"], w + ".to_before")
        _need_sec(row["to_after"], w + ".to_after")
        _need(_valid_label(row["label_before"]), w + ".label_before 非法")
        _need(_valid_label(row["label_after"]), w + ".label_after 非法")
    _need(isinstance(plan["body_heading_changes"], list) and len(plan["body_heading_changes"]) <= MAX_SECTIONS,
          "body_heading_changes 非法")
    for i, row in enumerate(plan["body_heading_changes"]):
        w = "body_heading_changes[" + str(i) + "]"
        _need_obj(row, HEADING_CHANGE_KEYS, w)
        _need(isinstance(row["block_id"], str) and BLOCK_ID_RE.fullmatch(row["block_id"]), w + ".block_id 非法")
        _need_sec(row["section_before"], w + ".section_before")
        _need_sec(row["section_after"], w + ".section_after")
        _need(_valid_label(row["text_before"]), w + ".text_before 非法")
        _need(_valid_label(row["text_after"]), w + ".text_after 非法")
    for k in ("block_counts_before", "block_counts_after"):
        _need_obj(plan[k], COUNT_KEYS, "计划 " + k)
        for bt in BLOCK_TYPES:
            _need(_is_int(plan[k][bt]) and plan[k][bt] >= 0, "计划 " + k + "." + bt + " 必须是非负整数")
    _need_obj(plan["summary"], SUMMARY_KEYS, "计划 summary")
    for k in ("sections", "numbering_changes", "id_changes", "xref_changes", "body_heading_changes",
              "content_blocks", "xrefs", "xrefs_resolved"):
        _need(_is_int(plan["summary"][k]) and plan["summary"][k] >= 0, "计划 summary." + k + " 必须是非负整数")
    _need(plan["summary"]["content_preserved"] is True, "计划 summary.content_preserved 必须为 true")


def _validate_plan(plan: Any) -> None:
    _check_preview_shape(plan)
    derived = "omp_" + digest({k: v for k, v in plan.items() if k not in ("id", "preview_digest")})[:16]
    _need(plan["id"] == derived, "计划 id 派生不符（tamper）")
    want = digest({k: v for k, v in plan.items() if k != "preview_digest"})
    _need(plan["preview_digest"] == want, "preview_digest 复算不符（tamper）")


def _check_receipt_shape(rec: Any) -> None:
    _need_obj(rec, RECEIPT_KEYS, "回执")
    _need(rec["schema"] == RECEIPT_SCHEMA, "回执 schema 必须为 " + RECEIPT_SCHEMA)
    _need(isinstance(rec["id"], str) and RECEIPT_ID_RE.fullmatch(rec["id"]), "回执 id 非法")
    _need(isinstance(rec["plan_id"], str) and PLAN_ID_RE.fullmatch(rec["plan_id"]), "回执 plan_id 非法")
    _need(_hex64(rec["plan_digest"]), "回执 plan_digest 必须是 64 位小写 hex")
    _need(isinstance(rec["doc_id"], str) and DOC_ID_RE.fullmatch(rec["doc_id"]), "回执 doc_id 非法")
    _check_preview_shape(rec["preview"])
    _need(rec["plan_id"] == rec["preview"]["id"] and rec["plan_digest"] == rec["preview"]["preview_digest"],
          "回执 plan_id/plan_digest 与内嵌 preview 不一致")
    _need_obj(rec["pre_state"], PRE_STATE_KEYS, "回执 pre_state")
    _need(isinstance(rec["pre_state"]["path"], str) and rec["pre_state"]["path"] == _doc_rel(rec["doc_id"]), "回执 pre_state.path 非法")
    _need(_hex64(rec["pre_state"]["sha256"]), "回执 pre_state.sha256 非法")
    _need(_is_int(rec["pre_state"]["bytes"]) and rec["pre_state"]["bytes"] >= 1, "回执 pre_state.bytes 非法")
    _need(isinstance(rec["pre_state"]["content_b64"], str), "回执 pre_state.content_b64 必须是字符串")
    _need_obj(rec["post_state"], POST_STATE_KEYS, "回执 post_state")
    _need(isinstance(rec["post_state"]["path"], str) and rec["post_state"]["path"] == _doc_rel(rec["doc_id"]), "回执 post_state.path 非法")
    _need(_hex64(rec["post_state"]["sha256"]), "回执 post_state.sha256 非法")
    _need(_is_int(rec["post_state"]["bytes"]) and rec["post_state"]["bytes"] >= 1, "回执 post_state.bytes 非法")
    _need(_hex64(rec["post_state"]["doc_digest"]), "回执 post_state.doc_digest 非法")
    _need(_is_int(rec["post_state"]["revision"]) and rec["post_state"]["revision"] == rec["preview"]["base_revision"] + 1,
          "回执 post_state.revision 必须等于 base_revision+1")
    _need(rec["old_version_path"] == VERSIONS_DIR + "/" + rec["doc_id"] + "/v" + str(rec["preview"]["base_revision"]) + ".json",
          "回执 old_version_path 非法")
    _need(isinstance(rec["changes"], list) and len(rec["changes"]) == 1, "回执 changes 必须恰有 1 项（大纲文档）")
    _need_obj(rec["changes"][0], CHANGE_KEYS, "回执 changes[0]")
    _need(rec["changes"][0]["path"] == _doc_rel(rec["doc_id"]), "回执 changes[0].path 非法")
    _need(_hex64(rec["changes"][0]["before_sha256"]) and _hex64(rec["changes"][0]["after_sha256"]), "回执 changes[0] 摘要非法")
    _need(_valid_label(rec["by"]), "回执 by 非法")
    _need(_valid_at(rec["at"]), "回执 at 非法")
    _need(_valid_reason(rec["reason"]), "回执 reason 非法")
    derived = receipt_id_for(rec["plan_id"], rec["plan_digest"], rec["by"], rec["at"], rec["reason"])
    _need(rec["id"] == derived, "回执 id 派生不符（tamper）")
    want = digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    _need(rec["receipt_digest"] == want, "receipt_digest 复算不符（tamper）")


def _check_undo_shape(undo: Any) -> None:
    _need_obj(undo, UNDO_KEYS, "撤销")
    _need(undo["schema"] == UNDO_SCHEMA, "撤销 schema 必须为 " + UNDO_SCHEMA)
    _need(isinstance(undo["id"], str) and UNDO_ID_RE.fullmatch(undo["id"]), "撤销 id 非法")
    _need(isinstance(undo["receipt_id"], str) and RECEIPT_ID_RE.fullmatch(undo["receipt_id"]), "撤销 receipt_id 非法")
    _need(_hex64(undo["receipt_digest"]), "撤销 receipt_digest 非法")
    _need(isinstance(undo["plan_id"], str) and PLAN_ID_RE.fullmatch(undo["plan_id"]), "撤销 plan_id 非法")
    _need(_hex64(undo["plan_digest"]), "撤销 plan_digest 非法")
    _need(isinstance(undo["doc_id"], str) and DOC_ID_RE.fullmatch(undo["doc_id"]), "撤销 doc_id 非法")
    _need(_is_int(undo["restored_revision"]) and undo["restored_revision"] >= 1, "撤销 restored_revision 非法")
    _need(_hex64(undo["restored_doc_digest"]), "撤销 restored_doc_digest 非法")
    _need(_hex64(undo["restored_sha256"]), "撤销 restored_sha256 非法")
    _need(_is_int(undo["restored_bytes"]) and undo["restored_bytes"] >= 1, "撤销 restored_bytes 非法")
    _need(_valid_label(undo["by"]), "撤销 by 非法")
    _need(_valid_at(undo["at"]), "撤销 at 非法")
    _need(_valid_reason(undo["reason"]), "撤销 reason 非法")
    derived = undo_id_for(undo["receipt_id"], undo["receipt_digest"], undo["by"], undo["at"], undo["reason"])
    _need(undo["id"] == derived, "撤销 id 派生不符（tamper）")
    want = digest({k: v for k, v in undo.items() if k != "undo_digest"})
    _need(undo["undo_digest"] == want, "undo_digest 复算不符（tamper）")


def _check_undo_binding(undo: dict, rec: dict) -> None:
    _need(undo["receipt_id"] == rec["id"] and undo["receipt_digest"] == rec["receipt_digest"], "撤销与回执摘要不绑定")
    _need(undo["plan_id"] == rec["plan_id"] and undo["plan_digest"] == rec["plan_digest"], "撤销与回执计划不绑定")
    _need(undo["doc_id"] == rec["doc_id"], "撤销与回执文档不绑定")
    _need(undo["restored_revision"] == rec["preview"]["base_revision"], "撤销 restored_revision 与回执不符")
    _need(undo["restored_doc_digest"] == rec["preview"]["base_doc_digest"], "撤销 restored_doc_digest 与回执不符")
    _need(undo["restored_sha256"] == rec["pre_state"]["sha256"], "撤销 restored_sha256 与回执 pre_state 不符")
    _need(undo["restored_bytes"] == rec["pre_state"]["bytes"], "撤销 restored_bytes 与回执 pre_state 不符")


def _receipt_evidence(rec: dict, plan: dict) -> None:
    """复查回执证据：pre_state 原文 -> 重算 plan -> 重建 after 文档字节 == post_state。tamper => 004。"""
    _need(rec["preview"] == plan, "回执内嵌 preview 与计划存档不一致")
    ps = rec["pre_state"]
    try:
        raw = base64.b64decode(ps["content_b64"], validate=True)
    except Exception:  # noqa: BLE001
        _tamper("pre_state.content_b64 不是合法 base64")
        raise AssertionError("unreachable")
    _need(len(raw) == ps["bytes"] and sha256_hex(raw) == ps["sha256"], "pre_state 字节数与 sha256 复算不符")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        _tamper("pre_state 不是合法 UTF-8 JSON")
        raise AssertionError("unreachable")
    try:
        _validate_doc_shape(doc, ps["path"])
    except AppError as exc:
        _tamper("pre_state 文档结构非法：" + str(exc.message or exc))
    _need(doc.get("id") == rec["doc_id"], "pre_state 文档 id 与回执 doc_id 不符")
    _need(doc.get("revision") == plan["base_revision"], "pre_state 文档 revision 与计划 base_revision 不符")
    _need(doc.get("doc_digest") == plan["base_doc_digest"], "pre_state 文档 doc_digest 与计划 base_doc_digest 不符")
    _need(_doc_digest(doc) == doc["doc_digest"], "pre_state 文档 doc_digest 复算不符")
    _need(sha256_hex(raw) == plan["base_doc_sha256"], "pre_state 文档字节 sha256 与计划 base_doc_sha256 不符")
    try:
        rp, mr = _preview_from_doc(doc, raw, plan["from"], plan["to"]["parent"], plan["to"]["index"])
    except AppError as exc:
        _tamper("按 pre_state 重算 move 失败：" + str(exc.message or exc))
        raise AssertionError("unreachable")
    _need(rp["preview_digest"] == plan["preview_digest"], "按 pre_state 重算的 preview_digest 与计划不符")
    after_doc, new_raw = _build_after_doc(doc, plan, mr, rec["id"], rec["by"], rec["at"], rec["reason"])
    post = rec["post_state"]
    _need(post["sha256"] == sha256_hex(new_raw) and post["bytes"] == len(new_raw), "post_state 与重建 after 文档字节不符")
    _need(post["doc_digest"] == after_doc["doc_digest"] and post["revision"] == after_doc["revision"],
          "post_state 与重建 after 文档 digest/revision 不符")
    ch = rec["changes"][0]
    _need(ch["before_sha256"] == sha256_hex(raw) and ch["after_sha256"] == sha256_hex(new_raw), "回执 changes 摘要与重建不符")


# --------------------------------------------------------------------------- preview / apply
def _load_doc_for_move(root: Path, doc_id: Any, from_id: Any) -> tuple[dict, bytes, str]:
    did = _resolve_doc_id(root, doc_id, from_id=from_id)
    return _load_doc(root, did)


def preview(root: Any, from_id: Any, parent: Any = None, index: Any = 0, doc_id: Any = None) -> dict:
    """只读零写：计算确定性 move preview（nf-outline-move-preview/1）。非法 move => NF-OL-001 零写。"""
    rootp = Path(root)
    doc, raw, _rel = _load_doc_for_move(rootp, doc_id, from_id)
    plan, _mr = _preview_from_doc(doc, raw, from_id, parent, index)
    return plan


def _receipts_for_plan(root: Path, plan_id: str) -> list[tuple[dict, Path]]:
    out: list[tuple[dict, Path]] = []
    for p in _json_files(root, RECEIPTS_DIR):
        obj = _load_stored_json(p, "回执")
        if isinstance(obj, dict) and obj.get("plan_id") == plan_id:
            out.append((obj, p))
    return out


def _json_files(root: Path, rel: str) -> list[Path]:
    base = Path(root) / rel
    return sorted(base.glob("*.json")) if base.is_dir() else []


def _load_plan_archive(root: Path, plan_id: str, *, missing_code: str = "NF-OL-002") -> tuple[dict, Path]:
    _need(isinstance(plan_id, str) and PLAN_ID_RE.fullmatch(plan_id), "计划 id 非法：" + repr(plan_id))
    path = Path(root) / PLANS_DIR / (plan_id + ".json")
    if not path.is_file():
        _err(missing_code, "计划存档不存在：" + plan_id + "（" + PLANS_DIR + "/" + plan_id + ".json）")
    plan = _load_stored_json(path, "计划")
    _validate_plan(plan)
    _need(plan["id"] == plan_id, "计划存档文件名与 id 不符")
    return plan, path


def apply(root: Any, plan: Any = None, *, from_id: Any = None, parent: Any = None, index: Any = None,
          doc_id: Any = None, confirm: bool = False, by: Any = None, at: Any = None, reason: Any = None,
          expect_plan_digest: Any = None) -> dict:
    """确认应用一次 move：须 --confirm + 具名 --by + 非空 --reason + 计划仍对应当前文档字节。"""
    if not confirm:
        _err("NF-OL-003", "apply 必须显式带 --confirm（确认已审核 preview 并允许改写大纲文档/写回执）；本次零写")
    if by is None or by == "":
        _err("NF-OL-003", "apply 必须显式给出具名 --by（谁批准本次大纲移动）；本次零写")
    if not _valid_label(by):
        _err("NF-OL-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    if reason is None or reason == "":
        _err("NF-OL-003", "apply 必须显式给出非空 --reason（本次大纲移动的理由）；本次零写")
    if not _valid_reason(reason):
        _err("NF-OL-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    at_s = _at_arg(at)
    if expect_plan_digest is not None and not _hex64(expect_plan_digest):
        _err("NF-OL-001", "--expect-plan-digest 必须是 64 位小写 hex")
    rootp = Path(root)
    doc_id_used: str
    if plan is not None:
        if from_id is not None or parent is not None or index is not None or doc_id is not None:
            _err("NF-OL-001", "不能同时给 --plan 与 --id/--parent/--index/--doc")
        _validate_plan(plan)
        if expect_plan_digest is not None and plan["preview_digest"] != expect_plan_digest:
            _err("NF-OL-005", "计划摘要与 --expect-plan-digest 不符（stale）：实际 " + plan["preview_digest"] + "；本次零写")
        plan_obj = plan
        prior = _receipts_for_plan(rootp, plan_obj["id"])
        if prior:
            _err("NF-OL-003", "该计划已应用过（回执 " + prior[0][1].stem + "）；拒绝重复 apply，请重新 preview 生成新计划或先 undo；本次零写")
        doc_id_used = plan_obj["doc_id"]
        doc, raw, rel = _load_doc(rootp, doc_id_used)
        if sha256_hex(raw) != plan_obj["base_doc_sha256"]:
            _err("NF-OL-005", "计划已过期（stale）：当前大纲文档字节与计划 base_doc_sha256 不符（preview 后文档已变化）；请重新 preview；本次零写")
        rederived, _mr = _preview_from_doc(doc, raw, plan_obj["from"], plan_obj["to"]["parent"], plan_obj["to"]["index"])
        if rederived["preview_digest"] != plan_obj["preview_digest"] or rederived["id"] != plan_obj["id"]:
            _tamper("计划内容与当前文档重算结果不一致（伪造/篡改计划）")
    else:
        if from_id is None or index is None:
            _err("NF-OL-001", "apply 需要 --plan <JSON|FILE|-> 或给 --id/--index（可选 --parent/--doc）")
        doc, raw, rel = _load_doc_for_move(rootp, doc_id, from_id)
        doc_id_used = doc["id"]
        plan_obj, _mr = _preview_from_doc(doc, raw, from_id, parent, index)
        if expect_plan_digest is not None and plan_obj["preview_digest"] != expect_plan_digest:
            _err("NF-OL-005", "按当前文档重算的计划摘要与 --expect-plan-digest 不符（stale）；本次零写")
        prior = _receipts_for_plan(rootp, plan_obj["id"])
        if prior:
            _err("NF-OL-003", "该计划已应用过（回执 " + prior[0][1].stem + "）；拒绝重复 apply，请重新 preview 生成新计划或先 undo；本次零写")

    mr = _move_sections(doc, plan_obj["from"], plan_obj["to"]["parent"], plan_obj["to"]["index"])
    receipt_id = receipt_id_for(plan_obj["id"], plan_obj["preview_digest"], by, at_s, reason)
    after_doc, new_raw = _build_after_doc(doc, plan_obj, mr, receipt_id, by, at_s, reason)
    _validate_doc_shape(after_doc, rel)
    _check_doc_digest(after_doc)
    base_rev = doc["revision"]
    old_version_rel = VERSIONS_DIR + "/" + doc_id_used + "/v" + str(base_rev) + ".json"
    new_sha = sha256_hex(new_raw)
    old_sha = sha256_hex(raw)
    rec = {
        "schema": RECEIPT_SCHEMA,
        "id": receipt_id,
        "plan_id": plan_obj["id"],
        "plan_digest": plan_obj["preview_digest"],
        "doc_id": doc_id_used,
        "preview": plan_obj,
        "pre_state": {"path": rel, "sha256": old_sha, "bytes": len(raw),
                      "content_b64": base64.b64encode(raw).decode("ascii")},
        "post_state": {"path": rel, "sha256": new_sha, "bytes": len(new_raw),
                       "doc_digest": after_doc["doc_digest"], "revision": after_doc["revision"]},
        "old_version_path": old_version_rel,
        "changes": [{"path": rel, "before_sha256": old_sha, "after_sha256": new_sha}],
        "by": by,
        "at": at_s,
        "reason": reason,
        "receipt_digest": "",
    }
    rec["receipt_digest"] = digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    _check_receipt_shape(rec)
    _receipt_evidence(rec, plan_obj)  # 写前自检
    plan_path = rootp / PLANS_DIR / (plan_obj["id"] + ".json")
    receipt_path = rootp / RECEIPTS_DIR / (receipt_id + ".json")
    ver_path = rootp / old_version_rel
    _write_new(plan_path, _archive_bytes(plan_obj))
    _write_new(ver_path, raw)
    _atomic_write(rootp / rel, new_raw)
    _write_new(receipt_path, _archive_bytes(rec))
    result = {
        "schema": APPLY_SCHEMA,
        "applied": True,
        "plan_id": plan_obj["id"],
        "plan_digest": plan_obj["preview_digest"],
        "receipt_id": receipt_id,
        "receipt_digest": rec["receipt_digest"],
        "plan_path": PLANS_DIR + "/" + plan_obj["id"] + ".json",
        "receipt_path": RECEIPTS_DIR + "/" + receipt_id + ".json",
        "doc_id": doc_id_used,
        "revision": after_doc["revision"],
        "doc_path": rel,
        "old_version_path": old_version_rel,
        "changes": [{"path": rel, "before_sha256": old_sha, "after_sha256": new_sha}],
        "summary": plan_obj["summary"],
        "post_doc_digest": after_doc["doc_digest"],
        "post_doc_sha256": new_sha,
        "apply_digest": "",
    }
    result["apply_digest"] = digest({k: v for k, v in result.items() if k != "apply_digest"})
    return result


# --------------------------------------------------------------------------- undo
def _load_undo_for_receipt(root: Path, receipt_id: str) -> tuple[dict | None, Path | None]:
    path = Path(root) / UNDOS_DIR / (receipt_id + ".json")
    if not path.is_file():
        return None, None
    undo = _load_stored_json(path, "撤销")
    _check_undo_shape(undo)
    _need(undo["receipt_id"] == receipt_id, "撤销存档文件名必须为 receipt_id")
    return undo, path


def _load_receipt_archive(root: Path, receipt_id: str) -> tuple[dict, Path, dict]:
    if not isinstance(receipt_id, str) or not RECEIPT_ID_RE.fullmatch(receipt_id):
        _err("NF-OL-001", "非法回执 id（需要 omr_...）：" + repr(receipt_id))
    path = Path(root) / RECEIPTS_DIR / (receipt_id + ".json")
    if not path.is_file():
        _err("NF-OL-002", "回执存档不存在：" + receipt_id)
    rec = _load_stored_json(path, "回执")
    _check_receipt_shape(rec)
    _need(rec["id"] == receipt_id, "回执存档文件名与 id 不符")
    plan, _pp = _load_plan_archive(Path(root), rec["plan_id"], missing_code="NF-OL-004")
    _receipt_evidence(rec, plan)
    return rec, path, plan


def _find_undo_by_id(root: Path, undo_id: str) -> tuple[dict, Path]:
    for p in _json_files(root, UNDOS_DIR):
        u = _load_stored_json(p, "撤销")
        _check_undo_shape(u)
        _need(p.stem == u["receipt_id"], "撤销存档文件名必须为 receipt_id")
        if u["id"] == undo_id:
            return u, p
    _err("NF-OL-002", "撤销记录不存在：" + undo_id)
    raise AssertionError("unreachable")


def undo(root: Any, target: Any, *, confirm: bool = False, by: Any = None, at: Any = None, reason: Any = None,
         expect_receipt_digest: Any = None) -> dict:
    """撤销一次 apply：当前文档字节必须仍等于 receipt.post_state；按 pre_state 精确恢复原始字节。"""
    if not confirm:
        _err("NF-OL-003", "undo 必须显式带 --confirm（确认恢复 receipt.pre_state 记录的原始字节）；本次零写")
    if expect_receipt_digest is not None and not _hex64(expect_receipt_digest):
        _err("NF-OL-001", "--expect-receipt-digest 必须是 64 位小写 hex")
    rootp = Path(root)
    kind, tid = _kind_of(target)
    if kind == "receipt":
        rec, _rp, plan_obj = _load_receipt_archive(rootp, tid)
    elif kind == "plan":
        plan_obj, _pp = _load_plan_archive(rootp, tid, missing_code="NF-OL-002")
        recs = _receipts_for_plan(rootp, tid)
        if not recs:
            _err("NF-OL-002", "该计划没有可撤销的回执（尚未 apply）：" + tid)
        if len(recs) > 1:
            _tamper("同一计划存在多个回执")
        rec, _rp, plan_obj = _load_receipt_archive(rootp, recs[0][1].stem)
    else:
        _err("NF-OL-001", "undo 目标必须是回执 omr_... 或计划 omp_...，实际 " + repr(target))
        raise AssertionError("unreachable")
    if expect_receipt_digest is not None and rec["receipt_digest"] != expect_receipt_digest:
        _err("NF-OL-005", "回执摘要与 --expect-receipt-digest 不符（stale）：实际 " + rec["receipt_digest"] + "；本次零写")
    by_s = "user" if by is None or by == "" else by
    if not _valid_label(by_s):
        _err("NF-OL-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    reason_s = reason if reason not in (None, "") else ("undo " + rec["id"])
    if not _valid_reason(reason_s):
        _err("NF-OL-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    at_s = _at_arg(at)
    undo_rec, undo_path = _load_undo_for_receipt(rootp, rec["id"])
    if undo_rec is not None:
        _err("NF-OL-003", "该回执已撤销过（撤销记录 " + undo_rec["id"] + "）；拒绝重复 undo；本次零写")
    doc_path = _doc_path(rootp, rec["doc_id"])
    if not doc_path.is_file():
        _err("NF-OL-005", "当前大纲文档不存在（回执 doc_id=" + rec["doc_id"] + "）→ stale，拒绝 undo；本次零写")
    doc, raw, rel = _load_doc(rootp, rec["doc_id"])
    if sha256_hex(raw) != rec["post_state"]["sha256"]:
        _err("NF-OL-005", "当前大纲文档已不等于该回执的 post_state（apply 后又被修改或叠加其他 move）→ stale，拒绝 undo；本次零写")
    ps = rec["pre_state"]
    try:
        pre = base64.b64decode(ps["content_b64"], validate=True)
    except Exception:  # noqa: BLE001
        _tamper("pre_state.content_b64 不是合法 base64")
        raise AssertionError("unreachable")
    _need(len(pre) == ps["bytes"] and sha256_hex(pre) == ps["sha256"], "pre_state 字节数与 sha256 复算不符")
    undo_obj = {
        "schema": UNDO_SCHEMA,
        "id": "",
        "receipt_id": rec["id"],
        "receipt_digest": rec["receipt_digest"],
        "plan_id": rec["plan_id"],
        "plan_digest": rec["plan_digest"],
        "doc_id": rec["doc_id"],
        "restored_revision": rec["preview"]["base_revision"],
        "restored_doc_digest": rec["preview"]["base_doc_digest"],
        "restored_sha256": ps["sha256"],
        "restored_bytes": ps["bytes"],
        "by": by_s,
        "at": at_s,
        "reason": reason_s,
        "undo_digest": "",
    }
    undo_obj["id"] = undo_id_for(undo_obj["receipt_id"], undo_obj["receipt_digest"], by_s, at_s, reason_s)
    undo_obj["undo_digest"] = digest({k: v for k, v in undo_obj.items() if k != "undo_digest"})
    _check_undo_shape(undo_obj)
    _check_undo_binding(undo_obj, rec)
    _atomic_write(rootp / rel, pre)
    upath = rootp / UNDOS_DIR / (rec["id"] + ".json")
    _write_new(upath, _archive_bytes(undo_obj))
    result = {
        "schema": UNDO_RESULT_SCHEMA,
        "undone": True,
        "receipt_id": rec["id"],
        "receipt_digest": rec["receipt_digest"],
        "undo_id": undo_obj["id"],
        "undo_digest": undo_obj["undo_digest"],
        "undo_path": UNDOS_DIR + "/" + rec["id"] + ".json",
        "doc_id": rec["doc_id"],
        "restored_revision": undo_obj["restored_revision"],
        "restored_doc_digest": undo_obj["restored_doc_digest"],
        "restored_sha256": undo_obj["restored_sha256"],
        "restored_bytes": undo_obj["restored_bytes"],
        "files": [{"path": rel, "sha256": undo_obj["restored_sha256"], "bytes": undo_obj["restored_bytes"]}],
        "undo_result_digest": "",
    }
    result["undo_result_digest"] = digest({k: v for k, v in result.items() if k != "undo_result_digest"})
    return result


# --------------------------------------------------------------------------- show / list / verify
def _kind_of(target: Any) -> tuple[str, str]:
    if not isinstance(target, str) or not target.strip():
        _err("NF-OL-001", "缺少计划/回执/撤销/文档 id")
    t = target.strip()
    for d in (PLANS_DIR, RECEIPTS_DIR, UNDOS_DIR, DOCS_DIR):
        if t.startswith(d + "/") and t.endswith(".json") and "/" not in t[len(d) + 1:]:
            t = t[len(d) + 1:-5]
            break
    if PLAN_ID_RE.fullmatch(t):
        return "plan", t
    if RECEIPT_ID_RE.fullmatch(t):
        return "receipt", t
    if UNDO_ID_RE.fullmatch(t):
        return "undo", t
    if DOC_ID_RE.fullmatch(t):
        return "doc", t
    _err("NF-OL-001", "无法识别的 id（需要 outl_/omp_/omr_/omu_ 前缀）：" + repr(target))
    raise AssertionError("unreachable")


def _receipt_status(root: Path, rec: dict, undo_rec: dict | None) -> tuple[str, dict | None, bytes | None]:
    path = _doc_path(root, rec["doc_id"])
    if not path.is_file():
        return "stale", None, None
    doc, raw, _rel = _load_doc(root, rec["doc_id"])
    sha = sha256_hex(raw)
    if undo_rec is not None:
        return ("undone" if sha == rec["pre_state"]["sha256"] else "stale"), doc, raw
    return ("applied" if sha == rec["post_state"]["sha256"] else "stale"), doc, raw


def _state_from_sha(rec: dict, undo_rec: dict | None, sha: str | None) -> str:
    if sha is None:
        return "stale"
    if undo_rec is not None:
        return "undone" if sha == rec["pre_state"]["sha256"] else "stale"
    return "applied" if sha == rec["post_state"]["sha256"] else "stale"


def _count_sections(sections: list) -> int:
    return sum(1 + _count_sections(s["children"]) for s in sections)


def show(root: Any, target: Any) -> dict:
    """只读：show <outl_...|omp_...|omr_...|omu_...> 返回 nf-outline-show/1。"""
    rootp = Path(root)
    kind, tid = _kind_of(target)
    res: dict[str, Any] = {"schema": SHOW_SCHEMA, "target": tid, "target_kind": kind, "status": "",
                           "current_doc_digest": None, "current_doc_sha256": None, "show_digest": ""}
    if kind == "doc":
        doc, raw, _rel = _load_doc(rootp, tid)
        res["status"] = "current"
        res["doc"] = doc
        res["current_doc_digest"] = doc["doc_digest"]
        res["current_doc_sha256"] = sha256_hex(raw)
    elif kind == "plan":
        plan, _pp = _load_plan_archive(rootp, tid, missing_code="NF-OL-002")
        recs = _receipts_for_plan(rootp, tid)
        if len(recs) > 1:
            _tamper("同一计划存在多个回执")
        res["plan"] = plan
        if recs:
            _rec_raw, rpath = recs[0]
            rec, _rp, plan = _load_receipt_archive(rootp, rpath.stem)
            undo_rec, _up = _load_undo_for_receipt(rootp, rec["id"])
            if undo_rec is not None:
                _check_undo_binding(undo_rec, rec)
            state, doc, raw = _receipt_status(rootp, rec, undo_rec)
            res["receipt"] = rec
            if undo_rec is not None:
                res["undo"] = undo_rec
            res["status"] = state
            if raw is not None:
                res["current_doc_digest"] = doc["doc_digest"]
                res["current_doc_sha256"] = sha256_hex(raw)
        else:
            path = _doc_path(rootp, plan["doc_id"])
            if not path.is_file():
                res["status"] = "stale"
            else:
                doc, raw, _rel = _load_doc(rootp, plan["doc_id"])
                res["current_doc_digest"] = doc["doc_digest"]
                res["current_doc_sha256"] = sha256_hex(raw)
                if sha256_hex(raw) == plan["base_doc_sha256"]:
                    try:
                        rp, _mr = _preview_from_doc(doc, raw, plan["from"], plan["to"]["parent"], plan["to"]["index"])
                    except AppError as exc:
                        _tamper("计划按当前文档重算失败：" + str(exc.message or exc))
                        raise AssertionError("unreachable")
                    _need(rp["preview_digest"] == plan["preview_digest"], "计划内容与当前文档重算不一致（tamper）")
                    res["status"] = "preview"
                else:
                    res["status"] = "stale"
    elif kind == "receipt":
        rec, _rp, plan = _load_receipt_archive(rootp, tid)
        undo_rec, _up = _load_undo_for_receipt(rootp, tid)
        if undo_rec is not None:
            _check_undo_binding(undo_rec, rec)
        state, doc, raw = _receipt_status(rootp, rec, undo_rec)
        res["status"] = state
        res["plan"] = plan
        res["receipt"] = rec
        if undo_rec is not None:
            res["undo"] = undo_rec
        if raw is not None:
            res["current_doc_digest"] = doc["doc_digest"]
            res["current_doc_sha256"] = sha256_hex(raw)
    else:  # undo
        undo_rec, _up = _find_undo_by_id(rootp, tid)
        rec, _rp, plan = _load_receipt_archive(rootp, undo_rec["receipt_id"])
        _check_undo_binding(undo_rec, rec)
        state, doc, raw = _receipt_status(rootp, rec, undo_rec)
        res["status"] = state
        res["plan"] = plan
        res["receipt"] = rec
        res["undo"] = undo_rec
        if raw is not None:
            res["current_doc_digest"] = doc["doc_digest"]
            res["current_doc_sha256"] = sha256_hex(raw)
    res["show_digest"] = digest({k: v for k, v in res.items() if k != "show_digest"})
    return res


def list_all(root: Any) -> dict:
    """只读：汇总 outline-docs/plans/receipts/undos；坏存档列入 invalid[] 不静默跳过。"""
    rootp = Path(root)
    docs: list[dict] = []
    plans: list[dict] = []
    receipts: list[dict] = []
    undos: list[dict] = []
    invalid: list[dict] = []
    doc_raw_sha: dict[str, str] = {}
    for p in _json_files(rootp, DOCS_DIR):
        try:
            if not DOC_ID_RE.fullmatch(p.stem):
                _err("NF-OL-001", "文档文件名不是 outl_ id：" + p.name)
            doc, raw, _rel = _load_doc(rootp, p.stem)
            doc_raw_sha[doc["id"]] = sha256_hex(raw)
            docs.append({"id": doc["id"], "title": doc["title"], "revision": doc["revision"],
                         "doc_digest": doc["doc_digest"], "sha256": sha256_hex(raw),
                         "sections": _count_sections(doc["sections"]), "xrefs": len(doc["xrefs"])})
        except AppError as exc:
            invalid.append({"kind": "doc", "file": DOCS_DIR + "/" + p.name, "message": str(exc.message or exc)})

    undo_by_receipt: dict[str, dict] = {}
    for p in _json_files(rootp, UNDOS_DIR):
        try:
            u = _load_stored_json(p, "撤销")
            _check_undo_shape(u)
            _need(p.stem == u["receipt_id"], "撤销存档文件名必须为 receipt_id")
            undo_by_receipt[u["receipt_id"]] = u
        except AppError as exc:
            invalid.append({"kind": "undo", "file": UNDOS_DIR + "/" + p.name, "message": str(exc.message or exc)})

    valid_receipts: dict[str, dict] = {}
    status_by_plan: dict[str, list[str]] = {}
    for p in _json_files(rootp, RECEIPTS_DIR):
        try:
            rec, _rp, _plan = _load_receipt_archive(rootp, p.stem)
            u = undo_by_receipt.get(rec["id"])
            if u is not None:
                _check_undo_binding(u, rec)
            state, _doc, _raw = _receipt_status(rootp, rec, u)
            receipts.append({"id": rec["id"], "receipt_digest": rec["receipt_digest"], "plan_id": rec["plan_id"],
                             "doc_id": rec["doc_id"], "by": rec["by"], "at": rec["at"], "status": state})
            valid_receipts[rec["id"]] = rec
            status_by_plan.setdefault(rec["plan_id"], []).append(state)
        except AppError as exc:
            invalid.append({"kind": "receipt", "file": RECEIPTS_DIR + "/" + p.name, "message": str(exc.message or exc)})

    for p in _json_files(rootp, PLANS_DIR):
        try:
            plan = _load_stored_json(p, "计划")
            _validate_plan(plan)
            _need(p.stem == plan["id"], "计划存档文件名与 id 不符")
            states = status_by_plan.get(plan["id"])
            if states:
                if len(states) > 1:
                    _tamper("同一计划存在多个回执")
                state = states[0]
            else:
                sha = doc_raw_sha.get(plan["doc_id"])
                if sha is None or sha != plan["base_doc_sha256"]:
                    state = "stale"
                else:
                    try:
                        doc, raw, _rel = _load_doc(rootp, plan["doc_id"])
                        rp, _mr = _preview_from_doc(doc, raw, plan["from"], plan["to"]["parent"], plan["to"]["index"])
                    except AppError as exc:
                        _tamper("计划按当前文档重算失败：" + str(exc.message or exc))
                        raise AssertionError("unreachable")
                    _need(rp["preview_digest"] == plan["preview_digest"], "计划内容与当前文档重算不一致（tamper）")
                    state = "preview"
            plans.append({"id": plan["id"], "plan_digest": plan["preview_digest"], "doc_id": plan["doc_id"],
                          "from": plan["from"], "from_after": plan["from_after"], "parent": plan["to"]["parent"],
                          "index": plan["to"]["index"], "status": state})
        except AppError as exc:
            invalid.append({"kind": "plan", "file": PLANS_DIR + "/" + p.name, "message": str(exc.message or exc)})

    for rid in sorted(undo_by_receipt):
        u = undo_by_receipt[rid]
        rec = valid_receipts.get(rid)
        if rec is None:
            invalid.append({"kind": "undo", "file": UNDOS_DIR + "/" + rid + ".json",
                            "message": "撤销记录引用的回执不存在或无效"})
            continue
        try:
            _check_undo_binding(u, rec)
            sha = doc_raw_sha.get(rec["doc_id"])
            state = "undone" if sha == rec["pre_state"]["sha256"] else "stale"
            undos.append({"id": u["id"], "undo_digest": u["undo_digest"], "receipt_id": rid,
                          "doc_id": rec["doc_id"], "by": u["by"], "at": u["at"], "status": state})
        except AppError as exc:
            invalid.append({"kind": "undo", "file": UNDOS_DIR + "/" + rid + ".json", "message": str(exc.message or exc)})

    invalid.sort(key=lambda r: (r["kind"], r["file"]))
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "docs": docs, "plans": plans, "receipts": receipts, "undos": undos,
        "invalid": invalid,
        "counts": {"docs": len(docs), "plans": len(plans), "receipts": len(receipts), "undos": len(undos),
                   "invalid": len(invalid)},
        "list_digest": "",
    }
    res["list_digest"] = digest({k: v for k, v in res.items() if k != "list_digest"})
    return res


def _verify_result(kind: str, target: str | None, counts: dict, items: list, checks: list) -> dict:
    scope: dict[str, Any] = {"kind": kind}
    if target is not None:
        scope["target"] = target
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope, "counts": counts,
                           "items": items, "checks": checks, "verify_digest": ""}
    res["verify_digest"] = digest({k: v for k, v in res.items() if k != "verify_digest"})
    return res


def _zero_counts(**kw) -> dict:
    out = {"docs": 0, "plans": 0, "receipts": 0, "undos": 0, "stale": 0, "invalid": 0}
    out.update(kw)
    return out


def verify(root: Any, target: Any = None, plan: Any = None) -> dict:
    """只读 fail-closed：全量/目标/外部计划的 closed/digest/证据/当前状态校验。"""
    rootp = Path(root)
    if plan is not None:
        if target is not None:
            _err("NF-OL-001", "verify 不能同时给 TARGET 与 --plan")
        _validate_plan(plan)
        doc, raw, _rel = _load_doc(rootp, plan["doc_id"])
        if sha256_hex(raw) != plan["base_doc_sha256"]:
            _err("NF-OL-005", "外部计划已过期（stale）：当前大纲文档字节与计划 base_doc_sha256 不符；本次零写")
        try:
            rp, _mr = _preview_from_doc(doc, raw, plan["from"], plan["to"]["parent"], plan["to"]["index"])
        except AppError as exc:
            _tamper("外部计划按当前文档重算失败：" + str(exc.message or exc))
            raise AssertionError("unreachable")
        if rp["preview_digest"] != plan["preview_digest"] or rp["id"] != plan["id"]:
            _tamper("外部计划内容与当前文档重算结果不一致（篡改）")
        return _verify_result("plan_input", plan["id"], _zero_counts(docs=1, plans=1),
                              [{"kind": "plan", "id": plan["id"], "digest": plan["preview_digest"], "state": "current"}],
                              ["plan.closed", "plan.digest", "plan.id", "plan.recomputed", "doc.current"])

    if target is not None:
        kind, tid = _kind_of(target)
        if kind == "doc":
            doc, _raw, _rel = _load_doc(rootp, tid)
            return _verify_result("doc", tid, _zero_counts(docs=1),
                                  [{"kind": "doc", "id": tid, "digest": doc["doc_digest"], "state": "current"}],
                                  ["doc.closed", "doc.digest", "outline.derived", "outline.id", "xrefs.resolved"])
        if kind == "plan":
            plan_obj, _pp = _load_plan_archive(rootp, tid, missing_code="NF-OL-002")
            recs = _receipts_for_plan(rootp, tid)
            if len(recs) > 1:
                _tamper("同一计划存在多个回执")
            if recs:
                rec, _rp, plan_obj = _load_receipt_archive(rootp, recs[0][1].stem)
                u, _up = _load_undo_for_receipt(rootp, rec["id"])
                if u is not None:
                    _check_undo_binding(u, rec)
                state, doc, raw = _receipt_status(rootp, rec, u)
                if state == "stale":
                    _err("NF-OL-005", "计划当前状态 stale：文档已不等于回执 post_state/pre_state；本次只读")
                item_state = "current" if state == "preview" else state
                return _verify_result("plan", tid,
                                      _zero_counts(docs=1 if raw is not None else 0, plans=1, receipts=1,
                                                   undos=1 if u is not None else 0),
                                      [{"kind": "plan", "id": tid, "digest": plan_obj["preview_digest"], "state": item_state}],
                                      ["plan.closed", "plan.digest", "plan.id", "receipt.evidence", "plan.recomputed",
                                       "receipt.state", "state.current"])
            path = _doc_path(rootp, plan_obj["doc_id"])
            if not path.is_file():
                _err("NF-OL-005", "计划尚未应用且当前大纲文档不存在（stale）")
            doc, raw, _rel = _load_doc(rootp, plan_obj["doc_id"])
            if sha256_hex(raw) != plan_obj["base_doc_sha256"]:
                _err("NF-OL-005", "计划尚未应用但当前大纲文档已变化（stale），请重新 preview")
            try:
                rp, _mr = _preview_from_doc(doc, raw, plan_obj["from"], plan_obj["to"]["parent"], plan_obj["to"]["index"])
            except AppError as exc:
                _tamper("计划按当前文档重算失败：" + str(exc.message or exc))
                raise AssertionError("unreachable")
            if rp["preview_digest"] != plan_obj["preview_digest"]:
                _tamper("计划内容与当前文档重算结果不一致（篡改）")
            return _verify_result("plan", tid, _zero_counts(docs=1, plans=1),
                                  [{"kind": "plan", "id": tid, "digest": plan_obj["preview_digest"], "state": "current"}],
                                  ["plan.closed", "plan.digest", "plan.id", "plan.recomputed", "doc.current"])
        if kind == "receipt":
            rec, _rp, plan_obj = _load_receipt_archive(rootp, tid)
            u, _up = _load_undo_for_receipt(rootp, tid)
            if u is not None:
                _check_undo_binding(u, rec)
            state, doc, raw = _receipt_status(rootp, rec, u)
            if state == "stale":
                _err("NF-OL-005", "回执当前状态 stale：文档已不等于 post_state（无撤销）或 pre_state（有撤销）；本次只读")
            return _verify_result("receipt", tid,
                                  _zero_counts(docs=1 if raw is not None else 0, plans=1, receipts=1,
                                               undos=1 if u is not None else 0),
                                  [{"kind": "receipt", "id": tid, "digest": rec["receipt_digest"], "state": state}],
                                  ["receipt.closed", "receipt.digest", "receipt.id", "receipt.evidence", "plan.recomputed",
                                   "receipt.state", "state.current"])
        # undo
        u, _up = _find_undo_by_id(rootp, tid)
        rec, _rp, plan_obj = _load_receipt_archive(rootp, u["receipt_id"])
        _check_undo_binding(u, rec)
        state, doc, raw = _receipt_status(rootp, rec, u)
        if state != "undone":
            _err("NF-OL-005", "撤销记录当前不是 undone 状态（stale）：文档已被再次修改或叠加后续 move；本次只读")
        return _verify_result("undo", tid, _zero_counts(docs=1 if raw is not None else 0, plans=1, receipts=1, undos=1),
                              [{"kind": "undo", "id": tid, "digest": u["undo_digest"], "state": "undone"}],
                              ["undo.closed", "undo.digest", "undo.id", "undo.binding", "state.current"])

    # ---- full verify
    counts = _zero_counts()
    items: list[dict] = []
    checks = ["docs.closed", "docs.digest", "docs.id", "outline.derived", "xrefs.resolved", "plans.closed",
              "plans.evidence", "receipts.evidence", "versions.archived", "undos.binding", "state.current"]
    doc_shas: dict[str, str] = {}
    for p in _json_files(rootp, DOCS_DIR):
        if not DOC_ID_RE.fullmatch(p.stem):
            _err("NF-OL-001", "大纲文档文件名不是 outl_ id：" + p.name)
        doc, raw, _rel = _load_doc(rootp, p.stem)
        doc_shas[doc["id"]] = sha256_hex(raw)
        counts["docs"] += 1
        items.append({"kind": "doc", "id": doc["id"], "digest": doc["doc_digest"], "state": "current"})

    plan_objs: dict[str, dict] = {}
    all_plans: list[dict] = []
    for p in _json_files(rootp, PLANS_DIR):
        plan = _load_stored_json(p, "计划")
        _validate_plan(plan)
        _need(p.stem == plan["id"], "计划存档文件名与 id 不符")
        plan_objs[plan["id"]] = plan
        all_plans.append(plan)

    undo_objs: dict[str, dict] = {}
    for p in _json_files(rootp, UNDOS_DIR):
        u = _load_stored_json(p, "撤销")
        _check_undo_shape(u)
        _need(p.stem == u["receipt_id"], "撤销存档文件名必须为 receipt_id")
        if u["receipt_id"] in undo_objs:
            _tamper("同一回执存在多个撤销记录")
        undo_objs[u["receipt_id"]] = u

    rec_by_plan: dict[str, dict] = {}
    rec_by_id: dict[str, dict] = {}
    for p in _json_files(rootp, RECEIPTS_DIR):
        rec = _load_stored_json(p, "回执")
        _check_receipt_shape(rec)
        _need(p.stem == rec["id"], "回执存档文件名与 id 不符")
        plan = plan_objs.get(rec["plan_id"])
        if plan is None:
            _tamper("回执引用的计划存档不存在：" + rec["plan_id"])
        _receipt_evidence(rec, plan)
        vpath = rootp / rec["old_version_path"]
        if not vpath.is_file():
            _tamper("旧版本归档缺失：" + rec["old_version_path"])
        try:
            vraw = vpath.read_bytes()
        except OSError as exc:
            _tamper("旧版本归档无法读取：" + str(exc))
            raise AssertionError("unreachable")
        pre = base64.b64decode(rec["pre_state"]["content_b64"], validate=True)
        _need(vraw == pre, "旧版本归档字节与 receipt.pre_state 不符：" + rec["old_version_path"])
        if rec["plan_id"] in rec_by_plan:
            _tamper("同一计划存在多个回执：" + rec["plan_id"])
        rec_by_plan[rec["plan_id"]] = rec
        rec_by_id[rec["id"]] = rec
        u = undo_objs.get(rec["id"])
        if u is not None:
            _check_undo_binding(u, rec)
        state = _state_from_sha(rec, u, doc_shas.get(rec["doc_id"]))
        if state == "stale":
            counts["stale"] += 1
        counts["receipts"] += 1
        items.append({"kind": "receipt", "id": rec["id"], "digest": rec["receipt_digest"], "state": state})

    for plan in all_plans:
        rec = rec_by_plan.get(plan["id"])
        if rec is not None:
            u = undo_objs.get(rec["id"])
            state = _state_from_sha(rec, u, doc_shas.get(rec["doc_id"]))
        else:
            sha = doc_shas.get(plan["doc_id"])
            if sha is None or sha != plan["base_doc_sha256"]:
                state = "stale"
            else:
                doc, raw, _rel = _load_doc(rootp, plan["doc_id"])
                try:
                    rp, _mr = _preview_from_doc(doc, raw, plan["from"], plan["to"]["parent"], plan["to"]["index"])
                except AppError as exc:
                    _tamper("计划按当前文档重算失败：" + str(exc.message or exc))
                    raise AssertionError("unreachable")
                if rp["preview_digest"] != plan["preview_digest"]:
                    _tamper("计划内容与当前文档重算结果不一致（篡改）")
                state = "current"
        if state == "stale":
            counts["stale"] += 1
        counts["plans"] += 1
        items.append({"kind": "plan", "id": plan["id"], "digest": plan["preview_digest"], "state": state})

    for rid in sorted(undo_objs):
        u = undo_objs[rid]
        rec = rec_by_id.get(rid)
        if rec is None:
            _tamper("撤销记录引用的回执存档不存在：" + rid)
        _check_undo_binding(u, rec)
        sha = doc_shas.get(rec["doc_id"])
        state = "undone" if sha == rec["pre_state"]["sha256"] else "stale"
        if state == "stale":
            counts["stale"] += 1
        counts["undos"] += 1
        items.append({"kind": "undo", "id": u["id"], "digest": u["undo_digest"], "state": state})

    return _verify_result("all", None, counts, items, checks)



# --------------------------------------------------------------------------- create (草稿创建)
def create_doc(root: Any, draft_ref: Any, *, confirm: bool = False) -> dict:
    """写（须 --confirm）：从 nf-outline-doc/1 草稿创建 revision=1 大纲文档（doc_digest 可省略由本命令计算）。"""
    if not confirm:
        _err("NF-OL-003", "outline create 会写 outline-docs/<outl_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = read_input_json(draft_ref, what="doc-create draft")
    if not isinstance(draft, dict):
        _err("NF-OL-001", "大纲文档草稿非法：顶层必须是 JSON 对象")
    extra = sorted(set(draft) - DOC_KEYS)
    if extra:
        _err("NF-OL-001", "大纲文档草稿多出未允许字段 " + str(extra) + "（closed）", path="$.file")
    required = {"schema", "id", "title", "sections"}
    missing = sorted(required - set(draft))
    if missing:
        _err("NF-OL-001", "大纲文档草稿缺字段 " + str(missing), path="$.file")
    doc = copy.deepcopy(draft)
    doc.setdefault("revision", 1)
    doc.setdefault("history", [])
    doc.setdefault("xrefs", [])
    if not _is_int(doc["revision"]) or doc["revision"] != 1:
        _err("NF-OL-001", "doc-create 只能创建 revision=1 的新文档（草稿 revision 必须省略或为 1）", path="$.revision")
    if doc["history"] != []:
        _err("NF-OL-001", "doc-create 只能创建 history=[] 的新文档（history 由 move-apply 追加）", path="$.history")
    if "doc_digest" in doc:
        if not _hex64(doc["doc_digest"]) or _doc_digest(doc) != doc["doc_digest"]:
            _err("NF-OL-001", "doc_digest 与草稿内容复算不一致（可省略由 create 计算）", path="$.doc_digest")
    else:
        doc["doc_digest"] = _doc_digest(doc)
    did = doc["id"]
    rel = "outline-docs/" + str(did) + ".json"
    _validate_doc_shape(doc, rel)
    rootp = Path(root)
    path = _doc_path(rootp, did)
    if path.is_symlink():
        _tamper("目标大纲文档路径是符号链接：" + rel)
    idem = False
    if path.exists():
        existing, _raw, _rel = _load_doc(rootp, did)
        if existing == doc:
            idem = True
        else:
            _err("NF-OL-001", "大纲文档已存在且内容不同；doc-create 不覆盖：" + rel + "（请换一个 id）", path=rel)
    else:
        _atomic_write(path, _archive_bytes(doc))
    res: dict[str, Any] = {"schema": CREATE_SCHEMA, "action": "doc-create", "doc_id": did, "idempotent": idem,
                           "doc_digest": doc["doc_digest"], "revision": 1,
                           "sections": _count_sections(doc["sections"]), "xrefs": len(doc["xrefs"]), "path": rel}
    res["result_digest"] = digest(res)
    return res
