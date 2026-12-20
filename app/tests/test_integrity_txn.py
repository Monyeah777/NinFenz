"""多文件事务（staging/journal/commit/rollback/crash recovery/idempotent）真实测试。

覆盖：多文件原子替换 + 不伤无关文件、前置条件/越界/重复/目录目标拒绝、
普通异常故障注入立即全量回滚并可用同一 txid 重试、真实子进程 os._exit 硬崩后的
roll-forward（含 prepared→aborted、committing 续做、恢复中再崩可重入）、
staged blobs 缺失/损坏时用 backups 全量回滚、重复 recover 幂等、
已提交 txid 幂等重放/冲突拒绝，以及真实多进程事务经文件锁串行（含同目标竞争一胜一败）。
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import file_txn as ft  # noqa: E402
from nf_app.canonical import sha256_hex  # noqa: E402
from nf_app.file_txn import FileTransaction, TxnError, list_transactions, recover_transactions  # noqa: E402

CRASH_WORKER = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app.file_txn import FileTransaction
base, jr, txid, fail_at = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
def failpoint(stage):
    if stage == fail_at:
        os._exit(23)
tx = FileTransaction(base, journal_root=jr, txid=txid, lock_timeout=30, lease=30)
tx.stage("a.txt", "A-new")
tx.stage("sub/b.txt", "B-new")
tx.stage("created/c.txt", "C-new")
tx.stage("d.txt", None)
tx.commit(failpoint=failpoint)
'''

CONCURRENT_TXN_WORKER = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app.file_txn import FileTransaction
base, jr, wid = sys.argv[1], sys.argv[2], sys.argv[3]
tx = FileTransaction(base, journal_root=jr, lock_timeout=40, lease=40)
tx.stage("w" + wid + ".txt", "worker-" + wid + "-" + ("x" * 200))
receipt = tx.commit()
print(receipt["state"] + " " + receipt["txid"])
'''

CONFLICT_WORKER = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app.file_txn import FileTransaction, TxnError
base, jr, wid, old_sha = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
tx = FileTransaction(base, journal_root=jr, lock_timeout=40, lease=40)
tx.stage("other-" + wid + ".txt", "side-" + wid)
tx.stage("shared.txt", "winner-" + wid, expected_sha256=old_sha)
try:
    receipt = tx.commit()
    print("OK " + wid + " " + receipt["txid"])
except TxnError:
    print("CONFLICT " + wid)
    sys.exit(7)
'''


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env.setdefault("PYTHONUTF8", "1")
    return env


def _spawn(script: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", script, *args],
        cwd=str(REPO), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _setup_crash_base(base: Path) -> None:
    base.mkdir(parents=True, exist_ok=True)
    (base / "a.txt").write_bytes(b"A0")
    (base / "b.txt").write_bytes(b"B0")
    (base / "d.txt").write_bytes(b"D0")
    (base / "unrelated.bin").write_bytes(b"\x00UNRELATED\xff")


def _assert_crash_final(base: Path, jr: Path, txid: str) -> None:
    assert (base / "a.txt").read_bytes() == b"A-new"
    assert (base / "sub" / "b.txt").read_bytes() == b"B-new"
    assert (base / "created" / "c.txt").read_bytes() == b"C-new"
    assert not (base / "d.txt").exists()
    assert (base / "unrelated.bin").read_bytes() == b"\x00UNRELATED\xff"
    journal = ft._load_journal(jr, txid)
    assert journal["state"] == "committed"
    assert not (jr / "staged" / txid).exists()
    assert not (jr / "backups" / txid).exists()


def test_multi_file_commit_preserves_unrelated_and_is_idempotent(tmp_path: Path):
    base = tmp_path / "work"
    base.mkdir()
    (base / "existing.txt").write_bytes(b"before content")
    (base / "delete_me.txt").write_bytes(b"remove me")
    (base / "unrelated.bin").write_bytes(b"\x00\x01keep-me\xff")
    (base / "receipt.json").write_bytes(b'{"old":true}')
    unrelated = base / "unrelated.bin"
    unrelated_stat_before = unrelated.stat()
    existing_mode_before = stat.S_IMODE((base / "existing.txt").stat().st_mode)
    tx = FileTransaction(base)
    tx.stage("existing.txt", "after content", expected_sha256=sha256_hex(b"before content"))
    tx.stage("new/dir/created.txt", b"brand new")
    tx.stage("receipt.json", '{"new":true}')
    tx.stage("delete_me.txt", None, expected_sha256=sha256_hex(b"remove me"))
    receipt = tx.commit()
    assert receipt["format"] == ft.RECEIPT_FORMAT and receipt["state"] == "committed"
    assert len(receipt["txid"]) == 32 and receipt["txid"] == tx.txid
    assert receipt["recovered"] is False and receipt["replayed"] is False
    assert [f["path"] for f in receipt["files"]] == ["existing.txt", "new/dir/created.txt", "receipt.json", "delete_me.txt"]
    assert [f["action"] for f in receipt["files"]] == ["write", "write", "write", "delete"]
    assert (base / "existing.txt").read_bytes() == b"after content"
    assert (base / "new" / "dir" / "created.txt").read_bytes() == b"brand new"
    assert (base / "receipt.json").read_bytes() == b'{"new":true}'
    assert not (base / "delete_me.txt").exists()
    # 无关文件字节/mtime 完全不变
    assert unrelated.read_bytes() == b"\x00\x01keep-me\xff"
    assert unrelated.stat().st_mtime_ns == unrelated_stat_before.st_mtime_ns
    if os.name != "nt":
        assert stat.S_IMODE((base / "existing.txt").stat().st_mode) == existing_mode_before
    jr = base / ".nf-txn"
    journal = ft._load_journal(jr, receipt["txid"])
    assert journal["state"] == "committed" and journal["finished_at"] is not None
    assert (jr / "journals" / (receipt["txid"] + ".json")).read_bytes() == ft.canonical_bytes(journal)
    assert not (jr / "staged" / receipt["txid"]).exists()
    assert not (jr / "backups" / receipt["txid"]).exists()
    assert not list(base.rglob(".nf-txn-tmp-*"))
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    listed = list_transactions(jr)
    assert len(listed) == 1 and listed[0]["txid"] == receipt["txid"] and listed[0]["state"] == "committed"
    # 已定局事务 recover 不动、返回空；重复调用幂等
    assert recover_transactions(jr) == []
    assert recover_transactions(jr) == []
    # 同一实例再次 commit：返回同一 receipt，零写入（mtime 不变）
    mtimes = {p: p.stat().st_mtime_ns for p in [base / "existing.txt", base / "new" / "dir" / "created.txt", base / "receipt.json", unrelated]}
    assert tx.commit() == receipt
    assert {p: p.stat().st_mtime_ns for p in mtimes} == mtimes
    with pytest.raises(TxnError):
        tx.stage("existing.txt", "again")
    # 同 txid + 同 staged 内容的新实例（模拟进程重启后重试）→ replayed=True 零写入
    replay = FileTransaction(base, txid=receipt["txid"])
    replay.stage("existing.txt", "after content", expected_sha256=sha256_hex(b"before content"))  # expected 只在首次提交生效
    replay.stage("new/dir/created.txt", b"brand new")
    replay.stage("receipt.json", '{"new":true}')
    replay.stage("delete_me.txt", None)
    replayed = replay.commit()
    assert replayed["state"] == "committed" and replayed["replayed"] is True and replayed["txid"] == receipt["txid"]
    assert {p: p.stat().st_mtime_ns for p in mtimes} == mtimes
    # 同 txid 不同内容 → 幂等冲突拒绝，不覆盖已提交目标
    conflict = FileTransaction(base, txid=receipt["txid"])
    conflict.stage("existing.txt", "DIFFERENT")
    with pytest.raises(TxnError, match="幂等冲突"):
        conflict.commit()
    assert (base / "existing.txt").read_bytes() == b"after content"


def test_stage_validation_and_expected_preconditions(tmp_path: Path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "adir").mkdir()
    for bad_txid in ["../x", "a/b", "", "x" * 65, "-x", "a b"]:
        with pytest.raises(TxnError):
            FileTransaction(base, txid=bad_txid)
    ok = FileTransaction(base, txid="Txn_1-ok")
    assert ok.txid == "Txn_1-ok"
    tx = FileTransaction(base)
    bad_targets = [str(base / "abs.txt"), "../escape.txt", "sub/../../escape.txt", "adir"]
    if os.name == "nt":
        bad_targets.append("C:/Windows/Temp/nope.txt")
    for target in bad_targets:
        with pytest.raises(TxnError):
            tx.stage(target, "x")
    with pytest.raises(TxnError):
        tx.stage(".nf-txn/journals/x.json", "x")  # 默认 journal_root 内
    with pytest.raises(TxnError):
        tx.stage("dup.txt", "one")
        tx.stage("sub/../dup.txt", "two")  # 解析后同一目标
    tx2 = FileTransaction(base)
    with pytest.raises(TxnError):
        tx2.stage("f.txt", "x", expected_sha256="nothex")
    with pytest.raises(TxnError):
        tx2.stage("f.txt", 123)
    with pytest.raises(TxnError):
        FileTransaction(base).commit()  # 空事务
    with pytest.raises(TxnError):
        tx2.commit()  # 没有 staged
    tx2.stage("x.txt", "x")
    tx2.rollback()
    with pytest.raises(TxnError):
        tx2.commit()
    assert not (base / "x.txt").exists()
    # 正常前置条件：existing 摘要匹配，new 必须不存在
    (base / "a.txt").write_bytes(b"one")
    t1 = FileTransaction(base)
    t1.stage("a.txt", "two", expected_sha256=sha256_hex(b"one"))
    t1.stage("b.txt", "new", expected_sha256=None)
    r1 = t1.commit()
    assert r1["state"] == "committed"
    assert (base / "a.txt").read_bytes() == b"two" and (base / "b.txt").read_bytes() == b"new"
    # 失败前置条件：不写任何目标、不留下新 journal
    before_journals = {j["txid"] for j in list_transactions(base / ".nf-txn")}
    conflict = FileTransaction(base)
    conflict.stage("c.txt", "should-not-appear", expected_sha256=None)
    conflict.stage("a.txt", "three", expected_sha256=sha256_hex(b"one"))  # 摘要已过期
    with pytest.raises(TxnError, match="前置条件"):
        conflict.commit()
    assert (base / "a.txt").read_bytes() == b"two"
    assert not (base / "c.txt").exists()
    assert {j["txid"] for j in list_transactions(base / ".nf-txn")} == before_journals
    for target, content, expected in [
        ("a.txt", "x", None),  # 期望不存在但已存在
        ("missing.txt", "x", sha256_hex(b"one")),  # 期望存在但不存在
    ]:
        t = FileTransaction(base)
        t.stage(target, content, expected_sha256=expected)
        with pytest.raises(TxnError, match="前置条件"):
            t.commit()
        assert not (base / "missing.txt").exists()
        assert (base / "a.txt").read_bytes() == b"two"
    assert {j["txid"] for j in list_transactions(base / ".nf-txn")} == before_journals


@pytest.mark.parametrize("fail_at", ["prepared", "before_apply", "after_apply:0", "after_apply:1", "after_apply:2", "after_apply:3"])
def test_exception_failpoint_rolls_back_everything_then_can_retry(tmp_path: Path, fail_at: str):
    base = tmp_path / "base"
    base.mkdir()
    (base / "a.txt").write_bytes(b"A0")
    (base / "b.txt").write_bytes(b"B0")
    (base / "d.txt").write_bytes(b"D0")
    (base / "unrelated.bin").write_bytes(b"keep")
    tx = FileTransaction(base)
    tx.stage("a.txt", "A1")
    tx.stage("b.txt", "B1")
    tx.stage("c.txt", "C1")
    tx.stage("d.txt", None)
    def hook(stage: str) -> None:
        if stage == fail_at:
            raise RuntimeError("injected failure at " + stage)
    with pytest.raises(RuntimeError, match="injected failure"):
        tx.commit(failpoint=hook)
    assert (base / "a.txt").read_bytes() == b"A0"
    assert (base / "b.txt").read_bytes() == b"B0"
    assert not (base / "c.txt").exists()
    assert (base / "d.txt").read_bytes() == b"D0"
    assert (base / "unrelated.bin").read_bytes() == b"keep"
    jr = base / ".nf-txn"
    journal = ft._load_journal(jr, tx.txid)
    assert journal["state"] == "rolled_back"
    assert "RuntimeError" in journal.get("error", "")
    assert not (jr / "staged" / tx.txid).exists()
    assert not (jr / "backups" / tx.txid).exists()
    assert recover_transactions(jr) == []
    assert not (jr / "txn.lock").exists()


def test_failed_commit_can_be_retried_with_same_txid_and_late_failpoint_stays_committed(tmp_path: Path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "a.txt").write_bytes(b"A0")
    tx = FileTransaction(base, txid="retry-same")
    tx.stage("a.txt", "A1")
    tx.stage("new.txt", "N1")
    def boom(stage: str) -> None:
        if stage == "after_apply:1":
            raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        tx.commit(failpoint=boom)
    assert (base / "a.txt").read_bytes() == b"A0" and not (base / "new.txt").exists()
    receipt = tx.commit()  # 回滚后同一 txid 重试成功
    assert receipt["state"] == "committed" and receipt["txid"] == "retry-same" and receipt["replayed"] is False
    assert (base / "a.txt").read_bytes() == b"A1" and (base / "new.txt").read_bytes() == b"N1"
    # 状态已 committed 后 failpoint 再抛：不得回滚（事务已定局），重试幂等返回
    tx2 = FileTransaction(base, txid="late-fail")
    tx2.stage("a.txt", "A2")
    def late(stage: str) -> None:
        if stage == "committed":
            raise RuntimeError("late")
    with pytest.raises(RuntimeError, match="late"):
        tx2.commit(failpoint=late)
    assert (base / "a.txt").read_bytes() == b"A2"
    assert ft._load_journal(base / ".nf-txn", "late-fail")["state"] == "committed"
    # 清理已 committed 的遗留工作目录，然后无副作用重放
    assert recover_transactions(base / ".nf-txn") == []
    assert not (base / ".nf-txn" / "staged" / "late-fail").exists()
    mtime = (base / "a.txt").stat().st_mtime_ns
    receipt2 = tx2.commit()
    assert receipt2["state"] == "committed" and receipt2["replayed"] is True
    assert (base / "a.txt").stat().st_mtime_ns == mtime and (base / "a.txt").read_bytes() == b"A2"
    assert list_transactions(base / ".nf-txn")[-1]["state"] == "committed"


@pytest.mark.parametrize("fail_at", ["before_apply", "after_apply:0", "after_apply:1", "after_apply:3"])
def test_real_crash_roll_forward_and_idempotent_recovery(tmp_path: Path, fail_at: str):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    _setup_crash_base(base)
    txid = "crash-" + fail_at.replace(":", "-")
    proc = _spawn(CRASH_WORKER, str(base), str(jr), txid, fail_at)
    out, err = proc.communicate(timeout=90)
    assert proc.returncode == 23, (proc.returncode, out, err)
    # 子进程硬崩：journal 留在 committing，目标可能只应用了一部分
    state = {j["txid"]: j["state"] for j in list_transactions(jr)}
    assert state[txid] == "committing"
    if fail_at == "before_apply":
        assert (base / "a.txt").read_bytes() == b"A0"
    if fail_at == "after_apply:1":
        assert (base / "a.txt").read_bytes() == b"A-new"
        assert (base / "sub" / "b.txt").read_bytes() == b"B-new"
        assert not (base / "created" / "c.txt").exists()
        assert (base / "d.txt").read_bytes() == b"D0"
    receipts = recover_transactions(jr)
    assert len(receipts) == 1
    rec = receipts[0]
    assert rec["txid"] == txid and rec["state"] == "committed" and rec["recovered"] is True
    _assert_crash_final(base, jr, txid)
    # 重复 recover 幂等：无待恢复事务、文件 mtime/内容都不变
    watched = [base / "a.txt", base / "sub" / "b.txt", base / "created" / "c.txt", base / "unrelated.bin"]
    snapshot = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in watched}
    assert recover_transactions(jr) == []
    assert recover_transactions(jr) == []
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in watched} == snapshot
    assert not (base / "d.txt").exists()
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    # 用同一 txid + 同内容重放提交：replayed=True，零写入
    replay = FileTransaction(base, journal_root=jr, txid=txid)
    replay.stage("a.txt", "A-new")
    replay.stage("sub/b.txt", "B-new")
    replay.stage("created/c.txt", "C-new")
    replay.stage("d.txt", None)
    receipt = replay.commit()
    assert receipt["state"] == "committed" and receipt["replayed"] is True
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in watched} == snapshot
    # 同 txid 不同内容 → 冲突
    bad = FileTransaction(base, journal_root=jr, txid=txid)
    bad.stage("a.txt", "SOMETHING-ELSE")
    with pytest.raises(TxnError):
        bad.commit()
    assert (base / "a.txt").read_bytes() == b"A-new"


def test_crash_at_prepared_marks_aborted_without_touching_targets(tmp_path: Path):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    _setup_crash_base(base)
    proc = _spawn(CRASH_WORKER, str(base), str(jr), "crash-prepared", "prepared")
    out, err = proc.communicate(timeout=90)
    assert proc.returncode == 23, (proc.returncode, out, err)
    assert {j["txid"]: j["state"] for j in list_transactions(jr)} == {"crash-prepared": "prepared"}
    assert (base / "a.txt").read_bytes() == b"A0" and (base / "b.txt").read_bytes() == b"B0"
    assert not (base / "sub" / "b.txt").exists() and not (base / "created" / "c.txt").exists()
    assert (base / "d.txt").read_bytes() == b"D0"
    receipts = recover_transactions(jr)
    assert len(receipts) == 1 and receipts[0]["state"] == "aborted" and receipts[0]["recovered"] is True
    assert (base / "a.txt").read_bytes() == b"A0" and (base / "b.txt").read_bytes() == b"B0"
    assert not (base / "sub" / "b.txt").exists() and not (base / "created" / "c.txt").exists()
    assert (base / "d.txt").read_bytes() == b"D0"
    assert (base / "unrelated.bin").read_bytes() == b"\x00UNRELATED\xff"
    assert ft._load_journal(jr, "crash-prepared")["state"] == "aborted"
    assert recover_transactions(jr) == []
    assert not (jr / "staged" / "crash-prepared").exists() and not (jr / "backups" / "crash-prepared").exists()


def test_crash_mid_commit_then_next_commit_auto_recovers(tmp_path: Path):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    _setup_crash_base(base)
    proc = _spawn(CRASH_WORKER, str(base), str(jr), "auto-crash", "after_apply:2")
    out, err = proc.communicate(timeout=90)
    assert proc.returncode == 23, (proc.returncode, out, err)
    assert ft._load_journal(jr, "auto-crash")["state"] == "committing"
    other = FileTransaction(base, journal_root=jr)
    other.stage("z.txt", "Z-new")
    receipt = other.commit()
    assert receipt["state"] == "committed"
    _assert_crash_final(base, jr, "auto-crash")
    assert (base / "z.txt").read_bytes() == b"Z-new"
    assert len(list_transactions(jr)) == 2
    assert {j["txid"]: j["state"] for j in list_transactions(jr)} == {"auto-crash": "committed", receipt["txid"]: "committed"}
    assert recover_transactions(jr) == []


@pytest.mark.parametrize("damage", ["unlink", "corrupt"])
def test_recovery_rolls_back_when_staged_blob_unavailable(tmp_path: Path, damage: str):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    _setup_crash_base(base)
    txid = "rb-" + damage
    proc = _spawn(CRASH_WORKER, str(base), str(jr), txid, "after_apply:1")
    out, err = proc.communicate(timeout=90)
    assert proc.returncode == 23, (proc.returncode, out, err)
    blob = jr / "staged" / txid / "2.bin"  # created/c.txt 尚未应用
    assert blob.exists()
    if damage == "unlink":
        blob.unlink()
    else:
        blob.write_bytes(b"corrupted blob")
    assert (base / "a.txt").read_bytes() == b"A-new" and (base / "sub" / "b.txt").read_bytes() == b"B-new"
    receipts = recover_transactions(jr)
    assert len(receipts) == 1
    rec = receipts[0]
    assert rec["txid"] == txid and rec["state"] == "rolled_back" and rec["recovered"] is True
    # 全部目标恢复到 before 快照（含先前已替换的 a/b、未创建的 c、未删除的 d）
    assert (base / "a.txt").read_bytes() == b"A0"
    assert (base / "b.txt").read_bytes() == b"B0"
    assert (base / "d.txt").read_bytes() == b"D0"
    assert not (base / "sub" / "b.txt").exists()
    assert not (base / "created" / "c.txt").exists()
    assert (base / "unrelated.bin").read_bytes() == b"\x00UNRELATED\xff"
    assert ft._load_journal(jr, txid)["state"] == "rolled_back"
    assert not (jr / "staged" / txid).exists() and not (jr / "backups" / txid).exists()
    assert recover_transactions(jr) == []
    assert (base / "a.txt").read_bytes() == b"A0" and (base / "d.txt").read_bytes() == b"D0"


def test_crash_during_recovery_is_resumable_and_idempotent(tmp_path: Path):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    _setup_crash_base(base)
    txid = "recover-crash"
    proc = _spawn(CRASH_WORKER, str(base), str(jr), txid, "after_apply:1")
    out, err = proc.communicate(timeout=90)
    assert proc.returncode == 23, (proc.returncode, out, err)
    def fail_recovery(stage: str) -> None:
        if stage == "recover_after_apply:1":
            raise RuntimeError("crash during recovery")
    with pytest.raises(RuntimeError, match="crash during recovery"):
        recover_transactions(jr, failpoint=fail_recovery)
    # 恢复中再次失败：journal 仍 committing，可再次 recover 完成（roll-forward 幂等重做）
    assert ft._load_journal(jr, txid)["state"] == "committing"
    receipt = recover_transactions(jr)
    assert len(receipt) == 1 and receipt[0]["txid"] == txid and receipt[0]["state"] == "committed" and receipt[0]["recovered"] is True
    _assert_crash_final(base, jr, txid)
    assert recover_transactions(jr) == []


def test_real_subprocess_transactions_serialize_and_conflict(tmp_path: Path):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    base.mkdir()
    (base / "unrelated.txt").write_bytes(b"stay")
    procs = [_spawn(CONCURRENT_TXN_WORKER, str(base), str(jr), str(wid)) for wid in range(3)]
    outputs = []
    for proc in procs:
        out, err = proc.communicate(timeout=120)
        assert proc.returncode == 0, (proc.returncode, out, err)
        outputs.append(out.strip())
    assert all(o.startswith("committed ") for o in outputs)
    for wid in range(3):
        assert (base / f"w{wid}.txt").read_bytes() == ("worker-" + str(wid) + "-" + "x" * 200).encode()
    assert (base / "unrelated.txt").read_bytes() == b"stay"
    listed = list_transactions(jr)
    assert len(listed) == 3 and all(j["state"] == "committed" for j in listed)
    for j in listed:
        assert not (jr / "staged" / j["txid"]).exists() and not (jr / "backups" / j["txid"]).exists()
    assert recover_transactions(jr) == []
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    # 同目标竞争：都带 expected_sha256=旧摘要 + 各自额外目标；锁串行后恰好一个成功，失败方零写入
    base2 = tmp_path / "base2"
    jr2 = tmp_path / "journal2"
    base2.mkdir()
    (base2 / "shared.txt").write_bytes(b"base")
    old_sha = sha256_hex(b"base")
    p_a = _spawn(CONFLICT_WORKER, str(base2), str(jr2), "A", old_sha)
    p_b = _spawn(CONFLICT_WORKER, str(base2), str(jr2), "B", old_sha)
    res_a = p_a.communicate(timeout=120)
    res_b = p_b.communicate(timeout=120)
    assert p_a.returncode in (0, 7), (p_a.returncode, res_a)
    assert p_b.returncode in (0, 7), (p_b.returncode, res_b)
    assert sorted([p_a.returncode, p_b.returncode]) == [0, 7]
    winner = "A" if p_a.returncode == 0 else "B"
    loser = "B" if winner == "A" else "A"
    assert (base2 / "shared.txt").read_bytes() == ("winner-" + winner).encode()
    assert (base2 / f"other-{winner}.txt").read_bytes() == ("side-" + winner).encode()
    assert not (base2 / f"other-{loser}.txt").exists()
    listed2 = list_transactions(jr2)
    assert len(listed2) == 1 and listed2[0]["state"] == "committed" and listed2[0]["files"] == [f"other-{winner}.txt", "shared.txt"]
    assert recover_transactions(jr2) == []
    assert not (jr2 / "txn.lock").exists() and not (jr2 / "txn.lock.guard").exists()
