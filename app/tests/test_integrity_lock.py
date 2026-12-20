"""跨进程 advisory 文件锁（nf-file-lock/1）真实测试。

覆盖：O_EXCL 锁文件元数据（lock_id/pid/host/acquired_at/lease/expires_at）、超时、续租、
租约过期后的陈旧回收、旧持有者不能误删/续租新锁、损坏锁 fail-closed + 过期恢复，
以及真实多子进程竞争下临界区严格串行、计数器无丢失更新。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app.file_lock import FileLock, LockNotHeld, LockTimeout, inspect_lock  # noqa: E402

WORKER = """
import os, sys, time
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app.file_lock import FileLock
lock_path, counter_path, log_path, wid, iters = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])

def append_log(line):
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
    fd = os.open(log_path, flags, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)

for i in range(iters):
    with FileLock(lock_path, timeout=40, lease=40, poll=0.003):
        append_log("enter " + wid + "\\n")
        try:
            with open(counter_path, "r", encoding="utf-8") as handle:
                current = int(handle.read().strip() or "0")
        except FileNotFoundError:
            current = 0
        time.sleep(0.004)
        with open(counter_path, "w", encoding="utf-8") as handle:
            handle.write(str(current + 1))
        append_log("exit " + wid + "\\n")
"""


def test_basic_acquire_metadata_renew_release(tmp_path: Path):
    path = tmp_path / "sub" / "resource.lock"
    assert inspect_lock(path) == {"path": str(path), "exists": False, "valid": False, "expired": False, "info": None}
    lock = FileLock(path, timeout=1.0, lease=10.0)
    assert lock.acquire() is lock
    assert lock.acquired and lock.is_held()
    lock.assert_held()
    assert path.exists()
    meta = lock.info()
    assert meta is not None and meta["format"] == "nf-file-lock/1"
    assert meta["lock_id"] == lock.lock_id and len(lock.lock_id) == 32
    assert meta["pid"] == os.getpid() and isinstance(meta["host"], str) and meta["host"]
    assert meta["lease_seconds"] == 10.0
    assert abs(meta["expires_at"] - meta["acquired_at"] - 10.0) < 1e-6
    viewed = inspect_lock(path)
    assert viewed["exists"] and viewed["valid"] and viewed["expired"] is False
    assert viewed["info"]["lock_id"] == lock.lock_id
    # 锁文件内容是合法 JSON（单对象），不是空文件
    raw = path.read_text(encoding="utf-8")
    assert raw.startswith("{") and raw.endswith("}")
    # 续租：过期时间推进、lock_id/pid 保持不变
    old_expiry = meta["expires_at"]
    renewed = lock.renew(lease=20.0)
    assert renewed["lock_id"] == lock.lock_id and renewed["lease_seconds"] == 20.0
    assert renewed["expires_at"] > old_expiry
    assert lock.is_held() and lock.info()["expires_at"] == renewed["expires_at"]
    # 同一句柄重复 acquire 拒绝
    with pytest.raises(Exception):
        lock.acquire()
    assert lock.release() is True
    assert lock.release() is False
    assert not lock.acquired and not lock.is_held()
    with pytest.raises(LockNotHeld):
        lock.assert_held()
    assert not path.exists()
    # 不残留 guard 临时锁
    assert not Path(str(path) + ".guard").exists()


def test_timeout_while_held_and_message_has_owner(tmp_path: Path):
    path = tmp_path / "busy.lock"
    holder = FileLock(path, timeout=1.0, lease=30.0)
    holder.acquire()
    waiter = FileLock(path, timeout=0.18, lease=5.0, poll=0.02)
    started = time.monotonic()
    with pytest.raises(LockTimeout) as exc_info:
        waiter.acquire()
    elapsed = time.monotonic() - started
    assert 0.15 <= elapsed < 3.0, elapsed
    assert "owner_pid=" in str(exc_info.value) and str(os.getpid()) in str(exc_info.value)
    assert not waiter.acquired and waiter.lock_id is None
    assert not path.with_name(path.name + ".guard").exists()
    # 等待者超时失败不能破坏持有者的锁
    assert holder.is_held() and holder.info()["lock_id"] == holder.lock_id
    assert inspect_lock(path)["info"]["lock_id"] == holder.lock_id
    holder.release()
    # 释放后 waiter 可重新获取（同一句柄，重新 acquire 合法）
    assert waiter.acquire() is waiter
    assert waiter.release() is True
    assert not path.exists()


def test_stale_recovery_and_old_holder_cannot_release_or_renew(tmp_path: Path):
    path = tmp_path / "lease.lock"
    old = FileLock(path, timeout=1.0, lease=0.2, poll=0.01)
    old.acquire()
    old_id = old.lock_id
    time.sleep(0.4)
    new = FileLock(path, timeout=2.0, lease=10.0, poll=0.01)
    new.acquire()
    assert new.lock_id != old_id and new.is_held()
    # 旧持有者此时尚未知自己过期；release 不能误删新锁
    assert old.release() is False
    assert new.is_held() and inspect_lock(path)["info"]["lock_id"] == new.lock_id
    assert path.exists()
    # 旧持有者 renew 必须失败（既已释放也拒绝续租）
    with pytest.raises(LockNotHeld):
        old.renew()
    # 过期但尚未被回收的句柄：renew 失败（锁文件仍在，但租约已过期）
    expiring = FileLock(path, timeout=1.0, lease=0.15, poll=0.01)
    new.release()
    expiring.acquire()
    time.sleep(0.32)
    with pytest.raises(LockNotHeld):
        expiring.renew()
    assert not expiring.acquired
    assert expiring.release() is False
    # 下次 acquire 回收已过期锁
    final = FileLock(path, timeout=1.0, lease=5.0)
    final.acquire()
    assert final.is_held()
    final.assert_held()
    final.release()
    assert not path.exists() and not Path(str(path) + ".guard").exists()


def test_corrupt_lock_file_is_fail_closed_then_recovered_after_grace(tmp_path: Path):
    path = tmp_path / "corrupt.lock"
    path.write_bytes(b"{not valid json")
    waiter = FileLock(path, timeout=0.15, lease=5.0, poll=0.02)
    with pytest.raises(LockTimeout):
        waiter.acquire()
    assert path.exists()
    # 超过损坏宽限期（mtime 老旧）后按陈旧锁回收
    old_time = time.time() - 60
    os.utime(path, (old_time, old_time))
    lock = FileLock(path, timeout=1.0, lease=5.0)
    lock.acquire()
    assert lock.is_held()
    info = inspect_lock(path)
    assert info["valid"] and info["info"]["lock_id"] == lock.lock_id
    lock.release()
    # 空文件同样按损坏锁处理，不会被视为合法空锁
    path.write_bytes(b"")
    with pytest.raises(LockTimeout):
        FileLock(path, timeout=0.1).acquire()
    os.utime(path, (old_time, old_time))
    recovery = FileLock(path, timeout=1.0)
    recovery.acquire()
    recovery.release()
    assert not path.exists()


def test_real_subprocess_mutual_exclusion(tmp_path: Path):
    lock_path = tmp_path / "shared.lock"
    counter_path = tmp_path / "counter.txt"
    log_path = tmp_path / "events.log"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env.setdefault("PYTHONUTF8", "1")
    workers, iters = 4, 4
    procs = []
    for wid in range(workers):
        procs.append(subprocess.Popen(
            [sys.executable, "-c", WORKER, str(lock_path), str(counter_path), str(log_path), f"w{wid}", str(iters)],
            cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ))
    for proc in procs:
        out, err = proc.communicate(timeout=120)
        assert proc.returncode == 0, (proc.returncode, out, err)
    assert int(counter_path.read_text(encoding="utf-8").strip()) == workers * iters
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 * workers * iters
    depth = 0
    current = None
    for line in lines:
        kind, wid = line.split()
        if kind == "enter":
            assert depth == 0 and current is None, lines
            depth = 1
            current = wid
        else:
            assert kind == "exit", line
            assert depth == 1 and current == wid, lines
            depth = 0
            current = None
    assert depth == 0 and current is None
    assert not lock_path.exists()
    assert not Path(str(lock_path) + ".guard").exists()
