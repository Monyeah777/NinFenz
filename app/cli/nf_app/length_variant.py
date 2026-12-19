"""V7-34 长短版派生：一份要点单元源 → 按目标篇幅抽取式派生 short/long/full/custom 变体组（纯 Python）。

模型：
  length-sources/<ls_id>.json = nf-length-source/1 {schema,id,title,units[{id,order,priority,text}],doc_digest}
    order 为作者文档顺序（正整数唯一）；priority 越小越优先（正整数，1 最高）；text 为真实要点原文。
    doc_digest = digest(去掉 doc_digest)，源文件原始字节 sha256 作为 set.source.digest。
  length-variants/<lvs_id>.json = nf-length-variant-set/1（canonical JSON + LF）
    默认 targets = short=200 / long=800 / full（可 --targets 改/加一个 custom）。
    抽取式派生（绝不生成新句子/新 token）：
      full：按 order 升序取全部 unit 原文，空行连接；target = actual = 非空白字符数。
      short/long/custom：按 (priority 升序, order 升序, id) 依次取整段 unit；整段放不下时，只在该 unit 内
        取「不超过剩余预算的最长句末/换行（优先）或逗号顿号分号冒号（回退）之前缀」安全裁剪并停止；
        无整段且无安全前缀可放 → status=failed + error{code:no_units|target_too_small}，绝不填充/改写。
    字数口径：非空白 Unicode 码点个数（sum(1 for ch in text if not ch.isspace())）；actual <= target（full 相等）。
    unit_refs[{unit_id,range:[start,end)码点偏移,digest=sha256(切片 UTF-8 字节),excerpted}]，text 由切片按
      "\n\n" 连接逐字组成；links 指向同组其它全部 kind 的 variant id，双向互链；variant_digest 覆盖整个 variant。
    set 保存 source_snapshot（旧源 units）用于 stale/tamper/impact；改源后 impact 列出 changed_units 与受影响
      variants（reasons: variant_added|variant_removed|dependency_changed|target_changed|digest_changed）；
      reproject --affected-only --confirm 只替换 affected，unaffected 对象/variant_digest 原样保留并断言与重算相等，
      更新 source digest/snapshot/title/targets/counts/revision/mode/affected_ids/history/set_digest。
  verify 无目标=全量校验（stale 计入 counts.stale 不报错）；TARGET/--set 要求 current（stale→NF-LV-005）。
  错误码：NF-LV-001 输入/结构非法(exit1)、NF-LV-002 不存在(exit2)、NF-LV-003 篡改/损坏(exit3)、
    NF-LV-004 写闸/未确认(exit1)、NF-LV-005 stale(exit3)。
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

SOURCE_SCHEMA = "nf-length-source/1"
SET_SCHEMA = "nf-length-variant-set/1"
BUILD_SCHEMA = "nf-length-variant-build-result/1"
SHOW_SCHEMA = "nf-length-variant-show/1"
IMPACT_SCHEMA = "nf-length-variant-impact/1"
LINKS_SCHEMA = "nf-length-variant-links/1"
LIST_SCHEMA = "nf-length-variant-list/1"
VERIFY_SCHEMA = "nf-length-variant-verify/1"

SOURCES_DIR = "length-sources"
SETS_DIR = "length-variants"

SOURCE_ID_RE = re.compile(r"^ls_[a-z0-9][a-z0-9_-]{0,40}$")
SET_ID_RE = re.compile(r"^lvs_[0-9a-f]{16}$")
UNIT_ID_RE = re.compile(r"^u_[a-z0-9][a-z0-9_-]{0,40}$")
VARIANT_ID_RE = re.compile(r"^lv_(short|long|full|custom)$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

KINDS = ("short", "long", "full", "custom")
KIND_ORDER = {"short": 0, "long": 1, "full": 2, "custom": 3}
VARIANT_IDS = {"short": "lv_short", "long": "lv_long", "full": "lv_full", "custom": "lv_custom"}
DEFAULT_TARGETS = [
    {"kind": "short", "target": 200},
    {"kind": "long", "target": 800},
    {"kind": "full", "target": None},
]

SOURCE_KEYS = {"schema", "id", "title", "units", "doc_digest"}
UNIT_KEYS = {"id", "order", "priority", "text"}
SET_KEYS = {"schema", "id", "title", "revision", "mode", "affected_ids", "source", "source_snapshot",
            "targets", "variants", "counts", "history", "set_digest"}
SOURCE_REF_KEYS = {"id", "digest", "path"}
SNAPSHOT_KEYS = {"units"}
TARGET_KEYS = {"kind", "target"}
COUNT_KEYS = {"total", "done", "failed"}
HISTORY_ENTRY_KEYS = {"revision", "set_digest", "source_digest", "mode", "affected_ids"}
VARIANT_COMMON_KEYS = {"id", "kind", "target", "actual", "status", "text", "unit_refs", "links", "variant_digest"}
VARIANT_DONE_KEYS = VARIANT_COMMON_KEYS
VARIANT_FAILED_KEYS = VARIANT_COMMON_KEYS | {"error"}
UNIT_REF_KEYS = {"unit_id", "range", "digest", "excerpted"}
ERROR_KEYS = {"code", "message"}
VARIANT_ERROR_CODES = ("no_units", "target_too_small")
MODES = ("build", "full", "affected-only")

IMPACT_KEYS = {"schema", "set_id", "source_id", "set_digest", "set_revision", "old_source_digest",
               "current_source_digest", "source_changed", "targets_changed", "changed_units", "changed_unit_ids",
               "added_ids", "removed_ids", "affected", "unaffected_ids", "counts", "stale", "impact_digest"}
IMPACT_COUNTS_KEYS = {"variants_before", "variants_after", "affected", "unaffected", "added", "removed"}
IMPACT_VARIANT_KEYS = {"variant_id", "kind", "old_digest", "new_digest", "old_status", "new_status",
                       "old_target", "new_target", "reasons", "changed_unit_ids"}
CHANGED_UNIT_KEYS = {"id", "kind", "old_digest", "new_digest"}
IMPACT_REASONS = ("variant_added", "variant_removed", "dependency_changed", "target_changed", "digest_changed")

BUILD_RESULT_KEYS = {"schema", "action", "mode", "idempotent", "set_id", "source_id", "revision",
                     "previous_revision", "previous_set_digest", "set_digest", "path", "counts",
                     "failed_variants", "affected_ids", "recomputed", "preserved", "preserved_ids", "result_digest"}
FAILED_VARIANT_KEYS = {"id", "kind", "code", "message"}
SHOW_KEYS = {"schema", "state", "stale", "stale_reasons", "set", "impact", "show_digest"}
LINKS_NODE_KEYS = {"id", "kind", "target", "status", "links"}
LINKS_EDGE_KEYS = {"from", "from_kind", "to", "to_kind", "bidirectional"}
LINKS_COUNT_KEYS = {"variants", "edges"}
LINKS_KEYS = {"schema", "set_id", "source_id", "state", "nodes", "edges", "all_bidirectional", "counts", "links_digest"}
LIST_SET_KEYS = {"set_id", "source_id", "title", "revision", "mode", "state", "stale_reasons", "counts",
                 "affected", "unaffected", "set_digest"}
LIST_INVALID_KEYS = {"kind", "file", "message"}
LIST_COUNTS_KEYS = {"sets", "current", "stale", "invalid"}
LIST_KEYS = {"schema", "sets", "invalid", "counts", "list_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_COUNT_KEYS = {"sets", "sources", "variants", "done", "failed", "stale", "invalid"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest", "state"}
VERIFY_KEYS = {"schema", "verified", "scope", "counts", "items", "checks", "verify_digest"}
VERIFY_CHECKS = ["set-closed", "variant-closed", "source-digest", "source-shape-digest", "variant-digests",
                 "links-bidirectional", "extractive-trace", "counts-consistent", "history-consistent", "set-digest"]
STALE_REASONS = ("source-digest-mismatch", "source-missing")

MAX_TITLE = 120
MAX_UNIT_TEXT = 4000
MAX_VARIANT_TEXT = 1000000
MAX_TARGET = 1000000
MAX_MESSAGE = 300
MAX_UNITS = 200
MAX_VARIANTS = 4

SENTENCE_MARKS = set("。！？!?；;…\n")
CLAUSE_MARKS = set("，,、：:")


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-LV-003", message="长短版派生存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _dg(value: Any) -> str:
    return digest(value)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _norm_text(v: Any, max_len: int) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= max_len and v.strip() != ""


def _count(text: str) -> int:
    """字数口径：非空白 Unicode 码点个数。"""
    return sum(1 for ch in text if not ch.isspace())


def _slice_digest(piece: str) -> str:
    return sha256_hex(piece.encode("utf-8"))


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


# --------------------------------------------------------------------------- targets
def parse_targets(spec: Any) -> list[dict]:
    """解析目标配置：None→默认 short=200/long=800/full；str 形如 "short=200,long=800,full,custom=350"。"""
    if spec is None:
        return copy.deepcopy(DEFAULT_TARGETS)
    entries: list[tuple[str, Any]] = []
    if isinstance(spec, str):
        parts = [p.strip() for p in spec.split(",")]
        if not spec.strip() or any(p == "" for p in parts):
            _err("NF-LV-001", "targets 不能为空或含空项（例：short=200,long=800,full,custom=350）")
        for token in parts:
            if token == "full":
                entries.append(("full", None))
            elif "=" in token:
                k, v = token.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k not in KINDS or k == "full":
                    _err("NF-LV-001", "targets 项非法（须 short=N|long=N|custom=N|full）：" + token)
                if not re.fullmatch(r"[0-9]+", v):
                    _err("NF-LV-001", "targets 的 " + k + " 目标必须为正整数：" + token)
                entries.append((k, int(v)))
            else:
                _err("NF-LV-001", "targets 项无法解析（须 short=N|long=N|custom=N|full）：" + token)
    elif isinstance(spec, list):
        for item in spec:
            if not isinstance(item, dict) or set(item) != TARGET_KEYS:
                _err("NF-LV-001", "targets 列表项必须恰含 kind/target")
            entries.append((item["kind"], item["target"]))
    else:
        _err("NF-LV-001", "targets 必须是字符串或列表")
    out: list[dict] = []
    seen: set = set()
    for kind, target in entries:
        if kind not in KINDS:
            _err("NF-LV-001", "targets.kind 必须是 short|long|full|custom：" + str(kind))
        if kind in seen:
            _err("NF-LV-001", "targets.kind 重复：" + kind)
        seen.add(kind)
        if kind == "full":
            if target is not None:
                _err("NF-LV-001", "full 目标由源总字数决定，不能指定数值（写 full 即可）")
        else:
            if not _is_int(target) or not 1 <= target <= MAX_TARGET:
                _err("NF-LV-001", "targets." + kind + " 目标必须是 1.." + str(MAX_TARGET) + " 的整数")
        out.append({"kind": kind, "target": target})
    if not out:
        _err("NF-LV-001", "targets 至少需要一个目标")
    out.sort(key=lambda t: KIND_ORDER[t["kind"]])
    return out


def _check_targets(targets: Any) -> None:
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_VARIANTS:
        _err("NF-LV-001", "targets 必须是 1..4 项列表")
    seen: set = set()
    for t in targets:
        if not isinstance(t, dict) or set(t) != TARGET_KEYS:
            _err("NF-LV-001", "targets 项必须恰含 kind/target（closed）")
        kind = t["kind"]
        if kind not in KINDS:
            _err("NF-LV-001", "targets.kind 必须是 short|long|full|custom")
        if kind in seen:
            _err("NF-LV-001", "targets.kind 重复：" + str(kind))
        seen.add(kind)
        if kind == "full":
            if t["target"] is not None:
                _err("NF-LV-001", "full 的 target 必须为 null")
        elif not _is_int(t["target"]) or not 1 <= t["target"] <= MAX_TARGET:
            _err("NF-LV-001", "targets." + kind + " 必须是 1.." + str(MAX_TARGET) + " 的整数")
    if targets != sorted(targets, key=lambda x: KIND_ORDER[x["kind"]]):
        _err("NF-LV-001", "targets 必须按 short→long→full→custom 顺序")


# --------------------------------------------------------------------------- shape validators: source
def _check_units(units: Any) -> None:
    if not isinstance(units, list) or len(units) > MAX_UNITS:
        _err("NF-LV-001", "units 必须是 0.." + str(MAX_UNITS) + " 项列表")
    ids: set = set()
    orders: set = set()
    for i, u in enumerate(units):
        where = "units[" + str(i) + "]"
        if not isinstance(u, dict) or set(u) != UNIT_KEYS:
            _err("NF-LV-001", where + " 必须恰含 id/order/priority/text（closed）")
        if not isinstance(u["id"], str) or not UNIT_ID_RE.fullmatch(u["id"]):
            _err("NF-LV-001", where + ".id 非法（应为 u_<小写标识符>）")
        if u["id"] in ids:
            _err("NF-LV-001", "unit id 重复：" + u["id"])
        ids.add(u["id"])
        if not _is_int(u["order"]) or not 1 <= u["order"] <= MAX_UNITS:
            _err("NF-LV-001", where + ".order 必须是 1.." + str(MAX_UNITS) + " 的整数")
        if u["order"] in orders:
            _err("NF-LV-001", "unit order 重复：" + str(u["order"]))
        orders.add(u["order"])
        if not _is_int(u["priority"]) or not 1 <= u["priority"] <= 100:
            _err("NF-LV-001", where + ".priority 必须是 1..100 的整数（越小越优先）")
        if not _norm_text(u["text"], MAX_UNIT_TEXT):
            _err("NF-LV-001", where + ".text 必须是 1.." + str(MAX_UNIT_TEXT) + " 字非空原文（不得纯空白）")


def _check_source_shape(doc: Any) -> None:
    if not isinstance(doc, dict) or set(doc) != SOURCE_KEYS:
        _err("NF-LV-001", "length-source 必须恰含 schema/id/title/units/doc_digest（closed）")
    if doc["schema"] != SOURCE_SCHEMA:
        _err("NF-LV-001", "length-source.schema 必须是 " + SOURCE_SCHEMA)
    if not isinstance(doc["id"], str) or not SOURCE_ID_RE.fullmatch(doc["id"]):
        _err("NF-LV-001", "length-source.id 非法（应为 ls_<小写标识符>）")
    if not _norm_text(doc["title"], MAX_TITLE):
        _err("NF-LV-001", "length-source.title 必须是 1.." + str(MAX_TITLE) + " 字非空文本")
    _check_units(doc["units"])
    if not _hex64(doc["doc_digest"]):
        _err("NF-LV-001", "length-source.doc_digest 必须是 64 位小写十六进制")


def _source_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "doc_digest"})


# --------------------------------------------------------------------------- deterministic extraction
def _failed_body(kind: str, target: int, code: str, message: str) -> dict:
    return {"target": target, "actual": 0, "status": "failed", "text": "", "unit_refs": [],
            "error": {"code": code, "message": message[:MAX_MESSAGE]}}


def _full_ref(u: dict) -> dict:
    return {"unit_id": u["id"], "range": [0, len(u["text"])], "digest": _slice_digest(u["text"]), "excerpted": False}


def _safe_prefix_end(text: str, budget: int) -> int | None:
    """不超过 budget（非空白字符数）的最长句末/换行（优先）或从句标点（回退）前缀的结束下标；无则 None。"""
    count = 0
    sent: int | None = None
    clause: int | None = None
    for i, ch in enumerate(text):
        if not ch.isspace():
            count += 1
        if count > budget:
            break
        if ch in SENTENCE_MARKS or ch in CLAUSE_MARKS:
            end = i + 1
            while end > 0 and text[end - 1].isspace():
                end -= 1
            if end <= 0:
                continue
            if ch in SENTENCE_MARKS:
                sent = end
            else:
                clause = end
    res = sent if sent is not None else clause
    if res is not None and _count(text[:res]) > 0:
        return res
    return None


def _derive_body(units: list[dict], kind: str, target: Any) -> dict:
    if not units:
        return _failed_body(kind, 0 if kind == "full" else int(target), "no_units",
                            "source has no units for kind " + kind)
    by_id = {u["id"]: u for u in units}
    if kind == "full":
        ordered = sorted(units, key=lambda u: (u["order"], u["id"]))
        refs = [_full_ref(u) for u in ordered]
        text = "\n\n".join(u["text"] for u in ordered)
        total = _count(text)
        return {"target": total, "actual": total, "status": "done", "text": text, "unit_refs": refs}
    if not _is_int(target) or not 1 <= target <= MAX_TARGET:
        _err("NF-LV-001", "非 full 的 target 必须是 1.." + str(MAX_TARGET) + " 的整数")
    ordered = sorted(units, key=lambda u: (u["priority"], u["order"], u["id"]))
    refs: list[dict] = []
    used = 0
    for u in ordered:
        c = _count(u["text"])
        if used + c <= target:
            refs.append(_full_ref(u))
            used += c
            continue
        rem = target - used
        if rem <= 0:
            break
        end = _safe_prefix_end(u["text"], rem)
        if end is None:
            continue
        piece = u["text"][0:end]
        refs.append({"unit_id": u["id"], "range": [0, end], "digest": _slice_digest(piece),
                     "excerpted": not (end == len(u["text"]))})
        used += _count(piece)
        break
    if not refs:
        return _failed_body(kind, int(target), "target_too_small",
                            "no whole unit or safe sentence/clause excerpt fits target " + str(target))
    text = "\n\n".join(by_id[r["unit_id"]]["text"][r["range"][0]:r["range"][1]] for r in refs)
    actual = _count(text)
    if actual == 0 or actual > target:
        _tamper("派生结果字数越界（内部错误）")
    return {"target": int(target), "actual": actual, "status": "done", "text": text, "unit_refs": refs}


def _fresh_variants(units: list[dict], targets: list[dict]) -> list[dict]:
    kinds = [t["kind"] for t in targets]
    out: list[dict] = []
    for t in targets:
        kind = t["kind"]
        body = _derive_body(units, kind, t["target"])
        v: dict[str, Any] = {"id": VARIANT_IDS[kind], "kind": kind}
        v.update(body)
        v["links"] = {k: VARIANT_IDS[k] for k in kinds if k != kind}
        v["variant_digest"] = _dg(v)
        out.append(v)
    return out


def _set_id(source_id: str) -> str:
    return "lvs_" + _dg({"schema": "nf-length-variant-set-id/1", "source_id": source_id})[:16]


# --------------------------------------------------------------------------- storage: source
def _read_source_file(path: Path, *, expected_id: str | None = None, stored: bool = False) -> tuple[dict, bytes]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-LV-002", "length-source 不存在或无法读取：" + str(path) + "（" + str(exc) + "）")
    doc = _parse_json(raw, "length-source")
    _check_source_shape(doc)
    if doc["doc_digest"] != _source_digest(doc):
        _tamper("length-source.doc_digest 与内容不符：" + path.name)
    if path.name != doc["id"] + ".json":
        if stored:
            _tamper("length-source 文件名必须等于 <id>.json：" + path.name)
        _err("NF-LV-001", "length-source 文件名必须等于 <id>.json：" + path.name)
    if expected_id is not None and doc["id"] != expected_id:
        _tamper("length-source.id 与 set.source.id 不一致：" + doc["id"])
    return doc, raw


def load_source(root: Any, ref: Any) -> dict:
    """解析源引用（ls_ id / root 下路径）；返回 {doc, raw, digest, path}。"""
    rootp = Path(root)
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-LV-001", "build 需要源文档：ls_<id> 或 length-sources/<id>.json 路径")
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
        _err("NF-LV-002", "找不到 length-source：" + ref + "（应位于 " + SOURCES_DIR + "/<ls_id>.json）")
    base = (rootp / SOURCES_DIR).resolve()
    try:
        resolved = path.resolve()
        resolved.relative_to(base)
    except (OSError, ValueError):
        _err("NF-LV-001", "length-source 必须位于 <root>/length-sources/ 下：" + str(ref))
    doc, raw = _read_source_file(resolved, stored=False)
    return {"doc": doc, "raw": raw, "digest": sha256_hex(raw), "path": SOURCES_DIR + "/" + resolved.name}


# --------------------------------------------------------------------------- storage / integrity: set
def _set_path(rootp: Path, sid: str) -> Path:
    return rootp / SETS_DIR / (sid + ".json")


def _load_set(rootp: Path, sid: str) -> dict:
    path = _set_path(rootp, sid)
    if not path.is_file():
        _err("NF-LV-002", "找不到长短版变体组存档：" + SETS_DIR + "/" + sid + ".json（先 nf length-variant build）")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-LV-002", "长短版变体组存档无法读取：" + str(exc))
    s = _parse_json(raw, "length-variant-set")
    _check_set_integrity(s)
    if s["id"] != sid:
        _tamper("长短版变体组存档文件名与 id 不一致")
    return s


def _resolve_set_id(target: Any, set_id: Any) -> str:
    if target is not None and set_id is not None and target != set_id:
        _err("NF-LV-001", "TARGET 与 --set 给了不同的值：" + str(target) + " vs " + str(set_id))
    ref = set_id if set_id is not None else target
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-LV-001", "需要变体组 id（lvs_...）或源 id（ls_...），可作 TARGET 或 --set")
    ref = ref.strip()
    if SET_ID_RE.fullmatch(ref):
        return ref
    if SOURCE_ID_RE.fullmatch(ref):
        return _set_id(ref)
    _err("NF-LV-001", "目标必须是 lvs_<16hex> 或 ls_<小写标识符>：" + ref)


def _check_unit_ref(r: Any, units_by_id: dict) -> None:
    if not isinstance(r, dict) or set(r) != UNIT_REF_KEYS:
        _tamper("unit_ref 必须恰含 unit_id/range/digest/excerpted（closed）")
    uid = r["unit_id"]
    if not isinstance(uid, str) or uid not in units_by_id:
        _tamper("unit_ref 指向不存在的 unit：" + str(uid))
    rng = r["range"]
    if not isinstance(rng, list) or len(rng) != 2 or not all(_is_int(x) for x in rng):
        _tamper("unit_ref.range 必须是 [start,end] 两个整数")
    start, end = rng
    text = units_by_id[uid]["text"]
    if not (0 <= start < end <= len(text)):
        _tamper("unit_ref.range 越界：" + uid)
    piece = text[start:end]
    if not piece.strip():
        _tamper("unit_ref.range 切片为空或纯空白：" + uid)
    if r["digest"] != _slice_digest(piece):
        _tamper("unit_ref.digest 与源 unit 切片不符：" + uid)
    if not isinstance(r["excerpted"], bool):
        _tamper("unit_ref.excerpted 必须是布尔值")
    if r["excerpted"] != (not (start == 0 and end == len(text))):
        _tamper("unit_ref.excerpted 与 range 不符：" + uid)


def _check_variant(v: Any, units_by_id: dict, all_kinds: set) -> None:
    if not isinstance(v, dict):
        _tamper("variant 必须是对象")
    status = v.get("status")
    if status not in ("done", "failed"):
        _tamper("variant.status 必须是 done|failed")
    expected = VARIANT_DONE_KEYS if status == "done" else VARIANT_FAILED_KEYS
    if set(v) != expected:
        _tamper("variant 字段不 closed 或与 status 不符")
    kind = v["kind"]
    if kind not in KINDS:
        _tamper("variant.kind 必须是 short|long|full|custom")
    if v["id"] != VARIANT_IDS[kind]:
        _tamper("variant.id 必须是 " + VARIANT_IDS[kind])
    if not _is_int(v["target"]) or not 0 <= v["target"] <= MAX_TARGET:
        _tamper("variant.target 非法")
    if not _is_int(v["actual"]) or not 0 <= v["actual"] <= MAX_TARGET:
        _tamper("variant.actual 非法")
    text = v["text"]
    if not isinstance(text, str) or len(text) > MAX_VARIANT_TEXT:
        _tamper("variant.text 非法")
    refs = v["unit_refs"]
    if not isinstance(refs, list) or len(refs) > MAX_UNITS:
        _tamper("variant.unit_refs 非法")
    seen_ref: set = set()
    for r in refs:
        _check_unit_ref(r, units_by_id)
        if r["unit_id"] in seen_ref:
            _tamper("variant.unit_refs 不得重复引用同一 unit")
        seen_ref.add(r["unit_id"])
    parts = [units_by_id[r["unit_id"]]["text"][r["range"][0]:r["range"][1]] for r in refs]
    if status == "done":
        if not refs:
            _tamper("done variant 必须有 unit_refs")
        if not text:
            _tamper("done variant.text 不得为空")
        if text != "\n\n".join(parts):
            _tamper("variant.text 必须逐字由 unit_refs 切片（空行连接）组成，不得新增句子/token")
        if v["actual"] != _count(text):
            _tamper("variant.actual 与 text 非空白字符数不符")
        if kind == "full":
            if v["actual"] != v["target"]:
                _tamper("full variant.target 必须等于 actual")
        else:
            if not 1 <= v["target"] <= MAX_TARGET:
                _tamper("非 full variant.target 必须是正整数")
            if v["actual"] > v["target"]:
                _tamper("variant.actual 超过 target")
    else:
        err = v["error"]
        if not isinstance(err, dict) or set(err) != ERROR_KEYS:
            _tamper("failed variant.error 必须恰含 code/message")
        if err["code"] not in VARIANT_ERROR_CODES:
            _tamper("failed variant.error.code 非法")
        if not isinstance(err["message"], str) or not 1 <= len(err["message"]) <= MAX_MESSAGE:
            _tamper("failed variant.error.message 非法")
        if text != "" or refs:
            _tamper("failed variant 不得带 text/unit_refs")
        if v["actual"] != 0:
            _tamper("failed variant.actual 必须为 0")
        if kind == "full":
            if v["target"] != 0:
                _tamper("failed full variant.target 必须为 0")
        elif not 1 <= v["target"] <= MAX_TARGET:
            _tamper("failed 非 full variant.target 必须是正整数")
    links = v["links"]
    if not isinstance(links, dict) or set(links) != (set(all_kinds) - {kind}):
        _tamper("variant.links 必须恰指向同组其它全部 variant")
    for k, val in links.items():
        if k not in KINDS or k == kind or val != VARIANT_IDS[k]:
            _tamper("variant.links 值非法（应指向 " + str(VARIANT_IDS.get(k)) + "）")
    if not _hex64(v["variant_digest"]):
        _tamper("variant.variant_digest 必须是 64 位小写十六进制")
    if v["variant_digest"] != _dg({k: x for k, x in v.items() if k != "variant_digest"}):
        _tamper("variant.variant_digest 与内容不符")


def _check_set_integrity(s: Any) -> None:
    if not isinstance(s, dict) or set(s) != SET_KEYS:
        _tamper("length-variant-set 必须恰含 schema/id/title/revision/mode/affected_ids/source/source_snapshot/targets/variants/counts/history/set_digest（closed）")
    if s["schema"] != SET_SCHEMA:
        _tamper("length-variant-set.schema 必须是 " + SET_SCHEMA)
    if not isinstance(s["id"], str) or not SET_ID_RE.fullmatch(s["id"]):
        _tamper("length-variant-set.id 非法")
    if not _norm_text(s["title"], MAX_TITLE):
        _tamper("length-variant-set.title 非法")
    if not _is_int(s["revision"]) or s["revision"] < 1:
        _tamper("length-variant-set.revision 必须是 >=1 的整数")
    if s["mode"] not in MODES:
        _tamper("length-variant-set.mode 必须是 build|full|affected-only")
    affected_ids = s["affected_ids"]
    if (not isinstance(affected_ids, list) or len(affected_ids) > MAX_VARIANTS
            or len(set(affected_ids)) != len(affected_ids)):
        _tamper("affected_ids 必须是 <=4 项唯一列表")
    for vid in affected_ids:
        if not isinstance(vid, str) or not VARIANT_ID_RE.fullmatch(vid):
            _tamper("affected_ids 项非法：" + str(vid))
    src = s["source"]
    if not isinstance(src, dict) or set(src) != SOURCE_REF_KEYS:
        _tamper("source 必须恰含 id/digest/path")
    if not isinstance(src["id"], str) or not SOURCE_ID_RE.fullmatch(src["id"]):
        _tamper("source.id 非法")
    if not _hex64(src["digest"]):
        _tamper("source.digest 必须是 64 位小写十六进制")
    if src["path"] != SOURCES_DIR + "/" + src["id"] + ".json":
        _tamper("source.path 必须是 " + SOURCES_DIR + "/<id>.json")
    snap = s["source_snapshot"]
    if not isinstance(snap, dict) or set(snap) != SNAPSHOT_KEYS:
        _tamper("source_snapshot 必须恰含 units")
    try:
        _check_units(snap["units"])
    except AppError as exc:
        _tamper("source_snapshot.units 非法：" + (exc.message or ""))
    targets = s["targets"]
    try:
        _check_targets(targets)
    except AppError as exc:
        _tamper("targets 非法：" + (exc.message or ""))
    variants = s["variants"]
    if not isinstance(variants, list) or not 1 <= len(variants) <= MAX_VARIANTS:
        _tamper("variants 必须是 1..4 项列表")
    kinds = [t["kind"] for t in targets]
    if len(kinds) != len(variants):
        _tamper("variants 数量与 targets 不一致")
    units_by_id = {u["id"]: u for u in snap["units"]}
    all_kinds = set(kinds)
    for i, v in enumerate(variants):
        _check_variant(v, units_by_id, all_kinds)
        if v["kind"] != kinds[i]:
            _tamper("variants 顺序/种类必须与 targets 一致（short→long→full→custom）")
    counts = s["counts"]
    if not isinstance(counts, dict) or set(counts) != COUNT_KEYS:
        _tamper("counts 必须恰含 total/done/failed")
    exp_counts = {"total": len(variants), "done": sum(1 for v in variants if v["status"] == "done"),
                  "failed": sum(1 for v in variants if v["status"] == "failed")}
    if counts != exp_counts:
        _tamper("counts 与 variants 不一致")
    hist = s["history"]
    if not isinstance(hist, list) or len(hist) != s["revision"] - 1:
        _tamper("history 长度必须等于 revision-1")
    for i, h in enumerate(hist):
        if not isinstance(h, dict) or set(h) != HISTORY_ENTRY_KEYS:
            _tamper("history[" + str(i) + "] 字段不 closed")
        if not _is_int(h["revision"]) or h["revision"] != i + 1:
            _tamper("history revision 链必须从 1 递增")
        if h["mode"] not in MODES:
            _tamper("history mode 非法")
        if i == 0 and h["mode"] != "build":
            _tamper("history 首条 mode 必须为 build")
        if i > 0 and h["mode"] == "build":
            _tamper("history 非首条 mode 不得为 build")
        if not _hex64(h["set_digest"]) or not _hex64(h["source_digest"]):
            _tamper("history digest 非法")
        aids = h["affected_ids"]
        if (not isinstance(aids, list) or len(aids) > MAX_VARIANTS or len(set(aids)) != len(aids)
                or any(not isinstance(x, str) or not VARIANT_ID_RE.fullmatch(x) for x in aids)):
            _tamper("history affected_ids 非法")
    if s["revision"] == 1:
        if s["mode"] != "build":
            _tamper("revision 1 的 mode 必须为 build")
    elif s["mode"] not in ("full", "affected-only"):
        _tamper("revision>1 的 mode 必须为 full|affected-only")
    if s["id"] != _set_id(src["id"]):
        _tamper("set.id 与 source.id 派生不一致")
    fresh = _fresh_variants(snap["units"], targets)
    if variants != fresh:
        _tamper("variants 与 source_snapshot 确定性重算不一致（text/unit_refs/target/status/links/digest 被改）")
    if not _hex64(s["set_digest"]):
        _tamper("set.set_digest 必须是 64 位小写十六进制")
    if s["set_digest"] != _dg({k: v for k, v in s.items() if k != "set_digest"}):
        _tamper("set.set_digest 与内容不符")


# --------------------------------------------------------------------------- state / impact
def _compute_impact(s: dict, src_doc: dict, current_digest: str, targets: list[dict] | None = None) -> dict:
    old_units = s["source_snapshot"]["units"]
    new_units = src_doc["units"]
    old_map = {u["id"]: u for u in old_units}
    new_map = {u["id"]: u for u in new_units}
    order: list[str] = [u["id"] for u in old_units]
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
    new_targets = s["targets"] if targets is None else targets
    fresh = _fresh_variants(new_units, new_targets)
    old_by_kind = {v["kind"]: v for v in s["variants"]}
    new_by_kind = {v["kind"]: v for v in fresh}
    kind_order: list[str] = [t["kind"] for t in new_targets]
    for v in s["variants"]:
        if v["kind"] not in kind_order:
            kind_order.append(v["kind"])
    affected: list[dict] = []
    unaffected_ids: list[str] = []
    added_ids: list[str] = []
    removed_ids: list[str] = []
    for kind in kind_order:
        old = old_by_kind.get(kind)
        new = new_by_kind.get(kind)
        reasons: list[str] = []
        dep_changed: list[str] = []
        if old is None:
            reasons.append("variant_added")
            added_ids.append(new["id"])
        if new is None:
            reasons.append("variant_removed")
            removed_ids.append(old["id"])
        if old is not None and new is not None:
            old_deps = {r["unit_id"] for r in old["unit_refs"]}
            new_deps = {r["unit_id"] for r in new["unit_refs"]}
            dep_changed = [uid for uid in order if uid in (old_deps | new_deps) & changed_ids]
            if dep_changed:
                reasons.append("dependency_changed")
            if old["target"] != new["target"]:
                reasons.append("target_changed")
            if old["variant_digest"] != new["variant_digest"]:
                reasons.append("digest_changed")
        reasons = [r for r in IMPACT_REASONS if r in reasons]
        if reasons:
            base = new if new is not None else old
            affected.append({
                "variant_id": base["id"], "kind": kind,
                "old_digest": old["variant_digest"] if old is not None else None,
                "new_digest": new["variant_digest"] if new is not None else None,
                "old_status": old["status"] if old is not None else None,
                "new_status": new["status"] if new is not None else None,
                "old_target": old["target"] if old is not None else None,
                "new_target": new["target"] if new is not None else None,
                "reasons": reasons, "changed_unit_ids": dep_changed,
            })
        else:
            unaffected_ids.append(old["id"])
    imp: dict[str, Any] = {
        "schema": IMPACT_SCHEMA,
        "set_id": s["id"], "source_id": s["source"]["id"],
        "set_digest": s["set_digest"], "set_revision": s["revision"],
        "old_source_digest": s["source"]["digest"], "current_source_digest": current_digest,
        "source_changed": s["source"]["digest"] != current_digest,
        "targets_changed": s["targets"] != new_targets,
        "changed_units": changed_units,
        "changed_unit_ids": [c["id"] for c in changed_units],
        "added_ids": added_ids, "removed_ids": removed_ids,
        "affected": affected, "unaffected_ids": unaffected_ids,
        "counts": {"variants_before": len(s["variants"]), "variants_after": len(fresh),
                   "affected": len(affected), "unaffected": len(unaffected_ids),
                   "added": len(added_ids), "removed": len(removed_ids)},
        "stale": s["source"]["digest"] != current_digest,
    }
    imp["impact_digest"] = _dg(imp)
    return imp


def _source_state(rootp: Path, s: dict) -> dict:
    """对照当前源：返回 {state, stale_reasons, impact, source}；源缺失→stale(source-missing)，impact=None。"""
    src_path = rootp / s["source"]["path"]
    if not src_path.is_file():
        return {"state": "stale", "stale_reasons": ["source-missing"], "impact": None, "source": None}
    doc, raw = _read_source_file(src_path, expected_id=s["source"]["id"], stored=True)
    raw_digest = sha256_hex(raw)
    if raw_digest == s["source"]["digest"]:
        if s["title"] != doc["title"] or s["source_snapshot"]["units"] != doc["units"]:
            _tamper("set 记录的 source_snapshot/title 与 source.digest 对应的源内容不一致")
    imp = _compute_impact(s, doc, raw_digest)
    if raw_digest == s["source"]["digest"]:
        if imp["affected"]:
            _tamper("set.variants 与当前源重算结果不一致（源摘要相同）")
        return {"state": "current", "stale_reasons": [], "impact": imp, "source": doc}
    return {"state": "stale", "stale_reasons": ["source-digest-mismatch"], "impact": imp, "source": doc}


def _links_view(s: dict, state: str) -> dict:
    nodes: list[dict] = []
    edges: list[dict] = []
    by_id = {v["id"]: v for v in s["variants"]}
    for v in s["variants"]:
        nodes.append({"id": v["id"], "kind": v["kind"], "target": v["target"], "status": v["status"],
                      "links": copy.deepcopy(v["links"])})
        for k in KINDS:
            if k in v["links"]:
                to_id = v["links"][k]
                other = by_id.get(to_id)
                back = other is not None and other["links"].get(v["kind"]) == v["id"]
                edges.append({"from": v["id"], "from_kind": v["kind"], "to": to_id, "to_kind": k,
                              "bidirectional": back})
    res: dict[str, Any] = {
        "schema": LINKS_SCHEMA, "set_id": s["id"], "source_id": s["source"]["id"], "state": state,
        "nodes": nodes, "edges": edges,
        "all_bidirectional": all(e["bidirectional"] for e in edges),
        "counts": {"variants": len(nodes), "edges": len(edges)},
    }
    res["links_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- public: show / impact / links / list
def show(root: Any, target: Any = None, *, set_id: Any = None) -> dict:
    rootp = Path(root)
    sid = _resolve_set_id(target, set_id)
    s = _load_set(rootp, sid)
    comp = _source_state(rootp, s)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "state": comp["state"], "stale": comp["state"] == "stale",
        "stale_reasons": list(comp["stale_reasons"]), "set": s, "impact": comp["impact"],
    }
    res["show_digest"] = _dg(res)
    return res


def impact(root: Any, target: Any = None, *, set_id: Any = None, targets: Any = None) -> dict:
    rootp = Path(root)
    sid = _resolve_set_id(target, set_id)
    s = _load_set(rootp, sid)
    src_path = rootp / s["source"]["path"]
    if not src_path.is_file():
        _err("NF-LV-002", "源文档不存在，无法计算影响：" + s["source"]["path"])
    doc, raw = _read_source_file(src_path, expected_id=s["source"]["id"], stored=True)
    raw_digest = sha256_hex(raw)
    if raw_digest == s["source"]["digest"]:
        if s["title"] != doc["title"] or s["source_snapshot"]["units"] != doc["units"]:
            _tamper("set 记录的 source_snapshot/title 与 source.digest 对应的源内容不一致")
    new_targets = parse_targets(targets) if targets is not None else None
    return _compute_impact(s, doc, raw_digest, new_targets)


def links(root: Any, target: Any = None, *, set_id: Any = None) -> dict:
    rootp = Path(root)
    sid = _resolve_set_id(target, set_id)
    s = _load_set(rootp, sid)
    comp = _source_state(rootp, s)
    return _links_view(s, comp["state"])


def list_all(root: Any) -> dict:
    rootp = Path(root)
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "sets": [], "invalid": [],
                           "counts": {"sets": 0, "current": 0, "stale": 0, "invalid": 0}}
    setdir = rootp / SETS_DIR
    files = sorted(setdir.glob("*.json")) if setdir.is_dir() else []
    for p in files:
        rel = SETS_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
            s = _parse_json(raw, "length-variant-set")
            _check_set_integrity(s)
            if s["id"] != p.name[:-5]:
                _tamper("长短版变体组存档文件名与 id 不一致：" + p.name)
        except AppError as exc:
            res["invalid"].append({"kind": "set", "file": rel, "message": exc.code + ": " + (exc.message or "")})
            continue
        src_path = rootp / s["source"]["path"]
        if not src_path.is_file():
            res["sets"].append({
                "set_id": s["id"], "source_id": s["source"]["id"], "title": s["title"],
                "revision": s["revision"], "mode": s["mode"], "state": "stale",
                "stale_reasons": ["source-missing"], "counts": copy.deepcopy(s["counts"]),
                "affected": None, "unaffected": None, "set_digest": s["set_digest"],
            })
            continue
        try:
            doc, sraw = _read_source_file(src_path, expected_id=s["source"]["id"], stored=True)
        except AppError as exc:
            res["invalid"].append({"kind": "source", "file": s["source"]["path"],
                                   "message": exc.code + ": " + (exc.message or "")})
            continue
        raw_digest = sha256_hex(sraw)
        if raw_digest == s["source"]["digest"] and (
                s["title"] != doc["title"] or s["source_snapshot"]["units"] != doc["units"]):
            res["invalid"].append({"kind": "set", "file": rel,
                                   "message": "NF-LV-003: set 的 source_snapshot/title 与 source.digest 不一致"})
            continue
        imp = _compute_impact(s, doc, raw_digest)
        state = "stale" if raw_digest != s["source"]["digest"] else "current"
        res["sets"].append({
            "set_id": s["id"], "source_id": s["source"]["id"], "title": s["title"],
            "revision": s["revision"], "mode": s["mode"], "state": state,
            "stale_reasons": ["source-digest-mismatch"] if state == "stale" else [],
            "counts": copy.deepcopy(s["counts"]), "affected": imp["counts"]["affected"],
            "unaffected": imp["counts"]["unaffected"], "set_digest": s["set_digest"],
        })
    for row in res["sets"]:
        res["counts"]["sets"] += 1
        res["counts"]["current" if row["state"] == "current" else "stale"] += 1
    res["counts"]["invalid"] = len(res["invalid"])
    res["list_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- public: build / reproject
def _snapshot_entry(s: dict) -> dict:
    return {"revision": s["revision"], "set_digest": s["set_digest"],
            "source_digest": s["source"]["digest"], "mode": s["mode"],
            "affected_ids": list(s["affected_ids"])}


def _new_set(src_doc: dict, src_digest: str, *, revision: int, mode: str, affected_ids: list[str],
             previous: dict | None, targets: list[dict], variants: list[dict], counts: dict) -> dict:
    s: dict[str, Any] = {
        "schema": SET_SCHEMA, "id": _set_id(src_doc["id"]), "title": src_doc["title"],
        "revision": revision, "mode": mode, "affected_ids": list(affected_ids),
        "source": {"id": src_doc["id"], "digest": src_digest, "path": SOURCES_DIR + "/" + src_doc["id"] + ".json"},
        "source_snapshot": {"units": copy.deepcopy(src_doc["units"])},
        "targets": copy.deepcopy(targets), "variants": variants, "counts": counts,
        "history": (list(previous["history"]) + [_snapshot_entry(previous)]) if previous is not None else [],
    }
    s["set_digest"] = _dg(s)
    return s


def _build_result(action: str, s: dict, *, idempotent: bool, previous_revision: int | None,
                  previous_set_digest: str | None, affected_ids: list[str], recomputed: int,
                  preserved_ids: list[str]) -> dict:
    failed = [{"id": v["id"], "kind": v["kind"], "code": v["error"]["code"], "message": v["error"]["message"]}
              for v in s["variants"] if v["status"] == "failed"]
    res: dict[str, Any] = {
        "schema": BUILD_SCHEMA, "action": action, "mode": s["mode"], "idempotent": idempotent,
        "set_id": s["id"], "source_id": s["source"]["id"], "revision": s["revision"],
        "previous_revision": previous_revision, "previous_set_digest": previous_set_digest,
        "set_digest": s["set_digest"], "path": SETS_DIR + "/" + s["id"] + ".json",
        "counts": copy.deepcopy(s["counts"]), "failed_variants": failed,
        "affected_ids": list(affected_ids), "recomputed": recomputed,
        "preserved": len(preserved_ids), "preserved_ids": list(preserved_ids),
    }
    res["result_digest"] = _dg(res)
    return res


def _set_equivalent(a: dict, b: dict) -> bool:
    keys = ("schema", "id", "title", "source", "source_snapshot", "targets", "variants", "counts")
    return all(a[k] == b[k] for k in keys)


def _counts(variants: list[dict]) -> dict:
    return {"total": len(variants), "done": sum(1 for v in variants if v["status"] == "done"),
            "failed": sum(1 for v in variants if v["status"] == "failed")}


def build(root: Any, source_ref: Any, *, targets: Any = None, confirm: bool = False) -> dict:
    if not confirm:
        _err("NF-LV-004", "length-variant build 是写操作：须显式 --confirm（未写任何文件）")
    rootp = Path(root)
    src = load_source(rootp, source_ref)
    src_doc, src_digest = src["doc"], src["digest"]
    tlist = parse_targets(targets)
    variants = _fresh_variants(src_doc["units"], tlist)
    counts = _counts(variants)
    sid = _set_id(src_doc["id"])
    path = _set_path(rootp, sid)
    existing: dict | None = None
    if path.exists():
        existing = _load_set(rootp, sid)
    all_ids = [v["id"] for v in variants]
    if existing is not None:
        probe = _new_set(src_doc, src_digest, revision=existing["revision"], mode=existing["mode"],
                         affected_ids=existing["affected_ids"], previous=None, targets=tlist,
                         variants=variants, counts=counts)
        if _set_equivalent(existing, probe):
            return _build_result("build", existing, idempotent=True, previous_revision=existing["revision"],
                                 previous_set_digest=existing["set_digest"], affected_ids=[], recomputed=0,
                                 preserved_ids=[v["id"] for v in existing["variants"]])
        new = _new_set(src_doc, src_digest, revision=existing["revision"] + 1, mode="full",
                       affected_ids=all_ids, previous=existing, targets=tlist, variants=variants, counts=counts)
        prev_rev: int | None = existing["revision"]
        prev_sd: str | None = existing["set_digest"]
    else:
        new = _new_set(src_doc, src_digest, revision=1, mode="build", affected_ids=all_ids, previous=None,
                       targets=tlist, variants=variants, counts=counts)
        prev_rev = None
        prev_sd = None
    _check_set_integrity(new)
    _atomic_write(path, _archive_bytes(new))
    return _build_result("build", new, idempotent=False, previous_revision=prev_rev,
                         previous_set_digest=prev_sd, affected_ids=all_ids, recomputed=len(variants),
                         preserved_ids=[])


def reproject(root: Any, target: Any = None, *, affected_only: bool = False, targets: Any = None,
              confirm: bool = False, set_id: Any = None) -> dict:
    if not confirm:
        _err("NF-LV-004", "length-variant reproject 是写操作：须显式 --confirm（未写任何文件）")
    rootp = Path(root)
    sid = _resolve_set_id(target, set_id)
    old = _load_set(rootp, sid)
    src_path = rootp / old["source"]["path"]
    if not src_path.is_file():
        _err("NF-LV-002", "源文档不存在，无法重投影：" + old["source"]["path"])
    src_doc, src_raw = _read_source_file(src_path, expected_id=old["source"]["id"], stored=True)
    src_digest = sha256_hex(src_raw)
    new_targets = parse_targets(targets) if targets is not None else copy.deepcopy(old["targets"])
    same_source = src_digest == old["source"]["digest"]
    if same_source and new_targets == old["targets"]:
        if old["title"] != src_doc["title"] or old["source_snapshot"]["units"] != src_doc["units"]:
            _tamper("set 记录的 source_snapshot/title 与 source.digest 对应的源内容不一致")
        return _build_result("reproject", old, idempotent=True, previous_revision=old["revision"],
                             previous_set_digest=old["set_digest"], affected_ids=[], recomputed=0,
                             preserved_ids=[v["id"] for v in old["variants"]])
    if same_source and (old["title"] != src_doc["title"] or old["source_snapshot"]["units"] != src_doc["units"]):
        _tamper("set 记录的 source_snapshot/title 与 source.digest 对应的源内容不一致")
    old_kinds = [t["kind"] for t in old["targets"]]
    new_kinds = [t["kind"] for t in new_targets]
    if affected_only and set(old_kinds) != set(new_kinds):
        _err("NF-LV-001", "reproject --affected-only 不能增删 variant 种类（link 会变化）；请用 build 或全量 reproject："
             + ",".join(old_kinds) + " → " + ",".join(new_kinds))
    imp = _compute_impact(old, src_doc, src_digest, new_targets)
    fresh = _fresh_variants(src_doc["units"], new_targets)
    fresh_by_kind = {v["kind"]: v for v in fresh}
    old_by_kind = {v["kind"]: v for v in old["variants"]}
    if affected_only:
        affected_list = imp["affected"]
        affected_ids = [a["variant_id"] for a in affected_list]
        affected_kinds = {a["kind"] for a in affected_list}
        new_variants: list[dict] = []
        preserved_ids: list[str] = []
        for fv in fresh:
            k = fv["kind"]
            if k in affected_kinds:
                new_variants.append(fv)
            else:
                ov = old_by_kind.get(k)
                if ov is None:
                    _tamper("unaffected variant 不在旧 set 中：" + k)
                if ov != fv:
                    _tamper("unaffected variant 与当前源重算不一致：" + k)
                new_variants.append(ov)
                preserved_ids.append(ov["id"])
        recomputed = len(affected_ids)
        mode = "affected-only"
    else:
        affected_ids = [v["id"] for v in fresh]
        new_variants = fresh
        preserved_ids = []
        recomputed = len(new_variants)
        mode = "full"
    new = _new_set(src_doc, src_digest, revision=old["revision"] + 1, mode=mode,
                   affected_ids=affected_ids, previous=old, targets=new_targets,
                   variants=new_variants, counts=_counts(new_variants))
    _check_set_integrity(new)
    _atomic_write(_set_path(rootp, sid), _archive_bytes(new))
    return _build_result("reproject", new, idempotent=False, previous_revision=old["revision"],
                         previous_set_digest=old["set_digest"], affected_ids=affected_ids,
                         recomputed=recomputed, preserved_ids=preserved_ids)


# --------------------------------------------------------------------------- public: verify
def _verify_result(scope_kind: str, target: str | None, counts: dict, items: list[dict]) -> dict:
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": True,
                           "scope": {"kind": scope_kind, "target": target},
                           "counts": counts, "items": items, "checks": list(VERIFY_CHECKS)}
    res["verify_digest"] = _dg(res)
    return res


def verify(root: Any, target: Any = None, *, set_id: Any = None) -> dict:
    rootp = Path(root)
    if target is not None or set_id is not None:
        sid = _resolve_set_id(target, set_id)
        s = _load_set(rootp, sid)
        comp = _source_state(rootp, s)
        if comp["state"] == "stale":
            _err("NF-LV-005", "变体组 " + sid + " 相对当前源已 stale（" + ", ".join(comp["stale_reasons"])
                 + "）；先 nf length-variant impact / reproject --affected-only --confirm")
        c = s["counts"]
        counts = {"sets": 1, "sources": 1, "variants": c["total"], "done": c["done"],
                  "failed": c["failed"], "stale": 0, "invalid": 0}
        items = [{"kind": "set", "id": sid, "digest": s["set_digest"], "state": "current"}]
        return _verify_result("set", sid, counts, items)
    setdir = rootp / SETS_DIR
    files = sorted(setdir.glob("*.json")) if setdir.is_dir() else []
    items: list[dict] = []
    stale = 0
    sources: set = set()
    variants = done = failed = 0
    for p in files:
        raw = p.read_bytes()
        s = _parse_json(raw, "length-variant-set")
        _check_set_integrity(s)
        if s["id"] != p.name[:-5]:
            _tamper("长短版变体组存档文件名与 id 不一致：" + p.name)
        src_path = rootp / s["source"]["path"]
        state = "stale"
        if src_path.is_file():
            doc, sraw = _read_source_file(src_path, expected_id=s["source"]["id"], stored=True)
            sraww = sha256_hex(sraw)
            if sraww == s["source"]["digest"]:
                if s["title"] != doc["title"] or s["source_snapshot"]["units"] != doc["units"]:
                    _tamper("set 记录的 source_snapshot/title 与 source.digest 不一致")
                state = "current"
            sources.add(doc["id"])
        if state == "stale":
            stale += 1
        c = s["counts"]
        variants += c["total"]
        done += c["done"]
        failed += c["failed"]
        items.append({"kind": "set", "id": s["id"], "digest": s["set_digest"], "state": state})
    counts = {"sets": len(files), "sources": len(sources), "variants": variants, "done": done,
              "failed": failed, "stale": stale, "invalid": 0}
    return _verify_result("all", None, counts, items)
