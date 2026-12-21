"""V7-24 跨文档共享块（nf-shared-block/1 + use registry + notifications，纯 Python CLI/模块）。

共享库块（id/title/body/revision/digest/history/versions）可被多个文档/实单以 use 引用：
每个 use 绑定 id、target{kind document|order,id,path,pointer}（登记时真实解析目标文件/定位并记 target_digest）、
mode latest|pinned（跟最新 / 锁版本 pinned_revision+pinned_digest）、created_by/at、use_digest。
update 以 --confirm (+ 可选 --revision 乐观锁) 追加新 revision，旧版本文件/history 保留；latest use 解析到新版本，
pinned use 仍解析旧版本（pinned 目标内容不变）；refs 列出全部引用方（doc/order/mode/当前解析 revision）；
notify 按显式 --confirm 生成不可变通知事件（记录受影响 latest uses old->new、pinned unaffected、at/by/reason/registry_digest），
同 (block, new_revision, registry_digest) 幂等；通知不改目标文档/订单任何字节。verify 全量/按对象 fail-closed：
存储被改/非 canonical/摘要链不符/target 定位被改→NF-SB-006；target 文件字节已变→NF-SB-003(stale)；
update --revision 不符或 notify --revision 非当前→NF-SB-005；verify --current 发现当前 revision 的新 latest 引用尚无通知→NF-SB-007。
"""
from __future__ import annotations

import functools
import json
import os
import re
import stat as _stat
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError
from .file_lock import FileLock, LockError, LockTimeout
from .file_txn import FileTransaction, TxnError, recover_transactions

SCHEMA = "nf-shared-block/1"
USE_SCHEMA = "nf-shared-block-use/1"
NOTIFICATION_SCHEMA = "nf-shared-block-notification/1"
CREATE_SCHEMA = "nf-shared-block-create/1"
UPDATE_SCHEMA = "nf-shared-block-update/1"
SHOW_SCHEMA = "nf-shared-block-show/1"
LIST_SCHEMA = "nf-shared-block-list/1"
USE_CREATE_SCHEMA = "nf-shared-block-use-create/1"
REFS_SCHEMA = "nf-shared-block-refs/1"
RESOLVE_SCHEMA = "nf-shared-block-resolve/1"
NOTIFY_SCHEMA = "nf-shared-block-notify/1"
NOTIFICATIONS_SCHEMA = "nf-shared-block-notifications/1"
NOTIFICATION_SHOW_SCHEMA = "nf-shared-block-notification-show/1"
VERIFY_SCHEMA = "nf-shared-block-verify/1"

BLOCKS_DIR = "shared-blocks"
VERSIONS_DIR = "versions"
USES_DIR = "shared-block-uses"
NOTIFICATIONS_DIR = "shared-block-notifications"
TXN_DIR_NAME = ".nf-integrity-txn"
_txn_failpoint = None  # 仅测试/故障注入：callable(stage)，生产保持 None

MAX_TITLE = 120
MAX_BODY = 65536
MAX_LABEL = 80
MAX_REASON = 200
MAX_PATH = 240
MAX_POINTER = 200
MODES = ("latest", "pinned")
KINDS = ("document", "order")

