"""V7-33 版本矩阵（受众 × 语言 × 篇幅）：一份源内容 → nf-version-matrix/1 派生矩阵（纯 Python）。

模型：
  matrix-sources/<src_id>.json = nf-matrix-source/1 {schema,id,title,dimensions{dimension:[...]},units[],doc_digest}
    dimensions 固定 audience / language / length 三个维度；language 取值须为合法 BCP47 风格标签（BCP47-lite）；
    unit = {id, audiences[], lengths[], texts{language: text}}；texts 是源文档里人手提供的多语文本（不是机器翻译）。
  version-matrices/<vmt_id>.json = nf-version-matrix/1（canonical JSON + LF）
    对 dimensions 的笛卡尔积逐格确定性派生：audience 决定选哪些 units（audiences 包含该值）；
    length 决定选哪些 units（lengths 包含该值）+ 连接符（full: \\n\\n；其它: \\n）；
    language 决定取 unit.texts[language] 原文（逐字选择，不做翻译引擎/改写）。
    每格带 status done|failed、text/summary 或 error{code,message}、source_unit_ids、depends_on、
    conditions[{dimension,value,rule}]、cell_digest；单格失败只记录在该格，其他格仍 done，build 整体不抛错。
    矩阵保存 source{id,digest,path} 与 source_snapshot{units}（旧源快照），用于「源变→stale」、影响集与篡改校验。
  show 只读：state=current|stale；matrix 全量 + grid（行=audience×length，列=language）+ impact。
  impact 只读：按当前源重算笛卡尔积，对每格给 old/new cell_digest、old/new status、reasons
    （cell_added|cell_removed|dependency_changed|digest_changed|conditions_changed）与 changed_unit_ids；
    unchanged 的格 old_digest == new_digest。
  rebuild（须 --confirm）：--affected-only 只替换 affected 格，unaffected 的 cell 对象/cell_digest 原样保留，
    更新 source digest / source_snapshot / dimensions / counts / revision / history / matrix_digest；未带 --affected-only 为全量重算。
  verify：无目标=全量校验（stale 计入 counts.stale 不报错）；TARGET/--matrix 要求 current（stale→NF-VM-005）。
  错误码：NF-VM-001 输入/结构非法(exit1)、NF-VM-002 不存在(exit2)、NF-VM-003 篡改/损坏(exit3)、
    NF-VM-004 写闸/未确认(exit1)、NF-VM-005 stale(exit3)。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .canonical import digest, sha256_hex
from .errors import AppError

SOURCE_SCHEMA = "nf-matrix-source/1"
MATRIX_SCHEMA = "nf-version-matrix/1"
BUILD_SCHEMA = "nf-version-matrix-build-result/1"
SHOW_SCHEMA = "nf-version-matrix-show/1"
IMPACT_SCHEMA = "nf-version-matrix-impact/1"
LIST_SCHEMA = "nf-version-matrix-list/1"
VERIFY_SCHEMA = "nf-version-matrix-verify/1"

SOURCES_DIR = "matrix-sources"
MATRICES_DIR = "version-matrices"

SOURCE_ID_RE = re.compile(r"^src_[a-z0-9][a-z0-9_-]{0,40}$")
MATRIX_ID_RE = re.compile(r"^vmt_[0-9a-f]{16}$")
UNIT_ID_RE = re.compile(r"^u_[a-z0-9][a-z0-9_-]{0,40}$")
DIM_VALUE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,23}$")
LANG_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

SOURCE_KEYS = {"schema", "id", "title", "dimensions", "units", "doc_digest"}
DIM_KEYS = ("audience", "language", "length")
DIM_KEY_SET = set(DIM_KEYS)
UNIT_KEYS = {"id", "audiences", "lengths", "texts"}
MATRIX_KEYS = {"schema", "id", "title", "revision", "mode", "affected_keys", "source", "source_snapshot",
               "dimensions", "cells", "counts", "history", "matrix_digest"}
SOURCE_REF_KEYS = {"id", "digest", "path"}
SNAPSHOT_KEYS = {"units"}
CELL_COMMON_KEYS = {"key", "audience", "language", "length", "status", "source_unit_ids", "depends_on",
                    "conditions", "cell_digest"}
CELL_DONE_KEYS = CELL_COMMON_KEYS | {"text", "summary"}
CELL_FAILED_KEYS = CELL_COMMON_KEYS | {"error"}
CONDITION_KEYS = {"dimension", "value", "rule"}
CELL_ERROR_KEYS = {"code", "message"}
CELL_ERROR_CODES = ("no_units", "unsupported_locale", "missing_translation", "empty_text")
COUNTS_KEYS = {"total", "done", "failed"}
HISTORY_ENTRY_KEYS = {"revision", "matrix_digest", "source_digest", "mode", "affected_keys"}
MODES = ("build", "full", "affected-only")
SHOW_KEYS = {"schema", "state", "stale", "stale_reasons", "matrix", "impact", "grid", "show_digest"}
IMPACT_KEYS = {"schema", "matrix_id", "source_id", "matrix_digest", "matrix_revision", "old_source_digest",
               "current_source_digest", "source_changed", "dimensions_changed", "changed_units",
               "changed_unit_ids", "added_keys", "removed_keys", "affected", "unaffected_keys", "counts",
               "stale", "impact_digest"}
IMPACT_COUNTS_KEYS = {"cells_before", "cells_after", "affected", "unaffected", "added", "removed"}
IMPACT_CELL_KEYS = {"key", "old_digest", "new_digest", "old_status", "new_status", "reasons", "changed_unit_ids"}
CHANGED_UNIT_KEYS = {"id", "kind", "old_digest", "new_digest"}
IMPACT_REASONS = ("cell_added", "cell_removed", "dependency_changed", "digest_changed", "conditions_changed")
BUILD_RESULT_KEYS = {"schema", "action", "mode", "idempotent", "matrix_id", "source_id", "revision",
                     "previous_revision", "previous_matrix_digest", "matrix_digest", "path", "counts",
                     "failed_cells", "affected_keys", "recomputed", "preserved", "preserved_keys", "result_digest"}
FAILED_CELL_KEYS = {"key", "code", "message"}
GRID_KEYS = {"columns", "rows"}
GRID_ROW_KEYS = {"audience", "length", "cells"}
GRID_CELL_KEYS = {"language", "key", "status", "conditions", "source_unit_ids", "depends_on", "cell_digest", "error"}
LIST_MATRIX_KEYS = {"matrix_id", "source_id", "title", "revision", "mode", "state", "stale_reasons", "counts",
                    "affected", "unaffected", "matrix_digest"}
LIST_INVALID_KEYS = {"kind", "file", "message"}
LIST_COUNTS_KEYS = {"matrices", "current", "stale", "invalid"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "verify_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_COUNT_KEYS = {"matrices", "sources", "cells", "done", "failed", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}
VERIFY_CHECKS = ["matrix-closed", "source-digest", "source-shape-digest", "cell-digests", "derivation-recomputable",
                 "counts-consistent", "history-consistent", "matrix-digest"]
STALE_REASONS = ("source-digest-mismatch", "source-missing")

MAX_TITLE = 120
MAX_TEXT = 4000
MAX_DERIVED_TEXT = 20000
MAX_SUMMARY = 80
MAX_MESSAGE = 300
MAX_UNITS = 200
MAX_CELLS = 512


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-VM-003", message="版本矩阵存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _dg(value: Any) -> str:
    return digest(value)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _norm_text(v: Any, max_len: int, what: str) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= max_len and v.strip() != ""


def _bad_const(token: str):
    raise ValueError("禁止 NaN/Infinity: " + token)


def _bad_float(token: str):
    raise ValueError("禁止浮点数值: " + token)


def _no_dup_pairs(pairs):
    seen: set = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError("重复键: " + str(k))
        seen.add(k)
    return dict(pairs)


def _parse_json(raw: bytes, what: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs,
                          parse_constant=_bad_const, parse_float=_bad_float)
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + str(exc)[:160])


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


# --------------------------------------------------------------------------- shape validators
def _check_dimensions(dims: Any) -> None:
    if not isinstance(dims, dict) or set(dims) != DIM_KEY_SET:
        _err("NF-VM-001", "dimensions 必须恰含 audience/language/length 三个维度（closed）")
    for dim in DIM_KEYS:
        vals = dims[dim]
        if not isinstance(vals, list) or not (1 <= len(vals) <= 8):
            _err("NF-VM-001", f"dimensions.{dim} 必须是 1..8 个取值、不重复的数组")
        seen: set = set()
        for val in vals:
            if not isinstance(val, str):
                _err("NF-VM-001", f"dimensions.{dim} 取值必须是字符串")
            rx = LANG_RE if dim == "language" else DIM_VALUE_RE
            if not rx.fullmatch(val):
                _err("NF-VM-001", f"dimensions.{dim} 取值非法：{val!r}" + ("（需 BCP47 风格小写标签）" if dim == "language" else ""))
            if val in seen:
                _err("NF-VM-001", f"dimensions.{dim} 取值重复：{val}")
            seen.add(val)


def _check_units(units: Any, dims: dict) -> None:
    if not isinstance(units, list) or not (1 <= len(units) <= MAX_UNITS):
        _err("NF-VM-001", f"units 必须是 1..{MAX_UNITS} 个元素的数组")
    seen_ids: set = set()
    for i, u in enumerate(units):
        where = f"units[{i}]"
        if not isinstance(u, dict) or set(u) != UNIT_KEYS:
            _err("NF-VM-001", where + " 必须恰含 id/audiences/lengths/texts（closed）")
        uid = u["id"]
        if not isinstance(uid, str) or not UNIT_ID_RE.fullmatch(uid):
            _err("NF-VM-001", where + ".id 非法（应为 u_<小写标识符>）")
        if uid in seen_ids:
            _err("NF-VM-001", "unit id 重复：" + uid)
        seen_ids.add(uid)
        for field, dim in (("audiences", "audience"), ("lengths", "length")):
            vals = u[field]
            if not isinstance(vals, list) or not (1 <= len(vals) <= 8):
                _err("NF-VM-001", where + "." + field + " 必须是 1..8 个取值、不重复的数组")
            if len(set(vals)) != len(vals):
                _err("NF-VM-001", where + "." + field + " 取值重复")
            for v in vals:
                if not isinstance(v, str) or v not in dims[dim]:
                    _err("NF-VM-001", where + "." + field + " 含未声明的维度值：" + repr(v))
        texts = u["texts"]
        if not isinstance(texts, dict) or not (1 <= len(texts) <= 16):
            _err("NF-VM-001", where + ".texts 必须是 1..16 个语言→文本映射")
        for lang, text in texts.items():
            if not isinstance(lang, str) or not LANG_RE.fullmatch(lang):
                _err("NF-VM-001", where + ".texts 含非法语言标签：" + repr(lang))
            if not isinstance(text, str) or not (1 <= len(text) <= MAX_TEXT) or not text.strip():
                _err("NF-VM-001", where + ".texts[" + lang + "] 必须是 1..4000 字非空文本")


def _check_source_shape(doc: Any) -> None:
    if not isinstance(doc, dict) or set(doc) != SOURCE_KEYS:
        _err("NF-VM-001", "matrix-source 必须恰含 schema/id/title/dimensions/units/doc_digest（closed）")
    if doc["schema"] != SOURCE_SCHEMA:
        _err("NF-VM-001", "matrix-source.schema 必须是 " + SOURCE_SCHEMA)
    if not isinstance(doc["id"], str) or not SOURCE_ID_RE.fullmatch(doc["id"]):
        _err("NF-VM-001", "matrix-source.id 非法（应为 src_<小写标识符>）")
    if not _norm_text(doc["title"], MAX_TITLE, "title"):
        _err("NF-VM-001", "matrix-source.title 必须是 1..120 字非空文本")
    _check_dimensions(doc["dimensions"])
    _check_units(doc["units"], doc["dimensions"])
    if not _hex64(doc["doc_digest"]):
        _err("NF-VM-001", "matrix-source.doc_digest 必须是 64 位小写十六进制")
    total = len(doc["dimensions"]["audience"]) * len(doc["dimensions"]["language"]) * len(doc["dimensions"]["length"])
    if total > MAX_CELLS:
        _err("NF-VM-001", f"维度笛卡尔积超过上限 {MAX_CELLS}")


def _source_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "doc_digest"})


# --------------------------------------------------------------------------- deterministic derivation
def _separator(length: str) -> str:
    return "\n\n" if length == "full" else "\n"


def _rule(dim: str, value: str) -> str:
    if dim == "audience":
        return 'select units where audiences includes "' + value + '" (source order)'
    if dim == "language":
        return 'use unit.texts["' + value + '"] verbatim (deterministic text selection; no translation engine)'
    sep = "\\n\\n" if value == "full" else "\\n"
    return 'select units where lengths includes "' + value + '"; join with "' + sep + '"'


def _conditions(audience: str, language: str, length: str) -> list[dict]:
    return [
        {"dimension": "audience", "value": audience, "rule": _rule("audience", audience)},
        {"dimension": "language", "value": language, "rule": _rule("language", language)},
        {"dimension": "length", "value": length, "rule": _rule("length", length)},
    ]


def _summary(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) > MAX_SUMMARY:
        return flat[:MAX_SUMMARY].rstrip() + "…"
    return flat


def _select_units(units: list[dict], audience: str, length: str) -> list[dict]:
    return [u for u in units if audience in u["audiences"] and length in u["lengths"]]


def _derive_cell(units: list[dict], dims: dict, audience: str, language: str, length: str) -> dict:
    key = audience + "|" + language + "|" + length
    selected = _select_units(units, audience, length)
    ids = [u["id"] for u in selected]
    cell: dict[str, Any] = {
        "key": key, "audience": audience, "language": language, "length": length, "status": "",
        "source_unit_ids": list(ids), "depends_on": list(ids),
        "conditions": _conditions(audience, language, length),
    }
    err: tuple[str, str] | None = None
    text = ""
    if not selected:
        err = ("no_units", 'no units selected for audience="' + audience + '" length="' + length + '"')
    else:
        missing = [u["id"] for u in selected if language not in u["texts"]]
        if missing:
            any_lang = any(language in u["texts"] for u in units)
            if not any_lang:
                err = ("unsupported_locale", 'no unit provides text for language "' + language + '"')
            else:
                err = ("missing_translation", 'unit(s) missing "' + language + '" text: ' + ", ".join(missing))
        else:
            text = _separator(length).join(u["texts"][language] for u in selected)
            if not text.strip():
                err = ("empty_text", 'derived text is empty for "' + key + '"')
    if err is not None:
        cell["status"] = "failed"
        cell["error"] = {"code": err[0], "message": err[1][:MAX_MESSAGE]}
    else:
        cell["status"] = "done"
        cell["text"] = text
        cell["summary"] = _summary(text)
    cell["cell_digest"] = _dg(cell)
    return cell


def _fresh_cells(units: list[dict], dims: dict) -> tuple[list[dict], dict]:
    cells: list[dict] = []
    for audience in dims["audience"]:
        for language in dims["language"]:
            for length in dims["length"]:
                cells.append(_derive_cell(units, dims, audience, language, length))
    counts = {"total": len(cells), "done": sum(1 for c in cells if c["status"] == "done"),
              "failed": sum(1 for c in cells if c["status"] == "failed")}
    return cells, counts


def _matrix_id(source_id: str) -> str:
    return "vmt_" + _dg({"schema": "nf-version-matrix-id/1", "source_id": source_id})[:16]


def _key_re() -> re.Pattern:
    return re.compile(r"^[a-z][a-z0-9_-]{0,23}\|[a-z]{2,3}(?:-[A-Za-z0-9]{1,8})*\|[a-z][a-z0-9_-]{0,23}$")


# --------------------------------------------------------------------------- storage: source
def _read_source_file(path: Path, *, expected_id: str | None = None, stored: bool = False) -> tuple[dict, bytes]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-VM-002", "matrix-source 不存在或无法读取：" + str(path) + "（" + str(exc) + "）")
    doc = _parse_json(raw, "matrix-source")
    _check_source_shape(doc)
    if doc["doc_digest"] != _source_digest(doc):
        _tamper("matrix-source.doc_digest 与内容不符：" + path.name)
    if path.name != doc["id"] + ".json":
        if stored:
            _tamper("matrix-source 文件名必须等于 <id>.json：" + path.name)
        _err("NF-VM-001", "matrix-source 文件名必须等于 <id>.json：" + path.name)
    if expected_id is not None and doc["id"] != expected_id:
        _tamper("matrix-source.id 与矩阵 source.id 不一致：" + doc["id"])
    return doc, raw


def load_source(root: Any, ref: Any) -> dict:
    """解析源引用（src_ id / root 下路径）；返回 {doc, raw, digest, path}。"""
    rootp = Path(root)
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-VM-001", "build 需要源文档：src_<id> 或 matrix-sources/<id>.json 路径")
    ref = ref.strip()
    path: Path | None = None
    if SOURCE_ID_RE.fullmatch(ref):
        path = rootp / SOURCES_DIR / (ref + ".json")
    else:
        rel_candidate = rootp / SOURCES_DIR / ref
        direct = Path(ref)
        if rel_candidate.is_file():
            path = rel_candidate
        elif direct.is_file():
            path = direct
        elif (rootp / ref).is_file():
            path = rootp / ref
    if path is None or not path.is_file():
        _err("NF-VM-002", "找不到 matrix-source：" + ref + "（应位于 " + SOURCES_DIR + "/<src_id>.json）")
    base = (rootp / SOURCES_DIR).resolve()
    try:
        resolved = path.resolve()
        resolved.relative_to(base)
    except (OSError, ValueError):
        _err("NF-VM-001", "matrix-source 必须位于 <root>/matrix-sources/ 下：" + str(ref))
    doc, raw = _read_source_file(resolved, stored=False)
    return {"doc": doc, "raw": raw, "digest": sha256_hex(raw), "path": SOURCES_DIR + "/" + resolved.name}


# --------------------------------------------------------------------------- storage: matrix
def _validate_cell(cell: Any, dims: dict, unit_ids: set, idx: int) -> None:
    where = f"cells[{idx}]"
    if not isinstance(cell, dict):
        _tamper(where + " 必须是对象")
    status = cell.get("status")
    if status not in ("done", "failed"):
        _tamper(where + ".status 必须是 done|failed")
    expected_keys = CELL_DONE_KEYS if status == "done" else CELL_FAILED_KEYS
    if set(cell) != expected_keys:
        _tamper(where + " 字段不 closed 或与 status 不符")
    aud, lang, length = cell["audience"], cell["language"], cell["length"]
    if aud not in dims["audience"] or lang not in dims["language"] or length not in dims["length"]:
        _tamper(where + " 坐标不在 dimensions 内")
    if cell["key"] != aud + "|" + lang + "|" + length:
        _tamper(where + ".key 与坐标不一致")
    conds = cell["conditions"]
    if not isinstance(conds, list) or len(conds) != 3:
        _tamper(where + ".conditions 必须是 3 条")
    for j, dim in enumerate(DIM_KEYS):
        c = conds[j]
        if not isinstance(c, dict) or set(c) != CONDITION_KEYS:
            _tamper(where + ".conditions[" + str(j) + "] 非 closed")
        if c["dimension"] != dim:
            _tamper(where + ".conditions 顺序必须是 audience/language/length")
        expected_val = {"audience": aud, "language": lang, "length": length}[dim]
        if c["value"] != expected_val or c["rule"] != _rule(dim, expected_val):
            _tamper(where + ".conditions[" + dim + "] 的 value/rule 不符")
    for field in ("source_unit_ids", "depends_on"):
        ids = cell[field]
        if not isinstance(ids, list) or len(set(ids)) != len(ids):
            _tamper(where + "." + field + " 必须是不重复的 unit id 数组")
        for uid in ids:
            if not isinstance(uid, str) or uid not in unit_ids:
                _tamper(where + "." + field + " 引用了不存在的 unit：" + repr(uid))
    if status == "done":
        if not isinstance(cell["text"], str) or not (1 <= len(cell["text"]) <= MAX_DERIVED_TEXT):
            _tamper(where + ".text 非法")
        if not isinstance(cell["summary"], str) or not (1 <= len(cell["summary"]) <= 200):
            _tamper(where + ".summary 非法")
    else:
        e = cell["error"]
        if not isinstance(e, dict) or set(e) != CELL_ERROR_KEYS:
            _tamper(where + ".error 非 closed")
        if e["code"] not in CELL_ERROR_CODES:
            _tamper(where + ".error.code 未知：" + repr(e["code"]))
        if not _norm_text(e["message"], MAX_MESSAGE, "message"):
            _tamper(where + ".error.message 非法")
    cd = cell["cell_digest"]
    if not _hex64(cd) or cd != _dg({k: v for k, v in cell.items() if k != "cell_digest"}):
        _tamper(where + ".cell_digest 复算不符")


def _check_matrix_integrity(m: Any) -> None:
    """closed 形状 + 自洽复算（基于 matrix.source_snapshot）；任何不一致 → NF-VM-003。"""
    if not isinstance(m, dict) or set(m) != MATRIX_KEYS:
        _err("NF-VM-001", "nf-version-matrix/1 必须恰含既定字段（closed）")
    if m["schema"] != MATRIX_SCHEMA:
        _err("NF-VM-001", "matrix.schema 必须是 " + MATRIX_SCHEMA)
    if not isinstance(m["id"], str) or not MATRIX_ID_RE.fullmatch(m["id"]):
        _err("NF-VM-001", "matrix.id 非法（应为 vmt_<16hex>）")
    if not _norm_text(m["title"], MAX_TITLE, "title"):
        _err("NF-VM-001", "matrix.title 必须是 1..120 字非空文本")
    if not _is_int(m["revision"]) or m["revision"] < 1:
        _err("NF-VM-001", "matrix.revision 必须是 >=1 的整数")
    if m["mode"] not in MODES:
        _err("NF-VM-001", "matrix.mode 必须是 build|full|affected-only")
    if not isinstance(m["affected_keys"], list) or len(set(m["affected_keys"])) != len(m["affected_keys"]):
        _err("NF-VM-001", "matrix.affected_keys 必须是不重复的 key 数组")
    src = m["source"]
    if not isinstance(src, dict) or set(src) != SOURCE_REF_KEYS:
        _err("NF-VM-001", "matrix.source 必须恰含 id/digest/path（closed）")
    if not isinstance(src["id"], str) or not SOURCE_ID_RE.fullmatch(src["id"]):
        _err("NF-VM-001", "matrix.source.id 非法")
    if not _hex64(src["digest"]):
        _err("NF-VM-001", "matrix.source.digest 必须是 64 位小写十六进制")
    if src["path"] != SOURCES_DIR + "/" + src["id"] + ".json":
        _err("NF-VM-001", "matrix.source.path 必须是 " + SOURCES_DIR + "/<source.id>.json")
    if m["id"] != _matrix_id(src["id"]):
        _tamper("matrix.id 与 source.id 派生不一致")
    snap = m["source_snapshot"]
    if not isinstance(snap, dict) or set(snap) != SNAPSHOT_KEYS:
        _err("NF-VM-001", "matrix.source_snapshot 必须恰含 units（closed）")
    _check_dimensions(m["dimensions"])
    dims = m["dimensions"]
    _check_units(snap["units"], dims)
    unit_ids = {u["id"] for u in snap["units"]}
    cells = m["cells"]
    expected_total = len(dims["audience"]) * len(dims["language"]) * len(dims["length"])
    if not isinstance(cells, list) or len(cells) != expected_total:
        _err("NF-VM-001", f"matrix.cells 数量必须等于维度笛卡尔积 {expected_total}")
    key_re = _key_re()
    seen_keys: set = set()
    for i, cell in enumerate(cells):
        _validate_cell(cell, dims, unit_ids, i)
        if not isinstance(cell["key"], str) or not key_re.fullmatch(cell["key"]):
            _tamper(f"cells[{i}].key 格式非法")
        if cell["key"] in seen_keys:
            _tamper("matrix.cells key 重复：" + cell["key"])
        seen_keys.add(cell["key"])
    fresh_cells, fresh_counts = _fresh_cells(snap["units"], dims)
    if cells != fresh_cells:
        _tamper("matrix.cells 与 source_snapshot 重算结果不一致")
    counts = m["counts"]
    if not isinstance(counts, dict) or set(counts) != COUNTS_KEYS:
        _err("NF-VM-001", "matrix.counts 必须恰含 total/done/failed（closed）")
    if counts != fresh_counts:
        _tamper("matrix.counts 与 cells 实际计数不一致")
    revision = m["revision"]
    history = m["history"]
    if not isinstance(history, list) or len(history) != revision - 1:
        _tamper("matrix.history 长度必须等于 revision-1")
    for i, h in enumerate(history):
        if not isinstance(h, dict) or set(h) != HISTORY_ENTRY_KEYS:
            _tamper(f"history[{i}] 非 closed")
        if h["revision"] != i + 1:
            _tamper(f"history[{i}].revision 必须为 {i + 1}")
        if not _hex64(h["matrix_digest"]) or not _hex64(h["source_digest"]):
            _tamper(f"history[{i}] 摘要格式非法")
        if h["mode"] not in MODES:
            _tamper(f"history[{i}].mode 非法")
        if h["mode"] == "build" and h["revision"] != 1:
            _tamper(f"history[{i}] mode=build 只能出现在 revision 1")
        if h["mode"] != "build" and h["revision"] == 1:
            _tamper(f"history[{i}] revision 1 必须 mode=build")
        ak = h["affected_keys"]
        if not isinstance(ak, list) or len(set(ak)) != len(ak) or not all(isinstance(k, str) for k in ak):
            _tamper(f"history[{i}].affected_keys 非法")
    cur_keys = [c["key"] for c in cells]
    ak = m["affected_keys"]
    if not all(isinstance(k, str) for k in ak):
        _tamper("matrix.affected_keys 必须全是字符串")
    if m["mode"] == "build" and revision != 1:
        _tamper("mode=build 只能用于 revision 1")
    if revision == 1 and m["mode"] != "build":
        _tamper("revision 1 必须 mode=build")
    if m["mode"] in ("build", "full"):
        if set(ak) != set(cur_keys):
            _tamper("mode " + m["mode"] + " 的 affected_keys 必须覆盖全部当前 cells")
    elif not all(isinstance(k, str) and key_re.fullmatch(k) for k in ak):
        _tamper("affected-only 的 affected_keys 必须是合法 cell key（可含已移除的格）")
    md = m["matrix_digest"]
    if not _hex64(md) or md != _dg({k: v for k, v in m.items() if k != "matrix_digest"}):
        _tamper("matrix.matrix_digest 复算不符")


def _matrix_path(rootp: Path, matrix_id: str) -> Path:
    return rootp / MATRICES_DIR / (matrix_id + ".json")


def _load_matrix(rootp: Path, matrix_id: str) -> dict:
    path = _matrix_path(rootp, matrix_id)
    if not path.is_file():
        _err("NF-VM-002", "找不到版本矩阵存档：" + MATRICES_DIR + "/" + matrix_id + ".json（先 nf version-matrix build）")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-VM-002", "版本矩阵存档无法读取：" + str(exc))
    m = _parse_json(raw, "version-matrix")
    _check_matrix_integrity(m)
    if m["id"] != matrix_id:
        _tamper("版本矩阵存档文件名与 id 不一致")
    return m


def _resolve_matrix_id(target: Any, matrix: Any) -> str:
    if target is not None and matrix is not None and target != matrix:
        _err("NF-VM-001", "TARGET 与 --matrix 给了不同的值：" + str(target) + " vs " + str(matrix))
    ref = matrix if matrix is not None else target
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-VM-001", "需要矩阵 id（vmt_...）或源 id（src_...），可作 TARGET 或 --matrix")
    ref = ref.strip()
    if MATRIX_ID_RE.fullmatch(ref):
        return ref
    if SOURCE_ID_RE.fullmatch(ref):
        return _matrix_id(ref)
    _err("NF-VM-001", "目标必须是 vmt_<16hex> 或 src_<小写标识符>：" + ref)


# --------------------------------------------------------------------------- state / impact
def _compute_impact(m: dict, src_doc: dict, current_digest: str) -> dict:
    old_units = m["source_snapshot"]["units"]
    new_units = src_doc["units"]
    old_map = {u["id"]: u for u in old_units}
    new_map = {u["id"]: u for u in new_units}
    order: list[str] = []
    for u in old_units:
        order.append(u["id"])
    for u in new_units:
        if u["id"] not in old_map:
            order.append(u["id"])
    changed_units: list[dict] = []
    for uid in order:
        ou = old_map.get(uid)
        nu = new_map.get(uid)
        if ou is None and nu is not None:
            changed_units.append({"id": uid, "kind": "added", "old_digest": None, "new_digest": _dg(nu)})
        elif ou is not None and nu is None:
            changed_units.append({"id": uid, "kind": "removed", "old_digest": _dg(ou), "new_digest": None})
        elif ou is not None and nu is not None and _dg(ou) != _dg(nu):
            changed_units.append({"id": uid, "kind": "changed", "old_digest": _dg(ou), "new_digest": _dg(nu)})
    changed_ids = {c["id"] for c in changed_units}
    old_dims = m["dimensions"]
    new_dims = src_doc["dimensions"]
    dims_changed = old_dims != new_dims
    old_cells = {c["key"]: c for c in m["cells"]}
    fresh_cells, _ = _fresh_cells(new_units, new_dims)
    new_cells = {c["key"]: c for c in fresh_cells}
    all_keys: list[str] = [c["key"] for c in m["cells"]]
    for c in fresh_cells:
        if c["key"] not in old_cells:
            all_keys.append(c["key"])
    affected: list[dict] = []
    unaffected_keys: list[str] = []
    added_keys: list[str] = []
    removed_keys: list[str] = []
    for key in all_keys:
        old = old_cells.get(key)
        new = new_cells.get(key)
        reasons: list[str] = []
        if old is None:
            reasons.append("cell_added")
            added_keys.append(key)
        if new is None:
            reasons.append("cell_removed")
            removed_keys.append(key)
        dep_old = set(old["depends_on"]) if old is not None else set()
        dep_new = set(new["depends_on"]) if new is not None else set()
        dep_changed = sorted((dep_old | dep_new) & changed_ids)
        if dep_changed:
            reasons.append("dependency_changed")
        if old is not None and new is not None:
            if old["cell_digest"] != new["cell_digest"]:
                reasons.append("digest_changed")
            if old["conditions"] != new["conditions"]:
                reasons.append("conditions_changed")
        reasons = [r for r in IMPACT_REASONS if r in reasons]
        if reasons:
            affected.append({
                "key": key,
                "old_digest": old["cell_digest"] if old is not None else None,
                "new_digest": new["cell_digest"] if new is not None else None,
                "old_status": old["status"] if old is not None else None,
                "new_status": new["status"] if new is not None else None,
                "reasons": reasons,
                "changed_unit_ids": dep_changed,
            })
        else:
            unaffected_keys.append(key)
    imp: dict[str, Any] = {
        "schema": IMPACT_SCHEMA,
        "matrix_id": m["id"],
        "source_id": m["source"]["id"],
        "matrix_digest": m["matrix_digest"],
        "matrix_revision": m["revision"],
        "old_source_digest": m["source"]["digest"],
        "current_source_digest": current_digest,
        "source_changed": m["source"]["digest"] != current_digest,
        "dimensions_changed": dims_changed,
        "changed_units": changed_units,
        "changed_unit_ids": [c["id"] for c in changed_units],
        "added_keys": added_keys,
        "removed_keys": removed_keys,
        "affected": affected,
        "unaffected_keys": unaffected_keys,
        "counts": {
            "cells_before": len(old_cells), "cells_after": len(new_cells),
            "affected": len(affected), "unaffected": len(unaffected_keys),
            "added": len(added_keys), "removed": len(removed_keys),
        },
        "stale": m["source"]["digest"] != current_digest,
    }
    imp["impact_digest"] = _dg(imp)
    return imp


def _source_state(rootp: Path, m: dict) -> dict:
    """对照当前源：返回 {state, stale_reasons, impact, source}；源缺失→stale(source-missing)，impact=None。"""
    src_path = rootp / m["source"]["path"]
    if not src_path.is_file():
        return {"state": "stale", "stale_reasons": ["source-missing"], "impact": None, "source": None}
    doc, raw = _read_source_file(src_path, expected_id=m["source"]["id"], stored=True)
    raw_digest = sha256_hex(raw)
    if raw_digest == m["source"]["digest"]:
        if (m["title"] != doc["title"] or m["dimensions"] != doc["dimensions"]
                or m["source_snapshot"]["units"] != doc["units"]):
            _tamper("matrix 记录的 source_snapshot/dimensions/title 与 source.digest 对应的源内容不一致")
    imp = _compute_impact(m, doc, raw_digest)
    if raw_digest == m["source"]["digest"]:
        if imp["affected"]:
            _tamper("matrix.cells 与当前源重算结果不一致（源摘要相同）")
        return {"state": "current", "stale_reasons": [], "impact": imp, "source": doc}
    return {"state": "stale", "stale_reasons": ["source-digest-mismatch"], "impact": imp, "source": doc}


def _grid(m: dict) -> dict:
    dims = m["dimensions"]
    by_key = {c["key"]: c for c in m["cells"]}
    rows: list[dict] = []
    for aud in dims["audience"]:
        for length in dims["length"]:
            row_cells: list[dict] = []
            for lang in dims["language"]:
                c = by_key[aud + "|" + lang + "|" + length]
                item: dict[str, Any] = {
                    "language": lang, "key": c["key"], "status": c["status"],
                    "conditions": copy.deepcopy(c["conditions"]),
                    "source_unit_ids": list(c["source_unit_ids"]),
                    "depends_on": list(c["depends_on"]),
                    "cell_digest": c["cell_digest"],
                }
                if "error" in c:
                    item["error"] = copy.deepcopy(c["error"])
                row_cells.append(item)
            rows.append({"audience": aud, "length": length, "cells": row_cells})
    return {"columns": list(dims["language"]), "rows": rows}


# --------------------------------------------------------------------------- public: show / impact / list
def show(root: Any, target: Any = None, *, matrix: Any = None) -> dict:
    rootp = Path(root)
    mid = _resolve_matrix_id(target, matrix)
    m = _load_matrix(rootp, mid)
    comp = _source_state(rootp, m)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "state": comp["state"], "stale": comp["state"] == "stale",
        "stale_reasons": list(comp["stale_reasons"]), "matrix": m, "impact": comp["impact"],
        "grid": _grid(m),
    }
    res["show_digest"] = _dg(res)
    return res


def impact(root: Any, target: Any = None, *, matrix: Any = None) -> dict:
    rootp = Path(root)
    mid = _resolve_matrix_id(target, matrix)
    m = _load_matrix(rootp, mid)
    src_path = rootp / m["source"]["path"]
    if not src_path.is_file():
        _err("NF-VM-002", "源文档不存在，无法计算影响：" + m["source"]["path"])
    doc, raw = _read_source_file(src_path, expected_id=m["source"]["id"], stored=True)
    raw_digest = sha256_hex(raw)
    if raw_digest == m["source"]["digest"]:
        if (m["title"] != doc["title"] or m["dimensions"] != doc["dimensions"]
                or m["source_snapshot"]["units"] != doc["units"]):
            _tamper("matrix 记录的 source_snapshot/dimensions/title 与 source.digest 对应的源内容不一致")
    return _compute_impact(m, doc, raw_digest)


def list_all(root: Any) -> dict:
    rootp = Path(root)
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "matrices": [], "invalid": [],
                           "counts": {"matrices": 0, "current": 0, "stale": 0, "invalid": 0}}
    matdir = rootp / MATRICES_DIR
    files = sorted(matdir.glob("*.json")) if matdir.is_dir() else []
    for p in files:
        rel = MATRICES_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
            m = _parse_json(raw, "version-matrix")
            _check_matrix_integrity(m)
            if m["id"] != p.name[:-5]:
                _tamper("版本矩阵存档文件名与 id 不一致：" + p.name)
        except AppError as exc:
            res["invalid"].append({"kind": "matrix", "file": rel, "message": exc.code + ": " + (exc.message or "")})
            continue
        src_path = rootp / m["source"]["path"]
        if not src_path.is_file():
            res["matrices"].append({
                "matrix_id": m["id"], "source_id": m["source"]["id"], "title": m["title"],
                "revision": m["revision"], "mode": m["mode"], "state": "stale",
                "stale_reasons": ["source-missing"], "counts": copy.deepcopy(m["counts"]),
                "affected": None, "unaffected": None, "matrix_digest": m["matrix_digest"],
            })
            continue
        try:
            doc, sraw = _read_source_file(src_path, expected_id=m["source"]["id"], stored=True)
        except AppError as exc:
            res["invalid"].append({"kind": "source", "file": m["source"]["path"],
                                   "message": exc.code + ": " + (exc.message or "")})
            continue
        raw_digest = sha256_hex(sraw)
        if raw_digest == m["source"]["digest"] and (
                m["title"] != doc["title"] or m["dimensions"] != doc["dimensions"]
                or m["source_snapshot"]["units"] != doc["units"]):
            res["invalid"].append({"kind": "matrix", "file": rel,
                                   "message": "NF-VM-003: matrix 的 source_snapshot/dimensions/title 与 source.digest 不一致"})
            continue
        imp = _compute_impact(m, doc, raw_digest)
        state = "stale" if raw_digest != m["source"]["digest"] else "current"
        res["matrices"].append({
            "matrix_id": m["id"], "source_id": m["source"]["id"], "title": m["title"],
            "revision": m["revision"], "mode": m["mode"], "state": state,
            "stale_reasons": ["source-digest-mismatch"] if state == "stale" else [],
            "counts": copy.deepcopy(m["counts"]), "affected": imp["counts"]["affected"],
            "unaffected": imp["counts"]["unaffected"], "matrix_digest": m["matrix_digest"],
        })
    res["counts"] = {
        "matrices": len(res["matrices"]),
        "current": sum(1 for x in res["matrices"] if x["state"] == "current"),
        "stale": sum(1 for x in res["matrices"] if x["state"] == "stale"),
        "invalid": len(res["invalid"]),
    }
    res["list_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- public: build / rebuild
def _snapshot_entry(m: dict) -> dict:
    return {"revision": m["revision"], "matrix_digest": m["matrix_digest"],
            "source_digest": m["source"]["digest"], "mode": m["mode"],
            "affected_keys": list(m["affected_keys"])}


def _new_matrix(src_doc: dict, src_digest: str, *, revision: int, mode: str, affected_keys: list[str],
                previous: dict | None, cells: list[dict], counts: dict) -> dict:
    m: dict[str, Any] = {
        "schema": MATRIX_SCHEMA, "id": _matrix_id(src_doc["id"]), "title": src_doc["title"],
        "revision": revision, "mode": mode, "affected_keys": list(affected_keys),
        "source": {"id": src_doc["id"], "digest": src_digest, "path": SOURCES_DIR + "/" + src_doc["id"] + ".json"},
        "source_snapshot": {"units": copy.deepcopy(src_doc["units"])},
        "dimensions": copy.deepcopy(src_doc["dimensions"]),
        "cells": cells, "counts": counts,
        "history": (list(previous["history"]) + [_snapshot_entry(previous)]) if previous is not None else [],
    }
    m["matrix_digest"] = _dg(m)
    return m


def _failed_cells(cells: list[dict]) -> list[dict]:
    return [{"key": c["key"], "code": c["error"]["code"], "message": c["error"]["message"]}
            for c in cells if c["status"] == "failed"]


def _build_result(action: str, m: dict, *, idempotent: bool, previous_revision: int | None,
                  previous_matrix_digest: str | None, affected_keys: list[str], recomputed: int,
                  preserved_keys: list[str]) -> dict:
    res: dict[str, Any] = {
        "schema": BUILD_SCHEMA, "action": action, "mode": m["mode"], "idempotent": idempotent,
        "matrix_id": m["id"], "source_id": m["source"]["id"], "revision": m["revision"],
        "previous_revision": previous_revision, "previous_matrix_digest": previous_matrix_digest,
        "matrix_digest": m["matrix_digest"],
        "path": MATRICES_DIR + "/" + m["id"] + ".json",
        "counts": copy.deepcopy(m["counts"]), "failed_cells": _failed_cells(m["cells"]),
        "affected_keys": list(affected_keys), "recomputed": recomputed,
        "preserved": len(preserved_keys), "preserved_keys": list(preserved_keys),
    }
    res["result_digest"] = _dg(res)
    return res


def _matrix_equivalent(a: dict, b: dict) -> bool:
    keys = ("schema", "id", "title", "source", "source_snapshot", "dimensions", "cells", "counts")
    return all(a[k] == b[k] for k in keys)


def build(root: Any, source_ref: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        _err("NF-VM-004", "version-matrix build 是写操作：须显式 --confirm（未写任何文件）")
    rootp = Path(root)
    src = load_source(rootp, source_ref)
    src_doc, src_digest = src["doc"], src["digest"]
    fresh_cells, fresh_counts = _fresh_cells(src_doc["units"], src_doc["dimensions"])
    mid = _matrix_id(src_doc["id"])
    path = _matrix_path(rootp, mid)
    existing: dict | None = None
    if path.exists():
        existing = _load_matrix(rootp, mid)
    if existing is not None:
        probe = _new_matrix(src_doc, src_digest, revision=existing["revision"], mode=existing["mode"],
                            affected_keys=existing["affected_keys"], previous=None, cells=fresh_cells, counts=fresh_counts)
        if _matrix_equivalent(existing, probe):
            return _build_result("build", existing, idempotent=True, previous_revision=existing["revision"],
                                 previous_matrix_digest=existing["matrix_digest"], affected_keys=[], recomputed=0,
                                 preserved_keys=[c["key"] for c in existing["cells"]])
        new = _new_matrix(src_doc, src_digest, revision=existing["revision"] + 1, mode="full",
                          affected_keys=[c["key"] for c in fresh_cells], previous=existing,
                          cells=fresh_cells, counts=fresh_counts)
        prev_rev: int | None = existing["revision"]
        prev_md: str | None = existing["matrix_digest"]
    else:
        new = _new_matrix(src_doc, src_digest, revision=1, mode="build",
                          affected_keys=[c["key"] for c in fresh_cells], previous=None,
                          cells=fresh_cells, counts=fresh_counts)
        prev_rev = None
        prev_md = None
    _check_matrix_integrity(new)
    _atomic_write(path, _archive_bytes(new))
    return _build_result("build", new, idempotent=False, previous_revision=prev_rev,
                         previous_matrix_digest=prev_md, affected_keys=[c["key"] for c in new["cells"]],
                         recomputed=len(new["cells"]), preserved_keys=[])


def rebuild(root: Any, target: Any = None, *, affected_only: bool = False, confirm: bool = False,
            matrix: Any = None) -> dict:
    if not confirm:
        _err("NF-VM-004", "version-matrix rebuild 是写操作：须显式 --confirm（未写任何文件）")
    rootp = Path(root)
    mid = _resolve_matrix_id(target, matrix)
    old = _load_matrix(rootp, mid)
    src_path = rootp / old["source"]["path"]
    if not src_path.is_file():
        _err("NF-VM-002", "源文档不存在，无法重建：" + old["source"]["path"])
    src_doc, src_raw = _read_source_file(src_path, expected_id=old["source"]["id"], stored=True)
    src_digest = sha256_hex(src_raw)
    mode = "affected-only" if affected_only else "full"
    all_old_keys = [c["key"] for c in old["cells"]]
    same_source = src_digest == old["source"]["digest"]
    if same_source:
        if (old["title"] != src_doc["title"] or old["dimensions"] != src_doc["dimensions"]
                or old["source_snapshot"]["units"] != src_doc["units"]):
            _tamper("matrix 记录的 source_snapshot/dimensions/title 与 source.digest 对应的源内容不一致")
        return _build_result("rebuild", old, idempotent=True, previous_revision=old["revision"],
                             previous_matrix_digest=old["matrix_digest"], affected_keys=[], recomputed=0,
                             preserved_keys=all_old_keys)
    imp = _compute_impact(old, src_doc, src_digest)
    fresh_cells, fresh_counts = _fresh_cells(src_doc["units"], src_doc["dimensions"])
    fresh_map = {c["key"]: c for c in fresh_cells}
    old_map = {c["key"]: c for c in old["cells"]}
    if affected_only:
        affected_keys = [a["key"] for a in imp["affected"]]
        affected_set = set(affected_keys)
        new_cells: list[dict] = []
        preserved_keys: list[str] = []
        for c in fresh_cells:
            k = c["key"]
            if k in affected_set:
                new_cells.append(fresh_map[k])
            else:
                new_cells.append(old_map[k])
                preserved_keys.append(k)
                if old_map[k] != fresh_map[k]:
                    _tamper("unaffected cell 与当前源重算不一致：" + k)
        recomputed = len(affected_keys)
    else:
        affected_keys = [c["key"] for c in fresh_cells]
        new_cells = fresh_cells
        preserved_keys = []
        recomputed = len(new_cells)
    new = _new_matrix(src_doc, src_digest, revision=old["revision"] + 1, mode=mode,
                      affected_keys=affected_keys, previous=old, cells=new_cells, counts=fresh_counts)
    _check_matrix_integrity(new)
    _atomic_write(_matrix_path(rootp, mid), _archive_bytes(new))
    return _build_result("rebuild", new, idempotent=False, previous_revision=old["revision"],
                         previous_matrix_digest=old["matrix_digest"], affected_keys=affected_keys,
                         recomputed=recomputed, preserved_keys=preserved_keys)


# --------------------------------------------------------------------------- public: verify
def _verify_result(scope_kind: str, target: str | None, counts: dict, items: list[dict]) -> dict:
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": True,
                           "scope": {"kind": scope_kind, "target": target},
                           "counts": counts, "items": items, "checks": list(VERIFY_CHECKS)}
    res["verify_digest"] = _dg(res)
    return res


def verify(root: Any, target: Any = None, *, matrix: Any = None) -> dict:
    rootp = Path(root)
    if target is not None or matrix is not None:
        mid = _resolve_matrix_id(target, matrix)
        m = _load_matrix(rootp, mid)
        comp = _source_state(rootp, m)
        if comp["state"] == "stale":
            _err("NF-VM-005", "矩阵 " + mid + " 相对当前源已 stale（" + ", ".join(comp["stale_reasons"])
                 + "）；先 nf version-matrix impact / rebuild --confirm")
        counts = {"matrices": 1, "sources": 1, "cells": m["counts"]["total"], "done": m["counts"]["done"],
                  "failed": m["counts"]["failed"], "stale": 0, "invalid": 0}
        items = [{"kind": "matrix", "id": mid, "digest": m["matrix_digest"], "state": "current"}]
        return _verify_result("matrix", mid, counts, items)
    matdir = rootp / MATRICES_DIR
    files = sorted(matdir.glob("*.json")) if matdir.is_dir() else []
    items: list[dict] = []
    stale = 0
    sources: set = set()
    cells = done = failed = 0
    for p in files:
        try:
            raw = p.read_bytes()
            m = _parse_json(raw, "version-matrix")
            _check_matrix_integrity(m)
            if m["id"] != p.name[:-5]:
                _tamper("版本矩阵存档文件名与 id 不一致：" + p.name)
            src_path = rootp / m["source"]["path"]
            state = "stale"
            if src_path.is_file():
                doc, sraw = _read_source_file(src_path, expected_id=m["source"]["id"], stored=True)
                sraww = sha256_hex(sraw)
                if sraww == m["source"]["digest"]:
                    if (m["title"] != doc["title"] or m["dimensions"] != doc["dimensions"]
                            or m["source_snapshot"]["units"] != doc["units"]):
                        _tamper("matrix 记录的 source_snapshot/dimensions/title 与 source.digest 不一致")
                    state = "current"
                sources.add(doc["id"])
        except AppError:
            raise
        if state == "stale":
            stale += 1
        cells += m["counts"]["total"]
        done += m["counts"]["done"]
        failed += m["counts"]["failed"]
        items.append({"kind": "matrix", "id": m["id"], "digest": m["matrix_digest"], "state": state})
    counts = {"matrices": len(files), "sources": len(sources), "cells": cells, "done": done,
              "failed": failed, "stale": stale, "invalid": 0}
    return _verify_result("all", None, counts, items)
