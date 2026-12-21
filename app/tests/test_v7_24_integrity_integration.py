"""V7-24 shared_block × 完整性库（FileLock + FileTransaction）集成测试。

覆盖：create/update 双文件（version+current）经 FileTransaction 提交；普通异常注入全量回滚且根目录
字节不变；真实子进程 os._exit 硬崩后（prepared/before_apply/after_apply:0/after_apply:1）下一次
update 锁内自动恢复（abort 或 roll-forward）且最终一致；多进程并发 update 无 lost update；
并发同身份 use 仅一个成功；所有旧 V7-24 e2e 另行全量回归。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO, run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import shared_block as sb  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
from nf_app.file_txn import recover_transactions  # noqa: E402

FX_ROOT = REPO / "app" / "fixtures" / "shared-block" / "root"
TITLE = "完整性事务块"
AT = "2026-12-15T05:00:00Z"


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT / "orders", root / "orders")
    shutil.copytree(FX_ROOT / "docs", root / "docs")
    return root


def _state(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _run_py(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", script, *args], cwd=str(REPO), env=_env(),
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


def _create(root: Path, title: str = TITLE, body: str = "v1 正文") -> dict:
    return sb.create_block(root, {"title": title, "body": body}, by="alice", at=AT)


def _verify_ok(root: Path, bid: str) -> bool:
    v = sb.verify(root, bid)
    return bool(v.get("verified"))


def test_exception_failpoint_rolls_back_create_and_update_then_retry(tmp_path: Path, monkeypatch):
    root = _fresh(tmp_path)
    c0 = _create(root)
    bid = c0["block"]["id"]
    assert c0["written"] is True
    before = _state(root)
    v1_raw = (root / "shared-blocks" / "versions" / bid / "v1.json").read_bytes()
    assert _verify_ok(root, bid) is True
    jr = sb._txn_journal_root(root)
    # journal 在 root 外的兄弟隐藏目录（不污染 shared-block 状态/确定性快照）
    assert jr.parent != root and root not in jr.parents
    # 1) update 在 after_apply:0（版本文件已替换、current 尚未替换）注入普通异常 → 立即全量回滚
    def boom(stage: str) -> None:
        if stage == "after_apply:0":
            raise RuntimeError("injected shared-block txn failure")
    monkeypatch.setattr(sb, "_txn_failpoint", boom)
    with pytest.raises(RuntimeError, match="injected"):
        sb.update_block(root, bid, {"body": "v2 不应落盘"}, revision=1, confirm=True, by="alice", at=AT, reason="boom")
    assert _state(root) == before
    assert not (root / "shared-blocks" / "versions" / bid / "v2.json").exists()
    assert _verify_ok(root, bid) is True
    # 2) create 也走同一事务：注入异常 → 不留 v1/current/新目录
    before_create = _state(root)
    with pytest.raises(RuntimeError, match="injected"):
        sb.create_block(root, {"title": "将被回滚的新块", "body": "x"}, by="alice", at=AT)
    assert _state(root) == before_create
    assert list((root / "shared-blocks").glob("sbl_*.json")) == [root / "shared-blocks" / (bid + ".json")]
    # 3) 去除故障后重试 update 成功；遗留 rolled_back journal 被清理；旧 v1 字节保留；verify 通过
    monkeypatch.setattr(sb, "_txn_failpoint", None)
    up = sb.update_block(root, bid, {"body": "v2 重试成功"}, revision=1, confirm=True, by="alice", at=AT, reason="retry")
    assert up["written"] is True and up["revision"] == 2 and up["changed"] is True
    assert (root / "shared-blocks" / "versions" / bid / "v1.json").read_bytes() == v1_raw
    v2 = root / "shared-blocks" / "versions" / bid / "v2.json"
    current = root / "shared-blocks" / (bid + ".json")
    assert v2.read_bytes() == current.read_bytes()
    assert _verify_ok(root, bid) is True
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "staged" / "shared-block").exists() or not any((jr / "staged").iterdir())
    assert not (jr / "write.lock").exists() and not (jr / "write.lock.guard").exists()
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    assert recover_transactions(jr) == []
    # 4) 重试 create（不同 title）成功
    c1 = _create(root, title="回滚后新块", body="ok")
    assert c1["written"] is True
    assert _verify_ok(root, c1["block"]["id"]) is True


@pytest.mark.parametrize("fail_at", ["prepared", "before_apply", "after_apply:0", "after_apply:1"])
def test_hard_crash_update_recovered_by_next_update(tmp_path: Path, fail_at: str):
    root = _fresh(tmp_path, "root-" + fail_at.replace(":", "-"))
    c0 = _create(root)
    bid = c0["block"]["id"]
    child = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import shared_block as sb
root, bid, fail_at = sys.argv[1], sys.argv[2], sys.argv[3]
def hook(stage):
    if stage == fail_at:
        os._exit(23)
sb._txn_failpoint = hook
sb.update_block(root, bid, {"body": "v2-hard-crash"}, revision=1, confirm=True,
                by="crash", at="2026-12-15T07:00:00Z", reason="crash")
'''
    proc = _run_py(child, str(root), bid, fail_at)
    assert proc.returncode == 23, (proc.returncode, proc.stdout, proc.stderr)
    jr = sb._txn_journal_root(root)
    v2_path = root / "shared-blocks" / "versions" / bid / "v2.json"
    if fail_at.startswith("after_apply"):
        # 已经替换了部分目标（after_apply:0 只有 v2，当前块仍旧；after_apply:1 两者都已替换但 journal 未 committed）
        assert v2_path.exists()
        assert len(list((jr / "journals").glob("*.json"))) == 1
    elif fail_at == "before_apply":
        assert not v2_path.exists()
        assert len(list((jr / "journals").glob("*.json"))) == 1
    else:  # prepared
        assert not v2_path.exists()
    # 下一次 update 在跨进程锁内自动恢复旧事务，再按当前状态（重试同一 body）幂等处理
    res = sb.update_block(root, bid, {"body": "v2-hard-crash"}, confirm=True,
                          by="retry", at="2026-12-15T07:00:01Z", reason="retry")
    assert res["revision"] == 2
    if fail_at == "prepared":
        # 旧事务 prepared 无目标被改 → 恢复为 aborted；重试真正提交 v2
        assert res["written"] is True and res["already"] is False
    else:
        # before_apply/after_apply:* 旧事务 roll-forward 已完成 v2 + current；重试识别 body 已一致 → already/written False
        assert res["already"] is True and res["written"] is False
    assert _verify_ok(root, bid) is True
    cur = sb.show_block(root, bid)
    assert cur["block"]["revision"] == 2 and cur["block"]["body"] == "v2-hard-crash"
    assert v2_path.exists() and v2_path.read_bytes() == (root / "shared-blocks" / (bid + ".json")).read_bytes()
    # 恢复后的已定局 journal 已清理；无锁/guard/staged/backups 残留
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "write.lock").exists() and not (jr / "write.lock.guard").exists()
    assert not (jr / "txn.lock").exists() and not (jr / "txn.lock.guard").exists()
    assert recover_transactions(jr) == []
    # 再 update 到 v3 正常
    up3 = sb.update_block(root, bid, {"body": "v3-after-recovery"}, confirm=True, by="alice", at="2026-12-15T07:00:02Z", reason="v3")
    assert up3["revision"] == 3 and up3["written"] is True
    assert _verify_ok(root, bid) is True


def test_concurrent_updates_serialize_no_lost_update(tmp_path: Path):
    root = _fresh(tmp_path)
    bid = _create(root)["block"]["id"]
    worker = r'''
import json, os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import shared_block as sb
root, bid, wid = sys.argv[1], sys.argv[2], sys.argv[3]
res = sb.update_block(root, bid, {"body": "并发正文-" + wid}, confirm=True, by="w" + wid,
                      at="2026-12-15T08:00:00Z", reason="并发")
print(json.dumps({"revision": res["revision"], "written": res["written"],
                  "body": res["block"]["body"], "digest": res["block_digest"]}, ensure_ascii=False))
'''
    procs = [
        subprocess.Popen([sys.executable, "-c", worker, str(root), bid, wid], cwd=str(REPO), env=_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        for wid in ("A", "B", "C")
    ]
    results = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, (p.returncode, out, err)
        results.append(json.loads(out.strip().splitlines()[-1]))
    # 锁内 read-modify-write：三个进程各自基于最新 revision 递推 → 修订号恰为 2,3,4，无丢失更新/无重复版本覆盖
    assert sorted(r["revision"] for r in results) == [2, 3, 4], results
    assert all(r["written"] is True for r in results)
    final = sb.show_block(root, bid)
    assert final["block"]["revision"] == 4
    bodies = []
    for rev in (2, 3, 4):
        rec = sb.show_block(root, bid, revision=rev)["block"]
        assert rec["revision"] == rev
        raw = (root / "shared-blocks" / "versions" / bid / f"v{rev}.json").read_bytes()
        assert raw == __import__("nf_app").canonical.canonical_bytes(rec)
        bodies.append(rec["body"])
    assert sorted(bodies) == sorted(["并发正文-A", "并发正文-B", "并发正文-C"])
    by_rev = {r["revision"]: r for r in results}
    assert final["block"]["body"] == by_rev[4]["body"] and final["block"]["digest"] == by_rev[4]["digest"]
    cur = sb._load_block(root, bid)
    assert len(cur["history"]) == 4
    for i in range(1, len(cur["history"])):
        assert cur["history"][i]["previous_digest"] == sb._load_version(root, cur, i)["digest"]
    assert _verify_ok(root, bid) is True
    jr = sb._txn_journal_root(root)
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "write.lock").exists() and not (jr / "txn.lock").exists()
    # 全部进程结束后独立重验 + 新进程可继续写 v5
    assert _verify_ok(root, bid) is True
    up5 = sb.update_block(root, bid, {"body": "v5-final"}, confirm=True, by="alice", at="2026-12-15T08:00:05Z", reason="final")
    assert up5["revision"] == 5 and _verify_ok(root, bid) is True


def test_concurrent_create_same_title_and_use_same_identity_one_wins(tmp_path: Path):
    root = _fresh(tmp_path)
    # 同 title 不同 body 并发 create：锁内复查，恰好一个成功一个 NF-SB-004 冲突；仅一个块/v1 存在
    create_worker = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import shared_block as sb
from nf_app.errors import AppError
root, body = sys.argv[1], sys.argv[2]
try:
    res = sb.create_block(root, {"title": "并发创建块", "body": body}, by="w", at="2026-12-15T09:00:00Z")
    print("OK " + ("written" if res.get("written") else "already"))
except AppError as exc:
    print("ERR " + exc.code)
'''
    p1 = subprocess.Popen([sys.executable, "-c", create_worker, str(root), "正文甲"], cwd=str(REPO), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, "-c", create_worker, str(root), "正文乙"], cwd=str(REPO), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    o1 = p1.communicate(timeout=120); o2 = p2.communicate(timeout=120)
    assert p1.returncode == 0 and p2.returncode == 0, (p1.returncode, o1, p2.returncode, o2)
    outs = sorted([o1[0].strip(), o2[0].strip()])
    assert outs == ["ERR NF-SB-004", "OK written"], outs
    blocks = list((root / "shared-blocks").glob("sbl_*.json"))
    assert len(blocks) == 1
    bid = blocks[0].stem
    assert _verify_ok(root, bid) is True
    # 同身份并发 use（同参数/同派生 id）：锁内检查，恰好一个成功，另一个 NF-SB-004；只有一个 use 文件
    use_worker = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import shared_block as sb
from nf_app.errors import AppError
root, bid, wid = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    res = sb.use_block(root, bid, mode="latest", kind="order", target_id="po_v724-001",
                       path="orders/po_v724-001.json", pointer="/intent", confirm=True,
                       by="u" + wid, at="2026-12-15T09:10:00Z")
    print("OK " + res["use"]["id"])
except AppError as exc:
    print("ERR " + exc.code)
'''
    qs = [subprocess.Popen([sys.executable, "-c", use_worker, str(root), bid, wid], cwd=str(REPO), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for wid in ("A", "B")]
    ro = [q.communicate(timeout=120) for q in qs]
    assert all(q.returncode == 0 for q in qs), [(q.returncode, r) for q, r in zip(qs, ro)]
    uouts = sorted([r[0].strip().split(" ")[0] + " " + r[0].strip().split(" ")[1] for r in ro])
    assert sum(1 for r in ro if r[0].startswith("OK ")) == 1, ro
    assert sum(1 for r in ro if r[0].strip() == "ERR NF-SB-004") == 1, ro
    uses = list((root / "shared-block-uses").glob("sbu_*.json"))
    assert len(uses) == 1
    assert _verify_ok(root, bid) is True
    jr = sb._txn_journal_root(root)
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "write.lock").exists() and not (jr / "txn.lock").exists()
