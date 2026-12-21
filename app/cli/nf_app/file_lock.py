"""跨进程 advisory 文件锁（nf-file-lock/1）。

机制：O_CREAT|O_EXCL 创建锁文件，内容是 JSON 元数据（lock_id/pid/host/acquired_at/lease_seconds/expires_at）。
所有对锁文件的读-判-改-删都在短命 guard 锁（<lock>.guard，同样 O_EXCL）内进行，避免租约回收/续租竞态。
- acquire：超时内轮询；见 lease 过期（或损坏且超过宽限）的旧锁则回收；
- renew：仅当 lock_id 仍是自己的且未过期才延长 lease（过期即 LockNotHeld）；
- release：仅当 lock_id 仍是自己的才删除（不会误删新持有者的锁）；
- 锁文件自身带 pid/主机/获取时间/租约到期时间，便于诊断与陈旧回收。

边界：这是本地文件系统上的 advisory 锁，不是分布式锁；不阻止不配合的写入方。
租约到期的持有者若继续写，互斥性不保证——关键写入前应 renew()/assert_held()。
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import tempfile
import time
from pathlib import Path
from typing import Any

LOCK_FORMAT = "nf-file-lock/1"
GUARD_STALE_SECONDS = 10.0
CORRUPT_STALE_SECONDS = 5.0


class LockError(RuntimeError):
    """文件锁错误基类。"""


class LockTimeout(TimeoutError):
    """在 timeout 内未能取得锁。"""


class LockNotHeld(LockError):
    """本句柄未持有锁、租约已过期或锁已被回收。"""


def _now() -> float:
    return time.time()


def _read_lock_file(path: Path) -> tuple[bool, Any]:
    """返回 (文件是否存在, 解析出的对象或 None)。不抛 FileNotFoundError。"""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return False, None
    except OSError:
        return True, None
    try:
        return True, json.loads(raw.decode("utf-8"))
    except Exception:
        return True, None


def _valid_lock_info(info: Any) -> bool:
    if not isinstance(info, dict):
        return False
    if info.get("format") != LOCK_FORMAT:
        return False
    if not isinstance(info.get("lock_id"), str) or not info["lock_id"]:
        return False
    if not isinstance(info.get("pid"), int) or isinstance(info.get("pid"), bool):
        return False
    expires = info.get("expires_at")
    if not isinstance(expires, (int, float)) or isinstance(expires, bool):
        return False
    if expires != expires or expires in (float("inf"), float("-inf")):
        return False
    return True


def _pid_alive(pid: int) -> bool:
    """尽量判断本机 pid 是否仍存活；无法判断时保守返回 True（不误回收）。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k32.GetExitCodeProcess.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                err = ctypes.get_last_error()
                # ERROR_ACCESS_DENIED：进程存在但无权查询 → 保守视为存活；其他错误视为不存在
                return err == 5
            try:
                code = wintypes.DWORD(0)
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return True
                return code.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _safe_unlink(path: Path, *, attempts: int = 60, delay: float = 0.005) -> bool:
    """Windows 删除挂起/共享冲突（PermissionError）时短重试；不存在视为成功。"""
    for i in range(max(1, int(attempts))):
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if i + 1 >= max(1, int(attempts)):
                return False
            time.sleep(delay)
    return False


