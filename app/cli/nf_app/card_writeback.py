"""V7-35 卡片回写源：卡片由真实要点单元派生；编辑卡显式选 writeback（回写源并留旧历史）或 only_card（仅本地 override，源字节不变）。

存储（root 下，互不读写其它 store）：
- writeback-units/<wu_id>.json      nf-writeback-unit/1
- writeback-cards/<wc_id>.json      nf-writeback-card/1
- writeback-receipts/<wr_id>.json   nf-writeback-receipt/1
- writeback-undos/<wru_id>.json     nf-writeback-undo/1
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

UNIT_SCHEMA = "nf-writeback-unit/1"
CARD_SCHEMA = "nf-writeback-card/1"
PREVIEW_SCHEMA = "nf-writeback-preview/1"
RECEIPT_SCHEMA = "nf-writeback-receipt/1"
UNDO_SCHEMA = "nf-writeback-undo/1"
SHOW_SCHEMA = "nf-writeback-show/1"
VERIFY_SCHEMA = "nf-writeback-verify/1"
DERIVE_SCHEMA = "nf-writeback-derive-result/1"
APPLY_SCHEMA = "nf-writeback-apply-result/1"
REPROJECT_SCHEMA = "nf-writeback-reproject-result/1"
UNIT_CREATE_SCHEMA = "nf-writeback-unit-create-result/1"

UNITS_DIR = "writeback-units"
CARDS_DIR = "writeback-cards"
RECEIPTS_DIR = "writeback-receipts"
UNDOS_DIR = "writeback-undos"

UNIT_ID_RE = re.compile(r"^wu_[a-z0-9][a-z0-9_-]{0,40}$")
CARD_ID_RE = re.compile(r"^wc_[a-z0-9][a-z0-9_-]{0,40}$")
RECEIPT_ID_RE = re.compile(r"^wr_[0-9a-f]{16}$")
UNDO_ID_RE = re.compile(r"^wru_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
BY_RE = re.compile(r"^human:[^\s:]{1,40}$")

UNIT_KEYS = {"schema", "id", "title", "text", "revision", "history", "unit_digest"}
UNIT_HISTORY_KEYS = {"revision", "text", "unit_digest"}
CARD_KEYS = {"schema", "id", "unit_id", "text", "only_this_form", "provenance", "override", "history", "card_digest"}
PROVENANCE_KEYS = {"derived_from_unit", "unit_id", "unit_digest", "revision"}
OVERRIDE_KEYS = {"kind", "by", "reason", "previous_text", "unit_digest", "unit_revision"}
CARD_HISTORY_KEYS = {"action", "by", "reason", "previous_text", "new_text", "previous_only_this_form",
                     "new_only_this_form", "previous_unit_digest", "new_unit_digest", "previous_unit_revision",
                     "new_unit_revision", "source_changed", "preview_digest", "receipt_id"}
CARD_ACTIONS = ("writeback", "only_card", "reproject", "undo")
MODES = ("writeback", "only_card")
PREVIEW_KEYS = {"schema", "card_id", "unit_id", "mode", "old_text", "new_text", "card_diff", "source_diff",
                "affected", "expected", "base", "preview_digest"}
CARD_DIFF_KEYS = {"old_text", "new_text", "old_card_digest", "changed"}
SOURCE_DIFF_KEYS = {"unit_id", "old_text", "new_text", "old_unit_digest", "new_unit_digest", "old_revision", "new_revision"}
AFFECTED_KEYS = {"card_id", "only_this_form", "action", "current_text", "projected_text", "would_change"}
EXPECTED_KEYS = {"only_this_form", "source_changed", "other_cards_stale_after_apply"}
BASE_KEYS = {"card_digest", "unit_digest", "unit_revision"}
CARD_SNAPSHOT_KEYS = {"text", "only_this_form", "override", "card_digest"}
UNIT_SNAPSHOT_KEYS = {"text", "revision", "unit_digest"}
RECEIPT_KEYS = {"schema", "id", "card_id", "unit_id", "mode", "by", "reason", "preview_digest", "source_changed",
                "previous", "applied", "affected_card_ids", "receipt_digest"}
RECEIPT_SIDE_KEYS = {"card", "unit"}
UNDO_KEYS = {"schema", "id", "receipt_id", "receipt_digest", "card_id", "unit_id", "mode", "by", "reason",
             "restored_card_digest", "restored_unit_digest", "restored_unit_revision", "source_restored", "undo_digest"}
DERIVE_KEYS = {"schema", "action", "card_id", "unit_id", "idempotent", "card_digest", "unit_digest", "result_digest"}
APPLY_KEYS = {"schema", "applied", "receipt_id", "receipt_digest", "receipt_path", "card_id", "unit_id", "mode",
              "source_changed", "card_digest", "unit_digest", "unit_revision", "affected_card_ids", "apply_digest"}
REPROJECT_KEYS = {"schema", "action", "unit_id", "unit_revision", "unit_digest", "affected_card_ids",
                  "refreshed_card_ids", "unaffected_card_ids", "idempotent", "result_digest"}
SHOW_CARD_KEYS = {"card_id", "text", "only_this_form", "state", "card_digest"}
SHOW_KEYS = {"schema", "target", "target_kind", "state", "stale", "stale_reasons", "card", "unit", "cards",
             "show_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_COUNT_KEYS = {"units", "cards", "receipts", "undos", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "verify_digest"}
VERIFY_CHECKS = ["unit-closed", "unit-digest-chain", "card-closed", "card-digest", "card-history-chain",
                 "provenance-resolves", "receipt-closed", "receipt-digest", "undo-closed", "undo-digest"]

MAX_TEXT = 20000
MAX_TITLE = 120
MAX_REASON = 300
MAX_HISTORY = 500


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-WBS-003", message="card-writeback 存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _dg(value: Any) -> str:
    return digest(value)


def _without(obj: dict, key: str) -> dict:
    return {k: v for k, v in obj.items() if k != key}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _valid_text(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TEXT and bool(v.strip()) and "\x00" not in v


def _valid_title(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TITLE and v == v.strip() and not any(c in v for c in "\r\n\t\x00")


def _valid_reason(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(c in v for c in "\r\n\t\x00")


def _valid_by(v: Any) -> bool:
    return isinstance(v, str) and bool(BY_RE.fullmatch(v))


def _bad_const(token: str):
    raise ValueError("非法常量 " + token)


def _bad_float(token: str):
    raise ValueError("禁止浮点 " + token)


def _no_dup_pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("重复键 " + k)
        out[k] = v
    return out


def _parse_json(raw: bytes, what: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs,
                          parse_constant=_bad_const, parse_float=_bad_float)
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + str(exc)[:160])


def _read_obj(path: Path, what: str) -> dict:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _tamper(what + " 读取失败：" + str(exc)[:160])
    obj = _parse_json(raw, what)
    if not isinstance(obj, dict):
        _tamper(what + " 顶层不是 JSON 对象")
    return obj


def _canonical_file_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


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


def _write_obj(path: Path, obj: Any) -> None:
    _atomic_write(path, _canonical_file_bytes(obj))


# --------------------------------------------------------------------------- paths
def _unit_path(rootp: Path, uid: str) -> Path:
    return rootp / UNITS_DIR / (uid + ".json")


def _card_path(rootp: Path, cid: str) -> Path:
    return rootp / CARDS_DIR / (cid + ".json")


def _receipt_path(rootp: Path, rid: str) -> Path:
    return rootp / RECEIPTS_DIR / (rid + ".json")


def _undo_path(rootp: Path, uid: str) -> Path:
    return rootp / UNDOS_DIR / (uid + ".json")


def _check_unit_id(v: Any) -> str:
    if not isinstance(v, str) or not UNIT_ID_RE.fullmatch(v):
        _err("NF-WBS-001", "非法要点单元 id（需要 wu_<小写标识符>）：" + repr(v), path="$.unit")
    return v


def _check_card_id(v: Any) -> str:
    if not isinstance(v, str) or not CARD_ID_RE.fullmatch(v):
        _err("NF-WBS-001", "非法卡片 id（需要 wc_<小写标识符>）：" + repr(v), path="$.card")
    return v


# --------------------------------------------------------------------------- integrity checks
def _check_unit_shape(u: Any, *, expected_id: str | None = None) -> None:
    if not isinstance(u, dict) or set(u) != UNIT_KEYS:
        _tamper("nf-writeback-unit/1 closed 字段不符")
    if u.get("schema") != UNIT_SCHEMA:
        _tamper("unit.schema 不是 " + UNIT_SCHEMA)
    uid = u.get("id")
    if not isinstance(uid, str) or not UNIT_ID_RE.fullmatch(uid):
        _tamper("unit.id 非法")
    if expected_id is not None and uid != expected_id:
        _tamper("unit 文件名≠id")
    if not _valid_title(u.get("title")):
        _tamper("unit.title 非法")
    if not _valid_text(u.get("text")):
        _tamper("unit.text 非法")
    rev = u.get("revision")
    if not _is_int(rev) or rev < 1 or rev > MAX_HISTORY + 1:
        _tamper("unit.revision 非法")
    hist = u.get("history")
    if not isinstance(hist, list) or len(hist) > MAX_HISTORY or len(hist) != rev - 1:
        _tamper("unit.history 长度必须等于 revision-1")
    for i, h in enumerate(hist):
        if not isinstance(h, dict) or set(h) != UNIT_HISTORY_KEYS:
            _tamper("unit.history[%d] closed 字段不符" % i)
        if not _is_int(h.get("revision")) or h.get("revision") != i + 1:
            _tamper("unit.history[%d].revision 必须为 %d" % (i, i + 1))
        if not _valid_text(h.get("text")) or not _hex64(h.get("unit_digest")):
            _tamper("unit.history[%d] text/digest 非法" % i)
        prior = {"schema": UNIT_SCHEMA, "id": uid, "title": u["title"], "text": h["text"],
                 "revision": h["revision"], "history": copy.deepcopy(hist[:i])}
        if _dg(prior) != h["unit_digest"]:
            _tamper("unit.history[%d].unit_digest 与历史文本/前序历史不符" % i)
    if hist and u["text"] == hist[-1]["text"]:
        _tamper("unit 当前 text 与刚被替换的旧 text 相同")
    if _dg(_without(u, "unit_digest")) != u.get("unit_digest"):
        _tamper("unit.unit_digest 与内容不符")


def _check_override(o: Any, at: str) -> None:
    if not isinstance(o, dict) or set(o) != OVERRIDE_KEYS:
        _tamper(at + " closed 字段不符")
    if o.get("kind") != "local_override":
        _tamper(at + ".kind 必须为 local_override")
    if not _valid_by(o.get("by")) or not _valid_reason(o.get("reason")):
        _tamper(at + ".by/reason 非法")
    if not _valid_text(o.get("previous_text")):
        _tamper(at + ".previous_text 非法")
    if not _hex64(o.get("unit_digest")) or not _is_int(o.get("unit_revision")) or o["unit_revision"] < 1:
        _tamper(at + ".unit_digest/unit_revision 非法")


def _check_card_history_entry(h: Any, i: int) -> None:
    at = "card.history[%d]" % i
    if not isinstance(h, dict) or set(h) != CARD_HISTORY_KEYS:
        _tamper(at + " closed 字段不符")
    if h.get("action") not in CARD_ACTIONS:
        _tamper(at + ".action 非法")
    if not _valid_by(h.get("by")) or not _valid_reason(h.get("reason")):
        _tamper(at + ".by/reason 非法")
    if not _valid_text(h.get("previous_text")) or not _valid_text(h.get("new_text")):
        _tamper(at + " 文本非法")
    for k in ("previous_only_this_form", "new_only_this_form", "source_changed"):
        if not isinstance(h.get(k), bool):
            _tamper(at + "." + k + " 必须为 bool")
    for k in ("previous_unit_digest", "new_unit_digest"):
        if not _hex64(h.get(k)):
            _tamper(at + "." + k + " 非法")
    for k in ("previous_unit_revision", "new_unit_revision"):
        if not _is_int(h.get(k)) or h[k] < 1:
            _tamper(at + "." + k + " 非法")
    if h.get("preview_digest") is not None and not _hex64(h.get("preview_digest")):
        _tamper(at + ".preview_digest 非法")
    if h.get("receipt_id") is not None and (not isinstance(h.get("receipt_id"), str) or not RECEIPT_ID_RE.fullmatch(h["receipt_id"])):
        _tamper(at + ".receipt_id 非法")
    if h["action"] == "writeback":
        if not (h["source_changed"] and h["new_only_this_form"] is False and h["preview_digest"] and h["receipt_id"]):
            _tamper(at + " writeback 记录标志不符")
    elif h["action"] == "only_card":
        if not (not h["source_changed"] and h["new_only_this_form"] is True and h["preview_digest"]
                and h["receipt_id"] and h["previous_unit_digest"] == h["new_unit_digest"]
                and h["previous_unit_revision"] == h["new_unit_revision"]):
            _tamper(at + " only_card 记录标志不符")
    elif h["action"] == "reproject":
        if not (not h["source_changed"] and h["previous_only_this_form"] is False
                and h["new_only_this_form"] is False and h["preview_digest"] is None and h["receipt_id"] is None):
            _tamper(at + " reproject 记录标志不符")
    elif h["action"] == "undo":
        if h["receipt_id"] is None or h["preview_digest"] is not None or h["source_changed"] != (h["new_unit_digest"] != h["previous_unit_digest"]):
            _tamper(at + " undo 记录标志不符")


def _check_card_shape(c: Any, *, expected_id: str | None = None) -> None:
    if not isinstance(c, dict):
        _tamper("card 顶层不是对象")
    keys = set(c)
    if not (CARD_KEYS - {"override"} <= keys <= CARD_KEYS):
        _tamper("nf-writeback-card/1 closed 字段不符")
    if c.get("schema") != CARD_SCHEMA:
        _tamper("card.schema 不是 " + CARD_SCHEMA)
    cid = c.get("id")
    if not isinstance(cid, str) or not CARD_ID_RE.fullmatch(cid):
        _tamper("card.id 非法")
    if expected_id is not None and cid != expected_id:
        _tamper("card 文件名≠id")
    if not isinstance(c.get("unit_id"), str) or not UNIT_ID_RE.fullmatch(c["unit_id"]):
        _tamper("card.unit_id 非法")
    if not _valid_text(c.get("text")):
        _tamper("card.text 非法")
    only = c.get("only_this_form")
    if not isinstance(only, bool):
        _tamper("card.only_this_form 必须为 bool")
    prov = c.get("provenance")
    if not isinstance(prov, dict) or set(prov) != PROVENANCE_KEYS:
        _tamper("card.provenance closed 字段不符")
    if prov.get("derived_from_unit") is not True:
        _tamper("card.provenance.derived_from_unit 必须为 true")
    if prov.get("unit_id") != c["unit_id"]:
        _tamper("card.provenance.unit_id 与 card.unit_id 不一致")
    if not _hex64(prov.get("unit_digest")):
        _tamper("card.provenance.unit_digest 非法")
    if not _is_int(prov.get("revision")) or prov["revision"] < 1:
        _tamper("card.provenance.revision 非法")
    if only:
        if "override" not in c:
            _tamper("only_this_form=true 的卡片必须有 override.local_override 记录")
        _check_override(c["override"], "card.override")
    elif "override" in c:
        _tamper("only_this_form=false 的卡片不得带 override")
    hist = c.get("history")
    if not isinstance(hist, list) or len(hist) > MAX_HISTORY:
        _tamper("card.history 非法")
    for i, h in enumerate(hist):
        _check_card_history_entry(h, i)
    for i in range(1, len(hist)):
        p, h = hist[i - 1], hist[i]
        if (h["previous_text"] != p["new_text"] or h["previous_only_this_form"] != p["new_only_this_form"]
                or h["previous_unit_digest"] != p["new_unit_digest"]
                or h["previous_unit_revision"] != p["new_unit_revision"]):
            _tamper("card.history[%d] 的 previous 与上一条 new 不衔接" % i)
    if hist:
        last = hist[-1]
        if (last["new_text"] != c["text"] or last["new_only_this_form"] != only
                or last["new_unit_digest"] != prov["unit_digest"] or last["new_unit_revision"] != prov["revision"]):
            _tamper("card.history 末条 new 与当前卡片/provenance 不一致")
    else:
        if only:
            _tamper("only_this_form=true 的卡片必须来自一次 only_card 写入（history 非空）")
    if _dg(_without(c, "card_digest")) != c.get("card_digest"):
        _tamper("card.card_digest 与内容不符")


def _check_card_snapshot(s: Any, at: str) -> None:
    if not isinstance(s, dict):
        _tamper(at + " 不是对象")
    keys = set(s)
    if not (CARD_SNAPSHOT_KEYS - {"override"} <= keys <= CARD_SNAPSHOT_KEYS):
        _tamper(at + " closed 字段不符")
    if not _valid_text(s.get("text")) or not isinstance(s.get("only_this_form"), bool) or not _hex64(s.get("card_digest")):
        _tamper(at + " 字段非法")
    if s["only_this_form"]:
        if "override" not in s:
            _tamper(at + " only_this_form=true 缺 override")
        _check_override(s["override"], at + ".override")
    elif "override" in s:
        _tamper(at + " only_this_form=false 不得带 override")


def _check_unit_snapshot(s: Any, at: str) -> None:
    if not isinstance(s, dict) or set(s) != UNIT_SNAPSHOT_KEYS:
        _tamper(at + " closed 字段不符")
    if not _valid_text(s.get("text")) or not _is_int(s.get("revision")) or s["revision"] < 1 or not _hex64(s.get("unit_digest")):
        _tamper(at + " 字段非法")


def _receipt_id(card_id: str, preview_digest: str, by: str, reason: str) -> str:
    return "wr_" + _dg({"card_id": card_id, "preview_digest": preview_digest, "by": by, "reason": reason})[:16]


def _check_receipt_shape(r: Any, *, expected_id: str | None = None) -> None:
    if not isinstance(r, dict) or set(r) != RECEIPT_KEYS:
        _tamper("nf-writeback-receipt/1 closed 字段不符")
    if r.get("schema") != RECEIPT_SCHEMA:
        _tamper("receipt.schema 不符")
    rid = r.get("id")
    if not isinstance(rid, str) or not RECEIPT_ID_RE.fullmatch(rid):
        _tamper("receipt.id 非法")
    if expected_id is not None and rid != expected_id:
        _tamper("receipt 文件名≠id")
    if not isinstance(r.get("card_id"), str) or not CARD_ID_RE.fullmatch(r["card_id"]):
        _tamper("receipt.card_id 非法")
    if not isinstance(r.get("unit_id"), str) or not UNIT_ID_RE.fullmatch(r["unit_id"]):
        _tamper("receipt.unit_id 非法")
    if r.get("mode") not in MODES:
        _tamper("receipt.mode 非法")
    if not _valid_by(r.get("by")) or not _valid_reason(r.get("reason")):
        _tamper("receipt.by/reason 非法")
    if not _hex64(r.get("preview_digest")):
        _tamper("receipt.preview_digest 非法")
    if not isinstance(r.get("source_changed"), bool):
        _tamper("receipt.source_changed 必须为 bool")
    for side in ("previous", "applied"):
        part = r.get(side)
        if not isinstance(part, dict) or set(part) != RECEIPT_SIDE_KEYS:
            _tamper("receipt.%s closed 字段不符" % side)
        _check_card_snapshot(part.get("card"), "receipt.%s.card" % side)
        _check_unit_snapshot(part.get("unit"), "receipt.%s.unit" % side)
    aff = r.get("affected_card_ids")
    if not isinstance(aff, list) or any(not isinstance(x, str) or not CARD_ID_RE.fullmatch(x) for x in aff):
        _tamper("receipt.affected_card_ids 非法")
    if len(set(aff)) != len(aff) or aff != sorted(aff):
        _tamper("receipt.affected_card_ids 必须唯一且升序")
    if rid != _receipt_id(r["card_id"], r["preview_digest"], r["by"], r["reason"]):
        _tamper("receipt.id 与内容派生不符")
    prev_u, app_u = r["previous"]["unit"], r["applied"]["unit"]
    prev_c, app_c = r["previous"]["card"], r["applied"]["card"]
    if r["mode"] == "writeback":
        if not (r["source_changed"] and app_u["revision"] == prev_u["revision"] + 1 and app_u["text"] != prev_u["text"]):
            _tamper("receipt writeback 的 source_changed/revision/文本不符")
    else:
        if not (not r["source_changed"] and app_u == prev_u and aff == []):
            _tamper("receipt only_card 的源快照/affected 不符")
    if _dg(_without(r, "receipt_digest")) != r.get("receipt_digest"):
        _tamper("receipt.receipt_digest 与内容不符")


def _undo_id(receipt_id: str, by: str, reason: str, restored_card_digest: str) -> str:
    return "wru_" + _dg({"receipt_id": receipt_id, "by": by, "reason": reason,
                         "restored_card_digest": restored_card_digest})[:16]


def _check_undo_shape(u: Any, *, expected_id: str | None = None) -> None:
    if not isinstance(u, dict) or set(u) != UNDO_KEYS:
        _tamper("nf-writeback-undo/1 closed 字段不符")
    if u.get("schema") != UNDO_SCHEMA:
        _tamper("undo.schema 不符")
    uid = u.get("id")
    if not isinstance(uid, str) or not UNDO_ID_RE.fullmatch(uid):
        _tamper("undo.id 非法")
    if expected_id is not None and uid != expected_id:
        _tamper("undo 文件名≠id")
    if not isinstance(u.get("receipt_id"), str) or not RECEIPT_ID_RE.fullmatch(u["receipt_id"]):
        _tamper("undo.receipt_id 非法")
    if not _hex64(u.get("receipt_digest")):
        _tamper("undo.receipt_digest 非法")
    if not isinstance(u.get("card_id"), str) or not CARD_ID_RE.fullmatch(u["card_id"]):
        _tamper("undo.card_id 非法")
    if not isinstance(u.get("unit_id"), str) or not UNIT_ID_RE.fullmatch(u["unit_id"]):
        _tamper("undo.unit_id 非法")
    if u.get("mode") not in MODES:
        _tamper("undo.mode 非法")
    if not _valid_by(u.get("by")) or not _valid_reason(u.get("reason")):
        _tamper("undo.by/reason 非法")
    if not _hex64(u.get("restored_card_digest")) or not _hex64(u.get("restored_unit_digest")):
        _tamper("undo.restored digests 非法")
    if not _is_int(u.get("restored_unit_revision")) or u["restored_unit_revision"] < 1:
        _tamper("undo.restored_unit_revision 非法")
    if not isinstance(u.get("source_restored"), bool) or u["source_restored"] != (u["mode"] == "writeback"):
        _tamper("undo.source_restored 不符")
    if uid != _undo_id(u["receipt_id"], u["by"], u["reason"], u["restored_card_digest"]):
        _tamper("undo.id 与内容派生不符")
    if _dg(_without(u, "undo_digest")) != u.get("undo_digest"):
        _tamper("undo.undo_digest 与内容不符")


# --------------------------------------------------------------------------- loading
def _load_unit(rootp: Path, uid: Any) -> dict:
    uid = _check_unit_id(uid)
    path = _unit_path(rootp, uid)
    if not path.is_file():
        _err("NF-WBS-002", "要点单元不存在：" + uid + "（期望 " + UNITS_DIR + "/" + uid + ".json）")
    u = _read_obj(path, "要点单元 " + uid)
    _check_unit_shape(u, expected_id=uid)
    return u


def _load_card(rootp: Path, cid: Any) -> dict:
    cid = _check_card_id(cid)
    path = _card_path(rootp, cid)
    if not path.is_file():
        _err("NF-WBS-002", "卡片不存在：" + cid + "（期望 " + CARDS_DIR + "/" + cid + ".json）")
    c = _read_obj(path, "卡片 " + cid)
    _check_card_shape(c, expected_id=cid)
    return c


def _load_receipt(rootp: Path, rid: Any) -> dict:
    if not isinstance(rid, str) or not RECEIPT_ID_RE.fullmatch(rid):
        _err("NF-WBS-001", "非法回执 id（需要 wr_<16hex>）：" + repr(rid), path="$.receipt")
    path = _receipt_path(rootp, rid)
    if not path.is_file():
        _err("NF-WBS-002", "回执不存在：" + rid)
    r = _read_obj(path, "回执 " + rid)
    _check_receipt_shape(r, expected_id=rid)
    return r


def _load_undo(rootp: Path, uid: Any) -> dict:
    if not isinstance(uid, str) or not UNDO_ID_RE.fullmatch(uid):
        _err("NF-WBS-001", "非法撤销记录 id（需要 wru_<16hex>）：" + repr(uid), path="$.undo")
    path = _undo_path(rootp, uid)
    if not path.is_file():
        _err("NF-WBS-002", "撤销记录不存在：" + uid)
    u = _read_obj(path, "撤销记录 " + uid)
    _check_undo_shape(u, expected_id=uid)
    return u


def _iter_cards(rootp: Path) -> list[dict]:
    d = rootp / CARDS_DIR
    if not d.is_dir():
        return []
    return [_load_card(rootp, p.stem) for p in sorted(d.glob("*.json")) if p.is_file()]


def _iter_units(rootp: Path) -> list[dict]:
    d = rootp / UNITS_DIR
    if not d.is_dir():
        return []
    return [_load_unit(rootp, p.stem) for p in sorted(d.glob("*.json")) if p.is_file()]


def _iter_receipts(rootp: Path) -> list[dict]:
    d = rootp / RECEIPTS_DIR
    if not d.is_dir():
        return []
    return [_load_receipt(rootp, p.stem) for p in sorted(d.glob("*.json")) if p.is_file()]


def _iter_undos(rootp: Path) -> list[dict]:
    d = rootp / UNDOS_DIR
    if not d.is_dir():
        return []
    return [_load_undo(rootp, p.stem) for p in sorted(d.glob("*.json")) if p.is_file()]


def _card_state(card: dict, unit: dict) -> tuple[str, list[str]]:
    """current | stale；非 only_this_form 卡片必须与当前 unit 精确一致，否则 stale 或 tamper。"""
    if card["provenance"]["unit_id"] != unit["id"] or card["unit_id"] != unit["id"]:
        _tamper("卡片 provenance.unit_id 与解析到的源单元不一致")
    if card["only_this_form"]:
        return "current", []
    prov = card["provenance"]
    if prov["unit_digest"] != unit["unit_digest"] or prov["revision"] != unit["revision"]:
        return "stale", ["source-unit-changed"]
    if card["text"] != unit["text"]:
        _tamper("only_this_form=false 的卡片 text 与当前源单元 text 不一致")
    return "current", []


def _other_cards(rootp: Path, unit_id: str, exclude: str | None = None) -> list[dict]:
    return [c for c in _iter_cards(rootp) if c["unit_id"] == unit_id and c["id"] != exclude]


# --------------------------------------------------------------------------- derive
def derive(root: Any, unit_id: Any, card_id: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        _err("NF-WBS-004", "card-writeback derive 是写操作：须显式 --confirm（未写任何文件）")
    rootp = Path(root)
    card_id = _check_card_id(card_id)
    unit = _load_unit(rootp, unit_id)
    path = _card_path(rootp, card_id)
    card: dict[str, Any] = {
        "schema": CARD_SCHEMA, "id": card_id, "unit_id": unit["id"], "text": unit["text"],
        "only_this_form": False,
        "provenance": {"derived_from_unit": True, "unit_id": unit["id"], "unit_digest": unit["unit_digest"],
                       "revision": unit["revision"]},
        "history": [],
    }
    card["card_digest"] = _dg(card)
    idem = False
    if path.exists():
        existing = _load_card(rootp, card_id)
        if existing == card:
            idem = True
        else:
            _err("NF-WBS-001", "卡片 " + card_id + " 已存在且内容不同；derive 不覆盖既有卡片（换一个 --card id）")
    else:
        _write_obj(path, card)
    res: dict[str, Any] = {
        "schema": DERIVE_SCHEMA, "action": "derive", "card_id": card_id, "unit_id": unit["id"],
        "idempotent": idem, "card_digest": card["card_digest"], "unit_digest": unit["unit_digest"],
    }
    res["result_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- unit create
def _read_unit_draft(file: Any) -> Any:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        try:
            raw = Path(str(file)).read_bytes()
        except OSError as exc:
            _err("NF-WBS-002", "无法读取要点单元草稿：" + str(file) + "（" + str(exc)[:120] + "）")
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err("NF-WBS-001", "要点单元草稿不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:140])


def create_unit(root: Any, file: Any, *, confirm: bool = False) -> dict:
    """写（须 --confirm）：从 nf-writeback-unit/1 草稿创建 revision=1 要点单元；幂等/不覆盖已有不同内容。"""
    if not confirm:
        _err("NF-WBS-004", "card-writeback unit-create 是写操作：须显式 --confirm（未写任何文件）")
    draft = _read_unit_draft(file)
    if not isinstance(draft, dict):
        _err("NF-WBS-001", "要点单元草稿非法：顶层必须是 JSON 对象", path="$.file")
    allowed = {"schema", "id", "title", "text", "unit_digest"}
    extra = sorted(set(draft) - allowed)
    if extra:
        _err("NF-WBS-001", "要点单元草稿只能含 {schema,id,title,text,unit_digest?}（revision/history 由本命令生成），多出 " + str(extra), path="$.file")
    missing = sorted({"schema", "id", "title", "text"} - set(draft))
    if missing:
        _err("NF-WBS-001", "要点单元草稿缺字段 " + str(missing), path="$.file")
    if draft["schema"] != UNIT_SCHEMA:
        _err("NF-WBS-001", "unit.schema 必须为 " + UNIT_SCHEMA, path="$.schema")
    uid = _check_unit_id(draft["id"])
    if not _valid_title(draft["title"]):
        _err("NF-WBS-001", "unit.title 必须是 1.." + str(MAX_TITLE) + " 单行非空文本", path="$.title")
    if not _valid_text(draft["text"]):
        _err("NF-WBS-001", "unit.text 必须是 1.." + str(MAX_TEXT) + " 非空文本（无 NUL）", path="$.text")
    unit: dict[str, Any] = {"schema": UNIT_SCHEMA, "id": uid, "title": draft["title"], "text": draft["text"],
                            "revision": 1, "history": []}
    want_digest = _dg(unit)
    if "unit_digest" in draft and draft["unit_digest"] != want_digest:
        _err("NF-WBS-001", "unit_digest 与草稿内容复算不一致（期望 " + want_digest + "）", path="$.unit_digest")
    unit["unit_digest"] = want_digest
    _check_unit_shape(unit, expected_id=uid)
    rootp = Path(root)
    path = _unit_path(rootp, uid)
    if path.is_symlink():
        _tamper("目标要点单元路径是符号链接：" + UNITS_DIR + "/" + uid + ".json")
    idem = False
    if path.exists():
        existing = _load_unit(rootp, uid)
        if existing == unit:
            idem = True
        else:
            _err("NF-WBS-001", "要点单元 " + uid + " 已存在且内容不同；unit-create 不覆盖既有单元（换一个 id）")
    else:
        _write_obj(path, unit)
    res: dict[str, Any] = {
        "schema": UNIT_CREATE_SCHEMA, "action": "unit-create", "unit_id": uid, "idempotent": idem,
        "unit_digest": unit["unit_digest"], "revision": 1, "path": UNITS_DIR + "/" + uid + ".json",
    }
    res["result_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- preview
def _unit_after_writeback(unit: dict, new_text: str) -> dict:
    n = copy.deepcopy(unit)
    n["history"].append({"revision": unit["revision"], "text": unit["text"], "unit_digest": unit["unit_digest"]})
    n["revision"] = unit["revision"] + 1
    n["text"] = new_text
    n["unit_digest"] = _dg(_without(n, "unit_digest"))
    return n


def _validate_mode_text(mode: Any, text: Any) -> tuple[str, str]:
    if mode not in MODES:
        _err("NF-WBS-001", "非法 --mode（只支持 writeback | only_card）：" + repr(mode), path="$.mode")
    if not _valid_text(text):
        _err("NF-WBS-001", "新文本非法：须为 1..%d 字符的非纯空白字符串（不含 NUL）" % MAX_TEXT, path="$.text")
    return mode, text


def _preview_compute(rootp: Path, card_id: Any, mode: Any, text: Any, *, for_apply: bool = False) -> tuple[dict, dict, dict, list[dict]]:
    mode, new_text = _validate_mode_text(mode, text)
    card = _load_card(rootp, card_id)
    unit = _load_unit(rootp, card["unit_id"])
    state, reasons = _card_state(card, unit)
    if state == "stale":
        _err("NF-WBS-005", "卡片 " + card["id"] + " 相对当前源单元 " + unit["id"] + " 已 stale（"
             + ",".join(reasons) + "）；先 nf card-writeback reproject " + unit["id"]
             + " --confirm --by human:<name> --reason <原因> 刷新受影响卡片后再编辑")
    if new_text == card["text"]:
        if for_apply:
            _err("NF-WBS-005", "旧预览已 stale/已被应用：新文本已等于当前卡片文本，该预览不可能再产生改动（未写任何文件）；请重新 preview")
        _err("NF-WBS-001", "新文本与卡片当前文本相同：没有可预览/应用的改动", path="$.text")
    others = _other_cards(rootp, unit["id"], exclude=card["id"])
    source_diff = None
    affected: list[dict] = []
    stale_after: list[str] = []
    if mode == "writeback":
        new_unit = _unit_after_writeback(unit, new_text)
        source_diff = {
            "unit_id": unit["id"], "old_text": unit["text"], "new_text": new_text,
            "old_unit_digest": unit["unit_digest"], "new_unit_digest": new_unit["unit_digest"],
            "old_revision": unit["revision"], "new_revision": new_unit["revision"],
        }
        for oc in sorted(others, key=lambda x: x["id"]):
            if oc["only_this_form"]:
                affected.append({"card_id": oc["id"], "only_this_form": True, "action": "keep_local_override",
                                 "current_text": oc["text"], "projected_text": oc["text"], "would_change": False})
            else:
                would = (oc["text"] != new_text or oc["provenance"]["unit_digest"] != new_unit["unit_digest"]
                         or oc["provenance"]["revision"] != new_unit["revision"])
                affected.append({"card_id": oc["id"], "only_this_form": False, "action": "reproject_after_writeback",
                                 "current_text": oc["text"], "projected_text": new_text, "would_change": would})
                stale_after.append(oc["id"])
    preview: dict[str, Any] = {
        "schema": PREVIEW_SCHEMA, "card_id": card["id"], "unit_id": unit["id"], "mode": mode,
        "old_text": card["text"], "new_text": new_text,
        "card_diff": {"old_text": card["text"], "new_text": new_text, "old_card_digest": card["card_digest"],
                      "changed": True},
        "source_diff": source_diff,
        "affected": affected,
        "expected": {"only_this_form": mode == "only_card", "source_changed": mode == "writeback",
                     "other_cards_stale_after_apply": stale_after},
        "base": {"card_digest": card["card_digest"], "unit_digest": unit["unit_digest"],
                 "unit_revision": unit["revision"]},
    }
    preview["preview_digest"] = _dg(preview)
    return preview, card, unit, others


def preview(root: Any, card_id: Any, *, mode: Any, text: Any) -> dict:
    return _preview_compute(Path(root), card_id, mode, text)[0]


# --------------------------------------------------------------------------- apply
def apply(root: Any, card_id: Any, *, mode: Any, text: Any, preview_digest: Any = None, confirm: bool = False,
          by: Any = None, reason: Any = None) -> dict:
    if not confirm:
        _err("NF-WBS-004", "card-writeback apply 是写操作：须显式 --confirm（未写任何文件）")
    if not _valid_by(by):
        _err("NF-WBS-001", "apply 须具名 --by human:<name>（例 human:editor；未写任何文件）", path="$.by")
    if not _valid_reason(reason):
        _err("NF-WBS-001", "apply 须非空 --reason（1..%d 字符、去首尾空白、无换行/制表/NUL；未写任何文件）" % MAX_REASON,
             path="$.reason")
    if not _hex64(preview_digest):
        _err("NF-WBS-001", "apply 须带 preview 返回的 --preview-digest（64 位小写 hex；未写任何文件）", path="$.preview_digest")
    rootp = Path(root)
    preview_obj, card, unit, _ = _preview_compute(rootp, card_id, mode, text, for_apply=True)
    if preview_obj["preview_digest"] != preview_digest:
        _err("NF-WBS-005", "旧预览已 stale：当前卡片/源/文本重算的 preview_digest 与给定值不符（未写任何文件）；请重新 preview 再 apply")
    rid = _receipt_id(card["id"], preview_digest, by, reason)
    rpath = _receipt_path(rootp, rid)
    if rpath.exists():
        _err("NF-WBS-003", "回执 id 碰撞/已存在：" + rid + "（未写任何文件）")
    new_hist = {
        "action": mode, "by": by, "reason": reason, "previous_text": card["text"], "new_text": text,
        "previous_only_this_form": card["only_this_form"], "new_only_this_form": mode == "only_card",
        "previous_unit_digest": unit["unit_digest"], "previous_unit_revision": unit["revision"],
        "source_changed": mode == "writeback", "preview_digest": preview_digest, "receipt_id": rid,
    }
    new_card = copy.deepcopy(card)
    new_unit: dict | None = None
    affected_ids: list[str] = []
    if mode == "writeback":
        new_unit = _unit_after_writeback(unit, text)
        new_hist["new_unit_digest"] = new_unit["unit_digest"]
        new_hist["new_unit_revision"] = new_unit["revision"]
        new_card["text"] = text
        new_card["only_this_form"] = False
        new_card.pop("override", None)
        new_card["provenance"] = {"derived_from_unit": True, "unit_id": unit["id"],
                                  "unit_digest": new_unit["unit_digest"], "revision": new_unit["revision"]}
        affected_ids = [a["card_id"] for a in preview_obj["affected"] if a["action"] == "reproject_after_writeback"]
    else:
        new_hist["new_unit_digest"] = unit["unit_digest"]
        new_hist["new_unit_revision"] = unit["revision"]
        new_card["text"] = text
        new_card["only_this_form"] = True
        new_card["override"] = {"kind": "local_override", "by": by, "reason": reason,
                                "previous_text": card["text"], "unit_digest": unit["unit_digest"],
                                "unit_revision": unit["revision"]}
    new_card["history"].append(new_hist)
    new_card["card_digest"] = _dg(_without(new_card, "card_digest"))
    _check_card_shape(new_card)
    final_unit = new_unit if new_unit is not None else unit
    prev_card_snap: dict[str, Any] = {"text": card["text"], "only_this_form": card["only_this_form"],
                                      "card_digest": card["card_digest"]}
    if "override" in card:
        prev_card_snap["override"] = copy.deepcopy(card["override"])
    app_card_snap: dict[str, Any] = {"text": new_card["text"], "only_this_form": new_card["only_this_form"],
                                     "card_digest": new_card["card_digest"]}
    if "override" in new_card:
        app_card_snap["override"] = copy.deepcopy(new_card["override"])
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA, "id": rid, "card_id": card["id"], "unit_id": unit["id"], "mode": mode,
        "by": by, "reason": reason, "preview_digest": preview_digest, "source_changed": mode == "writeback",
        "previous": {"card": prev_card_snap,
                     "unit": {"text": unit["text"], "revision": unit["revision"], "unit_digest": unit["unit_digest"]}},
        "applied": {"card": app_card_snap,
                    "unit": {"text": final_unit["text"], "revision": final_unit["revision"],
                             "unit_digest": final_unit["unit_digest"]}},
        "affected_card_ids": sorted(affected_ids),
    }
    receipt["receipt_digest"] = _dg(receipt)
    _check_receipt_shape(receipt)
    # all validation done in memory: now write
    if new_unit is not None:
        _write_obj(_unit_path(rootp, unit["id"]), new_unit)
    _write_obj(_card_path(rootp, card["id"]), new_card)
    _write_obj(rpath, receipt)
    res: dict[str, Any] = {
        "schema": APPLY_SCHEMA, "applied": True, "receipt_id": rid, "receipt_digest": receipt["receipt_digest"],
        "receipt_path": RECEIPTS_DIR + "/" + rid + ".json", "card_id": card["id"], "unit_id": unit["id"],
        "mode": mode, "source_changed": mode == "writeback", "card_digest": new_card["card_digest"],
        "unit_digest": final_unit["unit_digest"], "unit_revision": final_unit["revision"],
        "affected_card_ids": sorted(affected_ids),
    }
    res["apply_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- reproject
def reproject(root: Any, target: Any, *, confirm: bool = False, by: Any = None, reason: Any = None) -> dict:
    if not confirm:
        _err("NF-WBS-004", "card-writeback reproject 是写操作：须显式 --confirm（未写任何文件）")
    if not _valid_by(by):
        _err("NF-WBS-001", "reproject 须具名 --by human:<name>（未写任何文件）", path="$.by")
    if not _valid_reason(reason):
        _err("NF-WBS-001", "reproject 须非空 --reason（未写任何文件）", path="$.reason")
    rootp = Path(root)
    if isinstance(target, str) and CARD_ID_RE.fullmatch(target):
        anchor = _load_card(rootp, target)
        uid = anchor["unit_id"]
    elif isinstance(target, str) and UNIT_ID_RE.fullmatch(target):
        uid = target
    else:
        _err("NF-WBS-001", "reproject 目标须为 wu_<...> 或 wc_<...>：" + repr(target), path="$.target")
    unit = _load_unit(rootp, uid)
    cards = [c for c in _iter_cards(rootp) if c["unit_id"] == uid]
    affected: list[dict] = []
    unaffected: list[str] = []
    for c in sorted(cards, key=lambda x: x["id"]):
        if c["only_this_form"]:
            unaffected.append(c["id"])
            continue
        prov = c["provenance"]
        if prov["unit_digest"] != unit["unit_digest"] or prov["revision"] != unit["revision"]:
            affected.append(c)
        else:
            if c["text"] != unit["text"]:
                _tamper("only_this_form=false 的卡片 " + c["id"] + " text 与源单元不一致")
            unaffected.append(c["id"])
    refreshed: list[dict] = []
    for c in affected:
        old_prov = c["provenance"]
        nc = copy.deepcopy(c)
        nc["history"].append({
            "action": "reproject", "by": by, "reason": reason, "previous_text": c["text"], "new_text": unit["text"],
            "previous_only_this_form": False, "new_only_this_form": False,
            "previous_unit_digest": old_prov["unit_digest"], "new_unit_digest": unit["unit_digest"],
            "previous_unit_revision": old_prov["revision"], "new_unit_revision": unit["revision"],
            "source_changed": False, "preview_digest": None, "receipt_id": None,
        })
        nc["text"] = unit["text"]
        nc["only_this_form"] = False
        nc.pop("override", None)
        nc["provenance"] = {"derived_from_unit": True, "unit_id": uid, "unit_digest": unit["unit_digest"],
                            "revision": unit["revision"]}
        nc["card_digest"] = _dg(_without(nc, "card_digest"))
        _check_card_shape(nc)
        refreshed.append(nc)
    for nc in refreshed:
        _write_obj(_card_path(rootp, nc["id"]), nc)
    res: dict[str, Any] = {
        "schema": REPROJECT_SCHEMA, "action": "reproject", "unit_id": uid, "unit_revision": unit["revision"],
        "unit_digest": unit["unit_digest"], "affected_card_ids": sorted(c["id"] for c in affected),
        "refreshed_card_ids": sorted(c["id"] for c in refreshed), "unaffected_card_ids": sorted(unaffected),
        "idempotent": not affected,
    }
    res["result_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- undo
def undo(root: Any, receipt_id: Any, *, confirm: bool = False, by: Any = None, reason: Any = None) -> dict:
    if not confirm:
        _err("NF-WBS-004", "card-writeback undo 是写操作：须显式 --confirm（未写任何文件）")
    if not _valid_by(by):
        _err("NF-WBS-001", "undo 须具名 --by human:<name>（未写任何文件）", path="$.by")
    if not _valid_reason(reason):
        _err("NF-WBS-001", "undo 须非空 --reason（未写任何文件）", path="$.reason")
    rootp = Path(root)
    receipt = _load_receipt(rootp, receipt_id)
    card = _load_card(rootp, receipt["card_id"])
    unit = _load_unit(rootp, receipt["unit_id"])
    state_ok = card["card_digest"] == receipt["applied"]["card"]["card_digest"]
    if receipt["mode"] == "writeback":
        state_ok = state_ok and unit["unit_digest"] == receipt["applied"]["unit"]["unit_digest"]
    if not state_ok:
        _err("NF-WBS-005", "undo stale：卡片" + ("或源单元" if receipt["mode"] == "writeback" else "")
             + "已不是该回执应用后的状态（之后又被修改/已撤销），拒绝覆盖（未写任何文件）")
    if card["provenance"]["unit_id"] != unit["id"]:
        _tamper("卡片 provenance.unit_id 与回执源单元不一致")
    prev_card = receipt["previous"]["card"]
    source_restored = receipt["mode"] == "writeback"
    if source_restored:
        restored_unit = copy.deepcopy(unit)
        restored_unit["history"].append({"revision": unit["revision"], "text": unit["text"],
                                         "unit_digest": unit["unit_digest"]})
        restored_unit["revision"] = unit["revision"] + 1
        restored_unit["text"] = receipt["previous"]["unit"]["text"]
        restored_unit["unit_digest"] = _dg(_without(restored_unit, "unit_digest"))
        _check_unit_shape(restored_unit)
        prov = {"derived_from_unit": True, "unit_id": unit["id"], "unit_digest": restored_unit["unit_digest"],
                "revision": restored_unit["revision"]}
        prev_ud, prev_ur = unit["unit_digest"], unit["revision"]
        new_ud, new_ur = restored_unit["unit_digest"], restored_unit["revision"]
    else:
        restored_unit = unit
        prov = copy.deepcopy(card["provenance"])
        prev_ud, prev_ur = prov["unit_digest"], prov["revision"]
        new_ud, new_ur = prev_ud, prev_ur
    new_card = copy.deepcopy(card)
    new_card["text"] = prev_card["text"]
    new_card["only_this_form"] = prev_card["only_this_form"]
    if "override" in prev_card:
        new_card["override"] = copy.deepcopy(prev_card["override"])
    else:
        new_card.pop("override", None)
    new_card["provenance"] = prov
    new_card["history"].append({
        "action": "undo", "by": by, "reason": reason, "previous_text": card["text"], "new_text": prev_card["text"],
        "previous_only_this_form": card["only_this_form"], "new_only_this_form": prev_card["only_this_form"],
        "previous_unit_digest": prev_ud, "new_unit_digest": new_ud,
        "previous_unit_revision": prev_ur, "new_unit_revision": new_ur,
        "source_changed": source_restored, "preview_digest": None, "receipt_id": receipt["id"],
    })
    new_card["card_digest"] = _dg(_without(new_card, "card_digest"))
    _check_card_shape(new_card)
    uid = _undo_id(receipt["id"], by, reason, new_card["card_digest"])
    upath = _undo_path(rootp, uid)
    if upath.exists():
        _err("NF-WBS-003", "撤销记录 id 碰撞/已存在：" + uid + "（未写任何文件）")
    rec: dict[str, Any] = {
        "schema": UNDO_SCHEMA, "id": uid, "receipt_id": receipt["id"], "receipt_digest": receipt["receipt_digest"],
        "card_id": card["id"], "unit_id": unit["id"], "mode": receipt["mode"], "by": by, "reason": reason,
        "restored_card_digest": new_card["card_digest"], "restored_unit_digest": restored_unit["unit_digest"],
        "restored_unit_revision": restored_unit["revision"], "source_restored": source_restored,
    }
    rec["undo_digest"] = _dg(rec)
    _check_undo_shape(rec)
    if source_restored:
        _write_obj(_unit_path(rootp, unit["id"]), restored_unit)
    _write_obj(_card_path(rootp, card["id"]), new_card)
    _write_obj(upath, rec)
    return rec


# --------------------------------------------------------------------------- show
def show(root: Any, target: Any) -> dict:
    rootp = Path(root)
    if isinstance(target, str) and CARD_ID_RE.fullmatch(target):
        kind = "card"
        card = _load_card(rootp, target)
        unit = _load_unit(rootp, card["unit_id"])
        state, reasons = _card_state(card, unit)
        all_cards = [c for c in _iter_cards(rootp) if c["unit_id"] == unit["id"]]
        summaries = []
        for c in sorted(all_cards, key=lambda x: x["id"]):
            st, rs = _card_state(c, unit)
            summaries.append({"card_id": c["id"], "text": c["text"], "only_this_form": c["only_this_form"],
                              "state": st, "card_digest": c["card_digest"]})
        res: dict[str, Any] = {
            "schema": SHOW_SCHEMA, "target": target, "target_kind": "card", "state": state,
            "stale": state == "stale", "stale_reasons": reasons, "card": card, "unit": unit,
            "cards": summaries,
        }
    elif isinstance(target, str) and UNIT_ID_RE.fullmatch(target):
        kind = "unit"
        unit = _load_unit(rootp, target)
        all_cards = [c for c in _iter_cards(rootp) if c["unit_id"] == unit["id"]]
        summaries = []
        stale_ids: list[str] = []
        for c in sorted(all_cards, key=lambda x: x["id"]):
            st, rs = _card_state(c, unit)
            if st == "stale":
                stale_ids.append(c["id"])
            summaries.append({"card_id": c["id"], "text": c["text"], "only_this_form": c["only_this_form"],
                              "state": st, "card_digest": c["card_digest"]})
        state = "stale" if stale_ids else "current"
        res = {
            "schema": SHOW_SCHEMA, "target": target, "target_kind": "unit", "state": state,
            "stale": state == "stale", "stale_reasons": (["source-unit-changed"] if stale_ids else []),
            "card": None, "unit": unit, "cards": summaries,
        }
    else:
        _err("NF-WBS-001", "show 目标须为 wc_<卡片> 或 wu_<要点单元>：" + repr(target), path="$.target")
    res["show_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- verify
def verify(root: Any, target: Any = None) -> dict:
    rootp = Path(root)
    units = _iter_units(rootp)
    cards = _iter_cards(rootp)
    receipts = _iter_receipts(rootp)
    undos = _iter_undos(rootp)
    unit_by = {u["id"]: u for u in units}
    receipt_by = {r["id"]: r for r in receipts}
    items: list[dict] = []
    stale = 0
    for u in units:
        items.append({"kind": "unit", "id": u["id"], "digest": u["unit_digest"], "state": "current"})
    for r in receipts:
        items.append({"kind": "receipt", "id": r["id"], "digest": r["receipt_digest"], "state": "current"})
        if r["card_id"] not in {c["id"] for c in cards} or r["unit_id"] not in unit_by:
            _tamper("回执 " + r["id"] + " 引用的卡片或源单元不存在")
    for un in undos:
        items.append({"kind": "undo", "id": un["id"], "digest": un["undo_digest"], "state": "current"})
        rc = receipt_by.get(un["receipt_id"])
        if rc is None:
            _tamper("撤销记录 " + un["id"] + " 引用的回执不存在")
        if rc["receipt_digest"] != un["receipt_digest"] or rc["mode"] != un["mode"] or rc["card_id"] != un["card_id"] or rc["unit_id"] != un["unit_id"]:
            _tamper("撤销记录 " + un["id"] + " 与回执 " + rc["id"] + " 不一致")
    for c in cards:
        u = unit_by.get(c["unit_id"])
        if u is None:
            _tamper("卡片 " + c["id"] + " 引用的源单元 " + c["unit_id"] + " 不存在")
        st, _ = _card_state(c, u)
        if st == "stale":
            stale += 1
        items.append({"kind": "card", "id": c["id"], "digest": c["card_digest"], "state": st})
        for h in c["history"]:
            rid = h["receipt_id"]
            if rid is None:
                continue
            rc = receipt_by.get(rid)
            if rc is None:
                _tamper("卡片 " + c["id"] + " history 引用的回执 " + rid + " 不存在")
            if rc["card_id"] != c["id"]:
                _tamper("卡片 " + c["id"] + " history 引用的回执 card_id 不符")
            if h["action"] in ("writeback", "only_card") and rc["preview_digest"] != h["preview_digest"]:
                _tamper("卡片 " + c["id"] + " history 的 preview_digest 与回执不符")
    counts = {"units": len(units), "cards": len(cards), "receipts": len(receipts), "undos": len(undos),
              "stale": stale, "invalid": 0}
    scope_kind = "all"
    scope_target = None
    if target is not None:
        if isinstance(target, str) and CARD_ID_RE.fullmatch(target):
            scope_kind, scope_target = "card", target
            c = next((x for x in cards if x["id"] == target), None)
            if c is None:
                _load_card(rootp, target)  # raises NF-WBS-002
            st, reasons = _card_state(c, unit_by[c["unit_id"]])
            if st == "stale":
                _err("NF-WBS-005", "verify 目标卡片 " + target + " 相对当前源单元已 stale（" + ",".join(reasons)
                     + "）；先 reproject 刷新受影响卡片")
        elif isinstance(target, str) and UNIT_ID_RE.fullmatch(target):
            scope_kind, scope_target = "unit", target
            if target not in unit_by:
                _load_unit(rootp, target)  # raises NF-WBS-002
            stale_here = []
            for c in cards:
                if c["unit_id"] == target:
                    st, _ = _card_state(c, unit_by[target])
                    if st == "stale":
                        stale_here.append(c["id"])
            if stale_here:
                _err("NF-WBS-005", "verify 目标单元 " + target + " 仍有 stale 派生卡片（" + ",".join(sorted(stale_here))
                     + "）；先 reproject " + target + " --confirm --by human:<name> --reason <原因>")
        else:
            _err("NF-WBS-001", "verify 目标须为 wc_<卡片> 或 wu_<要点单元>：" + repr(target), path="$.target")
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "verified": True, "scope": {"kind": scope_kind, "target": scope_target},
        "counts": counts, "items": items, "checks": list(VERIFY_CHECKS),
    }
    res["verify_digest"] = _dg(res)
    return res
