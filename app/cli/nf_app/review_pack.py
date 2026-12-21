"""V7-80 外部审阅包（nf-review-package/1）纯 Python 引擎。

真源文档 nf-review-source-doc/1 {schema,id,title,blocks[{id,text,digest}],doc_digest}；
块摘要与全部对象摘要统一 sha256(canonical JSON + LF)：
  block.digest = digest({id,text}); doc_digest = digest(文档去 doc_digest)；
  pack_digest = digest(包去 pack_digest); return_digest = digest(回传去 return_digest)；
  result_digest = digest(结果去 result_digest); store_digest = digest(store 去 store_digest)。
布局（--root 下）：review-packages/<rvp_*>/package.json（nf-review-package/1，自包含只读包）、
  index.html（自包含确定性只读视图，按 package 重渲染可比对）、annotations.json（接收方 sidecar 回传，
  可选）；review-imports/<rvi_*>.json（导入记录与逐批注锚点）；review-annotations/<rvd_*>.json（合并后的
  独立批注 store）。真源文档可由 --root/review-docs/<id>.json 或任意外部路径提供，导出绝不改源。
只读包：readonly:true、source_editable:false；无任何修改 package blocks 的命令（annotate 只写 sidecar）。
回传定位：import 校验包完整性/readonly/source_editable/源新鲜度/return_digest，逐批注按
  block_id + block_digest + quote 精确匹配，resolved 锚点带 offset（quote 首次出现位置）/quote_digest/
  block_digest/occurrences；缺块/块摘要不符/quote 不在块中 -> unresolved（offset/quote_digest/
  block_digest 为 null + reason），绝不乱挂；源 doc 变/包变 -> stale（NF-RVP-004）。
合并：merge 必须 --confirm + 具名 human:<name> --by + 非空 --reason（否则 NF-RVP-006 零写）；只把 resolved
  批注写入 review-annotations/<doc_id>.json（独立于真源与包），保留 merged_at/merged_by/merge_reason/
  merge_digest/anchor/import_id/return_digest provenance；同 id 同内容重复 import/merge 幂等零写；
  同 id 异内容 -> NF-RVP-005 零写；unresolved 只列 skipped_unresolved 不合并。
verify：篡改/语义不自洽 -> NF-RVP-003 invalid；源变/包变/--expect-digest 过期 -> NF-RVP-004 stale。
纯 Python 标准库 + jsonschema + canonical/errors；未接 Rust op / capability-registry / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import html
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .integrity_integration import sidecar_signature_check
from .paths import schema_dir

NL = chr(10)
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])

SOURCE_SCHEMA = "nf-review-source-doc/1"
PACKAGE_SCHEMA = "nf-review-package/1"
RETURN_SCHEMA = "nf-review-annotation-return/1"
EXPORT_SCHEMA = "nf-review-export/1"
SHOW_SCHEMA = "nf-review-show/1"
READ_SCHEMA = "nf-review-read/1"
ANNOTATE_SCHEMA = "nf-review-annotate/1"
IMPORT_SCHEMA = "nf-review-import/1"
MERGE_SCHEMA = "nf-review-merge/1"
LIST_SCHEMA = "nf-review-list/1"
VERIFY_SCHEMA = "nf-review-verify/1"
STORE_SCHEMA = "nf-review-annotations-store/1"

PACKAGES_DIR = "review-packages"
IMPORTS_DIR = "review-imports"
ANNOTATIONS_DIR = "review-annotations"
DOCS_DIR = "review-docs"

MAX_DOC_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_BYTES = 4 * 1024 * 1024
MAX_RETURN_BYTES = 4 * 1024 * 1024
MAX_IMPORT_BYTES = 8 * 1024 * 1024
MAX_STORE_BYTES = 16 * 1024 * 1024
MAX_HTML_BYTES = 16 * 1024 * 1024
MAX_BLOCKS = 200
MAX_TEXT = 20000
MAX_TITLE = 200
MAX_QUOTE = 500
MAX_COMMENT = 2000
MAX_BY = 80
MAX_REASON = 1000
MAX_ANNOTATIONS = 500
MAX_ANNOTATION_ID = 52

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DOC_ID_RE = re.compile(r"^rvd_[a-z0-9][a-z0-9_-]{0,47}$")
PACKAGE_ID_RE = re.compile(r"^rvp_[0-9a-f]{16}$")
IMPORT_ID_RE = re.compile(r"^rvi_[0-9a-f]{16}$")
ANNOTATION_ID_RE = re.compile(r"^rva_[a-z0-9][a-z0-9_-]{1,47}$")
BLOCK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
HUMAN_BY_RE = re.compile(r"^human:[^\s:]{1,40}$")
HUMAN_RESERVED = {"ai", "bot", "assistant", "auto", "system", "model", "llm", "machine", "agent", "cli", "none", "null", "anonymous", "unknown"}
MACHINE_PREFIXES = ("ai:", "bot:", "assistant:", "model:", "system:", "machine:", "llm:", "agent:", "auto:")
UNRESOLVED_REASONS = ("block_missing", "block_digest_mismatch", "quote_mismatch")

SCHEMA_FILES = {
    "source_doc": "nf-review-source-doc.schema.json",
    "package": "nf-review-package.schema.json",
    "annotation": "nf-review-annotation.schema.json",
    "return": "nf-review-annotation-return.schema.json",
    "export": "nf-review-export.schema.json",
    "show": "nf-review-show.schema.json",
    "read": "nf-review-read.schema.json",
    "annotate": "nf-review-annotate.schema.json",
    "import": "nf-review-import.schema.json",
    "merge": "nf-review-merge.schema.json",
    "list": "nf-review-list.schema.json",
    "verify": "nf-review-verify.schema.json",
    "store": "nf-review-annotations-store.schema.json",
}


# ---------------------------------------------------------------- 基础工具
def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, result=result, path=path)


def _iss(code: str, kind: str, message: str, path: str = "") -> dict:
    return {"code": code, "kind": kind, "message": message, "path": path}


def _clean_text(value: Any, lo: int = 1, hi: int = MAX_TITLE, *, multiline: bool = False) -> bool:
    if not isinstance(value, str) or not (lo <= len(value) <= hi):
        return False
    for ch in value:
        o = ord(ch)
        if o == 0x7F:
            return False
        if o < 0x20:
            if multiline and ch in (NL, chr(9)):
                continue
            return False
    return True


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-RVP-001", "--at 必须是 UTC 时间 YYYY-MM-DDTHH:MM:SSZ，实际：%r" % (at,), path="$.at")
    return at


def _norm_by(by: Any, *, default: str | None = "cli", required: bool = False) -> str:
    if by is None:
        if required:
            _err("NF-RVP-001", "--by 必填", path="$.by")
        return str(default)
    if not isinstance(by, str):
        _err("NF-RVP-001", "--by 必须是字符串", path="$.by")
    value = by.strip()
    if not _clean_text(value, 1, MAX_BY):
        _err("NF-RVP-001", "--by 必须是 1..%d 字符且无控制字符，实际：%r" % (MAX_BY, by), path="$.by")
    return value


def _norm_human_by(by: Any) -> str:
    """merge 写闸：具名人类 human:<name>（或 <name> -> human:<name>），拒绝占位/机器身份。"""
    if not isinstance(by, str) or not by.strip():
        _err("NF-RVP-006", "merge 必须提供具名人类 --by human:<name>（零写）", path="$.by")
    raw = by.strip()
    low = raw.lower()
    if low.startswith("human:"):
        name = raw[6:].strip()
    else:
        for prefix in MACHINE_PREFIXES:
            if low.startswith(prefix):
                _err("NF-RVP-006", "merge --by 必须是具名人类，拒绝机器身份：%s" % raw[:40], path="$.by")
        name = raw
    if not name or len(name) > 40 or any(ch.isspace() or ch == ":" for ch in name) or any(ord(ch) < 32 or ord(ch) == 0x7F for ch in name):
        _err("NF-RVP-006", "merge --by 的具名人类非法（1..40 字符、不含空白/冒号/控制字符）：%r" % (by,), path="$.by")
    if name.lower() in HUMAN_RESERVED:
        _err("NF-RVP-006", "merge --by 必须是具名人类，拒绝占位/机器名：%s" % name, path="$.by")
    out = "human:" + name
    if not HUMAN_BY_RE.fullmatch(out):
        _err("NF-RVP-006", "merge --by 不是合法具名 human：%s" % raw[:40], path="$.by")
    return out


def _norm_expect(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX64_RE.fullmatch(raw):
        _err("NF-RVP-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return raw


def _digest_obj(value: Any) -> str:
    return sha256_hex(canonical_bytes(value) + NLB)


def _without(d: dict, key: str) -> dict:
    return {k: v for k, v in d.items() if k != key}


def _text_digest(text: str) -> str:
    return sha256_hex(text.encode("utf-8"))


def block_digest(block_id: str, text: str) -> str:
    return _digest_obj({"id": block_id, "text": text})


def package_id_for(doc_id: str, doc_digest: str) -> str:
    return "rvp_" + _digest_obj({"doc_id": doc_id, "doc_digest": doc_digest})[:16]


def annotation_id_for(ann: dict) -> str:
    body = {k: v for k, v in ann.items() if k != "id"}
    return "rva_" + _digest_obj(body)[:16]


def import_id_for(package_id: str, pack_digest: str, return_digest: str) -> str:
    return "rvi_" + _digest_obj({"package_id": package_id, "pack_digest": pack_digest, "return_digest": return_digest})[:16]


# ---------------------------------------------------------------- schema / 原始字节
@lru_cache(maxsize=16)
def _validator(key: str) -> Draft202012Validator:
    path = schema_dir() / "review_pack" / SCHEMA_FILES[key]
    return Draft202012Validator(loads_strict(path.read_bytes()))


def _schema_check(key: str, obj: Any) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(obj), key=lambda e: list(e.path))
    if not errs:
        return []
    exc = errs[0]
    where = "/".join(str(p) for p in exc.path)
    return [_iss("schema_invalid", "invalid", "不符合 closed schema：%s（字段 /%s）" % (str(exc.message)[:300], where))]


def _raw_obj(raw: bytes, max_bytes: int, what: str) -> tuple[Any, list[dict]]:
    """校验原始字节（UTF-8 无 BOM + LF + canonical JSON）；返回 (obj|None, invalid issues)。"""
    issues: list[dict] = []
    if len(raw) > max_bytes:
        issues.append(_iss("file_too_large", "invalid", "%s 超过 %d 字节上限" % (what, max_bytes)))
        return None, issues
    if raw.startswith(BOM):
        issues.append(_iss("bom", "invalid", "禁止 UTF-8 BOM"))
    if b"\r" in raw:
        issues.append(_iss("crlf", "invalid", "禁止 CR/CRLF（必须 LF）"))
    if not raw.endswith(NLB):
        issues.append(_iss("no_trailing_lf", "invalid", "必须以 LF 结尾"))
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        issues.append(_iss("not_utf8", "invalid", "非 UTF-8: %s" % exc))
        return None, issues
    try:
        obj = loads_strict(raw)
    except (CanonicalError, JsonParseError) as exc:
        issues.append(_iss("bad_json", "invalid", "JSON 非法: %s" % exc))
        return None, issues
    try:
        canon = canonical_bytes(obj) + NLB
    except CanonicalError as exc:
        issues.append(_iss("not_canonical", "invalid", "不可 canonical: %s" % exc))
        return obj, issues
    if canon != raw:
        issues.append(_iss("not_canonical", "invalid", "原始字节不是 canonical JSON+LF（重排/改空白）"))
    return obj, issues


def _read_file(path: Path, what: str) -> bytes:
    try:
        if not path.is_file():
            _err("NF-RVP-002", "%s不存在或不是普通文件：%s" % (what, path), path=str(path))
        return path.read_bytes()
    except OSError as exc:
        _err("NF-RVP-002", "%s不可读：%s（%s）" % (what, path, exc), path=str(path))
    raise AssertionError("unreachable")


# ---------------------------------------------------------------- 源文档
def inspect_doc_obj(doc: Any) -> list[dict]:
    issues = _schema_check("source_doc", doc)
    if issues:
        return issues
    seen: set = set()
    for i, blk in enumerate(doc["blocks"]):
        base = "blocks/%d" % i
        if blk["id"] in seen:
            issues.append(_iss("block_id_duplicate", "invalid", "块 id 重复：%s" % blk["id"], base + "/id"))
        seen.add(blk["id"])
        if block_digest(blk["id"], blk["text"]) != blk["digest"]:
            issues.append(_iss("block_digest_mismatch", "invalid", "块 %s 的 digest 与 {id,text} 摘要不符" % blk["id"], base + "/digest"))
    if _digest_obj(_without(doc, "doc_digest")) != doc["doc_digest"]:
        issues.append(_iss("doc_digest_mismatch", "invalid", "doc_digest 与文档内容（去 doc_digest）摘要不符", "doc_digest"))
    return issues


def _inspect_doc_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    obj, issues = _raw_obj(raw, MAX_DOC_BYTES, "真源文档")
    if obj is None:
        return None, issues
    issues = issues + inspect_doc_obj(obj)
    return (obj if isinstance(obj, dict) else None), issues


def _resolve_doc_path(rootp: Path, target: Any) -> Path:
    if not isinstance(target, str) or not target.strip():
        _err("NF-RVP-001", "DOC 不能为空", path="$.doc")
    t = target.strip()
    if DOC_ID_RE.fullmatch(t):
        return rootp / DOCS_DIR / (t + ".json")
    p = Path(t)
    if not p.is_absolute() and not p.exists():
        alt = rootp / t
        if alt.exists():
            return alt
    return p


def _source_rel(rootp: Path, path: Path) -> str:
    rp = rootp.resolve()
    ap = path.resolve()
    try:
        return ap.relative_to(rp).as_posix()
    except ValueError:
        return ap.as_posix()


def _source_file(rootp: Path, pkg: dict) -> Path | None:
    sp = pkg.get("source", {}).get("path") if isinstance(pkg.get("source"), dict) else None
    if not isinstance(sp, str) or not sp:
        return None
    p = Path(sp)
    if not p.is_absolute():
        if any(part == ".." for part in p.parts):
            return None
        p = rootp / p
    return p


def _source_issues(rootp: Path, pkg: dict) -> tuple[dict | None, list[dict]]:
    """校验真源文档仍与 package pin 一致；返回 (doc|None, stale/invalid issues)。全部归 stale。"""
    stale: list[dict] = []
    path = _source_file(rootp, pkg)
    if path is None:
        return None, [_iss("source_path_invalid", "stale", "package.source.path 非法（空/相对路径含 ..）")]
    if not path.is_file():
        return None, [_iss("source_missing", "stale", "真源文档不存在或不是普通文件：%s" % path)]
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, [_iss("source_unreadable", "stale", "真源文档不可读：%s（%s）" % (path, exc))]
    if sha256_hex(raw) != pkg["source"]["file_sha256"]:
        stale.append(_iss("source_changed", "stale", "真源文档原始字节 sha256 与导出时 pin 不符（源文件已变）"))
    doc, issues = _inspect_doc_raw(raw)
    if issues:
        stale.append(_iss("source_doc_invalid", "stale", "真源文档不再满足 closed schema/doc_digest/块摘要：" + issues[0]["message"]))
        return None, stale
    assert doc is not None
    if doc["id"] != pkg["doc_id"] or doc["doc_digest"] != pkg["doc_digest"]:
        stale.append(_iss("source_doc_digest_mismatch", "stale", "真源文档 id/doc_digest 与 package pin 不符"))
    pblocks = [(b["id"], b["text"], b["digest"]) for b in pkg["blocks"]]
    ablocks = [(b["id"], b["text"], b["digest"]) for b in doc["blocks"]]
    if pblocks != ablocks:
        stale.append(_iss("source_block_mismatch", "stale", "真源文档 blocks 与 package blocks 不一致（块被改/增删/重排）"))
    return doc, stale


# ---------------------------------------------------------------- 包
def _inspect_package_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    obj, issues = _raw_obj(raw, MAX_PACKAGE_BYTES, "审阅包 package.json")
    if obj is None:
        return None, issues
    if isinstance(obj, dict):
        if obj.get("readonly") is not True:
            issues.append(_iss("readonly_invalid", "invalid", "readonly 必须为 true（审阅包永远只读）", "readonly"))
        if obj.get("source_editable") is not False:
            issues.append(_iss("source_editable_invalid", "invalid", "source_editable 必须为 false（审阅包不是可编辑真源）", "source_editable"))
    issues = issues + _schema_check("package", obj)
    if issues:
        return obj, issues
    seen: set = set()
    for i, blk in enumerate(obj["blocks"]):
        base = "blocks/%d" % i
        if blk["id"] in seen:
            issues.append(_iss("block_id_duplicate", "invalid", "块 id 重复：%s" % blk["id"], base + "/id"))
        seen.add(blk["id"])
        if block_digest(blk["id"], blk["text"]) != blk["digest"]:
            issues.append(_iss("block_digest_mismatch", "invalid", "块 %s 的 digest 与 {id,text} 摘要不符" % blk["id"], base + "/digest"))
    if obj["id"] != package_id_for(obj["doc_id"], obj["doc_digest"]):
        issues.append(_iss("package_id_mismatch", "invalid", "包 id 与派生 id（doc_id+doc_digest）不符", "id"))
    if _digest_obj(_without(obj, "pack_digest")) != obj["pack_digest"]:
        issues.append(_iss("pack_digest_mismatch", "invalid", "pack_digest 与包内容（去 pack_digest）摘要不符", "pack_digest"))
    return obj, issues


def _view_issues(pkg_dir: Path, pkg: dict) -> list[dict]:
    path = pkg_dir / "index.html"
    if not path.is_file():
        return [_iss("view_missing", "invalid", "只读视图 index.html 缺失")]
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [_iss("view_unreadable", "invalid", "只读视图不可读：%s" % exc)]
    expected = render_html(pkg).encode("utf-8")
    if raw != expected:
        return [_iss("view_mismatch", "invalid", "index.html 与按 package 重渲染的只读视图字节不符（视图被改）")]
    return []


def _resolve_package(rootp: Path, target: Any) -> Path:
    if not isinstance(target, str) or not target.strip():
        _err("NF-RVP-001", "PACKAGE 不能为空", path="$.package")
    t = target.strip()
    if PACKAGE_ID_RE.fullmatch(t):
        return rootp / PACKAGES_DIR / t / "package.json"
    p = Path(t)
    if not p.is_absolute() and not p.exists():
        alt = rootp / t
        if alt.exists():
            p = alt
    if p.is_dir():
        p = p / "package.json"
    return p


def _rel_path(rootp: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(rootp.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _load_package(rootp: Path, target: Any, *, check_view: bool = True, check_source: bool = True) -> tuple[Path, dict]:
    pfile = _resolve_package(rootp, target)
    raw = _read_file(pfile, "审阅包 package.json")
    pkg, invalid = _inspect_package_raw(raw)
    if invalid:
        _err("NF-RVP-003", "审阅包完整性无效（tamper）：[%s] %s" % (invalid[0]["code"], invalid[0]["message"]), path=str(pfile))
    assert pkg is not None
    if check_view:
        vi = _view_issues(pfile.parent, pkg)
        if vi:
            _err("NF-RVP-003", "审阅包只读视图无效（tamper）：[%s] %s" % (vi[0]["code"], vi[0]["message"]), path=str(pfile.parent / "index.html"))
    if check_source:
        _, si = _source_issues(rootp, pkg)
        if si:
            _err("NF-RVP-004", "审阅包已 stale（源或包已变）：[%s] %s" % (si[0]["code"], si[0]["message"]), path=str(pfile))
    return pfile, pkg


# ---------------------------------------------------------------- 回传 / 批注 / 锚点
def compute_anchor(annotation: dict, blocks_by_id: dict) -> dict:
    aid = annotation["id"]
    bid = annotation["block_id"]
    quote = annotation["quote"]
    blk = blocks_by_id.get(bid)
    if blk is None:
        return {"annotation_id": aid, "block_id": bid, "block_digest": None, "quote": quote, "quote_digest": None,
                "offset": None, "status": "unresolved", "reason": "block_missing"}
    if blk["digest"] != annotation["block_digest"]:
        return {"annotation_id": aid, "block_id": bid, "block_digest": None, "quote": quote, "quote_digest": None,
                "offset": None, "status": "unresolved", "reason": "block_digest_mismatch"}
    idx = blk["text"].find(quote)
    if idx < 0:
        return {"annotation_id": aid, "block_id": bid, "block_digest": None, "quote": quote, "quote_digest": None,
                "offset": None, "status": "unresolved", "reason": "quote_mismatch"}
    return {"annotation_id": aid, "block_id": bid, "block_digest": blk["digest"], "quote": quote,
            "quote_digest": _text_digest(quote), "offset": idx, "occurrences": blk["text"].count(quote), "status": "resolved"}


def _inspect_return_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    obj, issues = _raw_obj(raw, MAX_RETURN_BYTES, "批注回传 annotations.json")
    if obj is None:
        return None, issues
    issues = issues + _schema_check("return", obj)
    if issues:
        return obj, issues
    if _digest_obj(_without(obj, "return_digest")) != obj["return_digest"]:
        issues.append(_iss("return_digest_mismatch", "invalid", "return_digest 与回传内容（去 return_digest）摘要不符", "return_digest"))
    pkg_id = obj["package_id"]
    seen: dict = {}
    for i, a in enumerate(obj["annotations"]):
        base = "annotations/%d" % i
        if a["package_id"] != pkg_id:
            issues.append(_iss("annotation_package_mismatch", "invalid", "批注 %s 的 package_id 与回传不一致" % a["id"], base + "/package_id"))
        if a["id"] in seen:
            if canonical_bytes(seen[a["id"]]) != canonical_bytes(a):
                issues.append(_iss("annotation_id_conflict", "invalid", "回传内 annotation id 重复且内容不同：%s" % a["id"], base + "/id"))
            else:
                issues.append(_iss("annotation_id_duplicate", "invalid", "回传内 annotation id 重复：%s" % a["id"], base + "/id"))
        else:
            seen[a["id"]] = a
    return obj, issues


def _inspect_import_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    obj, issues = _raw_obj(raw, MAX_IMPORT_BYTES, "导入记录 review-imports/*.json")
    if obj is None:
        return None, issues
    issues = issues + _schema_check("import", obj)
    if issues:
        return obj, issues
    if _digest_obj(_without(obj, "result_digest")) != obj["result_digest"]:
        issues.append(_iss("result_digest_mismatch", "invalid", "导入记录 result_digest 与内容摘要不符", "result_digest"))
    if obj["id"] != import_id_for(obj["package_id"], obj["pack_digest"], obj["return_digest"]):
        issues.append(_iss("import_id_mismatch", "invalid", "导入记录 id 与派生 id 不符", "id"))
    anns = obj["annotations"]
    anchors = obj["anchors"]
    if len(anns) != len(anchors):
        issues.append(_iss("anchors_count_mismatch", "invalid", "anchors 数量与 annotations 不一致", "anchors"))
    else:
        for i, (a, g) in enumerate(zip(anns, anchors)):
            base = "anchors/%d" % i
            if g["annotation_id"] != a["id"] or g["block_id"] != a["block_id"] or g["quote"] != a["quote"]:
                issues.append(_iss("anchors_annotation_mismatch", "invalid", "锚点 %d 与批注的 id/block_id/quote 不对应" % i, base))
            if g["status"] == "resolved":
                if g["block_digest"] != a["block_digest"]:
                    issues.append(_iss("anchors_annotation_mismatch", "invalid", "resolved 锚点 %d 的 block_digest 与批注不符" % i, base + "/block_digest"))
                if g["quote_digest"] != _text_digest(a["quote"]):
                    issues.append(_iss("anchor_quote_digest_mismatch", "invalid", "resolved 锚点 %d 的 quote_digest 与 quote 不符" % i, base + "/quote_digest"))
    resolved = sum(1 for g in anchors if g["status"] == "resolved")
    unresolved = sum(1 for g in anchors if g["status"] == "unresolved")
    cnt = obj["counts"]
    if cnt["annotations"] != len(anns) or cnt["resolved"] != resolved or cnt["unresolved"] != unresolved:
        issues.append(_iss("counts_mismatch", "invalid", "counts 与 anchors 实际状态不符", "counts"))
    return obj, issues


def _inspect_store_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    obj, issues = _raw_obj(raw, MAX_STORE_BYTES, "合并批注 store")
    if obj is None:
        return None, issues
    issues = issues + _schema_check("store", obj)
    if issues:
        return obj, issues
    if _digest_obj(_without(obj, "store_digest")) != obj["store_digest"]:
        issues.append(_iss("store_digest_mismatch", "invalid", "store_digest 与 store 内容（去 store_digest）摘要不符", "store_digest"))
    ids: dict = {}
    for i, rec in enumerate(obj["annotations"]):
        base = "annotations/%d" % i
        if rec["id"] in ids:
            issues.append(_iss("merged_id_duplicate", "invalid", "store 内合并批注 id 重复：%s" % rec["id"], base + "/id"))
        ids[rec["id"]] = rec
        if _digest_obj(_without(rec, "merge_digest")) != rec["merge_digest"]:
            issues.append(_iss("merge_digest_mismatch", "invalid", "合并记录 %s 的 merge_digest 与内容摘要不符" % rec["id"], base + "/merge_digest"))
        anc = rec["anchor"]
        if anc["block_id"] != rec["block_id"] or anc["block_digest"] != rec["block_digest"] or anc["quote_digest"] != rec["quote_digest"]:
            issues.append(_iss("merged_anchor_mismatch", "invalid", "合并记录 %s 的 anchor 与批注块/摘要 provenance 不一致" % rec["id"], base + "/anchor"))
        if rec["quote_digest"] != _text_digest(rec["quote"]):
            issues.append(_iss("quote_digest_mismatch", "invalid", "合并记录 %s 的 quote_digest 与 quote 不符" % rec["id"], base + "/quote_digest"))
        if rec["doc_id"] != obj["doc_id"]:
            issues.append(_iss("merged_doc_mismatch", "invalid", "合并记录 %s 的 doc_id 与 store 不一致" % rec["id"], base + "/doc_id"))
    hids: set = set()
    seen_merged: set = set()
    for i, h in enumerate(obj["history"]):
        base = "history/%d" % i
        if h["id"] in hids:
            issues.append(_iss("history_id_duplicate", "invalid", "history id 重复：%s" % h["id"], base + "/id"))
        hids.add(h["id"])
        if _digest_obj(_without(h, "history_digest")) != h["history_digest"]:
            issues.append(_iss("history_digest_mismatch", "invalid", "history[%d] 的 history_digest 与内容摘要不符" % i, base + "/history_digest"))
        for mid in h["merged"]:
            rec = ids.get(mid)
            if rec is None:
                issues.append(_iss("history_merged_unknown", "invalid", "history[%d] 引用的 merged 批注 %s 不在 store" % (i, mid), base + "/merged"))
            else:
                if rec["import_id"] != h["import_id"] or rec["merged_at"] != h["at"] or rec["merged_by"] != h["by"] or rec["merge_reason"] != h["reason"]:
                    issues.append(_iss("history_record_mismatch", "invalid", "history[%d] 与合并记录 %s 的 import/merged_at/merged_by/reason 不一致" % (i, mid), base))
            seen_merged.add(mid)
        for mid in h["already_merged"] + h["skipped_unresolved"]:
            if mid in h["merged"]:
                issues.append(_iss("history_partition_invalid", "invalid", "history[%d] 同一批注同时列入 merged 与 already/skipped" % i, base))
    for mid, rec in ids.items():
        if mid not in seen_merged:
            issues.append(_iss("merged_without_history", "invalid", "合并记录 %s 没有对应 history 条目" % mid, "annotations"))
        elif not any(h["import_id"] == rec["import_id"] and mid in h["merged"] for h in obj["history"]):
            issues.append(_iss("merged_without_history", "invalid", "合并记录 %s 的 import_id 无对应 history" % mid, "annotations"))
    return obj, issues


def _sidecar_inspect(pkg_dir: Path, pkg: dict) -> tuple[dict | None, list[dict]]:
    """检查包目录 sidecar annotations.json（若存在）。返回 (ret|None, issues)。"""
    path = pkg_dir / "annotations.json"
    if not path.exists():
        return None, []
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, [_iss("return_unreadable", "invalid", "sidecar annotations.json 不可读：%s" % exc)]
    ret, issues = _inspect_return_raw(raw)
    if issues:
        return ret, issues
    assert ret is not None
    if ret["package_id"] != pkg["id"] or ret["doc_id"] != pkg["doc_id"] or ret["doc_digest"] != pkg["doc_digest"]:
        issues.append(_iss("return_package_mismatch", "invalid", "sidecar 的 package_id/doc_id/doc_digest 与当前包不符"))
    elif ret["pack_digest"] != pkg["pack_digest"]:
        issues.append(_iss("package_changed", "stale", "sidecar 绑定的是旧 pack_digest，当前包在批注后变过"))
    return ret, issues


# ---------------------------------------------------------------- 只读视图
def render_text(pkg: dict, blocks: list[dict] | None = None, *, state: str = "current") -> str:
    use = blocks if blocks is not None else pkg["blocks"]
    lines = [
        "只读审阅包 · READONLY · 不可编辑真源（readonly=true, source_editable=false）",
        "标题: " + pkg["title"],
        "包 id: " + pkg["id"] + "  状态: " + state,
        "doc id: " + pkg["doc_id"] + "  created_at: " + pkg["created_at"] + "  by: " + pkg["by"],
        "doc_digest: " + pkg["doc_digest"],
        "pack_digest: " + pkg["pack_digest"],
        "块数: " + str(len(pkg["blocks"])) + "  本视图只读：不会修改真源文档或审阅包；批注只写 sidecar annotations.json",
    ]
    for blk in use:
        lines.append("")
        lines.append("=== 块 " + blk["id"] + "  block_digest=" + blk["digest"] + " ===")
        lines.append(blk["text"])
    return NL.join(lines) + NL


def render_html(pkg: dict) -> str:
    esc = html.escape
    title = esc(pkg["title"], quote=True)
    parts: list[str] = []
    a = parts.append
    a("<!doctype html>")
    a('<html lang="zh-CN">')
    a("<head>")
    a('<meta charset="utf-8">')
    a('<meta name="viewport" content="width=device-width, initial-scale=1">')
    a('<meta name="nf-review-package" content="' + esc(pkg["id"], quote=True) + '">')
    a("<title>只读审阅包 · " + title + "</title>")
    a("<style>")
    a(":root{color-scheme:light dark}body{margin:0;padding:24px;font-family:system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;line-height:1.65;max-width:920px;margin-inline:auto;background:#f6f7f9;color:#1c2330}")
    a(".banner{background:#fff3cd;border:2px solid #c58a00;border-radius:10px;padding:14px 18px;margin-bottom:20px}")
    a(".badge{display:inline-block;font-weight:700;letter-spacing:.04em;color:#7a4d00;margin:0 0 6px}")
    a("h1{font-size:1.5rem;margin:.2rem 0}.meta{margin:.4rem 0 0;font-size:.9rem}")
    a(".block{background:#fff;border:1px solid #d5dae2;border-radius:10px;padding:14px 18px;margin:14px 0}")
    a(".block h2{font-size:.85rem;margin:0 0 8px;color:#4a5568;font-family:ui-monospace,Consolas,monospace;word-break:break-all}")
    a(".block .text{white-space:pre-wrap;word-break:break-word;margin:0;font-size:1rem}")
    a("code{font-family:ui-monospace,Consolas,monospace;font-size:.86em;background:#eef1f5;border-radius:4px;padding:1px 4px}")
    a(".howto{margin-top:22px;background:#eef4ff;border:1px solid #b9cdf2;border-radius:10px;padding:12px 16px;font-size:.92rem}")
    a("footer{margin-top:22px;font-size:.8rem;color:#5b6576;word-break:break-all}")
    a("@media (prefers-color-scheme:dark){body{background:#12161d;color:#e6e9ef}.block{background:#1b212b;border-color:#333d4d}.block h2{color:#9fb0c7}.banner{background:#3b2f12;border-color:#c58a00;color:#ffe8a8}.badge{color:#ffd76a}code{background:#263041}.howto{background:#182640;border-color:#315183}}")
    a("</style>")
    a("</head>")
    a("<body>")
    a('<header class="banner">')
    a('<p class="badge">只读审阅包 · READONLY · 不可编辑真源（readonly=true · source_editable=false）</p>')
    a("<h1>" + title + "</h1>")
    a('<p class="meta">这是 <code>nf-review-package/1</code> 的只读审阅视图，可直接用浏览器打开，无需安装应用。它不是可编辑真源；导出、批注、导入、合并都不会修改真源文档字节。</p>')
    a("</header>")
    a("<main>")
    for blk in pkg["blocks"]:
        a('<section class="block" id="block-' + esc(blk["id"], quote=True) + '" data-block-id="' + esc(blk["id"], quote=True) + '" data-block-digest="' + blk["digest"] + '">')
        a("<h2>块 " + esc(blk["id"]) + " · block_digest=" + blk["digest"] + "</h2>")
        a('<p class="text">' + esc(blk["text"]) + "</p>")
        a("</section>")
    a('<details class="howto"><summary>如何批注并回传（annotate → import → merge）</summary>')
    a("<p>用任意文本编辑器或随包说明的方式在包目录旁生成 <code>annotations.json</code>（sidecar），不会改本只读视图或 <code>package.json</code>。推荐用纯 Python CLI：<code>nf review-pack annotate &lt;包目录或 rvp_id&gt; --block &lt;块id&gt; --quote &lt;块内原文子串&gt; --comment &lt;意见&gt; --by &lt;你的名字&gt;</code>。</p>")
    a("<p>把生成的 <code>annotations.json</code> 交回文档负责人；负责人执行 <code>nf review-pack import &lt;包&gt; --return annotations.json</code> 校验包摘要与只读标记并把每条批注按 block_id + block_digest + quote 定位到原块（resolved 带 offset/quote_digest）；<code>nf review-pack merge &lt;import_id&gt; --confirm --by human:&lt;负责人&gt; --reason &lt;原因&gt;</code> 才会把 resolved 批注合并进独立批注 store。unresolved/被篡改/过期一律不静默合并。</p>")
    a("</details>")
    a("</main>")
    a("<footer>")
    a("<p>doc_id: <code>" + esc(pkg["doc_id"]) + "</code> · doc_digest: <code>" + pkg["doc_digest"] + "</code></p>")
    a("<p>package id: <code>" + pkg["id"] + "</code> · pack_digest: <code>" + pkg["pack_digest"] + "</code></p>")
    a("<p>created_at: " + esc(pkg["created_at"]) + " · by: " + esc(pkg["by"]) + " · blocks: " + str(len(pkg["blocks"])) + "</p>")
    a("</footer>")
    a("</body>")
    a("</html>")
    return NL.join(parts) + NL


# ---------------------------------------------------------------- export / show / read
def export_doc(root: Any, doc_target: Any, *, at: Any = None, by: Any = None) -> dict:
    rootp = Path(root)
    path = _resolve_doc_path(rootp, doc_target)
    raw = _read_file(path, "真源文档")
    doc, issues = _inspect_doc_raw(raw)
    if issues:
        _err("NF-RVP-001", "真源文档非法（零写）：[%s] %s" % (issues[0]["code"], issues[0]["message"]), path=str(path))
    assert doc is not None
    atv = _norm_at(at)
    byv = _norm_by(by, default="cli")
    blocks = [{"id": b["id"], "text": b["text"], "digest": b["digest"]} for b in doc["blocks"]]
    pkg = {
        "schema": PACKAGE_SCHEMA,
        "id": package_id_for(doc["id"], doc["doc_digest"]),
        "title": doc["title"],
        "doc_id": doc["id"],
        "doc_digest": doc["doc_digest"],
        "readonly": True,
        "source_editable": False,
        "blocks": blocks,
        "source": {"path": _source_rel(rootp, path), "file_sha256": sha256_hex(raw)},
        "created_at": atv,
        "by": byv,
    }
    pkg["pack_digest"] = _digest_obj(pkg)
    pdir = rootp / PACKAGES_DIR / pkg["id"]
    pfile = pdir / "package.json"
    already = pfile.exists()
    if already:
        pfile, existing = _load_package(rootp, str(pfile), check_view=True, check_source=True)
        pdir = pfile.parent
        if existing["doc_digest"] != doc["doc_digest"] or existing["doc_id"] != doc["id"]:
            _err("NF-RVP-003", "同包 id 的既有 package 与当前真源不一致（tamper）", path=str(pfile))
        pkg = existing
        changed = written = False
    else:
        html_raw = render_html(pkg).encode("utf-8")
        try:
            pdir.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(pdir / "index.html", html_raw)
            write_bytes_atomic(pfile, canonical_bytes(pkg) + NLB)
        except OSError as exc:
            _err("NF-RVP-001", "写入审阅包失败：%s" % exc, path=str(pdir))
        changed = written = True
    try:
        after = path.read_bytes()
    except OSError:
        _err("NF-RVP-004", "导出后真源文档不可读（stale）", path=str(path))
    if after != raw:
        _err("NF-RVP-004", "导出过程中真源文档字节发生变化（stale）", path=str(path))
    pkg_raw = pfile.read_bytes()
    html_file = pdir / "index.html"
    res = {
        "schema": EXPORT_SCHEMA, "action": "export",
        "package_id": pkg["id"], "doc_id": pkg["doc_id"], "doc_digest": pkg["doc_digest"], "pack_digest": pkg["pack_digest"],
        "package_path": _rel_path(rootp, pfile), "html_path": _rel_path(rootp, html_file),
        "blocks_count": len(pkg["blocks"]),
        "source": {"path": pkg["source"]["path"], "file_sha256": pkg["source"]["file_sha256"], "bytes": len(raw), "unchanged": True},
        "created_at": pkg["created_at"], "by": pkg["by"],
        "changed": changed, "written": written, "already": already,
        "package_sha256": sha256_hex(pkg_raw), "html_sha256": sha256_hex(html_file.read_bytes()),
    }
    res["result_digest"] = _digest_obj(res)
    return res


def show_package(root: Any, target: Any, *, trusted_public_keys: Any = None) -> dict:
    rootp = Path(root)
    pfile, pkg = _load_package(rootp, target, check_view=True, check_source=False)
    issues: list = []
    _, si = _source_issues(rootp, pkg)
    issues += si
    ret, ris = _sidecar_inspect(pfile.parent, pkg)
    issues += ris
    sig_rel = _rel_path(rootp, pfile.parent / "package.json.sig")
    sig_check = sidecar_signature_check(pfile.parent / "package.json.sig", pfile.read_bytes(),
                                         "nf.review-package/1", trusted_public_keys, path_label=sig_rel)
    if sig_check is not None:
        for i in sig_check.get("issues", []):
            issues.append(_iss(i["code"], "invalid", i["message"], sig_rel))
    invalid = [i for i in issues if i["kind"] == "invalid"]
    if invalid:
        _err("NF-RVP-003", "审阅包/批注 sidecar 完整性无效（tamper）：[%s] %s" % (invalid[0]["code"], invalid[0]["message"]), path=str(pfile))
    side = pfile.parent / "annotations.json"
    side_state = "absent" if not side.exists() else ("invalid" if any(i["kind"] == "invalid" for i in ris) else ("stale" if ris else "current"))
    res = {
        "schema": SHOW_SCHEMA, "action": "show", "package_id": pkg["id"],
        "state": "stale" if issues else "current",
        "package": pkg, "issues": issues,
        "sidecar": {"present": bool(ret is not None or side.exists()),
                    "annotations_count": len(ret["annotations"]) if ret is not None and not ris else 0,
                    "return_digest": ret["return_digest"] if ret is not None and not ris else None,
                    "state": side_state},
    }
    if sig_check is not None:
        res["signature_check"] = sig_check
    res["show_digest"] = _digest_obj(res)
    return res


def read_package(root: Any, target: Any, *, block_id: Any = None, fmt: Any = "text") -> dict:
    rootp = Path(root)
    if fmt not in ("text", "html"):
        _err("NF-RVP-001", "--format 必须是 text|html", path="$.format")
    pfile, pkg = _load_package(rootp, target, check_view=True, check_source=False)
    _, si = _source_issues(rootp, pkg)
    state = "stale" if si else "current"
    if fmt == "html":
        if block_id is not None:
            _err("NF-RVP-001", "--format html 展示整份只读视图，不能与 --block 同用", path="$.block")
        blocks = list(pkg["blocks"])
        text = render_html(pkg)
    else:
        if block_id is not None:
            if not isinstance(block_id, str) or not BLOCK_ID_RE.fullmatch(block_id):
                _err("NF-RVP-001", "--block 非法块 id：%r" % (block_id,), path="$.block")
            found = [b for b in pkg["blocks"] if b["id"] == block_id]
            if not found:
                _err("NF-RVP-002", "包内不存在块：%s" % block_id, path="$.block")
            blocks = found
        else:
            blocks = list(pkg["blocks"])
        text = render_text(pkg, blocks, state=state)
    res = {"schema": READ_SCHEMA, "action": "read", "package_id": pkg["id"], "format": fmt, "state": state,
           "title": pkg["title"], "blocks": blocks, "text": text, "readonly": True, "source_editable": False,
           "issues": si}
    res["read_digest"] = _digest_obj(res)
    return res


# ---------------------------------------------------------------- annotate / import / merge
def annotate(root: Any, target: Any, *, block_id: Any, quote: Any, comment: Any, by: Any, at: Any = None, ann_id: Any = None) -> dict:
    rootp = Path(root)
    pfile, pkg = _load_package(rootp, target, check_view=True, check_source=False)
    if not isinstance(block_id, str) or not BLOCK_ID_RE.fullmatch(block_id):
        _err("NF-RVP-001", "--block 非法块 id：%r" % (block_id,), path="$.block")
    block = next((b for b in pkg["blocks"] if b["id"] == block_id), None)
    if block is None:
        _err("NF-RVP-002", "包里不存在块 %s（不能批注不存在的块）" % block_id, path="$.block")
    if not isinstance(quote, str) or not _clean_text(quote, 1, MAX_QUOTE, multiline=True):
        _err("NF-RVP-001", "--quote 必须是 1..%d 字符的块内原文子串（无非法控制字符）" % MAX_QUOTE, path="$.quote")
    if quote not in block["text"]:
        _err("NF-RVP-001", "--quote 不在块 %s 的文本中（无法精确锚定）" % block_id, path="$.quote")
    if not isinstance(comment, str) or not _clean_text(comment, 1, MAX_COMMENT, multiline=True) or not comment.strip():
        _err("NF-RVP-001", "--comment 必须是 1..%d 字符的非空意见（含非空白字符、无非法控制字符）" % MAX_COMMENT, path="$.comment")
    byv = _norm_by(by, required=True)
    atv = _norm_at(at)
    ann = {"id": "", "package_id": pkg["id"], "block_id": block_id, "block_digest": block["digest"], "quote": quote,
           "comment": comment, "by": byv, "at": atv}
    if ann_id is None:
        ann["id"] = annotation_id_for(ann)
    else:
        if not isinstance(ann_id, str) or not ANNOTATION_ID_RE.fullmatch(ann_id):
            _err("NF-RVP-001", "--id 必须是 rva_ 开头的合法 annotation id", path="$.id")
        ann["id"] = ann_id
    side = pfile.parent / "annotations.json"
    if side.exists():
        try:
            raw = side.read_bytes()
        except OSError as exc:
            _err("NF-RVP-002", "sidecar annotations.json 不可读：%s" % exc, path=str(side))
        ret, issues = _inspect_return_raw(raw)
        if issues:
            if any(i["code"].startswith("annotation_id_") for i in issues):
                _err("NF-RVP-005", "sidecar 回传内 annotation id 重复/冲突：%s" % issues[0]["message"], path=str(side))
            _err("NF-RVP-003", "sidecar annotations.json 完整性无效（tamper）：[%s] %s" % (issues[0]["code"], issues[0]["message"]), path=str(side))
        assert ret is not None
        if ret["package_id"] != pkg["id"] or ret["doc_id"] != pkg["doc_id"] or ret["doc_digest"] != pkg["doc_digest"]:
            _err("NF-RVP-003", "sidecar 属于其他审阅包（package_id/doc_id/doc_digest 不符）", path=str(side))
        if ret["pack_digest"] != pkg["pack_digest"]:
            _err("NF-RVP-004", "审阅包已变（stale）：sidecar 绑定的 pack_digest 与当前包不符；请对当前包重新 annotate", path=str(side))
    else:
        ret = {"schema": RETURN_SCHEMA, "package_id": pkg["id"], "pack_digest": pkg["pack_digest"],
               "doc_id": pkg["doc_id"], "doc_digest": pkg["doc_digest"], "annotations": []}
    existing = next((a for a in ret["annotations"] if a["id"] == ann["id"]), None)
    if existing is not None:
        if canonical_bytes(existing) != canonical_bytes(ann):
            _err("NF-RVP-005", "同 annotation id 异内容冲突：%s（零写）" % ann["id"], path=str(side))
        already, changed, written = True, False, False
    else:
        ret = dict(ret)
        ret["annotations"] = list(ret["annotations"]) + [ann]
        ret["return_digest"] = _digest_obj(_without(ret, "return_digest"))
        try:
            write_bytes_atomic(side, canonical_bytes(ret) + NLB)
        except OSError as exc:
            _err("NF-RVP-001", "写入 sidecar annotations.json 失败：%s" % exc, path=str(side))
        already, changed, written = False, True, True
    res = {"schema": ANNOTATE_SCHEMA, "action": "annotate", "package_id": pkg["id"], "annotation_id": ann["id"],
           "annotation": ann, "return_path": _rel_path(rootp, side), "annotations_count": len(ret["annotations"]),
           "changed": changed, "written": written, "already": already, "return_digest": ret["return_digest"]}
    res["result_digest"] = _digest_obj(res)
    return res


def import_return(root: Any, target: Any, *, return_file: Any = None, at: Any = None) -> dict:
    rootp = Path(root)
    pfile, pkg = _load_package(rootp, target, check_view=True, check_source=True)
    if return_file is not None:
        rpath = Path(str(return_file))
        if not rpath.is_absolute() and not rpath.exists():
            alt = rootp / str(return_file)
            if alt.exists():
                rpath = alt
    else:
        rpath = pfile.parent / "annotations.json"
    raw = _read_file(rpath, "批注回传 annotations.json")
    ret, issues = _inspect_return_raw(raw)
    if issues:
        if any(i["code"].startswith("annotation_id_") for i in issues):
            _err("NF-RVP-005", "回传内 annotation id 重复/冲突：%s" % issues[0]["message"], path=str(rpath))
        _err("NF-RVP-003", "批注回传完整性无效（tamper）：[%s] %s" % (issues[0]["code"], issues[0]["message"]), path=str(rpath))
    assert ret is not None
    if ret["package_id"] != pkg["id"] or ret["doc_id"] != pkg["doc_id"] or ret["doc_digest"] != pkg["doc_digest"]:
        _err("NF-RVP-003", "回传绑定到其他审阅包（package_id/doc_id/doc_digest 不符）：%s" % ret["package_id"], path=str(rpath))
    if ret["pack_digest"] != pkg["pack_digest"]:
        _err("NF-RVP-004", "审阅包已变（stale）：回传绑定的 pack_digest 与当前包不符", path=str(rpath))
    atv = _norm_at(at)
    blocks_by_id = {b["id"]: b for b in pkg["blocks"]}
    anchors = [compute_anchor(a, blocks_by_id) for a in ret["annotations"]]
    resolved = sum(1 for g in anchors if g["status"] == "resolved")
    unresolved = len(anchors) - resolved
    imp = {"schema": IMPORT_SCHEMA, "id": import_id_for(pkg["id"], pkg["pack_digest"], ret["return_digest"]),
           "package_id": pkg["id"], "pack_digest": pkg["pack_digest"], "doc_id": pkg["doc_id"], "doc_digest": pkg["doc_digest"],
           "return_digest": ret["return_digest"], "imported_at": atv,
           "annotations": copy.deepcopy(ret["annotations"]), "anchors": anchors,
           "counts": {"annotations": len(anchors), "resolved": resolved, "unresolved": unresolved},
           "already": False, "written": True}
    imp["result_digest"] = _digest_obj(imp)
    ipath = rootp / IMPORTS_DIR / (imp["id"] + ".json")
    if ipath.exists():
        try:
            iraw = ipath.read_bytes()
        except OSError as exc:
            _err("NF-RVP-002", "既有导入记录不可读：%s" % exc, path=str(ipath))
        existing, iissues = _inspect_import_raw(iraw)
        if iissues:
            _err("NF-RVP-003", "既有导入记录完整性无效（tamper）：[%s] %s" % (iissues[0]["code"], iissues[0]["message"]), path=str(ipath))
        assert existing is not None
        keys = ("package_id", "pack_digest", "doc_id", "doc_digest", "return_digest", "annotations", "anchors", "counts")
        if canonical_bytes({k: existing[k] for k in keys}) != canonical_bytes({k: imp[k] for k in keys}):
            _err("NF-RVP-005", "同 import id 异内容冲突：%s（零写）" % imp["id"], path=str(ipath))
        res = copy.deepcopy(existing)
        res["already"] = True
        res["written"] = False
        res.pop("result_digest", None)
        res["result_digest"] = _digest_obj(res)
        return res
    try:
        write_bytes_atomic(ipath, canonical_bytes(imp) + NLB)
    except OSError as exc:
        _err("NF-RVP-001", "写入导入记录失败：%s" % exc, path=str(ipath))
    return imp


_MERGE_CONTENT_KEYS = ("package_id", "pack_digest", "doc_id", "doc_digest", "block_id", "block_digest", "quote", "quote_digest", "comment", "by", "at", "anchor")


def _merge_content(rec: dict) -> dict:
    return {k: rec[k] for k in _MERGE_CONTENT_KEYS}


def _merged_record(a: dict, anchor: dict, imp: dict, pkg: dict, atv: str, byv: str, rv: str) -> dict:
    rec = {"id": a["id"], "package_id": a["package_id"], "pack_digest": imp["pack_digest"], "doc_id": pkg["doc_id"], "doc_digest": pkg["doc_digest"],
           "block_id": a["block_id"], "block_digest": a["block_digest"], "quote": a["quote"], "quote_digest": _text_digest(a["quote"]),
           "comment": a["comment"], "by": a["by"], "at": a["at"], "status": "merged",
           "anchor": {"block_id": anchor["block_id"], "offset": anchor["offset"], "block_digest": anchor["block_digest"],
                      "quote_digest": anchor["quote_digest"], "occurrences": anchor["occurrences"], "status": "resolved"},
           "import_id": imp["id"], "return_digest": imp["return_digest"],
           "merged_at": atv, "merged_by": byv, "merge_reason": rv}
    rec["merge_digest"] = _digest_obj(rec)
    return rec


def merge_import(root: Any, import_ref: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    if confirm is not True:
        _err("NF-RVP-006", "merge 必须显式 --confirm（零写）", path="$.confirm")
    byv = _norm_human_by(by)
    if not isinstance(reason, str) or not _clean_text(reason.strip(), 1, MAX_REASON, multiline=True):
        _err("NF-RVP-006", "merge 必须提供非空 --reason（1..%d 字符）" % MAX_REASON, path="$.reason")
    rv = reason.strip()
    rootp = Path(root)
    atv = _norm_at(at)
    if IMPORT_ID_RE.fullmatch(str(import_ref)):
        ipath = rootp / IMPORTS_DIR / (str(import_ref) + ".json")
    else:
        ipath = Path(str(import_ref))
        if not ipath.is_absolute() and not ipath.exists():
            alt = rootp / str(import_ref)
            if alt.exists():
                ipath = alt
    iraw = _read_file(ipath, "导入记录")
    imp, iissues = _inspect_import_raw(iraw)
    if iissues:
        _err("NF-RVP-003", "导入记录完整性无效（tamper）：[%s] %s" % (iissues[0]["code"], iissues[0]["message"]), path=str(ipath))
    assert imp is not None
    pfile, pkg = _load_package(rootp, imp["package_id"], check_view=True, check_source=True)
    if imp["pack_digest"] != pkg["pack_digest"]:
        _err("NF-RVP-004", "导入记录绑定的包已变（stale）：pack_digest 与当前包不符", path=str(ipath))
    if imp["doc_id"] != pkg["doc_id"] or imp["doc_digest"] != pkg["doc_digest"]:
        _err("NF-RVP-003", "导入记录的 doc_id/doc_digest 与当前包不一致（tamper）", path=str(ipath))
    blocks_by_id = {b["id"]: b for b in pkg["blocks"]}
    anchors_now = [compute_anchor(a, blocks_by_id) for a in imp["annotations"]]
    if canonical_bytes(anchors_now) != canonical_bytes(imp["anchors"]):
        _err("NF-RVP-003", "导入记录的 anchors 与按当前包复算的锚点不一致（tamper）", path=str(ipath))
    ann_by_id = {a["id"]: a for a in imp["annotations"]}
    resolved = [(ann_by_id[g["annotation_id"]], g) for g in imp["anchors"] if g["status"] == "resolved"]
    unresolved = [g for g in imp["anchors"] if g["status"] == "unresolved"]
    spath = rootp / ANNOTATIONS_DIR / (imp["doc_id"] + ".json")
    if spath.exists():
        try:
            sraw = spath.read_bytes()
        except OSError as exc:
            _err("NF-RVP-002", "合并批注 store 不可读：%s" % exc, path=str(spath))
        store, sissues = _inspect_store_raw(sraw)
        if sissues:
            _err("NF-RVP-003", "合并批注 store 完整性无效（tamper）：[%s] %s" % (sissues[0]["code"], sissues[0]["message"]), path=str(spath))
        assert store is not None
        if store["doc_id"] != imp["doc_id"]:
            _err("NF-RVP-003", "store 文件 doc_id 与导入记录不一致", path=str(spath))
    else:
        store = {"schema": STORE_SCHEMA, "doc_id": imp["doc_id"], "annotations": [], "history": []}
    existing = {rec["id"]: rec for rec in store["annotations"]}
    new_records: list = []
    new_ids: list = []
    already_ids: list = []
    for a, anchor in resolved:
        rec = _merged_record(a, anchor, imp, pkg, atv, byv, rv)
        ex = existing.get(a["id"])
        if ex is not None:
            if canonical_bytes(_merge_content(ex)) != canonical_bytes(_merge_content(rec)):
                _err("NF-RVP-005", "同 annotation id 异内容冲突：%s 已在 store 中且内容不同（零写）" % a["id"], path=str(spath))
            already_ids.append(a["id"])
        else:
            new_records.append(rec)
            new_ids.append(a["id"])
    changed = bool(new_records)
    if changed:
        store = copy.deepcopy(store)
        store["annotations"] = sorted(list(store["annotations"]) + new_records, key=lambda r: r["id"])
        hist = {"id": "rvm_" + _digest_obj({"import_id": imp["id"], "merged": new_ids, "at": atv})[:16],
                "import_id": imp["id"], "package_id": imp["package_id"], "return_digest": imp["return_digest"],
                "at": atv, "by": byv, "reason": rv, "merged": new_ids, "already_merged": already_ids,
                "skipped_unresolved": [g["annotation_id"] for g in unresolved]}
        hist["history_digest"] = _digest_obj(hist)
        store["history"].append(hist)
        store.pop("store_digest", None)
        store["store_digest"] = _digest_obj(store)
        try:
            write_bytes_atomic(spath, canonical_bytes(store) + NLB)
        except OSError as exc:
            _err("NF-RVP-001", "写入合并批注 store 失败：%s" % exc, path=str(spath))
        store_digest = store["store_digest"]
    else:
        store_digest = store.get("store_digest") if spath.exists() else None
    skipped = [{"annotation_id": g["annotation_id"], "block_id": g["block_id"], "reason": g["reason"]} for g in unresolved]
    all_ids = sorted(a["id"] for a, _ in resolved)
    mdigest = _digest_obj({"import_id": imp["id"], "package_id": imp["package_id"], "store_digest": store_digest, "merged_ids": all_ids})
    res = {"schema": MERGE_SCHEMA, "action": "merge", "import_id": imp["id"], "package_id": imp["package_id"], "doc_id": imp["doc_id"],
           "store_path": ("review-annotations/" + imp["doc_id"] + ".json") if store_digest is not None else None,
           "changed": changed, "written": changed, "already": not changed,
           "merged": new_ids, "already_merged": already_ids, "skipped_unresolved": skipped,
           "counts": {"annotations": len(imp["annotations"]), "resolved": len(resolved), "unresolved": len(unresolved),
                      "merged": len(new_ids), "already_merged": len(already_ids), "merged_total": len(store["annotations"])},
           "merged_at": atv, "merge_by": byv, "reason": rv,
           "store_digest": store_digest, "merge_digest": mdigest}
    res["result_digest"] = _digest_obj(res)
    return res


# ---------------------------------------------------------------- list
def list_packs(root: Any) -> dict:
    rootp = Path(root)
    packages: list = []
    invalid_pkgs: list = []
    imports_out: list = []
    stores_out: list = []
    pkg_state_by_id: dict = {}
    pkg_digest_by_id: dict = {}
    pdir_root = rootp / PACKAGES_DIR
    if pdir_root.is_dir():
        for pdir in sorted(p for p in pdir_root.iterdir() if p.is_dir()):
            pfile = pdir / "package.json"
            rel = _rel_path(rootp, pfile)
            if not pfile.is_file():
                invalid_pkgs.append({"path": rel, "code": "package_missing", "message": "缺少 package.json"})
                pkg_state_by_id[pdir.name] = "invalid"
                continue
            try:
                raw = pfile.read_bytes()
            except OSError as exc:
                invalid_pkgs.append({"path": rel, "code": "package_unreadable", "message": str(exc)})
                pkg_state_by_id[pdir.name] = "invalid"
                continue
            pkg, invalid = _inspect_package_raw(raw)
            issues = list(invalid)
            sidecar_count = 0
            if not invalid and pkg is not None:
                issues += _view_issues(pdir, pkg)
                _, si = _source_issues(rootp, pkg)
                issues += si
                ret, ris = _sidecar_inspect(pdir, pkg)
                issues += ris
                if ret is not None and not ris:
                    sidecar_count = len(ret["annotations"])
            bad = [i for i in issues if i["kind"] == "invalid"]
            if bad or pkg is None:
                first = (bad or issues or [_iss("package_invalid", "invalid", "包无效")])[0]
                invalid_pkgs.append({"path": rel, "code": first["code"], "message": first["message"]})
                pkg_state_by_id[pdir.name] = "invalid"
                continue
            state = "stale" if issues else "current"
            pkg_state_by_id[pkg["id"]] = state
            pkg_digest_by_id[pkg["id"]] = pkg["pack_digest"]
            packages.append({"id": pkg["id"], "doc_id": pkg["doc_id"], "title": pkg["title"], "doc_digest": pkg["doc_digest"],
                             "pack_digest": pkg["pack_digest"], "blocks_count": len(pkg["blocks"]), "created_at": pkg["created_at"],
                             "by": pkg["by"], "state": state, "sidecar_annotations": sidecar_count})
    idir = rootp / IMPORTS_DIR
    if idir.is_dir():
        for f in sorted(idir.glob("*.json")):
            entry = {"id": f.stem, "package_id": "", "annotations": 0, "resolved": 0, "unresolved": 0, "imported_at": None, "state": "invalid"}
            try:
                raw = f.read_bytes()
            except OSError:
                imports_out.append(entry)
                continue
            obj, iis = _inspect_import_raw(raw)
            if iis or obj is None:
                imports_out.append(entry)
                continue
            pstate = pkg_state_by_id.get(obj["package_id"])
            if pstate == "invalid":
                state = "invalid"
            elif pstate == "current" and pkg_digest_by_id.get(obj["package_id"]) == obj["pack_digest"]:
                state = "current"
            else:
                state = "stale"
            imports_out.append({"id": obj["id"], "package_id": obj["package_id"], "annotations": obj["counts"]["annotations"],
                                "resolved": obj["counts"]["resolved"], "unresolved": obj["counts"]["unresolved"],
                                "imported_at": obj["imported_at"], "state": state})
    adir = rootp / ANNOTATIONS_DIR
    if adir.is_dir():
        for f in sorted(adir.glob("*.json")):
            entry = {"doc_id": f.stem, "annotations": 0, "store_digest": None, "state": "invalid"}
            try:
                raw = f.read_bytes()
            except OSError:
                stores_out.append(entry)
                continue
            obj, sis = _inspect_store_raw(raw)
            if sis or obj is None:
                stores_out.append(entry)
                continue
            state = "current"
            for rec in obj["annotations"]:
                pstate = pkg_state_by_id.get(rec["package_id"])
                if pstate == "invalid":
                    state = "invalid"
                    break
                if pstate != "current" or pkg_digest_by_id.get(rec["package_id"]) != rec["pack_digest"]:
                    state = "stale"
            stores_out.append({"doc_id": obj["doc_id"], "annotations": len(obj["annotations"]), "store_digest": obj["store_digest"], "state": state})
    counts = {"packages": len(packages),
              "current": sum(1 for p in packages if p["state"] == "current"),
              "stale": sum(1 for p in packages if p["state"] == "stale"),
              "invalid_packages": len(invalid_pkgs),
              "imports": len(imports_out), "stores": len(stores_out),
              "merged_annotations": sum(s["annotations"] for s in stores_out),
              "sidecar_annotations": sum(p["sidecar_annotations"] for p in packages)}
    res = {"schema": LIST_SCHEMA, "packages": packages, "invalid_packages": invalid_pkgs, "imports": imports_out,
           "stores": stores_out, "counts": counts}
    res["list_digest"] = _digest_obj(res)
    return res


# ---------------------------------------------------------------- verify
def verify(root: Any, target: Any = None, expect_digest: Any = None, *, trusted_public_keys: Any = None) -> dict:
    rootp = Path(root)
    expect = _norm_expect(expect_digest)
    scope_kind = "root"
    scope_target = None
    target_pkg_file = None
    target_imp_id = None
    if target is not None:
        t = str(target)
        if IMPORT_ID_RE.fullmatch(t):
            scope_kind = "import"
            scope_target = t
            target_imp_id = t
            if not (rootp / IMPORTS_DIR / (t + ".json")).is_file():
                _err("NF-RVP-002", "未找到导入记录：%s" % t, path=str(rootp / IMPORTS_DIR / (t + ".json")))
        else:
            pfile = _resolve_package(rootp, t)
            if not pfile.is_file():
                _err("NF-RVP-002", "未找到审阅包：%s" % t, path=str(pfile))
            scope_kind = "package"
            scope_target = t
            target_pkg_file = pfile

    pkg_records: list = []
    pkg_by_id: dict = {}
    pdir_root = rootp / PACKAGES_DIR
    if pdir_root.is_dir():
        for pdir in sorted(p for p in pdir_root.iterdir() if p.is_dir()):
            pfile = pdir / "package.json"
            rel = _rel_path(rootp, pfile)
            pis: list = []
            pkg = None
            raw = None
            sig_check: dict | None = None
            if not pfile.is_file():
                pis = [_iss("package_missing", "invalid", "缺少 package.json", rel)]
            else:
                try:
                    raw = pfile.read_bytes()
                except OSError as exc:
                    pis = [_iss("package_unreadable", "invalid", "不可读：%s" % exc, rel)]
            if raw is not None:
                pkg, invalid = _inspect_package_raw(raw)
                pis = [dict(i, path=rel) for i in invalid]
                if not invalid and pkg is not None:
                    for i in _view_issues(pdir, pkg):
                        pis.append(dict(i, path=_rel_path(rootp, pdir / "index.html")))
                    _, si = _source_issues(rootp, pkg)
                    pis += si
                    ret, ris = _sidecar_inspect(pdir, pkg)
                    for i in ris:
                        pis.append(dict(i, path=_rel_path(rootp, pdir / "annotations.json")))
                sig_rel = _rel_path(rootp, pdir / "package.json.sig")
                sig_check = sidecar_signature_check(pdir / "package.json.sig", raw, "nf.review-package/1",
                                                     trusted_public_keys, path_label=sig_rel)
                if sig_check is not None:
                    for i in sig_check.get("issues", []):
                        pis.append(_iss(i["code"], "invalid", i["message"], sig_rel))
            state = "invalid" if any(i["kind"] == "invalid" for i in pis) else ("stale" if pis else "current")
            pid = pkg["id"] if isinstance(pkg, dict) and isinstance(pkg.get("id"), str) else pdir.name
            pdig = pkg.get("pack_digest") if isinstance(pkg, dict) and isinstance(pkg.get("pack_digest"), str) else None
            rec = {"id": pid, "state": state, "pack_digest": pdig, "pkg": pkg, "dir": pdir, "issues": pis}
            if sig_check is not None:
                rec["signature_check"] = sig_check
            pkg_records.append(rec)
            if pkg is not None and not any(i["kind"] == "invalid" for i in pis):
                pkg_by_id[pid] = rec

    import_records: list = []
    idir = rootp / IMPORTS_DIR
    if idir.is_dir():
        for f in sorted(idir.glob("*.json")):
            rel = _rel_path(rootp, f)
            iis: list = []
            imp = None
            try:
                raw = f.read_bytes()
            except OSError as exc:
                iis = [_iss("import_unreadable", "invalid", "不可读：%s" % exc, rel)]
            else:
                imp, invalid = _inspect_import_raw(raw)
                iis = [dict(i, path=rel) for i in invalid]
                if not invalid and imp is not None:
                    prec = pkg_by_id.get(imp["package_id"])
                    if prec is None:
                        if any(r["id"] == imp["package_id"] for r in pkg_records):
                            iis.append(_iss("import_package_invalid", "invalid", "导入记录引用的审阅包完整性无效", rel))
                        else:
                            iis.append(_iss("package_missing", "stale", "导入记录引用的审阅包不存在：%s" % imp["package_id"], rel))
                    else:
                        blocks_by_id = {b["id"]: b for b in prec["pkg"]["blocks"]}
                        again = [compute_anchor(a, blocks_by_id) for a in imp["annotations"]]
                        if canonical_bytes(again) != canonical_bytes(imp["anchors"]):
                            iis.append(_iss("anchors_mismatch", "invalid", "import anchors 与按当前包复算的锚点不一致", rel))
                        if prec["pack_digest"] != imp["pack_digest"]:
                            iis.append(_iss("package_changed", "stale", "导入记录的 pack_digest 与当前包不符（包已变）", rel))
                        elif prec["state"] == "stale":
                            iis.append(_iss("package_stale", "stale", "导入记录引用的审阅包已 stale（源已变）", rel))
            state = "invalid" if any(i["kind"] == "invalid" for i in iis) else ("stale" if iis else "current")
            counts_i = imp.get("counts") if isinstance(imp, dict) and isinstance(imp.get("counts"), dict) else {"annotations": 0, "resolved": 0, "unresolved": 0}
            rec_i = {"id": imp["id"] if isinstance(imp, dict) and isinstance(imp.get("id"), str) else f.stem,
                     "file": f.stem,
                     "package_id": imp.get("package_id") if isinstance(imp, dict) and isinstance(imp.get("package_id"), str) else "",
                     "doc_id": imp.get("doc_id") if isinstance(imp, dict) and isinstance(imp.get("doc_id"), str) else "",
                     "imported_at": imp.get("imported_at") if isinstance(imp, dict) and isinstance(imp.get("imported_at"), str) else None,
                     "counts": counts_i, "state": state, "issues": iis}
            import_records.append(rec_i)

    store_records: list = []
    adir = rootp / ANNOTATIONS_DIR
    if adir.is_dir():
        for f in sorted(adir.glob("*.json")):
            rel = _rel_path(rootp, f)
            sis: list = []
            store = None
            try:
                raw = f.read_bytes()
            except OSError as exc:
                sis = [_iss("store_unreadable", "invalid", "不可读：%s" % exc, rel)]
            else:
                store, invalid = _inspect_store_raw(raw)
                sis = [dict(i, path=rel) for i in invalid]
                if not invalid and store is not None:
                    for rec in store["annotations"]:
                        prec = pkg_by_id.get(rec["package_id"])
                        if prec is None:
                            if any(r["id"] == rec["package_id"] for r in pkg_records):
                                sis.append(_iss("store_package_invalid", "invalid", "合并记录 %s 引用的审阅包完整性无效" % rec["id"], rel))
                            else:
                                sis.append(_iss("package_missing", "stale", "合并记录 %s 引用的审阅包不存在：%s" % (rec["id"], rec["package_id"]), rel))
                            continue
                        if prec["pack_digest"] != rec["pack_digest"] or prec["pkg"]["doc_digest"] != rec["doc_digest"]:
                            sis.append(_iss("package_changed", "stale", "合并记录 %s 的 pack_digest/doc_digest 与当前包不符（包已变）" % rec["id"], rel))
                            continue
                        blocks_by_id = {b["id"]: b for b in prec["pkg"]["blocks"]}
                        now = compute_anchor(rec, blocks_by_id)
                        if now["status"] != "resolved" or rec["anchor"]["offset"] != now.get("offset") or rec["anchor"]["occurrences"] != now.get("occurrences"):
                            sis.append(_iss("merged_anchor_mismatch", "invalid", "合并记录 %s 的 anchor 与按当前包 quote 复算结果不一致" % rec["id"], rel))
                        if prec["state"] == "stale":
                            sis.append(_iss("package_stale", "stale", "合并记录 %s 引用的审阅包已 stale（源已变）" % rec["id"], rel))
            state_s = "invalid" if any(i["kind"] == "invalid" for i in sis) else ("stale" if sis else "current")
            store_records.append({"doc_id": store["doc_id"] if isinstance(store, dict) and isinstance(store.get("doc_id"), str) else f.stem,
                                  "state": state_s,
                                  "annotations": len(store["annotations"]) if isinstance(store, dict) and isinstance(store.get("annotations"), list) else 0,
                                  "store_digest": store.get("store_digest") if isinstance(store, dict) and isinstance(store.get("store_digest"), str) else None,
                                  "issues": sis})

    if scope_kind == "package":
        sel_pkgs = [r for r in pkg_records if (r["dir"] / "package.json").resolve() == target_pkg_file.resolve()]
        sel_id = sel_pkgs[0]["id"] if sel_pkgs else ""
        sel_doc = sel_pkgs[0]["pkg"].get("doc_id") if sel_pkgs and isinstance(sel_pkgs[0]["pkg"], dict) else None
        sel_imps = [r for r in import_records if r["package_id"] == sel_id]
        sel_stores = [r for r in store_records if sel_doc is not None and r["doc_id"] == sel_doc]
    elif scope_kind == "import":
        sel_imps = [r for r in import_records if r["id"] == target_imp_id or r["file"] == target_imp_id]
        sel_ids = {r["package_id"] for r in sel_imps if r["package_id"]}
        sel_docs = {r["doc_id"] for r in sel_imps if r["doc_id"]}
        sel_pkgs = [r for r in pkg_records if r["id"] in sel_ids]
        sel_stores = [r for r in store_records if r["doc_id"] in sel_docs]
    else:
        sel_pkgs, sel_imps, sel_stores = pkg_records, import_records, store_records

    all_issues: list = []
    for r in sel_pkgs + sel_imps + sel_stores:
        all_issues += r["issues"]
    invalid_n = sum(1 for i in all_issues if i["kind"] == "invalid")
    stale_n = sum(1 for i in all_issues if i["kind"] == "stale")
    inv = {"packages": sorted([{"id": r["id"], "pack_digest": r["pack_digest"]} for r in sel_pkgs], key=lambda x: x["id"]),
           "imports": sorted([{"id": r["id"]} for r in sel_imps], key=lambda x: x["id"]),
           "stores": sorted([{"doc_id": r["doc_id"], "store_digest": r["store_digest"]} for r in sel_stores], key=lambda x: x["doc_id"])}
    state_digest = _digest_obj(inv) if (sel_pkgs or sel_imps or sel_stores) else None
    if expect is not None and expect != state_digest:
        all_issues.append(_iss("expected_digest_mismatch", "stale", "--expect-digest 与当前 state_digest 不符", "$"))
        stale_n += 1
    state = "invalid" if invalid_n else ("stale" if stale_n else "current")
    counts = {
        "packages": len(sel_pkgs),
        "valid_packages": sum(1 for r in sel_pkgs if r["state"] == "current"),
        "stale_packages": sum(1 for r in sel_pkgs if r["state"] == "stale"),
        "invalid_packages": sum(1 for r in sel_pkgs if r["state"] == "invalid"),
        "imports": len(sel_imps),
        "valid_imports": sum(1 for r in sel_imps if r["state"] == "current"),
        "stale_imports": sum(1 for r in sel_imps if r["state"] == "stale"),
        "invalid_imports": sum(1 for r in sel_imps if r["state"] == "invalid"),
        "stores": len(sel_stores),
        "valid_stores": sum(1 for r in sel_stores if r["state"] == "current"),
        "stale_stores": sum(1 for r in sel_stores if r["state"] == "stale"),
        "invalid_stores": sum(1 for r in sel_stores if r["state"] == "invalid"),
        "issues": len(all_issues), "invalid": invalid_n, "stale": stale_n,
        "annotations_resolved": sum(int(r["counts"].get("resolved", 0)) for r in sel_imps),
        "annotations_unresolved": sum(int(r["counts"].get("unresolved", 0)) for r in sel_imps),
        "merged_annotations": sum(r["annotations"] for r in sel_stores),
    }
    pkg_summaries = []
    for r in sel_pkgs:
        ps = {"id": r["id"], "state": r["state"], "pack_digest": r["pack_digest"]}
        if r.get("signature_check") is not None:
            ps["signature_check"] = r["signature_check"]
        pkg_summaries.append(ps)
    report = {
        "schema": VERIFY_SCHEMA,
        "scope": {"kind": scope_kind, "target": scope_target},
        "state": state, "verified": state == "current", "counts": counts,
        "packages": pkg_summaries,
        "imports": [{"id": r["id"], "state": r["state"]} for r in sel_imps],
        "stores": [{"doc_id": r["doc_id"], "state": r["state"], "annotations": r["annotations"]} for r in sel_stores],
        "issues": all_issues, "state_digest": state_digest,
    }
    if len(sel_pkgs) == 1 and sel_pkgs[0].get("signature_check") is not None:
        report["signature_check"] = sel_pkgs[0]["signature_check"]
    report["result_digest"] = _digest_obj(report)
    if state == "invalid":
        _err("NF-RVP-003", "review-pack verify：完整性无效（invalid）%d 项，见 error.result.issues" % invalid_n, result=report)
    if state == "stale":
        _err("NF-RVP-004", "review-pack verify：已 stale（%d 项），见 error.result.issues" % stale_n, result=report)
    return report
