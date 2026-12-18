"""V7-10 生产单时间线（nf-order-timeline/1）纯 Python 引擎。

只读聚合一个真实 nf-production-order/1 的相关本地记录并按时间排序：
订单自身 history / runs / revision 快照；V7-08 交付回执；V7-07 冻结/解冻；
V7-04 分支/采纳/取代/丢弃；V7-05 watch 事件与 pending；V7-06 合并回执。
不写任何文件（无写入 API）；缺失/损坏来源进入 generated_from(issues) 显式可见而不伪造事件。
timeline_digest = sha256(canonical(timeline 去掉 timeline_digest))，可复算、随来源变化；
verify 对快照可检 tamper（NF-OTL-003）与 stale（NF-OTL-007），并逐条校验 path+pointer+digest。
"""
from __future__ import annotations

import datetime
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import core
from . import delivery_receipt as dr
from . import order_branch as br
from . import order_freeze as frz
from . import order_merge as mg
from . import watch as wt
from .canonical import CanonicalError, digest, sha256_hex
from .errors import AppError
from .io_utils import read_json
from .paths import schema_dir

SCHEMA = "nf-order-timeline/1"
VERIFY_SCHEMA = "nf-order-timeline-verify/1"

KINDS = (
    "created", "edited", "param_changed", "revised", "released", "closed", "archived",
    "run", "delivered", "merged", "frozen", "unfrozen", "branched", "adopted",
    "superseded", "discarded", "watch_event", "watch_pending",
)
KIND_ORDER = {k: i for i, k in enumerate(KINDS)}
SOURCE_KINDS = (
    "order", "order_revision", "run", "delivery_receipt", "order_freeze", "order_branch",
    "order_branchset", "order_merge_receipt", "watch_event", "watch_pending",
)
SOURCE_ORDER = {k: i for i, k in enumerate(SOURCE_KINDS)}
PARAM_FIELDS = ("parameters", "recipe", "inputs", "targets", "gates")

ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
POINTER_RE = re.compile(r"^(/([^~/]|~[01])*)*$")
SUMMARY_LIMIT = 300

VALID_CODES = tuple(f"NF-OTL-{i:03d}" for i in range(1, 9))
FIX_RECORD = "按 app/schema/order-timeline/nf-order-timeline.schema.json 与 nf order-timeline --help 修复；不要手改时间线或来源"

RUN_STATUS_ZH = {
    "completed": "全部步完成",
    "stopped": "仍有待执行步（未完成）",
    "awaiting_gate": "停在 gate 步等待人工确认",
}


# --------------------------------------------------------------------------- helpers

def record_schema_path() -> Path:
    return schema_dir() / "order-timeline" / "nf-order-timeline.schema.json"


