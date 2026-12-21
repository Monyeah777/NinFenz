"""多文件事务（staging + 持久化 journal + 提交/回滚/崩溃恢复/幂等），与跨进程文件锁结合。

性质（诚实边界）：
- 每个目标文件用「同目录临时文件 + fsync + os.replace」原子替换，因此单文件不会写一半；
  多文件之间不是真正 ACID/线性一致：崩溃或读者可能看到部分已替换的中间态。
- 提交前先把所有新内容写到 staging/，旧内容备份到 backups/，并把 journal 原子写成 prepared；
  再把 journal 写成 committing，之后逐个 apply；全部目标校验通过才标记 committed。
- 普通异常/故障注入（非进程硬杀）在 committing 阶段会立即回滚所有目标并标记 rolled_back；
- 进程硬崩（os._exit）后 recover_transactions()/下一次 commit 自动恢复：
    * prepared：尚未 apply 任何目标 → 标记 aborted，目标不动；
    * committing：staged blobs 完整 → 幂等续做（roll-forward）并标记 committed；
      blobs 缺失/损坏 → 用 backups 回滚所有目标（rollback）并标记 rolled_back；
    * committed/rolled_back/aborted：已定局，只清理工作目录，重复 recover 无副作用（幂等）。
- 同一 txid 重复 commit（含进程重启后用同一 txid）若已 committed 且目标现状与提交结果一致，
  返回同一 receipt（replayed=True）且零写入；txid 被不同内容复用则冲突拒绝。
- 事务全程持有 journal_root/txn.lock（nf-file-lock/1）；恢复与提交在同一锁下串行。
- 只动 staged 的目标路径；拒绝绝对路径/.. 越界/落在 journal_root 内/重复目标；无关文件不读写。
- journal 是崩溃恢复用本地状态，不是防恶意篡改的安全日志（需防篡改请对 receipt 使用 ed25519_sign 旁路签名）。
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .canonical import CanonicalError, canonical_bytes, loads_strict, sha256_hex
from .file_lock import FileLock, LockNotHeld

TXN_FORMAT = "nf-txn-journal/1"
RECEIPT_FORMAT = "nf-txn-receipt/1"
STATES = ("prepared", "committing", "committed", "rolled_back", "aborted")
_TXID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ANY = object()
_JOURNAL_REQUIRED = frozenset({"format", "txid", "state", "base_dir", "created_at", "updated_at", "entries"})
_JOURNAL_ALLOWED = _JOURNAL_REQUIRED | {"finished_at", "error"}
_ENTRY_KEYS = frozenset({
    "path", "action", "before_exists", "before_sha256", "before_size", "before_mode",
    "after_sha256", "after_size", "blob", "backup",
})


class TxnError(RuntimeError):
    """事务参数/提交/恢复失败。"""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _prune_empty_parents(start: Path, stop: Path) -> None:
    """回滚删除新建目标后，把因此变空的新建父目录逐级移除（不越过 base_dir，不删非空目录）。"""
    base_res = Path(stop).resolve()
    cur = Path(start).resolve()
    while cur != base_res:
        try:
            cur.relative_to(base_res)
        except ValueError:
            break
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def _write_atomic(path: Path, data: bytes, mode: int = 0o644) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".nf-txn-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    finally:
        if fd >= 0:  # pragma: no cover
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _validate_rel(rel: Any) -> str:
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise TxnError("目标相对路径非法")
    p = Path(rel)
    if p.is_absolute() or p.drive or p.root:
        raise TxnError(f"目标必须是相对路径: {rel!r}")
    if any(part == ".." for part in p.parts):
        raise TxnError(f"目标路径不得包含 ..: {rel!r}")
    if not p.parts:
        raise TxnError("目标相对路径为空")
    return Path(*p.parts).as_posix()


def _resolve_under(base: str | Path, rel: Any) -> Path:
    rel_posix = _validate_rel(rel)
    base_res = Path(base).resolve()
    full = (base_res / rel_posix).resolve()
    try:
        full.relative_to(base_res)
    except ValueError as exc:
        raise TxnError(f"路径越出允许根目录: {rel!r}") from exc
    if full == base_res:
        raise TxnError("目标不能是根目录本身")
    return full


def _normalize_stage_target(base_dir: Path, journal_root: Path, target: Any) -> tuple[str, Path]:
    if not isinstance(target, (str, Path)):
        raise TxnError("目标路径必须是 str 或 Path")
    p = Path(target)
    if p.is_absolute() or p.drive or p.root:
        raise TxnError(f"目标必须是 base_dir 下的相对路径: {target!r}")
    rel = _validate_rel(p.as_posix())
    base = Path(base_dir).resolve()
    full = (base / rel).resolve()
    try:
        rel_resolved = full.relative_to(base)
    except ValueError as exc:
        raise TxnError(f"目标越出 base_dir: {target!r}") from exc
    jr = Path(journal_root).resolve()
    if full == jr or full.is_relative_to(jr):
        raise TxnError(f"目标不得落在事务日志目录内: {target!r}")
    if jr.is_relative_to(full):
        raise TxnError(f"目标不得是事务日志目录的祖先: {target!r}")
    if full.exists() and full.is_dir():
        raise TxnError(f"目标当前是目录而非文件: {target!r}")
    return rel_resolved.as_posix(), full


def _journal_path(journal_root: Path, txid: str) -> Path:
    return Path(journal_root) / "journals" / (txid + ".json")


def _cleanup_workdirs(journal_root: Path, txid: str) -> None:
    for sub in ("staged", "backups"):
        target = Path(journal_root) / sub / txid
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)


def _validate_journal(journal: Any, journal_root: Path, txid: str) -> dict:
    if not isinstance(journal, dict):
        raise TxnError("journal 不是对象")
    keys = set(journal.keys())
    if not _JOURNAL_REQUIRED <= keys <= _JOURNAL_ALLOWED:
        raise TxnError("journal 字段不合法")
    if journal["format"] != TXN_FORMAT:
        raise TxnError("journal format 不支持")
    if journal["txid"] != txid or not _TXID_RE.fullmatch(txid):
        raise TxnError("journal txid 不合法")
    if journal["state"] not in STATES:
        raise TxnError(f"journal state 未知: {journal['state']!r}")
    if not isinstance(journal["base_dir"], str) or not Path(journal["base_dir"]).is_absolute():
        raise TxnError("journal base_dir 必须是绝对路径")
    for key in ("created_at", "updated_at"):
        value = journal[key]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise TxnError(f"journal {key} 非法")
    if "finished_at" in journal:
        value = journal["finished_at"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise TxnError("journal finished_at 非法")
    if "error" in journal and not isinstance(journal["error"], str):
        raise TxnError("journal error 必须是字符串")
    entries = journal["entries"]
    if not isinstance(entries, list) or not entries:
        raise TxnError("journal entries 必须是非空列表")
    seen: set[str] = set()
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry.keys()) != _ENTRY_KEYS:
            raise TxnError(f"journal entry {idx} 字段不合法")
        rel = entry["path"]
        _resolve_under(journal["base_dir"], rel)
        norm = os.path.normcase(rel)
        if norm in seen:
            raise TxnError("journal 含重复目标")
        seen.add(norm)
        action = entry["action"]
        if action not in ("write", "delete"):
            raise TxnError("journal entry action 非法")
        before_exists = entry["before_exists"]
        if not isinstance(before_exists, bool):
            raise TxnError("journal entry before_exists 非法")
        if before_exists:
            if not isinstance(entry["before_sha256"], str) or not _HEX64.fullmatch(entry["before_sha256"]):
                raise TxnError("journal entry before_sha256 非法")
            for key in ("before_size", "before_mode"):
                val = entry[key]
                if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                    raise TxnError(f"journal entry {key} 非法")
            expected_backup = f"backups/{txid}/{idx}.bak"
            if entry["backup"] != expected_backup:
                raise TxnError("journal entry backup 路径不合法")
            _resolve_under(journal_root, entry["backup"])
        else:
            if entry["before_sha256"] is not None or entry["before_size"] is not None or entry["before_mode"] is not None:
                raise TxnError("journal entry before_* 与 before_exists=false 不一致")
            if entry["backup"] is not None:
                raise TxnError("journal entry 不存在旧文件时 backup 必须为空")
        if action == "write":
            if not isinstance(entry["after_sha256"], str) or not _HEX64.fullmatch(entry["after_sha256"]):
                raise TxnError("journal entry after_sha256 非法")
            if not isinstance(entry["after_size"], int) or isinstance(entry["after_size"], bool) or entry["after_size"] < 0:
                raise TxnError("journal entry after_size 非法")
            expected_blob = f"staged/{txid}/{idx}.bin"
            if entry["blob"] != expected_blob:
                raise TxnError("journal entry blob 路径不合法")
            _resolve_under(journal_root, entry["blob"])
        else:
            if entry["after_sha256"] is not None or entry["after_size"] is not None or entry["blob"] is not None:
                raise TxnError("delete entry 的 after_* / blob 必须为空")
    return journal


def _load_journal(journal_root: Path, txid: str) -> dict:
    if not _TXID_RE.fullmatch(txid):
        raise TxnError(f"journal 文件名不是合法 txid: {txid!r}")
    path = _journal_path(journal_root, txid)
    try:
        obj = loads_strict(path.read_bytes())
    except FileNotFoundError as exc:
        raise TxnError(f"journal 不存在: {path}") from exc
    except Exception as exc:
        raise TxnError(f"journal 解析失败: {path}: {exc}") from exc
    return _validate_journal(obj, journal_root, txid)


def _save_journal(journal_root: Path, journal: dict) -> None:
    journal["updated_at"] = _now_ms()
    _write_atomic(_journal_path(journal_root, journal["txid"]), canonical_bytes(journal), 0o600)


def _entry_target(journal: dict, entry: dict) -> Path:
    return _resolve_under(journal["base_dir"], entry["path"])


def _matches_after(entry: dict, target: Path) -> bool:
    try:
        if entry["action"] == "delete":
            return not target.exists() and not target.is_symlink()
        if not target.is_file():
            return False
        return sha256_hex(target.read_bytes()) == entry["after_sha256"] and target.stat().st_size == entry["after_size"]
    except OSError:
        return False


def _matches_before(entry: dict, target: Path) -> bool:
    try:
        if not entry["before_exists"]:
            return not target.exists() and not target.is_symlink()
        if not target.is_file():
            return False
        return sha256_hex(target.read_bytes()) == entry["before_sha256"] and target.stat().st_size == entry["before_size"]
    except OSError:
        return False


def _read_blob(journal_root: Path, entry: dict) -> bytes:
    if entry["blob"] is None:
        raise TxnError("entry 没有 staged blob")
    blob_path = _resolve_under(journal_root, entry["blob"])
    try:
        data = blob_path.read_bytes()
    except FileNotFoundError as exc:
        raise TxnError(f"staged blob 缺失: {entry['blob']}") from exc
    if sha256_hex(data) != entry["after_sha256"] or len(data) != entry["after_size"]:
        raise TxnError(f"staged blob 摘要/长度不匹配: {entry['blob']}")
    return data


def _backup_data(journal_root: Path, entry: dict) -> bytes:
    if entry["backup"] is None:
        raise TxnError("entry 没有 backup")
    path = _resolve_under(journal_root, entry["backup"])
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise TxnError(f"backup 缺失: {entry['backup']}") from exc
    if sha256_hex(data) != entry["before_sha256"] or len(data) != entry["before_size"]:
        raise TxnError(f"backup 摘要/长度不匹配: {entry['backup']}")
    return data


def _apply_entry(journal_root: Path, journal: dict, entry: dict) -> None:
    target = _entry_target(journal, entry)
    if entry["action"] == "delete":
        if target.exists() and target.is_dir():
            raise TxnError(f"目标是目录，拒删: {entry['path']}")
        try:
            target.unlink()
        except FileNotFoundError:
            pass
    else:
        data = _read_blob(journal_root, entry)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = entry["before_mode"] if entry["before_exists"] and entry["before_mode"] is not None else 0o644
        _write_atomic(target, data, mode)
    _fsync_dir(target.parent)


def _restore_entry(journal_root: Path, journal: dict, entry: dict) -> None:
    target = _entry_target(journal, entry)
    if _matches_before(entry, target):
        return
    if entry["before_exists"]:
        data = _backup_data(journal_root, entry)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = entry["before_mode"] if entry["before_mode"] is not None else 0o644
        _write_atomic(target, data, mode)
    else:
        if target.exists() and target.is_dir():
            raise TxnError(f"回滚目标是目录，拒绝删除: {entry['path']}")
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        _prune_empty_parents(target.parent, Path(journal["base_dir"]))
    _fsync_dir(target.parent)


def _receipt(journal: dict, *, recovered: bool = False) -> dict:
    return {
        "format": RECEIPT_FORMAT,
        "txid": journal["txid"],
        "state": journal["state"],
        "base_dir": journal["base_dir"],
        "created_at": journal["created_at"],
        "finished_at": journal.get("finished_at"),
        "recovered": bool(recovered),
        "replayed": False,
        "files": [
            {
                "path": e["path"],
                "action": e["action"],
                "existed_before": e["before_exists"],
                "sha256_before": e["before_sha256"],
                "sha256_after": e["after_sha256"],
                "size_after": e["after_size"],
            }
            for e in journal["entries"]
        ],
    }


def _recover_one_locked(journal_root: Path, journal: dict, *, failpoint: Callable[[str], None] | None = None) -> dict | None:
    txid = journal["txid"]
    state = journal["state"]
    if state in ("committed", "rolled_back", "aborted"):
        _cleanup_workdirs(journal_root, txid)
        return None
    if state == "prepared":
        journal["state"] = "aborted"
        journal["finished_at"] = _now_ms()
        journal["error"] = "recovered prepared journal: no target was modified"
        _save_journal(journal_root, journal)
        _cleanup_workdirs(journal_root, txid)
        return _receipt(journal, recovered=True)
    # state == committing
    can_roll_forward = True
    try:
        for e in journal["entries"]:
            if e["action"] == "write":
                _read_blob(journal_root, e)
            if e["before_exists"]:
                _backup_data(journal_root, e)
    except (TxnError, OSError):
        can_roll_forward = False
    if can_roll_forward:
        for idx, e in enumerate(journal["entries"]):
            _apply_entry(journal_root, journal, e)
            if failpoint is not None:
                failpoint(f"recover_after_apply:{idx}")
        for e in journal["entries"]:
            if not _matches_after(e, _entry_target(journal, e)):
                raise TxnError(f"恢复续做后校验失败: {e['path']}")
        journal["state"] = "committed"
        journal["finished_at"] = _now_ms()
        _save_journal(journal_root, journal)
        _cleanup_workdirs(journal_root, txid)
        return _receipt(journal, recovered=True)
    # staged blobs/backups incomplete: restore every target from before snapshots (idempotent)
    for idx, e in enumerate(journal["entries"]):
        _restore_entry(journal_root, journal, e)
        if failpoint is not None:
            failpoint(f"recover_after_restore:{idx}")
    for e in journal["entries"]:
        if not _matches_before(e, _entry_target(journal, e)):
            raise TxnError(f"恢复回滚后校验失败: {e['path']}")
    journal["state"] = "rolled_back"
    journal["finished_at"] = _now_ms()
    journal["error"] = "recovered committing journal: staged blobs unavailable; restored backups"
    _save_journal(journal_root, journal)
    _cleanup_workdirs(journal_root, txid)
    return _receipt(journal, recovered=True)


def _recover_all_locked(journal_root: Path, *, failpoint: Callable[[str], None] | None = None) -> list[dict]:
    jdir = Path(journal_root) / "journals"
    if not jdir.exists():
        return []
    receipts: list[dict] = []
    for path in sorted(jdir.glob("*.json")):
        journal = _load_journal(journal_root, path.stem)
        receipt = _recover_one_locked(journal_root, journal, failpoint=failpoint)
        if receipt is not None:
            receipts.append(receipt)
    return receipts


def recover_transactions(journal_root: Any, *, lock_timeout: float = 15.0, lease: float = 120.0,
                         failpoint: Callable[[str], None] | None = None) -> list[dict]:
    """恢复 journal_root 下所有未定局事务（prepared/committing）；已定局事务不动。"""
    jr = Path(journal_root).resolve()
    jr.mkdir(parents=True, exist_ok=True)
    with FileLock(jr / "txn.lock", timeout=lock_timeout, lease=lease):
        return _recover_all_locked(jr, failpoint=failpoint)


def list_transactions(journal_root: Any) -> list[dict]:
    """只读列出 journal 状态摘要（不恢复、不加锁）。"""
    jr = Path(journal_root).resolve()
    jdir = jr / "journals"
    result: list[dict] = []
    if not jdir.exists():
        return result
    for path in sorted(jdir.glob("*.json")):
        try:
            journal = _load_journal(jr, path.stem)
        except TxnError as exc:
            result.append({"txid": path.stem, "state": "invalid", "error": str(exc)})
            continue
        result.append({
            "txid": journal["txid"],
            "state": journal["state"],
            "files": [e["path"] for e in journal["entries"]],
            "updated_at": journal["updated_at"],
            "finished_at": journal.get("finished_at"),
        })
    return result


def _call_failpoint(failpoint: Callable[[str], None] | None, stage: str) -> None:
    if failpoint is not None:
        failpoint(stage)


class FileTransaction:
    """多文件事务构建器：stage() 多次 → commit() 一次。"""

    def __init__(self, base_dir: Any, *, journal_root: Any = None, lock_timeout: float = 15.0,
                 lease: float = 120.0, txid: str | None = None) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.journal_root = Path(journal_root).resolve() if journal_root is not None else (self.base_dir / ".nf-txn")
        self.journal_root.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.journal_root / "txn.lock"
        self.lock_timeout = float(lock_timeout)
        self.lease = float(lease)
        if txid is not None and (not isinstance(txid, str) or not _TXID_RE.fullmatch(txid)):
            raise TxnError("txid 非法（字母数字开头，仅字母数字/_/-，最长 64）")
        self.txid: str | None = txid
        self._staged: list[dict] = []
        self._staged_keys: set[str] = set()
        self._committed_receipt: dict | None = None

    def stage(self, target: Any, content: bytes | str | None, *, expected_sha256: Any = _ANY) -> "FileTransaction":
        """加入一个目标的写入（bytes/str）或删除（None）。

        expected_sha256：_ANY=不设前置条件；None=要求目标当前不存在；64 位 hex=要求当前内容摘要一致。
        同一事务重复 stage 同一目标拒绝。
        """
        if self._committed_receipt is not None:
            raise TxnError("事务已提交，不能继续 stage")
        rel, full = _normalize_stage_target(self.base_dir, self.journal_root, target)
        key = os.path.normcase(str(full))
        if key in self._staged_keys:
            raise TxnError(f"同一事务重复 stage 同一目标: {rel}")
        if content is None:
            action = "delete"
            raw: bytes | None = None
            after_sha: str | None = None
            after_size: int | None = None
        else:
            if isinstance(content, str):
                raw = content.encode("utf-8")
            elif isinstance(content, (bytes, bytearray)):
                raw = bytes(content)
            else:
                raise TxnError("content 必须是 bytes、str 或 None（删除）")
            action = "write"
            after_sha = sha256_hex(raw)
            after_size = len(raw)
        if expected_sha256 is not _ANY:
            if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not _HEX64.fullmatch(expected_sha256)):
                raise TxnError("expected_sha256 必须是 None 或 64 位小写十六进制")
        self._staged.append({
            "rel": rel,
            "full": full,
            "action": action,
            "content": raw,
            "after_sha256": after_sha,
            "after_size": after_size,
            "expected": expected_sha256,
        })
        self._staged_keys.add(key)
        return self

    def rollback(self) -> None:
        """丢弃尚未提交的内存 staging（无持久副作用）；已提交事务不可用此撤销。"""
        if self._committed_receipt is not None:
            raise TxnError("事务已提交，rollback() 只能丢弃未提交 staging")
        self._staged.clear()
        self._staged_keys.clear()

    def _staged_matches_journal(self, journal: dict) -> bool:
        if os.path.normcase(str(Path(journal["base_dir"]).resolve())) != os.path.normcase(str(self.base_dir)):
            return False
        if len(journal["entries"]) != len(self._staged):
            return False
        existing = {os.path.normcase(e["path"]): e for e in journal["entries"]}
        for st in self._staged:
            entry = existing.get(os.path.normcase(st["rel"]))
            if entry is None:
                return False
            if entry["action"] != st["action"] or entry["after_sha256"] != st["after_sha256"]:
                return False
            if entry["after_size"] != st["after_size"]:
                return False
        return True

    def _rollback_locked(self, lock: FileLock, journal: dict, exc: BaseException) -> None:
        lock.renew()
        for entry in journal["entries"]:
            _restore_entry(self.journal_root, journal, entry)
        for entry in journal["entries"]:
            if not _matches_before(entry, _entry_target(journal, entry)):
                raise TxnError(f"回滚后校验失败: {entry['path']}")
        journal["state"] = "rolled_back"
        journal["finished_at"] = _now_ms()
        journal["error"] = (type(exc).__name__ + ": " + str(exc))[:400]
        _save_journal(self.journal_root, journal)

    def commit(self, *, failpoint: Callable[[str], None] | None = None) -> dict:
        """执行事务并返回 receipt；故障注入异常会触发立即回滚，硬崩后由 recover 恢复。"""
        if self._committed_receipt is not None:
            return copy.deepcopy(self._committed_receipt)
        if not self._staged:
            raise TxnError("没有 staged 变更，拒绝空事务提交")
        jr = self.journal_root
        with FileLock(self.lock_path, timeout=self.lock_timeout, lease=self.lease) as lock:
            # 先把遗留的未定局事务恢复掉，保持 journal 干净
            _recover_all_locked(jr)
            txid = self.txid or uuid.uuid4().hex
            if not _TXID_RE.fullmatch(txid):
                raise TxnError("txid 非法")
            self.txid = txid
            jpath = _journal_path(jr, txid)
            if jpath.exists():
                existing = _load_journal(jr, txid)
                if existing["state"] == "committed":
                    if not self._staged_matches_journal(existing):
                        raise TxnError("txid 已用于不同内容的已提交事务（幂等冲突拒绝）")
                    for e in existing["entries"]:
                        if not _matches_after(e, _entry_target(existing, e)):
                            raise TxnError(f"txid 已提交但目标现状与提交结果不符: {e['path']}")
                    receipt = _receipt(existing)
                    receipt["replayed"] = True
                    self._committed_receipt = copy.deepcopy(receipt)
                    return receipt
                if existing["state"] not in ("aborted", "rolled_back"):
                    raise TxnError(f"txid 已存在且 state={existing['state']}，拒绝复用")
                _cleanup_workdirs(jr, txid)
            # 1) 采样 before 状态并验证前置条件
            entries: list[dict] = []
            before_datas: list[bytes | None] = []
            for idx, st in enumerate(self._staged):
                full: Path = st["full"]
                rel: str = st["rel"]
                exists = full.exists()
                if exists and full.is_dir():
                    raise TxnError(f"目标当前是目录: {rel}")
                before_bytes = full.read_bytes() if exists else None
                before_sha = sha256_hex(before_bytes) if before_bytes is not None else None
                before_mode = stat.S_IMODE(full.stat().st_mode) if exists else None
                expected = st["expected"]
                if expected is not _ANY:
                    if expected is None and exists:
                        raise TxnError(f"前置条件失败：期望目标不存在: {rel}")
                    if expected is not None and (not exists or before_sha != expected):
                        raise TxnError(f"前置条件失败：{rel} 当前内容摘要不匹配 expected_sha256")
                entries.append({
                    "path": rel,
                    "action": st["action"],
                    "before_exists": bool(exists),
                    "before_sha256": before_sha,
                    "before_size": len(before_bytes) if before_bytes is not None else None,
                    "before_mode": before_mode,
                    "after_sha256": st["after_sha256"],
                    "after_size": st["after_size"],
                    "blob": f"staged/{txid}/{idx}.bin" if st["action"] == "write" else None,
                    "backup": f"backups/{txid}/{idx}.bak" if exists else None,
                })
                before_datas.append(before_bytes)
            # 2) 写 staging blobs 与 backups（fsync），再原子写 prepared journal
            for idx, st in enumerate(self._staged):
                e = entries[idx]
                if e["blob"] is not None:
                    _write_atomic(_resolve_under(jr, e["blob"]), st["content"], 0o600)
                if e["backup"] is not None:
                    _write_atomic(_resolve_under(jr, e["backup"]), before_datas[idx], 0o600)
            now = _now_ms()
            journal: dict = {
                "format": TXN_FORMAT,
                "txid": txid,
                "state": "prepared",
                "base_dir": str(self.base_dir),
                "created_at": now,
                "updated_at": now,
                "entries": entries,
            }
            _save_journal(jr, journal)
            try:
                _call_failpoint(failpoint, "prepared")
                journal["state"] = "committing"
                _save_journal(jr, journal)
                _call_failpoint(failpoint, "before_apply")
                for idx, e in enumerate(entries):
                    lock.renew()
                    _apply_entry(jr, journal, e)
                    _call_failpoint(failpoint, f"after_apply:{idx}")
                lock.renew()
                for e in entries:
                    if not _matches_after(e, _entry_target(journal, e)):
                        raise TxnError(f"提交后校验失败: {e['path']}")
                journal["state"] = "committed"
                journal["finished_at"] = _now_ms()
                _save_journal(jr, journal)
                _call_failpoint(failpoint, "committed")
            except LockNotHeld:
                raise
            except BaseException as exc:
                if journal["state"] == "committed":
                    raise
                try:
                    self._rollback_locked(lock, journal, exc)
                    _cleanup_workdirs(jr, txid)
                except LockNotHeld:
                    raise
                except BaseException as rb_exc:
                    raise TxnError(
                        f"提交失败且立即回滚失败；journal 留在 committing 供恢复: {rb_exc}"
                    ) from exc
                raise
            _cleanup_workdirs(jr, txid)
            receipt = _receipt(journal)
            self._committed_receipt = copy.deepcopy(receipt)
            return receipt