BLOCK_ID_RE = re.compile(r"^sbl_[0-9a-f]{16}$")
USE_ID_RE = re.compile(r"^sbu_[0-9a-f]{16}$")
NOTIFICATION_ID_RE = re.compile(r"^sbn_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

BLOCK_KEYS = {"schema", "id", "title", "body", "revision", "digest", "history"}
HISTORY_KEYS = {"revision", "previous_digest", "by", "at", "changed", "reason"}
USE_KEYS = {"schema", "id", "block_id", "mode", "pinned_revision", "pinned_digest", "target", "target_digest",
            "created_by", "at", "use_digest"}
TARGET_KEYS = {"kind", "id", "path", "pointer"}
NOTIFICATION_KEYS = {"schema", "id", "block_id", "block_title", "new_revision", "new_digest", "previous_revision",
                     "previous_digest", "uses", "affected", "unaffected", "registry_digest", "at", "by", "reason",
                     "message", "notification_digest"}
NOTIFICATION_USE_KEYS = {"use_id", "use_digest", "mode", "pinned_revision", "target", "target_digest",
                         "old_revision", "old_digest", "new_revision", "new_digest", "affected", "action"}
ACTIONS = ("repointed", "unchanged_pinned", "already_current")

_FIX_INPUT = "按 nf shared-block --help 与 app/schema/shared-block/*.schema.json 修正输入；本次未写任何文件"
_FIX_TAMPER = "不要手改 shared-blocks/、shared-block-uses/、shared-block-notifications/ 下的文件；从可信副本恢复，或重新 create/update/use/notify"
_FIX_NEST = "检查 --root 与 id；nf shared-block list / notifications 查看已有对象"


# --------------------------------------------------------------------------- bounded validated-store cache
# 每个公开调用都会多次读取/校验同一批落盘文件（verify/refs/update/... 全量验 registry）。
# 这里按文件指纹缓存“已经通过 canonical/摘要/结构校验的原始字节”，命中时重新解析出独立对象，
# 不把可变 dict 共享给调用方；每次公开调用另有一个调用内作用域复用 lstat/scandir/派生结果。
# 只缓存校验通过的结果：指纹（类型/大小/修改时间/创建时间/文件索引）变化、文件增删、symlink、
# 非 canonical、摘要不符都会回落到原始读取路径重新校验；本模块写入成功后立刻失效对应条目；
# 缓存有上限且只在进程内存在，不写盘、不影响任何落盘字节或输出字段/错误码。
_MAX_CACHE_ENTRIES = 4096
_MAX_TARGET_ENTRIES = 1024
_CACHE_LOCK = threading.RLock()
_FILE_CACHE: "OrderedDict[str, tuple[tuple, bytes]]" = OrderedDict()
_USE_CACHE: "OrderedDict[str, tuple[tuple, bytes]]" = OrderedDict()
_VERSION_CACHE: "OrderedDict[str, tuple[tuple, bytes]]" = OrderedDict()
_NOTIFICATION_CACHE: "OrderedDict[str, tuple[tuple, bytes]]" = OrderedDict()
_TARGET_CACHE: "OrderedDict[tuple, tuple[tuple, Any]]" = OrderedDict()
_LOCAL = threading.local()


class _CallScope:
    __slots__ = ("stats", "dirs", "memo")

    def __init__(self) -> None:
        self.stats: dict[str, Any] = {}
        self.dirs: dict[str, list[tuple[str, Any]]] = {}
        self.memo: dict[Any, Any] = {}


def _scope_cur() -> "_CallScope | None":
    return getattr(_LOCAL, "scope", None)


class _store_scope:
    def __enter__(self) -> _CallScope:
        depth = getattr(_LOCAL, "depth", 0)
        if depth == 0:
            _LOCAL.scope = _CallScope()
        _LOCAL.depth = depth + 1
        return _LOCAL.scope

    def __exit__(self, *exc: Any) -> bool:
        _LOCAL.depth -= 1
        if _LOCAL.depth == 0:
            _LOCAL.scope = None
        return False


def _scoped(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _store_scope():
            return fn(*args, **kwargs)
    return wrapper


def _abs_key(path: Any) -> str:
    return os.path.abspath(os.fspath(path))


def _fp_of(st: os.stat_result) -> tuple:
    # Windows 的 DirEntry.stat() 不填 st_ino/st_dev（为 0），这里只用两边都稳定提供的字段。
    return (st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _get_stat(path: Any):
    """调用内复用的 os.lstat（symlink/缺失/非普通文件均如实返回或 None）。"""
    key = _abs_key(path)
    sc = _scope_cur()
    if sc is not None and key in sc.stats:
        return sc.stats[key]
    try:
        st = os.lstat(key)
    except OSError:
        st = None
    if sc is not None:
        sc.stats[key] = st
    return st


def _scan_entries(dir_path: Any) -> list[tuple[str, Any]]:
    """调用内复用的目录枚举：名字 + lstat 指纹（scandir 自带，不再逐文件 stat）。"""
    key = _abs_key(dir_path)
    sc = _scope_cur()
    if sc is not None and key in sc.dirs:
        return sc.dirs[key]
    out: list[tuple[str, Any]] = []
    with os.scandir(key) as it:
        for e in it:
            try:
                est = e.stat(follow_symlinks=False)
            except OSError:
                est = None
            out.append((e.name, est))
    out.sort(key=lambda t: t[0])
    if sc is not None:
        sc.dirs[key] = out
        for name, est in out:
            sc.stats[os.path.join(key, name)] = est
    return out


# 文件系统 mtime 是量化时钟（本机约 0.5ms 一跳，极端文件系统更粗）。缓存条目只有在“校验完成时刻”
# 晚于文件 mtime 足够久（> 跳窗口）后才可信：此后任何再次写入的 mtime 都必然不同于已缓存的 mtime，
# 于是同一时间跳内“读后立刻同长度篡改”也不会因为指纹相同而漏检（窗口内的条目每次重读重验，直到过窗）。
_FP_GRACE_NS = 50_000_000


def _resolved_root(root: Path) -> Path:
    sc = _scope_cur()
    key = ("resolved-root", _abs_key(root))
    if sc is not None and key in sc.memo:
        return sc.memo[key]
    resolved = Path(root).resolve()
    if sc is not None:
        sc.memo[key] = resolved
    return resolved


def _cache_take(cache: dict, key: Any, fp: tuple):
    with _CACHE_LOCK:
        ent = cache.get(key)
        if ent is not None and ent[0] == fp and ent[2]:
            cache.move_to_end(key)
            return ent[1]
    return None


def _cache_save(cache: dict, key: Any, fp: tuple, value: Any, *, limit: int = _MAX_CACHE_ENTRIES) -> None:
    trusted = (time.time_ns() - fp[2]) > _FP_GRACE_NS
    with _CACHE_LOCK:
        cache[key] = (fp, value, trusted)
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)


def _note_written(path: Any) -> None:
    key = _abs_key(path)
    with _CACHE_LOCK:
        for cache in (_FILE_CACHE, _USE_CACHE, _VERSION_CACHE, _NOTIFICATION_CACHE):
            cache.pop(key, None)
    sc = _scope_cur()
    if sc is not None:
        sc.stats.clear()
        sc.dirs.clear()
        sc.memo.clear()

def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix or _FIX_INPUT, path=path, result=result)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_title(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TITLE and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_body(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_BODY and bool(v.strip()) and "\x00" not in v


def _valid_reason(v: Any) -> bool:
    if v is None:
        return True
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-SB-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-15T03:00:00Z），实际 {at!r}", path="$.at")
    return at


def _by_arg(by: Any, default: str = "user") -> str:
    by = default if by is None else by
    if not _valid_label(by):
        _err("NF-SB-001", f"--by 非法（1..80 字符、首尾无空白、无控制符），实际 {by!r}", path="$.by")
    return by


def _reason_arg(reason: Any) -> str | None:
    if reason is None or reason == "":
        return None
    if not _valid_reason(reason):
        _err("NF-SB-001", f"--reason 非法（1..200 字符、首尾无空白、无控制符），实际 {reason!r}", path="$.reason")
    return reason


# --------------------------------------------------------------------------- ids

def block_id_for_title(title: str) -> str:
    return "sbl_" + digest({"kind": SCHEMA, "title": title})[:16]


def use_id_for(block_id: str, target: dict, mode: str, pinned_revision: int | None) -> str:
    return "sbu_" + digest({"kind": USE_SCHEMA, "block_id": block_id, "target": target, "mode": mode,
                            "pinned_revision": pinned_revision})[:16]


def notification_id_for(block_id: str, new_revision: int, registry_digest: str) -> str:
    return "sbn_" + digest({"kind": NOTIFICATION_SCHEMA, "block_id": block_id, "new_revision": new_revision,
                            "registry_digest": registry_digest})[:16]


# --------------------------------------------------------------------------- json / files

def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"重复键 {k!r}")
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError(f"不允许的 JSON 常量 {token}")


def _parse_json_input(text: str, *, what: str) -> Any:
    try:
        value = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-SB-001", f"{what} 不是合法 JSON: {exc}", result={"invalid_json": str(exc)})
    try:
        canonical_bytes(value)
    except Exception as exc:
        _err("NF-SB-001", f"{what} 含不可 canonical 的值（浮点/非法类型）: {exc}")
    return value


def read_input_json(source: str, *, what: str = "--file") -> Any:
    if not isinstance(source, str) or not source:
        _err("NF-SB-001", f"{what} 路径不能为空")
    if source == "-":
        import sys
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-SB-001", f"{what} 文件不存在: {raw}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-SB-001", f"{what} 读取失败: {exc}")
    return _parse_json_input(text, what=what)


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _write_new_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    _note_written(path)


# --------------------------------------------------------------------------- 跨进程锁 + 多文件事务（create/update）
def _txn_journal_root(root: Path) -> Path:
    """共享块事务 journal 放在 root 之外的兄弟隐藏目录（不进入 shared-block 状态/确定性快照）。"""
    rp = Path(root).resolve()
    if rp.parent == rp:
        return rp / TXN_DIR_NAME / "shared-block"
    key = sha256_hex(rp.as_posix().encode("utf-8"))[:24]
    return rp.parent / (".nf-shared-block-txn-" + key)


def _acquire_write_lock(root: Path) -> FileLock:
    lock = FileLock(_txn_journal_root(root) / "write.lock", timeout=30.0, lease=60.0)
    try:
        lock.acquire()
    except (LockTimeout, LockError) as exc:
        _err("NF-SB-006", f"shared-block 写入锁获取失败：{exc}", fix=_FIX_NEST, result={"lock_timeout": True})
    return lock


def _recover_write_txn(root: Path) -> list[dict]:
    jr = _txn_journal_root(root)
    if not (jr / "journals").exists():
        return []
    try:
        receipts = recover_transactions(jr, lock_timeout=30.0, lease=60.0)
    except (TxnError, LockError) as exc:
        _err("NF-SB-006", f"shared-block 事务恢复失败：{exc}", fix=_FIX_TAMPER, result={"txn_recover_failed": True})
    # 恢复完成后 journals 中只剩已定局记录；删除以避免长期累积拖慢后续恢复扫描
    try:
        for jp in (jr / "journals").glob("*.json"):
            jp.unlink(missing_ok=True)
    except OSError:
        pass
    return receipts


def _recover_if_pending(root: Path) -> None:
    """若存在未定局 journal（上次进程硬崩遗留），先加锁恢复并清掉作用域缓存；正常路径无 journal 时不建锁/零开销。"""
    jr = _txn_journal_root(root)
    jdir = jr / "journals"
    if not jdir.is_dir():
        return
    try:
        pending = any(jdir.iterdir())
    except OSError:
        pending = True
    if not pending:
        return
    lock = _acquire_write_lock(root)
    try:
        receipts = _recover_write_txn(root)
    finally:
        lock.release()
    if receipts:
        _note_written(jr)


def _write_files_txn(root: Path, files: list[tuple[Path, bytes]]) -> None:
    rootp = Path(root).resolve()
    jr = _txn_journal_root(root)
    tx = FileTransaction(rootp, journal_root=jr, lock_timeout=30.0, lease=60.0)
    written_paths: list[Path] = []
    for path, data in files:
        p = Path(path)
        try:
            rel = p.resolve().relative_to(rootp).as_posix()
        except ValueError as exc:  # pragma: no cover - 内部调用都在 root 下
            _err("NF-SB-006", f"事务目标越出 root：{p}", fix=_FIX_TAMPER)
        tx.stage(rel, data)
        written_paths.append(p)
    try:
        receipt = tx.commit(failpoint=_txn_failpoint)
    except (TxnError, LockError, LockTimeout) as exc:
        _err("NF-SB-006", f"shared-block 多文件事务提交失败：{exc}", fix=_FIX_TAMPER, result={"txn_failed": True})
    # 提交成功即清理已定局 journal（shared_block 不需要 txid 重放；避免 journal 累积使每次恢复扫描变慢）
    try:
        (jr / "journals" / (receipt["txid"] + ".json")).unlink(missing_ok=True)
    except OSError:
        pass
    for p in written_paths:
        _note_written(p)


def _read_stored_obj(path: Path, *, what: str) -> tuple[bytes, dict]:
    key = _abs_key(path)
    st = _get_stat(path)
    if st is None or _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
        _err("NF-SB-006", f"{what} 缺失或不是普通文件: {path.name}", fix=_FIX_TAMPER, result={"tamper": what})
    fp = _fp_of(st)
    cached = _cache_take(_FILE_CACHE, key, fp)
    if cached is not None:
        return cached, json.loads(cached)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-SB-006", f"{what} 读取失败: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        text = raw.decode("utf-8")
        rec = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        _err("NF-SB-006", f"{what} 不是合法 JSON: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        if canonical_bytes(rec) != raw:
            _err("NF-SB-006", f"{what} 不是 canonical JSON 字节（可能被重写/改动）", fix=_FIX_TAMPER,
                 result={"tamper": what})
    except AppError:
        raise
    except Exception as exc:
        _err("NF-SB-006", f"{what} 不可 canonical: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    if not isinstance(rec, dict):
        _err("NF-SB-006", f"{what} 必须是 JSON 对象", fix=_FIX_TAMPER, result={"tamper": what})
    _cache_save(_FILE_CACHE, key, fp, raw)
    return raw, rec


# --------------------------------------------------------------------------- target locator

def _valid_rel_path(p: Any) -> bool:
    if not isinstance(p, str) or not (1 <= len(p) <= MAX_PATH) or p != p.strip():
        return False
    if "\\" in p or ":" in p or p.startswith("/") or any(ch in p for ch in "\r\n\t\x00"):
        return False
    parts = p.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _validate_target_shape(target: Any, *, code: str) -> None:
    fix = _FIX_TAMPER if code == "NF-SB-006" else _FIX_INPUT
    if not isinstance(target, dict) or set(target) != TARGET_KEYS:
        _err(code, f"target 必须恰含 {sorted(TARGET_KEYS)}", fix=fix, path="$.target")
    if target["kind"] not in KINDS:
        _err(code, f"target.kind 非法: {target['kind']!r}（只允许 document|order）", fix=fix, path="$.target.kind")
    if not isinstance(target["id"], str) or not (1 <= len(target["id"]) <= 120) or target["id"] != target["id"].strip() \
            or any(ch in target["id"] for ch in "\r\n\t\x00"):
        _err(code, f"target.id 非法: {target['id']!r}（1..120 字符、首尾无空白、无控制符）", fix=fix, path="$.target.id")
    if not _valid_rel_path(target["path"]):
        _err(code, f"target.path 必须是 root 内相对安全 POSIX 路径（禁止绝对/盘符/../反斜杠/空段）: {target['path']!r}",
             fix=fix, path="$.target.path")
    if not isinstance(target["pointer"], str) or len(target["pointer"]) > MAX_POINTER or any(
            ch in target["pointer"] for ch in "\r\n\t\x00"):
        _err(code, "target.pointer 必须是字符串（JSON Pointer，或文本文档 line:<N>）", fix=fix, path="$.target.pointer")


def _json_pointer(obj: Any, ptr: str) -> Any:
    if ptr == "":
        return obj
    cur = obj
    for raw in ptr[1:].split("/"):
        tok = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                raise KeyError(tok)
            cur = cur[tok]
        elif isinstance(cur, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", tok):
                raise KeyError(tok)
            idx = int(tok)
            if idx >= len(cur):
                raise KeyError(tok)
            cur = cur[idx]
        else:
            raise KeyError(tok)
    return cur


def _locate_target(root: Path, target: dict, *, stored: bool) -> dict:
    """真实解析 target：root 内普通文件（无 symlink）、id 与 JSON 根 id 一致、pointer 可解析。
    返回 {target_digest, locator}。错误分类：输入非法 001；登记时缺文件 002；已登记 use 缺文件 003(stale)/路径越界 006；定位失败 006。
    每个公开调用内同一 target 只做一次真实定位；跨调用按目标文件指纹复用已通过校验的结果。
    """
    root = Path(root)
    _validate_target_shape(target, code="NF-SB-006" if stored else "NF-SB-001")
    sc = _scope_cur()
    root_key = _abs_key(root)
    mkey = ("locate", root_key, target["kind"], target["id"], target["path"], target["pointer"], stored)
    if sc is not None and mkey in sc.memo:
        hit = sc.memo[mkey]
        return {"target_digest": hit["target_digest"], "locator": dict(hit["locator"])}
    code = "NF-SB-006" if stored else "NF-SB-001"
    fix = _FIX_TAMPER if stored else _FIX_INPUT
    parts = target["path"].split("/")
    cur = root
    st = None
    for part in parts:
        cur = cur / part
        st = _get_stat(cur)
        if st is not None and _stat.S_ISLNK(st.st_mode):
            _err(code, f"target.path 含符号链接，拒绝: {target['path']}", fix=fix, path="$.target.path")
    if st is None or not _stat.S_ISREG(st.st_mode):
        if stored:
            _err("NF-SB-003", f"目标文件已不存在（use 已 stale）: {target['path']}", path="$.target.path",
                 result={"stale": True, "target": target, "reason": "target_missing"})
        _err("NF-SB-002", f"目标文件不存在: {target['path']}（kind={target['kind']} id={target['id']}）",
             path="$.target.path")
    fp = _fp_of(st)
    # 每次定位（含缓存命中）都复核 symlink/规范化根内包含关系，避免仅凭指纹跳过路径越界检查。
    root_res = _resolved_root(root)
    resolved = cur.resolve()
    try:
        resolved.relative_to(root_res)
    except ValueError:
        _err(code, f"target.path 越出 root: {target['path']}", fix=fix, path="$.target.path")
    tkey = (root_key, target["kind"], target["id"], target["path"], target["pointer"], stored)
    cached = _cache_take(_TARGET_CACHE, tkey, fp)
    if cached is not None:
        result = {"target_digest": cached[0], "locator": dict(cached[1])}
        if sc is not None:
            sc.memo[mkey] = result
        return {"target_digest": result["target_digest"], "locator": dict(result["locator"])}
    try:
        raw = cur.read_bytes()
    except OSError as exc:
        _err("NF-SB-003" if stored else "NF-SB-002", f"目标文件读取失败: {exc}", path="$.target.path")
    td = sha256_hex(raw)
    pointer = target["pointer"]
    if pointer.startswith("line:"):
        num = pointer[5:]
        if not re.fullmatch(r"[1-9][0-9]*", num):
            _err(code, f"target.pointer line 定位非法: {pointer!r}（需 line:<N>, N>=1）", fix=fix, path="$.target.pointer")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            _err(code, f"目标文件不是 UTF-8 文本，无法用 line 定位: {target['path']}", fix=fix, path="$.target.pointer")
        lines = text.splitlines()
        n = int(num)
        if n > len(lines):
            _err(code, f"target.pointer {pointer!r} 超出目标文件行数 {len(lines)}: {target['path']}", fix=fix,
                 path="$.target.pointer")
        result = {"target_digest": td, "locator": {"kind": "line", "line": n}}
    else:
        if pointer != "" and not pointer.startswith("/"):
            _err(code, f"target.pointer 既不是 JSON Pointer（'' 或 '/...'）也不是 'line:<N>': {pointer!r}", fix=fix,
                 path="$.target.pointer")
        if target["kind"] == "order" and target["path"].endswith(".md"):
            _err(code, "order 目标必须是 JSON 文件 + JSON Pointer，不能用文本文档 line 定位", fix=fix, path="$.target.pointer")
        try:
            obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
        except (UnicodeDecodeError, ValueError, TypeError) as exc:
            _err(code, f"target.pointer 为 JSON Pointer 但目标文件不是合法 JSON: {target['path']} ({exc})", fix=fix,
                 path="$.target.pointer")
        try:
            value = _json_pointer(obj, pointer)
        except KeyError:
            _err(code, f"target.pointer 无法解析: {pointer!r} @ {target['path']}", fix=fix, path="$.target.pointer")
        if not isinstance(obj, dict) or obj.get("id") != target["id"]:
            _err(code, f"target.id 与目标文件根 id 不一致: 期望 {target['id']!r}，文件 {target['path']} 为 "
                      f"{obj.get('id') if isinstance(obj, dict) else None!r}", fix=fix, path="$.target.id")
        result = {"target_digest": td, "locator": {"kind": "json_pointer", "pointer": pointer,
                                                   "value_type": type(value).__name__}}
    _cache_save(_TARGET_CACHE, tkey, fp, (result["target_digest"], dict(result["locator"])), limit=_MAX_TARGET_ENTRIES)
    if sc is not None:
        sc.memo[mkey] = result
    return {"target_digest": result["target_digest"], "locator": dict(result["locator"])}


# --------------------------------------------------------------------------- record validators

def _validate_block(rec: Any, *, code: str) -> None:
    fix = _FIX_TAMPER if code == "NF-SB-006" else _FIX_INPUT
    if not isinstance(rec, dict) or set(rec) != BLOCK_KEYS:
        _err(code, f"块记录必须恰含 {sorted(BLOCK_KEYS)}", fix=fix, result={"tamper": "block keys"})
    if rec["schema"] != SCHEMA:
        _err(code, f"schema 必须为 {SCHEMA}", fix=fix, result={"tamper": "schema"})
    if not _valid_title(rec["title"]):
        _err(code, "title 非法（1..120 字符、首尾无空白、无控制符）", fix=fix, result={"tamper": "title"})
    if rec["id"] != block_id_for_title(rec["title"]):
        _err(code, f"id 必须由 title 派生（应为 {block_id_for_title(rec['title'])}）", fix=fix, result={"tamper": "id"})
    if not _valid_body(rec["body"]):
        _err(code, "body 非法（非空字符串，<=65536 字符，无 NUL）", fix=fix, result={"tamper": "body"})
    rev = rec["revision"]
    if not _is_int(rev) or rev < 1:
        _err(code, "revision 必须是 >=1 的整数", fix=fix, result={"tamper": "revision"})
    hist = rec["history"]
    if not isinstance(hist, list) or len(hist) != rev:
        _err(code, f"history 必须恰有 {rev} 条（与 revision 一致）", fix=fix, result={"tamper": "history"})
    for idx, e in enumerate(hist):
        ep = f"$.history[{idx}]"
        if not isinstance(e, dict) or set(e) != HISTORY_KEYS:
            _err(code, f"{ep} 必须恰含 {sorted(HISTORY_KEYS)}", fix=fix, path=ep, result={"tamper": "history entry"})
        if not _is_int(e["revision"]) or e["revision"] != idx + 1:
            _err(code, f"{ep}.revision 必须为 {idx + 1}", fix=fix, path=ep)
        if idx == 0:
            if e["previous_digest"] is not None:
                _err(code, f"{ep}.previous_digest 首版必须为 null", fix=fix, path=ep)
        else:
            if not _hex64(e["previous_digest"]):
                _err(code, f"{ep}.previous_digest 必须为 64hex（上一版 digest，由版本文件链校验）", fix=fix, path=ep,
                     result={"tamper": "history chain"})
        if not _valid_label(e["by"]):
            _err(code, f"{ep}.by 非法", fix=fix, path=ep)
        if not _valid_at(e["at"]):
            _err(code, f"{ep}.at 非法", fix=fix, path=ep)
        if e["changed"] != ["body"]:
            _err(code, f"{ep}.changed 必须为 ['body']", fix=fix, path=ep)
        if not _valid_reason(e["reason"]):
            _err(code, f"{ep}.reason 非法", fix=fix, path=ep)
    expected = digest({k: v for k, v in rec.items() if k != "digest"})
    if rec["digest"] != expected:
        _err(code, f"digest 不符（应为 {expected}）", fix=fix, result={"tamper": "digest"})


def _validate_use_shape(rec: Any, *, code: str) -> None:
    fix = _FIX_TAMPER if code == "NF-SB-006" else _FIX_INPUT
    if not isinstance(rec, dict) or set(rec) != USE_KEYS:
        _err(code, f"use 记录必须恰含 {sorted(USE_KEYS)}", fix=fix, result={"tamper": "use keys"})
    if rec["schema"] != USE_SCHEMA:
        _err(code, f"schema 必须为 {USE_SCHEMA}", fix=fix, result={"tamper": "use schema"})
    if not isinstance(rec["id"], str) or not USE_ID_RE.fullmatch(rec["id"]):
        _err(code, "use id 必须为 sbu_<16hex>", fix=fix, result={"tamper": "use id"})
    if not isinstance(rec["block_id"], str) or not BLOCK_ID_RE.fullmatch(rec["block_id"]):
        _err(code, "block_id 必须为 sbl_<16hex>", fix=fix, result={"tamper": "use block_id"})
    mode = rec["mode"]
    if mode not in MODES:
        _err(code, f"mode 非法: {mode!r}（latest|pinned）", fix=fix, result={"tamper": "use mode"})
    if mode == "latest":
        if rec["pinned_revision"] is not None or rec["pinned_digest"] is not None:
            _err(code, "latest use 的 pinned_revision/pinned_digest 必须为 null", fix=fix, result={"tamper": "use pin"})
    else:
        if not _is_int(rec["pinned_revision"]) or rec["pinned_revision"] < 1:
            _err(code, "pinned use 的 pinned_revision 必须是 >=1 的整数", fix=fix, result={"tamper": "use pin"})
        if not _hex64(rec["pinned_digest"]):
            _err(code, "pinned use 的 pinned_digest 必须是 64hex", fix=fix, result={"tamper": "use pin digest"})
    _validate_target_shape(rec["target"], code=code)
    if not _hex64(rec["target_digest"]):
        _err(code, "target_digest 必须是 64hex", fix=fix, result={"tamper": "use target_digest"})
    if not _valid_label(rec["created_by"]):
        _err(code, "created_by 非法", fix=fix, result={"tamper": "use created_by"})
    if not _valid_at(rec["at"]):
        _err(code, "at 非法", fix=fix, result={"tamper": "use at"})
    expected = digest({k: v for k, v in rec.items() if k != "use_digest"})
    if rec["use_digest"] != expected:
        _err(code, f"use_digest 不符（应为 {expected}）", fix=fix, result={"tamper": "use_digest"})


def _validate_notification_shape(rec: Any, *, code: str) -> None:
    fix = _FIX_TAMPER if code == "NF-SB-006" else _FIX_INPUT
    if not isinstance(rec, dict) or set(rec) != NOTIFICATION_KEYS:
        _err(code, f"通知记录必须恰含 {sorted(NOTIFICATION_KEYS)}", fix=fix, result={"tamper": "notification keys"})
    if rec["schema"] != NOTIFICATION_SCHEMA:
        _err(code, f"schema 必须为 {NOTIFICATION_SCHEMA}", fix=fix, result={"tamper": "notification schema"})
    if not isinstance(rec["block_id"], str) or not BLOCK_ID_RE.fullmatch(rec["block_id"]):
        _err(code, "block_id 必须为 sbl_<16hex>", fix=fix, result={"tamper": "notification block_id"})
    if not _valid_title(rec["block_title"]):
        _err(code, "block_title 非法", fix=fix, result={"tamper": "notification block_title"})
    rev = rec["new_revision"]
    if not _is_int(rev) or rev < 1:
        _err(code, "new_revision 必须是 >=1 的整数", fix=fix, result={"tamper": "notification new_revision"})
    if not _hex64(rec["new_digest"]):
        _err(code, "new_digest 必须是 64hex", fix=fix, result={"tamper": "notification new_digest"})
    if rev == 1:
        if rec["previous_revision"] is not None or rec["previous_digest"] is not None:
            _err(code, "revision 1 通知的 previous_revision/previous_digest 必须为 null", fix=fix,
                 result={"tamper": "notification previous"})
    else:
        if rec["previous_revision"] != rev - 1 or not _is_int(rec["previous_revision"]):
            _err(code, "previous_revision 必须为 new_revision-1", fix=fix, result={"tamper": "notification previous"})
        if not _hex64(rec["previous_digest"]):
            _err(code, "previous_digest 必须是 64hex", fix=fix, result={"tamper": "notification previous"})
    uses = rec["uses"]
    if not isinstance(uses, list):
        _err(code, "uses 必须是数组", fix=fix, result={"tamper": "notification uses"})
    seen: set[str] = set()
    for idx, e in enumerate(uses):
        ep = f"$.uses[{idx}]"
        if not isinstance(e, dict) or set(e) != NOTIFICATION_USE_KEYS:
            _err(code, f"{ep} 必须恰含 {sorted(NOTIFICATION_USE_KEYS)}", fix=fix, path=ep)
        if not isinstance(e["use_id"], str) or not USE_ID_RE.fullmatch(e["use_id"]):
            _err(code, f"{ep}.use_id 非法", fix=fix, path=ep)
        if e["use_id"] in seen:
            _err(code, f"{ep}.use_id 重复", fix=fix, path=ep)
        seen.add(e["use_id"])
        if not _hex64(e["use_digest"]) or not _hex64(e["target_digest"]):
            _err(code, f"{ep} 的 use_digest/target_digest 必须为 64hex", fix=fix, path=ep)
        if e["mode"] not in MODES:
            _err(code, f"{ep}.mode 非法", fix=fix, path=ep)
        if e["mode"] == "latest" and e["pinned_revision"] is not None:
            _err(code, f"{ep}: latest 条目 pinned_revision 必须为 null", fix=fix, path=ep)
        if e["mode"] == "pinned" and (not _is_int(e["pinned_revision"]) or e["pinned_revision"] < 1):
            _err(code, f"{ep}: pinned 条目 pinned_revision 必须 >=1", fix=fix, path=ep)
        _validate_target_shape(e["target"], code=code)
        for k in ("old_revision", "new_revision"):
            if not _is_int(e[k]) or e[k] < 1:
                _err(code, f"{ep}.{k} 必须是 >=1 的整数", fix=fix, path=ep)
        if not _hex64(e["old_digest"]) or not _hex64(e["new_digest"]):
            _err(code, f"{ep}.old_digest/new_digest 必须为 64hex", fix=fix, path=ep)
        if not isinstance(e["affected"], bool):
            _err(code, f"{ep}.affected 必须是 boolean", fix=fix, path=ep)
        if e["action"] not in ACTIONS:
            _err(code, f"{ep}.action 非法", fix=fix, path=ep)
        if e["affected"] != (e["action"] == "repointed"):
            _err(code, f"{ep}.affected 与 action 不一致", fix=fix, path=ep)
    affected = rec["affected"]
    unaffected = rec["unaffected"]
    if not isinstance(affected, list) or not isinstance(unaffected, list) or any(
            not isinstance(x, str) for x in affected + unaffected):
        _err(code, "affected/unaffected 必须是 use id 字符串数组", fix=fix, result={"tamper": "notification lists"})
    if sorted(affected + unaffected) != sorted(seen) or len(set(affected + unaffected)) != len(affected + unaffected):
        _err(code, "affected+unaffected 必须恰为 uses 的 use_id 集合且不重复", fix=fix,
             result={"tamper": "notification lists"})
    if affected != [e["use_id"] for e in uses if e["affected"]] or unaffected != [
            e["use_id"] for e in uses if not e["affected"]]:
        _err(code, "affected/unaffected 顺序/成员必须与 uses 数组一致", fix=fix, result={"tamper": "notification lists"})
    if not _hex64(rec["registry_digest"]):
        _err(code, "registry_digest 必须是 64hex", fix=fix, result={"tamper": "notification registry_digest"})
    reg = digest({"uses": [{"use_id": e["use_id"], "use_digest": e["use_digest"]} for e in uses]})
    if rec["registry_digest"] != reg:
        _err(code, "registry_digest 与 uses 列表不一致", fix=fix, result={"tamper": "notification registry_digest"})
    if not _valid_at(rec["at"]) or not _valid_label(rec["by"]) or not _valid_reason(rec["reason"]):
        _err(code, "at/by/reason 非法", fix=fix, result={"tamper": "notification audit"})
    if not isinstance(rec["message"], str) or not rec["message"].strip() or len(rec["message"]) > 500:
        _err(code, "message 必须是非空字符串（<=500 字符）", fix=fix, result={"tamper": "notification message"})
    if not isinstance(rec["id"], str) or rec["id"] != notification_id_for(rec["block_id"], rev, reg):
        _err(code, "通知 id 与 (block_id,new_revision,registry_digest) 派生不一致", fix=fix,
             result={"tamper": "notification id"})
    expected = digest({k: v for k, v in rec.items() if k != "notification_digest"})
    if rec["notification_digest"] != expected:
        _err(code, f"notification_digest 不符（应为 {expected}）", fix=fix, result={"tamper": "notification_digest"})


# --------------------------------------------------------------------------- store paths / block loading

def _blocks_dir(root: Path) -> Path:
    return Path(root) / BLOCKS_DIR


def _versions_dir(root: Path, block_id: str) -> Path:
    return _blocks_dir(root) / VERSIONS_DIR / block_id


def _block_path(root: Path, block_id: str) -> Path:
    return _blocks_dir(root) / (block_id + ".json")


def _use_path(root: Path, use_id: str) -> Path:
    return Path(root) / USES_DIR / (use_id + ".json")


def _notification_path(root: Path, nid: str) -> Path:
    return Path(root) / NOTIFICATIONS_DIR / (nid + ".json")


def _read_version_file(vp: Path, what: str) -> tuple[bytes, dict]:
    """版本文件：canonical + 块记录结构/摘要校验按文件指纹缓存；identity/链校验由调用方每次执行。"""
    key = _abs_key(vp)
    st = _get_stat(vp)
    fp = None
    if st is not None and not _stat.S_ISLNK(st.st_mode) and _stat.S_ISREG(st.st_mode):
        fp = _fp_of(st)
        cached = _cache_take(_VERSION_CACHE, key, fp)
        if cached is not None:
            return cached, json.loads(cached)
    vraw, vrec = _read_stored_obj(vp, what=what)
    _validate_block(vrec, code="NF-SB-006")
    if fp is not None:
        _cache_save(_VERSION_CACHE, key, fp, vraw)
    return vraw, vrec


def _verify_block_versions(root: Path, rec: dict, raw_current: bytes) -> list[dict]:
    root = Path(root)
    bid = rec["id"]
    rev = rec["revision"]
    vdir = _versions_dir(root, bid)
    vst = _get_stat(vdir)
    if vst is None or _stat.S_ISLNK(vst.st_mode) or not _stat.S_ISDIR(vst.st_mode):
        _err("NF-SB-006", f"版本目录缺失: {_rel(root, vdir)}", fix=_FIX_TAMPER,
             result={"tamper": "versions dir missing"})
    entries = _scan_entries(vdir)
    versions: list[dict] = []
    prev_digest: str | None = None
    for i in range(1, rev + 1):
        vraw, vrec = _read_version_file(vdir / f"v{i}.json", what=f"版本 v{i}.json")
        if vrec["id"] != bid or vrec["revision"] != i or vrec["title"] != rec["title"]:
            _err("NF-SB-006", f"版本文件 v{i}.json 与当前记录的 id/revision/title 不一致", fix=_FIX_TAMPER,
                 result={"tamper": "version identity", "revision": i})
        if vrec["history"] != rec["history"][:i]:
            _err("NF-SB-006", f"版本文件 v{i}.json 的 history 不是当前 history 的前缀", fix=_FIX_TAMPER,
                 result={"tamper": "history prefix", "revision": i})
        if i == 1:
            if vrec["history"][0]["previous_digest"] is not None:
                _err("NF-SB-006", "首版 history.previous_digest 必须为 null", fix=_FIX_TAMPER,
                     result={"tamper": "history genesis"})
        elif vrec["history"][i - 1]["previous_digest"] != prev_digest:
            _err("NF-SB-006", f"版本 v{i}.json 的 previous_digest 与上一版 digest 不一致", fix=_FIX_TAMPER,
                 result={"tamper": "history chain", "revision": i})
        if i == rev:
            if vrec["digest"] != rec["digest"] or vrec["body"] != rec["body"]:
                _err("NF-SB-006", "当前记录与最新版本文件的 digest/body 不一致", fix=_FIX_TAMPER,
                     result={"tamper": "current vs latest version"})
            if vraw != raw_current:
                _err("NF-SB-006", "当前记录字节与最新版本文件不一致", fix=_FIX_TAMPER, result={"tamper": "current bytes"})
        prev_digest = vrec["digest"]
        versions.append({"revision": i, "digest": vrec["digest"], "current": i == rev})
    allowed = {f"v{i}.json" for i in range(1, rev + 1)}
    for name, _est in entries:
        if name not in allowed:
            _err("NF-SB-006", f"版本目录多余文件: {_rel(root, vdir / name)}", fix=_FIX_TAMPER,
                 result={"tamper": "extra version file"})
    return versions


def _load_block_file(root: Path, path: Path) -> dict:
    sc = _scope_cur()
    key = _abs_key(path)
    if sc is not None and ("blockfile", key) in sc.memo:
        return sc.memo[("blockfile", key)]
    raw, rec = _read_stored_obj(path, what=path.name)
    _validate_block(rec, code="NF-SB-006")
    if path.name != rec["id"] + ".json":
        _err("NF-SB-006", f"块文件名与 id 不一致: {path.name} vs {rec['id']}", fix=_FIX_TAMPER,
             result={"tamper": "block filename"})
    _verify_block_versions(root, rec, raw)
    if sc is not None:
        sc.memo[("blockfile", key)] = rec
    return rec


def _block_id_from_ref(ref: Any) -> str:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-SB-002", "块 id/title 不能为空", path="$.target", fix=_FIX_NEST)
    ref = ref.strip()
    if BLOCK_ID_RE.fullmatch(ref):
        return ref
    if _valid_title(ref):
        return block_id_for_title(ref)
    _err("NF-SB-002", f"共享块目标不存在或 id/title 非法: {ref!r}", path="$.target", fix=_FIX_NEST)


def _load_block(root: Path, ref: Any) -> dict:
    root = Path(root)
    bid = _block_id_from_ref(ref)
    path = _block_path(root, bid)
    st = _get_stat(path)
    if st is None or _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
        _err("NF-SB-002", f"共享块不存在: {ref!r}（{bid}）", fix=_FIX_NEST + "；或用 nf shared-block list 查看",
             result={"unknown_block": bid})
    return _load_block_file(root, path)


def _load_version(root: Path, block: dict, rev: int) -> dict:
    if not _is_int(rev) or rev < 1 or rev > block["revision"]:
        _err("NF-SB-002", f"块 {block['id']} 不存在 revision {rev}（当前 {block['revision']}）", fix=_FIX_NEST)
    vp = _versions_dir(Path(root), block["id"]) / f"v{rev}.json"
    _raw, vrec = _read_version_file(vp, what=f"版本 v{rev}.json")
    if vrec["revision"] != rev or vrec["id"] != block["id"]:
        _err("NF-SB-006", f"版本 v{rev}.json 与块 identity/revision 不一致", fix=_FIX_TAMPER,
             result={"tamper": "version record"})
    return vrec


def _scan_block_files(root: Path) -> list[dict]:
    root = Path(root)
    bdir = _blocks_dir(root)
    if not bdir.exists():
        return []
    bst = _get_stat(bdir)
    if bst is None or _stat.S_ISLNK(bst.st_mode) or not _stat.S_ISDIR(bst.st_mode):
        _err("NF-SB-006", f"{BLOCKS_DIR} 不是目录", fix=_FIX_TAMPER, result={"tamper": "blocks dir"})
    out: list[dict] = []
    ids: set[str] = set()
    for name, est in _scan_entries(bdir):
        p = bdir / name
        if name == VERSIONS_DIR:
            if est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISDIR(est.st_mode):
                _err("NF-SB-006", f"{BLOCKS_DIR}/{VERSIONS_DIR} 不是目录", fix=_FIX_TAMPER)
            continue
        if est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISREG(est.st_mode) or not name.endswith(".json"):
            _err("NF-SB-006", f"{BLOCKS_DIR} 下有多余/非法条目: {name}", fix=_FIX_TAMPER,
                 result={"tamper": "extra block entry"})
        rec = _load_block_file(root, p)
        ids.add(rec["id"])
        out.append(rec)
    vroot = bdir / VERSIONS_DIR
    vst = _get_stat(vroot)
    if vst is not None and _stat.S_ISDIR(vst.st_mode):
        for name, est in _scan_entries(vroot):
            if name not in ids or est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISDIR(est.st_mode):
                _err("NF-SB-006", f"版本目录有多余条目: {_rel(root, vroot / name)}", fix=_FIX_TAMPER,
                     result={"tamper": "extra version dir"})
    out.sort(key=lambda r: r["id"])
    return out


# --------------------------------------------------------------------------- use loading/binding

def _read_use(root: Path, use_id: Any) -> dict:
    root = Path(root)
    if not isinstance(use_id, str) or not USE_ID_RE.fullmatch(use_id):
        _err("NF-SB-002", f"use id 非法或不存在: {use_id!r}（需 sbu_<16hex>）", path="$.use_id", fix=_FIX_NEST)
    path = _use_path(root, use_id)
    st = _get_stat(path)
    if st is None or _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
        _err("NF-SB-002", f"use 不存在: {use_id}", fix=_FIX_NEST + "；或 nf shared-block refs <块> 查看引用方",
             result={"unknown_use": use_id})
    key = _abs_key(path)
    fp = _fp_of(st)
    cached = _cache_take(_USE_CACHE, key, fp)
    if cached is not None:
        return json.loads(cached)
    _raw, rec = _read_stored_obj(path, what=path.name)
    _validate_use_shape(rec, code="NF-SB-006")
    if rec["id"] != use_id:
        _err("NF-SB-006", f"use 文件名与 id 不一致: {path.name} vs {rec['id']}", fix=_FIX_TAMPER,
             result={"tamper": "use filename"})
    _cache_save(_USE_CACHE, key, fp, _raw)
    return rec


def _bind_use(root: Path, use: dict) -> tuple[dict, dict, dict]:
    """按 use 记录解析块当前/锁定版本并校验 target。返回 (block, resolved_version, loc)。"""
    root = Path(root)
    block = _load_block(root, use["block_id"])
    if use["mode"] == "pinned":
        rev = use["pinned_revision"]
        if rev > block["revision"]:
            _err("NF-SB-006", f"use {use['id']} 锁定 revision {rev} 超出块当前 {block['revision']}（存储不一致）",
                 fix=_FIX_TAMPER, result={"tamper": "pinned revision missing"})
        resolved = _load_version(root, block, rev)
        if resolved["digest"] != use["pinned_digest"]:
            _err("NF-SB-006", f"use {use['id']} 的 pinned_digest 与 revision {rev} digest 不一致", fix=_FIX_TAMPER,
                 result={"tamper": "pinned digest"})
    else:
        resolved = _load_version(root, block, block["revision"])
    loc = _locate_target(root, use["target"], stored=True)
    if loc["target_digest"] != use["target_digest"]:
        _err("NF-SB-003", f"目标内容已变化（use {use['id']} 登记后 target 文件被改）：{use['target']['path']}",
             path="$.target", result={"stale": True, "use_id": use["id"], "target": use["target"],
                                      "recorded_target_digest": use["target_digest"],
                                      "current_target_digest": loc["target_digest"]})
    return block, resolved, loc


def _load_use(root: Path, use_id: Any) -> tuple[dict, dict, dict, dict]:
    use = _read_use(root, use_id)
    block, resolved, loc = _bind_use(root, use)
    return use, block, resolved, loc


def _scan_uses(root: Path) -> list[tuple[dict, dict, dict, dict]]:
    root = Path(root)
    udir = root / USES_DIR
    if not udir.exists():
        return []
    ust = _get_stat(udir)
    if ust is None or _stat.S_ISLNK(ust.st_mode) or not _stat.S_ISDIR(ust.st_mode):
        _err("NF-SB-006", f"{USES_DIR} 不是目录", fix=_FIX_TAMPER, result={"tamper": "uses dir"})
    out: list[tuple[dict, dict, dict, dict]] = []
    for name, est in _scan_entries(udir):
        if est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISREG(est.st_mode) or not name.endswith(".json"):
            _err("NF-SB-006", f"{USES_DIR} 下有多余/非法条目: {name}", fix=_FIX_TAMPER,
                 result={"tamper": "extra use entry"})
        uid = name[:-5]
        if not USE_ID_RE.fullmatch(uid):
            _err("NF-SB-006", f"use 文件名非法: {name}", fix=_FIX_TAMPER, result={"tamper": "use filename"})
        out.append(_load_use(root, uid))
    return out


def _uses_for_block(root: Path, block_id: str) -> list[tuple[dict, dict, dict, dict]]:
    return [t for t in _scan_uses(root) if t[0]["block_id"] == block_id]


def _registry_digest(use_records: list[dict]) -> str:
    ordered = sorted(use_records, key=lambda u: u["id"])
    return digest({"uses": [{"use_id": u["id"], "use_digest": u["use_digest"]} for u in ordered]})


# --------------------------------------------------------------------------- notifications

def _expected_notification_entry(use: dict, block: dict, new_rev: int, new_digest: str,
                                 previous_digest: str | None) -> dict:
    if use["mode"] == "latest":
        if new_rev == 1:
            old_rev, old_digest, affected, action = 1, new_digest, False, "already_current"
        else:
            old_rev, old_digest, affected, action = new_rev - 1, previous_digest, True, "repointed"
        new_rev_e, new_digest_e = new_rev, new_digest
    else:
        old_rev, old_digest = use["pinned_revision"], use["pinned_digest"]
        new_rev_e, new_digest_e = old_rev, old_digest
        affected, action = False, "unchanged_pinned"
    return {"use_id": use["id"], "use_digest": use["use_digest"], "mode": use["mode"],
            "pinned_revision": use["pinned_revision"], "target": use["target"],
            "target_digest": use["target_digest"], "old_revision": old_rev, "old_digest": old_digest,
            "new_revision": new_rev_e, "new_digest": new_digest_e, "affected": affected, "action": action}


def _build_notification(root: Path, block: dict, uses: list[dict], by: str, at: str,
                        reason: str | None) -> dict:
    new_rev = block["revision"]
    new_digest = block["digest"]
    previous_rev = new_rev - 1 if new_rev > 1 else None
    previous_digest = _load_version(root, block, new_rev - 1)["digest"] if new_rev > 1 else None
    ordered = sorted(uses, key=lambda u: u["id"])
    entries = [_expected_notification_entry(u, block, new_rev, new_digest, previous_digest) for u in ordered]
    affected = [e["use_id"] for e in entries if e["affected"]]
    unaffected = [e["use_id"] for e in entries if not e["affected"]]
    reg = _registry_digest(ordered)
    nid = notification_id_for(block["id"], new_rev, reg)
    latest_count = sum(1 for u in ordered if u["mode"] == "latest")
    pinned_count = sum(1 for u in ordered if u["mode"] == "pinned")
    if new_rev == 1:
        message = (f"共享块《{block['title']}》revision 1 已发布：{latest_count} 个 latest 引用已解析到该版本，"
                   f"{pinned_count} 个 pinned 引用未变")
    else:
        message = (f"共享块《{block['title']}》已更新：revision {previous_rev} → {new_rev}；"
                   f"{len(affected)} 个 latest 引用改解析到新版本，{len(unaffected)} 个 pinned 引用保持原版本不变")
    rec = {"schema": NOTIFICATION_SCHEMA, "id": nid, "block_id": block["id"], "block_title": block["title"],
           "new_revision": new_rev, "new_digest": new_digest, "previous_revision": previous_rev,
           "previous_digest": previous_digest, "uses": entries, "affected": affected, "unaffected": unaffected,
           "registry_digest": reg, "at": at, "by": by, "reason": reason, "message": message}
    rec["notification_digest"] = digest(rec)
    return rec


def _load_notification(root: Path, nid: Any) -> dict:
    root = Path(root)
    if not isinstance(nid, str) or not NOTIFICATION_ID_RE.fullmatch(nid):
        _err("NF-SB-002", f"通知 id 非法或不存在: {nid!r}（需 sbn_<16hex>）", fix=_FIX_NEST)
    path = _notification_path(root, nid)
    st = _get_stat(path)
    if st is None or _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
        _err("NF-SB-002", f"通知不存在: {nid}", fix=_FIX_NEST + "；或 nf shared-block notifications 查看已有通知",
             result={"unknown_notification": nid})
    key = _abs_key(path)
    fp = _fp_of(st)
    cached = _cache_take(_NOTIFICATION_CACHE, key, fp)
    if cached is not None:
        return json.loads(cached)
    _raw, rec = _read_stored_obj(path, what=path.name)
    _validate_notification_shape(rec, code="NF-SB-006")
    if rec["id"] != nid:
        _err("NF-SB-006", f"通知文件名与 id 不一致: {path.name} vs {rec['id']}", fix=_FIX_TAMPER,
             result={"tamper": "notification filename"})
    _cache_save(_NOTIFICATION_CACHE, key, fp, _raw)
    return rec


def _check_notification(root: Path, notif: dict, *, check_targets: bool = False) -> dict:
    """校验通知对块版本/版本链/登记 use 的引用是否仍成立。
    存储被改→006；通知引用的 use 已缺失或 use_digest 已变→007 stale；版本被删/被改→006。
    返回 {block, checks: {...}}。
    """
    root = Path(root)
    _validate_notification_shape(notif, code="NF-SB-006")
    block = _load_block(root, notif["block_id"])
    rev = notif["new_revision"]
    if rev > block["revision"]:
        _err("NF-SB-006", f"通知引用的 revision {rev} 超出块当前 {block['revision']}（存储不一致）", fix=_FIX_TAMPER,
             result={"tamper": "notification revision"})
    new_ver = _load_version(root, block, rev)
    if new_ver["digest"] != notif["new_digest"] or new_ver["title"] != notif["block_title"]:
        _err("NF-SB-006", "通知 new_digest/block_title 与块版本不一致", fix=_FIX_TAMPER,
             result={"tamper": "notification block version"})
    prev_digest = None
    if rev > 1:
        prev_ver = _load_version(root, block, rev - 1)
        prev_digest = prev_ver["digest"]
        if notif["previous_digest"] != prev_digest or notif["previous_revision"] != rev - 1:
            _err("NF-SB-006", "通知 previous_digest/previous_revision 与块版本链不一致", fix=_FIX_TAMPER,
                 result={"tamper": "notification previous version"})
    uses_by_id: dict[str, dict] = {}
    for e in notif["uses"]:
        uid = e["use_id"]
        path = _use_path(root, uid)
        if path.is_symlink() or not path.is_file():
            _err("NF-SB-007", f"通知 {notif['id']} 引用的 use {uid} 已不存在（通知已 stale）", fix=_FIX_NEST,
                 result={"stale": True, "notification_id": notif["id"], "missing_use": uid})
        use = _read_use(root, uid)
        if use["use_digest"] != e["use_digest"]:
            _err("NF-SB-007", f"通知 {notif['id']} 引用的 use {uid} digest 已变化（通知已 stale）", fix=_FIX_NEST,
                 result={"stale": True, "notification_id": notif["id"], "changed_use": uid,
                         "recorded_use_digest": e["use_digest"], "current_use_digest": use["use_digest"]})
        if use["block_id"] != notif["block_id"]:
            _err("NF-SB-006", f"通知 uses 中 {uid} 的 block_id 与通知不一致", fix=_FIX_TAMPER,
                 result={"tamper": "notification use block"})
        expected = _expected_notification_entry(use, block, rev, notif["new_digest"], prev_digest)
        if e != expected:
            _err("NF-SB-006", f"通知 uses 中 {uid} 的条目与 use 记录/块版本不一致", fix=_FIX_TAMPER,
                 result={"tamper": "notification use entry", "use_id": uid})
        uses_by_id[uid] = use
    if notif["affected"] != [e["use_id"] for e in notif["uses"] if e["affected"]] or notif["unaffected"] != [
            e["use_id"] for e in notif["uses"] if not e["affected"]]:
        _err("NF-SB-006", "通知 affected/unaffected 与 uses 不一致", fix=_FIX_TAMPER,
             result={"tamper": "notification lists"})
    if notif["registry_digest"] != _registry_digest(list(uses_by_id.values())):
        _err("NF-SB-006", "通知 registry_digest 与 uses 记录不一致", fix=_FIX_TAMPER,
             result={"tamper": "notification registry"})
    if check_targets:
        for uid in uses_by_id:
            _load_use(root, uid)
    return {"block": block, "checks": {"schema": True, "notification_digest": True, "id": True,
                                       "block_versions": True, "uses_current": True, "registry_consistent": True}}


def _scan_notifications(root: Path) -> list[dict]:
    root = Path(root)
    ndir = root / NOTIFICATIONS_DIR
    if not ndir.exists():
        return []
    nst = _get_stat(ndir)
    if nst is None or _stat.S_ISLNK(nst.st_mode) or not _stat.S_ISDIR(nst.st_mode):
        _err("NF-SB-006", f"{NOTIFICATIONS_DIR} 不是目录", fix=_FIX_TAMPER, result={"tamper": "notifications dir"})
    out: list[dict] = []
    for name, est in _scan_entries(ndir):
        if est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISREG(est.st_mode) or not name.endswith(".json"):
            _err("NF-SB-006", f"{NOTIFICATIONS_DIR} 下有多余/非法条目: {name}", fix=_FIX_TAMPER,
                 result={"tamper": "extra notification entry"})
        nid = name[:-5]
        if not NOTIFICATION_ID_RE.fullmatch(nid):
            _err("NF-SB-006", f"通知文件名非法: {name}", fix=_FIX_TAMPER, result={"tamper": "notification filename"})
        out.append(_load_notification(root, nid))
    return out


def _pending_for_block(block: dict, uses: list[dict], notifications: list[dict]) -> dict | None:
    if block["revision"] <= 1:
        return None
    block_uses = [u for u in uses if u["block_id"] == block["id"]]
    if not any(u["mode"] == "latest" for u in block_uses):
        return None
    reg = _registry_digest(block_uses)
    for n in notifications:
        if n["block_id"] == block["id"] and n["new_revision"] == block["revision"] and n["registry_digest"] == reg:
            return None
    return {"block_id": block["id"], "revision": block["revision"], "registry_digest": reg}


def _coverage_for_block(block: dict, uses_all: list[dict], notifications: list[dict]) -> dict:
    block_uses = [u for u in uses_all if u["block_id"] == block["id"]]
    reg = _registry_digest(block_uses)
    cover = None
    for n in notifications:
        if n["block_id"] == block["id"] and n["new_revision"] == block["revision"] and n["registry_digest"] == reg:
            cover = n
            break
    return {"block_id": block["id"], "revision": block["revision"], "digest": block["digest"],
            "registry_digest": reg, "notified": cover is not None,
            "notification_id": cover["id"] if cover else None}


# --------------------------------------------------------------------------- public: create / update / show / list

@_scoped
def create_block(root: Path, doc: Any, *, by: Any = None, at: Any = None) -> dict:
    root = Path(root)
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    if not isinstance(doc, dict):
        _err("NF-SB-001", "create 输入必须是 JSON 对象 {title,body[,schema]}", path="$")
    extra = set(doc) - {"schema", "title", "body"}
    if extra:
        _err("NF-SB-001", f"create 输入含未知字段: {sorted(extra)}（只允许 schema/title/body）", path="$")
    if "schema" in doc and doc["schema"] != SCHEMA:
        _err("NF-SB-001", f"schema 必须为 {SCHEMA}", path="$.schema")
    title = doc.get("title")
    body = doc.get("body")
    if not _valid_title(title):
        _err("NF-SB-001", "title 非法（1..120 字符、首尾无空白、无控制符）", path="$.title")
    if not _valid_body(body):
        _err("NF-SB-001", "body 必须是非空字符串（<=65536 字符，无 NUL）", path="$.body")
    _recover_if_pending(root)
    bid = block_id_for_title(title)
    path = _block_path(root, bid)
    relpath = _rel(root, path)

    def _existing_out() -> dict | None:
        if not (path.exists() or path.is_symlink()):
            return None
        existing = _load_block(root, bid)
        if existing["title"] == title and existing["body"] == body:
            out = {"schema": CREATE_SCHEMA, "block": existing, "path": relpath, "written": False, "already": True,
                   "block_digest": existing["digest"]}
            out["create_digest"] = digest(out)
            return out
        _err("NF-SB-004", f"同名共享块已存在且 body 不同（id={bid}，当前 revision {existing['revision']}）；"
                          "用 update 修改现有块，或用不同 title 新建", path="$.title",
             result={"conflict": True, "block_id": bid, "current_revision": existing["revision"]})

    def _build_rec() -> dict:
        entry = {"revision": 1, "previous_digest": None, "by": by_v, "at": at_v,
                 "changed": ["body"], "reason": None}
        rec = {"schema": SCHEMA, "id": bid, "title": title, "body": body, "revision": 1, "digest": None,
               "history": [entry]}
        rec["digest"] = digest({k: v for k, v in rec.items() if k != "digest"})
        _validate_block(rec, code="NF-SB-001")
        return rec

    # 快速只读路径（幂等已存在/冲突）：零写、不创建锁/事务目录，保持旧行为
    early = _existing_out()
    if early is not None:
        return early
    # 真正写入：跨进程锁内恢复遗留事务 + 重新检查冲突 + 用 FileTransaction 原子提交 v1+当前块
    lock = _acquire_write_lock(root)
    try:
        _recover_write_txn(root)
        _note_written(_txn_journal_root(root))
        again = _existing_out()
        if again is not None:
            return again
        rec = _build_rec()
        vpath = _versions_dir(root, bid) / "v1.json"
        _write_files_txn(root, [(vpath, canonical_bytes(rec)), (path, canonical_bytes(rec))])
    finally:
        lock.release()
    out = {"schema": CREATE_SCHEMA, "block": rec, "path": relpath, "written": True, "already": False,
           "block_digest": rec["digest"]}
    out["create_digest"] = digest(out)
    return out


@_scoped
def update_block(root: Path, ref: Any, patch: Any, *, revision: Any = None, confirm: bool = False,
                 by: Any = None, at: Any = None, reason: Any = None) -> dict:
    root = Path(root)
    if not isinstance(patch, dict) or not patch:
        _err("NF-SB-001", "update --file 必须是非空 JSON 对象 {body}", path="$")
    extra = set(patch) - {"body"}
    if extra:
        _err("NF-SB-001", f"update patch 只允许 body（title/id/revision/history 不可改）: 多出 {sorted(extra)}", path="$")
    body = patch.get("body")
    if not _valid_body(body):
        _err("NF-SB-001", "patch.body 必须是非空字符串（<=65536 字符，无 NUL）", path="$.body")
    _recover_if_pending(root)
    block = _load_block(root, ref)
    bid = block["id"]
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    reason_v = _reason_arg(reason)
    if not confirm:
        _err("NF-SB-004", "update 必须显式 --confirm（写闸；未写任何文件）", fix="加 --confirm 后重试；可加 --revision <当前> 做乐观锁",
             result={"written": False, "block_id": bid, "current_revision": block["revision"]})
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-SB-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision != block["revision"]:
            _err("NF-SB-005", f"update stale：--revision {revision} 与块当前 revision {block['revision']} 不符（零写）",
                 result={"stale": True, "block_id": bid, "requested_revision": revision,
                         "current_revision": block["revision"]})
    # 更新前先把 registry（uses/targets）完整验一遍：坏 registry 不允许继续改块
    uses_tuples = _uses_for_block(root, bid)
    use_records = [t[0] for t in uses_tuples]
    latest_use_ids = sorted(u["id"] for u in use_records if u["mode"] == "latest")
    pinned_use_ids = sorted(u["id"] for u in use_records if u["mode"] == "pinned")
    path = _block_path(root, bid)
    relpath = _rel(root, path)
    if body == block["body"]:
        out = {"schema": UPDATE_SCHEMA, "block": block, "revision": block["revision"],
               "previous_revision": block["revision"], "previous_digest": block["digest"], "changed": False,
               "changes": [], "already": True, "written": False, "path": relpath, "block_digest": block["digest"],
               "latest_use_ids": latest_use_ids, "pinned_use_ids": pinned_use_ids}
        out["update_digest"] = digest(out)
        return out
    def _already_out(cur_block: dict) -> dict:
        out = {"schema": UPDATE_SCHEMA, "block": cur_block, "revision": cur_block["revision"],
               "previous_revision": cur_block["revision"], "previous_digest": cur_block["digest"], "changed": False,
               "changes": [], "already": True, "written": False, "path": relpath, "block_digest": cur_block["digest"],
               "latest_use_ids": latest_use_ids, "pinned_use_ids": pinned_use_ids}
        out["update_digest"] = digest(out)
        return out

    # 真正写入：跨进程锁内恢复遗留事务 → 重读当前块（防 lost update）→ FileTransaction 原子提交 vN+当前块
    lock = _acquire_write_lock(root)
    try:
        _recover_write_txn(root)
        _note_written(_txn_journal_root(root))
        block = _load_block(root, ref)
        if body == block["body"]:
            return _already_out(block)
        if revision is not None and revision != block["revision"]:
            _err("NF-SB-005", f"update stale：--revision {revision} 与块当前 revision {block['revision']} 不符（零写）",
                 result={"stale": True, "block_id": bid, "requested_revision": revision,
                         "current_revision": block["revision"]})
        new_rev = block["revision"] + 1
        history = [dict(h) for h in block["history"]]
        entry = {"revision": new_rev, "previous_digest": block["digest"], "by": by_v, "at": at_v,
                 "changed": ["body"], "reason": reason_v}
        history.append(entry)
        rec = {"schema": SCHEMA, "id": bid, "title": block["title"], "body": body, "revision": new_rev,
               "digest": None, "history": history}
        rec["digest"] = digest({k: v for k, v in rec.items() if k != "digest"})
        _validate_block(rec, code="NF-SB-001")
        vpath = _versions_dir(root, bid) / f"v{new_rev}.json"
        if vpath.exists():
            _err("NF-SB-006", f"目标版本文件已存在但当前 revision 为 {block['revision']}（存储不一致）", fix=_FIX_TAMPER,
                 result={"tamper": "target version exists"})
        _write_files_txn(root, [(vpath, canonical_bytes(rec)), (path, canonical_bytes(rec))])
        previous_revision = block["revision"]
        previous_digest = block["digest"]
    finally:
        lock.release()
    out = {"schema": UPDATE_SCHEMA, "block": rec, "revision": new_rev, "previous_revision": previous_revision,
           "previous_digest": previous_digest, "changed": True, "changes": ["body"], "already": False,
           "written": True, "path": relpath, "block_digest": rec["digest"], "latest_use_ids": latest_use_ids,
           "pinned_use_ids": pinned_use_ids}
    out["update_digest"] = digest(out)
    return out


def _use_counts_lenient(root: Path, bid: str) -> dict:
    out = {"latest": 0, "pinned": 0}
    udir = Path(root) / USES_DIR
    if not udir.is_dir():
        return out
    for p in sorted(udir.glob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(obj, dict) or obj.get("block_id") != bid:
            continue
        mode = obj.get("mode")
        if mode in out and isinstance(obj.get("id"), str) and USE_ID_RE.fullmatch(obj["id"]):
            out[mode] += 1
    return out


@_scoped
def show_block(root: Path, ref: Any, *, revision: Any = None) -> dict:
    root = Path(root)
    block = _load_block(root, ref)
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-SB-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision > block["revision"]:
            _err("NF-SB-002", f"块 {block['id']} 不存在 revision {revision}（当前 {block['revision']}）", fix=_FIX_NEST)
        rec = _load_version(root, block, revision)
    else:
        rec = block
    _raw, _ = _read_stored_obj(_block_path(root, block["id"]), what=block["id"] + ".json")
    vdir = _versions_dir(root, block["id"])
    versions = [{"revision": i, "digest": _load_version(root, block, i)["digest"],
                 "current": i == block["revision"]} for i in range(1, block["revision"] + 1)]
    counts = _use_counts_lenient(root, block["id"])
    out = {"schema": SHOW_SCHEMA, "block": rec, "requested_revision": revision,
           "current_revision": block["revision"], "history": rec["history"], "versions": versions,
           "checks": {"schema": True, "digest": True, "id": True, "history": True, "versions": True,
                      "canonical": True},
           "use_count": {"latest": counts["latest"], "pinned": counts["pinned"]}}
    out["show_digest"] = digest(out)
    return out


@_scoped
def list_blocks(root: Path) -> dict:
    root = Path(root)
    bdir = _blocks_dir(root)
    invalid: list[dict] = []
    if bdir.is_dir() and not bdir.is_symlink():
        for p in sorted(bdir.iterdir()):
            if p.name == VERSIONS_DIR or p.is_dir():
                continue
            try:
                if not p.name.endswith(".json"):
                    _err("NF-SB-006", "非 .json 块文件", fix=_FIX_TAMPER)
                rec = _load_block_file(root, p)
            except AppError as exc:
                invalid.append({"file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
    elif bdir.exists():
        invalid.append({"file": BLOCKS_DIR, "code": "NF-SB-006", "message": "shared-blocks 不是普通目录"})
    counts: dict[str, dict] = {}
    udir = root / USES_DIR
    if udir.is_dir() and not udir.is_symlink():
        for p in sorted(udir.glob("*.json")):
            try:
                _raw, rec = _read_stored_obj(p, what=p.name)
                _validate_use_shape(rec, code="NF-SB-006")
                if p.name != rec["id"] + ".json":
                    _err("NF-SB-006", "use 文件名与 id 不一致", fix=_FIX_TAMPER)
            except AppError as exc:
                invalid.append({"file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            c = counts.setdefault(rec["block_id"], {"use_count": 0, "latest_count": 0, "pinned_count": 0})
            c["use_count"] += 1
            c["latest_count" if rec["mode"] == "latest" else "pinned_count"] += 1
    elif udir.exists():
        invalid.append({"file": USES_DIR, "code": "NF-SB-006", "message": "shared-block-uses 不是普通目录"})
    ncounts: dict[str, int] = {}
    ndir = root / NOTIFICATIONS_DIR
    if ndir.is_dir() and not ndir.is_symlink():
        for p in sorted(ndir.glob("*.json")):
            try:
                _raw, rec = _read_stored_obj(p, what=p.name)
                _validate_notification_shape(rec, code="NF-SB-006")
                if p.name != rec["id"] + ".json":
                    _err("NF-SB-006", "通知文件名与 id 不一致", fix=_FIX_TAMPER)
            except AppError as exc:
                invalid.append({"file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            ncounts[rec["block_id"]] = ncounts.get(rec["block_id"], 0) + 1
    elif ndir.exists():
        invalid.append({"file": NOTIFICATIONS_DIR, "code": "NF-SB-006", "message": "shared-block-notifications 不是普通目录"})
    valid_blocks = []
    if bdir.is_dir() and not bdir.is_symlink():
        for p in sorted(bdir.iterdir()):
            if p.name == VERSIONS_DIR or p.is_dir() or not p.name.endswith(".json"):
                continue
            try:
                rec = _load_block_file(root, p)
            except AppError:
                continue
            c = counts.get(rec["id"], {"use_count": 0, "latest_count": 0, "pinned_count": 0})
            valid_blocks.append({"id": rec["id"], "title": rec["title"], "revision": rec["revision"],
                                 "digest": rec["digest"], "use_count": c["use_count"],
                                 "latest_count": c["latest_count"], "pinned_count": c["pinned_count"],
                                 "notification_count": ncounts.get(rec["id"], 0)})
    if bdir.is_dir() and not bdir.is_symlink():
        vroot = bdir / VERSIONS_DIR
        if vroot.is_symlink() or (vroot.exists() and not vroot.is_dir()):
            invalid.append({"file": _rel(root, vroot), "code": "NF-SB-006", "message": "versions 不是普通目录"})
        elif vroot.is_dir():
            stems = {p.name[:-5] for p in bdir.glob("*.json") if p.is_file() and not p.is_symlink()}
            for vp in sorted(vroot.iterdir()):
                if vp.name not in stems or vp.is_symlink() or not vp.is_dir():
                    invalid.append({"file": _rel(root, vp), "code": "NF-SB-006",
                                    "message": "versions 目录下有多余/非法条目"})
    valid_blocks.sort(key=lambda b: b["id"])
    out = {"schema": LIST_SCHEMA, "blocks": valid_blocks, "invalid": invalid, "count": len(valid_blocks),
           "invalid_count": len(invalid)}
    out["list_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- public: use / resolve / refs

@_scoped
def use_block(root: Path, block_ref: Any, *, mode: Any = "latest", revision: Any = None, kind: Any = None,
              target_id: Any = None, path: Any = None, pointer: Any = None, use_id: Any = None,
              confirm: bool = False, by: Any = None, at: Any = None) -> dict:
    root = Path(root)
    if mode not in MODES:
        _err("NF-SB-001", f"--mode 非法: {mode!r}（只允许 latest|pinned）", path="$.mode")
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    block = _load_block(root, block_ref)
    if not confirm:
        _err("NF-SB-004", "use 注册必须显式 --confirm（写闸；未写任何文件）", fix="加 --confirm 后重试",
             result={"written": False, "block_id": block["id"]})
    target = {"kind": kind, "id": target_id, "path": path, "pointer": pointer}
    _validate_target_shape(target, code="NF-SB-001")
    loc = _locate_target(root, target, stored=False)
    pinned_revision = None
    pinned_digest = None
    if mode == "pinned":
        if revision is None:
            pinned_revision = block["revision"]
        elif not _is_int(revision) or revision < 1:
            _err("NF-SB-001", "pinned 的 --revision 必须是 >=1 的整数", path="$.revision")
        else:
            pinned_revision = revision
        if pinned_revision > block["revision"]:
            _err("NF-SB-002", f"pinned revision {pinned_revision} 不存在（块 {block['id']} 当前 revision {block['revision']}）",
                 fix=_FIX_NEST + "；nf shared-block show <块> --revision N 查看可用版本",
                 result={"invalid_pinned_revision": pinned_revision, "current_revision": block["revision"]})
        resolved = _load_version(root, block, pinned_revision)
        pinned_digest = resolved["digest"]
    else:
        if revision is not None:
            _err("NF-SB-001", "latest use 不接受 --revision（要锁版本请用 --mode pinned --revision N）", path="$.revision")
        resolved = _load_version(root, block, block["revision"])
    derived = use_id_for(block["id"], target, mode, pinned_revision)
    uid = derived if use_id is None else use_id
    if not isinstance(uid, str) or not USE_ID_RE.fullmatch(uid):
        _err("NF-SB-001", f"--use-id 必须为 sbu_<16hex>，实际 {uid!r}", path="$.use_id")
    # 跨进程锁内做重复检查 + 写入，关闭「同身份并发 use」两个进程都通过检查的竞态
    lock = _acquire_write_lock(root)
    try:
        _recover_write_txn(root)
        upath = _use_path(root, uid)
        if upath.exists() or upath.is_symlink():
            _err("NF-SB-004", f"use 已存在（重复注册被拒）: {uid}", fix="每次引用用新的 use id；nf shared-block refs <块> 查看已有引用",
                 result={"duplicate": True, "use_id": uid})
        # 同身份（block+target+mode+pinned_revision）重复注册即使换了显式 id 也拒绝
        for existing, _b, _r, _l in _scan_uses(root):
            if existing["block_id"] == block["id"] and existing["target"] == target and existing["mode"] == mode \
                    and existing["pinned_revision"] == pinned_revision:
                _err("NF-SB-004", f"同一引用身份已登记（重复 use）: 已有 {existing['id']}，block={block['id']} "
                                  f"mode={mode} pinned_revision={pinned_revision} target={target['id']}@{target['path']}",
                     result={"duplicate": True, "existing_use_id": existing["id"], "use_id": uid})
        rec = {"schema": USE_SCHEMA, "id": uid, "block_id": block["id"], "mode": mode,
               "pinned_revision": pinned_revision, "pinned_digest": pinned_digest, "target": target,
               "target_digest": loc["target_digest"], "created_by": by_v, "at": at_v}
        rec["use_digest"] = digest(rec)
        _validate_use_shape(rec, code="NF-SB-001")
        _write_new_file(upath, canonical_bytes(rec))
    finally:
        lock.release()
    resolved_full = {"revision": resolved["revision"], "digest": resolved["digest"], "title": resolved["title"],
                     "body": resolved["body"]}
    out = {"schema": USE_CREATE_SCHEMA, "use": rec, "path": _rel(root, upath), "written": True,
           "block": {"id": block["id"], "title": block["title"], "revision": block["revision"],
                     "digest": block["digest"]},
           "resolved": resolved_full, "target_verified": True}
    out["use_create_digest"] = digest(out)
    return out


@_scoped
def resolve_use(root: Path, use_id: Any) -> dict:
    root = Path(root)
    use, block, resolved, loc = _load_use(root, use_id)
    out = {"schema": RESOLVE_SCHEMA, "use": use,
           "requested": {"mode": use["mode"], "pinned_revision": use["pinned_revision"],
                         "pinned_digest": use["pinned_digest"]},
           "resolved": {"block_id": block["id"], "revision": resolved["revision"], "digest": resolved["digest"],
                        "title": resolved["title"], "body": resolved["body"],
                        "is_current": resolved["revision"] == block["revision"],
                        "version_source": "current" if resolved["revision"] == block["revision"] else "archive"},
           "target": {**use["target"], "target_digest": use["target_digest"], "verified": True},
           "checks": {"use_schema": True, "use_digest": True, "target_current": True, "block_store": True,
                      "pinned_version": True}}
    out["resolve_digest"] = digest(out)
    return out


@_scoped
def refs_block(root: Path, block_ref: Any) -> dict:
    root = Path(root)
    block = _load_block(root, block_ref)
    uses_tuples = _uses_for_block(root, block["id"])
    rows: list[dict] = []
    for use, _b, resolved, _loc in sorted(uses_tuples, key=lambda t: t[0]["id"]):
        rows.append({"use_id": use["id"], "use_digest": use["use_digest"], "mode": use["mode"],
                     "pinned_revision": use["pinned_revision"], "pinned_digest": use["pinned_digest"],
                     "target": use["target"], "target_digest": use["target_digest"], "target_verified": True,
                     "created_by": use["created_by"], "at": use["at"],
                     "resolved_revision": resolved["revision"], "resolved_digest": resolved["digest"],
                     "resolved_title": resolved["title"], "resolved_body": resolved["body"],
                     "is_current": resolved["revision"] == block["revision"],
                     "up_to_date": resolved["revision"] == block["revision"]})
    notifications = _scan_notifications(root)
    use_records = [t[0] for t in uses_tuples]
    reg = _registry_digest(use_records)
    cover = None
    for n in notifications:
        if n["block_id"] == block["id"] and n["new_revision"] == block["revision"] and n["registry_digest"] == reg:
            cover = n
            break
    out = {"schema": REFS_SCHEMA,
           "block": {"id": block["id"], "title": block["title"], "revision": block["revision"],
                     "digest": block["digest"]},
           "uses": rows, "count": len(rows),
           "latest_count": sum(1 for u in use_records if u["mode"] == "latest"),
           "pinned_count": sum(1 for u in use_records if u["mode"] == "pinned"),
           "notification_coverage": {"revision": block["revision"], "registry_digest": reg,
                                     "notified": cover is not None,
                                     "notification_id": cover["id"] if cover else None}}
    out["refs_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- public: notify / notifications

@_scoped
def notify_block(root: Path, block_ref: Any, *, revision: Any = None, confirm: bool = False, by: Any = None,
                 at: Any = None, reason: Any = None) -> dict:
    root = Path(root)
    block = _load_block(root, block_ref)
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    reason_v = _reason_arg(reason)
    if not confirm:
        _err("NF-SB-004", "notify 必须显式 --confirm（写通知事件；未写任何文件）", fix="加 --confirm 后重试",
             result={"written": False, "block_id": block["id"]})
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-SB-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision != block["revision"]:
            _err("NF-SB-005", f"notify stale：--revision {revision} 不是块当前 revision {block['revision']}（零写）",
                 result={"stale": True, "block_id": block["id"], "requested_revision": revision,
                         "current_revision": block["revision"]})
    uses_tuples = _uses_for_block(root, block["id"])
    use_records = [t[0] for t in uses_tuples]
    notif = _build_notification(root, block, use_records, by_v, at_v, reason_v)
    nid = notif["id"]
    npath = _notification_path(root, nid)
    relpath = _rel(root, npath)
    already = False
    written = False
    if npath.exists() or npath.is_symlink():
        existing = _load_notification(root, nid)
        _check_notification(root, existing)
        notif = existing
        already = True
    else:
        _validate_notification_shape(notif, code="NF-SB-001")
        _write_new_file(npath, canonical_bytes(notif))
        written = True
    affected_rows = []
    unaffected_rows = []
    for e in notif["uses"]:
        if e["affected"]:
            affected_rows.append({"use_id": e["use_id"], "mode": e["mode"], "target": e["target"],
                                  "old_revision": e["old_revision"], "old_digest": e["old_digest"],
                                  "new_revision": e["new_revision"], "new_digest": e["new_digest"]})
        else:
            unaffected_rows.append({"use_id": e["use_id"], "mode": e["mode"], "target": e["target"],
                                    "revision": e["new_revision"], "digest": e["new_digest"]})
    out = {"schema": NOTIFY_SCHEMA, "notification": notif, "path": relpath, "written": written, "already": already,
           "impact": {"block_id": block["id"], "new_revision": notif["new_revision"],
                      "previous_revision": notif["previous_revision"], "affected": affected_rows,
                      "unaffected": unaffected_rows,
                      "latest_count": sum(1 for u in use_records if u["mode"] == "latest"),
                      "pinned_count": sum(1 for u in use_records if u["mode"] == "pinned")},
           "notification_digest": notif["notification_digest"]}
    out["notify_digest"] = digest(out)
    return out


def _scan_use_records_shape(root: Path) -> list[dict]:
    """只做 use 记录自身的 closed/digest 校验，不解析 target/块（供通知列表/coverage 用）。"""
    root = Path(root)
    udir = root / USES_DIR
    if not udir.exists():
        return []
    ust = _get_stat(udir)
    if ust is None or _stat.S_ISLNK(ust.st_mode) or not _stat.S_ISDIR(ust.st_mode):
        _err("NF-SB-006", f"{USES_DIR} 不是目录", fix=_FIX_TAMPER, result={"tamper": "uses dir"})
    out: list[dict] = []
    for name, est in _scan_entries(udir):
        if est is None or _stat.S_ISLNK(est.st_mode) or not _stat.S_ISREG(est.st_mode) or not name.endswith(".json"):
            _err("NF-SB-006", f"{USES_DIR} 下有多余/非法条目: {name}", fix=_FIX_TAMPER,
                 result={"tamper": "extra use entry"})
        rec = _read_use(root, name[:-5])
        out.append(rec)
    return out


@_scoped
def list_notifications(root: Path, block_ref: Any = None) -> dict:
    root = Path(root)
    blocks = _scan_block_files(root)
    use_records = _scan_use_records_shape(root)
    notifications = _scan_notifications(root)
    rows = []
    coverage = []
    invalid: list[dict] = []
    block_filter = None
    if block_ref is not None:
        block_filter = _load_block(root, block_ref)
    for b in blocks:
        if block_filter is not None and b["id"] != block_filter["id"]:
            continue
        coverage.append(_coverage_for_block(b, use_records, notifications))
    sel = [n for n in notifications
           if block_filter is None or n["block_id"] == block_filter["id"]]
    for n in sorted(sel, key=lambda x: (x["block_id"], x["new_revision"], x["id"])):
        rows.append({"id": n["id"], "block_id": n["block_id"], "block_title": n["block_title"],
                     "new_revision": n["new_revision"], "new_digest": n["new_digest"],
                     "previous_revision": n["previous_revision"], "at": n["at"], "by": n["by"],
                     "reason": n["reason"], "affected_count": len(n["affected"]),
                     "unaffected_count": len(n["unaffected"]), "notification_digest": n["notification_digest"]})
    out = {"schema": NOTIFICATIONS_SCHEMA,
           "block_id": block_filter["id"] if block_filter is not None else None,
           "notifications": rows, "coverage": coverage, "count": len(rows), "invalid": invalid}
    out["list_digest"] = digest(out)
    return out


@_scoped
def show_notification(root: Path, nid: Any) -> dict:
    root = Path(root)
    notif = _load_notification(root, nid)
    checked = _check_notification(root, notif)
    block = checked["block"]
    blocks = _scan_block_files(root)
    uses = _scan_use_records_shape(root)
    notifications = _scan_notifications(root)
    cover = _coverage_for_block(block, uses, notifications)
    reasons: list[str] = []
    if notif["new_revision"] != block["revision"]:
        reasons.append("newer_block_revision_exists")
    if notif["registry_digest"] != _registry_digest([u for u in uses if u["block_id"] == block["id"]]):
        reasons.append("registry_changed_since_notification")
    out = {"schema": NOTIFICATION_SHOW_SCHEMA, "notification": notif, "checks": checked["checks"],
           "current_revision": block["revision"],
           "is_current_revision": notif["new_revision"] == block["revision"],
           "registry_current": "registry_changed_since_notification" not in reasons,
           "coverage_notification_id": cover["notification_id"], "stale_reasons": reasons}
    out["show_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- public: verify

def _verify_error(code: str, message: str, *, result: dict | None = None):
    fix = _FIX_NEST if code == "NF-SB-002" else (_FIX_TAMPER if code == "NF-SB-006" else (
        "目标文件内容变了：用当前内容重新登记 use（新 use id）/ 重新 notify；旧记录不改不自动修复" if code == "NF-SB-003"
        else "先 notify 当前 revision 并覆盖当前引用注册表，或用 notifications --block 查看 pending；零写"))
    _err(code, message, fix=fix, result=result)


@_scoped
def verify(root: Path, target: Any = None, *, current: bool = False) -> dict:
    root = Path(root)
    scope = "store"
    target_id = None
    if target is not None:
        if not isinstance(target, str) or not target.strip():
            _err("NF-SB-001", "verify 目标不能为空", path="$.target")
        target = target.strip()
        target_id = target
        if USE_ID_RE.fullmatch(target):
            scope = "use"
        elif NOTIFICATION_ID_RE.fullmatch(target):
            scope = "notification"
        elif BLOCK_ID_RE.fullmatch(target) or title_ok(target):
            scope = "block"
        else:
            _err("NF-SB-002", f"verify 目标不存在或 id 非法: {target!r}", fix=_FIX_NEST,
                 result={"unknown_verify_target": target})
    blocks = _scan_block_files(root)
    full_uses = _scan_uses(root)  # 完整校验 use 记录 + 块/版本 + target 定位与 target_digest（stale→003）
    full_use_records = [t[0] for t in full_uses]
    notifs = _scan_notifications(root)
    if scope == "store":
        chosen_blocks, chosen_uses, chosen_notifs = blocks, full_uses, notifs
    elif scope == "block":
        bid = _block_id_from_ref(target)
        chosen_blocks = [b for b in blocks if b["id"] == bid]
        if not chosen_blocks:
            _err("NF-SB-002", f"共享块不存在: {target!r}", fix=_FIX_NEST, result={"unknown_block": bid})
        chosen_uses = [t for t in full_uses if t[0]["block_id"] == bid]
        chosen_notifs = [n for n in notifs if n["block_id"] == bid]
    elif scope == "use":
        chosen_uses = [t for t in full_uses if t[0]["id"] == target]
        if not chosen_uses:
            _err("NF-SB-002", f"use 不存在: {target!r}", fix=_FIX_NEST, result={"unknown_use": target})
        bid = chosen_uses[0][0]["block_id"]
        chosen_blocks = [b for b in blocks if b["id"] == bid]
        chosen_notifs = []
    else:  # notification
        chosen_notifs = [n for n in notifs if n["id"] == target]
        if not chosen_notifs:
            _err("NF-SB-002", f"通知不存在: {target!r}", fix=_FIX_NEST, result={"unknown_notification": target})
        bid = chosen_notifs[0]["block_id"]
        chosen_blocks = [b for b in blocks if b["id"] == bid]
        chosen_uses = []
    # 通知对块版本/use 注册表的引用完整性；use 缺失/use_digest 变化 → 007 stale
    for n in chosen_notifs:
        try:
            _check_notification(root, n, check_targets=False)
        except AppError as exc:
            if exc.code == "NF-SB-007":
                _verify_error("NF-SB-007", exc.message or "通知 stale", result=exc.result)
            raise
    pending: list[dict] = []
    if scope in ("store", "block", "use"):
        for b in chosen_blocks:
            p = _pending_for_block(b, full_use_records, notifs)
            if p is not None:
                pending.append(p)
    if current:
        if scope == "notification":
            n = chosen_notifs[0]
            b = chosen_blocks[0]
            reg = _registry_digest([u for u in full_use_records if u["block_id"] == b["id"]])
            if n["new_revision"] != b["revision"] or n["registry_digest"] != reg:
                _verify_error("NF-SB-007", f"通知 {n['id']} 不是当前 revision/当前引用注册表的通知（--current stale）",
                              result={"verified": False, "stale": True, "notification_id": n["id"],
                                      "current_revision": b["revision"], "notification_revision": n["new_revision"],
                                      "current_registry_digest": reg,
                                      "notification_registry_digest": n["registry_digest"]})
        elif pending:
            _verify_error("NF-SB-007", f"verify --current stale：{len(pending)} 个块当前 revision 的新 latest 引用尚未通知",
                          result={"verified": False, "stale": True, "pending_notifications": pending,
                                  "checks": {"notifications_current": False}})
    use_rows = []
    for rec, b, resolved, _loc in sorted(chosen_uses, key=lambda t: t[0]["id"]):
        use_rows.append({"id": rec["id"], "block_id": rec["block_id"], "mode": rec["mode"],
                         "resolved_revision": resolved["revision"], "resolved_digest": resolved["digest"],
                         "target_verified": True})
    notif_rows = []
    for n in sorted(chosen_notifs, key=lambda x: x["id"]):
        b = next((x for x in chosen_blocks if x["id"] == n["block_id"]), None)
        notif_rows.append({"id": n["id"], "block_id": n["block_id"], "new_revision": n["new_revision"],
                           "notification_digest": n["notification_digest"],
                           "is_current_revision": b is not None and n["new_revision"] == b["revision"]})
    block_rows = []
    for b in chosen_blocks:
        bu = [t[0] for t in chosen_uses if t[0]["block_id"] == b["id"]]
        block_rows.append({"id": b["id"], "title": b["title"], "revision": b["revision"], "digest": b["digest"],
                           "use_count": len(bu), "latest_count": sum(1 for u in bu if u["mode"] == "latest"),
                           "pinned_count": sum(1 for u in bu if u["mode"] == "pinned")})
    out = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope, "target": target_id,
           "current_required": bool(current),
           "checks": {"blocks": True, "versions": True, "uses": True, "targets_current": True,
                      "notifications": True, "notifications_current": len(pending) == 0},
           "counts": {"blocks": len(chosen_blocks),
                      "versions": sum(b["revision"] for b in chosen_blocks),
                      "uses": len(chosen_uses), "notifications": len(chosen_notifs),
                      "targets": len(chosen_uses)},
           "blocks": block_rows, "uses": use_rows, "notifications": notif_rows,
           "pending_notifications": pending}
    out["verify_digest"] = digest(out)
    return out
def title_ok(s: str) -> bool:
    return _valid_title(s)
