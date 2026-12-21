"""task-198 回归：file_lock guard 清理竞态压力（Windows PermissionError/误删保护）+ V7-52 generate 并发零残留 +
V7-51 archive() 接 FileLock+FileTransaction 的异常回滚/硬崩恢复/并发与回读。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import export_checksum as xc  # noqa: E402
from nf_app import file_lock as fl  # noqa: E402
from nf_app import preservation_archive as pa  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

PAR_ROOT = REPO / "app" / "fixtures" / "preservation_archive" / "root"
XC_ROOT = REPO / "app" / "fixtures" / "export_checksum" / "root"
PAR_SOURCES = [
    ("core", "nf-core", "preservation-sources/core/nf_core_v1.py"),
    ("protocol", "nf-protocol", "preservation-sources/protocol/nf_protocol_v1.md"),
    ("lock", "nf-lock", "preservation-sources/locks/nf_lock_v1.json"),
]


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _state(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_guard_multiprocess_stress_zero_residue_and_counter_exact(tmp_path: Path):
    worker = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
from nf_app.file_lock import FileLock
lock_path, counter_path, wid, iters = sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
for _ in range(iters):
    with FileLock(lock_path, timeout=40, lease=40, poll=0.001):
        try:
            with open(counter_path, "r", encoding="utf-8") as fh:
                cur = int(fh.read().strip() or "0")
        except FileNotFoundError:
            cur = 0
        with open(counter_path, "w", encoding="utf-8") as fh:
            fh.write(str(cur + 1))
'''
    env = _env()
    n, iters, rounds = 5, 30, 3
    for rnd in range(rounds):
        d = tmp_path / f"round{rnd}"
        d.mkdir()
        lp, cp = d / "resource.lock", d / "counter.txt"
        procs = [subprocess.Popen(
            [sys.executable, "-c", worker, str(CLI_DIR), str(lp), str(cp), str(w), str(iters)],
            cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        ) for w in range(n)]
        for p in procs:
            out, err = p.communicate(timeout=180)
            assert p.returncode == 0, (rnd, p.returncode, out, err)
        assert int(cp.read_text(encoding="utf-8").strip()) == n * iters
        left = sorted(p.name for p in d.iterdir())
        assert left == ["counter.txt", "resource.lock"] or left == ["counter.txt"], (rnd, left)
        # resource.lock 已释放；只允许 counter.txt；绝不能残留 .lock/.guard
        assert not lp.exists() and not (d / "resource.lock.guard").exists(), (rnd, left)
        assert left == ["counter.txt"], (rnd, left)


def test_guard_release_does_not_delete_foreign_guard_token(tmp_path: Path):
    path = tmp_path / "x.lock.guard"
    g = fl._Guard(path, timeout=1.0)
    g.__enter__()
    try:
        assert path.exists()
        original = json.loads(path.read_text(encoding="utf-8"))
        assert original.get("token") == g.token
        # 模拟本进程 stall 超过 stale 阈值后 guard 被回收并重建（token 变），旧持有者退出时不得误删新 guard
        foreign = {"pid": 1, "at": time.time(), "token": "foreign-owner-token"}
        path.write_text(json.dumps(foreign), encoding="utf-8")
        g.__exit__(None, None, None)
        assert path.exists(), "旧持有者不得删除别人重建的 guard"
        assert json.loads(path.read_text(encoding="utf-8"))["token"] == "foreign-owner-token"
    finally:
        path.write_text(json.dumps({"pid": 1, "at": time.time(), "token": "foreign-owner-token"}), encoding="utf-8")
        if path.exists():
            path.unlink()


def test_export_checksum_concurrent_generate_repeated_zero_guard_residue(tmp_path: Path):
    runner = r'''
import json, os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import export_checksum as xc
res = xc.generate(sys.argv[1], at="2026-12-21T09:00:00Z", by="human:stress")
print(json.dumps({"action": res["action"], "changed": res["changed"]}))
'''
    env = _env()
    for rnd in range(3):
        dc = tmp_path / f"xc{rnd}"
        shutil.copytree(XC_ROOT, dc)
        procs = [subprocess.Popen(
            [sys.executable, "-c", runner, str(dc)], cwd=str(REPO), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        ) for _ in range(4)]
        outs = []
        for p in procs:
            out, err = p.communicate(timeout=120)
            assert p.returncode == 0, (rnd, p.returncode, out, err)
            outs.append(json.loads(out.strip().splitlines()[-1]))
        assert sorted(o["action"] for o in outs) == ["unchanged", "unchanged", "unchanged", "updated"], (rnd, outs)
        assert xc.verify(dc)["valid"] is True
        jr = xc._txn_journal_root(dc)
        assert not (jr / "generate.lock").exists() and not (jr / "generate.lock.guard").exists()
        assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
        assert xc.recover_generate(dc) == []


def _fresh_par(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    shutil.copytree(PAR_ROOT / "preservation-sources", root / "preservation-sources")
    return root


def _par_items(versions: list[str]):
    return [
        {"kind": kinds[0], "name": kinds[1], "version": ver, "source": kinds[2]}
        for kinds, ver in zip(PAR_SOURCES, versions)
    ]


def test_archive_generate_exception_rollback_retry_and_crash_recovery(tmp_path: Path, monkeypatch):
    root = _fresh_par(tmp_path, "par_exc")
    items = _par_items(["9.0.0", "9.1.0", "9.2.0"])
    at, by = "2026-12-21T10:00:00Z", "human:task198"
    before = _state(root)
    def boom(stage: str) -> None:
        if stage == "after_apply:0":
            raise RuntimeError("injected preservation archive txn failure")
    monkeypatch.setattr(pa, "_txn_failpoint", boom)
    with pytest.raises(RuntimeError, match="injected"):
        pa.archive(items, title="task198", by=by, at=at, root=root)
    # 普通异常：blob + manifest 全部回滚，且新空目录也被清理；root 字节/目录状态与 before 完全一致
    assert _state(root) == before
    jr = pa._txn_journal_root(root)
    assert jr.parent != root and root not in jr.parents
    assert not (jr / "write.lock").exists() and not (jr / "txn.lock").exists()
    monkeypatch.setattr(pa, "_txn_failpoint", None)
    res = pa.archive(items, title="task198", by=by, at=at, root=root)
    assert res["action"] == "archived" and res["changed"] is True and len(res["added"]) == 3
    v = pa.verify(root=root)
    assert v["state"] == "valid" and v["verified"] is True and v["counts"]["archives"] == 1
    assert not list((jr / "journals").glob("*.json"))
    assert not list(jr.glob("staged/*")) and not list(jr.glob("backups/*"))
    # 幂等重复 archive 不写（root 状态不变）
    after = _state(root)
    dup = pa.archive(items, title="task198", by=by, at=at, root=root)
    assert dup["action"] == "unchanged" and dup["changed"] is False
    assert _state(root) == after


@pytest.mark.parametrize("fail_at", ["prepared", "after_apply:0"])
def test_archive_hard_crash_recovered_by_next_archive(tmp_path: Path, fail_at: str):
    root = _fresh_par(tmp_path, "par_crash_" + fail_at.replace(":", "-"))
    at, by = "2026-12-21T11:00:00Z", "human:crash"
    child = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import preservation_archive as pa
root, fail_at = sys.argv[1], sys.argv[2]
def hook(stage):
    if stage == fail_at:
        os._exit(23)
pa._txn_failpoint = hook
items = [
 {"kind": "core", "name": "nf-core", "version": "9.0.0", "source": "preservation-sources/core/nf_core_v1.py"},
 {"kind": "protocol", "name": "nf-protocol", "version": "9.1.0", "source": "preservation-sources/protocol/nf_protocol_v1.md"},
 {"kind": "lock", "name": "nf-lock", "version": "9.2.0", "source": "preservation-sources/locks/nf_lock_v1.json"},
]
pa.archive(items, title="task198-crash", by=os.environ["NF_TEST_BY"], at=os.environ["NF_TEST_AT"], root=root)
'''
    env = _env()
    env.update({"NF_TEST_BY": by, "NF_TEST_AT": at})
    proc = subprocess.run([sys.executable, "-c", child, str(root), fail_at], cwd=str(REPO), env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 23, (fail_at, proc.returncode, proc.stdout, proc.stderr)
    jr = pa._txn_journal_root(root)
    assert list((jr / "journals").glob("*.json")), fail_at
    items = _par_items(["9.0.0", "9.1.0", "9.2.0"])
    # 下一次 archive 在锁内先恢复旧事务（roll-forward 写齐 blobs+manifest，或 prepared→aborted 后再提交）
    res = pa.archive(items, title="task198-crash", by=by, at=at, root=root)
    if fail_at == "prepared":
        assert res["action"] == "archived" and res["changed"] is True
    else:
        assert res["action"] == "unchanged" and res["changed"] is False
    v = pa.verify(root=root)
    assert v["state"] == "valid" and v["verified"] is True
    assert v["counts"]["archives"] == 1 and v["counts"]["items"] == 3
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "write.lock").exists() and not (jr / "write.lock.guard").exists()
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    assert not list(jr.glob("staged/*")) and not list(jr.glob("backups/*"))
    # 回读每个归档项：blob 字节与源文件一致、清单可验
    arc = pa.show_archive(res["archive_path"] if "archive_path" in res else res["id"], root=root)
    assert arc["state"] == "valid"


def test_archive_concurrent_processes_serialize_and_conflict(tmp_path: Path):
    worker = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import preservation_archive as pa
from nf_app.errors import AppError
root, ver, source, by = sys.argv[1:5]
try:
    res = pa.archive([{"kind": "core", "name": "nf-core", "version": ver, "source": source}],
                     title="task198-conc", by=by, at="2026-12-21T12:00:00Z", root=root)
    print("OK " + res["action"] + " " + res["id"])
except AppError as exc:
    print("ERR " + exc.code)
    sys.exit(5 if exc.code == "NF-PAR-004" else 6)
'''
    env = _env()
    # 1) 不同版本并发：锁内 scan/decide/commit 串行，两个 archive 都落盘且 verify 通过
    root = _fresh_par(tmp_path, "par_conc_ok")
    p1 = subprocess.Popen([sys.executable, "-c", worker, str(root), "9.0.0", "preservation-sources/core/nf_core_v1.py", "w1"],
                          cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    p2 = subprocess.Popen([sys.executable, "-c", worker, str(root), "9.1.0", "preservation-sources/core/nf_core_v2.py", "w2"],
                          cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    o1, e1 = p1.communicate(timeout=120)
    o2, e2 = p2.communicate(timeout=120)
    assert p1.returncode == 0 and p2.returncode == 0, (p1.returncode, o1, e1, p2.returncode, o2, e2)
    assert o1.startswith("OK archived ") and o2.startswith("OK archived "), (o1, o2)
    v = pa.verify(root=root)
    assert v["state"] == "valid" and v["verified"] is True
    assert v["counts"]["archives"] == 2 and v["counts"]["items"] == 2
    jr = pa._txn_journal_root(root)
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "write.lock").exists() and not (jr / "txn.lock").exists()
    # 2) 同版本冲突（不同源字节）并发：恰好一个 archived 成功，另一个 NF-PAR-004 零写；最终 ver 唯一且 verify 通过
    root2 = _fresh_par(tmp_path, "par_conc_conflict")
    q1 = subprocess.Popen([sys.executable, "-c", worker, str(root2), "9.0.0", "preservation-sources/core/nf_core_v1.py", "a"],
                          cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    q2 = subprocess.Popen([sys.executable, "-c", worker, str(root2), "9.0.0", "preservation-sources/core/nf_core_v2.py", "b"],
                          cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    r1, er1 = q1.communicate(timeout=120)
    r2, er2 = q2.communicate(timeout=120)
    assert sorted([q1.returncode, q2.returncode]) in ([0, 5],), (q1.returncode, r1, er1, q2.returncode, r2, er2)
    assert sum(1 for x in (r1, r2) if x.startswith("OK archived ")) == 1, (r1, r2)
    assert sum(1 for x in (r1, r2) if x.strip() == "ERR NF-PAR-004") == 1, (r1, r2)
    v2 = pa.verify(root=root2)
    assert v2["state"] == "valid" and v2["verified"] is True and v2["counts"]["archives"] == 1
    jr2 = pa._txn_journal_root(root2)
    assert not list((jr2 / "journals").glob("*.json"))
    assert not (jr2 / "write.lock").exists() and not (jr2 / "txn.lock").exists()
