"""V7-49 证据快照（as-of）：nf-evidence-snapshot/1 + nf-evidence-compare-report/1。

把本地引用/来源在某时点 as-of 冻结成自包含快照：每条 item 记录 source{path,role?} 与
captured{sha256,bytes,path}，原始字节副本存 <root>/evidence-snapshots/blobs/<evs_id>/<item_id>.bin，
快照清单存 <root>/evidence-snapshots/<evs_id>.json（canonical JSON + LF）。
as_of 必填且须为合法 ISO date 或带时区的 date-time；created_at 可给（缺省当前 UTC）。
snapshot_digest = digest(去 snapshot_digest)，id = evs_ + digest({as_of,created_at,created_by,items 摘要})[:16]。
open 只读冻结副本（不读现源），源改/删后仍返回旧 text/bytes/hash；
compare 逐项对比现源：same | changed（old/new sha256+bytes+可读 unified diff）| missing，
报告可 --save 到 <root>/evidence-compares/<evc_id>.json；verify 校验快照/副本/报告（篡改 invalid、源漂移 stale）。
show/list/open/compare/verify 零写（compare --save 除外）；capture 写一次不可覆盖（同 id 不同内容拒绝）。
纯 Python；摘要为本地 canonical sha256 链（非签名）；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import difflib
import os
import re
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
SNAPSHOT_SCHEMA = "nf-evidence-snapshot/1"
COMPARE_SCHEMA = "nf-evidence-compare-report/1"
CAPTURE_SCHEMA = "nf-evidence-capture-result/1"
SHOW_SCHEMA = "nf-evidence-show/1"
LIST_SCHEMA = "nf-evidence-list/1"
OPEN_SCHEMA = "nf-evidence-open/1"
VERIFY_SCHEMA = "nf-evidence-verify/1"

SNAPSHOT_FILE = "nf-evidence-snapshot.schema.json"
COMPARE_FILE = "nf-evidence-compare-report.schema.json"
CAPTURE_FILE = "nf-evidence-capture-result.schema.json"
SHOW_FILE = "nf-evidence-show.schema.json"
LIST_FILE = "nf-evidence-list.schema.json"
OPEN_FILE = "nf-evidence-open.schema.json"
VERIFY_FILE = "nf-evidence-verify.schema.json"
SCHEMA_FILES = (
    SNAPSHOT_FILE, COMPARE_FILE, CAPTURE_FILE, SHOW_FILE, LIST_FILE, OPEN_FILE, VERIFY_FILE,
)

SNAP_DIR = "evidence-snapshots"
BLOB_DIR = "evidence-snapshots/blobs"
COMPARE_DIR = "evidence-compares"
GENERATOR = "nf-evidence-snapshot"
COMPARE_GENERATOR = "nf-evidence-compare"
MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024

AS_OF_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2}))?$"
)
AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
SNAP_ID_RE = re.compile(r"^evs_[0-9a-f]{16}$")
CMP_ID_RE = re.compile(r"^evc_[0-9a-f]{16}$")
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
PLACEHOLDERS = {
    "ai", "agent", "bot", "system", "assistant", "anonymous", "nobody", "none", "-", "n/a",
    "auto", "model", "llm", "todo", "tbd", "unknown", "placeholder",
}


# --------------------------------------------------------------------------- errors / helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_as_of(value: Any) -> bool:
    if not isinstance(value, str) or not AS_OF_RE.fullmatch(value):
        return False
    try:
        if "T" not in value:
            date.fromisoformat(value)
            return True
        dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return dt.tzinfo is not None
    except ValueError:
        return False


def _is_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return dt.tzinfo is not None
    except ValueError:
        return False


def _check_as_of(value: Any) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        _err("NF-EVS-001", "证据快照必须显式给出 --as-of（合法的 ISO 日期 YYYY-MM-DD 或带时区时间如 2026-12-19T08:00:00Z），不接受空值/缺省")
    if not _is_as_of(value):
        _err("NF-EVS-001", f"--as-of 不是真实合法的 ISO 日期/带时区时间：{value!r}")
    return str(value)


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not _is_at(at):
        _err("NF-EVS-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-19T12:30:00Z）：{at!r}")
    return str(at)


def _actor(by: Any, default: str) -> str:
    if by is None:
        return default
    if not isinstance(by, str):
        _err("NF-EVS-001", f"--by 非法（须 1..80 字符的非占位名）：{by!r}")
    name = by.strip()
    if not name or name != by or len(name) > 80 or "\x00" in name or name.lower() in PLACEHOLDERS:
        _err("NF-EVS-001", f"--by 非法（须 1..80 字符且不能是占位名）：{by!r}")
    return name


def _default_root() -> Path:
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else _default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "evidence_snapshot" / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = loads_strict(_schema_path(file_name).read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(obj: Any, file_name: str) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
    return [{"path": _fmt_err_path(e), "message": str(e.message)[:400]} for e in errs]


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.resolve().as_posix()


def _safe_rel(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 400:
        return False
    if "\x00" in value or "\\" in value:
        return False
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        return False
    parts = value.split("/")
    return not any(p in ("", ".", "..") for p in parts)


def _join_under(root: Path, rel: Any) -> Path | None:
    if not _safe_rel(rel):
        return None
    target = root / rel
    try:
        target.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return target


def _is_regular_file(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink()
    except OSError:
        return False


# --------------------------------------------------------------------------- ids / digests
def _snapshot_id(doc: dict) -> str:
    core = {
        "as_of": doc.get("as_of"),
        "created_at": doc.get("created_at"),
        "created_by": doc.get("created_by"),
        "items": [],
    }
    items = doc.get("items")
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            cap = it.get("captured") if isinstance(it.get("captured"), dict) else {}
            core["items"].append({
                "id": it.get("id"),
                "kind": it.get("kind"),
                "source": it.get("source"),
                "captured": {"sha256": cap.get("sha256"), "bytes": cap.get("bytes")},
            })
    return "evs_" + digest(core)[:16]


def _snapshot_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "snapshot_digest"})


def _report_id(doc: dict) -> str:
    core = {
        "snapshot_id": doc.get("snapshot_id"),
        "snapshot_digest": doc.get("snapshot_digest"),
        "checked_at": doc.get("checked_at"),
        "by": doc.get("by"),
        "items": doc.get("items"),
    }
    return "evc_" + digest(core)[:16]


def _compare_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "compare_digest"})


def _result_digest(doc: dict, field: str) -> str:
    return digest({k: v for k, v in doc.items() if k != field})


# --------------------------------------------------------------------------- snapshot verify
def _blob_rel(snapshot_id: str, item_id: str) -> str:
    return BLOB_DIR + "/" + snapshot_id + "/" + item_id + ".bin"


def _verify_snapshot_doc(root: Path, doc: Any, *, raw: bytes | None = None, filename_id: str | None = None) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("snapshot_not_object", "integrity", "快照不是 JSON 对象", "/")]
    errs = _schema_errors(doc, SNAPSHOT_FILE)
    if errs:
        return [_issue("snapshot_schema_invalid", "integrity", "快照不符合 nf-evidence-snapshot/1：" + errs[0]["message"], errs[0]["path"])]
    issues: list[dict] = []
    if raw is not None and raw != canonical_bytes(doc) + bytes([10]):
        issues.append(_issue("snapshot_not_canonical", "integrity", "快照文件不是 canonical JSON + LF（字节被改动过）", "/"))
    if doc["snapshot_digest"] != _snapshot_digest(doc):
        issues.append(_issue("snapshot_digest_mismatch", "integrity", "snapshot_digest 与快照内容复算不一致（快照被篡改）", "/snapshot_digest"))
    if doc["id"] != _snapshot_id(doc):
        issues.append(_issue("snapshot_id_mismatch", "integrity", "快照 id 与 as_of/created_at/created_by/items 复算不一致（as_of 或内容被改）", "/id"))
    if filename_id is not None and doc["id"] != filename_id:
        issues.append(_issue("snapshot_filename_mismatch", "integrity", "快照文件名与 id 不一致", "/id"))
    if not _is_as_of(doc["as_of"]):
        issues.append(_issue("as_of_invalid", "integrity", "as_of 不是真实合法的 ISO 日期/带时区时间", "/as_of"))
    if not _is_at(doc["created_at"]):
        issues.append(_issue("created_at_invalid", "integrity", "created_at 不是合法的带时区 ISO8601 时间", "/created_at"))
    ids = [it["id"] for it in doc["items"]]
    if len(ids) != len(set(ids)):
        issues.append(_issue("item_duplicate", "integrity", "快照 items 存在重复 id", "/items"))
    if doc["counts"]["items"] != len(doc["items"]):
        issues.append(_issue("counts_items_mismatch", "integrity", "counts.items 与 items 数量不一致", "/counts/items"))
    total = sum(it["captured"]["bytes"] for it in doc["items"])
    if doc["counts"]["bytes"] != total:
        issues.append(_issue("counts_bytes_mismatch", "integrity", "counts.bytes 与 items 的 captured.bytes 合计不一致", "/counts/bytes"))
    for i, it in enumerate(doc["items"]):
        base = "/items/" + str(i)
        if not _safe_rel(it["source"]["path"]):
            issues.append(_issue("source_path_invalid", "integrity", "item.source.path 不是安全的根相对路径", base + "/source/path"))
        expected = _blob_rel(doc["id"], it["id"])
        if it["captured"]["path"] != expected:
            issues.append(_issue("captured_path_mismatch", "integrity", "captured.path 不是该快照受控副本路径 " + expected, base + "/captured/path"))
            continue
        blob = _join_under(root, expected)
        if blob is None or not _is_regular_file(blob):
            issues.append(_issue("captured_missing", "integrity", "快照受控副本缺失或不是普通文件：" + expected, base + "/captured/path"))
            continue
        try:
            body = blob.read_bytes()
        except OSError as exc:
            issues.append(_issue("captured_unreadable", "integrity", "快照副本不可读：" + str(exc), base + "/captured/path"))
            continue
        if len(body) != it["captured"]["bytes"]:
            issues.append(_issue("captured_bytes_mismatch", "integrity", "快照副本字节数与 captured.bytes 不一致", base + "/captured/bytes"))
        if sha256_hex(body) != it["captured"]["sha256"]:
            issues.append(_issue("captured_sha256_mismatch", "integrity", "快照副本 sha256 与 captured.sha256 不一致（副本被篡改）", base + "/captured/sha256"))
    return issues


def _snapshot_entry_from_path(root: Path, path: Path) -> dict:
    rel = _display_path(path, root)
    try:
        raw = path.read_bytes()
    except OSError:
        return {"kind": "snapshot", "path": rel, "id": "", "valid": False, "state": "invalid", "issues": [_issue("snapshot_unreadable", "integrity", "快照文件缺失或不可读", "/")]}
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        return {"kind": "snapshot", "path": rel, "id": "", "valid": False, "state": "invalid", "issues": [_issue("snapshot_unparseable", "integrity", "快照文件坏 JSON：" + str(exc)[:200], "/")]}
    stem = path.stem
    issues = _verify_snapshot_doc(root, doc, raw=raw, filename_id=stem if SNAP_ID_RE.fullmatch(stem) else None)
    entry: dict[str, Any] = {
        "kind": "snapshot", "path": rel,
        "id": doc.get("id", "") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "valid": not issues, "state": "valid" if not issues else "invalid", "issues": issues,
    }
    if isinstance(doc, dict) and isinstance(doc.get("snapshot_digest"), str):
        entry["digest"] = doc["snapshot_digest"]
    return entry


def _read_snapshot_strict(root: Path, ref: Any) -> tuple[Path, dict, bytes]:
    path = _resolve_target(root, ref, "snapshot")
    if not _is_regular_file(path):
        _err("NF-EVS-002", f"证据快照不存在或不可读：{ref}", path=_display_path(path, root))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-EVS-002", "证据快照不可读：" + str(exc), path=_display_path(path, root))
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-EVS-002", "证据快照文件超过大小上限", path=_display_path(path, root))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-EVS-002", "证据快照文件坏 JSON：" + str(exc)[:200], path=_display_path(path, root))
    issues = _verify_snapshot_doc(root, doc, raw=raw, filename_id=path.stem if SNAP_ID_RE.fullmatch(path.stem) else None)
    if issues:
        _err("NF-EVS-003", "证据快照完整性校验失败：" + issues[0]["message"], path=issues[0].get("path") or _display_path(path, root))
    return path, doc, raw


# --------------------------------------------------------------------------- source reading
def _resolve_source_for_capture(root: Path, raw_ref: Any) -> tuple[str, bytes]:
    if not isinstance(raw_ref, str) or not raw_ref.strip() or "\x00" in raw_ref:
        _err("NF-EVS-001", f"来源路径非法：{raw_ref!r}")
    p = Path(raw_ref)
    if not p.is_absolute():
        p = root / p
    try:
        if p.is_symlink():
            _err("NF-EVS-001", f"来源不能是符号链接（不跟随）：{raw_ref}")
        rp = p.resolve()
        rel = rp.relative_to(root.resolve()).as_posix()
    except ValueError:
        _err("NF-EVS-001", f"来源必须是 --root 内的本地真实文件（不接收 root 外路径/越界路径）：{raw_ref}")
    except OSError as exc:
        _err("NF-EVS-002", "来源不可读：" + str(exc), path=raw_ref)
    if not _safe_rel(rel) or rel.startswith(SNAP_DIR + "/") or rel.startswith(COMPARE_DIR + "/"):
        _err("NF-EVS-001", f"来源路径非法或落在证据快照受控目录内：{raw_ref}")
    if not _is_regular_file(p):
        _err("NF-EVS-002", f"来源文件不存在或不是普通文件：{raw_ref}", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-EVS-002", "来源不可读：" + str(exc), path=rel)
    if len(raw) > MAX_SOURCE_BYTES:
        _err("NF-EVS-001", f"来源文件超过单文件上限 {MAX_SOURCE_BYTES} 字节：{rel}", path=rel)
    return rel, raw


def _read_current_source(root: Path, rel: str) -> bytes | None:
    path = _join_under(root, rel)
    if path is None:
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
        # 父目录链也不能是通往 root 外的符号链接
        path.resolve().relative_to(root.resolve())
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return None
        return path.read_bytes()
    except (OSError, ValueError):
        return None


def _read_captured(root: Path, doc: dict, item: dict) -> bytes:
    rel = item["captured"]["path"]
    blob = _join_under(root, rel)
    if blob is None or not _is_regular_file(blob):
        _err("NF-EVS-003", "快照受控副本缺失：" + rel, path=rel)
    try:
        body = blob.read_bytes()
    except OSError as exc:
        _err("NF-EVS-003", "快照受控副本不可读：" + str(exc), path=rel)
    if sha256_hex(body) != item["captured"]["sha256"] or len(body) != item["captured"]["bytes"]:
        _err("NF-EVS-003", "快照受控副本与 captured.sha256/bytes 不一致（副本被篡改）", path=rel)
    return body


# --------------------------------------------------------------------------- target resolution
def _resolve_target(root: Path, ref: Any, kind: str) -> Path:
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref or len(ref) > 4096:
        _err("NF-EVS-001", f"目标引用非法（须非空字符串）：{ref!r}")
    id_re = SNAP_ID_RE if kind == "snapshot" else CMP_ID_RE
    base_dir = SNAP_DIR if kind == "snapshot" else COMPARE_DIR
    if id_re.fullmatch(ref):
        return root / base_dir / (ref + ".json")
    if "/" not in ref and "\\" not in ref and ref.endswith(".json") and id_re.fullmatch(ref[:-5]):
        return root / base_dir / ref
    p = Path(ref)
    if p.is_absolute():
        return p
    under_root = root / ref
    if under_root.is_file():
        return under_root
    return p


def _target_kind(root: Path, ref: Any) -> str:
    if not isinstance(ref, str):
        return "snapshot"
    name = Path(ref).name
    parts = Path(ref).parts
    if name.startswith("evc_") or "evidence-compares" in parts:
        return "report"
    if name.startswith("evs_") or "evidence-snapshots" in parts:
        return "snapshot"
    p = Path(ref)
    if not p.is_absolute():
        p = root / ref if (root / ref).is_file() else p
    if p.is_file():
        try:
            doc = loads_strict(p.read_bytes())
        except Exception:
            return "snapshot"
        if isinstance(doc, dict) and doc.get("schema") == COMPARE_SCHEMA:
            return "report"
    return "snapshot"


# --------------------------------------------------------------------------- capture
def capture(
    sources: list[str] | None,
    *,
    as_of: str | None,
    by: str | None = None,
    at: str | None = None,
    role: str | None = None,
    item_id: str | None = None,
    root: Path | str | None = None,
) -> dict:
    rt = _root(root)
    as_of = _check_as_of(as_of)
    created_at = _norm_at(at)
    created_by = _actor(by, GENERATOR)
    if role is not None:
        if not isinstance(role, str) or not role.strip() or role != role.strip() or len(role) > 60 or any(ord(c) < 32 for c in role):
            _err("NF-EVS-001", f"--role 非法（须 1..60 字符、无控制字符/首尾空白）：{role!r}")
    if not isinstance(sources, list) or not sources:
        _err("NF-EVS-001", "capture 至少需要一个 --source PATH（真实本地来源文件）")
    if len(sources) > 200:
        _err("NF-EVS-001", "一次 capture 最多 200 个来源")
    if item_id is not None:
        if len(sources) != 1:
            _err("NF-EVS-001", "--item-id 只能与恰好一个 --source 一起使用")
        if not isinstance(item_id, str) or not ITEM_ID_RE.fullmatch(item_id):
            _err("NF-EVS-001", f"--item-id 非法（须匹配 [A-Za-z0-9][A-Za-z0-9_.-]{{0,39}}）：{item_id!r}")
    items: list[dict] = []
    payloads: list[bytes] = []
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for i, src in enumerate(sources):
        rel, raw = _resolve_source_for_capture(rt, src)
        if rel in seen_paths:
            _err("NF-EVS-001", f"同一来源不能重复捕获：{rel}")
        seen_paths.add(rel)
        iid = item_id if item_id is not None else "evi_" + str(i + 1).zfill(2)
        if iid in seen_ids:
            _err("NF-EVS-001", f"item id 重复：{iid}")
        seen_ids.add(iid)
        source: dict[str, Any] = {"path": rel}
        if role is not None:
            source["role"] = role
        items.append({
            "id": iid, "kind": "file", "source": source,
            "captured": {"sha256": sha256_hex(raw), "bytes": len(raw)},
        })
        payloads.append(raw)
    core = {"as_of": as_of, "created_at": created_at, "created_by": created_by, "items": items}
    sid = "evs_" + digest(core)[:16]
    for it in items:
        it["captured"]["path"] = _blob_rel(sid, it["id"])
    doc: dict[str, Any] = {
        "schema": SNAPSHOT_SCHEMA, "id": sid, "as_of": as_of, "created_at": created_at, "created_by": created_by,
        "items": items, "counts": {"items": len(items), "bytes": sum(it["captured"]["bytes"] for it in items)},
        "snapshot_digest": "",
    }
    doc["snapshot_digest"] = _snapshot_digest(doc)
    payload = canonical_bytes(doc) + bytes([10])
    snap_path = rt / SNAP_DIR / (sid + ".json")
    # 先检查现有快照/副本（绝不覆盖任何已有不同字节）
    existing = snap_path.read_bytes() if _is_regular_file(snap_path) else None
    if existing is not None and existing != payload:
        _err("NF-EVS-005", "同一 snapshot id 已存在且内容不同，拒绝覆盖（快照原件不可改）；如需新快照请改 --as-of/--at/--by 或来源", path=_display_path(snap_path, rt))
    for it, raw in zip(items, payloads):
        blob = rt / it["captured"]["path"]
        if blob.exists() or blob.is_symlink():
            if not _is_regular_file(blob) or blob.read_bytes() != raw:
                _err("NF-EVS-005", "快照受控副本路径已存在且字节不同，拒绝覆盖：" + it["captured"]["path"], path=it["captured"]["path"])
    if existing is not None:
        issues = _verify_snapshot_doc(rt, doc, raw=existing, filename_id=sid)
        if issues:
            _err("NF-EVS-003", "已存在的快照校验失败（不自动修复）：" + issues[0]["message"], path=issues[0].get("path"))
        changed = False
    else:
        snap_dir = rt / SNAP_DIR
        if snap_path.exists() and not _is_regular_file(snap_path):
            _err("NF-EVS-005", "快照目标路径已存在且不是普通文件：" + _display_path(snap_path, rt))
        snap_dir.mkdir(parents=True, exist_ok=True)
        for it, raw in zip(items, payloads):
            blob = rt / it["captured"]["path"]
            blob.parent.mkdir(parents=True, exist_ok=True)
            if not blob.exists():
                blob.write_bytes(raw)
            elif blob.read_bytes() != raw:
                _err("NF-EVS-005", "快照受控副本路径已存在且字节不同，拒绝覆盖：" + it["captured"]["path"], path=it["captured"]["path"])
        if snap_path.exists():
            if snap_path.read_bytes() != payload:
                _err("NF-EVS-005", "同一 snapshot id 已存在且内容不同，拒绝覆盖", path=_display_path(snap_path, rt))
            changed = False
        else:
            snap_path.write_bytes(payload)
            changed = True
        issues = _verify_snapshot_doc(rt, doc, raw=payload, filename_id=sid)
        if issues:
            _err("NF-EVS-003", "写入后的快照校验失败：" + issues[0]["message"], path=issues[0].get("path"))
    out: dict[str, Any] = {
        "schema": CAPTURE_SCHEMA, "action": "captured", "changed": changed,
        "snapshot_path": SNAP_DIR + "/" + sid + ".json", "id": sid, "snapshot_digest": doc["snapshot_digest"],
        "as_of": as_of, "snapshot": doc, "result_digest": "",
    }
    out["result_digest"] = _result_digest(out, "result_digest")
    return out


# --------------------------------------------------------------------------- show / open / list
def _snapshot_human(doc: Any, issues: list[dict]) -> str:
    if not isinstance(doc, dict):
        lines = ["证据快照：内容不是 JSON 对象"]
    else:
        lines = [
            "证据快照 " + str(doc.get("id", "?")),
            "as_of=" + str(doc.get("as_of", "?")),
            "created_at=" + str(doc.get("created_at", "?")),
            "created_by=" + str(doc.get("created_by", "?")),
            "snapshot_digest=" + str(doc.get("snapshot_digest", "?")),
        ]
        items = doc.get("items") if isinstance(doc.get("items"), list) else []
        lines.append("items=" + str(len(items)))
        for it in items:
            if not isinstance(it, dict):
                continue
            cap = it.get("captured") if isinstance(it.get("captured"), dict) else {}
            src = it.get("source") if isinstance(it.get("source"), dict) else {}
            role = (" role=" + str(src["role"])) if isinstance(src.get("role"), str) else ""
            lines.append("- " + str(it.get("id", "?")) + " source=" + str(src.get("path", "?")) + role
                         + " sha256=" + str(cap.get("sha256", "?")) + " bytes=" + str(cap.get("bytes", "?"))
                         + " copy=" + str(cap.get("path", "?")))
    if issues:
        lines.append("完整性校验失败：")
        for i in issues:
            lines.append("! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    else:
        lines.append("verified=true state=valid")
    return NL.join(lines)


def show_snapshot(ref: Any, *, root: Path | str | None = None) -> dict:
    rt = _root(root)
    path = _resolve_target(rt, ref, "snapshot")
    if not _is_regular_file(path):
        _err("NF-EVS-002", f"证据快照不存在或不可读：{ref}", path=_display_path(path, rt))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-EVS-002", "证据快照不可读：" + str(exc), path=_display_path(path, rt))
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-EVS-002", "证据快照文件超过大小上限", path=_display_path(path, rt))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-EVS-002", "证据快照文件坏 JSON：" + str(exc)[:200], path=_display_path(path, rt))
    stem = path.stem
    issues = _verify_snapshot_doc(rt, doc, raw=raw, filename_id=stem if SNAP_ID_RE.fullmatch(stem) else None)
    state = "valid" if not issues else "invalid"
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "snapshot_path": _display_path(path, rt),
        "id": doc.get("id", "") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "state": state, "verified": not issues, "issues": issues, "human": _snapshot_human(doc, issues),
    }
    if isinstance(doc, dict):
        out["snapshot"] = doc
        if isinstance(doc.get("as_of"), str):
            out["as_of"] = doc["as_of"]
    out["show_digest"] = _result_digest(out, "show_digest")
    return out


def open_snapshot(ref: Any, *, item: Any = None, root: Path | str | None = None) -> dict:
    rt = _root(root)
    _path, doc, _raw = _read_snapshot_strict(rt, ref)
    items = doc["items"]
    if item is None or (isinstance(item, str) and not item.strip()):
        if len(items) != 1:
            _err("NF-EVS-001", f"快照 {doc['id']} 有 {len(items)} 个 item，请显式给出 ITEM id（可用 show/list 查看）")
        chosen = items[0]
    else:
        if not isinstance(item, str) or "\x00" in item:
            _err("NF-EVS-001", f"ITEM 引用非法：{item!r}")
        chosen = next((it for it in items if it["id"] == item), None)
        if chosen is None:
            _err("NF-EVS-002", f"快照 {doc['id']} 内没有 item {item!r}；可用：" + ", ".join(it["id"] for it in items))
    body = _read_captured(rt, doc, chosen)
    text: str | None = None
    try:
        text = body.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        encoding = "binary"
    out: dict[str, Any] = {
        "schema": OPEN_SCHEMA, "snapshot_id": doc["id"], "snapshot_digest": doc["snapshot_digest"], "as_of": doc["as_of"],
        "item": chosen, "encoding": encoding, "verified": True, "sha256": chosen["captured"]["sha256"],
        "bytes": chosen["captured"]["bytes"], "open_digest": "",
    }
    if text is not None:
        out["text"] = text
    out["open_digest"] = _result_digest(out, "open_digest")
    return out


def render_open(res: dict) -> str:
    item = res["item"]
    lines = [
        "打开证据快照 " + res["snapshot_id"] + " item=" + item["id"],
        "as_of=" + res["as_of"] + " source=" + item["source"]["path"],
        "snapshot_digest=" + res["snapshot_digest"],
        "sha256=" + res["sha256"] + " bytes=" + str(res["bytes"]) + " encoding=" + res["encoding"],
        "----- 冻结内容开始 -----",
    ]
    if res["encoding"] == "utf-8":
        lines.append(res["text"].rstrip(NL))
    else:
        lines.append("[binary " + str(res["bytes"]) + " bytes; 未解码为文本]")
    lines.append("----- 冻结内容结束 -----")
    lines.append("open_digest=" + res["open_digest"])
    return NL.join(lines)


def render_capture(res: dict) -> str:
    snap = res["snapshot"]
    lines = [
        "已捕获证据快照 " + res["id"] + " changed=" + ("true" if res["changed"] else "false"),
        "as_of=" + res["as_of"] + " created_at=" + snap["created_at"] + " created_by=" + snap["created_by"],
        "items=" + str(snap["counts"]["items"]) + " bytes=" + str(snap["counts"]["bytes"]) + " snapshot_digest=" + res["snapshot_digest"],
        "snapshot_path=" + res["snapshot_path"],
    ]
    for it in snap["items"]:
        lines.append("- " + it["id"] + " source=" + it["source"]["path"] + " sha256=" + it["captured"]["sha256"]
                     + " bytes=" + str(it["captured"]["bytes"]) + " copy=" + it["captured"]["path"])
    lines.append("result_digest=" + res["result_digest"])
    return NL.join(lines)


def _snapshot_list_row(root: Path, path: Path) -> dict:
    entry = _snapshot_entry_from_path(root, path)
    row: dict[str, Any] = {
        "snapshot_path": entry["path"], "id": entry["id"], "state": entry["state"], "valid": entry["valid"],
        "items": 0, "bytes": 0, "issue_codes": [i["code"] for i in entry["issues"]],
    }
    try:
        doc = loads_strict(path.read_bytes())
    except Exception:
        doc = None
    if isinstance(doc, dict):
        for key in ("as_of", "created_at", "created_by", "snapshot_digest"):
            if isinstance(doc.get(key), str):
                row[key] = doc[key]
        if isinstance(doc.get("items"), list):
            row["items"] = len(doc["items"])
        counts = doc.get("counts")
        if isinstance(counts, dict) and isinstance(counts.get("bytes"), int) and not isinstance(counts.get("bytes"), bool):
            row["bytes"] = counts["bytes"]
    return row


def list_snapshots(root: Path | str | None = None) -> dict:
    rt = _root(root)
    d = rt / SNAP_DIR
    rows: list[dict] = []
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if p.is_file():
                rows.append(_snapshot_list_row(rt, p))
    out: dict[str, Any] = {
        "schema": LIST_SCHEMA, "snapshots": rows,
        "counts": {"snapshots": len(rows), "valid": sum(1 for r in rows if r["valid"]), "invalid": sum(1 for r in rows if not r["valid"])},
        "list_digest": "",
    }
    out["list_digest"] = _result_digest(out, "list_digest")
    return out


def render_list(res: dict) -> str:
    lines = ["证据快照清单 snapshots=" + str(res["counts"]["snapshots"]) + " valid=" + str(res["counts"]["valid"]) + " invalid=" + str(res["counts"]["invalid"])]
    for r in res["snapshots"]:
        lines.append("- " + r["id"] + " state=" + r["state"] + " as_of=" + str(r.get("as_of", "?"))
                     + " items=" + str(r["items"]) + " bytes=" + str(r["bytes"]) + " path=" + r["snapshot_path"]
                     + ((" issues=" + ",".join(r["issue_codes"])) if r["issue_codes"] else ""))
    lines.append("list_digest=" + res["list_digest"])
    return NL.join(lines)


# --------------------------------------------------------------------------- compare current
def _text_diff(old: bytes, new: bytes) -> dict:
    try:
        old_text = old.decode("utf-8")
        new_text = new.decode("utf-8")
    except UnicodeDecodeError:
        return {"kind": "binary", "message": "非 UTF-8 文本，仅对比 sha256/bytes，不生成文本 diff"}
    a = old_text.splitlines()
    b = new_text.splitlines()
    unified = list(difflib.unified_diff(a, b, fromfile="snapshot", tofile="current", lineterm=""))
    added = sum(1 for ln in unified if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in unified if ln.startswith("-") and not ln.startswith("---"))
    return {"kind": "text", "unified": NL.join(unified), "added": added, "removed": removed}


def _build_compare(root: Path, snap: dict, by: str, checked_at: str) -> dict:
    items: list[dict] = []
    for it in snap["items"]:
        old_bytes = _read_captured(root, snap, it)
        old = {"sha256": sha256_hex(old_bytes), "bytes": len(old_bytes)}
        rel = it["source"]["path"]
        cur = _read_current_source(root, rel)
        row: dict[str, Any] = {"id": it["id"], "source_path": rel, "status": "missing", "old": old}
        if cur is None:
            items.append(row)
            continue
        new = {"sha256": sha256_hex(cur), "bytes": len(cur)}
        row["new"] = new
        if new["sha256"] == old["sha256"] and new["bytes"] == old["bytes"]:
            row["status"] = "same"
        else:
            row["status"] = "changed"
            row["diff"] = _text_diff(old_bytes, cur)
        items.append(row)
    same = sum(1 for r in items if r["status"] == "same")
    changed = sum(1 for r in items if r["status"] == "changed")
    missing = sum(1 for r in items if r["status"] == "missing")
    summary = {"items": len(items), "same": same, "changed": changed, "missing": missing, "drifted": changed + missing}
    doc: dict[str, Any] = {
        "schema": COMPARE_SCHEMA, "id": "", "snapshot_id": snap["id"], "snapshot_digest": snap["snapshot_digest"],
        "as_of": snap["as_of"], "checked_at": checked_at, "by": by, "items": items, "summary": summary,
        "compare_digest": "",
    }
    doc["id"] = _report_id(doc)
    doc["compare_digest"] = _compare_digest(doc)
    return doc


def compare_current(
    ref: Any, *, by: str | None = None, at: str | None = None, save: bool = False, root: Path | str | None = None
) -> dict:
    rt = _root(root)
    checked_at = _norm_at(at)
    actor = _actor(by, COMPARE_GENERATOR)
    _path, snap, _raw = _read_snapshot_strict(rt, ref)
    doc = _build_compare(rt, snap, actor, checked_at)
    if save:
        out_path = rt / COMPARE_DIR / (doc["id"] + ".json")
        payload = canonical_bytes(doc) + bytes([10])
        if out_path.exists() or out_path.is_symlink():
            if not _is_regular_file(out_path) or out_path.read_bytes() != payload:
                _err("NF-EVS-005", "同一 compare report id 已存在且内容不同，拒绝覆盖；请改 --at/--by 或恢复当时源字节", path=_display_path(out_path, rt))
        else:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(payload)
    return doc


def render_compare(doc: dict) -> str:
    s = doc["summary"]
    lines = [
        "证据快照现版对比 " + doc["id"] + " snapshot=" + doc["snapshot_id"],
        "as_of=" + doc["as_of"] + " checked_at=" + doc["checked_at"] + " by=" + doc["by"],
        "items=" + str(s["items"]) + " same=" + str(s["same"]) + " changed=" + str(s["changed"]) + " missing=" + str(s["missing"]) + " drifted=" + str(s["drifted"]),
        "compare_digest=" + doc["compare_digest"],
    ]
    for it in doc["items"]:
        line = "- " + it["id"] + " " + it["status"] + " source=" + it["source_path"] + " old=" + it["old"]["sha256"] + "/" + str(it["old"]["bytes"]) + "B"
        if "new" in it:
            line += " new=" + it["new"]["sha256"] + "/" + str(it["new"]["bytes"]) + "B"
        lines.append(line)
        diff = it.get("diff")
        if isinstance(diff, dict):
            if diff["kind"] == "text":
                lines.append("  diff: +" + str(diff["added"]) + " -" + str(diff["removed"]))
                for dl in diff["unified"].splitlines():
                    lines.append("  " + dl)
            else:
                lines.append("  diff(binary): " + diff["message"])
    return NL.join(lines)


# --------------------------------------------------------------------------- compare report verify
def _report_static_issues(root: Path, doc: dict) -> tuple[list[dict], dict | None]:
    issues: list[dict] = []
    if doc["compare_digest"] != _compare_digest(doc):
        issues.append(_issue("compare_digest_mismatch", "integrity", "compare_digest 与报告内容复算不一致（报告被篡改）", "/compare_digest"))
    if doc["id"] != _report_id(doc):
        issues.append(_issue("report_id_mismatch", "integrity", "报告 id 与 snapshot/checked_at/by/items 复算不一致", "/id"))
    s = doc["summary"]
    want = {
        "items": len(doc["items"]),
        "same": sum(1 for r in doc["items"] if r["status"] == "same"),
        "changed": sum(1 for r in doc["items"] if r["status"] == "changed"),
        "missing": sum(1 for r in doc["items"] if r["status"] == "missing"),
    }
    want["drifted"] = want["changed"] + want["missing"]
    if s != want:
        issues.append(_issue("summary_mismatch", "integrity", "summary 与 items 逐项 status 统计不一致", "/summary"))
    ids = [r["id"] for r in doc["items"]]
    if len(ids) != len(set(ids)):
        issues.append(_issue("report_item_duplicate", "integrity", "报告 items 存在重复 id", "/items"))
    snap_path = root / SNAP_DIR / (doc["snapshot_id"] + ".json")
    snap: dict | None = None
    if not _is_regular_file(snap_path):
        issues.append(_issue("snapshot_missing", "stale", "报告绑定的证据快照已缺失：" + doc["snapshot_id"], "/snapshot_id"))
        return issues, None
    try:
        sraw = snap_path.read_bytes()
        sdoc = loads_strict(sraw)
    except (OSError, JsonParseError) as exc:
        issues.append(_issue("snapshot_invalid", "integrity", "报告绑定的证据快照不可读/坏 JSON：" + str(exc)[:160], "/snapshot_id"))
        return issues, None
    sins = _verify_snapshot_doc(root, sdoc, raw=sraw, filename_id=doc["snapshot_id"])
    if sins:
        issues.append(_issue("snapshot_invalid", "integrity", "报告绑定的证据快照完整性校验失败：" + sins[0]["message"], "/snapshot_id"))
        return issues, None
    if sdoc["id"] != doc["snapshot_id"] or sdoc["snapshot_digest"] != doc["snapshot_digest"] or sdoc["as_of"] != doc["as_of"]:
        issues.append(_issue("snapshot_binding_mismatch", "integrity", "报告记录的 snapshot_id/snapshot_digest/as_of 与磁盘上的快照不一致", "/snapshot_digest"))
        return issues, None
    snap = sdoc
    sitems = sdoc["items"]
    if [r["id"] for r in doc["items"]] != [it["id"] for it in sitems]:
        issues.append(_issue("report_items_mismatch", "integrity", "报告 items 的 id/顺序与快照不一致", "/items"))
        return issues, snap
    for i, (row, sit) in enumerate(zip(doc["items"], sitems)):
        base = "/items/" + str(i)
        if row["source_path"] != sit["source"]["path"]:
            issues.append(_issue("report_source_mismatch", "integrity", "报告 source_path 与快照 item.source.path 不一致", base + "/source_path"))
        if row["old"] != {"sha256": sit["captured"]["sha256"], "bytes": sit["captured"]["bytes"]}:
            issues.append(_issue("report_old_mismatch", "integrity", "报告 old.sha256/bytes 与快照 captured 不一致", base + "/old"))
        st = row["status"]
        if st == "same":
            if "new" not in row or row["new"] != row["old"] or "diff" in row:
                issues.append(_issue("report_item_inconsistent", "integrity", "status=same 的 item 必须 new==old 且没有 diff", base))
        elif st == "changed":
            if "new" not in row or row["new"] == row["old"] or "diff" not in row:
                issues.append(_issue("report_item_inconsistent", "integrity", "status=changed 的 item 必须 new!=old 且带 diff", base))
            else:
                d = row["diff"]
                if d["kind"] == "text" and "unified" not in d:
                    issues.append(_issue("report_item_inconsistent", "integrity", "text diff 缺少 unified", base + "/diff"))
                if d["kind"] == "binary" and "unified" in d:
                    issues.append(_issue("report_item_inconsistent", "integrity", "binary diff 不应带 unified", base + "/diff"))
        elif st == "missing":
            if "new" in row or "diff" in row:
                issues.append(_issue("report_item_inconsistent", "integrity", "status=missing 的 item 不应带 new/diff", base))
    return issues, snap


def _verify_report_doc(root: Path, doc: Any, *, raw: bytes | None = None) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("report_not_object", "integrity", "对比报告不是 JSON 对象", "/")]
    errs = _schema_errors(doc, COMPARE_FILE)
    if errs:
        return [_issue("report_schema_invalid", "integrity", "对比报告不符合 nf-evidence-compare-report/1：" + errs[0]["message"], errs[0]["path"])]
    issues: list[dict] = []
    if raw is not None and raw != canonical_bytes(doc) + bytes([10]):
        issues.append(_issue("report_not_canonical", "integrity", "对比报告不是 canonical JSON + LF（字节被改动过）", "/"))
    static, snap = _report_static_issues(root, doc)
    issues.extend(static)
    has_integrity = any(i["kind"] == "integrity" for i in issues)
    if has_integrity or snap is None:
        return issues
    actual = _build_compare(root, snap, doc["by"], doc["checked_at"])
    if actual == doc:
        return issues
    # 源漂移：把重算结果与报告逐项比对，status/new 不同且能由当前源解释 -> stale
    stale: list[dict] = []
    for i, (row, cur) in enumerate(zip(doc["items"], actual["items"])):
        base = "/items/" + str(i) + "/status"
        if row["status"] != cur["status"]:
            if row["status"] == "missing":
                stale.append(_issue("source_appeared", "stale", f"报告记录 {row['id']} 当时缺失，现在源文件出现", base))
            elif cur["status"] == "missing":
                stale.append(_issue("source_missing", "stale", f"报告记录 {row['id']} 当时存在，现在源文件缺失", base))
            else:
                stale.append(_issue("source_changed", "stale", f"保存报告后 {row['id']} 的当前源已变化", base))
        elif row.get("new") != cur.get("new"):
            stale.append(_issue("source_changed", "stale", f"保存报告后 {row['id']} 的当前源 sha256/bytes 已变化", base))
    if stale:
        return issues + stale
    return issues + [_issue("report_recompute_mismatch", "integrity", "当前源与报告记录一致，但由快照+当前源重算的报告与存储内容不一致（报告被改）", "/")]


def _report_entry_from_path(root: Path, path: Path) -> dict:
    rel = _display_path(path, root)
    try:
        raw = path.read_bytes()
    except OSError:
        return {"kind": "report", "path": rel, "id": "", "valid": False, "state": "invalid", "issues": [_issue("report_unreadable", "integrity", "对比报告缺失或不可读", "/")]}
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        return {"kind": "report", "path": rel, "id": "", "valid": False, "state": "invalid", "issues": [_issue("report_unparseable", "integrity", "对比报告坏 JSON：" + str(exc)[:200], "/")]}
    issues = _verify_report_doc(root, doc, raw=raw)
    has_integrity = any(i["kind"] == "integrity" for i in issues)
    has_stale = any(i["kind"] == "stale" for i in issues)
    state = "invalid" if has_integrity else ("stale" if has_stale else "current")
    entry: dict[str, Any] = {
        "kind": "report", "path": rel,
        "id": doc.get("id", "") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "valid": state == "current", "state": state, "issues": issues,
    }
    if isinstance(doc, dict) and isinstance(doc.get("compare_digest"), str):
        entry["digest"] = doc["compare_digest"]
    return entry


def failure_code(doc: dict) -> str | None:
    if doc.get("state") == "invalid":
        return "NF-EVS-003"
    if doc.get("state") == "stale":
        return "NF-EVS-004"
    return None


def first_problem(doc: dict) -> str:
    for e in doc.get("items", []):
        if e.get("issues"):
            return e["issues"][0]["message"]
    return "校验未通过"


def verify(target: Any = None, *, root: Path | str | None = None) -> dict:
    rt = _root(root)
    items: list[dict] = []
    if target is not None and not (isinstance(target, str) and not target.strip()):
        kind = _target_kind(rt, target)
        scope = kind
        path = _resolve_target(rt, target, kind)
        if not _is_regular_file(path):
            _err("NF-EVS-002", f"目标不存在或不可读：{target}", path=_display_path(path, rt))
        if kind == "snapshot":
            items.append(_snapshot_entry_from_path(rt, path))
        else:
            items.append(_report_entry_from_path(rt, path))
    else:
        scope = "root"
        d = rt / SNAP_DIR
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    items.append(_snapshot_entry_from_path(rt, p))
        d2 = rt / COMPARE_DIR
        if d2.is_dir():
            for p in sorted(d2.glob("*.json")):
                if p.is_file():
                    items.append(_report_entry_from_path(rt, p))
    counts = {"items": len(items), "valid": 0, "current": 0, "stale": 0, "invalid": 0}
    for e in items:
        counts[e["state"]] += 1
    if counts["invalid"]:
        state = "invalid"
    elif counts["stale"]:
        state = "stale"
    elif counts["current"]:
        state = "current"
    else:
        state = "valid"
    out: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": scope, "verified": counts["invalid"] == 0 and counts["stale"] == 0,
        "state": state, "counts": counts, "items": items, "verify_digest": "",
    }
    out["verify_digest"] = _result_digest(out, "verify_digest")
    return out


def render_verify(res: dict) -> str:
    c = res["counts"]
    lines = [
        "证据快照校验 scope=" + res["scope"] + " verified=" + ("true" if res["verified"] else "false") + " state=" + res["state"],
        "items=" + str(c["items"]) + " valid=" + str(c["valid"]) + " current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"]),
    ]
    for e in res["items"]:
        lines.append("- [" + e["kind"] + "] " + (e["id"] or "?") + " state=" + e["state"] + " path=" + e["path"])
        for i in e["issues"]:
            lines.append("  ! " + i["code"] + " (" + i["kind"] + ") " + i.get("path", "/") + " " + i["message"])
    lines.append("verify_digest=" + res["verify_digest"])
    return NL.join(lines)