class _Guard:
    """锁元数据操作的短命 O_EXCL 互斥守卫（带 owner token，释放只删自己的 guard）。

    Windows 竞态修复：O_EXCL 创建遇到删除挂起/共享冲突可能抛 PermissionError（不是 FileExistsError）——
    必须按「guard 忙」等待重试而不是冒泡；释放时只删 token 仍属于本进程的 guard，并对 unlink 的瞬态
    PermissionError 做短重试，避免偶发 .guard 残留；同时不能误删已被 stale 回收后别人新建的 guard。
    """

    def __init__(self, path: Path, timeout: float = 2.0) -> None:
        self.path = path
        self.timeout = max(0.05, float(timeout))
        self._owned = False
        self.token = secrets.token_hex(8)

    def __enter__(self) -> "_Guard":
        deadline = time.monotonic() + self.timeout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            created_fd = -1
            try:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                created_fd = os.open(str(self.path), flags, 0o600)
            except FileExistsError:
                pass
            except PermissionError:
                # Windows：目标处于删除挂起/共享冲突时 O_EXCL 会抛 PermissionError；按 busy 重试
                pass
            else:
                try:
                    data = json.dumps({"pid": os.getpid(), "at": _now(), "token": self.token},
                                      ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    view = memoryview(data)
                    while view:
                        n = os.write(created_fd, view)
                        if n <= 0:  # pragma: no cover
                            raise OSError("写入未推进")
                        view = view[n:]
                    os.fsync(created_fd)
                except BaseException:
                    try:
                        os.close(created_fd)
                    except OSError:
                        pass
                    _safe_unlink(self.path, attempts=20, delay=0.002)
                    raise
                os.close(created_fd)
                self._owned = True
                return self
            # busy: 必要时回收陈旧 guard（先确认 mtime/token 未变化，尽量减少 stale 回收竞态）
            try:
                st = self.path.stat()
            except FileNotFoundError:
                continue  # 已被释放/删除，立即重试创建
            except OSError:
                st = None
            if st is not None and (_now() - st.st_mtime > GUARD_STALE_SECONDS):
                try:
                    raw = self.path.read_bytes()
                    st2 = self.path.stat()
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
                else:
                    if st2.st_mtime_ns == st.st_mtime_ns:
                        try:
                            old = json.loads(raw.decode("utf-8"))
                            old_token = old.get("token") if isinstance(old, dict) else None
                        except Exception:
                            old_token = None
                        # 再次 stat 确认仍是同一份陈旧 guard，再尝试回收（token 信息仅用于校验/记录）
                        if old_token is None or (_now() - float(st2.st_mtime) > GUARD_STALE_SECONDS):
                            _safe_unlink(self.path, attempts=3, delay=0.002)
                            continue
            if time.monotonic() >= deadline:
                raise LockTimeout(f"无法取得锁守卫（guard 超时）: {self.path}")
            time.sleep(0.005)

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._owned:
            return
        self._owned = False
        # 只删 token 仍属于自己的 guard；PermissionError（另一进程 stat/删除挂起窗口）短重试到消失
        for i in range(80):
            try:
                raw = self.path.read_bytes()
            except FileNotFoundError:
                return
            except OSError:
                if i + 1 >= 80:
                    return
                time.sleep(0.005)
                continue
            try:
                obj = json.loads(raw.decode("utf-8"))
            except Exception:
                return
            if not isinstance(obj, dict) or obj.get("token") != self.token:
                return  # 守卫已被 stale 回收并被新持有者重建：绝不误删
            if _safe_unlink(self.path, attempts=1, delay=0.0):
                return
            if i + 1 < 80:
                time.sleep(0.005)


def _atomic_replace(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".nf-lock-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        fd = -1
        os.replace(tmp, path)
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


class FileLock:
    """跨进程 advisory 文件锁上下文管理器。

    with FileLock(path, timeout=10, lease=30):
        ...  # 仅在 with 体内持有
    同一句柄重复 acquire 会抛 LockError；release 幂等。
    """

    def __init__(self, path: Any, *, timeout: float = 10.0, lease: float = 30.0, poll: float = 0.02) -> None:
        if timeout < 0:
            raise ValueError("timeout 必须 >= 0")
        if lease <= 0:
            raise ValueError("lease 必须 > 0")
        if poll <= 0:
            raise ValueError("poll 必须 > 0")
        self.path = Path(path)
        self.timeout = float(timeout)
        self.lease = float(lease)
        self.poll = float(poll)
        self.guard_path = Path(str(self.path) + ".guard")
        self.lock_id: str | None = None
        self._acquired = False
        self._info: dict | None = None

    @property
    def acquired(self) -> bool:
        return self._acquired

    def _guard(self, timeout: float | None = None) -> _Guard:
        return _Guard(self.guard_path, timeout=2.0 if timeout is None else timeout)

    def acquire(self) -> "FileLock":
        if self._acquired:
            raise LockError("该句柄已持有锁（不支持同句柄重入）")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout
        while True:
            busy_owner: dict | None = None
            with self._guard():
                exists, info = _read_lock_file(self.path)
                now = _now()
                if exists:
                    stale = False
                    if _valid_lock_info(info):
                        stale = float(info["expires_at"]) <= now
                        if not stale and info.get("host") == socket.gethostname() and isinstance(info.get("pid"), int):
                            # 同机持有进程已死（如 os._exit 硬崩）：立即按陈旧锁回收，不必等 lease 到期
                            stale = not _pid_alive(int(info["pid"]))
                    else:
                        try:
                            mtime = self.path.stat().st_mtime
                            stale = (now - mtime) > CORRUPT_STALE_SECONDS
                        except FileNotFoundError:
                            exists = False
                        except OSError:
                            stale = False
                    if exists and stale:
                        try:
                            self.path.unlink()
                        except FileNotFoundError:
                            pass
                        exists = False
                    elif exists:
                        busy_owner = info if isinstance(info, dict) else {}
                if not exists:
                    token = secrets.token_hex(16)
                    created = _now()
                    new_info = {
                        "format": LOCK_FORMAT,
                        "lock_id": token,
                        "pid": os.getpid(),
                        "host": socket.gethostname(),
                        "acquired_at": created,
                        "lease_seconds": self.lease,
                        "expires_at": created + self.lease,
                    }
                    data = json.dumps(new_info, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    try:
                        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                        fd = os.open(str(self.path), flags, 0o600)
                    except (FileExistsError, PermissionError):  # pragma: no cover - guard 下不应发生；Windows 删除挂起窗口
                        busy_owner = {}
                    else:
                        try:
                            view = memoryview(data)
                            while view:
                                n = os.write(fd, view)
                                if n <= 0:  # pragma: no cover
                                    raise OSError("写入未推进")
                                view = view[n:]
                            os.fsync(fd)
                        except BaseException:
                            os.close(fd)
                            try:
                                self.path.unlink(missing_ok=True)
                            except OSError:
                                pass
                            raise
                        os.close(fd)
                        self.lock_id = token
                        self._info = new_info
                        self._acquired = True
                        return self
            if time.monotonic() >= deadline:
                detail = ""
                if busy_owner:
                    detail = f" owner_pid={busy_owner.get('pid')} expires_at={busy_owner.get('expires_at')}"
                raise LockTimeout(f"等待文件锁超时（{self.timeout:g}s）: {self.path}{detail}")
            remaining = max(0.0, deadline - time.monotonic())
            time.sleep(min(self.poll, remaining) if remaining > 0 else self.poll)

    def renew(self, *, lease: float | None = None) -> dict:
        """续租；仅当锁仍是自己的且未过期。过期/被回收 → LockNotHeld。"""
        if not self._acquired or self.lock_id is None:
            raise LockNotHeld("本句柄未持有锁，无法续租")
        new_lease = self.lease if lease is None else float(lease)
        if new_lease <= 0:
            raise ValueError("lease 必须 > 0")
        with self._guard():
            exists, info = _read_lock_file(self.path)
            now = _now()
            if not exists or not _valid_lock_info(info) or info.get("lock_id") != self.lock_id:
                self._acquired = False
                raise LockNotHeld("锁已丢失/被回收（lock_id 不匹配）")
            if float(info["expires_at"]) <= now:
                self._acquired = False
                raise LockNotHeld("租约已过期，拒绝续租（需重新 acquire）")
            new_info = dict(info)
            new_info["lease_seconds"] = new_lease
            new_info["expires_at"] = now + new_lease
            data = json.dumps(new_info, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
            _atomic_replace(self.path, data, 0o600)
            self._info = new_info
            return dict(new_info)

    def release(self) -> bool:
        """释放锁；仅删除 lock_id 属于自己的锁。返回是否实际删除。幂等。"""
        if not self._acquired or self.lock_id is None:
            return False
        removed = False
        try:
            with self._guard():
                exists, info = _read_lock_file(self.path)
                if exists and _valid_lock_info(info) and info.get("lock_id") == self.lock_id:
                    if _safe_unlink(self.path, attempts=40, delay=0.005):
                        removed = True
        finally:
            self._acquired = False
            self._info = None
        return removed

    def assert_held(self) -> None:
        """校验当前仍持有未过期锁，否则 LockNotHeld。"""
        if not self.is_held():
            raise LockNotHeld("未持有有效锁（未获取/已释放/已过期/被回收）")

    def is_held(self) -> bool:
        if not self._acquired or self.lock_id is None:
            return False
        try:
            exists, info = _read_lock_file(self.path)
        except OSError:
            return False
        if not exists or not _valid_lock_info(info) or info.get("lock_id") != self.lock_id:
            self._acquired = False
            return False
        if float(info["expires_at"]) <= _now():
            self._acquired = False
            return False
        return True

    def info(self) -> dict | None:
        """返回当前锁文件里的元数据副本（不存在/损坏返回 None）。"""
        exists, info = _read_lock_file(self.path)
        return dict(info) if exists and _valid_lock_info(info) else None

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.release()
        except (LockError, LockTimeout, OSError):  # pragma: no cover - 释放失败不遮蔽 with 体内异常
            pass

    def __del__(self) -> None:  # pragma: no cover - 仅兜底，显式 with/release 为准
        try:
            if self._acquired:
                self.release()
        except Exception:
            pass


def inspect_lock(path: Any) -> dict:
    """只读查看锁状态：exists/valid/expired/owner 元数据。"""
    target = Path(path)
    exists, info = _read_lock_file(target)
    valid = bool(exists and _valid_lock_info(info))
    expired = bool(valid and float(info["expires_at"]) <= _now())
    return {"path": str(target), "exists": exists, "valid": valid, "expired": expired, "info": info if valid else None}
