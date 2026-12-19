"""V7-38 多语言同源版本（i18n same-source versions）：nf-i18n-source/1 + nf-i18n-translation/1。

存储（root 下，自有 store，不读写其它 V7/V6 store）：
- i18n-sources/<isrc_id>.json               nf-i18n-source/1 源 segment 结构（id/parent/order/kind/text）
- i18n-translations/<source_id>.<locale>.json nf-i18n-translation/1 与源同构的译文段（state/provenance/source_ref）
- i18n-terms/<locale>.json                  nf-i18n-termbase/1 术语表（source_term -> target_term，required）
- i18n-tm/<locale>.json                     nf-i18n-tm/1 翻译记忆（source_text -> target_text，精确匹配）

写命令 build/retranslate/import 须 --confirm（缺省零写）；只读 status/lookup/trace/verify/list 不写任何文件。
纯 Python CLI/模块；不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

SOURCE_SCHEMA = "nf-i18n-source/1"
TERMBASE_SCHEMA = "nf-i18n-termbase/1"
TM_SCHEMA = "nf-i18n-tm/1"
TRANSLATION_SCHEMA = "nf-i18n-translation/1"
BUILD_SCHEMA = "nf-i18n-build-result/1"
IMPORT_SCHEMA = "nf-i18n-import-result/1"
STATUS_SCHEMA = "nf-i18n-status/1"
LOOKUP_SCHEMA = "nf-i18n-lookup/1"
TRACE_SCHEMA = "nf-i18n-trace/1"
VERIFY_SCHEMA = "nf-i18n-verify/1"
LIST_SCHEMA = "nf-i18n-list/1"

SOURCES_DIR = "i18n-sources"
TRANSLATIONS_DIR = "i18n-translations"
TERMS_DIR = "i18n-terms"
TM_DIR = "i18n-tm"

KINDS = ("heading", "para", "list", "quote", "code")
PROV_KINDS = ("human", "tm", "term", "import")
STATES = ("translated", "missing", "stale")
OVERALL_STATES = ("current", "stale", "missing", "misaligned")

SOURCE_ID_RE = re.compile(r"^isrc_[a-z0-9][a-z0-9_-]{0,40}$")
LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2}|-[0-9]{3})?$")
SEG_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
TERM_ID_RE = re.compile(r"^term_[a-z0-9][a-z0-9_-]{0,40}$")
TM_ID_RE = re.compile(r"^tm_[a-z0-9][a-z0-9_-]{0,40}$")
TR_ID_RE = re.compile(r"^itr_[A-Za-z0-9][A-Za-z0-9_-]{0,80}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
POINTER_RE = re.compile(r"^/segments/(0|[1-9][0-9]{0,3})/text$")

MAX_SEGMENTS = 500
MAX_SEG_TEXT = 10000
MAX_TERMS = 500
MAX_TM = 2000
MAX_TERM_TEXT = 1000
MAX_REF = 500
MAX_ORDER = 100000

SOURCE_KEYS = {"schema", "id", "source_locale", "segments", "source_digest"}
SOURCE_SEG_KEYS = {"id", "parent", "order", "kind", "text"}
SOURCE_SEG_REQ = {"id", "order", "kind", "text"}
TERMBASE_KEYS = {"schema", "locale", "terms", "termbase_digest"}
TERM_KEYS = {"term_id", "source_term", "target_term", "required"}
TM_KEYS = {"schema", "locale", "entries", "tm_digest"}
TM_ENTRY_KEYS = {"tm_id", "source_text", "target_text"}
TR_KEYS = {"schema", "id", "locale", "source_id", "source_digest", "segments", "translation_digest"}
TR_SEG_KEYS = {"id", "parent", "order", "kind", "source_segment_digest", "target", "state",
               "provenance", "source_ref"}
PROV_KEYS = {"kind", "ref", "tm_id", "term_ids"}
REF_KEYS = {"path", "pointer", "quote", "digest"}

ALIGNMENT_KINDS = ("translation_missing", "missing_segment", "extra_segment", "duplicate_segment",
                   "wrong_order", "order_mismatch", "hierarchy_mismatch", "kind_mismatch")
VERIFY_CHECKS = ["sources-closed", "source-digests", "sources-structure",
                 "translations-closed", "translation-digests", "translation-ids",
                 "structure-aligned", "source-refs-resolve", "states-consistent",
                 "provenance-resolves", "termbase-closed", "termbase-digests",
                 "tm-closed", "tm-digests", "term-consistency"]


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-I18N-003", message="多语言同源存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _dg(value: Any) -> str:
    return digest(value)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _nonempty_text(v: Any, max_len: int = MAX_SEG_TEXT) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= max_len and bool(v.strip()) and "\x00" not in v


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


def _canonical_file_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


def _iter_dir_files(base: Path) -> list[Path]:
    if base.is_symlink():
        _tamper(base.name + "/ 不能是符号链接")
    if not base.exists():
        return []
    if not base.is_dir():
        _tamper(base.name + "/ 不是目录")
    out = []
    for p in sorted(base.glob("*.json")):
        if p.is_symlink():
            _tamper(base.name + "/" + p.name + " 不能是符号链接")
        if p.is_file():
            out.append(p)
    return out


def _load_stored_json(path: Path, rel: str) -> Any:
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _tamper(rel + " 读取失败：" + str(exc)[:120])
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper(rel + " 不是合法 JSON（重复键/浮点/坏语法）：" + str(exc)[:160])


def _json_pointer_get(doc: Any, pointer: str) -> tuple[bool, Any]:
    if pointer == "":
        return True, doc
    cur = doc
    for raw_tok in pointer[1:].split("/"):
        tok = raw_tok.replace("~1", "/").replace("~0", "~")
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


# --------------------------------------------------------------------------- digests
def _seg_core(seg: dict) -> dict:
    return {"id": seg.get("id"), "parent": seg.get("parent"), "order": seg.get("order"),
            "kind": seg.get("kind"), "text": seg.get("text")}


def _seg_digest(seg: dict) -> str:
    return _dg(_seg_core(seg))


def _source_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "source_digest"})


def _termbase_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "termbase_digest"})


def _tm_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "tm_digest"})


def _translation_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "translation_digest"})


def _translation_id(source_id: str, locale: str) -> str:
    return "itr_" + source_id[len("isrc_"):] + "_" + locale


def _translation_rel(source_id: str, locale: str) -> str:
    return TRANSLATIONS_DIR + "/" + source_id + "." + locale + ".json"


# --------------------------------------------------------------------------- validation: source
def _validate_source_doc(doc: Any, rel: str, *, expected_id: str | None = None) -> None:
    def bad(msg: str, path: str = rel):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(SOURCE_KEYS - set(doc))
    extra = sorted(set(doc) - SOURCE_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("多出未允许字段 " + str(extra) + "（closed）")
    if doc["schema"] != SOURCE_SCHEMA:
        bad("schema 必须为 " + SOURCE_SCHEMA)
    sid = doc["id"]
    if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid):
        bad("id 必须匹配 isrc_<小写标识符>，实际 " + repr(sid))
    if expected_id is not None and sid != expected_id:
        bad("文件名与 id 不符（文件名 " + expected_id + "）")
    if not isinstance(doc["source_locale"], str) or not LOCALE_RE.fullmatch(doc["source_locale"]):
        bad("source_locale 非法（BCP-47 形如 zh-CN/en-US），实际 " + repr(doc["source_locale"]))
    segs = doc["segments"]
    if not isinstance(segs, list) or not (1 <= len(segs) <= MAX_SEGMENTS):
        bad("segments 必须是 1.." + str(MAX_SEGMENTS) + " 项的数组")
    ids: dict[str, int] = {}
    orders: set[int] = set()
    for i, seg in enumerate(segs):
        at = "segments[" + str(i) + "]"
        if not isinstance(seg, dict):
            bad(at + " 必须是对象")
        miss = sorted(SOURCE_SEG_REQ - set(seg))
        ext = sorted(set(seg) - SOURCE_SEG_KEYS)
        if miss:
            bad(at + " 缺字段 " + str(miss))
        if ext:
            bad(at + " 多出未允许字段 " + str(ext) + "（closed）")
        gid = seg["id"]
        if not isinstance(gid, str) or not SEG_ID_RE.fullmatch(gid):
            bad(at + ".id 非法：" + repr(gid))
        if gid in ids:
            bad(at + ".id 重复：" + gid)
        ids[gid] = i
        if not _is_int(seg["order"]) or not (1 <= seg["order"] <= MAX_ORDER):
            bad(at + ".order 必须是 1.." + str(MAX_ORDER) + " 的整数")
        if seg["order"] in orders:
            bad(at + ".order 重复：" + str(seg["order"]))
        orders.add(seg["order"])
        if seg["kind"] not in KINDS:
            bad(at + ".kind 必须为 " + "|".join(KINDS))
        if not _nonempty_text(seg["text"]):
            bad(at + ".text 必须是 1.." + str(MAX_SEG_TEXT) + " 字符非空文本（不含 NUL）")
    for i, seg in enumerate(segs):
        if "parent" not in seg:
            continue
        parent = seg["parent"]
        if not isinstance(parent, str) or not SEG_ID_RE.fullmatch(parent):
            bad("segments[" + str(i) + "].parent 非法：" + repr(parent))
        if parent == seg["id"]:
            bad("segments[" + str(i) + "].parent 不能指向自身")
        if parent not in ids:
            bad("segments[" + str(i) + "].parent 指向不存在的 segment：" + parent)
        if ids[parent] >= i:
            bad("segments[" + str(i) + "].parent 必须指向更早出现的 segment：" + parent)
    if not _hex64(doc["source_digest"]):
        bad("source_digest 必须是 64 位小写十六进制")
    actual = _source_digest(doc)
    if doc["source_digest"] != actual:
        bad("source_digest 复算不符（期望 " + actual + "，实际 " + str(doc["source_digest"]) + "）")


def _load_source(rootp: Path, source_id: Any) -> tuple[dict, str]:
    if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
        _err("NF-I18N-001", "源 id 必须匹配 isrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    rel = SOURCES_DIR + "/" + source_id + ".json"
    path = rootp / rel
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    if not path.is_file():
        _err("NF-I18N-002", "多语言源不存在：" + source_id + "（应放在 " + rel + "）", path=rel)
    doc = _load_stored_json(path, rel)
    _validate_source_doc(doc, rel, expected_id=source_id)
    return doc, rel


# --------------------------------------------------------------------------- validation: termbase / tm
def _validate_termbase_doc(doc: Any, rel: str, *, expected_locale: str | None = None) -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(TERMBASE_KEYS - set(doc))
    extra = sorted(set(doc) - TERMBASE_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("多出未允许字段 " + str(extra) + "（closed）")
    if doc["schema"] != TERMBASE_SCHEMA:
        bad("schema 必须为 " + TERMBASE_SCHEMA)
    loc = doc["locale"]
    if not isinstance(loc, str) or not LOCALE_RE.fullmatch(loc):
        bad("locale 非法：" + repr(loc))
    if expected_locale is not None and loc != expected_locale:
        bad("文件名 locale 与 locale 字段不符（文件名 " + expected_locale + "）")
    terms = doc["terms"]
    if not isinstance(terms, list) or len(terms) > MAX_TERMS:
        bad("terms 必须是 0.." + str(MAX_TERMS) + " 项的数组")
    tids: set[str] = set()
    srcs: set[str] = set()
    for i, t in enumerate(terms):
        at = "terms[" + str(i) + "]"
        if not isinstance(t, dict):
            bad(at + " 必须是对象")
        if set(t) != TERM_KEYS:
            bad(at + " 字段集合必须为 " + str(sorted(TERM_KEYS)) + "（closed）")
        tid = t["term_id"]
        if not isinstance(tid, str) or not TERM_ID_RE.fullmatch(tid):
            bad(at + ".term_id 非法：" + repr(tid))
        if tid in tids:
            bad(at + ".term_id 重复：" + tid)
        tids.add(tid)
        if not _nonempty_text(t["source_term"], MAX_TERM_TEXT):
            bad(at + ".source_term 必须是非空文本（≤" + str(MAX_TERM_TEXT) + " 字符）")
        if not _nonempty_text(t["target_term"], MAX_TERM_TEXT):
            bad(at + ".target_term 必须是非空文本（≤" + str(MAX_TERM_TEXT) + " 字符）")
        if t["source_term"] in srcs:
            bad(at + ".source_term 重复：" + t["source_term"])
        srcs.add(t["source_term"])
        if not isinstance(t["required"], bool):
            bad(at + ".required 必须是布尔值")
    if not _hex64(doc["termbase_digest"]):
        bad("termbase_digest 必须是 64 位小写十六进制")
    actual = _termbase_digest(doc)
    if doc["termbase_digest"] != actual:
        bad("termbase_digest 复算不符（期望 " + actual + "）")


def _load_termbase(rootp: Path, locale: str) -> tuple[dict | None, str]:
    rel = TERMS_DIR + "/" + locale + ".json"
    path = rootp / rel
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    if not path.is_file():
        return None, rel
    doc = _load_stored_json(path, rel)
    _validate_termbase_doc(doc, rel, expected_locale=locale)
    return doc, rel


def _validate_tm_doc(doc: Any, rel: str, *, expected_locale: str | None = None) -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(TM_KEYS - set(doc))
    extra = sorted(set(doc) - TM_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("多出未允许字段 " + str(extra) + "（closed）")
    if doc["schema"] != TM_SCHEMA:
        bad("schema 必须为 " + TM_SCHEMA)
    loc = doc["locale"]
    if not isinstance(loc, str) or not LOCALE_RE.fullmatch(loc):
        bad("locale 非法：" + repr(loc))
    if expected_locale is not None and loc != expected_locale:
        bad("文件名 locale 与 locale 字段不符（文件名 " + expected_locale + "）")
    entries = doc["entries"]
    if not isinstance(entries, list) or len(entries) > MAX_TM:
        bad("entries 必须是 0.." + str(MAX_TM) + " 项的数组")
    tids: set[str] = set()
    srcs: set[str] = set()
    for i, e in enumerate(entries):
        at = "entries[" + str(i) + "]"
        if not isinstance(e, dict):
            bad(at + " 必须是对象")
        if set(e) != TM_ENTRY_KEYS:
            bad(at + " 字段集合必须为 " + str(sorted(TM_ENTRY_KEYS)) + "（closed）")
        tid = e["tm_id"]
        if not isinstance(tid, str) or not TM_ID_RE.fullmatch(tid):
            bad(at + ".tm_id 非法：" + repr(tid))
        if tid in tids:
            bad(at + ".tm_id 重复：" + tid)
        tids.add(tid)
        if not _nonempty_text(e["source_text"], MAX_SEG_TEXT):
            bad(at + ".source_text 必须是非空文本（≤" + str(MAX_SEG_TEXT) + " 字符）")
        if not _nonempty_text(e["target_text"], MAX_SEG_TEXT):
            bad(at + ".target_text 必须是非空文本（≤" + str(MAX_SEG_TEXT) + " 字符）")
        if e["source_text"] in srcs:
            bad(at + ".source_text 重复（TM 精确键必须唯一）：" + e["source_text"])
        srcs.add(e["source_text"])
    if not _hex64(doc["tm_digest"]):
        bad("tm_digest 必须是 64 位小写十六进制")
    actual = _tm_digest(doc)
    if doc["tm_digest"] != actual:
        bad("tm_digest 复算不符（期望 " + actual + "）")


def _load_tm(rootp: Path, locale: str) -> tuple[dict | None, str]:
    rel = TM_DIR + "/" + locale + ".json"
    path = rootp / rel
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    if not path.is_file():
        return None, rel
    doc = _load_stored_json(path, rel)
    _validate_tm_doc(doc, rel, expected_locale=locale)
    return doc, rel


# --------------------------------------------------------------------------- validation: translation
def _validate_provenance(p: Any, at: str, bad) -> None:
    if not isinstance(p, dict):
        bad(at + " 必须是对象")
    miss = sorted({"kind"} - set(p))
    ext = sorted(set(p) - PROV_KEYS)
    if miss:
        bad(at + " 缺字段 " + str(miss))
    if ext:
        bad(at + " 多出未允许字段 " + str(ext) + "（closed）")
    kind = p["kind"]
    if kind not in PROV_KINDS:
        bad(at + ".kind 必须为 " + "|".join(PROV_KINDS))
    if "ref" in p and not (isinstance(p["ref"], str) and 1 <= len(p["ref"]) <= MAX_REF and p["ref"].strip()):
        bad(at + ".ref 必须是 1.." + str(MAX_REF) + " 字符非空文本")
    if "tm_id" in p and (not isinstance(p["tm_id"], str) or not TM_ID_RE.fullmatch(p["tm_id"])):
        bad(at + ".tm_id 非法：" + repr(p.get("tm_id")))
    if "term_ids" in p:
        ids = p["term_ids"]
        if not isinstance(ids, list) or len(ids) > MAX_TERMS:
            bad(at + ".term_ids 必须是数组")
        seen = set()
        for x in ids:
            if not isinstance(x, str) or not TERM_ID_RE.fullmatch(x):
                bad(at + ".term_ids 元素非法：" + repr(x))
            if x in seen:
                bad(at + ".term_ids 重复：" + x)
            seen.add(x)
    if kind == "tm" and "tm_id" not in p:
        bad(at + "：kind=tm 必须带 tm_id")
    if kind == "term":
        ids = p.get("term_ids")
        if not isinstance(ids, list) or not ids:
            bad(at + "：kind=term 必须带非空 term_ids")


def _validate_ref(r: Any, at: str, bad) -> None:
    if not isinstance(r, dict):
        bad(at + " 必须是对象")
    if set(r) != REF_KEYS:
        bad(at + " 字段集合必须为 {path,pointer,quote,digest}（closed）")
    if not (isinstance(r["path"], str) and 1 <= len(r["path"]) <= 300 and r["path"].strip()):
        bad(at + ".path 必须是非空文本")
    if not isinstance(r["pointer"], str) or not POINTER_RE.fullmatch(r["pointer"]):
        bad(at + ".pointer 必须为 /segments/<n>/text，实际 " + repr(r["pointer"]))
    if not _nonempty_text(r["quote"]):
        bad(at + ".quote 必须是非空源句文本（≤" + str(MAX_SEG_TEXT) + " 字符）")
    if not _hex64(r["digest"]):
        bad(at + ".digest 必须是 64 位小写十六进制")


def _validate_translation_doc(doc: Any, rel: str, *, expected_source_id: str | None = None,
                              expected_locale: str | None = None, require_digest: bool = True,
                              input_mode: bool = False) -> None:
    def bad(msg: str):
        if input_mode:
            _err("NF-I18N-001", "translation 草稿非法：" + msg, path="$")
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(TR_KEYS - set(doc))
    extra = sorted(set(doc) - TR_KEYS)
    if not require_digest:
        missing = [m for m in missing if m != "translation_digest"]
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("多出未允许字段 " + str(extra) + "（closed）")
    if doc["schema"] != TRANSLATION_SCHEMA:
        bad("schema 必须为 " + TRANSLATION_SCHEMA)
    loc = doc["locale"]
    if not isinstance(loc, str) or not LOCALE_RE.fullmatch(loc):
        bad("locale 非法：" + repr(loc))
    if expected_locale is not None and loc != expected_locale:
        bad("locale 与文件名不符（期望 " + expected_locale + "）")
    sid = doc["source_id"]
    if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid):
        bad("source_id 非法：" + repr(sid))
    if expected_source_id is not None and sid != expected_source_id:
        bad("source_id 与文件名不符（期望 " + expected_source_id + "）")
    if isinstance(loc, str) and LOCALE_RE.fullmatch(loc) and isinstance(sid, str) and SOURCE_ID_RE.fullmatch(sid):
        want_id = _translation_id(sid, loc)
        if doc["id"] != want_id:
            bad("id 必须由 source_id+locale 派生：" + want_id + "，实际 " + repr(doc["id"]))
    elif not isinstance(doc["id"], str) or not TR_ID_RE.fullmatch(doc["id"]):
        bad("id 非法：" + repr(doc["id"]))
    if not _hex64(doc["source_digest"]):
        bad("source_digest 必须是 64 位小写十六进制")
    segs = doc["segments"]
    if not isinstance(segs, list) or len(segs) > MAX_SEGMENTS:
        bad("segments 必须是 0.." + str(MAX_SEGMENTS) + " 项的数组")
    for i, seg in enumerate(segs):
        at = "segments[" + str(i) + "]"
        if not isinstance(seg, dict):
            bad(at + " 必须是对象")
        miss = sorted(TR_SEG_KEYS - set(seg))
        ext = sorted(set(seg) - TR_SEG_KEYS)
        if miss:
            bad(at + " 缺字段 " + str(miss))
        if ext:
            bad(at + " 多出未允许字段 " + str(ext) + "（closed）")
        if not isinstance(seg["id"], str) or not SEG_ID_RE.fullmatch(seg["id"]):
            bad(at + ".id 非法：" + repr(seg["id"]))
        par = seg["parent"]
        if par is not None and (not isinstance(par, str) or not SEG_ID_RE.fullmatch(par)):
            bad(at + ".parent 必须是 null 或合法 segment id：" + repr(par))
        if not _is_int(seg["order"]) or not (1 <= seg["order"] <= MAX_ORDER):
            bad(at + ".order 必须是 1.." + str(MAX_ORDER) + " 的整数")
        if seg["kind"] not in KINDS:
            bad(at + ".kind 必须为 " + "|".join(KINDS))
        if not _hex64(seg["source_segment_digest"]):
            bad(at + ".source_segment_digest 必须是 64 位小写十六进制")
        tgt = seg["target"]
        if tgt is not None and not _nonempty_text(tgt):
            bad(at + ".target 必须是 null 或 1.." + str(MAX_SEG_TEXT) + " 字符非空文本")
        state = seg["state"]
        if state not in STATES:
            bad(at + ".state 必须为 translated|missing|stale")
        prov = seg["provenance"]
        _validate_ref(seg["source_ref"], at + ".source_ref", bad)
        if state == "missing":
            if tgt is not None:
                bad(at + "：state=missing 时 target 必须为 null（不假翻）")
            if prov is not None:
                bad(at + "：state=missing 时 provenance 必须为 null")
        else:
            if tgt is None:
                bad(at + "：state=" + state + " 时 target 必须是非空译文")
            if prov is None:
                bad(at + "：state=" + state + " 时 provenance 必须是对象")
            else:
                _validate_provenance(prov, at + ".provenance", bad)
        if seg["source_ref"]["digest"] != seg["source_segment_digest"]:
            bad(at + "：source_ref.digest 必须等于 source_segment_digest（钉住同一源段摘要）")
    if "translation_digest" in doc:
        if not _hex64(doc["translation_digest"]):
            bad("translation_digest 必须是 64 位小写十六进制")
        actual = _translation_digest(doc)
        if doc["translation_digest"] != actual:
            bad("translation_digest 复算不符（期望 " + actual + "，实际 " + str(doc["translation_digest"]) + "）")
    elif require_digest:
        bad("缺 translation_digest")


def _load_translation(rootp: Path, source_id: str, locale: str, *, required: bool = False
                      ) -> tuple[dict | None, str]:
    rel = _translation_rel(source_id, locale)
    path = rootp / rel
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    if not path.is_file():
        if required:
            _err("NF-I18N-002", "译文不存在：" + source_id + " → " + locale + "（先 nf i18n build "
                 + source_id + " " + locale + " --confirm）", path=rel)
        return None, rel
    doc = _load_stored_json(path, rel)
    _validate_translation_doc(doc, rel, expected_source_id=source_id, expected_locale=locale)
    return doc, rel


# --------------------------------------------------------------------------- source ref / evaluation
def _current_ref(source_rel: str, idx: int, seg: dict) -> dict:
    return {"path": source_rel, "pointer": "/segments/" + str(idx) + "/text",
            "quote": seg["text"], "digest": _seg_digest(seg)}


def _ref_matches_current(ref: Any, seg: dict, idx: int, source_rel: str) -> bool:
    try:
        return (isinstance(ref, dict) and ref.get("path") == source_rel
                and ref.get("pointer") == "/segments/" + str(idx) + "/text"
                and ref.get("quote") == seg["text"] and ref.get("digest") == _seg_digest(seg))
    except Exception:  # noqa: BLE001
        return False


def _overall_state(tr: dict | None, ev: dict) -> str:
    if tr is None:
        return "missing"
    c = ev["counts"]
    if ev["alignment_issues"]:
        return "misaligned"
    if c["stale"] > 0:
        return "stale"
    if c["missing"] > 0:
        return "missing"
    return "current"


def _evaluate(source: dict, tr: dict | None, termbase: dict | None, tmdoc: dict | None,
              source_rel: str) -> dict:
    srcs = source["segments"]
    src_by_id = {s["id"]: (i, s) for i, s in enumerate(srcs)}
    trs = tr["segments"] if tr is not None else []
    terms = termbase["terms"] if termbase else []
    tm_entries = tmdoc["entries"] if tmdoc else []
    tm_by_id = {e["tm_id"]: e for e in tm_entries}
    term_by_id = {t["term_id"]: t for t in terms}
    issues: list[dict] = []
    if tr is None:
        issues.append({"kind": "translation_missing", "path": "/segments", "segment_id": None,
                       "message": "该 locale 尚无 translation 文件（全部 segment 视为 missing）",
                       "expected": None, "actual": None})
    else:
        seen: dict[str, int] = {}
        for i, t in enumerate(trs):
            tid = t["id"]
            if tid in seen:
                issues.append({"kind": "duplicate_segment", "path": "/segments/" + str(i),
                               "segment_id": tid,
                               "message": "segment id 重复：" + tid + "（首次在 /segments/" + str(seen[tid]) + "）",
                               "expected": "/segments/" + str(seen[tid]), "actual": "/segments/" + str(i)})
            else:
                seen[tid] = i
        for i, t in enumerate(trs):
            if t["id"] not in src_by_id:
                issues.append({"kind": "extra_segment", "path": "/segments/" + str(i),
                               "segment_id": t["id"],
                               "message": "译文多出源中不存在的 segment：" + t["id"],
                               "expected": None, "actual": "/segments/" + str(i)})
        tr_ids = {t["id"] for t in trs}
        for i, s in enumerate(srcs):
            if s["id"] not in tr_ids:
                issues.append({"kind": "missing_segment", "path": "/segments/" + str(i),
                               "segment_id": s["id"],
                               "message": "译文缺少源 segment：" + s["id"] + "（应在 /segments/" + str(i) + "）",
                               "expected": s["id"], "actual": None})
        n = min(len(srcs), len(trs))
        for i in range(n):
            tid = trs[i]["id"]
            if tid != srcs[i]["id"] and tid in src_by_id and src_by_id[tid][0] != i:
                issues.append({"kind": "wrong_order", "path": "/segments/" + str(i),
                               "segment_id": tid,
                               "message": "位置 /segments/" + str(i) + " 应为 " + srcs[i]["id"]
                                          + "，实际为 " + tid + "（该 id 应在 /segments/"
                                          + str(src_by_id[tid][0]) + "）",
                               "expected": srcs[i]["id"], "actual": tid})
        compared: set[str] = set()
        for i, t in enumerate(trs):
            tid = t["id"]
            if tid in compared or tid not in src_by_id:
                continue
            compared.add(tid)
            _si, s = src_by_id[tid]
            if t["order"] != s["order"]:
                issues.append({"kind": "order_mismatch", "path": "/segments/" + str(i) + "/order",
                               "segment_id": tid,
                               "message": "order 与源不一致：期望 " + str(s["order"]) + "，实际 " + str(t["order"]),
                               "expected": s["order"], "actual": t["order"]})
            sp = s.get("parent")
            if t["parent"] != sp:
                issues.append({"kind": "hierarchy_mismatch", "path": "/segments/" + str(i) + "/parent",
                               "segment_id": tid,
                               "message": "parent 与源不一致：期望 " + repr(sp) + "，实际 " + repr(t["parent"]),
                               "expected": sp, "actual": t["parent"]})
            if t["kind"] != s["kind"]:
                issues.append({"kind": "kind_mismatch", "path": "/segments/" + str(i) + "/kind",
                               "segment_id": tid,
                               "message": "kind 与源不一致：期望 " + s["kind"] + "，实际 " + t["kind"],
                               "expected": s["kind"], "actual": t["kind"]})
    entries: list[dict] = []
    term_violations: list[dict] = []
    provenance_violations: list[dict] = []
    for si, s in enumerate(srcs):
        cur_dg = _seg_digest(s)
        cur_ref = _current_ref(source_rel, si, s)
        hits = [{"term_id": t["term_id"], "source_term": t["source_term"],
                 "target_term": t["target_term"], "required": t["required"]}
                for t in terms if t["source_term"] in s["text"]]
        ti = None
        for j, t in enumerate(trs):
            if t["id"] == s["id"]:
                ti = j
                break
        base = {"id": s["id"], "parent": s.get("parent"), "order": s["order"], "kind": s["kind"],
                "source_text": s["text"], "source_segment_digest": cur_dg,
                "current_source_ref": cur_ref, "term_hits": hits}
        if ti is None:
            entry = dict(base)
            entry.update({"state": "missing", "stored_state": None, "target": None, "provenance": None,
                          "source_ref": None, "pinned_source_segment_digest": None,
                          "stale_reason": None, "diff": None})
            for ht in hits:
                if ht["required"]:
                    term_violations.append({
                        "term_id": ht["term_id"], "source_term": ht["source_term"],
                        "expected_target_term": ht["target_term"], "segment_id": s["id"],
                        "path": "/segments/" + str(si) + "/target", "kind": "term_untranslated",
                        "actual_target": None,
                        "message": "segment 缺失（未译），但源句含必译术语「" + ht["source_term"]
                                   + "」→ 应译为「" + ht["target_term"] + "」"})
            entries.append(entry)
            continue
        t = trs[ti]
        target = t["target"]
        pinned = t["source_segment_digest"]
        ref = t["source_ref"]
        stale_reason = None
        diff = None
        if target is None:
            state = "missing"
        elif pinned != cur_dg:
            state = "stale"
            stale_reason = "source_changed"
            diff = {"old_source_text": ref["quote"], "new_source_text": s["text"],
                    "old_source_segment_digest": pinned, "new_source_segment_digest": cur_dg}
        else:
            if not _ref_matches_current(ref, s, si, source_rel):
                _tamper("translation " + tr["id"] + " segment " + s["id"]
                        + " 的 source_ref 不能解析到当前源句（pinned digest 等于当前源段摘要，ref 却被改）")
            state = "translated"
        entry = dict(base)
        entry.update({"state": state, "stored_state": t["state"], "target": target,
                      "provenance": copy.deepcopy(t["provenance"]), "source_ref": copy.deepcopy(ref),
                      "pinned_source_segment_digest": pinned, "stale_reason": stale_reason,
                      "diff": diff})
        if state == "missing":
            for ht in hits:
                if ht["required"]:
                    term_violations.append({
                        "term_id": ht["term_id"], "source_term": ht["source_term"],
                        "expected_target_term": ht["target_term"], "segment_id": s["id"],
                        "path": "/segments/" + str(si) + "/target", "kind": "term_untranslated",
                        "actual_target": None,
                        "message": "segment 未译（missing），但源句含必译术语「" + ht["source_term"]
                                   + "」→ 应译为「" + ht["target_term"] + "」"})
        elif state == "translated":
            for ht in hits:
                if ht["required"] and ht["target_term"] not in target:
                    term_violations.append({
                        "term_id": ht["term_id"], "source_term": ht["source_term"],
                        "expected_target_term": ht["target_term"], "segment_id": s["id"],
                        "path": "/segments/" + str(si) + "/target", "kind": "term_wrong",
                        "actual_target": target,
                        "message": "译文用了错误/缺失的术语：源「" + ht["source_term"] + "」要求译文含「"
                                   + ht["target_term"] + "」，实际 target 不含"})
        if state in ("translated", "stale"):
            prov = t["provenance"]
            kind = prov["kind"]
            lookup_text = ref["quote"] if state == "stale" else s["text"]
            tm_id_issue = None

            def _pv(message: str, *, term_id=None, tm_id=None, expected=None, actual=None):
                provenance_violations.append({
                    "kind": "provenance_mismatch", "translation_id": tr["id"], "locale": tr["locale"],
                    "segment_id": s["id"], "path": "/segments/" + str(ti) + "/provenance",
                    "message": message, "term_id": term_id, "tm_id": tm_id,
                    "expected": expected, "actual": actual})

            if kind == "tm":
                tm_id_issue = prov.get("tm_id")
                e = tm_by_id.get(tm_id_issue)
                if e is None:
                    _pv("provenance 引用不存在的 TM entry：" + str(tm_id_issue), tm_id=tm_id_issue)
                elif e["target_text"] != target:
                    _pv("provenance=TM 的 target 不等于 TM entry.target_text", tm_id=tm_id_issue,
                        expected=e["target_text"], actual=target)
                elif e["source_text"] != lookup_text:
                    _pv("provenance=TM 的 source_text 与源句不一致", tm_id=tm_id_issue,
                        expected=e["source_text"], actual=lookup_text)
            for term_id in (prov.get("term_ids") or []):
                if term_id not in term_by_id:
                    _pv("provenance.term_ids 引用不存在的术语：" + term_id, term_id=term_id)
            if kind == "term":
                ids = prov.get("term_ids") or []
                ok = False
                for term_id in ids:
                    tt = term_by_id.get(term_id)
                    if tt is not None and tt["source_term"] == lookup_text and tt["target_term"] == target:
                        ok = True
                        break
                if not ok:
                    _pv("provenance=term 的 target/源句与术语表不一致（无任一 term 匹配）",
                        term_id=ids[0] if ids else None, expected=lookup_text, actual=target)
        entries.append(entry)
    counts = {
        "source_segments": len(srcs),
        "translated": sum(1 for e in entries if e["state"] == "translated"),
        "missing": sum(1 for e in entries if e["state"] == "missing"),
        "stale": sum(1 for e in entries if e["state"] == "stale"),
        "alignment_issues": len(issues),
        "term_violations": len(term_violations),
        "provenance_violations": len(provenance_violations),
    }
    return {"segments": entries, "alignment_issues": issues, "term_violations": term_violations,
            "provenance_violations": provenance_violations, "counts": counts,
            "aligned": tr is not None and not issues}


# --------------------------------------------------------------------------- read: status
def _sign(res: dict, key: str) -> dict:
    res[key] = _dg(res)
    return res


def _status_core(source: dict, source_id: str, locale: str, translation: dict | None, tr_rel: str,
                 source_rel: str, termbase: dict | None, tmdoc: dict | None) -> dict:
    ev = _evaluate(source, translation, termbase, tmdoc, source_rel)
    c = ev["counts"]
    state = _overall_state(translation, ev)
    ready = bool(translation is not None and ev["aligned"] and c["stale"] == 0 and c["missing"] == 0
                 and c["term_violations"] == 0 and c["provenance_violations"] == 0)
    res: dict[str, Any] = {
        "schema": STATUS_SCHEMA,
        "source": {"id": source["id"], "path": source_rel, "source_locale": source["source_locale"],
                   "source_digest": source["source_digest"], "segments": len(source["segments"])},
        "locale": locale,
        "translation": None if translation is None else {
            "id": translation["id"], "path": tr_rel,
            "translation_digest": translation["translation_digest"],
            "source_digest": translation["source_digest"],
            "segments": len(translation["segments"])},
        "state": state, "ready": ready, "aligned": ev["aligned"],
        "alignment": {"aligned": ev["aligned"], "issues": ev["alignment_issues"]},
        "counts": c,
        "translated_ids": [e["id"] for e in ev["segments"] if e["state"] == "translated"],
        "missing_ids": [e["id"] for e in ev["segments"] if e["state"] == "missing"],
        "stale_ids": [e["id"] for e in ev["segments"] if e["state"] == "stale"],
        "segments": ev["segments"],
        "term_violations": ev["term_violations"],
        "provenance_violations": ev["provenance_violations"],
    }
    return _sign(res, "status_digest")


def status(root: Any, source_id: Any, locale: Any) -> dict:
    if not isinstance(locale, str) or not LOCALE_RE.fullmatch(locale):
        _err("NF-I18N-001", "locale 非法（BCP-47 形如 en-US/zh-CN/ja-JP），实际 " + repr(locale), path="$.locale")
    if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
        _err("NF-I18N-001", "源 id 必须匹配 isrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    rootp = Path(root)
    source, source_rel = _load_source(rootp, source_id)
    translation, tr_rel = _load_translation(rootp, source_id, locale)
    termbase, _ = _load_termbase(rootp, locale)
    tmdoc, _ = _load_tm(rootp, locale)
    return _status_core(source, source_id, locale, translation, tr_rel, source_rel, termbase, tmdoc)


# --------------------------------------------------------------------------- read: lookup
def lookup(root: Any, locale: Any, text: Any) -> dict:
    if not isinstance(locale, str) or not LOCALE_RE.fullmatch(locale):
        _err("NF-I18N-001", "locale 非法（BCP-47 形如 en-US/zh-CN/ja-JP），实际 " + repr(locale), path="$.locale")
    if not isinstance(text, str) or not _nonempty_text(text):
        _err("NF-I18N-001", "lookup 的 text 必须是 1.." + str(MAX_SEG_TEXT) + " 字符非空文本", path="$.text")
    rootp = Path(root)
    termbase, _ = _load_termbase(rootp, locale)
    tmdoc, _ = _load_tm(rootp, locale)
    tm_entry = None
    if tmdoc is not None:
        tm_entry = next((e for e in tmdoc["entries"] if e["source_text"] == text), None)
    terms = []
    if termbase is not None:
        for t in termbase["terms"]:
            if t["source_term"] in text:
                terms.append({"term_id": t["term_id"], "source_term": t["source_term"],
                              "target_term": t["target_term"], "required": t["required"]})
    res: dict[str, Any] = {
        "schema": LOOKUP_SCHEMA, "locale": locale, "text": text,
        "tm": None if tm_entry is None else {"tm_id": tm_entry["tm_id"],
                                             "source_text": tm_entry["source_text"],
                                             "target_text": tm_entry["target_text"]},
        "terms": terms, "tm_matched": tm_entry is not None, "term_matched": bool(terms),
        "matched": tm_entry is not None or bool(terms),
    }
    return _sign(res, "lookup_digest")


# --------------------------------------------------------------------------- write: build / retranslate
def _term_fill(terms: list[dict], text: str) -> dict | None:
    for t in terms:
        if t["source_term"] == text:
            return t
    return None


def _build(root: Any, source_id: Any, locale: Any, *, confirm: bool, action: str) -> dict:
    if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
        _err("NF-I18N-001", "源 id 必须匹配 isrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    if not isinstance(locale, str) or not LOCALE_RE.fullmatch(locale):
        _err("NF-I18N-001", "locale 非法（BCP-47 形如 en-US/zh-CN/ja-JP），实际 " + repr(locale), path="$.locale")
    if not confirm:
        _err("NF-I18N-004", action + " 会写 " + _translation_rel(source_id, locale)
             + "，须显式 --confirm（缺省零写）", path="$.confirm")
    rootp = Path(root)
    source, source_rel = _load_source(rootp, source_id)
    existing, tr_rel = _load_translation(rootp, source_id, locale)
    termbase, _ = _load_termbase(rootp, locale)
    tmdoc, _ = _load_tm(rootp, locale)
    terms = termbase["terms"] if termbase else []
    tm_by_src = {e["source_text"]: e for e in (tmdoc["entries"] if tmdoc else [])}
    old_by_id: dict[str, dict] = {}
    for t in (existing["segments"] if existing else []):
        if t["id"] not in old_by_id:
            old_by_id[t["id"]] = t
    new_segs: list[dict] = []
    tm_reused = 0
    term_reused = 0
    kept = 0
    for idx, s in enumerate(source["segments"]):
        cur_dg = _seg_digest(s)
        cur_ref = _current_ref(source_rel, idx, s)
        hits = [t["term_id"] for t in terms if t["source_term"] in s["text"]]
        base = {"id": s["id"], "parent": s.get("parent"), "order": s["order"], "kind": s["kind"]}
        old = old_by_id.get(s["id"])
        seg = None
        old_target = old["target"] if old is not None else None
        old_pinned = old["source_segment_digest"] if old is not None else None
        old_is_fresh = old is not None and old_target is not None and old_pinned == cur_dg
        if old_is_fresh:
            if not _ref_matches_current(old["source_ref"], s, idx, source_rel):
                _tamper("existing translation " + existing["id"] + " segment " + s["id"]
                        + " 的 source_ref 不能解析到当前源句（pinned digest 等于当前源段摘要）")
            seg = dict(base)
            seg.update({"source_segment_digest": cur_dg, "target": old_target,
                        "state": "translated", "provenance": copy.deepcopy(old["provenance"]),
                        "source_ref": cur_ref})
            kept += 1
        else:
            tm = tm_by_src.get(s["text"])
            term = _term_fill(terms, s["text"])
            if tm is not None:
                seg = dict(base)
                seg.update({"source_segment_digest": cur_dg, "target": tm["target_text"],
                            "state": "translated",
                            "provenance": {"kind": "tm", "tm_id": tm["tm_id"],
                                           "term_ids": list(hits)},
                            "source_ref": cur_ref})
                tm_reused += 1
            elif term is not None:
                seg = dict(base)
                seg.update({"source_segment_digest": cur_dg, "target": term["target_term"],
                            "state": "translated",
                            "provenance": {"kind": "term", "term_ids": [term["term_id"]]},
                            "source_ref": cur_ref})
                term_reused += 1
            elif old is not None and old_target is not None:
                seg = dict(base)
                seg.update({"source_segment_digest": old_pinned, "target": old_target,
                            "state": "stale", "provenance": copy.deepcopy(old["provenance"]),
                            "source_ref": copy.deepcopy(old["source_ref"])})
            else:
                seg = dict(base)
                seg.update({"source_segment_digest": cur_dg, "target": None,
                            "state": "missing", "provenance": None, "source_ref": cur_ref})
        new_segs.append(seg)
    new_doc: dict[str, Any] = {
        "schema": TRANSLATION_SCHEMA, "id": _translation_id(source_id, locale), "locale": locale,
        "source_id": source_id, "source_digest": source["source_digest"], "segments": new_segs,
    }
    new_doc["translation_digest"] = _translation_digest(new_doc)
    _validate_translation_doc(new_doc, tr_rel, expected_source_id=source_id, expected_locale=locale)
    path = rootp / tr_rel
    idempotent = existing is not None and existing == new_doc
    written = False
    if not idempotent:
        if path.is_symlink():
            _tamper(tr_rel + " 不能是符号链接")
        _atomic_write(path, _canonical_file_bytes(new_doc))
        written = True
    counts = {
        "segments": len(new_segs),
        "translated": sum(1 for x in new_segs if x["state"] == "translated"),
        "missing": sum(1 for x in new_segs if x["state"] == "missing"),
        "stale": sum(1 for x in new_segs if x["state"] == "stale"),
        "tm_reused": tm_reused, "term_reused": term_reused, "kept": kept,
    }
    res: dict[str, Any] = {
        "schema": BUILD_SCHEMA, "action": action, "source_id": source_id, "locale": locale,
        "translation_id": new_doc["id"], "path": tr_rel, "written": written,
        "idempotent": idempotent, "counts": counts, "translation": new_doc,
        "translation_digest": new_doc["translation_digest"],
    }
    return _sign(res, "result_digest")


def build(root: Any, source_id: Any, locale: Any, *, confirm: bool = False) -> dict:
    return _build(root, source_id, locale, confirm=confirm, action="build")


def retranslate(root: Any, source_id: Any, locale: Any, *, confirm: bool = False) -> dict:
    return _build(root, source_id, locale, confirm=confirm, action="retranslate")


# --------------------------------------------------------------------------- write: import
def _read_input_json(file: Any, *, code_prefix: str = "NF-I18N-001") -> Any:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        p = Path(str(file))
        if not p.is_file():
            _err("NF-I18N-002", "输入文件不存在：" + str(file), path="$.file")
        raw = p.read_bytes()
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err(code_prefix, "输入不是合法 JSON（重复键/浮点/坏语法）：" + str(exc)[:160], path="$.file")


def import_translation(root: Any, file: Any, *, confirm: bool = False) -> dict:
    if file is None:
        _err("NF-I18N-001", "import 需要 translation JSON 文件路径（或 - 读 stdin）", path="$.file")
    if not confirm:
        _err("NF-I18N-004", "import 会写 " + TRANSLATIONS_DIR + "/<source_id>.<locale>.json，须显式 --confirm（缺省零写）",
             path="$.confirm")
    doc = _read_input_json(file)
    if not isinstance(doc, dict):
        _err("NF-I18N-001", "translation 草稿非法：顶层必须是 JSON 对象", path="$.file")
    d = copy.deepcopy(doc)
    _validate_translation_doc(d, "<import>", require_digest=False, input_mode=True)
    if "translation_digest" in d:
        expected_digest = _translation_digest(d)
        if d["translation_digest"] != expected_digest:
            _err("NF-I18N-001", "translation 草稿的 translation_digest 复算不符（期望 " + expected_digest
                 + "）", path="$.translation_digest")
    else:
        d["translation_digest"] = _translation_digest(d)
    _validate_translation_doc(d, "<import>", input_mode=True)
    rootp = Path(root)
    source, _ = _load_source(rootp, d["source_id"])
    rel = _translation_rel(d["source_id"], d["locale"])
    existing, _ = _load_translation(rootp, d["source_id"], d["locale"])
    path = rootp / rel
    idempotent = existing is not None and existing == d
    written = False
    if existing is not None and existing != d:
        _err("NF-I18N-007", "译文已存在且内容不同，不覆盖：" + rel + "（先人工核对或用 build/retranslate 合并）",
             path=rel)
    if not idempotent:
        if path.is_symlink():
            _tamper(rel + " 不能是符号链接")
        _atomic_write(path, _canonical_file_bytes(d))
        written = True
    counts = {
        "segments": len(d["segments"]),
        "translated": sum(1 for x in d["segments"] if x["state"] == "translated"),
        "missing": sum(1 for x in d["segments"] if x["state"] == "missing"),
        "stale": sum(1 for x in d["segments"] if x["state"] == "stale"),
    }
    res: dict[str, Any] = {
        "schema": IMPORT_SCHEMA, "action": "import", "translation_id": d["id"],
        "locale": d["locale"], "source_id": d["source_id"], "path": rel, "written": written,
        "idempotent": idempotent, "counts": counts, "translation": d,
        "translation_digest": d["translation_digest"],
    }
    return _sign(res, "result_digest")


# --------------------------------------------------------------------------- read: trace
def _translation_files_for_locale(rootp: Path, locale: str) -> list[tuple[str, Path, str]]:
    out: list[tuple[str, Path, str]] = []
    suffix = "." + locale + ".json"
    for p in _iter_dir_files(rootp / TRANSLATIONS_DIR):
        if not p.name.endswith(suffix):
            continue
        sid = p.name[:-len(suffix)]
        if not SOURCE_ID_RE.fullmatch(sid):
            _tamper("translation 文件名非法：" + TRANSLATIONS_DIR + "/" + p.name)
        out.append((sid, p, TRANSLATIONS_DIR + "/" + p.name))
    return out


def trace(root: Any, locale: Any, segment_id: Any, source_id: Any = None) -> dict:
    if not isinstance(locale, str) or not LOCALE_RE.fullmatch(locale):
        _err("NF-I18N-001", "locale 非法（BCP-47 形如 en-US/zh-CN/ja-JP），实际 " + repr(locale), path="$.locale")
    if not isinstance(segment_id, str) or not SEG_ID_RE.fullmatch(segment_id):
        _err("NF-I18N-001", "segment id 非法：" + repr(segment_id), path="$.segment")
    if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
        _err("NF-I18N-001", "源 id 必须匹配 isrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    rootp = Path(root)
    candidates: list[tuple[str, dict, str, dict, str]] = []
    if source_id is not None:
        source, source_rel = _load_source(rootp, source_id)
        tr, tr_rel = _load_translation(rootp, source_id, locale, required=True)
        candidates.append((source_id, source, source_rel, tr, tr_rel))
    else:
        for sid, p, tr_rel in _translation_files_for_locale(rootp, locale):
            source, source_rel = _load_source(rootp, sid)
            tr = _load_stored_json(p, tr_rel)
            _validate_translation_doc(tr, tr_rel, expected_source_id=sid, expected_locale=locale)
            if any(s["id"] == segment_id for s in source["segments"]):
                candidates.append((sid, source, source_rel, tr, tr_rel))
    if not candidates:
        _err("NF-I18N-002", "找不到 locale=" + locale + " 且含 segment=" + segment_id + " 的译文（可用 --source 指定源）",
             path="$.segment")
    if len(candidates) > 1:
        _err("NF-I18N-001", "locale=" + locale + " 下多个源含 segment=" + segment_id + "："
             + ",".join(c[0] for c in candidates) + "（请用 --source 指定）", path="$.source")
    sid, source, source_rel, tr, tr_rel = candidates[0]
    si = next(i for i, s in enumerate(source["segments"]) if s["id"] == segment_id)
    s = source["segments"][si]
    termbase, _ = _load_termbase(rootp, locale)
    tmdoc, _ = _load_tm(rootp, locale)
    ev = _evaluate(source, tr, termbase, tmdoc, source_rel)
    entry = next(e for e in ev["segments"] if e["id"] == segment_id)
    stored_ref = entry["source_ref"]
    stored_ref_resolves = False
    if stored_ref is not None:
        stored_ref_resolves = _ref_matches_current(stored_ref, s, si, source_rel)
        if stored_ref_resolves:
            ok, node = _json_pointer_get(source, stored_ref["pointer"])
            stored_ref_resolves = bool(ok and node == stored_ref["quote"])
    cur_ref = entry["current_source_ref"]
    overall = _overall_state(tr, ev)
    res: dict[str, Any] = {
        "schema": TRACE_SCHEMA, "locale": locale, "segment_id": segment_id, "source_id": sid,
        "source": {"id": source["id"], "path": source_rel, "source_locale": source["source_locale"],
                   "source_digest": source["source_digest"]},
        "segment": {"id": s["id"], "parent": s.get("parent"), "order": s["order"],
                    "kind": s["kind"], "text": s["text"], "source_segment_digest": _seg_digest(s)},
        "translation": {"id": tr["id"], "path": tr_rel, "translation_digest": tr["translation_digest"],
                        "aligned": ev["aligned"], "state": overall},
        "state": entry["state"], "target": entry["target"],
        "provenance": copy.deepcopy(entry["provenance"]),
        "stored_source_ref": copy.deepcopy(stored_ref),
        "stored_ref_resolves": stored_ref_resolves,
        "current_source": copy.deepcopy(cur_ref),
        "stale_reason": entry["stale_reason"], "diff": entry["diff"],
        "term_hits": entry["term_hits"],
        "term_violations": [v for v in ev["term_violations"] if v["segment_id"] == segment_id],
        "provenance_violations": [v for v in ev["provenance_violations"]
                                   if v["segment_id"] == segment_id],
        "alignment_issues": ev["alignment_issues"],
    }
    return _sign(res, "trace_digest")


# --------------------------------------------------------------------------- read: verify
def _parse_translation_filename(name: str) -> tuple[str, str]:
    if not name.endswith(".json"):
        _tamper("translation 文件名非法：" + name)
    stem = name[:-5]
    if "." not in stem:
        _tamper("translation 文件名必须为 <source_id>.<locale>.json，实际 " + name)
    sid, loc = stem.split(".", 1)
    if not SOURCE_ID_RE.fullmatch(sid) or not LOCALE_RE.fullmatch(loc):
        _tamper("translation 文件名非法：" + name)
    return sid, loc


def _load_all_verify_inputs(rootp: Path):
    sources: dict[str, tuple[dict, str]] = {}
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        rel = SOURCES_DIR + "/" + p.name
        sid = p.stem
        if not SOURCE_ID_RE.fullmatch(sid):
            _tamper("源文件名非法（须 isrc_<...>.json）：" + rel)
        doc = _load_stored_json(p, rel)
        _validate_source_doc(doc, rel, expected_id=sid)
        sources[sid] = (doc, rel)
    termbases: dict[str, tuple[dict, str]] = {}
    for p in _iter_dir_files(rootp / TERMS_DIR):
        rel = TERMS_DIR + "/" + p.name
        loc = p.stem
        if not LOCALE_RE.fullmatch(loc):
            _tamper("术语表文件名非法（须 <locale>.json）：" + rel)
        doc = _load_stored_json(p, rel)
        _validate_termbase_doc(doc, rel, expected_locale=loc)
        termbases[loc] = (doc, rel)
    tms: dict[str, tuple[dict, str]] = {}
    for p in _iter_dir_files(rootp / TM_DIR):
        rel = TM_DIR + "/" + p.name
        loc = p.stem
        if not LOCALE_RE.fullmatch(loc):
            _tamper("翻译记忆文件名非法（须 <locale>.json）：" + rel)
        doc = _load_stored_json(p, rel)
        _validate_tm_doc(doc, rel, expected_locale=loc)
        tms[loc] = (doc, rel)
    translations: list[tuple[str, str, dict, str]] = []
    for p in _iter_dir_files(rootp / TRANSLATIONS_DIR):
        rel = TRANSLATIONS_DIR + "/" + p.name
        sid, loc = _parse_translation_filename(p.name)
        doc = _load_stored_json(p, rel)
        _validate_translation_doc(doc, rel, expected_source_id=sid, expected_locale=loc)
        if sid not in sources:
            _tamper("translation 引用的 source 不存在：" + sid + "（" + rel + "）")
        translations.append((sid, loc, doc, rel))
    translations.sort(key=lambda x: (x[0], x[1]))
    return sources, termbases, tms, translations


def verify(root: Any, source_id: Any = None, locale: Any = None) -> dict:
    if (source_id is None) != (locale is None):
        _err("NF-I18N-001", "verify 需同时给 SOURCE 与 LOCALE，或都不给做全量校验", path="$.target")
    if source_id is not None:
        if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
            _err("NF-I18N-001", "源 id 必须匹配 isrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
        if not isinstance(locale, str) or not LOCALE_RE.fullmatch(locale):
            _err("NF-I18N-001", "locale 非法（BCP-47 形如 en-US/zh-CN/ja-JP），实际 " + repr(locale), path="$.locale")
    rootp = Path(root)
    sources, termbases, tms, translations = _load_all_verify_inputs(rootp)
    if source_id is not None:
        if source_id not in sources:
            _err("NF-I18N-002", "多语言源不存在：" + source_id, path="$.source")
        sel_sources = {source_id: sources[source_id]}
        sel_terms = {locale: termbases[locale]} if locale in termbases else {}
        sel_tms = {locale: tms[locale]} if locale in tms else {}
        sel_trs = [x for x in translations if x[0] == source_id and x[1] == locale]
        if not sel_trs:
            _err("NF-I18N-002", "译文不存在：" + source_id + " → " + locale,
                 path=_translation_rel(source_id, locale))
        scope = {"kind": "translation", "source_id": source_id, "locale": locale}
    else:
        sel_sources, sel_terms, sel_tms, sel_trs = sources, termbases, tms, translations
        scope = {"kind": "all", "source_id": None, "locale": None}
    items: list[dict] = []
    issues: list[dict] = []
    totals = {"translated": 0, "missing": 0, "stale": 0, "misaligned": 0, "alignment_issues": 0,
              "term_violations": 0, "provenance_violations": 0}
    for sid in sorted(sel_sources):
        sdoc = sel_sources[sid][0]
        items.append({"kind": "source", "id": sid, "digest": sdoc["source_digest"], "locale": None,
                      "source_id": sid, "state": "current"})
    for loc in sorted(sel_terms):
        tdoc = sel_terms[loc][0]
        items.append({"kind": "termbase", "id": "termbase:" + loc, "digest": tdoc["termbase_digest"],
                      "locale": loc, "source_id": None, "state": "current"})
    for loc in sorted(sel_tms):
        tdoc = sel_tms[loc][0]
        items.append({"kind": "tm", "id": "tm:" + loc, "digest": tdoc["tm_digest"],
                      "locale": loc, "source_id": None, "state": "current"})
    for sid, loc, tr, trrel in sel_trs:
        sdoc, srel = sel_sources[sid]
        termbase = sel_terms[loc][0] if loc in sel_terms else None
        tmdoc = sel_tms[loc][0] if loc in sel_tms else None
        ev = _evaluate(sdoc, tr, termbase, tmdoc, srel)
        overall = _overall_state(tr, ev)
        c = ev["counts"]
        totals["translated"] += c["translated"]
        totals["missing"] += c["missing"]
        totals["stale"] += c["stale"]
        totals["misaligned"] += (0 if ev["aligned"] else 1)
        totals["alignment_issues"] += len(ev["alignment_issues"])
        totals["term_violations"] += len(ev["term_violations"])
        totals["provenance_violations"] += len(ev["provenance_violations"])
        items.append({"kind": "translation", "id": tr["id"], "digest": tr["translation_digest"],
                      "locale": loc, "source_id": sid, "state": overall})
        for it in ev["alignment_issues"]:
            issues.append({"kind": it["kind"], "translation_id": tr["id"], "locale": loc,
                           "segment_id": it["segment_id"], "path": it["path"],
                           "message": it["message"], "term_id": None, "tm_id": None,
                           "expected": None if it["expected"] is None else str(it["expected"]),
                           "actual": None if it["actual"] is None else str(it["actual"])})
        for tv in ev["term_violations"]:
            issues.append({"kind": tv["kind"], "translation_id": tr["id"], "locale": loc,
                           "segment_id": tv["segment_id"], "path": tv["path"],
                           "message": tv["message"], "term_id": tv["term_id"], "tm_id": None,
                           "expected": tv["expected_target_term"], "actual": tv["actual_target"]})
        for pv in ev["provenance_violations"]:
            issues.append({"kind": pv["kind"], "translation_id": pv["translation_id"],
                           "locale": pv["locale"], "segment_id": pv["segment_id"],
                           "path": pv["path"], "message": pv["message"],
                           "term_id": pv["term_id"], "tm_id": pv["tm_id"],
                           "expected": pv["expected"], "actual": pv["actual"]})
    totals["segments"] = totals["translated"] + totals["missing"] + totals["stale"]
    verified = not issues
    complete = bool(sel_trs) and verified and totals["stale"] == 0 and totals["missing"] == 0
    counts = {
        "sources": len(sel_sources), "translations": len(sel_trs),
        "termbases": len(sel_terms), "tms": len(sel_tms),
        "segments": totals["segments"], "translated": totals["translated"],
        "missing": totals["missing"], "stale": totals["stale"],
        "misaligned": totals["misaligned"], "alignment_issues": totals["alignment_issues"],
        "term_violations": totals["term_violations"],
        "provenance_violations": totals["provenance_violations"], "issues": len(issues),
    }
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "verified": verified, "complete": complete, "scope": scope,
        "counts": counts, "items": items, "issues": issues, "checks": list(VERIFY_CHECKS),
    }
    _sign(res, "verify_digest")
    if not verified:
        first = issues[0]
        _err("NF-I18N-005", "多语言同源校验失败：issues=" + str(len(issues)) + "；首项 "
             + first["kind"] + " @ " + first["path"] + "：" + first["message"], result=res)
    if scope["kind"] == "translation" and not complete:
        if totals["stale"] > 0:
            _err("NF-I18N-006", "译文非 fresh：stale=" + str(totals["stale"]) + "；请补 TM 后 nf i18n retranslate "
                 + str(source_id) + " " + str(locale) + " --confirm", result=res)
        _err("NF-I18N-005", "译文不完整：missing=" + str(totals["missing"])
             + "；请补充人工译文（import）或 TM 后 retranslate", result=res)
    return res


# --------------------------------------------------------------------------- read: list
def list_all(root: Any) -> dict:
    rootp = Path(root)
    sources: list[dict] = []
    invalid: list[dict] = []
    source_docs: dict[str, tuple[dict, str]] = {}
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        rel = SOURCES_DIR + "/" + p.name
        try:
            sid = p.stem
            if not SOURCE_ID_RE.fullmatch(sid):
                _tamper("源文件名非法（须 isrc_<...>.json）：" + rel)
            doc = _load_stored_json(p, rel)
            _validate_source_doc(doc, rel, expected_id=sid)
            source_docs[sid] = (doc, rel)
            sources.append({"id": sid, "source_locale": doc["source_locale"],
                            "segments": len(doc["segments"]), "source_digest": doc["source_digest"],
                            "path": rel})
        except AppError as exc:
            invalid.append({"kind": "source", "path": rel, "code": exc.code,
                            "message": exc.message or ""})
    termbases: list[dict] = []
    term_docs: dict[str, dict] = {}
    for p in _iter_dir_files(rootp / TERMS_DIR):
        rel = TERMS_DIR + "/" + p.name
        try:
            loc = p.stem
            if not LOCALE_RE.fullmatch(loc):
                _tamper("术语表文件名非法（须 <locale>.json）：" + rel)
            doc = _load_stored_json(p, rel)
            _validate_termbase_doc(doc, rel, expected_locale=loc)
            term_docs[loc] = doc
            termbases.append({"locale": loc, "terms": len(doc["terms"]),
                              "termbase_digest": doc["termbase_digest"], "path": rel})
        except AppError as exc:
            invalid.append({"kind": "termbase", "path": rel, "code": exc.code,
                            "message": exc.message or ""})
    tms: list[dict] = []
    tm_docs: dict[str, dict] = {}
    for p in _iter_dir_files(rootp / TM_DIR):
        rel = TM_DIR + "/" + p.name
        try:
            loc = p.stem
            if not LOCALE_RE.fullmatch(loc):
                _tamper("翻译记忆文件名非法（须 <locale>.json）：" + rel)
            doc = _load_stored_json(p, rel)
            _validate_tm_doc(doc, rel, expected_locale=loc)
            tm_docs[loc] = doc
            tms.append({"locale": loc, "entries": len(doc["entries"]),
                        "tm_digest": doc["tm_digest"], "path": rel})
        except AppError as exc:
            invalid.append({"kind": "tm", "path": rel, "code": exc.code,
                            "message": exc.message or ""})
    translations: list[dict] = []
    for p in _iter_dir_files(rootp / TRANSLATIONS_DIR):
        rel = TRANSLATIONS_DIR + "/" + p.name
        try:
            sid, loc = _parse_translation_filename(p.name)
            doc = _load_stored_json(p, rel)
            _validate_translation_doc(doc, rel, expected_source_id=sid, expected_locale=loc)
            if sid not in source_docs:
                _err("NF-I18N-002", "translation 引用的 source 不存在或损坏：" + sid, path=rel)
            sdoc, srel = source_docs[sid]
            ev = _evaluate(sdoc, doc, term_docs.get(loc), tm_docs.get(loc), srel)
            c = ev["counts"]
            translations.append({"id": doc["id"], "locale": loc, "source_id": sid,
                                 "translation_digest": doc["translation_digest"], "path": rel,
                                 "state": _overall_state(doc, ev), "aligned": ev["aligned"],
                                 "counts": {"translated": c["translated"], "missing": c["missing"],
                                            "stale": c["stale"]},
                                 "stale": c["stale"] > 0, "missing": c["missing"] > 0})
        except AppError as exc:
            invalid.append({"kind": "translation", "path": rel, "code": exc.code,
                            "message": exc.message or ""})
    sources.sort(key=lambda x: x["id"])
    termbases.sort(key=lambda x: x["locale"])
    tms.sort(key=lambda x: x["locale"])
    translations.sort(key=lambda x: (x["source_id"], x["locale"]))
    invalid.sort(key=lambda x: (x["path"], x["code"]))
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "sources": sources, "translations": translations,
        "termbases": termbases, "tms": tms, "invalid": invalid,
        "counts": {"sources": len(sources), "translations": len(translations),
                   "termbases": len(termbases), "tms": len(tms), "invalid": len(invalid)},
    }
    return _sign(res, "list_digest")
