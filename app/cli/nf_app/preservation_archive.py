"""V7-51 长期复现档案（preservation archive）：nf-preservation-archive/1 + lookup/show/list/open/verify。

档案 = 不可变包：<root>/preservation-archives/<par_id>.json（canonical JSON + LF）
+ 受控原始字节副本 <root>/preservation-archives/blobs/<par_id>/<item_id>.bin。
每条 item 记录 kind(core|protocol|lock|other)/name/version/path?/sha256/bytes/captured_at?/blob。
archive_digest = digest(去 archive_digest)；id = "par_" + digest({title?,created_at,by,items 摘要})[:16]。
ingest（create/add）只追加：新版本写入全新 archive pack，旧 archive/blobs 永不改写；
同 (kind,name,version) 同 sha256 幂等返回已有档案，不同 sha256 拒绝（NF-PAR-004）。
lookup 只读有效档案（逐字节校验）：命中返回 archive+item；缺失返回 found:false + reason
（missing_kind|missing_name|missing_version|version_not_specified|ambiguous|archive_invalid）
+ available/available_versions/available_kinds/available_names，不编造。
open 只读受控副本（不读现源），源改/删后仍返回归档旧 text/bytes/sha256。
verify 重读全部 blobs：schema/canonical/archive_digest/id/filename/created_at/counts/重复/
blob 路径/sha256/bytes/缺失/多余；另报 source_check（same|changed|missing）仅供参考，源漂移不影响档案有效。
纯 Python；摘要为本地 canonical sha256 链（非签名）；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .file_lock import FileLock, LockError, LockTimeout
from .file_txn import FileTransaction, TxnError, recover_transactions
from .integrity_integration import sidecar_signature_check
from .paths import schema_dir

NL = chr(10)
TXN_DIR_NAME = ".nf-preservation-archive-txn"
_txn_failpoint = None  # 仅测试/故障注入：callable(stage)，生产保持 None
ARCHIVE_SCHEMA = "nf-preservation-archive/1"
CREATE_SCHEMA = "nf-preservation-create-result/1"
SHOW_SCHEMA = "nf-preservation-show/1"
LIST_SCHEMA = "nf-preservation-list/1"
OPEN_SCHEMA = "nf-preservation-open/1"
LOOKUP_SCHEMA = "nf-preservation-lookup/1"
VERIFY_SCHEMA = "nf-preservation-verify/1"

ARCHIVE_FILE = "nf-preservation-archive.schema.json"
CREATE_FILE = "nf-preservation-create-result.schema.json"
SHOW_FILE = "nf-preservation-show.schema.json"
LIST_FILE = "nf-preservation-list.schema.json"
OPEN_FILE = "nf-preservation-open.schema.json"
LOOKUP_FILE = "nf-preservation-lookup.schema.json"
VERIFY_FILE = "nf-preservation-verify.schema.json"
SCHEMA_FILES = (ARCHIVE_FILE, CREATE_FILE, SHOW_FILE, LIST_FILE, OPEN_FILE, LOOKUP_FILE, VERIFY_FILE)
SCHEMA_DIR_NAME = "preservation_archive"

ARCHIVE_DIR = "preservation-archives"
BLOB_DIR = "preservation-archives/blobs"
GENERATOR = "nf-preservation-archive"
KINDS = ("core", "protocol", "lock", "other")
MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 200

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^par_[0-9a-f]{16}$")
ITEM_ID_RE = re.compile(r"^pai_[0-9]{2,4}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,79}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,39}$")
PLACEHOLDERS = {
    "ai", "agent", "bot", "system", "assistant", "anonymous", "nobody", "none", "-", "n/a",
    "auto", "model", "llm", "todo", "tbd", "unknown", "placeholder",
}


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        item["path"] = path
    return item


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return dt.tzinfo is not None
    except ValueError:
        return False


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not _is_at(at):
        _err("NF-PAR-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-19T12:30:00Z）：{at!r}")
    return str(at)


def _actor(by: Any, default: str) -> str:
    if by is None:
        return default
    if not isinstance(by, str):
        _err("NF-PAR-001", f"--by 非法（须 1..80 字符的非占位名）：{by!r}")
    name = by.strip()
    if not name or name != by or len(name) > 80 or "\x00" in name or name.lower() in PLACEHOLDERS:
        _err("NF-PAR-001", f"--by 非法（须 1..80 字符且不能是占位名）：{by!r}")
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
    return schema_dir() / SCHEMA_DIR_NAME / file_name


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
def _archive_id(doc: dict) -> str:
    core = {"title": doc.get("title"), "created_at": doc.get("created_at"), "by": doc.get("by"), "items": []}
    items = doc.get("items")
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            core["items"].append({
                "id": it.get("id"), "kind": it.get("kind"), "name": it.get("name"), "version": it.get("version"),
                "path": it.get("path"), "sha256": it.get("sha256"), "bytes": it.get("bytes"),
                "captured_at": it.get("captured_at"),
            })
    return "par_" + digest(core)[:16]


def _archive_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "archive_digest"})


def _result_digest(doc: dict, field: str) -> str:
    return digest({k: v for k, v in doc.items() if k != field})


def _blob_rel(archive_id: str, item_id: str) -> str:
    return BLOB_DIR + "/" + archive_id + "/" + item_id + ".bin"


def _vkey(s: str):
    parts = re.split(r"([0-9]+)", s)
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts if p != "")


# --------------------------------------------------------------------------- verify doc
def _verify_archive_doc(rootp: Path, doc: Any, *, raw: bytes | None = None, filename_id: str | None = None,
                        check_extra: bool = False) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("archive_not_object", "integrity", "档案不是 JSON 对象", "/")]
    errs = _schema_errors(doc, ARCHIVE_FILE)
    if errs:
        return [_issue("archive_schema_invalid", "integrity", "档案不符合 nf-preservation-archive/1：" + errs[0]["message"], errs[0]["path"])]
    issues: list[dict] = []
    if raw is not None and raw != canonical_bytes(doc) + bytes([10]):
        issues.append(_issue("archive_not_canonical", "integrity", "档案文件不是 canonical JSON + LF（字节被改动过）", "/"))
    if doc["archive_digest"] != _archive_digest(doc):
        issues.append(_issue("archive_digest_mismatch", "integrity", "archive_digest 与档案内容复算不一致（档案被篡改）", "/archive_digest"))
    if doc["id"] != _archive_id(doc):
        issues.append(_issue("archive_id_mismatch", "integrity", "档案 id 与 title/created_at/by/items 复算不一致（内容被改）", "/id"))
    if filename_id is not None and doc["id"] != filename_id:
        issues.append(_issue("archive_filename_mismatch", "integrity", "档案文件名与 id 不一致", "/id"))
    if not _is_at(doc["created_at"]):
        issues.append(_issue("created_at_invalid", "integrity", "created_at 不是合法的带时区 ISO8601 时间", "/created_at"))
    ids = [it["id"] for it in doc["items"]]
    if len(ids) != len(set(ids)):
        issues.append(_issue("item_duplicate", "integrity", "档案 items 存在重复 id", "/items"))
    keys: dict[tuple, set] = {}
    for it in doc["items"]:
        keys.setdefault((it["kind"], it["name"], it["version"]), set()).add(it["sha256"])
    for k, shas in keys.items():
        if len(shas) > 1:
            issues.append(_issue("version_conflict_item", "integrity", "同一档案内 " + k[0] + "/" + k[1] + "@" + k[2] + " 出现不同 sha256", "/items"))
    if doc["counts"]["items"] != len(doc["items"]):
        issues.append(_issue("counts_items_mismatch", "integrity", "counts.items 与 items 数量不一致", "/counts/items"))
    total = sum(it["bytes"] for it in doc["items"])
    if doc["counts"]["bytes"] != total:
        issues.append(_issue("counts_bytes_mismatch", "integrity", "counts.bytes 与 items 的 bytes 合计不一致", "/counts/bytes"))
    for i, it in enumerate(doc["items"]):
        base = "/items/" + str(i)
        expected = _blob_rel(doc["id"], it["id"])
        if it["blob"] != expected:
            issues.append(_issue("blob_path_mismatch", "integrity", "blob 不是该档案受控副本路径 " + expected, base + "/blob"))
            continue
        blob = _join_under(rootp, expected)
        if blob is None or not _is_regular_file(blob):
            issues.append(_issue("blob_missing", "integrity", "档案受控副本缺失或不是普通文件：" + expected, base + "/blob"))
            continue
        try:
            body = blob.read_bytes()
        except OSError as exc:
            issues.append(_issue("blob_unreadable", "integrity", "档案副本不可读：" + str(exc), base + "/blob"))
            continue
        if len(body) != it["bytes"]:
            issues.append(_issue("blob_bytes_mismatch", "integrity", "档案副本字节数与 bytes 不一致", base + "/bytes"))
        if sha256_hex(body) != it["sha256"]:
            issues.append(_issue("blob_sha256_mismatch", "integrity", "档案副本 sha256 与 sha256 不一致（副本被篡改）", base + "/sha256"))
    if check_extra and ID_RE.fullmatch(doc["id"]):
        d = rootp / BLOB_DIR / doc["id"]
        if d.is_dir():
            expected_set = {it["blob"] for it in doc["items"]}
            for p in sorted(d.rglob("*")):
                if not p.is_file() and not p.is_symlink():
                    continue
                rel = _display_path(p, rootp)
                if rel not in expected_set:
                    issues.append(_issue("unexpected_blob", "integrity", "档案副本目录存在清单未引用的多余文件：" + rel, rel))
    return issues


def _scan_one(rootp: Path, path: Path, *, check_extra: bool, trusted_public_keys: Any = None) -> dict:
    rel = _display_path(path, rootp)
    sig_rel = rel + ".sig"

    def _sig_issues(sig: dict | None) -> list[dict]:
        if sig is None:
            return []
        return [_issue(i["code"], "signature", i["message"], sig_rel) for i in sig.get("issues", [])]

    if not _is_regular_file(path):
        return {"path": path, "rel": rel, "raw": None, "doc": None,
                "issues": [_issue("archive_unreadable", "integrity", "档案文件缺失或不是普通文件", rel)]}
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return {"path": path, "rel": rel, "raw": None, "doc": None,
                "issues": [_issue("archive_unreadable", "integrity", "档案文件不可读：" + str(exc)[:200], rel)]}
    sig = sidecar_signature_check(Path(str(path) + ".sig"), raw, "nf.preservation-archive/1",
                                  trusted_public_keys, path_label=sig_rel)
    if len(raw) > MAX_MANIFEST_BYTES:
        return {"path": path, "rel": rel, "raw": raw, "doc": None,
                "issues": [_issue("archive_too_large", "integrity", "档案清单超过大小上限", rel)] + _sig_issues(sig),
                "signature_check": sig}
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        return {"path": path, "rel": rel, "raw": raw, "doc": None,
                "issues": [_issue("archive_unparseable", "integrity", "档案文件坏 JSON：" + str(exc)[:200], rel)] + _sig_issues(sig),
                "signature_check": sig}
    stem = path.stem
    issues = _verify_archive_doc(rootp, doc, raw=raw, filename_id=stem if ID_RE.fullmatch(stem) else None, check_extra=check_extra) + _sig_issues(sig)
    return {"path": path, "rel": rel, "raw": raw, "doc": doc, "issues": issues, "signature_check": sig}


def _scan_archives(rootp: Path, *, check_extra: bool = False, trusted_public_keys: Any = None) -> list[dict]:
    d = rootp / ARCHIVE_DIR
    out: list[dict] = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        out.append(_scan_one(rootp, p, check_extra=check_extra, trusted_public_keys=trusted_public_keys))
    return out


def _orphan_blob_issues(rootp: Path, scanned: list[dict]) -> list[dict]:
    blob_root = rootp / BLOB_DIR
    if not blob_root.is_dir():
        return []
    known: set[str] = set()
    for s in scanned:
        doc = s["doc"]
        if isinstance(doc, dict) and isinstance(doc.get("id"), str) and ID_RE.fullmatch(doc["id"]):
            known.add(doc["id"])
    out: list[dict] = []
    for p in sorted(blob_root.rglob("*")):
        if not p.is_file() and not p.is_symlink():
            continue
        try:
            parts = p.relative_to(blob_root).parts
        except ValueError:
            continue
        if parts and parts[0] in known:
            continue
        rel = _display_path(p, rootp)
        out.append(_issue("unexpected_blob", "integrity", "档案库存在无法归属任何清单的 blob 文件：" + rel, rel))
    return out


def _resolve_target(root: Path, ref: Any) -> Path:
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref or len(ref) > 4096:
        _err("NF-PAR-001", f"档案引用非法（须非空字符串）：{ref!r}")
    if ID_RE.fullmatch(ref):
        return root / ARCHIVE_DIR / (ref + ".json")
    if "/" not in ref and "\\" not in ref and ref.endswith(".json") and ID_RE.fullmatch(ref[:-5]):
        return root / ARCHIVE_DIR / ref
    p = Path(ref)
    if p.is_absolute():
        return p
    under_root = root / ref
    if under_root.is_file():
        return under_root
    return p


def _read_archive_strict(root: Path, ref: Any) -> tuple[Path, dict, bytes]:
    path = _resolve_target(root, ref)
    if not _is_regular_file(path):
        _err("NF-PAR-002", f"长期复现档案不存在或不可读：{ref}", path=_display_path(path, root))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-PAR-002", "长期复现档案不可读：" + str(exc), path=_display_path(path, root))
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-PAR-002", "长期复现档案文件超过大小上限", path=_display_path(path, root))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-PAR-002", "长期复现档案文件坏 JSON：" + str(exc)[:200], path=_display_path(path, root))
    issues = _verify_archive_doc(root, doc, raw=raw, filename_id=path.stem if ID_RE.fullmatch(path.stem) else None, check_extra=True)
    if issues:
        _err("NF-PAR-003", "长期复现档案完整性校验失败：" + issues[0]["message"], path=issues[0].get("path") or _display_path(path, root))
    return path, doc, raw


# --------------------------------------------------------------------------- source reading
def _resolve_source_for_archive(rootp: Path, raw_ref: Any) -> tuple[str, bytes]:
    if not isinstance(raw_ref, str) or not raw_ref.strip() or "\x00" in raw_ref:
        _err("NF-PAR-001", f"来源路径非法：{raw_ref!r}")
    p = Path(raw_ref)
    if not p.is_absolute():
        p = rootp / p
    try:
        if p.is_symlink():
            _err("NF-PAR-001", f"来源不能是符号链接（不跟随）：{raw_ref}")
        rp = p.resolve()
        rel = rp.relative_to(rootp.resolve()).as_posix()
    except ValueError:
        _err("NF-PAR-001", f"来源必须是 --root 内的本地真实文件（不接收 root 外路径/越界路径）：{raw_ref}")
    except OSError as exc:
        _err("NF-PAR-002", "来源不可读：" + str(exc), path=raw_ref)
    if not _safe_rel(rel) or rel == ARCHIVE_DIR or rel.startswith(ARCHIVE_DIR + "/"):
        _err("NF-PAR-001", f"来源路径非法或落在长期复现档案受控目录内：{raw_ref}")
    if not _is_regular_file(p):
        _err("NF-PAR-002", f"来源文件不存在或不是普通文件：{raw_ref}", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-PAR-002", "来源不可读：" + str(exc), path=rel)
    if len(raw) > MAX_SOURCE_BYTES:
        _err("NF-PAR-001", f"来源文件超过单文件上限 {MAX_SOURCE_BYTES} 字节：{rel}", path=rel)
    return rel, raw


def _read_blob(rootp: Path, item: dict) -> bytes:
    rel = item["blob"]
    blob = _join_under(rootp, rel)
    if blob is None or not _is_regular_file(blob):
        _err("NF-PAR-003", "档案受控副本缺失：" + rel, path=rel)
    try:
        body = blob.read_bytes()
    except OSError as exc:
        _err("NF-PAR-003", "档案受控副本不可读：" + str(exc), path=rel)
    if sha256_hex(body) != item["sha256"] or len(body) != item["bytes"]:
        _err("NF-PAR-003", "档案受控副本与 sha256/bytes 不一致（副本被篡改）", path=rel)
    return body


# --------------------------------------------------------------------------- ingest: create / add
def _norm_title(title: Any) -> str | None:
    if title is None:
        return None
    if not isinstance(title, str) or title != title.strip() or not (1 <= len(title) <= 120) or "\x00" in title:
        _err("NF-PAR-001", f"--title 非法（须 1..120 字符、无控制字符/首尾空白）：{title!r}")
    if any(ord(c) < 32 for c in title):
        _err("NF-PAR-001", f"--title 非法（不得含控制字符）：{title!r}")
    return title


# --------------------------------------------------------------------------- 跨进程锁 + 多文件事务（archive 写入）
def _txn_journal_root(rt: Path) -> Path:
    rp = Path(rt).resolve()
    key = sha256_hex(rp.as_posix().encode("utf-8"))[:24]
    if rp.parent == rp:
        return rp / TXN_DIR_NAME / key
    return rp.parent / TXN_DIR_NAME / key


def _recover_archive_txn(jr: Path) -> list[dict]:
    if not (jr / "journals").is_dir():
        return []
    try:
        receipts = recover_transactions(jr, lock_timeout=30.0, lease=60.0)
    except (TxnError, LockError) as exc:
        _err("NF-PAR-003", f"档案事务恢复失败：{exc}")
    try:
        for jp in (jr / "journals").glob("*.json"):
            jp.unlink(missing_ok=True)
    except OSError:
        pass
    return receipts


def _acquire_archive_write_lock(rt: Path) -> FileLock:
    lock = FileLock(_txn_journal_root(rt) / "write.lock", timeout=30.0, lease=60.0)
    try:
        lock.acquire()
    except (LockTimeout, LockError) as exc:
        _err("NF-PAR-003", f"档案写入锁获取失败：{exc}")
    return lock


def _write_archive_txn(rt: Path, files: list[tuple[Path, bytes]]) -> None:
    rp = Path(rt).resolve()
    jr = _txn_journal_root(rt)
    tx = FileTransaction(rp, journal_root=jr, lock_timeout=30.0, lease=60.0)
    for path, data in files:
        rel = Path(path).resolve().relative_to(rp).as_posix()
        tx.stage(rel, data)
    try:
        receipt = tx.commit(failpoint=_txn_failpoint)
    except (TxnError, LockError, LockTimeout) as exc:
        _err("NF-PAR-003", f"档案多文件事务提交失败：{exc}")
    try:
        (jr / "journals" / (receipt["txid"] + ".json")).unlink(missing_ok=True)
    except OSError:
        pass


def _archive_locked(rt: Path, incoming: list[dict], created_at: str, created_by: str,
                    title_n: str | None) -> dict:
    scanned = _scan_archives(rt, check_extra=True)
    bad = [s for s in scanned if s["issues"]]
    if bad:
        first = bad[0]["issues"][0]
        _err("NF-PAR-003", "已有档案完整性校验失败，拒绝在损坏的档案库上追加：" + first["message"],
             path=first.get("path") or bad[0]["rel"])
    orphans = _orphan_blob_issues(rt, scanned)
    if orphans:
        _err("NF-PAR-003", orphans[0]["message"], path=orphans[0].get("path"))
    index: dict[tuple, list[dict]] = {}
    for s in scanned:
        doc = s["doc"]
        for it in doc["items"]:
            index.setdefault((it["kind"], it["name"], it["version"]), []).append(
                {"doc": doc, "item": it, "rel": s["rel"]})
    new_items: list[dict] = []
    duplicates: list[dict] = []
    dup_entries: list[dict] = []
    for inc in incoming:
        key = (inc["kind"], inc["name"], inc["version"])
        existing = index.get(key, [])
        if not existing:
            new_items.append(inc)
            continue
        shas = {e["item"]["sha256"] for e in existing}
        if inc["sha256"] not in shas:
            _err("NF-PAR-004", "版本冲突：" + key[0] + "/" + key[1] + "@" + key[2] + " 已归档 sha256="
                 + sorted(shas)[0] + "，拒绝用不同内容 sha256=" + inc["sha256"] + " 覆盖或并存",
                 path="preservation-archives")
        e = sorted(existing, key=lambda x: (x["doc"].get("created_at", ""), x["doc"].get("id", "")))[0]
        dup_entries.append(e)
        duplicates.append({
            "kind": inc["kind"], "name": inc["name"], "version": inc["version"], "sha256": inc["sha256"],
            "archive_id": e["doc"]["id"], "archive_path": e["rel"], "item_id": e["item"]["id"],
        })
    if not new_items:
        chosen = dup_entries[0]
        out: dict[str, Any] = {
            "schema": CREATE_SCHEMA, "action": "unchanged", "changed": False,
            "archive_path": chosen["rel"], "id": chosen["doc"]["id"],
            "archive_digest": chosen["doc"]["archive_digest"], "archive": chosen["doc"],
            "added": [], "duplicates": duplicates, "result_digest": "",
        }
        out["result_digest"] = _result_digest(out, "result_digest")
        return out
    items_doc: list[dict] = []
    for n, inc in enumerate(new_items, start=1):
        items_doc.append({
            "id": "pai_" + str(n).zfill(2), "kind": inc["kind"], "name": inc["name"], "version": inc["version"],
            "path": inc["path"], "sha256": inc["sha256"], "bytes": inc["bytes"],
            "captured_at": inc["captured_at"],
        })
    doc: dict[str, Any] = {"schema": ARCHIVE_SCHEMA, "id": "", "created_at": created_at, "by": created_by}
    if title_n is not None:
        doc["title"] = title_n
    doc["items"] = items_doc
    doc["counts"] = {"items": len(items_doc), "bytes": sum(it["bytes"] for it in items_doc)}
    doc["archive_digest"] = ""
    pid = _archive_id(doc)
    doc["id"] = pid
    for it in items_doc:
        it["blob"] = _blob_rel(pid, it["id"])
    doc["archive_digest"] = _archive_digest(doc)
    payload = canonical_bytes(doc) + bytes([10])
    archive_dir = rt / ARCHIVE_DIR
    archive_path = archive_dir / (pid + ".json")
    if archive_path.exists() and not _is_regular_file(archive_path):
        _err("NF-PAR-004", "档案目标路径已存在且不是普通文件：" + _display_path(archive_path, rt),
             path=_display_path(archive_path, rt))
    existing_raw = archive_path.read_bytes() if _is_regular_file(archive_path) else None
    if existing_raw is not None and existing_raw != payload:
        _err("NF-PAR-004", "同一 archive id 已存在且内容不同，拒绝覆盖（档案原件不可改）",
             path=ARCHIVE_DIR + "/" + pid + ".json")
    for it, inc in zip(items_doc, new_items):
        blob = rt / it["blob"]
        if blob.exists() or blob.is_symlink():
            if not _is_regular_file(blob) or blob.read_bytes() != inc["raw"]:
                _err("NF-PAR-004", "档案受控副本路径已存在且字节不同，拒绝覆盖：" + it["blob"], path=it["blob"])
    pending_files: list[tuple[Path, bytes]] = []
    for it, inc in zip(items_doc, new_items):
        blob = rt / it["blob"]
        if blob.exists() or blob.is_symlink():
            if not _is_regular_file(blob) or blob.read_bytes() != inc["raw"]:
                _err("NF-PAR-004", "档案受控副本路径已存在且字节不同，拒绝覆盖：" + it["blob"], path=it["blob"])
        else:
            pending_files.append((blob, inc["raw"]))
    changed = existing_raw is None
    if changed:
        pending_files.append((archive_path, payload))
    if pending_files:
        # blob 副本 + archive manifest 全体经 FileTransaction 提交（崩溃 roll-forward / 异常回滚）
        _write_archive_txn(rt, pending_files)
    issues = _verify_archive_doc(rt, doc, raw=existing_raw if existing_raw is not None else payload,
                                 filename_id=pid, check_extra=True)
    if issues:
        _err("NF-PAR-003", "写入后的档案校验失败：" + issues[0]["message"], path=issues[0].get("path"))
    out = {
        "schema": CREATE_SCHEMA, "action": "archived" if changed else "unchanged", "changed": changed,
        "archive_path": ARCHIVE_DIR + "/" + pid + ".json", "id": pid, "archive_digest": doc["archive_digest"],
        "archive": doc, "added": items_doc if changed else [], "duplicates": duplicates, "result_digest": "",
    }
    out["result_digest"] = _result_digest(out, "result_digest")
    return out

def archive(items: list[dict], *, title: Any = None, by: Any = None, at: Any = None,
            root: Path | str | None = None) -> dict:
    """归档一组来源：新内容写全新 archive pack；已有同版本同字节幂等；不同字节冲突拒绝。"""
    rt = _root(root)
    created_at = _norm_at(at)
    created_by = _actor(by, GENERATOR)
    title_n = _norm_title(title)
    if not isinstance(items, list) or not items:
        _err("NF-PAR-001", "至少需要一个来源（--source PATH 配合 --kind/--name/--version）")
    if len(items) > MAX_ITEMS:
        _err("NF-PAR-001", f"一次最多归档 {MAX_ITEMS} 个来源")
    incoming: list[dict] = []
    seen: set[tuple] = set()
    for i, raw_item in enumerate(items):
        if not isinstance(raw_item, dict):
            _err("NF-PAR-001", f"第 {i + 1} 个归档项不是对象")
        kind = raw_item.get("kind")
        name = raw_item.get("name")
        version = raw_item.get("version")
        if kind not in KINDS:
            _err("NF-PAR-001", f"--kind 必须是 core|protocol|lock|other：{kind!r}")
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            _err("NF-PAR-001", f"--name 非法（须匹配 [A-Za-z0-9][A-Za-z0-9_.+-]{{0,79}}）：{name!r}")
        if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
            _err("NF-PAR-001", f"--version 非法（须匹配 [A-Za-z0-9][A-Za-z0-9_.+-]{{0,39}}）：{version!r}")
        key = (kind, name, version)
        if key in seen:
            _err("NF-PAR-001", f"同一次请求内 kind/name/version 重复：{kind}/{name}@{version}")
        seen.add(key)
        cap = raw_item.get("captured_at")
        if cap is not None and not _is_at(cap):
            _err("NF-PAR-001", f"captured_at 必须是带时区的 ISO8601 时间：{cap!r}")
        rel, raw = _resolve_source_for_archive(rt, raw_item.get("source"))
        incoming.append({
            "kind": kind, "name": name, "version": version, "path": rel, "sha256": sha256_hex(raw),
            "bytes": len(raw), "captured_at": cap if cap is not None else created_at, "raw": raw,
        })
    lock = _acquire_archive_write_lock(rt)
    try:
        _recover_archive_txn(_txn_journal_root(rt))
        return _archive_locked(rt, incoming, created_at, created_by, title_n)
    finally:
        lock.release()

# --------------------------------------------------------------------------- show / open
def _archive_human(doc: Any, issues: list[dict]) -> str:
    if not isinstance(doc, dict):
        lines = ["长期复现档案：内容不是 JSON 对象"]
    else:
        lines = ["长期复现档案 " + str(doc.get("id", "?"))]
        if isinstance(doc.get("title"), str):
            lines.append("title=" + doc["title"])
        lines.extend([
            "created_at=" + str(doc.get("created_at", "?")),
            "by=" + str(doc.get("by", "?")),
            "archive_digest=" + str(doc.get("archive_digest", "?")),
        ])
        items = doc.get("items") if isinstance(doc.get("items"), list) else []
        lines.append("items=" + str(len(items)))
        for it in items:
            if not isinstance(it, dict):
                continue
            lines.append("- " + str(it.get("id", "?")) + " " + str(it.get("kind", "?")) + "/"
                         + str(it.get("name", "?")) + "@" + str(it.get("version", "?"))
                         + " path=" + str(it.get("path", "?"))
                         + " sha256=" + str(it.get("sha256", "?")) + " bytes=" + str(it.get("bytes", "?"))
                         + " captured_at=" + str(it.get("captured_at", "?"))
                         + " blob=" + str(it.get("blob", "?")))
    if issues:
        lines.append("完整性校验失败：")
        for i in issues:
            lines.append("! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    else:
        lines.append("verified=true state=valid")
    return NL.join(lines)


def show_archive(ref: Any, *, root: Path | str | None = None, trusted_public_keys: Any = None) -> dict:
    rt = _root(root)
    path = _resolve_target(rt, ref)
    if not _is_regular_file(path):
        _err("NF-PAR-002", f"长期复现档案不存在或不可读：{ref}", path=_display_path(path, rt))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-PAR-002", "长期复现档案不可读：" + str(exc), path=_display_path(path, rt))
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-PAR-002", "长期复现档案文件超过大小上限", path=_display_path(path, rt))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-PAR-002", "长期复现档案文件坏 JSON：" + str(exc)[:200], path=_display_path(path, rt))
    stem = path.stem
    sig_rel = _display_path(path, rt) + ".sig"
    sig = sidecar_signature_check(Path(str(path) + ".sig"), raw, "nf.preservation-archive/1",
                                  trusted_public_keys, path_label=sig_rel)
    sig_issues = [_issue(i["code"], "signature", i["message"], sig_rel) for i in sig.get("issues", [])] if sig else []
    issues = _verify_archive_doc(rt, doc, raw=raw, filename_id=stem if ID_RE.fullmatch(stem) else None, check_extra=True) + sig_issues
    state = "valid" if not issues else "invalid"
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "archive_path": _display_path(path, rt), "state": state,
        "verified": not issues, "issues": issues, "human": _archive_human(doc, issues), "show_digest": "",
    }
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str) and ID_RE.fullmatch(doc["id"]):
            out["id"] = doc["id"]
        if isinstance(doc.get("archive_digest"), str) and SHA_RE.fullmatch(doc["archive_digest"]):
            out["archive_digest"] = doc["archive_digest"]
        if not _schema_errors(doc, ARCHIVE_FILE):
            out["archive"] = doc
    if sig is not None:
        out["signature_check"] = sig
    out["show_digest"] = _result_digest(out, "show_digest")
    return out


def open_archive(ref: Any, *, item: Any = None, root: Path | str | None = None) -> dict:
    rt = _root(root)
    _path, doc, _raw = _read_archive_strict(rt, ref)
    items = doc["items"]
    if item is None or (isinstance(item, str) and not item.strip()):
        if len(items) != 1:
            _err("NF-PAR-001", f"档案 {doc['id']} 有 {len(items)} 个 item，请显式给出 ITEM id（可用 lookup/show 查看）；可用："
                 + ", ".join(it["id"] for it in items))
        chosen = items[0]
    else:
        if not isinstance(item, str) or "\x00" in item:
            _err("NF-PAR-001", f"ITEM 引用非法：{item!r}")
        chosen = next((it for it in items if it["id"] == item), None)
        if chosen is None:
            _err("NF-PAR-002", f"档案 {doc['id']} 内没有 item {item!r}；可用：" + ", ".join(it["id"] for it in items))
    body = _read_blob(rt, chosen)
    text: str | None = None
    try:
        text = body.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        encoding = "binary"
    out: dict[str, Any] = {
        "schema": OPEN_SCHEMA, "archive_id": doc["id"], "archive_path": _display_path(_path, rt),
        "archive_digest": doc["archive_digest"], "item": chosen, "blob": chosen["blob"],
        "encoding": encoding, "verified": True, "sha256": chosen["sha256"], "bytes": chosen["bytes"],
        "open_digest": "",
    }
    if text is not None:
        out["text"] = text
    out["open_digest"] = _result_digest(out, "open_digest")
    return out


# --------------------------------------------------------------------------- lookup
def _qpart(value: Any, field: str, required: bool = False) -> str | None:
    if value is None:
        if required:
            _err("NF-PAR-001", f"lookup 必须给出 --{field}")
        return None
    if (not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > 80
            or "\x00" in value or any(ord(c) < 32 for c in value)):
        _err("NF-PAR-001", f"--{field} 非法（须 1..80 字符、无控制字符/首尾空白）：{value!r}")
    return value


def lookup_archive(*, kind: Any = None, name: Any = None, version: Any = None,
                   root: Path | str | None = None) -> dict:
    rt = _root(root)
    qk = _qpart(kind, "kind", True)
    qn = _qpart(name, "name")
    qv = _qpart(version, "version")
    scanned = _scan_archives(rt, check_extra=True)
    entries: list[dict] = []
    invalid_refs: list[dict] = []
    raw_hit = False
    for s in scanned:
        doc = s["doc"]
        if s["issues"] or not isinstance(doc, dict):
            codes = sorted({i["code"] for i in s["issues"]})
            ref: dict[str, Any] = {"archive_path": s["rel"], "issue_codes": codes}
            if isinstance(doc, dict) and isinstance(doc.get("id"), str) and doc["id"]:
                ref["id"] = doc["id"]
            invalid_refs.append(ref)
        if isinstance(doc, dict) and isinstance(doc.get("items"), list):
            for it in doc["items"]:
                if not isinstance(it, dict):
                    continue
                ik, iname, iv = it.get("kind"), it.get("name"), it.get("version")
                if not (isinstance(ik, str) and isinstance(iname, str) and isinstance(iv, str)):
                    continue
                if ik == qk and (qn is None or iname == qn) and (qv is None or iv == qv):
                    raw_hit = True
                if s["issues"]:
                    continue
                entries.append({
                    "kind": ik, "name": iname, "version": iv,
                    "sha256": it.get("sha256") if isinstance(it.get("sha256"), str) else "",
                    "archive_id": doc.get("id", ""), "archive_path": s["rel"],
                    "archive_digest": doc.get("archive_digest", ""),
                    "item_id": it.get("id", ""), "item": it, "_created": doc.get("created_at", ""),
                })
    invalid_refs.sort(key=lambda r: r["archive_path"])
    all_kinds = sorted({e["kind"] for e in entries})
    all_names = sorted({e["name"] for e in entries})

    def _match(e: dict) -> bool:
        return e["kind"] == qk and (qn is None or e["name"] == qn) and (qv is None or e["version"] == qv)

    found_entries = [e for e in entries if _match(e)]
    found = False
    reason: str | None = None
    chosen: dict | None = None
    if found_entries:
        shas = sorted({e["sha256"] for e in found_entries})
        if len(shas) == 1:
            if qv is None and len({(e["name"], e["version"]) for e in found_entries}) > 1:
                reason = "version_not_specified"
            else:
                found = True
                chosen = sorted(found_entries, key=lambda e: (e["_created"], e["archive_id"], e["item_id"]))[0]
        else:
            reason = "version_not_specified" if qv is None else "ambiguous"
    else:
        if raw_hit:
            reason = "archive_invalid"
        elif qk not in all_kinds:
            reason = "missing_kind"
        elif qn is not None and not any(e["kind"] == qk and e["name"] == qn for e in entries):
            reason = "missing_name"
        else:
            reason = "missing_version"
    if reason == "missing_kind":
        avail = list(entries)
    elif reason in ("missing_name", "version_not_specified", "archive_invalid"):
        avail = [e for e in entries if e["kind"] == qk and (qn is None or e["name"] == qn or reason == "missing_name")]
    elif reason == "missing_version":
        avail = [e for e in entries if e["kind"] == qk and e["name"] == qn]
    elif reason == "ambiguous":
        avail = list(found_entries)
    else:
        avail = [e for e in entries if e["kind"] == qk and (qn is None or e["name"] == qn)]
    avail.sort(key=lambda e: (e["kind"], e["name"], _vkey(e["version"]), e["archive_id"], e["item_id"]))
    available = [{k: e[k] for k in ("kind", "name", "version", "sha256", "archive_id", "archive_path", "item_id")}
                 for e in avail[:MAX_ITEMS]]
    vset = sorted({e["version"] for e in avail if e["kind"] == qk and (qn is None or e["name"] == qn)}, key=_vkey)
    names = sorted({e["name"] for e in avail if e["kind"] == qk}) if qk in all_kinds else list(all_names)
    out: dict[str, Any] = {
        "schema": LOOKUP_SCHEMA, "query": {"kind": qk}, "found": found,
        "available": available, "available_total": len(avail), "available_versions": vset,
        "available_kinds": all_kinds, "available_names": names,
        "invalid_archives": invalid_refs, "lookup_digest": "",
    }
    if qn is not None:
        out["query"]["name"] = qn
    if qv is not None:
        out["query"]["version"] = qv
    if found and chosen is not None:
        out["archive"] = {"id": chosen["archive_id"], "archive_path": chosen["archive_path"],
                          "archive_digest": chosen["archive_digest"]}
        out["item"] = chosen["item"]
    else:
        out["reason"] = reason
    out["lookup_digest"] = _result_digest(out, "lookup_digest")
    return out


# --------------------------------------------------------------------------- list / verify
def list_archives(root: Path | str | None = None) -> dict:
    rt = _root(root)
    scanned = _scan_archives(rt, check_extra=False)
    rows: list[dict] = []
    for s in scanned:
        doc = s["doc"]
        issues = s["issues"]
        row: dict[str, Any] = {
            "archive_path": s["rel"], "id": "", "state": "valid" if not issues else "invalid",
            "valid": not issues, "items": 0, "bytes": 0,
            "issue_codes": sorted({i["code"] for i in issues}),
        }
        if isinstance(doc, dict):
            if isinstance(doc.get("id"), str):
                row["id"] = doc["id"]
            for key in ("title", "created_at", "by"):
                if isinstance(doc.get(key), str):
                    row[key] = doc[key]
            if isinstance(doc.get("archive_digest"), str) and SHA_RE.fullmatch(doc["archive_digest"]):
                row["archive_digest"] = doc["archive_digest"]
            if isinstance(doc.get("items"), list):
                row["items"] = len(doc["items"])
            counts = doc.get("counts")
            if isinstance(counts, dict) and isinstance(counts.get("bytes"), int) and not isinstance(counts.get("bytes"), bool):
                row["bytes"] = counts["bytes"]
        rows.append(row)
    out: dict[str, Any] = {
        "schema": LIST_SCHEMA, "archives": rows,
        "counts": {"archives": len(rows), "valid": sum(1 for r in rows if r["valid"]),
                   "invalid": sum(1 for r in rows if not r["valid"]),
                   "items": sum(r["items"] for r in rows), "bytes": sum(r["bytes"] for r in rows)},
        "list_digest": "",
    }
    out["list_digest"] = _result_digest(out, "list_digest")
    return out


def _current_source_status(rootp: Path, rel: Any, expected: Any) -> tuple[str, str | None, int | None]:
    if not isinstance(rel, str):
        return "missing", None, None
    path = _join_under(rootp, rel)
    if path is None or path.is_symlink() or not path.is_file():
        return "missing", None, None
    try:
        raw = path.read_bytes()
    except OSError:
        return "missing", None, None
    sha = sha256_hex(raw)
    if isinstance(expected, str) and sha == expected:
        return "same", sha, len(raw)
    return "changed", sha, len(raw)


def _verify_entry_from_scan(s: dict) -> dict:
    doc = s["doc"]
    issues = s["issues"]
    e: dict[str, Any] = {"kind": "archive", "path": s["rel"], "id": "", "valid": not issues,
                         "state": "valid" if not issues else "invalid", "issues": issues}
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            e["id"] = doc["id"]
        if isinstance(doc.get("archive_digest"), str) and SHA_RE.fullmatch(doc["archive_digest"]):
            e["archive_digest"] = doc["archive_digest"]
    if s.get("signature_check") is not None:
        e["signature_check"] = s["signature_check"]
    return e


def verify(target: Any = None, *, root: Path | str | None = None, trusted_public_keys: Any = None) -> dict:
    rt = _root(root)
    scoped = target is not None and not (isinstance(target, str) and not target.strip())
    orphan_issues: list[dict] = []
    if scoped:
        path = _resolve_target(rt, target)
        if not _is_regular_file(path):
            _err("NF-PAR-002", f"目标不存在或不可读：{target}", path=_display_path(path, rt))
        scanned = [_scan_one(rt, path, check_extra=True, trusted_public_keys=trusted_public_keys)]
        scope: dict[str, Any] = {"kind": "archive", "archive_path": _display_path(path, rt)}
    else:
        scanned = _scan_archives(rt, check_extra=True, trusted_public_keys=trusted_public_keys)
        scope = {"kind": "root"}
        by_key: dict[tuple, set] = {}
        for s in scanned:
            if s["issues"]:
                continue
            for it in s["doc"]["items"]:
                by_key.setdefault((it["kind"], it["name"], it["version"]), set()).add(it["sha256"])
        for s in scanned:
            if s["issues"]:
                continue
            if any(len(by_key.get((it["kind"], it["name"], it["version"]), set())) > 1 for it in s["doc"]["items"]):
                s["issues"].append(_issue("version_digest_conflict", "integrity",
                                          "同一 kind/name/version 在档案库中出现不同 sha256（版本冲突）", "/items"))
        orphan_issues = _orphan_blob_issues(rt, scanned)
    items = [_verify_entry_from_scan(s) for s in scanned]
    if scoped is False and orphan_issues:
        items.append({"kind": "unexpected_blob", "path": BLOB_DIR, "id": "", "valid": False,
                      "state": "invalid", "issues": orphan_issues})
    sc_items: list[dict] = []
    for s in scanned:
        doc = s["doc"]
        if not isinstance(doc, dict):
            continue
        aid = doc.get("id") if isinstance(doc.get("id"), str) else ""
        its = doc.get("items") if isinstance(doc.get("items"), list) else []
        for it in its:
            if not isinstance(it, dict):
                continue
            rel = it.get("path")
            status, cur_sha, cur_bytes = _current_source_status(rt, rel, it.get("sha256"))
            rec: dict[str, Any] = {
                "archive_id": aid,
                "item_id": it.get("id") if isinstance(it.get("id"), str) else "",
                "kind": it.get("kind") if isinstance(it.get("kind"), str) else "",
                "name": it.get("name") if isinstance(it.get("name"), str) else "",
                "version": it.get("version") if isinstance(it.get("version"), str) else "",
                "path": rel if isinstance(rel, str) else "",
                "status": status,
            }
            if cur_sha is not None:
                rec["current_sha256"] = cur_sha
            if cur_bytes is not None:
                rec["current_bytes"] = cur_bytes
            sc_items.append(rec)
    valid_n = sum(1 for s in scanned if not s["issues"])
    invalid_n = len(scanned) - valid_n
    n_items = sum(len(s["doc"]["items"]) for s in scanned if isinstance(s["doc"], dict) and isinstance(s["doc"].get("items"), list))
    n_issues = sum(len(s["issues"]) for s in scanned) + len(orphan_issues)
    state = "valid" if invalid_n == 0 and not orphan_issues else "invalid"
    out: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": scope, "root": rt.as_posix(),
        "verified": state == "valid", "state": state,
        "counts": {"archives": len(scanned), "valid": valid_n, "invalid": invalid_n,
                   "items": n_items, "issues": n_issues},
        "items": items,
        "source_check": {"items": sc_items, "same": sum(1 for r in sc_items if r["status"] == "same"),
                         "changed": sum(1 for r in sc_items if r["status"] == "changed"),
                         "missing": sum(1 for r in sc_items if r["status"] == "missing")},
        "verify_digest": "",
    }
    if scoped and scanned[0].get("signature_check") is not None:
        out["signature_check"] = scanned[0]["signature_check"]
    out["verify_digest"] = _result_digest(out, "verify_digest")
    return out


def failure_code(doc: dict) -> str | None:
    if isinstance(doc, dict) and doc.get("state") == "invalid":
        return "NF-PAR-003"
    return None


def first_problem(doc: dict) -> str:
    for e in doc.get("items", []):
        if e.get("issues"):
            return e["issues"][0]["message"]
    return "校验未通过"


# --------------------------------------------------------------------------- human renderers
def render_create(res: dict) -> str:
    arch = res["archive"]
    lines = [
        "长期复现档案 " + res["id"] + " action=" + res["action"] + " changed=" + ("true" if res["changed"] else "false"),
        "archive_digest=" + res["archive_digest"] + " archive_path=" + res["archive_path"],
        "created_at=" + arch["created_at"] + " by=" + arch["by"]
        + (" title=" + arch["title"] if isinstance(arch.get("title"), str) else ""),
        "items=" + str(arch["counts"]["items"]) + " bytes=" + str(arch["counts"]["bytes"]),
    ]
    for it in arch["items"]:
        lines.append("- " + it["id"] + " " + it["kind"] + "/" + it["name"] + "@" + it["version"]
                     + " path=" + str(it.get("path", "?")) + " sha256=" + it["sha256"]
                     + " bytes=" + str(it["bytes"]) + " captured_at=" + str(it.get("captured_at", "?"))
                     + " blob=" + it["blob"])
    if res["duplicates"]:
        lines.append("已存在同版本同字节（幂等，不重写）：")
        for d in res["duplicates"]:
            lines.append("- " + d["kind"] + "/" + d["name"] + "@" + d["version"] + " sha256=" + d["sha256"]
                         + " archive=" + d["archive_id"] + " item=" + d["item_id"])
    if not res["changed"]:
        lines.append("未写入新档案：同 kind/name/version 同字节已归档（幂等 changed=false）")
    lines.append("result_digest=" + res["result_digest"])
    return NL.join(lines)


def render_show(res: dict) -> str:
    return res["human"] + NL + "show_digest=" + res["show_digest"]


def render_open(res: dict) -> str:
    item = res["item"]
    lines = [
        "打开长期复现档案 " + res["archive_id"] + " item=" + item["id"] + " (" + item["kind"] + "/" + item["name"] + "@" + item["version"] + ")",
        "archive_path=" + res["archive_path"] + " archive_digest=" + res["archive_digest"],
        "sha256=" + res["sha256"] + " bytes=" + str(res["bytes"]) + " encoding=" + res["encoding"]
        + " blob=" + res["blob"],
        "----- 归档内容开始 -----",
    ]
    if res["encoding"] == "utf-8":
        lines.append(res["text"].rstrip(NL))
    else:
        lines.append("[binary " + str(res["bytes"]) + " bytes; 未解码为文本]")
    lines.append("----- 归档内容结束 -----")
    lines.append("open_digest=" + res["open_digest"])
    return NL.join(lines)


def render_list(res: dict) -> str:
    c = res["counts"]
    lines = ["长期复现档案清单 archives=" + str(c["archives"]) + " valid=" + str(c["valid"])
             + " invalid=" + str(c["invalid"]) + " items=" + str(c["items"]) + " bytes=" + str(c["bytes"]) ]
    for r in res["archives"]:
        lines.append("- " + (r["id"] or "?") + " state=" + r["state"] + " created_at=" + str(r.get("created_at", "?"))
                     + " by=" + str(r.get("by", "?")) + " items=" + str(r["items"]) + " bytes=" + str(r["bytes"])
                     + " path=" + r["archive_path"]
                     + ((" title=" + r["title"]) if isinstance(r.get("title"), str) else "")
                     + ((" issues=" + ",".join(r["issue_codes"])) if r["issue_codes"] else ""))
    lines.append("list_digest=" + res["list_digest"])
    return NL.join(lines)


def render_lookup(res: dict) -> str:
    q = res["query"]
    lines = ["长期复现档案查找 kind=" + q["kind"] + " name=" + str(q.get("name", "*")) + " version=" + str(q.get("version", "*"))
             + " found=" + ("true" if res["found"] else "false")]
    if res["found"]:
        a = res["archive"]
        it = res["item"]
        lines.append("archive=" + a["id"] + " path=" + a["archive_path"] + " archive_digest=" + a["archive_digest"])
        lines.append("item=" + it["id"] + " " + it["kind"] + "/" + it["name"] + "@" + it["version"]
                     + " sha256=" + it["sha256"] + " bytes=" + str(it["bytes"]) + " blob=" + it["blob"]
                     + ((" path=" + it["path"]) if isinstance(it.get("path"), str) else ""))
    else:
        lines.append("reason=" + str(res.get("reason", "?")))
        lines.append("available_versions=" + (", ".join(res["available_versions"]) if res["available_versions"] else "-"))
        lines.append("available_kinds=" + (", ".join(res["available_kinds"]) if res["available_kinds"] else "-"))
        lines.append("available_names=" + (", ".join(res["available_names"]) if res["available_names"] else "-"))
    if res["available"]:
        lines.append("可用的已归档条目（available_total=" + str(res["available_total"]) + "）：")
        for a in res["available"]:
            lines.append("- " + a["kind"] + "/" + a["name"] + "@" + a["version"] + " sha256=" + a["sha256"]
                         + " archive=" + a["archive_id"] + " item=" + a["item_id"])
    if res["invalid_archives"]:
        lines.append("未参与查找的损坏档案（需 verify 定位）：")
        for r in res["invalid_archives"]:
            lines.append("- " + r["archive_path"] + " issues=" + ",".join(r["issue_codes"]))
    lines.append("lookup_digest=" + res["lookup_digest"])
    return NL.join(lines)


def render_verify(res: dict) -> str:
    c = res["counts"]
    lines = [
        "长期复现档案校验 scope=" + res["scope"]["kind"] + " verified=" + ("true" if res["verified"] else "false") + " state=" + res["state"],
        "archives=" + str(c["archives"]) + " valid=" + str(c["valid"]) + " invalid=" + str(c["invalid"])
        + " items=" + str(c["items"]) + " issues=" + str(c["issues"]),
    ]
    for e in res["items"]:
        lines.append("- [" + e["kind"] + "] " + (e["id"] or "?") + " state=" + e["state"] + " path=" + e["path"])
        for i in e["issues"]:
            lines.append("  ! " + i["code"] + " (" + i["kind"] + ") " + i.get("path", "/") + " " + i["message"])
    sc = res["source_check"]
    lines.append("source_check same=" + str(sc["same"]) + " changed=" + str(sc["changed"]) + " missing=" + str(sc["missing"])
                 + "（仅供参考：现源漂移不影响已归档旧字节可用）")
    for r in sc["items"]:
        if r["status"] != "same":
            lines.append("  ~ 现源 " + r["status"] + " " + r["kind"] + "/" + r["name"] + "@" + r["version"] + " path=" + r["path"])
    lines.append("verify_digest=" + res["verify_digest"])
    return NL.join(lines)
