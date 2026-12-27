"""V7-05 触发式重跑（watch）纯 Python 引擎：nf-watch/1 + nf-watch-event/1 + nf-watch-pending/1。

规则声明受 watch 的 source（input_file / template / dataset / order_param）与动作（mark_pending / auto_rerun），
watch add 时记录当前真实 digest 作为 baseline；scan 时重新读取真实 source 对比 baseline：无变化不产生事件，
有变化按真实订单引用（inputs[].uri / tags / history 的 template 引用 / dataset uri）解析相关订单，每个变化 source
生成一条 nf-watch-event/1 事件（old/new digest + triggered[]）。mark_pending 只写事件 + watch-pending 标记文件，
绝不改订单字节；auto_rerun 仅对 draft 且无 release_digest 的订单派生全新 draft 子单（新 po_ id / revision=1 / runs=[]），
对 released/closed/archived 或带 release_digest 的单一律不覆盖，只标 pending 并给 protected_reason；父单字节永不变。
pause/resume 持久状态（--confirm + 非空 --reason + 具名 --by）；paused 时 scan skipped、不写事件、baseline 不变。
watch_digest / event_digest / pending_digest 被改即 fail-closed。纯 Python CLI/模块：不新增 Rust op / MCP / Studio 页。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json as _json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from . import production_template as pt
from .canonical import CanonicalError, canonical_bytes, digest
from .errors import AppError
from .io_utils import ensure_dir, write_json_atomic

SCHEMA = "nf-watch/1"
EVENT_SCHEMA = "nf-watch-event/1"
PENDING_SCHEMA = "nf-watch-pending/1"
CREATE_SCHEMA = "nf-watch-create/1"
LIST_SCHEMA = "nf-watch-list/1"
SHOW_SCHEMA = "nf-watch-show/1"
CONTROL_SCHEMA = "nf-watch-control/1"
SCAN_SCHEMA = "nf-watch-scan/1"
EVENT_LIST_SCHEMA = "nf-watch-event-list/1"
EVENT_SHOW_SCHEMA = "nf-watch-event-show/1"
PENDING_LIST_SCHEMA = "nf-watch-pending-list/1"

WATCH_ID_RE = re.compile(r"^wt_[a-z0-9][a-z0-9-]{1,62}$")
EVENT_ID_RE = re.compile(r"^we_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
TEMPLATE_ID_RE = re.compile(r"^pt_[a-z0-9][a-z0-9-]{1,62}$")
DS_ID_RE = re.compile(r"^ds_[a-z0-9]{16}$")
SLOT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
KINDS = ("input_file", "template", "dataset", "order_param")
ACTIONS = ("mark_pending", "auto_rerun")
ORDER_STATES = ("draft", "released", "closed", "archived")
REUSABLE_FIELDS = ("title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags")

VALID_CODES = ("NF-WCH-001", "NF-WCH-002", "NF-WCH-003", "NF-WCH-004", "NF-WCH-005", "NF-WCH-006",
               "NF-WCH-007", "NF-WCH-008", "NF-WCH-009", "NF-WCH-010")


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def watch_schema_path() -> Path:
    return _schema_dir() / "watch" / "nf-watch.schema.json"


def event_schema_path() -> Path:
    return _schema_dir() / "watch" / "nf-watch-event.schema.json"


def pending_schema_path() -> Path:
    return _schema_dir() / "watch" / "nf-watch-pending.schema.json"


def _schema_dir() -> Path:
    from .paths import schema_dir
    return schema_dir()


# --------------------------------------------------------------------------- digests

def watch_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "watch_digest"})


def event_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "event_digest"})


def pending_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "pending_digest"})


def _digest_any(value: Any) -> str:
    """订单参数摘要：优先 canonical digest；遇到 canonical 不允许的浮点等回落为稳定 JSON sha256。"""
    try:
        return digest(value)
    except (CanonicalError, TypeError, ValueError):
        raw = _json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- paths

def watches_root(root: Path) -> Path:
    return Path(root) / "watches"


def watch_path(root: Path, watch_id: str) -> Path:
    return watches_root(root) / f"{watch_id}.json"


def events_root(root: Path) -> Path:
    return Path(root) / "watch-events"


def event_path(root: Path, event_id: str) -> Path:
    return events_root(root) / f"{event_id}.json"


def pending_root(root: Path) -> Path:
    return Path(root) / "watch-pending"


def pending_path(root: Path, order_id: str) -> Path:
    return pending_root(root) / f"{order_id}.json"


def _check_watch_id(watch_id: Any) -> str:
    if not isinstance(watch_id, str) or not WATCH_ID_RE.fullmatch(watch_id):
        raise AppError("NF-WCH-007", message=f"watch id 不合法: {watch_id!r}",
                       fix="watch id 形如 wt_<小写字母数字->（如 wt_0123456789abcdef）", path="$.watch_id")
    return watch_id


def _check_event_id(event_id: Any) -> str:
    if not isinstance(event_id, str) or not EVENT_ID_RE.fullmatch(event_id):
        raise AppError("NF-WCH-007", message=f"event id 不合法: {event_id!r}",
                       fix="event id 形如 we_<小写字母数字->（如 we_0123456789abcdef）", path="$.event_id")
    return event_id


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-WCH-004", message=f"写入锁被占用: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, ('{"pid": %d, "at": "%s"}' % (os.getpid(), now_iso())).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- validation helpers

def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code, "path": path, "message": message,
            "fix": fix or "按 app/schema/watch/ 的闭合 schema 与 nf watch show/event-show 的 issues 修复；不要手改 watch 文件"}


def _nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _schema_issues(path: Path, doc: Any, code: str) -> list[dict]:
    if not path.is_file():
        return [_issue(code, "$", f"schema 缺失: {path}")]
    try:
        schema = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue(code, "$", f"schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(code, p, e.message))
    return out


def _raise_issues(issues: list[dict]) -> None:
    first = next((i for i in issues if i.get("code") == "NF-WCH-003"), None) or issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else "NF-WCH-001"
    raise AppError(code, message=f"{first.get('message', 'watch 不合法')}（共 {len(issues)} 条）",
                   fix=first.get("fix") or "按 issues[].path/fix 修复", path=first.get("path"),
                   result={"issues": issues})


def _valid_rel_path(path: Any) -> bool:
    if not isinstance(path, str) or not path.strip():
        return False
    if path != path.strip() or "\\" in path or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        return False
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return True


def _spec_semantic_issues(spec: Any, path: str) -> list[dict]:
    out: list[dict] = []
    if not isinstance(spec, dict):
        return [_issue("NF-WCH-001", path, "watch 规格必须是 object")]
    kind = spec.get("kind")
    if kind not in KINDS:
        return [_issue("NF-WCH-001", path + ".kind", f"未知 watch kind: {kind!r}")]
    sp = spec.get("path")
    rf = spec.get("ref")
    if kind == "input_file":
        if sp is None or rf is not None:
            out.append(_issue("NF-WCH-001", path, "kind=input_file 必须给 path 且 ref 为 null"))
        elif not _valid_rel_path(sp):
            out.append(_issue("NF-WCH-001", path + ".path", f"input_file path 必须是数据根内相对 POSIX 路径: {sp!r}"))
    elif kind == "template":
        if not isinstance(rf, str) or not TEMPLATE_ID_RE.fullmatch(rf) or sp is not None:
            out.append(_issue("NF-WCH-001", path, "kind=template 必须给 pt_... 的 ref 且 path 为 null"))
    elif kind == "dataset":
        ok = isinstance(rf, str) and (bool(DS_ID_RE.fullmatch(rf)) or (rf.startswith("slot:") and bool(SLOT_RE.fullmatch(rf[5:]))))
        if not ok or sp is not None:
            out.append(_issue("NF-WCH-001", path, "kind=dataset 必须给 ds_<16hex> 或 slot:<槽位名> 的 ref 且 path 为 null"))
    elif kind == "order_param":
        if not isinstance(rf, str) or not ORDER_ID_RE.fullmatch(rf) or sp is not None:
            out.append(_issue("NF-WCH-001", path, "kind=order_param 必须给 po_... 的 ref 且 path 为 null"))
    return out


def _source_key(spec: dict) -> str:
    if spec.get("kind") == "input_file":
        return f"input_file:{spec.get('path')}"
    return f"{spec.get('kind')}:{spec.get('ref')}"


# --------------------------------------------------------------------------- validation: watch

def validate_watch_schema(doc: Any) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("NF-WCH-001", "$", "watch 顶层必须是 JSON object")]
    return _schema_issues(watch_schema_path(), doc, "NF-WCH-001")


def validate_watch(doc: Any) -> list[dict]:
    issues = validate_watch_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        return [_issue("NF-WCH-001", "$", f"watch 不可 canonical: {exc}")]
    watches = doc.get("watches") or []
    keys: list[str] = []
    for i, spec in enumerate(watches):
        sp_issues = _spec_semantic_issues(spec, f"$.watches[{i}]")
        issues.extend(sp_issues)
        if not sp_issues:
            key = _source_key(spec)
            if key in keys:
                issues.append(_issue("NF-WCH-001", f"$.watches[{i}]", f"重复的 watch source: {key}"))
            keys.append(key)
    baseline = doc.get("baseline") if isinstance(doc.get("baseline"), dict) else {}
    if set(baseline.keys()) != set(keys):
        issues.append(_issue("NF-WCH-001", "$.baseline", f"baseline 的 key 必须与 watches 的 source 一一对应: watches={sorted(keys)} baseline={sorted(baseline.keys())}"))
    for key in keys:
        entry = baseline.get(key)
        if not isinstance(entry, dict):
            continue
        spec = next((s for s in watches if _source_key(s) == key), None)
        if spec is None:
            continue
        if entry.get("source") != key:
            issues.append(_issue("NF-WCH-001", f"$.baseline.{key}.source", "baseline entry 的 source 必须等于其 key"))
        if entry.get("kind") != spec.get("kind") or entry.get("path") != spec.get("path") or entry.get("ref") != spec.get("ref"):
            issues.append(_issue("NF-WCH-001", f"$.baseline.{key}", "baseline entry 的 kind/path/ref 必须与对应 watches[] 一致"))
        st = entry.get("state")
        dg = entry.get("digest")
        if st == "present" and not (isinstance(dg, str) and HEX64_RE.fullmatch(dg)):
            issues.append(_issue("NF-WCH-001", f"$.baseline.{key}.digest", "state=present 时 digest 必须为 64 位小写 sha256"))
        if st == "missing" and dg is not None:
            issues.append(_issue("NF-WCH-001", f"$.baseline.{key}.digest", "state=missing 时 digest 必须为 null"))
        if entry.get("kind") == "dataset":
            if entry.get("dataset_id") is not None and not (isinstance(entry.get("dataset_id"), str) and DS_ID_RE.fullmatch(entry["dataset_id"])):
                issues.append(_issue("NF-WCH-001", f"$.baseline.{key}.dataset_id", "dataset_id 必须是 ds_<16hex> 或 null"))
        elif entry.get("dataset_id") is not None:
            issues.append(_issue("NF-WCH-001", f"$.baseline.{key}.dataset_id", "非 dataset kind 的 dataset_id 必须为 null"))
    paused = doc.get("paused")
    p_at, p_by, p_reason = doc.get("paused_at"), doc.get("paused_by"), doc.get("pause_reason")
    activity = doc.get("activity") or []
    state_activity = [a for a in activity if isinstance(a, dict) and a.get("action") in ("paused", "resumed")]
    for i, a in enumerate(state_activity):
        expected = "paused" if i % 2 == 0 else "resumed"
        if a.get("action") != expected:
            issues.append(_issue("NF-WCH-001", f"$.activity[{i}].action", f"paused/resumed 活动必须交替（第 {i} 条应为 {expected}；edited 为审计项不计入交替）"))
    if paused is True:
        if not (_nonempty_str(p_at) and _nonempty_str(p_by) and _nonempty_str(p_reason)):
            issues.append(_issue("NF-WCH-001", "$.paused", "paused=true 要求 paused_at/paused_by/pause_reason 均为非空字符串"))
        if not state_activity or state_activity[-1].get("action") != "paused":
            issues.append(_issue("NF-WCH-001", "$.activity", "paused=true 要求最近一条 paused/resumed 活动为 paused"))
    elif paused is False:
        if p_at is not None or p_by is not None or p_reason is not None:
            issues.append(_issue("NF-WCH-001", "$.paused", "paused=false 要求 paused_at/paused_by/pause_reason 全为 null"))
        if state_activity and state_activity[-1].get("action") != "resumed":
            issues.append(_issue("NF-WCH-001", "$.activity", "paused=false 且存在 paused/resumed 活动时最后一条必须为 resumed"))
    last = doc.get("last_scanned_at")
    sc = doc.get("scan_count")
    le = doc.get("last_event_ids") or []
    if last is None and (sc != 0 or le):
        issues.append(_issue("NF-WCH-001", "$.scan_count", "last_scanned_at=null 时 scan_count 必须为 0 且 last_event_ids 为空"))
    if last is not None and (not isinstance(sc, int) or sc < 1):
        issues.append(_issue("NF-WCH-001", "$.scan_count", "已 scan 过（last_scanned_at 非 null）时 scan_count 必须 >= 1"))
    expected = watch_digest(doc)
    if doc.get("watch_digest") != expected:
        issues.append(_issue("NF-WCH-003", "$.watch_digest",
                             f"watch_digest 不符：声明={doc.get('watch_digest')} 复算={expected}（规则被改/损坏）",
                             "从可信备份恢复；不要手改 watch 文件"))
    return issues


# --------------------------------------------------------------------------- validation: event

def validate_event_schema(doc: Any) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("NF-WCH-001", "$", "event 顶层必须是 JSON object")]
    return _schema_issues(event_schema_path(), doc, "NF-WCH-001")


def validate_event(doc: Any) -> list[dict]:
    issues = validate_event_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        return [_issue("NF-WCH-001", "$", f"event 不可 canonical: {exc}")]
    for key, st_key in (("old", "old_state"), ("new", "new_state")):
        st = doc.get(st_key)
        dg = doc.get(f"{key}_digest")
        if st == "present" and not (isinstance(dg, str) and HEX64_RE.fullmatch(dg)):
            issues.append(_issue("NF-WCH-001", f"$.{key}_digest", f"{st_key}=present 要求 {key}_digest 为 64hex"))
        if st == "missing" and dg is not None:
            issues.append(_issue("NF-WCH-001", f"$.{key}_digest", f"{st_key}=missing 要求 {key}_digest=null"))
    if doc.get("old_digest") == doc.get("new_digest") and doc.get("old_state") == doc.get("new_state"):
        issues.append(_issue("NF-WCH-001", "$.new_digest", "事件必须是真实变化：old/new digest 与 state 不能完全相同"))
    src = doc.get("source")
    if not isinstance(src, str) or not src.startswith(f"{doc.get('source_kind')}:"):
        issues.append(_issue("NF-WCH-001", "$.source", "source 必须以 <source_kind>: 开头"))
    seen: set[str] = set()
    for i, t in enumerate(doc.get("triggered") or []):
        if not isinstance(t, dict):
            continue
        oid = t.get("order_id")
        if oid in seen:
            issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].order_id", f"triggered 中订单重复: {oid}"))
        seen.add(oid)
        if t.get("action") == "new_draft":
            noid = t.get("new_order_id")
            if not (isinstance(noid, str) and ORDER_ID_RE.fullmatch(noid)) or noid == oid:
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].new_order_id", "action=new_draft 必须给不同于 order_id 的新 po_ id"))
            if t.get("pending") is not False:
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].pending", "action=new_draft 要求 pending=false"))
            if t.get("protected_reason") is not None:
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].protected_reason", "action=new_draft 要求 protected_reason=null"))
            if t.get("state") != "draft":
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].state", "只有 state=draft 的原单才允许 action=new_draft（已交付/冻结单绝不新派生子单冒充重跑）"))
        elif t.get("action") == "pending_rerun":
            if t.get("new_order_id") is not None:
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].new_order_id", "action=pending_rerun 要求 new_order_id=null"))
            if t.get("pending") is not True:
                issues.append(_issue("NF-WCH-001", f"$.triggered[{i}].pending", "action=pending_rerun 要求 pending=true"))
    expected = event_digest(doc)
    if doc.get("event_digest") != expected:
        issues.append(_issue("NF-WCH-003", "$.event_digest",
                             f"event_digest 不符：声明={doc.get('event_digest')} 复算={expected}（事件被改/损坏）",
                             "从可信备份恢复；不要手改 watch-events 文件"))
    return issues


# --------------------------------------------------------------------------- validation: pending

def validate_pending(doc: Any) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("NF-WCH-010", "$", "pending 顶层必须是 JSON object")]
    issues = _schema_issues(pending_schema_path(), doc, "NF-WCH-010")
    if issues:
        return issues
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        return [_issue("NF-WCH-010", "$", f"pending 不可 canonical: {exc}")]
    seen: set[tuple[str, str]] = set()
    for i, e in enumerate(doc.get("entries") or []):
        pair = (e.get("watch_id"), e.get("event_id"))
        if pair in seen:
            issues.append(_issue("NF-WCH-010", f"$.entries[{i}]", "同一 watch/event 的 pending 标记重复"))
        seen.add(pair)
    expected = pending_digest(doc)
    if doc.get("pending_digest") != expected:
        issues.append(_issue("NF-WCH-010", "$.pending_digest",
                             f"pending_digest 不符：声明={doc.get('pending_digest')} 复算={expected}（pending 标记被改/损坏）",
                             "从可信备份恢复；不要手改 watch-pending 文件"))
    return issues


# --------------------------------------------------------------------------- source specs & snapshots

def normalize_watch_item(root: Path, item: Any) -> dict:
    """把一个 --watch 字符串或 object 归一化为 {kind,path,ref}；非法 → NF-WCH-007/009。"""
    root = Path(root)
    if isinstance(item, str):
        kind, sep, value = item.partition(":")
        if not sep or not kind or not value:
            raise AppError("NF-WCH-007", message=f"--watch 规格必须形如 kind:value: {item!r}",
                           fix="例如 input_file:inputs/brief.md、template:pt_x、dataset:slot:sales、order_param:po_x", path="$.watches")
        raw: dict[str, Any] = {"kind": kind, "path": value} if kind == "input_file" else {"kind": kind, "ref": value}
    elif isinstance(item, dict):
        raw = item
    else:
        raise AppError("NF-WCH-007", message=f"watch 规格必须是字符串或 object: {item!r}", fix="见 nf watch --help", path="$.watches")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise AppError("NF-WCH-009", message=f"未知 watch kind: {kind!r}",
                       fix="kind 用 input_file|template|dataset|order_param", path="$.watches")
    if kind == "input_file":
        path = raw.get("path")
        if not _nonempty_str(path):
            raise AppError("NF-WCH-009", message="kind=input_file 必须给非空 path", fix="给数据根内相对路径，如 inputs/brief.md", path="$.watches.path")
        if raw.get("ref") is not None:
            raise AppError("NF-WCH-009", message="kind=input_file 不接受 ref", fix="只给 path；ref 置 null/省略", path="$.watches.ref")
        norm = str(path).strip().replace("\\", "/")
        if not _valid_rel_path(norm):
            raise AppError("NF-WCH-009", message=f"input_file path 必须是数据根内相对 POSIX 路径（禁绝对路径/..）: {path!r}",
                           fix="给如 inputs/brief.md 的数据根内相对路径，不要用绝对路径或 ..", path="$.watches.path")
        target = (root / norm).resolve()
        try:
            rel = target.relative_to(root.resolve())
        except ValueError as exc:
            raise AppError("NF-WCH-009", message=f"input_file path 逃出数据根: {path!r}", fix="只用数据根内文件", path="$.watches.path") from exc
        if rel.as_posix() != norm:
            # 路径里含可解析的冗余/符号链接；用规范化后的数据根内相对路径作为 source
            norm = rel.as_posix()
            if norm in ("", "."):
                raise AppError("NF-WCH-009", message="input_file path 不能指向数据根本身", fix="给具体文件相对路径", path="$.watches.path")
        return {"kind": "input_file", "path": norm, "ref": None}
    ref = raw.get("ref")
    if not _nonempty_str(ref):
        raise AppError("NF-WCH-009", message=f"kind={kind} 必须给非空 ref", fix="见 nf watch --help", path="$.watches.ref")
    if raw.get("path") is not None:
        raise AppError("NF-WCH-009", message=f"kind={kind} 不接受 path", fix="只给 ref；path 置 null/省略", path="$.watches.path")
    ref = str(ref).strip()
    if kind == "template":
        if not TEMPLATE_ID_RE.fullmatch(ref):
            raise AppError("NF-WCH-009", message=f"template ref 非法（需 pt_...）: {ref!r}", fix="用 nf production-template list 的 id", path="$.watches.ref")
    elif kind == "dataset":
        if DS_ID_RE.fullmatch(ref):
            pass
        elif ref.startswith("slot:"):
            if not SLOT_RE.fullmatch(ref[5:]):
                raise AppError("NF-WCH-009", message=f"dataset 槽位名非法: {ref[5:]!r}", fix="dataset ref 用 ds_<16hex> 或 slot:<小写槽位名>", path="$.watches.ref")
        elif SLOT_RE.fullmatch(ref):
            ref = f"slot:{ref}"
        else:
            raise AppError("NF-WCH-009", message=f"dataset ref 非法: {ref!r}", fix="dataset ref 用 ds_<16hex> 或 slot:<槽位名>", path="$.watches.ref")
    elif kind == "order_param":
        if not ORDER_ID_RE.fullmatch(ref):
            raise AppError("NF-WCH-009", message=f"order_param ref 必须是 po_...: {ref!r}", fix="用 nf order list 的订单 id", path="$.watches.ref")
    return {"kind": kind, "path": None, "ref": ref}


def normalize_watch_items(root: Path, items: Any) -> list[dict]:
    if not isinstance(items, (list, tuple)) or not items:
        raise AppError("NF-WCH-007", message="至少需要一个 --watch 规格", fix="用 --watch input_file:<path> 等；可重复", path="$.watches")
    specs: list[dict] = []
    seen: set[str] = set()
    for item in items:
        spec = normalize_watch_item(root, item)
        key = _source_key(spec)
        if key in seen:
            raise AppError("NF-WCH-007", message=f"重复 watch source: {key}", fix="移除重复的 --watch 规格", path="$.watches")
        seen.add(key)
        specs.append(spec)
    if len(specs) > 64:
        raise AppError("NF-WCH-007", message="watch 规格最多 64 个", fix="拆成多条 watch 规则", path="$.watches")
    return specs


def _snapshot_template(root: Path, ref: str) -> dict:
    try:
        res = pt.show_template(root, ref)
    except AppError as exc:
        if exc.code == "NF-PTM-004":
            return {"digest": None, "state": "missing", "dataset_id": None}
        raise AppError("NF-WCH-005", message=f"受 watch 模板 {ref} 无法读取/校验失败: {exc.message}",
                       fix="用 nf production-template show 检查模板/锁文件；修复或恢复后再 scan", path=exc.path) from exc
    dg = res.get("template_digest")
    if not isinstance(dg, str) or not HEX64_RE.fullmatch(dg):
        raise AppError("NF-WCH-005", message=f"模板 {ref} 的 template_digest 不是 64hex", fix="修复模板后重试", path="$.template_digest")
    return {"digest": dg, "state": "present", "dataset_id": None}


def _snapshot_dataset(root: Path, ref: str) -> dict:
    if ref.startswith("slot:"):
        slot = ref[5:]
        p = root / "dataset-slots" / f"{slot}.json"
        if not p.is_file():
            return {"digest": None, "state": "missing", "dataset_id": None}
        try:
            doc = _json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AppError("NF-WCH-005", message=f"dataset-slot 文件不可读/坏 JSON: {p}: {exc}",
                           fix="修复或恢复 dataset-slots 文件后再 scan", path=str(p)) from exc
        if not isinstance(doc, dict):
            raise AppError("NF-WCH-005", message=f"dataset-slot 文件顶层非 object: {p}", fix="修复 dataset-slots 文件", path=str(p))
        dsid = doc.get("dataset_id")
        dg = doc.get("dataset_digest")
        if (dsid is None and (dg is None or dg == "")) or (dsid is not None and (not isinstance(dsid, str) or not DS_ID_RE.fullmatch(dsid))):
            if dsid is None:
                return {"digest": None, "state": "missing", "dataset_id": None}
            raise AppError("NF-WCH-005", message=f"dataset-slot {slot} 的 dataset_id 非法: {dsid!r}", fix="修复 dataset-slot", path=str(p))
        if not isinstance(dg, str) or not HEX64_RE.fullmatch(dg):
            raise AppError("NF-WCH-005", message=f"dataset-slot {slot} 的 dataset_digest 缺失/非法", fix="修复 dataset-slot 或重新 dataset swap/import", path=str(p))
        return {"digest": dg, "state": "present", "dataset_id": dsid}
    p = root / "datasets" / f"{ref}.json"
    if not p.is_file():
        return {"digest": None, "state": "missing", "dataset_id": None}
    try:
        doc = _json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AppError("NF-WCH-005", message=f"dataset 文件不可读/坏 JSON: {p}: {exc}",
                       fix="修复或恢复 datasets 文件后再 scan", path=str(p)) from exc
    if not isinstance(doc, dict) or doc.get("id") != ref:
        raise AppError("NF-WCH-005", message=f"dataset 文件与 id 不符或顶层非 object: {p}", fix="修复/恢复 datasets 文件，不要改名冒充", path=str(p))
    dg = doc.get("dataset_digest")
    if not isinstance(dg, str) or not HEX64_RE.fullmatch(dg):
        raise AppError("NF-WCH-005", message=f"dataset {ref} 缺合法 dataset_digest", fix="修复/重新 import dataset", path=str(p))
    return {"digest": dg, "state": "present", "dataset_id": ref}


def _snapshot_order_param(root: Path, ref: str) -> dict:
    p = root / "orders" / f"{ref}.json"
    if not p.is_file():
        return {"digest": None, "state": "missing", "dataset_id": None}
    try:
        doc = _json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AppError("NF-WCH-005", message=f"order 文件不可读/坏 JSON: {p}: {exc}",
                       fix="用 nf order check/show 修复该订单后再 scan", path=str(p)) from exc
    if not isinstance(doc, dict) or doc.get("id") != ref:
        raise AppError("NF-WCH-005", message=f"order 文件与 id 不符: {p}", fix="修复/恢复 orders 文件，不要改名冒充", path=str(p))
    if "parameters" in doc and not isinstance(doc.get("parameters"), dict):
        raise AppError("NF-WCH-005", message=f"order {ref} 的 parameters 不是 object", fix="用 nf order edit 修复 parameters", path="$.parameters")
    params = doc.get("parameters") if isinstance(doc.get("parameters"), dict) else {}
    return {"digest": _digest_any(params), "state": "present", "dataset_id": None}


def snapshot_source(root: Path, spec: dict) -> dict:
    """真实读取一个受 watch source 的当前摘要，返回 nf-watch/1 baseline entry。"""
    root = Path(root)
    kind = spec["kind"]
    if kind == "input_file":
        p = root / spec["path"]
        if not p.is_file():
            cur = {"digest": None, "state": "missing", "dataset_id": None}
        else:
            try:
                dg = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError as exc:
                raise AppError("NF-WCH-005", message=f"受 watch 文件不可读: {p}: {exc}", fix="修复读取权限/文件后再 scan", path=str(p)) from exc
            cur = {"digest": dg, "state": "present", "dataset_id": None}
    elif kind == "template":
        cur = _snapshot_template(root, spec["ref"])
    elif kind == "dataset":
        cur = _snapshot_dataset(root, spec["ref"])
    elif kind == "order_param":
        cur = _snapshot_order_param(root, spec["ref"])
    else:  # pragma: no cover
        raise AppError("NF-WCH-009", message=f"未知 watch kind: {kind!r}", fix="见 nf watch --help", path="$.watches")
    return {"source": _source_key(spec), "kind": kind, "path": spec.get("path"), "ref": spec.get("ref"),
            "digest": cur["digest"], "state": cur["state"], "dataset_id": cur["dataset_id"]}


# --------------------------------------------------------------------------- ids / read helpers

def _new_watch_id(root: Path) -> str:
    for _ in range(16):
        cand = "wt_" + secrets.token_hex(8)
        if not watch_path(root, cand).exists():
            return cand
    raise AppError("NF-WCH-004", message="生成唯一 watch id 失败", fix="手工传 --id wt_...", path="$.id")


def _new_event_id(root: Path, reserved: set[str]) -> str:
    for _ in range(32):
        cand = "we_" + secrets.token_hex(8)
        if cand not in reserved and not event_path(root, cand).exists():
            return cand
    raise AppError("NF-WCH-004", message="生成唯一 event id 失败", fix="重试 scan", path="$.event_id")


def _new_order_id(root: Path, reserved: set[str]) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(32):
        cand = f"po_{stamp}-{secrets.token_hex(3)}"
        if cand not in reserved and not (Path(root) / "orders" / f"{cand}.json").exists():
            return cand
    raise AppError("NF-WCH-004", message="生成唯一子单 id 失败", fix="稍后重试 scan", path="$.triggered")


def _read_json_file(path: Path) -> tuple[Any, str | None]:
    try:
        return _json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def _read_watch_file(path: Path) -> dict:
    doc, err = _read_json_file(path)
    if err is not None:
        raise AppError("NF-WCH-003", message=f"watch 文件不可读/坏 JSON: {path}: {err}",
                       fix="从可信备份恢复；坏的 .json 不要改名冒充好规则", path=str(path))
    issues = validate_watch(doc)
    if issues:
        _raise_issues(issues)
    if doc.get("id") != path.stem:
        raise AppError("NF-WCH-003", message=f"watch 文件名与 id 不符: 文件={path.stem} 内容={doc.get('id')}",
                       fix="从可信备份恢复；不要改名冒充", path=str(path))
    return doc


def _load_watch(root: Path, watch_id: str) -> tuple[dict, Path]:
    _check_watch_id(watch_id)
    p = watch_path(root, watch_id)
    if not p.is_file():
        raise AppError("NF-WCH-002", message=f"watch 规则不存在: {watch_id}",
                       fix="用 nf watch list 查看已有 watch id；或 nf watch add 新建", path=str(p))
    return _read_watch_file(p), p


# --------------------------------------------------------------------------- add / list / show

def add_watch(root: Path, name: str, action: str, watches: Any, *, watch_id: str | None = None,
              by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-WCH-006", message="watch add 会写规则文件，必须显式 --confirm",
                       fix="加 --confirm；失败不产生任何 watch 文件", path="$.confirm")
    if not _nonempty_str(name):
        raise AppError("NF-WCH-007", message="watch --name 必须是非空字符串", fix="给一个可读名称，如 --name brief-watch", path="$.name")
    if action not in ACTIONS:
        raise AppError("NF-WCH-007", message=f"未知 action: {action!r}", fix="action 用 mark_pending 或 auto_rerun", path="$.action")
    if not _nonempty_str(by):
        raise AppError("NF-WCH-007", message="--by 必须是非空字符串", fix="给具名创建者，缺省 user", path="$.by")
    if at is not None and not _nonempty_str(at):
        raise AppError("NF-WCH-007", message="--at 不能为空字符串", fix="省略 --at 用当前时间，或给 ISO8601", path="$.at")
    if watch_id is not None:
        _check_watch_id(watch_id)
    specs = normalize_watch_items(root, watches)
    baseline: dict[str, dict] = {}
    for spec in specs:
        entry = snapshot_source(root, spec)
        if entry["state"] != "present":
            raise AppError("NF-WCH-005", message=f"受 watch 的 source 不存在或不可用: {entry['source']}",
                           fix="先创建/修复该输入文件、模板、数据集或订单，再 watch add（失败零写）", path=f"$.watches[{entry['source']}]")
        baseline[entry["source"]] = entry
    ts = at or now_iso()
    wid = watch_id or _new_watch_id(root)
    path = watch_path(root, wid)
    if path.exists():
        raise AppError("NF-WCH-004", message=f"watch id 已存在: {wid}", fix="换 --id；已有规则用 watch show/edit? 当前不提供修改，请新建", path=str(path))
    doc: dict[str, Any] = {
        "schema": SCHEMA, "id": wid, "name": str(name).strip(), "action": action, "watches": specs,
        "baseline": baseline, "paused": False, "paused_at": None, "paused_by": None, "pause_reason": None,
        "activity": [], "created_at": ts, "updated_at": ts, "created_by": by.strip(),
        "last_scanned_at": None, "scan_count": 0, "last_event_ids": [],
    }
    doc["watch_digest"] = watch_digest(doc)
    issues = validate_watch(doc)
    if issues:
        _raise_issues(issues)
    ensure_dir(watches_root(root))
    with _write_lock(watches_root(root) / ".write.lock"):
        if path.exists():
            raise AppError("NF-WCH-004", message=f"watch id 已存在: {wid}", fix="换 --id", path=str(path))
        write_json_atomic(path, doc, canonical=True)
    return {"schema": CREATE_SCHEMA, "action": "created", "watch": doc, "watch_id": wid,
            "watch_digest": doc["watch_digest"], "recomputed_digest": watch_digest(doc),
            "sources": [_source_key(s) for s in specs], "path": str(path)}


def _watch_summary(doc: dict, path: Path, events: list[dict] | None = None) -> dict:
    return {"id": doc["id"], "name": doc["name"], "action": doc["action"], "paused": doc["paused"],
            "watch_count": len(doc["watches"]), "sources": sorted(doc["baseline"].keys()),
            "created_at": doc["created_at"], "updated_at": doc["updated_at"], "created_by": doc["created_by"],
            "last_scanned_at": doc["last_scanned_at"], "scan_count": doc["scan_count"],
            "watch_digest": doc["watch_digest"], "path": str(path)}


def list_watches(root: Path) -> dict:
    root = Path(root)
    d = watches_root(root)
    files: list[Path] = []
    if d.is_dir():
        files = sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json")
    rows: list[dict] = []
    invalid: list[dict] = []
    for p in files:
        try:
            doc = _read_watch_file(p)
        except AppError as exc:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
        else:
            rows.append(_watch_summary(doc, p))
    rows.sort(key=lambda r: r["id"])
    digest_input = {"watches": rows, "invalid": [{"file": i["file"], "error": i["error"]} for i in invalid]}
    return {"schema": LIST_SCHEMA, "root": str(root), "total": len(rows), "valid_count": len(rows),
            "invalid_count": len(invalid), "watches": rows, "invalid": invalid, "list_digest": digest(digest_input)}


def _scan_events(root: Path) -> tuple[list[dict], list[dict]]:
    root = Path(root)
    d = events_root(root)
    if not d.is_dir():
        return [], []
    events: list[dict] = []
    invalid: list[dict] = []
    for p in sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json"):
        if not EVENT_ID_RE.fullmatch(p.stem):
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-003", "message": f"事件文件名不是合法 we_ id: {p.name}", "fix": "从可信备份恢复；不要改名冒充", "path": str(p)}})
            continue
        doc, err = _read_json_file(p)
        if err is not None:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-003", "message": f"事件文件不可读/坏 JSON: {err}", "fix": "从可信备份恢复；坏的 .json 不要改名冒充", "path": str(p)}})
            continue
        if isinstance(doc, dict) and doc.get("id") != p.stem:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-003", "message": f"事件文件名与 id 不符: 文件={p.stem} 内容={doc.get('id')}", "fix": "从可信备份恢复；不要改名冒充", "path": str(p)}})
            continue
        issues = validate_event(doc)
        if issues:
            first = next((i for i in issues if i.get("code") == "NF-WCH-003"), None) or issues[0]
            invalid.append({"file": p.name, "path": str(p), "error": {"code": first["code"], "message": first["message"], "fix": first["fix"], "path": first.get("path")}, "issues": issues})
            continue
        events.append(doc)
    return events, invalid


def _scan_pending(root: Path) -> tuple[list[dict], list[dict]]:
    root = Path(root)
    d = pending_root(root)
    if not d.is_dir():
        return [], []
    docs: list[dict] = []
    invalid: list[dict] = []
    for p in sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json"):
        if not ORDER_ID_RE.fullmatch(p.stem):
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-010", "message": f"pending 文件名不是合法 po_ id: {p.name}", "fix": "从可信备份恢复；不要改名冒充", "path": str(p)}})
            continue
        doc, err = _read_json_file(p)
        if err is not None:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-010", "message": f"pending 文件不可读/坏 JSON: {err}", "fix": "从可信备份恢复", "path": str(p)}})
            continue
        if isinstance(doc, dict) and doc.get("order_id") != p.stem:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-010", "message": f"pending 文件名与 order_id 不符: 文件={p.stem} 内容={doc.get('order_id')}", "fix": "从可信备份恢复；不要改名冒充", "path": str(p)}})
            continue
        issues = validate_pending(doc)
        if issues:
            first = issues[0]
            invalid.append({"file": p.name, "path": str(p), "error": {"code": first["code"], "message": first["message"], "fix": first["fix"], "path": first.get("path")}, "issues": issues})
            continue
        docs.append(doc)
    return docs, invalid


def list_pending(root: Path, *, order_id: str | None = None) -> dict:
    root = Path(root)
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-WCH-007", message=f"--order 必须是 po_...: {order_id!r}", fix="给合法订单 id", path="$.order")
    docs, invalid = _scan_pending(root)
    pending: list[dict] = []
    for doc in docs:
        if order_id is not None and doc["order_id"] != order_id:
            continue
        row = dict(doc)
        row["path"] = str(pending_path(root, doc["order_id"]))
        pending.append(row)
    pending.sort(key=lambda r: r["order_id"])
    digest_input = {"pending": pending, "invalid": [{"file": i["file"], "error": i["error"]} for i in invalid]}
    return {"schema": PENDING_LIST_SCHEMA, "root": str(root), "filter": {"order_id": order_id},
            "total": len(pending), "pending": pending, "invalid_count": len(invalid), "invalid": invalid,
            "list_digest": digest(digest_input)}


def show_watch(root: Path, watch_id: str) -> dict:
    root = Path(root)
    doc, path = _load_watch(root, watch_id)
    all_events, invalid_events = _scan_events(root)
    events = [e for e in all_events if e.get("watch_id") == watch_id]
    events.sort(key=lambda e: (e["at"], e["source"], e["id"]))
    my_invalid = []
    for i in invalid_events:
        raw_path = Path(i["path"]) if i.get("path") else None
        raw = None
        if raw_path is not None and raw_path.is_file():
            raw, _ = _read_json_file(raw_path)
        if isinstance(raw, dict) and raw.get("watch_id") == watch_id:
            my_invalid.append(i)
    pending_docs, _pinvalid = _scan_pending(root)
    pending_entries: list[dict] = []
    for pdoc in pending_docs:
        for e in pdoc["entries"]:
            if e.get("watch_id") == watch_id:
                row = dict(e)
                row["order_id"] = pdoc["order_id"]
                pending_entries.append(row)
    pending_entries.sort(key=lambda e: (e.get("at", ""), e["order_id"], e["event_id"]))
    summaries = [{"id": e["id"], "source": e["source"], "source_kind": e["source_kind"],
                  "old_digest": e["old_digest"], "new_digest": e["new_digest"], "at": e["at"],
                  "triggered_count": len(e["triggered"]), "event_digest": e["event_digest"]} for e in events]
    sources = []
    for spec in doc["watches"]:
        key = _source_key(spec)
        entry = doc["baseline"][key]
        sources.append({"source": key, "kind": spec["kind"], "path": spec.get("path"), "ref": spec.get("ref"),
                        "baseline_state": entry["state"], "baseline_digest": entry["digest"], "dataset_id": entry.get("dataset_id")})
    return {"schema": SHOW_SCHEMA, "watch": doc, "watch_id": watch_id, "watch_digest": doc["watch_digest"],
            "recomputed_digest": watch_digest(doc), "verified": True, "paused": doc["paused"], "sources": sources,
            "events": summaries, "event_count": len(summaries), "invalid_events": my_invalid,
            "pending": pending_entries, "pending_count": len(pending_entries), "path": str(path)}


# --------------------------------------------------------------------------- pause / resume

def _control_watch(root: Path, watch_id: str, action: str, *, reason: str, by: str,
                   at: str | None, confirm: bool) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-WCH-006", message=f"watch {action} 会改写规则文件，必须显式 --confirm",
                       fix=f"加 --confirm --reason <非空> --by <具名>；失败零写", path="$.confirm")
    if not _nonempty_str(reason):
        raise AppError("NF-WCH-006", message=f"watch {action} 必须给非空 --reason", fix=f"加 --reason <原因>；失败零写", path="$.reason")
    if not _nonempty_str(by):
        raise AppError("NF-WCH-006", message=f"watch {action} 必须给具名 --by", fix=f"加 --by <具名，如 human:alice>；失败零写", path="$.by")
    if at is not None and not _nonempty_str(at):
        raise AppError("NF-WCH-007", message="--at 不能为空字符串", fix="省略 --at 用当前时间", path="$.at")
    doc, path = _load_watch(root, watch_id)
    target_paused = action == "pause"
    if doc["paused"] is target_paused:
        return {"schema": CONTROL_SCHEMA, "action": "already", "watch_id": watch_id, "paused": doc["paused"],
                "idempotent": True, "watch": doc, "watch_digest": doc["watch_digest"],
                "recomputed_digest": watch_digest(doc), "path": str(path), "written": False}
    ts = at or now_iso()
    new_doc = copy.deepcopy(doc)
    if target_paused:
        new_doc["paused"] = True
        new_doc["paused_at"] = ts
        new_doc["paused_by"] = by.strip()
        new_doc["pause_reason"] = reason.strip()
        new_doc["activity"].append({"action": "paused", "at": ts, "by": by.strip(), "reason": reason.strip()})
    else:
        new_doc["paused"] = False
        new_doc["paused_at"] = None
        new_doc["paused_by"] = None
        new_doc["pause_reason"] = None
        new_doc["activity"].append({"action": "resumed", "at": ts, "by": by.strip(), "reason": reason.strip()})
    new_doc["updated_at"] = ts
    new_doc["watch_digest"] = watch_digest(new_doc)
    issues = validate_watch(new_doc)
    if issues:
        _raise_issues(issues)
    with _write_lock(watches_root(root) / ".write.lock"):
        write_json_atomic(path, new_doc, canonical=True)
    return {"schema": CONTROL_SCHEMA, "action": "paused" if target_paused else "resumed", "watch_id": watch_id,
            "paused": target_paused, "idempotent": False, "watch": new_doc, "watch_digest": new_doc["watch_digest"],
            "recomputed_digest": watch_digest(new_doc), "path": str(path), "written": True}


def pause_watch(root: Path, watch_id: str, *, reason: str = "", by: str = "", at: str | None = None,
                confirm: bool = False) -> dict:
    return _control_watch(root, watch_id, "pause", reason=reason, by=by, at=at, confirm=confirm)


def resume_watch(root: Path, watch_id: str, *, reason: str = "", by: str = "", at: str | None = None,
                 confirm: bool = False) -> dict:
    return _control_watch(root, watch_id, "resume", reason=reason, by=by, at=at, confirm=confirm)


# --------------------------------------------------------------------------- order refs

def _scan_orders(root: Path) -> tuple[list[dict], list[dict]]:
    root = Path(root)
    d = root / "orders"
    if not d.is_dir():
        return [], []
    orders: list[dict] = []
    invalid: list[dict] = []
    for p in sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json"):
        if not ORDER_ID_RE.fullmatch(p.stem):
            continue
        doc, err = _read_json_file(p)
        if err is not None:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-001", "message": f"order 文件不可读/坏 JSON: {err}", "path": str(p)}})
            continue
        if not isinstance(doc, dict) or doc.get("schema") != "nf-production-order/1" or doc.get("id") != p.stem or doc.get("state") not in ORDER_STATES:
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-001", "message": "order 文件不满足 nf-production-order/1 的最小可读条件（id/schema/state）", "path": str(p)}})
            continue
        if not isinstance(doc.get("inputs", []), list):
            invalid.append({"file": p.name, "path": str(p), "error": {"code": "NF-WCH-001", "message": "order.inputs 不是数组", "path": str(p)}})
            continue
        orders.append(doc)
    return orders, invalid


def _uri_matches_path(root: Path, uri: str, rel: str) -> bool:
    raw = uri.strip()
    for prefix in ("file://", "file:"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
            break
    target = (Path(root) / rel).resolve()
    candidates = [raw]
    while raw.startswith("./"):
        raw = raw[2:]
        candidates.append(raw)
    for cand in candidates:
        if not cand:
            continue
        try:
            p = Path(cand)
            if not p.is_absolute():
                p = Path(root) / p
            if p.resolve() == target:
                return True
        except (OSError, ValueError):
            continue
    norm = raw.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm == rel or os.path.normcase(norm) == os.path.normcase(rel)


def _dataset_id_from_uri(uri: Any) -> str | None:
    if not isinstance(uri, str):
        return None
    u = uri.strip()
    if u.startswith("nf://dataset/"):
        u = u[len("nf://dataset/"):]
    elif u.startswith("dataset:"):
        u = u[len("dataset:"):]
    u = u.split("?", 1)[0].split("#", 1)[0].strip("/")
    return u if DS_ID_RE.fullmatch(u) else None


def _related_orders(root: Path, spec: dict, old_entry: dict, orders: list[dict]) -> list[dict]:
    root = Path(root)
    out: list[dict] = []
    kind = spec["kind"]
    if kind == "input_file":
        rel = spec["path"]
        for doc in orders:
            for i, inp in enumerate(doc.get("inputs") or []):
                if not isinstance(inp, dict) or inp.get("kind") != "file":
                    continue
                uri = inp.get("uri")
                if isinstance(uri, str) and _uri_matches_path(root, uri, rel):
                    slot = inp.get("slot", "?")
                    out.append({"order": doc, "reason": f"input_ref:{slot}@{rel}", "evidence": f"inputs[{i}].uri={uri!r} (slot={slot})"})
                    break
    elif kind == "template":
        ref = spec["ref"]
        prefix = f"production-template:{ref}@"
        for doc in orders:
            found = None
            for ti, tag in enumerate(doc.get("tags") or []):
                if isinstance(tag, str) and tag.startswith(prefix):
                    found = f"tags[{ti}]={tag}"
                    break
            if found is None:
                for hi, h in enumerate(doc.get("history") or []):
                    detail = h.get("detail") if isinstance(h, dict) else None
                    if isinstance(detail, str) and f"production-template {ref}@" in detail:
                        found = f"history[{hi}].detail references production-template {ref}"
                        break
            if found is not None:
                out.append({"order": doc, "reason": f"template_ref:{ref}", "evidence": found})
    elif kind == "dataset":
        old_id = old_entry.get("dataset_id")
        if not old_id and DS_ID_RE.fullmatch(spec["ref"]):
            old_id = spec["ref"]
        if old_id:
            for doc in orders:
                for i, inp in enumerate(doc.get("inputs") or []):
                    if not isinstance(inp, dict) or inp.get("kind") != "dataset":
                        continue
                    uri = inp.get("uri")
                    if _dataset_id_from_uri(uri) == old_id:
                        slot = inp.get("slot", "?")
                        out.append({"order": doc, "reason": f"dataset_ref:{old_id}", "evidence": f"inputs[{i}].uri={uri!r} (slot={slot}, dataset_id={old_id})"})
                        break
    elif kind == "order_param":
        ref = spec["ref"]
        for doc in orders:
            if doc.get("id") == ref:
                out.append({"order": doc, "reason": "order_param", "evidence": "order.parameters (kind=order_param watch)"})
                break
    return out


# --------------------------------------------------------------------------- auto rerun child

def _build_child(parent: dict, *, oid: str, watch_id: str, event_id: str, source: str,
                 old_digest: str | None, new_digest: str | None, ts: str, actor: str) -> dict:
    child: dict[str, Any] = {"schema": "nf-production-order/1", "id": oid, "revision": 1, "state": "draft",
                             "runs": [], "release_digest": None, "created_at": ts, "updated_at": ts}
    for f in REUSABLE_FIELDS:
        if f in parent:
            child[f] = copy.deepcopy(parent[f])
    if "title" not in child or "inputs" not in child or "recipe" not in child or "targets" not in child:
        child.setdefault("title", "")
        child.setdefault("inputs", [])
        child.setdefault("recipe", None)
        child.setdefault("targets", [])
    tags = list(child.get("tags") or [])
    tags.append(f"watch-rerun:{watch_id}@{event_id}:from={parent.get('id')}")
    child["tags"] = tags
    child["history"] = [{"at": ts, "actor": actor, "action": "created", "revision": 1,
                        "detail": (f"from watch auto_rerun watch={watch_id} event={event_id} parent_order_id={parent.get('id')} "
                                   f"parent_digest={_digest_any(parent)} source={source} old_digest={old_digest} new_digest={new_digest}")}]
    return child


def _validate_child(child: dict) -> None:
    try:
        canonical_bytes(child)
    except CanonicalError as exc:
        raise AppError("NF-WCH-008", message=f"auto_rerun 派生的新 draft 不可 canonical: {exc}",
                       fix="修复父单中不可 canonical 的字段（如浮点参数）；scan 失败零写且不更新 baseline", path="$.parameters") from exc
    try:
        chk = core.call_ok("order-check", {"order": child})
    except AppError as exc:
        raise AppError("NF-WCH-008", message=f"auto_rerun 派生的新 draft 未通过 nf-production-order/1 校验: {exc.message}",
                       fix="先用 nf order check <po_id> 修复父单；scan 失败零写且不更新 baseline", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-WCH-008", message=f"auto_rerun 派生的新 draft 不合法: {issue.get('message', '未知 issue')}",
                       fix="先用 nf order check <po_id> 修复父单；scan 失败零写且不更新 baseline", path=issue.get("path"), result={"issues": chk.get("issues")})


def _protection_reason(order: dict) -> str | None:
    state = order.get("state")
    if state != "draft":
        return f"protected:state={state}"
    if order.get("release_digest") is not None:
        return "protected:release_digest_set"
    return None


# --------------------------------------------------------------------------- pending marker write

def _append_pending(root: Path, order_id: str, entries: list[dict], ts: str) -> None:
    root = Path(root)
    p = pending_path(root, order_id)
    if p.is_file():
        doc, err = _read_json_file(p)
        issues = ["pending 文件坏 JSON"] if err is not None else validate_pending(doc)
        if issues:
            if err is None:
                _raise_issues(issues)
            raise AppError("NF-WCH-010", message=f"已有 pending 标记不可读/坏 JSON: {p}: {err}",
                           fix="从可信备份恢复 watch-pending 文件；不要手改", path=str(p))
    else:
        doc = {"schema": PENDING_SCHEMA, "order_id": order_id, "entries": [], "updated_at": ts}
    existing = {(e.get("watch_id"), e.get("event_id")) for e in doc["entries"]}
    for e in entries:
        pair = (e["watch_id"], e["event_id"])
        if pair not in existing:
            doc["entries"].append(e)
            existing.add(pair)
    doc["updated_at"] = ts
    doc["pending_digest"] = pending_digest(doc)
    issues = validate_pending(doc)
    if issues:
        _raise_issues(issues)
    ensure_dir(pending_root(root))
    write_json_atomic(p, doc, canonical=True)


# --------------------------------------------------------------------------- scan

def scan_watch(root: Path, watch_id: str, *, confirm: bool = False, by: str = "user",
               at: str | None = None) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-WCH-006", message="watch scan 会写事件/pending/子单并更新 baseline，必须显式 --confirm",
                       fix="加 --confirm；失败不写任何文件、不更新 baseline", path="$.confirm")
    if not _nonempty_str(by):
        raise AppError("NF-WCH-007", message="--by 必须是非空字符串", fix="给具名操作者或省略用 user", path="$.by")
    if at is not None and not _nonempty_str(at):
        raise AppError("NF-WCH-007", message="--at 不能为空字符串", fix="省略 --at 用当前时间，或给 ISO8601", path="$.at")
    doc, path = _load_watch(root, watch_id)
    ts = at or now_iso()
    actor = by.strip()
    if doc["paused"]:
        return {"schema": SCAN_SCHEMA, "action": "skipped", "watch_id": watch_id, "watch_name": doc["name"],
                "watch_action": doc["action"], "paused": True, "skipped": True, "skip_reason": "watch_paused",
                "scanned_at": ts, "changed": [], "unchanged": [], "events": [], "pending_orders": [],
                "derived_orders": [], "invalid_orders": [], "baseline_updated": False,
                "scan_count": doc["scan_count"], "last_event_ids": list(doc["last_event_ids"]),
                "watch_digest": doc["watch_digest"], "path": str(path)}
    orders, invalid_orders = _scan_orders(root)
    reserved_events: set[str] = set()
    reserved_orders: set[str] = set()
    changed: list[dict] = []
    unchanged: list[dict] = []
    event_plans: list[dict] = []
    pending_by_order: dict[str, list[dict]] = {}
    pending_orders: list[str] = []
    child_writes: list[tuple[str, dict]] = []
    derived_orders: list[dict] = []
    new_baseline: dict[str, dict] = {}
    for spec in doc["watches"]:
        key = _source_key(spec)
        old = doc["baseline"][key]
        current = snapshot_source(root, spec)
        new_baseline[key] = current
        if old.get("digest") == current.get("digest") and old.get("state") == current.get("state"):
            unchanged.append({"source": key, "kind": spec["kind"], "digest": current["digest"], "state": current["state"]})
            continue
        event_id = _new_event_id(root, reserved_events)
        reserved_events.add(event_id)
        triggered: list[dict] = []
        related = _related_orders(root, spec, old, orders)
        for rel in related:
            order = rel["order"]
            oid = order["id"]
            state = order["state"]
            reason = rel["reason"]
            evidence = rel["evidence"]
            prot = _protection_reason(order)
            if doc["action"] == "auto_rerun" and prot is None:
                child_id = _new_order_id(root, reserved_orders)
                reserved_orders.add(child_id)
                child = _build_child(order, oid=child_id, watch_id=watch_id, event_id=event_id, source=key,
                                     old_digest=old.get("digest"), new_digest=current.get("digest"), ts=ts, actor=actor)
                _validate_child(child)
                child_writes.append((child_id, child))
                derived_orders.append({"order_id": oid, "new_order_id": child_id, "source": key, "reason": reason})
                triggered.append({"order_id": oid, "reason": reason, "action": "new_draft", "new_order_id": child_id,
                                  "state": state, "pending": False, "protected_reason": None, "evidence": evidence})
            else:
                protected = prot if doc["action"] == "auto_rerun" else None
                triggered.append({"order_id": oid, "reason": reason, "action": "pending_rerun", "new_order_id": None,
                                  "state": state, "pending": True, "protected_reason": protected, "evidence": evidence})
                if oid not in pending_by_order:
                    pending_by_order[oid] = []
                pending_by_order[oid].append({"watch_id": watch_id, "event_id": event_id, "source": key,
                                              "reason": reason, "action": "pending_rerun", "at": ts, "by": actor,
                                              "old_digest": old.get("digest"), "new_digest": current.get("digest"),
                                              "protected_reason": protected})
                if oid not in pending_orders:
                    pending_orders.append(oid)
        ev: dict[str, Any] = {"schema": EVENT_SCHEMA, "id": event_id, "type": "nf.watch.triggered/v1",
                              "watch_id": watch_id, "watch_name": doc["name"], "watch_action": doc["action"],
                              "source": key, "source_kind": spec["kind"], "old_digest": old.get("digest"),
                              "new_digest": current.get("digest"), "old_state": old.get("state"), "new_state": current.get("state"),
                              "triggered": triggered, "at": ts, "by": actor}
        ev["event_digest"] = event_digest(ev)
        issues = validate_event(ev)
        if issues:
            _raise_issues(issues)
        event_plans.append(ev)
        changed.append({"source": key, "kind": spec["kind"], "old_digest": old.get("digest"),
                        "new_digest": current.get("digest"), "old_state": old.get("state"), "new_state": current.get("state"),
                        "event_id": event_id, "triggered_count": len(triggered)})
    new_doc = copy.deepcopy(doc)
    new_doc["baseline"] = new_baseline
    new_doc["last_scanned_at"] = ts
    new_doc["scan_count"] = int(doc["scan_count"]) + 1
    new_doc["last_event_ids"] = [e["id"] for e in event_plans]
    new_doc["updated_at"] = ts
    new_doc["watch_digest"] = watch_digest(new_doc)
    issues = validate_watch(new_doc)
    if issues:
        _raise_issues(issues)
    with _write_lock(watches_root(root) / ".write.lock"):
        # 1) pending markers（先校验已有 pending，tamper → 010，任何新写尚未发生）
        for oid in sorted(pending_by_order.keys()):
            _append_pending(root, oid, pending_by_order[oid], ts)
        # 2) child drafts (orders/<new id>.json)
        if child_writes:
            ensure_dir(root / "orders")
        from .commands import order_cmd as _order_cmd
        for cid, child in child_writes:
            # 新建子单走统一 order_cmd._locked（orders/<id>.lock nf-file-lock/1）并在锁内复核不存在。
            with _order_cmd._locked(root / "orders", cid):
                child_path = root / "orders" / f"{cid}.json"
                if child_path.exists():
                    raise AppError("NF-WCH-004", message="生成唯一子单 id 失败: 订单已存在: " + cid, fix="稍后重试 scan", path="$.triggered")
                write_json_atomic(child_path, child, canonical=True)
        # 3) events
        if event_plans:
            ensure_dir(events_root(root))
        for ev in event_plans:
            write_json_atomic(event_path(root, ev["id"]), ev, canonical=True)
        # 4) baseline updated LAST (only after successful scan side effects)
        write_json_atomic(path, new_doc, canonical=True)
    return {"schema": SCAN_SCHEMA, "action": "scanned", "watch_id": watch_id, "watch_name": doc["name"],
            "watch_action": doc["action"], "paused": False, "skipped": False, "scanned_at": ts,
            "changed": changed, "unchanged": unchanged, "events": event_plans,
            "pending_orders": sorted(set(pending_orders)), "derived_orders": derived_orders,
            "invalid_orders": invalid_orders, "baseline_updated": True, "scan_count": new_doc["scan_count"],
            "last_event_ids": list(new_doc["last_event_ids"]), "watch_digest": new_doc["watch_digest"], "path": str(path)}


# --------------------------------------------------------------------------- events queries

def list_events(root: Path, *, watch_id: str | None = None, order_id: str | None = None,
                source: str | None = None, kind: str | None = None) -> dict:
    root = Path(root)
    if watch_id is not None and not WATCH_ID_RE.fullmatch(watch_id):
        raise AppError("NF-WCH-007", message=f"--watch 必须是 wt_...: {watch_id!r}", fix="用 nf watch list 查看 watch id", path="$.watch")
    if order_id is not None and not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-WCH-007", message=f"--order 必须是 po_...: {order_id!r}", fix="给合法订单 id", path="$.order")
    if kind is not None and kind not in KINDS:
        raise AppError("NF-WCH-007", message=f"--kind 必须是 input_file|template|dataset|order_param: {kind!r}", fix="见 nf watch --help", path="$.kind")
    if source is not None and not _nonempty_str(source):
        raise AppError("NF-WCH-007", message="--source 不能为空字符串", fix="给 source 子串或省略", path="$.source")
    all_events, invalid = _scan_events(root)
    selected = []
    for e in all_events:
        if watch_id is not None and e.get("watch_id") != watch_id:
            continue
        if kind is not None and e.get("source_kind") != kind:
            continue
        if source is not None and source not in str(e.get("source", "")):
            continue
        if order_id is not None:
            ids = {t.get("order_id") for t in e.get("triggered") or []} | {t.get("new_order_id") for t in e.get("triggered") or []}
            if order_id not in ids:
                continue
        selected.append(e)
    selected.sort(key=lambda e: (e["at"], e["source"], e["id"]))
    digest_input = {"events": selected, "invalid": [{"file": i["file"], "error": i["error"]} for i in invalid]}
    return {"schema": EVENT_LIST_SCHEMA, "root": str(root),
            "filter": {"watch_id": watch_id, "order_id": order_id, "source": source, "kind": kind},
            "total": len(selected), "valid_count": len(selected), "invalid_count": len(invalid),
            "events": selected, "invalid": invalid, "list_digest": digest(digest_input)}


def show_event(root: Path, event_id: str) -> dict:
    root = Path(root)
    _check_event_id(event_id)
    p = event_path(root, event_id)
    if not p.is_file():
        raise AppError("NF-WCH-002", message=f"事件不存在: {event_id}",
                       fix="用 nf watch events 查看已有事件 id", path=str(p))
    doc, err = _read_json_file(p)
    if err is not None:
        raise AppError("NF-WCH-003", message=f"事件文件不可读/坏 JSON: {p}: {err}",
                       fix="从可信备份恢复；坏的 .json 不要改名冒充", path=str(p))
    if not isinstance(doc, dict):
        raise AppError("NF-WCH-001", message="事件顶层必须是 JSON object", fix="从可信备份恢复", path=str(p))
    if doc.get("id") != event_id:
        raise AppError("NF-WCH-003", message=f"事件文件名与 id 不符: 文件={event_id} 内容={doc.get('id')}",
                       fix="从可信备份恢复；不要改名冒充", path=str(p))
    issues = validate_event(doc)
    if issues:
        _raise_issues(issues)
    # referenced orders (live view)
    order_ids: list[str] = []
    for t in doc["triggered"]:
        if t["order_id"] not in order_ids:
            order_ids.append(t["order_id"])
        if t.get("new_order_id") and t["new_order_id"] not in order_ids:
            order_ids.append(t["new_order_id"])
    orders_out: list[dict] = []
    for oid in order_ids:
        op = root / "orders" / f"{oid}.json"
        if not op.is_file():
            orders_out.append({"order_id": oid, "exists": False, "valid": False})
            continue
        od, oerr = _read_json_file(op)
        if oerr is not None or not isinstance(od, dict):
            orders_out.append({"order_id": oid, "exists": True, "valid": False, "error": oerr or "top-level not object"})
            continue
        orders_out.append({"order_id": oid, "exists": True, "valid": True, "state": od.get("state"),
                           "revision": od.get("revision"), "title": od.get("title"),
                           "current_digest": _digest_any(od)})
    # watch summary (valid/invalid not fatal to event-show)
    wpath = watch_path(root, doc["watch_id"])
    watch_out: dict[str, Any] = {"watch_id": doc["watch_id"], "exists": wpath.is_file()}
    if wpath.is_file():
        try:
            wdoc = _read_watch_file(wpath)
        except AppError as exc:
            watch_out.update({"valid": False, "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
        else:
            watch_out.update({"valid": True, "name": wdoc["name"], "paused": wdoc["paused"], "action": wdoc["action"], "watch_digest": wdoc["watch_digest"]})
    else:
        watch_out["valid"] = False
    # pending markers for this event
    pending_docs, _pinvalid = _scan_pending(root)
    pending_out: list[dict] = []
    for pdoc in pending_docs:
        for e in pdoc["entries"]:
            if e.get("event_id") == event_id:
                row = dict(e)
                row["order_id"] = pdoc["order_id"]
                pending_out.append(row)
    pending_out.sort(key=lambda e: e["order_id"])
    return {"schema": EVENT_SHOW_SCHEMA, "event": doc, "event_id": event_id, "event_digest": doc["event_digest"],
            "recomputed_digest": event_digest(doc), "verified": True, "watch": watch_out, "orders": orders_out,
            "pending": pending_out, "path": str(p)}
