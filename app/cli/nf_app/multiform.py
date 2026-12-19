"""V7-36 多形互链（multiform bidirectional links）：源原文段落 unit ↔ 长文 long / 卡片 card / 问答 qa 形态项互链。

存储（root 下，自有 store，不读写其它 feature 的 store）：
- multiform-sources/<src_id>.json   nf-multiform-source/1（原文 paragraphs：unit 原文段落）
- multiform-items/<it_id>.json      nf-multiform-item/1（long|card|qa 形态项，projects 指向 unit）
- multiform-maps/<mfm_id>.json      nf-multiform-map/1（build 编译的只读投影快照：units/ref/items/graph/links/broken_links/map_digest）

只读命令 show/links/trace/graph/check/verify/list 不改任何文件；唯一写命令 build --confirm 只写 map 文件。
纯 Python CLI/模块；不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

SOURCE_SCHEMA = "nf-multiform-source/1"
ITEM_SCHEMA = "nf-multiform-item/1"
MAP_SCHEMA = "nf-multiform-map/1"
SHOW_SCHEMA = "nf-multiform-show/1"
LINKS_SCHEMA = "nf-multiform-links/1"
TRACE_SCHEMA = "nf-multiform-trace/1"
GRAPH_SCHEMA = "nf-multiform-graph/1"
CHECK_SCHEMA = "nf-multiform-check/1"
VERIFY_SCHEMA = "nf-multiform-verify/1"
LIST_SCHEMA = "nf-multiform-list/1"
BUILD_SCHEMA = "nf-multiform-build-result/1"

SOURCES_DIR = "multiform-sources"
ITEMS_DIR = "multiform-items"
MAPS_DIR = "multiform-maps"

FORMS = ("long", "card", "qa")
FORM_ORDER = {"long": 0, "card": 1, "qa": 2}

SRC_ID_RE = re.compile(r"^src_[a-z0-9][a-z0-9_-]{0,40}$")
UNIT_ID_RE = re.compile(r"^u[a-z0-9_][a-z0-9_-]{0,39}$")
ITEM_ID_RE = re.compile(r"^it_[a-z0-9][a-z0-9_-]{0,40}$")
MAP_ID_RE = re.compile(r"^mfm_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SOURCE_PATH_RE = re.compile(r"^multiform-sources/[a-z0-9][a-z0-9_.-]*\.json$")
POINTER_RE = re.compile(r"^/paragraphs/(0|[1-9][0-9]{0,2})/text$")

SOURCE_KEYS = {"schema", "id", "title", "paragraphs"}
PARA_KEYS = {"id", "text"}
ITEM_KEYS = {"schema", "id", "form", "title", "text", "question", "answer", "projects", "item_digest"}
LONG_KEYS = {"schema", "id", "form", "title", "text", "projects", "item_digest"}
QA_KEYS = {"schema", "id", "form", "question", "answer", "projects", "item_digest"}
REF_KEYS = {"path", "pointer", "quote", "digest"}
UNIT_KEYS = {"id", "paragraph", "ref"}
MAP_KEYS = {"schema", "id", "source_id", "title", "source_digest", "units", "items", "forms", "links", "graph",
            "broken_links", "affected_items", "map_digest"}
GRAPH_KEYS = {"nodes", "edges"}

MAX_UNITS = 300
MAX_ITEMS = 500
MAX_PROJECTS = 8
MAX_TITLE = 120
MAX_TEXT = 20000
MAX_QUESTION = 500
MAX_ANSWER = 4000
MAX_PARAGRAPH = 4000

BREAK_REASONS = ("source_missing", "digest_mismatch", "source_invalid_json", "pointer_unresolved", "quote_mismatch",
                 "unit_missing")
STALE_REASONS = ("items_added", "items_removed", "items_changed")
EDGE_KINDS = ("contains", "contained_by", "projects_form", "projected_from", "has_item", "in_form",
              "projected_to", "projects", "same_unit")
REVERSE_KIND = {"contains": "contained_by", "contained_by": "contains", "projects_form": "projected_from",
                "projected_from": "projects_form", "has_item": "in_form", "in_form": "has_item",
                "projected_to": "projects", "projects": "projected_to", "same_unit": "same_unit"}

CHECK_CHECKS = ["source-refs-resolve", "source-digest-match", "pointer-quote-match", "items-current",
                "projection-items-present", "no-orphan-items", "links-symmetric", "graph-reversible"]
VERIFY_CHECKS = ["map-closed", "map-digest", "map-id", "source-refs-resolve", "item-digests-match-store",
                 "graph-nodes-resolve", "graph-edges-reversible", "links-symmetric", "projections-complete",
                 "broken-links-empty"]


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-MFM-003", message="multiform 存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _dg(value: Any) -> str:
    return digest(value)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _valid_title(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TITLE and v == v.strip() and not any(c in v for c in "\r\n\t\x00")


def _valid_text(v: Any, mx: int = MAX_TEXT) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= mx and bool(v.strip()) and "\x00" not in v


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


# --------------------------------------------------------------------------- validation
def _validate_item_shape(it: Any, where: str) -> None:
    if not isinstance(it, dict):
        _err("NF-MFM-001", where + " 必须是 JSON 对象", path=where)
    form = it.get("form")
    if form not in FORMS:
        _err("NF-MFM-001", where + ".form 必须是 long|card|qa，实际 " + repr(form), path=where + "/form")
    expected = QA_KEYS if form == "qa" else LONG_KEYS
    if set(it) != expected:
        missing = sorted(expected - set(it))
        extra = sorted(set(it) - expected)
        _err("NF-MFM-001", where + " 字段集合非法（form=" + form + "）：缺 " + str(missing) + "，多 " + str(extra),
             path=where)
    if it["schema"] != ITEM_SCHEMA:
        _err("NF-MFM-001", where + ".schema 必须为 " + ITEM_SCHEMA, path=where + "/schema")
    if not isinstance(it["id"], str) or not ITEM_ID_RE.fullmatch(it["id"]):
        _err("NF-MFM-001", where + ".id 必须为 it_<小写标识符>", path=where + "/id")
    if form in ("long", "card"):
        if not _valid_title(it["title"]):
            _err("NF-MFM-001", where + ".title 必须是 1.." + str(MAX_TITLE) + " 字符单行非空文本",
                 path=where + "/title")
        if not _valid_text(it["text"], MAX_TEXT):
            _err("NF-MFM-001", where + ".text 必须是 1.." + str(MAX_TEXT) + " 字符非空文本（无 NUL）",
                 path=where + "/text")
    else:
        if not _valid_text(it["question"], MAX_QUESTION):
            _err("NF-MFM-001", where + ".question 必须是 1.." + str(MAX_QUESTION) + " 字符非空文本（无 NUL）",
                 path=where + "/question")
        if not _valid_text(it["answer"], MAX_ANSWER):
            _err("NF-MFM-001", where + ".answer 必须是 1.." + str(MAX_ANSWER) + " 字符非空文本（无 NUL）",
                 path=where + "/answer")
    projects = it["projects"]
    if not isinstance(projects, list) or not (1 <= len(projects) <= MAX_PROJECTS):
        _err("NF-MFM-001", where + ".projects 必须是 1.." + str(MAX_PROJECTS) + " 个 unit id 的数组",
             path=where + "/projects")
    seen: set[str] = set()
    for j, uid in enumerate(projects):
        if not isinstance(uid, str) or not UNIT_ID_RE.fullmatch(uid):
            _err("NF-MFM-001", where + ".projects[" + str(j) + "] 必须为 u<小写标识符>",
                 path=where + "/projects/" + str(j))
        if uid in seen:
            _err("NF-MFM-001", where + ".projects 不能有重复 unit：" + uid, path=where + "/projects/" + str(j))
        seen.add(uid)
    if not _hex64(it["item_digest"]):
        _err("NF-MFM-001", where + ".item_digest 必须为 64 位小写 hex", path=where + "/item_digest")


def _item_core(it: dict) -> dict:
    return {k: v for k, v in it.items() if k != "item_digest"}


def _validate_source_shape(doc: Any, where: str, expected_id: str | None = None) -> None:
    if not isinstance(doc, dict):
        _err("NF-MFM-001", where + " 顶层必须是 JSON 对象", path=where)
    if set(doc) != SOURCE_KEYS:
        missing = sorted(SOURCE_KEYS - set(doc))
        extra = sorted(set(doc) - SOURCE_KEYS)
        _err("NF-MFM-001", where + " 字段集合必须为 {schema,id,title,paragraphs}：缺 " + str(missing) + "，多 "
             + str(extra), path=where)
    if doc["schema"] != SOURCE_SCHEMA:
        _err("NF-MFM-001", where + ".schema 必须为 " + SOURCE_SCHEMA, path=where + "/schema")
    if not isinstance(doc["id"], str) or not SRC_ID_RE.fullmatch(doc["id"]):
        _err("NF-MFM-001", where + ".id 必须为 src_<小写标识符>", path=where + "/id")
    if expected_id is not None and doc["id"] != expected_id:
        _err("NF-MFM-001", where + ".id 与文件名不符：" + repr(doc["id"]) + " vs " + repr(expected_id),
             path=where + "/id")
    if not _valid_title(doc["title"]):
        _err("NF-MFM-001", where + ".title 必须是 1.." + str(MAX_TITLE) + " 字符单行非空文本", path=where + "/title")
    paras = doc["paragraphs"]
    if not isinstance(paras, list) or not (1 <= len(paras) <= MAX_UNITS):
        _err("NF-MFM-001", where + ".paragraphs 必须是 1.." + str(MAX_UNITS) + " 段数组", path=where + "/paragraphs")
    seen: set[str] = set()
    for i, pa in enumerate(paras):
        at = where + "/paragraphs/" + str(i)
        if not isinstance(pa, dict):
            _err("NF-MFM-001", at + " 必须是对象", path=at)
        if set(pa) != PARA_KEYS:
            _err("NF-MFM-001", at + " 字段集合必须为 {id,text}", path=at)
        if not isinstance(pa["id"], str) or not UNIT_ID_RE.fullmatch(pa["id"]):
            _err("NF-MFM-001", at + ".id 必须为 u<小写标识符>", path=at + "/id")
        if pa["id"] in seen:
            _err("NF-MFM-001", at + ".id 重复：" + pa["id"], path=at + "/id")
        seen.add(pa["id"])
        if not _valid_text(pa["text"], MAX_PARAGRAPH):
            _err("NF-MFM-001", at + ".text 必须是 1.." + str(MAX_PARAGRAPH) + " 字符非空原文（无 NUL）",
                 path=at + "/text")


# --------------------------------------------------------------------------- loaders
def _load_items_store(rootp: Path) -> list[dict]:
    """严格读取全部 multiform-items/*.json；坏 JSON/digest 不符→003，形状非法→001。"""
    out: list[dict] = []
    for p in _iter_dir_files(rootp / ITEMS_DIR):
        rel = ITEMS_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-MFM-002", "形态项无法读取：" + rel + "（" + str(exc)[:120] + "）", path=rel)
        try:
            it = loads_strict(raw)
        except Exception as exc:  # noqa: BLE001
            _tamper("形态项不是合法 UTF-8 JSON：" + rel + "（" + str(exc)[:140] + "）")
        _validate_item_shape(it, rel)
        if it["id"] != p.stem:
            _err("NF-MFM-001", rel + " 文件名与 id 不符：" + repr(it["id"]), path=rel + "/id")
        if _dg(_item_core(it)) != it["item_digest"]:
            _tamper("形态项 item_digest 复算不符（内容被改）：" + rel)
        out.append(it)
    if len(out) > MAX_ITEMS:
        _err("NF-MFM-001", "形态项过多（" + str(len(out)) + " > " + str(MAX_ITEMS) + "）")
    return out


def _load_items_lenient(rootp: Path) -> tuple[list[dict], list[dict]]:
    valid: list[dict] = []
    invalid: list[dict] = []
    for p in _iter_dir_files(rootp / ITEMS_DIR):
        rel = ITEMS_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
            it = loads_strict(raw)
            _validate_item_shape(it, rel)
            if it["id"] != p.stem:
                _err("NF-MFM-001", rel + " 文件名与 id 不符", path=rel + "/id")
            if _dg(_item_core(it)) != it["item_digest"]:
                _tamper("形态项 item_digest 复算不符：" + rel)
            valid.append(it)
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "message": exc.message or ""})
        except Exception as exc:  # noqa: BLE001
            invalid.append({"path": rel, "code": "NF-MFM-003", "message": "不是合法 JSON：" + str(exc)[:120]})
    return valid, invalid


def _load_source(rootp: Path, sid: Any) -> tuple[dict, bytes, str]:
    if not isinstance(sid, str) or not SRC_ID_RE.fullmatch(sid):
        _err("NF-MFM-001", "源 id 必须为 src_<小写标识符>，实际 " + repr(sid), path="$.source")
    rel = SOURCES_DIR + "/" + sid + ".json"
    p = rootp / rel
    if p.is_symlink() or not p.is_file():
        _err("NF-MFM-002", "源文档不存在：" + rel + "（先按 nf-multiform-source/1 放入 " + rel + "）", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-MFM-002", "源文档无法读取：" + rel + "（" + str(exc)[:120] + "）", path=rel)
    try:
        doc = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err("NF-MFM-001", "源文档不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + rel + "（" + str(exc)[:140] + "）",
             path=rel)
    _validate_source_shape(doc, rel, sid)
    return doc, raw, rel


def _load_sources_lenient(rootp: Path) -> tuple[list[dict], list[dict]]:
    valid: list[dict] = []
    invalid: list[dict] = []
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        rel = SOURCES_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
            doc = loads_strict(raw)
            _validate_source_shape(doc, rel, p.stem)
            valid.append({"id": doc["id"], "title": doc["title"], "paragraphs": len(doc["paragraphs"]),
                          "raw_digest": sha256_hex(raw), "path": rel})
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "message": exc.message or ""})
        except Exception as exc:  # noqa: BLE001
            invalid.append({"path": rel, "code": "NF-MFM-001", "message": "源文档不是合法 JSON：" + str(exc)[:120]})
    return valid, invalid


# --------------------------------------------------------------------------- pointer / source resolution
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


def _resolve_ref(rootp: Path, ref: dict) -> dict | None:
    """解析 unit.ref：path 真实文件字节 digest → JSON Pointer → quote 精确等于原文。None=ok。"""
    rel = ref["path"]
    p = rootp / rel
    try:
        if p.is_symlink() or not p.is_file():
            return {"reason": "source_missing", "actual_digest": None, "detail": "源文件不存在：" + rel}
        raw = p.read_bytes()
    except OSError as exc:
        return {"reason": "source_missing", "actual_digest": None, "detail": "源文件无法读取：" + str(exc)[:100]}
    actual = sha256_hex(raw)
    if actual != ref["digest"]:
        return {"reason": "digest_mismatch", "actual_digest": actual,
                "detail": "源文件原始字节 sha256=" + actual + " 与钉住摘要 " + ref["digest"] + " 不符"}
    try:
        doc = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        return {"reason": "source_invalid_json", "actual_digest": actual,
                "detail": "摘要一致但源文件不是合法 JSON：" + str(exc)[:110]}
    ok, node = _json_pointer_get(doc, ref["pointer"])
    if not ok:
        return {"reason": "pointer_unresolved", "actual_digest": actual, "detail": "JSON Pointer 无法解析：" + ref["pointer"]}
    if not isinstance(node, str):
        return {"reason": "pointer_unresolved", "actual_digest": actual, "detail": "JSON Pointer 目标不是字符串原文"}
    if node != ref["quote"]:
        return {"reason": "quote_mismatch", "actual_digest": actual, "detail": "解析到的原文与 quote 不一致"}
    return None


def _ref_view(uid: str, ref: dict, issue: dict | None) -> dict:
    return {"unit_id": uid, "path": ref["path"], "pointer": ref["pointer"], "quote": ref["quote"],
            "digest": ref["digest"], "status": "ok" if issue is None else "broken",
            "reason": None if issue is None else issue["reason"],
            "detail": None if issue is None else issue["detail"]}


def _unit_view(u: dict, issue: dict | None) -> dict:
    return {"id": u["id"], "paragraph": u["paragraph"], "ref": _ref_view(u["id"], u["ref"], issue)}


# --------------------------------------------------------------------------- projection graph
def _projection_parts(source_id: str, title: str, units: list[dict], items: list[dict]) -> tuple[dict, list[dict], dict]:
    """由 source/units/items 确定性构建 forms / links(same_unit 双向) / graph(nodes+edges 全部可逆)。"""
    ordered = sorted(items, key=lambda it: (FORM_ORDER[it["form"]], it["id"]))
    forms = {f: sorted(it["id"] for it in ordered if it["form"] == f) for f in FORMS}
    nodes: list[dict] = [{"id": source_id, "kind": "source", "title": title}]
    for u in units:
        nodes.append({"id": u["id"], "kind": "unit"})
    for f in FORMS:
        nodes.append({"id": "form:" + f, "kind": "form", "form": f, "count": len(forms[f])})
    for it in ordered:
        label = it["question"] if it["form"] == "qa" else it["title"]
        nodes.append({"id": it["id"], "kind": "item", "form": it["form"], "label": label})
    edges: list[dict] = []
    for u in units:
        uid = u["id"]
        edges.append({"from": source_id, "to": uid, "kind": "contains"})
        edges.append({"from": uid, "to": source_id, "kind": "contained_by"})
    for u in units:
        uid = u["id"]
        for f in FORMS:
            if any(it["form"] == f and uid in it["projects"] for it in ordered):
                edges.append({"from": uid, "to": "form:" + f, "kind": "projects_form", "form": f})
                edges.append({"from": "form:" + f, "to": uid, "kind": "projected_from", "form": f})
    for it in ordered:
        iid = it["id"]
        f = it["form"]
        edges.append({"from": "form:" + f, "to": iid, "kind": "has_item"})
        edges.append({"from": iid, "to": "form:" + f, "kind": "in_form"})
        for uid in it["projects"]:
            edges.append({"from": uid, "to": iid, "kind": "projected_to", "unit_id": uid})
            edges.append({"from": iid, "to": uid, "kind": "projects", "unit_id": uid})
    links: list[dict] = []
    for u in units:
        uid = u["id"]
        members = [it for it in ordered if uid in it["projects"]]
        for a in members:
            for b in members:
                if a["id"] == b["id"]:
                    continue
                cross = a["form"] != b["form"]
                edges.append({"from": a["id"], "to": b["id"], "kind": "same_unit", "unit_id": uid, "cross_form": cross})
                links.append({"from": a["id"], "to": b["id"], "unit_id": uid, "kind": "same_unit", "cross_form": cross})
    return forms, links, {"nodes": nodes, "edges": edges}


def _counts(m: dict) -> dict:
    return {"units": len(m["units"]), "items": len(m["items"]), "long": len(m["forms"]["long"]),
            "card": len(m["forms"]["card"]), "qa": len(m["forms"]["qa"]), "links": len(m["links"])}


def _compute_map_id(m: dict) -> str:
    body = {"schema": "nf-multiform-map-id/1", "source_id": m["source_id"], "source_digest": m["source_digest"],
            "units": m["units"],
            "items": [{k: v for k, v in it.items() if k != "source_refs"} for it in m["items"]]}
    return "mfm_" + _dg(body)[:16]


# --------------------------------------------------------------------------- map shape / integrity
def _check_map(m: Any, what: str) -> None:
    if not isinstance(m, dict):
        _tamper(what + " 顶层不是 JSON 对象")
    if set(m) != MAP_KEYS:
        _tamper(what + " 字段集合不是 nf-multiform-map/1（缺/多字段）")
    if m["schema"] != MAP_SCHEMA:
        _tamper(what + " schema 必须为 " + MAP_SCHEMA)
    if not isinstance(m["id"], str) or not MAP_ID_RE.fullmatch(m["id"]):
        _tamper(what + " id 非法（须 mfm_<16hex>）")
    if not isinstance(m["source_id"], str) or not SRC_ID_RE.fullmatch(m["source_id"]):
        _tamper(what + " source_id 非法")
    if not _valid_title(m["title"]):
        _tamper(what + " title 非法")
    if not _hex64(m["source_digest"]) or not _hex64(m["map_digest"]):
        _tamper(what + " source_digest/map_digest 必须为 64 位小写 hex")
    units = m["units"]
    if not isinstance(units, list) or not (1 <= len(units) <= MAX_UNITS):
        _tamper(what + " units 必须为 1.." + str(MAX_UNITS) + " 条数组")
    unit_by: dict[str, dict] = {}
    for i, u in enumerate(units):
        at = what + "/units/" + str(i)
        if not isinstance(u, dict) or set(u) != UNIT_KEYS:
            _tamper(at + " 字段集合必须为 {id,paragraph,ref}")
        if not isinstance(u["id"], str) or not UNIT_ID_RE.fullmatch(u["id"]) or u["id"] in unit_by:
            _tamper(at + " id 非法或重复")
        if not _valid_text(u["paragraph"], MAX_PARAGRAPH):
            _tamper(at + " paragraph 非法")
        r = u["ref"]
        if not isinstance(r, dict) or set(r) != REF_KEYS:
            _tamper(at + " ref 字段集合必须为 {path,pointer,quote,digest}")
        if not isinstance(r["path"], str) or not SOURCE_PATH_RE.fullmatch(r["path"]) or r["path"] != SOURCES_DIR + "/" + m["source_id"] + ".json":
            _tamper(at + " ref.path 必须为 " + SOURCES_DIR + "/" + m["source_id"] + ".json")
        if not isinstance(r["pointer"], str) or not POINTER_RE.fullmatch(r["pointer"]) or r["pointer"] != "/paragraphs/" + str(i) + "/text":
            _tamper(at + " ref.pointer 必须为 /paragraphs/" + str(i) + "/text")
        if r["quote"] != u["paragraph"]:
            _tamper(at + " ref.quote 必须等于 unit.paragraph（原文段落）")
        if not _hex64(r["digest"]) or r["digest"] != m["source_digest"]:
            _tamper(at + " ref.digest 必须等于 map.source_digest")
        unit_by[u["id"]] = u
    items = m["items"]
    if not isinstance(items, list) or not (1 <= len(items) <= MAX_ITEMS):
        _tamper(what + " items 必须为 1.." + str(MAX_ITEMS) + " 条数组")
    seen: set[str] = set()
    ordered_cores: list[dict] = []
    for i, it in enumerate(items):
        at = what + "/items/" + str(i)
        if not isinstance(it, dict) or "source_refs" not in it:
            _tamper(at + " 缺少 source_refs（不是编译后的投影项）")
        core = {k: v for k, v in it.items() if k != "source_refs"}
        try:
            _validate_item_shape(core, at)
        except AppError as exc:
            _tamper(at + " 形态项非法：" + (exc.message or ""))
        if core["id"] in seen:
            _tamper(at + " 形态项 id 重复：" + core["id"])
        seen.add(core["id"])
        if _dg(_item_core(core)) != core["item_digest"]:
            _tamper(at + " item_digest 复算不符")
        expected_refs = []
        for uid in core["projects"]:
            if uid not in unit_by:
                _tamper(at + " 投影至 map 中不存在的 unit：" + uid)
            expected_refs.append({"unit_id": uid, **unit_by[uid]["ref"]})
        if it["source_refs"] != expected_refs:
            _tamper(at + " source_refs 与 units 的 ref 不一致（来源被改）")
        ordered_cores.append(core)
    want_order = sorted(ordered_cores, key=lambda x: (FORM_ORDER[x["form"]], x["id"]))
    if [it["id"] for it in items] != [it["id"] for it in want_order]:
        _tamper(what + " items 顺序非法（须按 form long<card<qa、id 升序）")
    forms, links, graph = _projection_parts(m["source_id"], m["title"], units, items)
    if m["forms"] != forms:
        _tamper(what + " forms 投影与 items 不一致")
    if m["links"] != links:
        _tamper(what + " links 与 units/items 同 unit 对称链接不一致（缺项/单向/伪造）")
    if not isinstance(m["graph"], dict) or set(m["graph"]) != GRAPH_KEYS or m["graph"] != graph:
        _tamper(what + " graph.nodes/edges 与 units/items 投影不一致（缺边/缺节点/不可逆）")
    if m["broken_links"] != [] or m["affected_items"] != []:
        _tamper(what + " 存档 map 的 broken_links/affected_items 必须为空数组（断链由只读检查实时给出）")
    if _compute_map_id(m) != m["id"]:
        _tamper(what + " map id 与 units/items/source_digest 派生不符")
    if _dg({k: v for k, v in m.items() if k != "map_digest"}) != m["map_digest"]:
        _tamper(what + " map_digest 复算不符（map 内容被改）")


def _load_map(rootp: Path, map_id: str) -> dict:
    if not isinstance(map_id, str) or not MAP_ID_RE.fullmatch(map_id):
        _err("NF-MFM-001", "map id 必须为 mfm_<16hex>，实际 " + repr(map_id), path="$.map")
    rel = MAPS_DIR + "/" + map_id + ".json"
    p = rootp / rel
    if p.is_symlink() or not p.is_file():
        _err("NF-MFM-002", "map 不存在：" + map_id + "（先 nf multiform build <source> --confirm）", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-MFM-002", "map 无法读取：" + map_id + "（" + str(exc)[:120] + "）", path=rel)
    try:
        m = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper("map 不是合法 UTF-8 JSON：" + rel + "（" + str(exc)[:140] + "）")
    _check_map(m, rel)
    if m["id"] != map_id:
        _tamper("map 文件名与 id 不符：" + rel + " vs " + m["id"])
    return m


def _all_maps(rootp: Path) -> list[dict]:
    out: list[dict] = []
    for p in _iter_dir_files(rootp / MAPS_DIR):
        if not MAP_ID_RE.fullmatch(p.stem):
            _tamper(MAPS_DIR + "/" + p.name + " 文件名不是 mfm_<16hex>.json")
        out.append(_load_map(rootp, p.stem))
    return out


# --------------------------------------------------------------------------- live evaluation (broken / stale / current)
def _broken_unit_missing(uid: str, iid: str) -> dict:
    return {"reason": "unit_missing", "unit_id": uid, "item_id": iid, "path": None, "pointer": None, "quote": None,
            "expected_digest": None, "actual_digest": None, "affected_items": [iid],
            "message": "形态项 " + iid + " 投影的 unit " + uid + " 不在任何源文档的 paragraphs 中"}


def _evaluate(rootp: Path, m: dict, store: list[dict]) -> dict:
    broken: list[dict] = []
    issues: dict[str, dict | None] = {}
    for u in m["units"]:
        issue = _resolve_ref(rootp, u["ref"])
        issues[u["id"]] = issue
        if issue is None:
            continue
        r = u["ref"]
        aff = sorted({it["id"] for it in m["items"] if u["id"] in it["projects"]})
        if issue["reason"] == "source_missing":
            msg = "源文件缺失：" + r["path"] + "；unit " + u["id"] + " 的原文段无法解析（受影响形态项 " + str(len(aff)) + " 个）"
        elif issue["reason"] == "digest_mismatch":
            msg = "源文件字节已变（digest_mismatch）：" + r["path"] + "；unit " + u["id"] + " 的原文段摘要不符（受影响形态项 " + str(len(aff)) + " 个）"
        else:
            msg = "unit " + u["id"] + " 的 source_ref 无法解析（" + issue["reason"] + "）：" + issue["detail"]
        broken.append({"reason": issue["reason"], "unit_id": u["id"], "item_id": None, "path": r["path"],
                       "pointer": r["pointer"], "quote": r["quote"], "expected_digest": r["digest"],
                       "actual_digest": issue["actual_digest"], "affected_items": aff, "message": msg})
    stale_reasons: list[str] = []
    if not broken:
        saved = {it["id"]: it["item_digest"] for it in m["items"]}
        uids = {u["id"] for u in m["units"]}
        live = {it["id"]: it["item_digest"] for it in store if it["id"] in saved or (set(it["projects"]) & uids)}
        if sorted(set(live) - set(saved)):
            stale_reasons.append("items_added")
        if sorted(set(saved) - set(live)):
            stale_reasons.append("items_removed")
        if sorted(k for k in live if k in saved and live[k] != saved[k]):
            stale_reasons.append("items_changed")
    state = "broken" if broken else ("stale" if stale_reasons else "current")
    affected = sorted({i for b in broken for i in b["affected_items"]})
    return {"state": state, "broken_links": broken, "affected_items": affected, "stale_reasons": stale_reasons,
            "ref_issues": issues}


def _pick_map(rootp: Path, explicit: str | None, *, source_id: str | None = None, unit_id: str | None = None,
              item_id: str | None = None) -> tuple[dict, dict, list[dict]]:
    """选择 map：显式 --map 优先；否则在包含目标的候选里优先唯一 current，其次唯一候选；多候选歧义→001。"""
    store = _load_items_store(rootp)
    if explicit is not None:
        m = _load_map(rootp, explicit)
        ev = _evaluate(rootp, m, store)
        if unit_id is not None and unit_id not in {u["id"] for u in m["units"]}:
            _err("NF-MFM-002", "map " + m["id"] + " 中不存在 unit " + unit_id, path="$.target")
        if item_id is not None and item_id not in {it["id"] for it in m["items"]}:
            _err("NF-MFM-002", "map " + m["id"] + " 中不存在形态项 " + item_id, path="$.target")
        return m, ev, store
    maps = _all_maps(rootp)
    if not maps:
        _err("NF-MFM-002", "尚未 build 任何多形映射地图（先 nf multiform build <src_id> --confirm）")
    cand = maps
    if source_id is not None:
        cand = [m for m in cand if m["source_id"] == source_id]
    if unit_id is not None:
        cand = [m for m in cand if unit_id in {u["id"] for u in m["units"]}]
    if item_id is not None:
        cand = [m for m in cand if item_id in {it["id"] for it in m["items"]}]
    if not cand:
        _err("NF-MFM-002", "未找到包含目标的 map；请先 build 或检查目标 id", path="$.target")
    evals = [(m, _evaluate(rootp, m, store)) for m in cand]
    cur = [(m, e) for m, e in evals if e["state"] == "current"]
    if len(cur) == 1:
        return cur[0][0], cur[0][1], store
    if len(evals) == 1:
        return evals[0][0], evals[0][1], store
    _err("NF-MFM-001", "存在多个候选 map（" + ",".join(m["id"] for m, _ in evals) + "），请用 --map <mfm_...> 明确指定",
         path="$.map")


# --------------------------------------------------------------------------- views
def _item_view(it: dict, ev: dict, *, unit_id_for_ref: str | None = None, is_self: bool = False) -> dict:
    views = []
    reasons: list[str] = []
    for sr in it["source_refs"]:
        issue = ev["ref_issues"].get(sr["unit_id"])
        views.append(_ref_view(sr["unit_id"], sr, issue))
        if issue is not None:
            reasons.append(issue["reason"])
    choose = next((v for v in views if v["unit_id"] == unit_id_for_ref), views[0])
    return {"id": it["id"], "form": it["form"], "title": it.get("title"), "text": it.get("text"),
            "question": it.get("question"), "answer": it.get("answer"), "projects": list(it["projects"]),
            "item_digest": it["item_digest"], "is_self": bool(is_self), "source_ref": choose,
            "source_refs": views, "link_status": "broken" if reasons else "ok",
            "broken_reasons": sorted(set(reasons))}


def _edge_exists(graph: dict, frm: str, to: str, kind: str, unit_id: str | None = None) -> bool:
    for e in graph["edges"]:
        if e["from"] == frm and e["to"] == to and e["kind"] == kind and (unit_id is None or e.get("unit_id") == unit_id):
            return True
    return False


# --------------------------------------------------------------------------- build
def _compile(rootp: Path, sid: Any) -> tuple[dict | None, list[dict]]:
    doc, raw, rel = _load_source(rootp, sid)
    raw_digest = sha256_hex(raw)
    units: list[dict] = []
    for i, pa in enumerate(doc["paragraphs"]):
        units.append({"id": pa["id"], "paragraph": pa["text"],
                      "ref": {"path": rel, "pointer": "/paragraphs/" + str(i) + "/text", "quote": pa["text"],
                              "digest": raw_digest}})
    store = _load_items_store(rootp)
    unit_by = {u["id"]: u for u in units}
    participating = [it for it in store if set(it["projects"]) & set(unit_by)]
    if not participating:
        _err("NF-MFM-001", "源 " + sid + " 没有可投影的形态项（multiform-items/*.json 中没有 projects 指向它的 units）",
             path="$.source")
    compiled: list[dict] = []
    broken: list[dict] = []
    for it in sorted(participating, key=lambda x: (FORM_ORDER[x["form"]], x["id"])):
        refs = []
        for uid in it["projects"]:
            if uid in unit_by:
                refs.append({"unit_id": uid, **copy.deepcopy(unit_by[uid]["ref"])})
            else:
                broken.append(_broken_unit_missing(uid, it["id"]))
        comp = copy.deepcopy(it)
        comp["source_refs"] = refs
        compiled.append(comp)
    if broken:
        broken.sort(key=lambda b: (b["item_id"] or "", b["unit_id"] or ""))
        return None, broken
    forms, links, graph = _projection_parts(sid, doc["title"], units, compiled)
    m = {"schema": MAP_SCHEMA, "id": "", "source_id": sid, "title": doc["title"], "source_digest": raw_digest,
         "units": units, "items": compiled, "forms": forms, "links": links, "graph": graph, "broken_links": [],
         "affected_items": [], "map_digest": ""}
    m["id"] = _compute_map_id(m)
    m["map_digest"] = _dg({k: v for k, v in m.items() if k != "map_digest"})
    return m, []


def _broken_check_result(broken: list[dict], *, maps: list[dict] | None = None) -> dict:
    affected = sorted({i for b in broken for i in b["affected_items"]})
    res: dict[str, Any] = {"schema": CHECK_SCHEMA, "ok": False, "state": "broken",
                           "scope": {"kind": "all", "map_id": None}, "maps": maps or [], "broken_links": broken,
                           "affected_items": affected, "stale_maps": [], "checks": list(CHECK_CHECKS)}
    res["check_digest"] = _dg(res)
    return res


def build(root: Any, source_id: Any, *, confirm: bool = False) -> dict:
    if not isinstance(source_id, str) or not SRC_ID_RE.fullmatch(source_id):
        _err("NF-MFM-001", "源 id 必须为 src_<小写标识符>，实际 " + repr(source_id), path="$.source")
    if not confirm:
        _err("NF-MFM-004", "build 会写 multiform-maps/<map_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    rootp = Path(root)
    m, broken = _compile(rootp, source_id)
    if m is None:
        res = _broken_check_result(broken)
        _err("NF-MFM-005", "build 拒绝：源/形态项投影不完整（broken_links=" + str(len(broken)) + "，受影响形态项 "
             + str(len(res["affected_items"])) + " 个）；零写", result=res)
    assert m is not None
    path = rootp / MAPS_DIR / (m["id"] + ".json")
    if path.is_symlink():
        _tamper("目标 map 路径是符号链接")
    idempotent = False
    if path.exists():
        existing = _load_map(rootp, m["id"])
        if existing == m:
            idempotent = True
        else:
            _tamper("map id 已存在但内容不同（异常碰撞/不覆盖）：" + m["id"])
    else:
        _atomic_write(path, _canonical_file_bytes(m))
    res: dict[str, Any] = {"schema": BUILD_SCHEMA, "action": "build", "map_id": m["id"], "source_id": source_id,
                           "idempotent": idempotent, "map_digest": m["map_digest"],
                           "path": MAPS_DIR + "/" + m["id"] + ".json", "counts": _counts(m)}
    res["result_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- show / links / trace / graph
def show(root: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    explicit = map_id if map_id is not None else None
    m, ev, _store = _pick_map(rootp, explicit)
    res: dict[str, Any] = {"schema": SHOW_SCHEMA, "map_id": m["id"], "source_id": m["source_id"], "title": m["title"],
                           "source_digest": m["source_digest"], "state": ev["state"],
                           "stale": ev["state"] == "stale", "stale_reasons": list(ev["stale_reasons"]),
                           "broken": ev["state"] == "broken", "broken_links": ev["broken_links"],
                           "affected_items": ev["affected_items"], "units": m["units"], "items": m["items"],
                           "forms": m["forms"], "links": m["links"], "graph": m["graph"], "counts": _counts(m),
                           "map_digest": m["map_digest"]}
    res["show_digest"] = _dg(res)
    return res


def links(root: Any, target: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    explicit = map_id if map_id is not None else None
    if not isinstance(target, str):
        _err("NF-MFM-001", "links 目标须为 unit id（u<...>）或形态项 id（it_<...>）", path="$.target")
    if UNIT_ID_RE.fullmatch(target):
        kind = "unit"
        m, ev, _store = _pick_map(rootp, explicit, unit_id=target)
        unit_by = {u["id"]: u for u in m["units"]}
        if target not in unit_by:
            _err("NF-MFM-002", "未知 unit：" + target, path="$.target")
        uv = _unit_view(unit_by[target], ev["ref_issues"].get(target))
        items = [it for it in m["items"] if target in it["projects"]]
        iviews = [_item_view(it, ev, unit_id_for_ref=target) for it in items]
        lks = [x for x in m["links"] if x["unit_id"] == target]
        unit_out: dict | None = uv
        item_out: dict | None = None
        units_out = [uv]
        neighbors = iviews
    elif ITEM_ID_RE.fullmatch(target):
        kind = "item"
        m, ev, _store = _pick_map(rootp, explicit, item_id=target)
        unit_by = {u["id"]: u for u in m["units"]}
        start = next((it for it in m["items"] if it["id"] == target), None)
        if start is None:
            _err("NF-MFM-002", "未知形态项：" + target, path="$.target")
        su = [uid for uid in start["projects"] if uid in unit_by]
        units_out = [_unit_view(unit_by[uid], ev["ref_issues"].get(uid)) for uid in su]
        items = [it for it in m["items"] if set(it["projects"]) & set(su)]
        iviews = [_item_view(it, ev, is_self=it["id"] == target) for it in items]
        item_out = next(v for v in iviews if v["id"] == target)
        unit_out = None
        lks = [x for x in m["links"] if x["unit_id"] in su and (x["from"] == target or x["to"] == target)]
        neighbors = [v for v in iviews if not v["is_self"]]
    else:
        _err("NF-MFM-001", "links 目标须为 unit id（u<...>）或形态项 id（it_<...>），实际 " + repr(target),
             path="$.target")
    counts = {f: sum(1 for v in iviews if v["form"] == f) for f in FORMS}
    counts["total"] = len(iviews)
    res: dict[str, Any] = {"schema": LINKS_SCHEMA, "map_id": m["id"], "target": target, "target_kind": kind,
                           "state": ev["state"], "unit": unit_out, "item": item_out, "units": units_out,
                           "items": iviews, "neighbors": neighbors, "links": lks, "counts": counts,
                           "broken_links": ev["broken_links"], "affected_items": ev["affected_items"]}
    res["links_digest"] = _dg(res)
    return res


def trace(root: Any, item_id: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    explicit = map_id if map_id is not None else None
    if not isinstance(item_id, str) or not ITEM_ID_RE.fullmatch(item_id):
        _err("NF-MFM-001", "trace 目标须为形态项 id（it_<...>），实际 " + repr(item_id), path="$.item")
    m, ev, _store = _pick_map(rootp, explicit, item_id=item_id)
    start = next((it for it in m["items"] if it["id"] == item_id), None)
    if start is None:
        _err("NF-MFM-002", "未知形态项：" + item_id, path="$.item")
    unit_by = {u["id"]: u for u in m["units"]}
    start_units = list(start["projects"])
    uvs = [_unit_view(unit_by[uid], ev["ref_issues"].get(uid)) for uid in start_units if uid in unit_by]
    all_items = [it for it in m["items"] if set(it["projects"]) & set(start_units)]
    start_view = _item_view(start, ev, is_self=True)
    other_views = [_item_view(it, ev) for it in all_items if it["id"] != item_id]
    groups = {f: sorted(v["id"] for v in other_views if v["form"] == f) for f in FORMS}
    steps: list[dict] = [{"step": "item", "item_id": item_id, "unit_id": None, "forms": None}]
    for uid in start_units:
        steps.append({"step": "unit", "item_id": None, "unit_id": uid, "forms": None})
    steps.append({"step": "other_forms", "item_id": None, "unit_id": None, "forms": copy.deepcopy(groups)})
    steps.append({"step": "return", "item_id": item_id, "unit_id": None, "forms": None})
    rpaths: list[dict] = []
    for v in other_views:
        for uid in sorted(start_units):
            if uid not in v["projects"]:
                continue
            fe = (_edge_exists(m["graph"], item_id, uid, "projects", uid)
                  and _edge_exists(m["graph"], uid, v["id"], "projected_to", uid)
                  and _edge_exists(m["graph"], v["id"], item_id, "same_unit", uid))
            re_ = (_edge_exists(m["graph"], item_id, v["id"], "same_unit", uid)
                   and _edge_exists(m["graph"], v["id"], uid, "projects", uid)
                   and _edge_exists(m["graph"], uid, item_id, "projected_to", uid))
            rpaths.append({"via_item": v["id"], "via_form": v["form"], "unit_id": uid,
                           "path": [item_id, uid, v["id"], item_id], "closed": bool(fe and re_),
                           "forward_edge": bool(fe), "reverse_edge": bool(re_)})
    res: dict[str, Any] = {"schema": TRACE_SCHEMA, "map_id": m["id"], "item_id": item_id, "state": ev["state"],
                           "start": start_view, "units": uvs, "other_items": other_views, "groups": groups,
                           "steps": steps, "return_paths": rpaths, "broken_links": ev["broken_links"],
                           "affected_items": ev["affected_items"]}
    res["trace_digest"] = _dg(res)
    return res


def graph(root: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    explicit = map_id if map_id is not None else None
    m, ev, _store = _pick_map(rootp, explicit)
    projections = []
    for u in m["units"]:
        uid = u["id"]
        projections.append({"unit_id": uid,
                            "forms": {f: sorted(it["id"] for it in m["items"] if it["form"] == f and uid in it["projects"]) for f in FORMS},
                            "item_ids": sorted(it["id"] for it in m["items"] if uid in it["projects"]),
                            "ref": _ref_view(uid, u["ref"], ev["ref_issues"].get(uid))})
    res: dict[str, Any] = {"schema": GRAPH_SCHEMA, "map_id": m["id"], "source_id": m["source_id"], "title": m["title"],
                           "state": ev["state"], "nodes": m["graph"]["nodes"], "edges": m["graph"]["edges"],
                           "projections": projections, "forms": m["forms"], "counts": _counts(m),
                           "broken_links": ev["broken_links"], "affected_items": ev["affected_items"]}
    res["graph_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- check / verify / list
def _orphan_broken(rootp: Path, store: list[dict], exclude_ids: set[str]) -> list[dict]:
    known: set[str] = set()
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        try:
            doc = loads_strict(p.read_bytes())
        except Exception:  # noqa: BLE001
            continue
        if isinstance(doc, dict) and isinstance(doc.get("paragraphs"), list):
            for pa in doc["paragraphs"]:
                if isinstance(pa, dict) and isinstance(pa.get("id"), str):
                    known.add(pa["id"])
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for it in store:
        if it["id"] in exclude_ids:
            continue
        for uid in it["projects"]:
            if uid not in known and (it["id"], uid) not in seen:
                seen.add((it["id"], uid))
                out.append(_broken_unit_missing(uid, it["id"]))
    return out


def check(root: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    store = _load_items_store(rootp)
    if map_id is not None:
        if not isinstance(map_id, str) or not MAP_ID_RE.fullmatch(map_id):
            _err("NF-MFM-001", "map id 必须为 mfm_<16hex>，实际 " + repr(map_id), path="$.map")
        m = _load_map(rootp, map_id)
        ev = _evaluate(rootp, m, store)
        entries = [{"map_id": m["id"], "source_id": m["source_id"], "state": ev["state"],
                    "stale": ev["state"] == "stale", "stale_reasons": list(ev["stale_reasons"]),
                    "broken_count": len(ev["broken_links"]), "superseded": False}]
        broken = list(ev["broken_links"])
        stale_maps = [m["id"]] if ev["state"] == "stale" else []
        scope = {"kind": "map", "map_id": m["id"]}
    else:
        maps = _all_maps(rootp)
        entries = []
        broken = []
        stale_maps = []
        evals = [(m, _evaluate(rootp, m, store)) for m in maps]
        current_sources = {m["source_id"] for m, ev in evals if ev["state"] == "current"}
        for m, ev in evals:
            superseded = ev["state"] == "stale" and m["source_id"] in current_sources
            entries.append({"map_id": m["id"], "source_id": m["source_id"], "state": ev["state"],
                            "stale": ev["state"] == "stale", "stale_reasons": list(ev["stale_reasons"]),
                            "broken_count": len(ev["broken_links"]), "superseded": superseded})
            broken.extend(ev["broken_links"])
            if ev["state"] == "stale" and not superseded:
                stale_maps.append(m["id"])
        mapped_ids = {it["id"] for m in maps for it in m["items"]}
        broken.extend(_orphan_broken(rootp, store, mapped_ids))
        scope = {"kind": "all", "map_id": None}
    affected = sorted({i for b in broken for i in b["affected_items"]})
    state = "broken" if broken else ("stale" if stale_maps else "current")
    res: dict[str, Any] = {"schema": CHECK_SCHEMA, "ok": state == "current", "state": state, "scope": scope,
                           "maps": entries, "broken_links": broken, "affected_items": affected,
                           "stale_maps": sorted(stale_maps), "checks": list(CHECK_CHECKS)}
    res["check_digest"] = _dg(res)
    if state == "broken":
        reasons = sorted({b["reason"] for b in broken})
        _err("NF-MFM-005", "multiform check 断链：broken_links=" + str(len(broken)) + "（" + ",".join(reasons)
             + "），受影响形态项 " + str(len(affected)) + " 个：" + ",".join(affected[:8])
             + ("…" if len(affected) > 8 else "") + "；恢复源文件或修复后重试", result=res)
    if state == "stale":
        _err("NF-MFM-006", "multiform check stale：map " + ",".join(sorted(stale_maps))
             + " 与当前 multiform-items 不一致；请 nf multiform build <src_id> --confirm 重新编译", result=res)
    return res


def verify(root: Any, map_id: Any = None) -> dict:
    rootp = Path(root)
    store = _load_items_store(rootp)
    if map_id is not None:
        if not isinstance(map_id, str) or not MAP_ID_RE.fullmatch(map_id):
            _err("NF-MFM-001", "map id 必须为 mfm_<16hex>，实际 " + repr(map_id), path="$.map")
        maps = [_load_map(rootp, map_id)]
        scope = {"kind": "map", "map_id": map_id}
    else:
        maps = _all_maps(rootp)
        scope = {"kind": "all", "map_id": None}
    evals = [(m, _evaluate(rootp, m, store)) for m in maps]
    broken: list[dict] = []
    stale_maps: list[str] = []
    for m, ev in evals:
        broken.extend(ev["broken_links"])
        if ev["state"] == "stale":
            stale_maps.append(m["id"])
    if map_id is None:
        mapped_ids = {it["id"] for m in maps for it in m["items"]}
        broken.extend(_orphan_broken(rootp, store, mapped_ids))
    affected = sorted({i for b in broken for i in b["affected_items"]})
    item_entries: list[dict] = []
    map_entries = [{"kind": "map", "id": m["id"], "digest": m["map_digest"], "state": ev["state"]} for m, ev in evals]
    src_entries: list[dict] = []
    seen_src: set[tuple[str, str]] = set()
    for m, ev in evals:
        broken_paths = {b["path"] for b in ev["broken_links"] if b["path"]}
        st = "broken" if (SOURCES_DIR + "/" + m["source_id"] + ".json") in broken_paths else "current"
        key = (m["source_id"], m["source_digest"])
        if key not in seen_src:
            seen_src.add(key)
            src_entries.append({"kind": "source", "id": m["source_id"], "digest": m["source_digest"], "state": st})
    if map_id is not None:
        m = maps[0]
        items_for_entries = m["items"]
        long_n, card_n, qa_n = len(m["forms"]["long"]), len(m["forms"]["card"]), len(m["forms"]["qa"])
        links_n = len(m["links"])
    else:
        items_for_entries = store
        long_n = sum(1 for it in store if it["form"] == "long")
        card_n = sum(1 for it in store if it["form"] == "card")
        qa_n = sum(1 for it in store if it["form"] == "qa")
        links_n = sum(len(m["links"]) for m in maps)
    for it in items_for_entries:
        item_entries.append({"kind": "item", "id": it["id"], "digest": it["item_digest"],
                             "state": "broken" if it["id"] in affected else "current"})
    counts = {"maps": len(maps), "sources": len(seen_src), "units": sum(len(m["units"]) for m in maps),
              "items": len(items_for_entries), "long": long_n, "card": card_n, "qa": qa_n, "links": links_n,
              "broken": len(broken), "stale": len(stale_maps), "invalid": 0}
    verified = (not broken) and (map_id is None or not stale_maps)
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": verified, "scope": scope, "counts": counts,
                           "items": map_entries + src_entries + item_entries, "checks": list(VERIFY_CHECKS),
                           "broken_links": broken, "affected_items": affected,
                           "stale_maps": sorted(stale_maps)}
    res["verify_digest"] = _dg(res)
    if broken:
        reasons = sorted({b["reason"] for b in broken})
        _err("NF-MFM-005", "multiform verify 失败：断链 broken_links=" + str(len(broken)) + "（" + ",".join(reasons)
             + "），受影响形态项 " + str(len(affected)) + " 个；源缺失/字节变更不会静默通过，恢复后重试", result=res)
    if map_id is not None and stale_maps:
        _err("NF-MFM-006", "multiform verify 目标 map " + map_id + " 已 stale（当前 multiform-items 与存档 map 不一致）；"
             "请 nf multiform build <src_id> --confirm 重新编译", result=res)
    return res


def list_multiform(root: Any) -> dict:
    rootp = Path(root)
    valid_items, invalid = _load_items_lenient(rootp)
    sources_out, src_invalid = _load_sources_lenient(rootp)
    invalid.extend(src_invalid)
    maps_out: list[dict] = []
    for p in _iter_dir_files(rootp / MAPS_DIR):
        rel = MAPS_DIR + "/" + p.name
        try:
            if not MAP_ID_RE.fullmatch(p.stem):
                _tamper(rel + " 文件名不是 mfm_<16hex>.json")
            m = _load_map(rootp, p.stem)
            ev = _evaluate(rootp, m, valid_items)
            maps_out.append({"map_id": m["id"], "source_id": m["source_id"], "valid": True, "state": ev["state"],
                             "map_digest": m["map_digest"], "counts": _counts(m),
                             "broken_count": len(ev["broken_links"]), "stale": ev["state"] == "stale",
                             "stale_reasons": list(ev["stale_reasons"]), "issues": []})
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "message": exc.message or ""})
            maps_out.append({"map_id": p.stem, "source_id": None, "valid": False, "state": "invalid",
                             "map_digest": None, "counts": None, "broken_count": 0, "stale": False,
                             "stale_reasons": [], "issues": [exc.code]})
    maps_out.sort(key=lambda x: x["map_id"])
    items_out = [{"id": it["id"], "form": it["form"], "item_digest": it["item_digest"], "projects": list(it["projects"])}
                 for it in sorted(valid_items, key=lambda x: x["id"])]
    sources_out.sort(key=lambda x: x["id"])
    invalid.sort(key=lambda x: (x["path"], x["code"]))
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "maps": maps_out, "sources": sources_out, "items": items_out,
                           "invalid": invalid,
                           "counts": {"maps": len(maps_out), "sources": len(sources_out), "items": len(items_out)}}
    res["list_digest"] = _dg(res)
    return res