def timeline_digest(doc: dict) -> str:
    """timeline_digest = sha256(canonical(timeline 去掉 timeline_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "timeline_digest"})


def _parse_at(value: Any) -> datetime.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _sanitize(value: Any, limit: int = SUMMARY_LIMIT) -> str:
    s = "" if value is None else str(value)
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 1)].rstrip() + "…"


def _by_text(value: Any) -> str | None:
    """一致的人读 by：principal -> id（缺 id 用 name/kind）；字符串 actor 原样。"""
    if isinstance(value, dict):
        for key in ("id", "name", "kind"):
            v = value.get(key)
            if isinstance(v, str) and v.strip():
                return _sanitize(v.strip(), 120)
        return None
    if isinstance(value, str) and value.strip():
        return _sanitize(value.strip(), 120)
    return None


def _safe_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", value):
        return False
    return not any(seg in ("", ".", "..") for seg in value.split("/"))


def _esc(seg: Any) -> str:
    return str(seg).replace("~", "~0").replace("/", "~1")


def _rel(root: Path, path: Any) -> str | None:
    try:
        p = Path(path)
        r = Path(root)
        try:
            return p.relative_to(r).as_posix()
        except ValueError:
            return p.resolve().relative_to(r.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _raw_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _file_sha(path: Path) -> str | None:
    try:
        return sha256_hex(Path(path).read_bytes())
    except OSError:
        return None


def _ptr_get(doc: Any, pointer: str) -> Any:
    if pointer == "":
        return doc
    cur = doc
    for raw in pointer[1:].split("/"):
        seg = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            cur = cur[int(seg)]
        else:
            cur = cur[seg]
    return cur


def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code if code in VALID_CODES else "NF-OTL-001", "path": path, "message": message,
            "fix": fix or FIX_RECORD}


def _issues_to_error(issues: list[dict], default_code: str = "NF-OTL-001") -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else default_code
    return AppError(code, message=f"{first.get('message', '时间线不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or FIX_RECORD, path=first.get("path"),
                    result={"issues": issues, "verified": False})


def _norm_kinds(kinds: Any) -> list[str]:
    if kinds is None:
        return []
    if isinstance(kinds, str):
        raw = kinds.split(",")
    elif isinstance(kinds, (list, tuple, set)):
        raw = []
        for k in kinds:
            raw.extend(str(k).split(","))
    else:
        raise AppError("NF-OTL-005", message=f"--kind 必须是字符串或列表: {kinds!r}", fix="例如 --kind run --kind delivered", path="$.kind")
    out: list[str] = []
    for k in raw:
        name = str(k).strip()
        if not name:
            continue
        if name not in KINDS:
            raise AppError("NF-OTL-005", message=f"未知事件 kind: {name!r}（允许：{'|'.join(KINDS)}）",
                           fix="用 nf order-timeline show --help 查看合法 kind", path="$.kind")
        if name not in out:
            out.append(name)
    return sorted(out)


# --------------------------------------------------------------------------- schema validation

def _schema_issues(path: Path, doc: Any, code: str) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue(code, "$", "顶层必须是 JSON object")]
    if not path.is_file():
        return [_issue(code, "$", f"schema 缺失: {path}")]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue(code, "$", f"schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    out: list[dict] = []
    for e in sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda x: list(x.absolute_path)):
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(code, p, e.message))
    return out


def validate_timeline_schema(doc: Any) -> list[dict]:
    return _schema_issues(record_schema_path(), doc, "NF-OTL-001")


def _entry_sort_key(e: dict) -> tuple:
    dt = _parse_at(e.get("at"))
    assert dt is not None
    return (dt, KIND_ORDER.get(e.get("kind"), len(KINDS)), str(e.get("object_ref")))


def validate_timeline(doc: Any) -> list[dict]:
    """schema + 语义不变量 + timeline_digest 复算 + 计数/排序/filter 一致。空列表=合法。"""
    issues = validate_timeline_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-OTL-001", "$", f"时间线不可 canonical（禁浮点/非字符串键/超深）: {exc}")]
    try:
        recomputed = timeline_digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-OTL-003", "$.timeline_digest", f"timeline_digest 不可复算: {exc}")]
    if doc.get("timeline_digest") != recomputed:
        return [_issue("NF-OTL-003", "$.timeline_digest",
                       f"timeline_digest 不符：声明={doc.get('timeline_digest')} 复算={recomputed}（时间线被改/损坏）",
                       "不要手改时间线；用 nf order-timeline show 重新生成；来源变化请以新结果为准")]
    out: list[dict] = []
    entries = doc.get("entries") or []
    refs: set[str] = set()
    prev_key = None
    for i, e in enumerate(entries):
        base = f"$.entries[{i}]"
        if e.get("seq") != i + 1:
            out.append(_issue("NF-OTL-001", base + ".seq", f"seq 必须等于 1 基下标 {i + 1}，实际 {e.get('seq')}"))
        if e.get("at") is None or _parse_at(e.get("at")) is None:
            out.append(_issue("NF-OTL-001", base + ".at", f"at 不是可解析 ISO8601 时间: {e.get('at')!r}"))
        else:
            key = _entry_sort_key(e)
            if prev_key is not None and key < prev_key:
                out.append(_issue("NF-OTL-001", base, "entries 未按 (at, kind, object_ref) 稳定升序"))
            prev_key = key
        ref = e.get("object_ref")
        if ref in refs:
            out.append(_issue("NF-OTL-001", base + ".object_ref", f"object_ref 重复: {ref!r}"))
        refs.add(ref)
        if not _safe_path(e.get("path")):
            out.append(_issue("NF-OTL-001", base + ".path", f"path 必须是数据根相对安全 POSIX 路径: {e.get('path')!r}"))
        if not isinstance(e.get("pointer"), str) or not POINTER_RE.fullmatch(e.get("pointer", "")):
            out.append(_issue("NF-OTL-001", base + ".pointer", f"pointer 不是合法 JSON Pointer: {e.get('pointer')!r}"))
        dgst = e.get("digest")
        if dgst is not None and not (isinstance(dgst, str) and HEX64_RE.fullmatch(dgst)):
            out.append(_issue("NF-OTL-001", base + ".digest", "digest 必须为 64 位小写 hex"))
    counts = Counter(str(e.get("kind")) for e in entries)
    declared = {k: v for k, v in (doc.get("counts_by_kind") or {}).items() if v != 0}
    if declared != dict(counts):
        out.append(_issue("NF-OTL-001", "$.counts_by_kind", f"counts_by_kind 与 entries 不一致：声明={declared} 复算={dict(counts)}"))
    flt = doc.get("filter") or {}
    kinds = flt.get("kinds") or []
    active = bool(kinds or flt.get("failed") or flt.get("delivered"))
    if flt.get("active") is not active:
        out.append(_issue("NF-OTL-001", "$.filter.active", "filter.active 必须等于是否实际启用过滤"))
    for i, e in enumerate(entries):
        base = f"$.entries[{i}]"
        if kinds and e.get("kind") not in kinds:
            out.append(_issue("NF-OTL-001", base + ".kind", f"启用 --kind {kinds} 时出现未选 kind: {e.get('kind')}"))
        if flt.get("failed") and not isinstance(e.get("details"), dict) or (flt.get("failed") and not e.get("details", {}).get("failed")):
            out.append(_issue("NF-OTL-001", base + ".details.failed", "--failed 结果含非失败事件"))
        if flt.get("delivered") and e.get("kind") != "delivered":
            out.append(_issue("NF-OTL-001", base + ".kind", "--delivered 结果含非交付事件"))
    # generated_from / sources
    gf = doc.get("generated_from") or []
    gf_keys: set[tuple] = set()
    gf_valid = Counter()
    gf_invalid = Counter()
    for i, g in enumerate(gf):
        base = f"$.generated_from[{i}]"
        key = (g.get("kind"), g.get("path"), g.get("id"))
        if key in gf_keys:
            out.append(_issue("NF-OTL-001", base, f"generated_from 重复条目: {key}"))
        gf_keys.add(key)
        if g.get("status") == "ok":
            if not (isinstance(g.get("digest"), str) and HEX64_RE.fullmatch(g["digest"])):
                out.append(_issue("NF-OTL-001", base + ".digest", "status=ok 的 generated_from 必须带 64 位 hex 摘要"))
            gf_valid[g.get("kind")] += 1
        else:
            gf_invalid[g.get("kind")] += 1
    srcs = doc.get("sources") or []
    seen_src: set[str] = set()
    for i, s in enumerate(srcs):
        base = f"$.sources[{i}]"
        k = s.get("kind")
        if k in seen_src:
            out.append(_issue("NF-OTL-001", base + ".kind", f"sources kind 重复: {k!r}"))
        seen_src.add(k)
        if s.get("count") != gf_valid.get(k, 0) or s.get("invalid_count") != gf_invalid.get(k, 0):
            out.append(_issue("NF-OTL-001", base, f"sources[{k}] 计数与 generated_from 不一致"))
    if seen_src != set(SOURCE_KINDS):
        out.append(_issue("NF-OTL-001", "$.sources", f"sources 必须恰列出全部来源类别 {list(SOURCE_KINDS)}"))
    return out


# --------------------------------------------------------------------------- loading the order

def _load_order(root: Path, order_id: Any) -> tuple[dict, str, Path]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-OTL-004", message=f"生产单 id 不合法: {order_id!r}", fix="用 nf order list 查看已有 po_... 生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError("NF-OTL-004", message=f"生产单不存在: {path}", fix="用 nf order list 查看已有 po_... 生产单 id", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OTL-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OTL-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    if doc.get("id") != order_id:
        raise AppError("NF-OTL-004", message=f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}", fix="不要改名冒充生产单", path=str(path))
    try:
        dgst = digest(doc)
    except CanonicalError as exc:
        raise AppError("NF-OTL-006", message=f"生产单不可 canonical: {path.name}: {exc}", fix="修复生产单字段（禁浮点/非字符串键）", path=str(path)) from exc
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-OTL-006", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-OTL-006", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；时间线不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, dgst, path


# --------------------------------------------------------------------------- build

def build_timeline(root: Path, order_id: Any, *, kinds: Any = None, failed: bool = False,
                   delivered: bool = False) -> dict:
    root = Path(root)
    kind_filter = _norm_kinds(kinds)
    order, order_digest, order_path = _load_order(root, order_id)
    oid = order_id

    generated: dict[tuple, dict] = {}
    issues: dict[tuple, dict] = {}
    events: list[dict] = []
    seen: set[tuple] = set()
    adoption_keys: set[tuple] = set()
    watch_event_keys: set[tuple] = set()
    merge_history_keys: set[tuple] = set()
    run_cache: dict[str, dict | None] = {}
    run_seen_in_history: set[str] = set()

    def add_generated(kind: str, path: str, status: str, digest_value: str | None = None, gid: str | None = None) -> None:
        key = (kind, path, gid)
        if key in generated:
            return
        row: dict[str, Any] = {"kind": kind, "path": path, "digest": digest_value, "status": status}
        if gid is not None:
            row["id"] = gid
        generated[key] = row

    def add_issue(source: str, path: str, code: str, message: str) -> None:
        key = (source, path, code, message)
        if key in issues:
            return
        issues[key] = {"source": source, "path": path, "code": code, "message": _sanitize(message, 400)}

    def emit(key: tuple, *, at: Any, kind: str, by: Any, summary: str, revision: Any,
             object_ref: str, path: str, pointer: str, digest_obj: Any, details: dict | None = None,
             source: str | None = None) -> None:
        if key in seen:
            return
        if _parse_at(at) is None:
            add_issue(source or kind, path, "missing_timestamp", f"{object_ref} 缺可解析 at，未生成事件")
            return
        if not _safe_path(path):
            add_issue(source or kind, str(path), "unsafe_path", f"{object_ref} path 非数据根相对安全路径，未生成事件")
            return
        try:
            dg = digest(digest_obj)
        except CanonicalError as exc:
            add_issue(source or kind, path, "non_canonical", f"{object_ref} 不可 canonical: {exc}")
            return
        e: dict[str, Any] = {
            "seq": 0,
            "at": at if isinstance(at, str) else str(at),
            "kind": kind,
            "summary": _sanitize(summary) or kind,
            "object_ref": object_ref,
            "path": path,
            "pointer": pointer,
            "digest": dg,
        }
        bt = _by_text(by)
        if bt:
            e["by"] = bt
        if isinstance(revision, int) and not isinstance(revision, bool) and revision >= 1:
            e["revision"] = revision
        if details:
            e["details"] = details
        seen.add(key)
        events.append(e)

    # --- order file + revision snapshots
    add_generated("order", f"orders/{oid}.json", "ok", _file_sha(order_path), oid)
    rev_dir = root / "orders" / "revisions" / oid
    if rev_dir.is_dir():
        for rp in sorted(x for x in rev_dir.iterdir() if x.is_file() and re.fullmatch(r"r[1-9][0-9]*\.json", x.name)):
            rel = f"orders/revisions/{oid}/{rp.name}"
            raw = _raw_json(rp)
            if isinstance(raw, dict):
                add_generated("order_revision", rel, "ok", _file_sha(rp), rp.stem)
            else:
                add_generated("order_revision", rel, "invalid", _file_sha(rp), rp.stem)
                add_issue("order_revision", rel, "invalid_source", f"revision 快照不可读/非对象: {rp.name}")

    # --- delivery receipts (V7-08)
    for rp in sorted(dr._receipt_files(root, oid)):
        rel = _rel(root, rp) or f"delivery-receipts/{oid}/{rp.name}"
        try:
            rec = dr._read_receipt_file(rp)
        except AppError as exc:
            add_generated("delivery_receipt", rel, "invalid", _file_sha(rp), rp.stem)
            add_issue("delivery_receipt", rel, exc.code or "invalid_source", exc.message or "回执无效")
            continue
        add_generated("delivery_receipt", rel, "ok", _file_sha(rp), rec["id"])
        rev = rec.get("order_revision")
        d_by = rec.get("delivered_by")
        summary = f"交付回执 {rec['id']}（seq {rec.get('seq')}，{len(rec.get('files') or [])} 个文件）"
        if rec.get("redelivery_of"):
            summary += f"：重发 {rec['redelivery_of']}"
        summary += f"：{rec.get('reason') or ''}"
        if rec.get("receiver"):
            summary += f" → 接收方 {rec.get('receiver')}"
        emit(("delivery-receipt", rec["id"]), at=rec.get("delivered_at"), kind="delivered", by=d_by,
             summary=summary, revision=rev, object_ref=f"delivery-receipt:{rec['id']}", path=rel, pointer="",
             digest_obj=rec, details={
                 "receipt_id": rec["id"], "seq": rec.get("seq"), "order_id": rec.get("order_id"),
                 "order_digest": rec.get("order_digest"), "order_revision": rev,
                 "order_state_at_delivery": rec.get("order_state_at_delivery"),
                 "delivered_at": rec.get("delivered_at"), "delivered_by": d_by,
                 "reason": rec.get("reason"), "receiver": rec.get("receiver"), "note": rec.get("note"),
                 "redelivery_of": rec.get("redelivery_of"), "files_count": len(rec.get("files") or []),
                 "files_digest": rec.get("files_digest"), "receipt_digest": rec.get("receipt_digest"),
                 "kind": "delivery",
             }, source="delivery_receipt")

    # --- freezes (V7-07)
    try:
        fl = frz.list_freezes(root, order_id=oid)
    except AppError as exc:
        fl = {"freezes": [], "invalid": [{"file": f"order-freezes/{oid}", "path": str(root / "order-freezes" / oid),
                                          "error": {"code": exc.code, "message": exc.message}}]}
        add_issue("order_freeze", f"order-freezes/{oid}", exc.code or "invalid_source", exc.message or "冻结台账不可读")
    for inv in fl.get("invalid") or []:
        pth = inv.get("path") or (root / str(inv.get("file") or ""))
        rel = _rel(root, pth) or str(inv.get("file") or f"order-freezes/{oid}")
        err = inv.get("error") or {}
        add_generated("order_freeze", rel, "invalid", _file_sha(Path(pth)) if Path(pth).is_file() else None, None)
        add_issue("order_freeze", rel, err.get("code") or "invalid_source", err.get("message") or "冻结记录无效")
    for s in fl.get("freezes") or []:
        pth = Path(s.get("path") or "")
        if not pth.is_file():
            continue
        rel = _rel(root, pth) or f"order-freezes/{oid}/{pth.name}"
        raw = _raw_json(pth)
        if not isinstance(raw, dict):
            add_generated("order_freeze", rel, "invalid", _file_sha(pth), s.get("freeze_id"))
            add_issue("order_freeze", rel, "invalid_source", f"冻结记录不可读: {pth.name}")
            continue
        add_generated("order_freeze", rel, "ok", _file_sha(pth), raw.get("id"))
        fid = raw.get("id")
        for hi, h in enumerate(raw.get("history") or []):
            if not isinstance(h, dict):
                continue
            ev = h.get("event")
            if ev == "frozen":
                kind = "frozen"
                summary = f"冻结生产单：{h.get('reason') or ''}"
            elif ev == "unfrozen":
                kind = "unfrozen"
                summary = f"解冻生产单：{h.get('reason') or ''}"
            else:
                add_issue("order_freeze", rel, "unknown_freeze_event", f"冻结记录 {fid} 含未知 history event: {ev!r}")
                continue
            emit(("freeze", fid, h.get("seq"), hi), at=h.get("at"), kind=kind, by=h.get("by"), summary=summary,
                 revision=raw.get("order_revision"), object_ref=f"order-freeze:{fid}:{h.get('seq', hi)}",
                 path=rel, pointer=f"/history/{hi}", digest_obj=h, details={
                     "freeze_id": fid, "seq": h.get("seq"), "event": ev, "reason": h.get("reason"),
                     "order_digest": h.get("order_digest"), "permission": h.get("permission"),
                     "role": h.get("role"), "freeze_digest": raw.get("freeze_digest"),
                     "record_status": raw.get("status"), "frozen_at": raw.get("frozen_at"),
                 }, source="order_freeze")

    # --- branch records + branchsets (V7-04)
    valid_branches: list[tuple[dict, str]] = []
    for bp in br._branch_files(root):
        rel = _rel(root, bp) or f"order-branches/{bp.name}"
        b, err = br._try_read_branch(bp)
        if err is not None or b is None:
            raw = _raw_json(bp)
            related_raw = isinstance(raw, dict) and oid in (raw.get("main_order_id"), raw.get("parent_order_id"), raw.get("branch_order_id"))
            if related_raw:
                add_generated("order_branch", rel, "invalid", _file_sha(bp), bp.stem)
                add_issue("order_branch", rel, err.code if err is not None else "invalid_source",
                          err.message if err is not None else "支线记录无效")
            continue
        if oid not in (b.get("main_order_id"), b.get("parent_order_id"), b.get("branch_order_id")):
            continue
        add_generated("order_branch", rel, "ok", _file_sha(bp), b.get("id"))
        valid_branches.append((b, rel))
    valid_sets: list[tuple[dict, str]] = []
    for sp in br._set_files(root):
        rel = _rel(root, sp) or f"order-branches/sets/{sp.name}"
        sdoc, err = br._try_read_set(sp)
        if err is not None or sdoc is None:
            raw = _raw_json(sp)
            related_raw = isinstance(raw, dict) and (
                oid in (raw.get("main_order_id"), raw.get("initial_main_order_id"), raw.get("current_main_order_id"))
                or any(isinstance(a, dict) and oid in (a.get("from_main_order_id"), a.get("to_main_order_id"))
                       for a in (raw.get("adoptions") or [])))
            if related_raw:
                add_generated("order_branchset", rel, "invalid", _file_sha(sp), sp.stem)
                add_issue("order_branchset", rel, err.code if err is not None else "invalid_source",
                          err.message if err is not None else "主线台账无效")
            continue
        related = (oid in (sdoc.get("main_order_id"), sdoc.get("initial_main_order_id"), sdoc.get("current_main_order_id"))
                   or any(isinstance(a, dict) and oid in (a.get("from_main_order_id"), a.get("to_main_order_id"))
                          for a in (sdoc.get("adoptions") or [])))
        if not related:
            continue
        add_generated("order_branchset", rel, "ok", _file_sha(sp), sdoc.get("main_order_id"))
        valid_sets.append((sdoc, rel))
    set_main_ids = {s.get("main_order_id") for s, _ in valid_sets}
    for sdoc, rel in valid_sets:
        for ai, a in enumerate(sdoc.get("adoptions") or []):
            if not isinstance(a, dict):
                continue
            adoption_keys.add((a.get("branch_id"), a.get("adoption_digest")))
            adoption_keys.add((a.get("branch_id"), a.get("seq")))
            if not (oid in (a.get("from_main_order_id"), a.get("to_main_order_id")) or oid == sdoc.get("main_order_id")):
                continue
            emit(("branchset-adoption", sdoc.get("main_order_id"), a.get("seq"), ai), at=a.get("adopted_at"),
                 kind="adopted", by=a.get("adopted_by"),
                 summary=f"采纳支线 {a.get('branch_id')} 为主线：{a.get('from_main_order_id')} → {a.get('to_main_order_id')}（{a.get('reason') or ''}）",
                 revision=None, object_ref=f"order-branchset:{sdoc.get('main_order_id')}:adoption:{a.get('seq')}",
                 path=rel, pointer=f"/adoptions/{ai}", digest_obj=a, details={
                     "branch_id": a.get("branch_id"), "seq": a.get("seq"),
                     "from_main_order_id": a.get("from_main_order_id"), "to_main_order_id": a.get("to_main_order_id"),
                     "adopted_at": a.get("adopted_at"), "adopted_by": a.get("adopted_by"),
                     "reason": a.get("reason"), "adoption_digest": a.get("adoption_digest"),
                     "main_order_id": sdoc.get("main_order_id"), "source": "branchset",
                 }, source="order_branchset")
    for b, rel in valid_branches:
        bid = b.get("id")
        if oid != b.get("branch_order_id") and oid in (b.get("main_order_id"), b.get("parent_order_id")):
            emit(("branch-created", bid), at=b.get("created_at"), kind="branched", by=b.get("created_by"),
                 summary=f"创建支线 {bid}：从 {b.get('parent_order_id')} 派生 {b.get('branch_order_id')}（变更 {len((b.get('delta') or {}).get('changed_paths') or [])} 项）",
                 revision=None, object_ref=f"order-branch:{bid}:created", path=rel, pointer="",
                 digest_obj=b, details={
                     "branch_id": bid, "main_order_id": b.get("main_order_id"),
                     "parent_order_id": b.get("parent_order_id"), "branch_order_id": b.get("branch_order_id"),
                     "branch_index": b.get("branch_index"), "state": b.get("state"),
                     "override_fields": (b.get("delta") or {}).get("override_fields"),
                     "changed_paths": (b.get("delta") or {}).get("changed_paths"),
                     "created_at": b.get("created_at"), "created_by": b.get("created_by"),
                     "branch_digest": b.get("branch_digest"),
                 }, source="order_branch")
        if b.get("adopted_at") and (bid, b.get("adoption_digest")) not in adoption_keys and (bid, b.get("adoption_seq")) not in adoption_keys:
            emit(("branch-adopted", bid), at=b.get("adopted_at"), kind="adopted", by=b.get("adopted_by"),
                 summary=f"采纳支线 {bid}（{b.get('parent_order_id')} → {b.get('branch_order_id')}）：{b.get('adopt_reason') or ''}",
                 revision=None, object_ref=f"order-branch:{bid}:adopted", path=rel, pointer="", digest_obj=b,
                 details={"branch_id": bid, "adoption_seq": b.get("adoption_seq"),
                          "from_main_order_id": b.get("parent_order_id"), "to_main_order_id": b.get("branch_order_id"),
                          "adopted_at": b.get("adopted_at"), "adopted_by": b.get("adopted_by"),
                          "reason": b.get("adopt_reason"), "adoption_digest": b.get("adoption_digest"),
                          "source": "branch"}, source="order_branch")
        if b.get("superseded_at") and oid in (b.get("main_order_id"), b.get("parent_order_id"), b.get("branch_order_id")):
            emit(("branch-superseded", bid), at=b.get("superseded_at"), kind="superseded", by=b.get("superseded_by"),
                 summary=f"支线 {bid} 被取代：{b.get('superseded_reason') or ''}", revision=None,
                 object_ref=f"order-branch:{bid}:superseded", path=rel, pointer="", digest_obj=b,
                 details={"branch_id": bid, "superseded_at": b.get("superseded_at"),
                          "superseded_by": b.get("superseded_by"), "reason": b.get("superseded_reason"),
                          "branch_order_id": b.get("branch_order_id"), "state": b.get("state")},
                 source="order_branch")
        if b.get("discarded_at") and oid in (b.get("main_order_id"), b.get("parent_order_id"), b.get("branch_order_id")):
            emit(("branch-discarded", bid), at=b.get("discarded_at"), kind="discarded", by=b.get("discarded_by"),
                 summary=f"丢弃支线 {bid}：{b.get('discard_reason') or ''}", revision=None,
                 object_ref=f"order-branch:{bid}:discarded", path=rel, pointer="", digest_obj=b,
                 details={"branch_id": bid, "discarded_at": b.get("discarded_at"),
                          "discarded_by": b.get("discarded_by"), "reason": b.get("discard_reason"),
                          "branch_order_id": b.get("branch_order_id"), "state": b.get("state")},
                 source="order_branch")
        if b.get("main_order_id") not in set_main_ids and not any(
                i.get("path", "").endswith(f"order-branches/sets/{b.get('main_order_id')}.json") for i in issues.values()):
            add_issue("order_branch", f"order-branches/sets/{b.get('main_order_id')}.json", "branchset_missing",
                      f"支线 {bid} 的主线台账缺失，采纳事件可能不完整")

    # --- merge receipts (V7-06)
    for mp in mg._receipt_files(root):
        rel = _rel(root, mp) or f"order-merges/{mp.name}"
        try:
            rec = mg._read_receipt_file(mp)
        except AppError as exc:
            raw = _raw_json(mp)
            related_raw = isinstance(raw, dict) and oid in (
                raw.get("left_order_id"), raw.get("right_order_id"), raw.get("base_order_id"), raw.get("merged_order_id"))
            if related_raw:
                add_generated("order_merge_receipt", rel, "invalid", _file_sha(mp), mp.stem)
                add_issue("order_merge_receipt", rel, exc.code or "invalid_source", exc.message or "合并回执无效")
            continue
        roles: list[str] = []
        for role, key in (("merged", "merged_order_id"), ("left", "left_order_id"),
                          ("right", "right_order_id"), ("base", "base_order_id")):
            if rec.get(key) == oid:
                roles.append(role)
        if not roles:
            continue
        add_generated("order_merge_receipt", rel, "ok", _file_sha(mp), rec.get("merge_id"))
        merge_history_keys.add((rec.get("merged_order_id"), rec.get("at")))
        for role in roles:
            if role == "merged":
                summary = f"由合并 {rec.get('merge_id')} 生成：left={rec.get('left_order_id')} + right={rec.get('right_order_id')}"
            else:
                summary = (f"参与合并 {rec.get('merge_id')}（{role}）："
                           f"生成 {rec.get('merged_order_id')}（left={rec.get('left_order_id')}, right={rec.get('right_order_id')}）")
            emit(("merge", rec.get("merge_id"), role), at=rec.get("at"), kind="merged", by=rec.get("by"),
                 summary=summary, revision=None, object_ref=f"order-merge:{rec.get('merge_id')}:{role}",
                 path=rel, pointer="", digest_obj=rec, details={
                     "merge_id": rec.get("merge_id"), "plan_id": rec.get("plan_id"), "role": role,
                     "left_order_id": rec.get("left_order_id"), "left_digest": rec.get("left_digest"),
                     "right_order_id": rec.get("right_order_id"), "right_digest": rec.get("right_digest"),
                     "base_order_id": rec.get("base_order_id"), "base_digest": rec.get("base_digest"),
                     "merged_order_id": rec.get("merged_order_id"), "merged_order_digest": rec.get("merged_order_digest"),
                     "choices_count": len(rec.get("choices") or {}), "auto_fields": rec.get("auto_fields"),
                     "at": rec.get("at"), "by": rec.get("by"), "receipt_digest": rec.get("receipt_digest"),
                 }, source="order_merge_receipt")

    # --- order history (V6-01) + runs (V6-01 / nf-run/1)
    runs = [r for r in (order.get("runs") or []) if isinstance(r, dict)]
    runs_by_dir = {r.get("run_dir"): r for r in runs if isinstance(r.get("run_dir"), str)}

    def load_run(run_dir: Any, ref: dict | None = None) -> dict:
        key = str(run_dir)
        if key in run_cache:
            return run_cache[key]  # type: ignore[return-value]
        out: dict[str, Any] = {"status": None, "path": None, "state": "missing", "rel": None, "error": None, "sha": None}
        if not isinstance(run_dir, str) or not _safe_path(run_dir):
            out.update(state="invalid", error="run_dir 非数据根相对安全路径")
            run_cache[key] = out
            return out
        rp = root / run_dir / "run.json"
        rel = f"{run_dir}/run.json"
        out["rel"] = rel
        out["path"] = str(rp)
        if not rp.is_file():
            out["state"] = "missing"
            out["error"] = "run.json 缺失"
            add_generated("run", rel, "missing", None, (ref or {}).get("run_id"))
            add_issue("run", rel, "run_json_missing", f"运行记录缺 run.json: {rel}（不伪造运行状态）")
            run_cache[key] = out
            return out
        out["sha"] = _file_sha(rp)
        raw = _raw_json(rp)
        if not isinstance(raw, dict) or raw.get("schema") != "nf-run/1":
            out["state"] = "invalid"
            out["error"] = "run.json 非 nf-run/1 或不可读"
            add_generated("run", rel, "invalid", out["sha"], (ref or {}).get("run_id"))
            add_issue("run", rel, "run_json_invalid", f"run.json 无效（非 nf-run/1 或坏 JSON）: {rel}")
            run_cache[key] = out
            return out
        rid = raw.get("run_id")
        if ref is not None and ref.get("run_id") is not None and rid != ref.get("run_id"):
            out["state"] = "invalid"
            out["error"] = f"run_id 不符: run.json={rid} vs order.runs={ref.get('run_id')}"
            add_generated("run", rel, "invalid", out["sha"], ref.get("run_id"))
            add_issue("run", rel, "run_id_mismatch", out["error"])
            run_cache[key] = out
            return out
        if raw.get("status") not in ("stopped", "awaiting_gate", "completed"):
            out["state"] = "invalid"
            out["error"] = f"未知 run status: {raw.get('status')!r}"
            add_generated("run", rel, "invalid", out["sha"], rid)
            add_issue("run", rel, "run_status_unknown", out["error"])
            run_cache[key] = out
            return out
        out.update(state="ok", status=raw.get("status"))
        add_generated("run", rel, "ok", out["sha"], rid)
        run_cache[key] = out
        return out

    for i, h in enumerate(order.get("history") or []):
        if not isinstance(h, dict):
            add_issue("order_history", f"orders/{oid}.json", "invalid_history_entry", f"history[{i}] 非对象，未生成事件")
            continue
        action = h.get("action")
        rel = f"orders/{oid}.json"
        ptr = f"/history/{i}"
        at = h.get("at")
        actor = h.get("actor")
        rev = h.get("revision")
        detail = h.get("detail") if isinstance(h.get("detail"), str) else ""
        base_details: dict[str, Any] = {"action": action, "detail": detail}
        if action == "created":
            emit(("history", oid, i), at=at, kind="created", by=actor, summary=("创建生产单" + (f"：{detail}" if detail else "")),
                 revision=rev, object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h,
                 details=base_details, source="order_history")
        elif action == "edited":
            fields: list[str] = []
            if detail.startswith("fields:"):
                fields = [x.strip() for x in detail[len("fields:"):].split(",") if x.strip()]
            param_fields = [f for f in fields if f in PARAM_FIELDS]
            other_fields = [f for f in fields if f not in PARAM_FIELDS]
            is_param = bool(fields) and not other_fields
            kind = "param_changed" if is_param else "edited"
            d = dict(base_details)
            if fields:
                d["changed_fields"] = fields
                d["param_fields"] = param_fields
            emit(("history", oid, i), at=at, kind=kind, by=actor,
                 summary=(("修改参数/配方" if is_param else "编辑生产单") + (f"：{detail}" if detail else "")),
                 revision=rev, object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h,
                 details=d, source="order_history")
        elif action == "released":
            emit(("history", oid, i), at=at, kind="released", by=actor,
                 summary="发布生产单（released）" + (f"：{detail}" if detail else ""), revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=base_details, source="order_history")
        elif action == "revised":
            emit(("history", oid, i), at=at, kind="revised", by=actor,
                 summary="修订到新 revision" + (f"：{detail}" if detail else ""), revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=base_details, source="order_history")
        elif action == "closed":
            emit(("history", oid, i), at=at, kind="closed", by=actor,
                 summary="关闭生产单" + (f"：{detail}" if detail else ""), revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=base_details, source="order_history")
        elif action == "archived":
            emit(("history", oid, i), at=at, kind="archived", by=actor,
                 summary="归档生产单" + (f"：{detail}" if detail else ""), revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=base_details, source="order_history")
        elif action == "run_recorded":
            run_seen_in_history.add(detail)
            ref = runs_by_dir.get(detail)
            if ref is None:
                add_issue("order_history", rel, "run_ref_missing",
                          f"history[{i}] run_recorded 的 run_dir={detail!r} 未出现在 order.runs[]")
            info = load_run(detail, ref)
            st = info.get("status")
            st_txt = RUN_STATUS_ZH.get(st, st or ("run.json 缺失" if info.get("state") == "missing" else "状态未知/损坏"))
            d = dict(base_details)
            d.update({"failed": False, "run_dir": detail, "run_id": (ref or {}).get("run_id"),
                      "run_status": st, "run_state": info.get("state"), "run_path": info.get("rel"),
                      "run_digest": info.get("sha"), "completed": (st == "completed") if st else None})
            if info.get("error"):
                d["run_error"] = info.get("error")
            emit(("history", oid, i), at=at, kind="run", by=actor,
                 summary=f"运行 {detail}：{st_txt}", revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=d, source="order_history")
        elif action == "run_failed":
            d = dict(base_details)
            d.update({"failed": True, "error": detail, "run_dir": detail})
            emit(("history", oid, i), at=at, kind="run", by=actor,
                 summary=f"运行失败：{detail}", revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h, details=d, source="order_history")
        elif action == "merged":
            if (oid, at) in merge_history_keys:
                continue  # 同一逻辑合并事件以 V7-06 合并回执为规范来源（去重）
            emit(("history", oid, i), at=at, kind="merged", by=actor,
                 summary="合并生成生产单" + (f"：{detail}" if detail else ""), revision=rev,
                 object_ref=f"order:{oid}:history:{i}", path=rel, pointer=ptr, digest_obj=h,
                 details={**base_details, "source": "history"}, source="order_history")
        else:
            add_issue("order_history", rel, "unknown_history_action",
                      f"history[{i}] action={action!r} 未识别，未伪造事件（detail={detail!r}）")
    # runs[] entries with no run_recorded history: load source as generated_from/issue, never invent timestamp
    for ri, r in enumerate(runs):
        rd = r.get("run_dir")
        if rd in run_seen_in_history:
            continue
        info = load_run(rd, r)
        add_issue("run", info.get("rel") or f"orders/{oid}.json", "run_without_history",
                  f"order.runs[{ri}] run_id={r.get('run_id')} 缺 run_recorded 历史记录（无真实时间戳，不伪造事件；run.json state={info.get('state')}）")

    # --- watch events + pending (V7-05)
    all_events, invalid_events = wt._scan_events(root)
    for inv in invalid_events:
        ip = Path(inv.get("path") or "")
        raw = _raw_json(ip)
        related_raw = isinstance(raw, dict) and any(
            isinstance(t, dict) and oid in (t.get("order_id"), t.get("new_order_id")) for t in (raw.get("triggered") or []))
        if related_raw:
            rel = _rel(root, ip) or f"watch-events/{ip.name}"
            add_generated("watch_event", rel, "invalid", _file_sha(ip), ip.stem)
            e = inv.get("error") or {}
            add_issue("watch_event", rel, e.get("code") or "invalid_source", e.get("message") or "watch 事件无效")
    for e in all_events:
        matches = [(ti, t) for ti, t in enumerate(e.get("triggered") or [])
                   if isinstance(t, dict) and oid in (t.get("order_id"), t.get("new_order_id"))]
        if not matches:
            continue
        eid = e.get("id")
        rel = f"watch-events/{eid}.json"
        add_generated("watch_event", rel, "ok", _file_sha(root / rel), eid)
        watch_event_keys.add((e.get("watch_id"), e.get("event_id", eid)))
        watch_event_keys.add((e.get("watch_id"), eid))
        for ti, t in matches:
            if t.get("new_order_id") == oid and t.get("order_id") != oid:
                what = f"自动重跑：由 {t.get('order_id')} 派生新 draft {oid}"
            elif t.get("action") == "pending_rerun":
                what = f"待重跑：{t.get('reason') or ''}"
            else:
                what = f"{t.get('action') or ''}：{t.get('reason') or ''}"
            summary = f"watch {e.get('watch_name') or e.get('watch_id')} 检测到来源变化（{e.get('source_kind')} {e.get('source')}）→ {what}"
            emit(("watch-event", e.get("watch_id"), eid, ti), at=e.get("at"), kind="watch_event", by=e.get("by"),
                 summary=summary, revision=None,
                 object_ref=f"watch-event:{eid}:triggered:{ti}", path=rel, pointer=f"/triggered/{ti}",
                 digest_obj=t, details={
                     "watch_id": e.get("watch_id"), "watch_name": e.get("watch_name"), "watch_action": e.get("watch_action"),
                     "event_id": eid, "source": e.get("source"), "source_kind": e.get("source_kind"),
                     "old_digest": e.get("old_digest"), "new_digest": e.get("new_digest"),
                     "old_state": e.get("old_state"), "new_state": e.get("new_state"),
                     "order_id": t.get("order_id"), "reason": t.get("reason"), "action": t.get("action"),
                     "new_order_id": t.get("new_order_id"), "state": t.get("state"), "pending": t.get("pending"),
                     "protected_reason": t.get("protected_reason"), "evidence": t.get("evidence"),
                     "event_digest": e.get("event_digest"), "at": e.get("at"), "by": e.get("by"),
                 }, source="watch_event")
    p_docs, p_invalid = wt._scan_pending(root)
    for inv in p_invalid:
        if inv.get("file") != f"{oid}.json":
            continue
        rel = f"watch-pending/{oid}.json"
        ip = Path(inv.get("path") or (root / rel))
        add_generated("watch_pending", rel, "invalid", _file_sha(ip), oid)
        e = inv.get("error") or {}
        add_issue("watch_pending", rel, e.get("code") or "invalid_source", e.get("message") or "watch-pending 无效")
    for pdoc in p_docs:
        if pdoc.get("order_id") != oid:
            continue
        rel = f"watch-pending/{oid}.json"
        add_generated("watch_pending", rel, "ok", _file_sha(root / rel), oid)
        for i, en in enumerate(pdoc.get("entries") or []):
            if not isinstance(en, dict):
                continue
            if (en.get("watch_id"), en.get("event_id")) in watch_event_keys:
                continue  # 与同一 watch 事件去重（pending 只是该事件的待办投影）
            emit(("watch-pending", en.get("watch_id"), en.get("event_id"), oid, i), at=en.get("at"),
                 kind="watch_pending", by=en.get("by"),
                 summary=f"待重跑：来源 {en.get('source')} 已变化（{en.get('reason') or ''}）", revision=None,
                 object_ref=f"watch-pending:{oid}:{i}", path=rel, pointer=f"/entries/{i}", digest_obj=en,
                 details={
                     "watch_id": en.get("watch_id"), "event_id": en.get("event_id"), "source": en.get("source"),
                     "reason": en.get("reason"), "action": en.get("action"), "old_digest": en.get("old_digest"),
                     "new_digest": en.get("new_digest"), "protected_reason": en.get("protected_reason"),
                     "at": en.get("at"), "by": en.get("by"),
                 }, source="watch_pending")

    # --- sort (at, kind order, object_ref), then apply filters and renumber seq 1..n
    events.sort(key=_entry_sort_key)
    flt_kinds = kind_filter
    def keep(e: dict) -> bool:
        if flt_kinds and e.get("kind") not in flt_kinds:
            return False
        if failed and not (isinstance(e.get("details"), dict) and e["details"].get("failed") is True):
            return False
        if delivered and e.get("kind") != "delivered":
            return False
        return True
    selected = [e for e in events if keep(e)]
    for si, e in enumerate(selected):
        e["seq"] = si + 1
    counts = dict(sorted(Counter(e["kind"] for e in selected).items()))
    gen_rows = sorted(generated.values(), key=lambda g: (SOURCE_ORDER.get(g.get("kind"), len(SOURCE_KINDS)), g.get("path", ""), g.get("id") or ""))
    src_rows = []
    for k in SOURCE_KINDS:
        rows = [g for g in gen_rows if g.get("kind") == k]
        src_rows.append({"kind": k, "present": bool(rows),
                         "count": sum(1 for g in rows if g.get("status") == "ok"),
                         "invalid_count": sum(1 for g in rows if g.get("status") != "ok")})
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "order_id": oid,
        "current_order_digest": order_digest,
        "generated_from": gen_rows,
        "entries": selected,
        "counts_by_kind": counts,
        "filter": {"kinds": list(flt_kinds), "failed": bool(failed), "delivered": bool(delivered),
                   "active": bool(flt_kinds or failed or delivered)},
        "issues": sorted(issues.values(), key=lambda i: (i.get("path", ""), i.get("code", ""), i.get("message", ""))),
        "sources": src_rows,
    }
    doc["timeline_digest"] = timeline_digest(doc)
    return doc


# --------------------------------------------------------------------------- refs / show / verify

def show_timeline(root: Path, order_id: Any, *, kinds: Any = None, failed: bool = False,
                  delivered: bool = False) -> dict:
    return build_timeline(root, order_id, kinds=kinds, failed=failed, delivered=delivered)


def check_refs(root: Path, doc: dict) -> list[dict]:
    """逐条验证：path 文件存在、pointer 可解析、对象 canonical digest == entry.digest；
    generated_from status=ok 的文件 sha256 == digest。返回问题列表（空=全部可跳可验）。"""
    root = Path(root)
    out: list[dict] = []
    cache: dict[str, Any] = {}
    for e in doc.get("entries") or []:
        rel = e.get("path")
        p = root / str(rel)
        if not _safe_path(rel) or not p.is_file():
            out.append({"code": "ref_missing", "path": str(rel), "object_ref": e.get("object_ref"),
                        "message": f"对象文件不存在: {rel}"})
            continue
        if rel not in cache:
            raw = _raw_json(p)
            if raw is None:
                out.append({"code": "ref_unreadable", "path": str(rel), "object_ref": e.get("object_ref"),
                            "message": f"对象文件不可读/坏 JSON: {rel}"})
                cache[rel] = False
                continue
            cache[rel] = raw
        raw = cache[rel]
        if raw is False:
            continue
        try:
            obj = _ptr_get(raw, e.get("pointer", ""))
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            out.append({"code": "pointer_unresolved", "path": str(rel), "object_ref": e.get("object_ref"),
                        "pointer": e.get("pointer"), "message": f"pointer 无法解析: {e.get('pointer')!r} ({exc})"})
            continue
        if e.get("digest") is not None:
            try:
                actual = digest(obj)
            except CanonicalError as exc:
                out.append({"code": "digest_uncomputable", "path": str(rel), "object_ref": e.get("object_ref"),
                            "message": f"对象不可 canonical: {exc}"})
                continue
            if actual != e.get("digest"):
                out.append({"code": "digest_mismatch", "path": str(rel), "object_ref": e.get("object_ref"),
                            "pointer": e.get("pointer"), "expected": e.get("digest"), "actual": actual,
                            "message": f"对象摘要不符（来源被改）: {rel}#{e.get('pointer')}"})
    for g in doc.get("generated_from") or []:
        if g.get("status") != "ok":
            continue
        p = root / str(g.get("path"))
        if not _safe_path(g.get("path")) or not p.is_file():
            out.append({"code": "source_missing", "path": g.get("path"), "kind": g.get("kind"),
                        "message": f"generated_from 来源缺失: {g.get('path')}"})
            continue
        actual = _file_sha(p)
        if actual != g.get("digest"):
            out.append({"code": "source_digest_mismatch", "path": g.get("path"), "kind": g.get("kind"),
                        "expected": g.get("digest"), "actual": actual,
                        "message": f"generated_from 字节摘要不符（来源被改）: {g.get('path')}"})
    return out


def _stale_error(order_id: str, snapshot_digest: str, live_digest: str | None, extra: dict | None = None) -> AppError:
    res: dict[str, Any] = {"verified": False, "stale": True, "order_id": order_id,
                           "snapshot_digest": snapshot_digest, "live_digest": live_digest}
    if extra:
        res.update(extra)
    return AppError("NF-OTL-007",
                    message=f"时间线快照已过期（stale）：来源/订单已变化。快照={snapshot_digest} 当前={live_digest}",
                    fix="重新运行 nf order-timeline show <order_id> 生成当前时间线；不要把旧快照当当前事实",
                    path="$.timeline_digest", result=res)


def verify_timeline(root: Path, *, order_id: Any = None, file_path: Any = None,
                    kinds: Any = None, failed: bool = False, delivered: bool = False) -> dict:
    root = Path(root)
    explicit_filter = bool(_norm_kinds(kinds) or failed or delivered)
    if file_path is not None:
        if explicit_filter:
            raise AppError("NF-OTL-005", message="verify --file 不允许同时给 --kind/--failed/--delivered（过滤条件随快照）",
                           fix="去掉过滤参数；快照自带 filter", path="$.filter")
        p = Path(file_path)
        if not p.is_file():
            raise AppError("NF-OTL-002", message=f"时间线快照文件不存在: {p}", fix="给 nf order-timeline show 保存的真实 JSON 路径", path=str(p))
        try:
            snap = read_json(p)
        except AppError as exc:
            raise AppError("NF-OTL-003", message=f"时间线快照不是合法 JSON（可能被改）: {p.name}: {exc.message}", fix="重新 show 保存；不要手改快照", path=str(p)) from exc
        st_issues = validate_timeline(snap)
        if st_issues:
            raise _issues_to_error(st_issues)
        oid = snap.get("order_id")
        flt = snap.get("filter") or {}
        try:
            live = build_timeline(root, oid, kinds=flt.get("kinds") or None,
                                  failed=bool(flt.get("failed")), delivered=bool(flt.get("delivered")))
        except AppError as exc:
            if exc.code in ("NF-OTL-004", "NF-OTL-006"):
                raise _stale_error(oid, snap.get("timeline_digest", ""), None,
                                   {"live_error": {"code": exc.code, "message": exc.message}}) from exc
            raise
        if live.get("timeline_digest") != snap.get("timeline_digest"):
            raise _stale_error(oid, snap.get("timeline_digest", ""), live.get("timeline_digest"))
        ref_issues = check_refs(root, snap)
        if ref_issues:
            raise AppError("NF-OTL-008", message=f"时间线对象引用校验失败（{len(ref_issues)} 条）：{ref_issues[0].get('message')}",
                           fix="来源文件被改/缺失；重新 show 生成当前时间线并检查 issues", path=str(ref_issues[0].get("path")),
                           result={"verified": False, "issues": ref_issues})
        return {"schema": VERIFY_SCHEMA, "verified": True, "mode": "snapshot", "order_id": oid,
                "timeline_digest": snap.get("timeline_digest"), "stale": False, "live_checked": True,
                "refs_checked": len(snap.get("entries") or []),
                "sources_checked": sum(1 for g in (snap.get("generated_from") or []) if g.get("status") == "ok"),
                "filter": flt, "checks": {"schema": True, "digest_recomputed": True, "counts_match": True,
                                          "sorted_unique": True, "filter_matches": True, "live_digest_matches": True,
                                          "refs_resolve": True, "source_digests_match": True},
                "path": str(p)}
    if order_id is None:
        raise AppError("NF-OTL-005", message="verify 需要订单 id（po_...）或 --file <timeline.json>",
                       fix="用 nf order-timeline verify po_... 或 verify --file timeline.json", path="$")
    live = build_timeline(root, order_id, kinds=kinds, failed=failed, delivered=delivered)
    issues = validate_timeline(live)
    if issues:
        raise _issues_to_error(issues)
    ref_issues = check_refs(root, live)
    if ref_issues:
        raise AppError("NF-OTL-008", message=f"时间线对象引用校验失败（{len(ref_issues)} 条）：{ref_issues[0].get('message')}",
                       fix="检查/恢复来源文件；重新 show 生成", path=str(ref_issues[0].get("path")),
                       result={"verified": False, "issues": ref_issues})
    return {"schema": VERIFY_SCHEMA, "verified": True, "mode": "live", "order_id": order_id,
            "timeline_digest": live.get("timeline_digest"), "stale": False, "live_checked": True,
            "refs_checked": len(live.get("entries") or []),
            "sources_checked": sum(1 for g in (live.get("generated_from") or []) if g.get("status") == "ok"),
            "filter": live.get("filter"), "checks": {"schema": True, "digest_recomputed": True, "counts_match": True,
                                                     "sorted_unique": True, "filter_matches": True,
                                                     "live_digest_matches": True, "refs_resolve": True,
                                                     "source_digests_match": True},
            "path": str(root / "orders" / f"{order_id}.json")}


def render_human(doc: dict) -> str:
    oid = doc.get("order_id")
    lines = [f"生产单时间线 · {oid} · {len(doc.get('entries') or [])} 条事件",
             f"order_digest={doc.get('current_order_digest')}",
             f"timeline_digest={doc.get('timeline_digest')}"]
    flt = doc.get("filter") or {}
    if flt.get("active"):
        parts = []
        if flt.get("kinds"):
            parts.append("kind=" + ",".join(flt["kinds"]))
        if flt.get("failed"):
            parts.append("failed")
        if flt.get("delivered"):
            parts.append("delivered")
        lines.append("过滤: " + " · ".join(parts))
    absent = [s["kind"] for s in (doc.get("sources") or []) if not s.get("present")]
    if absent:
        lines.append("无记录的来源: " + ", ".join(absent))
    if doc.get("issues"):
        lines.append(f"来源问题 {len(doc['issues'])} 条（详见 --json / issues[]）")
    if not doc.get("entries"):
        lines.append("（无匹配事件）")
    for e in doc.get("entries") or []:
        d = e.get("details") or {}
        flag = " [FAILED]" if d.get("failed") is True else ""
        by = e.get("by") or "-"
        rev = f" rev={e['revision']}" if e.get("revision") is not None else ""
        lines.append(f"{e.get('seq')}. {e.get('at')} [{e.get('kind')}]{flag} by={by}{rev} · {e.get('summary')}")
        lines.append(f"   → {e.get('path')}#{e.get('pointer')} · {e.get('object_ref')} · digest={e.get('digest')}")
    return "\n".join(lines)
