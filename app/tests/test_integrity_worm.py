"""WORM 式哈希链账本 + 签名 checkpoint + 外部锚点日志真实测试。

覆盖：append-only 哈希链、篡改/删/重排/截断/分叉/旧 checkpoint 重放全拒、可信公钥与签名校验、
外部锚点哈希链 + 外部 pin 防锚点回滚，以及真实多进程并发 append 串行化。
诚实边界（本地普通文件可被有写权限者整体删除/回滚；无 pin 的旧锚点日志前缀无法自证新鲜）也在测试中明示。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import ed25519_sign as es  # noqa: E402
from nf_app import worm_ledger as wl  # noqa: E402

WORKER = """
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app.worm_ledger import WormLedger
path, wid, iters = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
ledger = WormLedger(path, lock_timeout=40, lease=40)
for i in range(iters):
    ledger.append({"worker": wid, "i": i}, at=1000 + i)
"""


def _keypair(tmp_path: Path, name: str = "worm-signer"):
    seed = tmp_path / f"{name}.seed"
    pub = tmp_path / f"{name}.pub"
    es.generate_keypair(seed, pub)
    return seed, pub


def _lines(raw: bytes) -> list[bytes]:
    assert raw.endswith(b"\n")
    return raw[:-1].split(b"\n")


def _join(lines: list[bytes]) -> bytes:
    return b"\n".join(lines) + b"\n"


def _drop_last(raw: bytes) -> bytes:
    lines = _lines(raw)
    return _join(lines[:-1]) if len(lines) > 1 else b""


def _build_ledger(base: Path, payloads: list) -> tuple[Path, list[dict]]:
    base.mkdir(parents=True, exist_ok=True)
    path = base / "ledger.jsonl"
    ledger = wl.WormLedger.create(path)
    entries = [ledger.append(p, at=100 + i) for i, p in enumerate(payloads)]
    return path, entries


def test_hash_chain_append_and_verify(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    ledger = wl.WormLedger.create(path)
    assert path.read_bytes() == b""
    e1 = ledger.append({"i": 1}, at=101)
    e2 = ledger.append({"i": 2, "unicode": "中文"}, at=102)
    e3 = ledger.append([1, 2, 3], at=103)
    assert [e1["seq"], e2["seq"], e3["seq"]] == [1, 2, 3]
    assert e1["prev"] == wl.GENESIS_DIGEST and e2["prev"] == e1["digest"] and e3["prev"] == e2["digest"]
    assert e1["ledger_id"] == e2["ledger_id"] == e3["ledger_id"]
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw  # LF only
    view = wl.verify_ledger(path, include_entries=True)
    assert view["ok"] is True and view["count"] == 3 and view["head"] == e3["digest"]
    assert view["ledger_id"] == e1["ledger_id"]
    assert [x["payload"] for x in view["entries"]] == [{"i": 1}, {"i": 2, "unicode": "中文"}, [1, 2, 3]]
    for line in _lines(raw):
        entry = wl.loads_strict(line)
        assert line == wl.canonical_bytes(entry)
    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"")
    assert wl.verify_ledger(empty)["count"] == 0
    with pytest.raises(wl.WormError):
        wl.verify_ledger(empty, require_nonempty=True)
    with pytest.raises(wl.WormError):
        wl.WormLedger.create(path)
    with pytest.raises(wl.WormError):
        ledger.append({"bad": 1.5})
    assert wl.verify_ledger(path)["count"] == 3
    with pytest.raises(wl.WormError):
        ledger.append({"i": 4}, ledger_id="other-ledger")
    e4 = ledger.append({"i": 4}, ledger_id=e1["ledger_id"], at=104)
    assert e4["seq"] == 4
    assert not Path(str(path) + ".lock").exists()
    assert not Path(str(path) + ".lock.guard").exists()
    with pytest.raises(wl.WormError):
        wl.verify_ledger(tmp_path / "missing.jsonl")


def test_tamper_delete_reorder_replay_matrix(tmp_path: Path):
    path, entries = _build_ledger(tmp_path, [{"i": 1}, {"i": 2}, {"i": 3}, {"i": 4}])
    raw = path.read_bytes()
    lines = _lines(raw)
    other = _build_ledger(tmp_path / "other", [{"x": 1}, {"x": 2}])[0]
    other_lines = _lines(other.read_bytes())
    cases: dict[str, bytes] = {}
    cases["payload_modified"] = _join([lines[0].replace(b'"payload":{"i":1}', b'"payload":{"i":9}')] + lines[1:])
    d0 = entries[0]["digest"]
    mutated_digest = ("0" if d0[0] != "0" else "1") + d0[1:]
    cases["digest_modified"] = _join([lines[0].replace(d0.encode(), mutated_digest.encode())] + lines[1:])
    cases["middle_deleted"] = _join(lines[:1] + lines[2:])
    cases["first_deleted"] = _join(lines[1:])
    cases["reordered"] = _join([lines[0], lines[2], lines[1], lines[3]])
    cases["duplicated"] = _join(lines + [lines[-1]])
    cases["spliced_from_other"] = _join([lines[0], other_lines[1], lines[2], lines[3]])
    cases["blank_line"] = raw + b"\n"
    cases["garbage_line"] = raw + b"not-json\n"
    cases["torn_no_newline"] = raw[:-1]
    cases["torn_midline"] = raw[:-12]  # 去掉末尾换行和最后一条的部分内容
    cases["invalid_utf8"] = b"\xff\xfe\n"
    for name, mutated in cases.items():
        target = tmp_path / f"tampered_{name}.jsonl"
        target.write_bytes(mutated)
        with pytest.raises(wl.WormError):
            wl.verify_ledger(target)
    # 删末行（尾部截断）：纯哈希链本身无法发现（诚实边界），靠 checkpoint 检出
    truncated = tmp_path / "truncated_tail.jsonl"
    truncated.write_bytes(_drop_last(raw))
    view = wl.verify_ledger(truncated)
    assert view["count"] == 3 and view["head"] == entries[2]["digest"]
    with pytest.raises(wl.WormError):
        wl.verify_ledger(tmp_path / "deleted.jsonl")
    wiped = tmp_path / "wiped.jsonl"
    wiped.write_bytes(b"")
    assert wl.verify_ledger(wiped)["count"] == 0
    assert path.read_bytes() == raw


def test_checkpoint_sign_verify_and_rollback_detection(tmp_path: Path):
    seed, pub = _keypair(tmp_path, "signer")
    seed2, pub2 = _keypair(tmp_path, "other-signer")
    path, entries = _build_ledger(tmp_path, [{"i": 1}, {"i": 2}, {"i": 3}])
    cp = wl.create_checkpoint(path, seed, at=500)
    assert cp["format"] == wl.CHECKPOINT_FORMAT and cp["alg"] == "Ed25519"
    assert cp["count"] == 3 and cp["head"] == entries[-1]["digest"]
    assert cp["ledger_id"] == entries[0]["ledger_id"] and cp["at"] == 500
    assert cp["key_id"] == es.key_fingerprint(es.load_public_key(pub))
    assert len(cp["signature"]) == 128
    assert "seed" not in cp and seed.read_bytes().hex() not in str(cp)
    assert wl.verify_checkpoint(cp, pub) == cp
    assert wl.verify_checkpoint(cp, es.load_public_key(pub)) == cp
    assert wl.verify_checkpoint(cp, es.load_public_key(pub).hex()) == cp
    with pytest.raises(wl.WormError):
        wl.verify_checkpoint(cp, pub2)
    with pytest.raises(wl.WormError):
        wl.verify_checkpoint(cp, [pub2])
    assert wl.verify_checkpoint(cp, [pub2, pub]) == cp
    with pytest.raises(wl.WormError):
        wl.verify_checkpoint(cp, None)
    cp_path = tmp_path / "checkpoint.json"
    wl.write_checkpoint(cp_path, cp)
    assert cp_path.read_bytes() == wl.canonical_bytes(cp)
    assert wl.verify_checkpoint(cp_path, pub) == cp
    mutations = {
        "count": cp["count"] + 1,
        "head": ("0" if cp["head"][0] != "0" else "1") + cp["head"][1:],
        "ledger_id": "other-ledger",
        "at": cp["at"] + 1,
        "key_id": es.key_fingerprint(es.load_public_key(pub2)),
        "signature": ("0" if cp["signature"][0] != "0" else "1") + cp["signature"][1:],
        "format": "nf-worm-checkpoint/2",
        "alg": "HMAC",
    }
    for key, value in mutations.items():
        bad = dict(cp)
        bad[key] = value
        with pytest.raises(wl.WormError):
            wl.verify_checkpoint(bad, [pub, pub2])
    extra = dict(cp)
    extra["extra"] = True
    with pytest.raises(wl.WormError):
        wl.verify_checkpoint(extra, pub)
    forged_body = {k: v for k, v in cp.items() if k != "signature"}
    forged_body["count"] = 2
    forged_sig = es.sign_bytes(seed, wl.CHECKPOINT_DOMAIN, wl.canonical_bytes(forged_body))["signature"]
    forged_cp = dict(forged_body, signature=forged_sig)
    with pytest.raises(wl.WormError):
        wl.verify_ledger_against_checkpoint(path, forged_cp, pub)
    res = wl.verify_ledger_against_checkpoint(path, cp, pub)
    assert res["ok"] is True and res["extends_checkpoint"] is False and res["ledger_count"] == 3
    ledger = wl.WormLedger(path)
    ledger.append({"i": 4}, at=504)
    ledger.append({"i": 5}, at=505)
    res2 = wl.verify_ledger_against_checkpoint(path, cp, pub)
    assert res2["ok"] is True and res2["extends_checkpoint"] is True and res2["ledger_count"] == 5
    raw5 = path.read_bytes()
    lines5 = _lines(raw5)
    cut = tmp_path / "cut2.jsonl"
    cut.write_bytes(_join(lines5[:2]))
    with pytest.raises(wl.WormError, match="截断|回滚"):
        wl.verify_ledger_against_checkpoint(cut, cp, pub)
    empty = tmp_path / "empty_cp.jsonl"
    empty.write_bytes(b"")
    with pytest.raises(wl.WormError):
        wl.verify_ledger_against_checkpoint(empty, cp, pub)
    with pytest.raises(wl.WormError):
        wl.verify_ledger_against_checkpoint(tmp_path / "gone.jsonl", cp, pub)
    fork = tmp_path / "fork.jsonl"
    fork.write_bytes(_join(lines5[:2]))
    wl.WormLedger(fork).append({"i": 999}, at=102)
    assert wl.verify_ledger(fork)["count"] == 3
    assert wl.verify_ledger(fork)["head"] != cp["head"]
    with pytest.raises(wl.WormError, match="前缀|分叉|回滚"):
        wl.verify_ledger_against_checkpoint(fork, cp, pub)
    other_path, _ = _build_ledger(tmp_path / "otherdir", [{"i": 1}, {"i": 2}, {"i": 3}])
    with pytest.raises(wl.WormError):
        wl.verify_ledger_against_checkpoint(other_path, cp, pub)
    with pytest.raises(wl.WormError):
        wl.create_checkpoint(empty, seed)
    tampered = tmp_path / "tampered_cp.jsonl"
    tampered.write_bytes(_join([lines5[0].replace(b'"payload":{"i":1}', b'"payload":{"i":7}')] + lines5[1:]))
    with pytest.raises(wl.WormError):
        wl.verify_ledger_against_checkpoint(tampered, cp, pub)
    assert wl.verify_ledger_against_checkpoint(path, cp, pub)["ledger_count"] == 5


def test_external_anchor_log_append_verify_rollback_and_pin(tmp_path: Path):
    seed, pub = _keypair(tmp_path, "anchor-signer")
    seed2, pub2 = _keypair(tmp_path, "untrusted")
    path = tmp_path / "ledger.jsonl"
    ledger = wl.WormLedger.create(path)
    for i in range(2):
        ledger.append({"i": i + 1}, at=100 + i)
    anchor = tmp_path / "external" / "anchor.jsonl"
    cp1 = wl.create_checkpoint(path, seed, at=200)
    rec1 = wl.anchor_checkpoint(anchor, cp1, pub, at=201)
    assert rec1["index"] == 1 and rec1["prev"] == wl.GENESIS_DIGEST and rec1["format"] == wl.ANCHOR_FORMAT
    view1 = wl.verify_anchor_log(anchor, pub)
    assert view1["count"] == 1 and view1["checkpoint"] == cp1 and view1["anchor_head"] == rec1["digest"]
    assert wl.verify_ledger_with_anchor(path, anchor, pub)["ok"] is True
    ledger.append({"i": 3}, at=102)
    ledger.append({"i": 4}, at=103)
    cp2 = wl.create_checkpoint(path, seed, at=300)
    rec2 = wl.anchor_checkpoint(anchor, cp2, pub, at=301)
    assert rec2["index"] == 2 and rec2["prev"] == rec1["digest"]
    view2 = wl.verify_anchor_log(anchor, pub)
    assert view2["count"] == 2 and view2["checkpoint"] == cp2 and view2["anchor_head"] == rec2["digest"]
    pin = wl.anchor_pin(anchor, pub)
    assert pin["format"] == wl.ANCHOR_PIN_FORMAT and pin["index"] == 2 and pin["digest"] == rec2["digest"]
    assert pin["ledger_id"] == cp2["ledger_id"] and pin["checkpoint_count"] == 4 and pin["checkpoint_head"] == cp2["head"]
    res = wl.verify_ledger_with_anchor(path, anchor, pub, pin=pin)
    assert res["ok"] is True and res["pin_checked"] is True and res["anchor_count"] == 2 and res["checkpoint_count"] == 4
    with pytest.raises(wl.WormError):
        wl.anchor_checkpoint(anchor, cp1, pub)
    with pytest.raises(wl.WormError):
        wl.anchor_checkpoint(anchor, cp2, pub)
    bad_cp = wl.create_checkpoint(path, seed2, at=302)
    with pytest.raises(wl.WormError):
        wl.anchor_checkpoint(anchor, bad_cp, pub)
    with pytest.raises(wl.WormError):
        wl.verify_anchor_log(anchor, pub2)
    raw_anchor = anchor.read_bytes()
    alines = _lines(raw_anchor)
    bad_cases = {
        "index": _join([alines[0].replace(b'"index":1', b'"index":7')] + alines[1:]),
        "digest": _join([alines[0].replace(rec1["digest"].encode(), b"0" * 64)] + alines[1:]),
        "reordered": _join([alines[1], alines[0]]),
        "first_deleted": _join([alines[1]]),
        "duplicated": _join(alines + [alines[1]]),
        "garbage": raw_anchor + b"junk\n",
        "torn": raw_anchor[:-1],
        "changed_cp_head": _join([alines[0].replace(cp1["head"].encode(), b"1" * 64)] + alines[1:]),
    }
    for name, mutated in bad_cases.items():
        bad_anchor = tmp_path / f"bad_anchor_{name}.jsonl"
        bad_anchor.write_bytes(mutated)
        with pytest.raises(wl.WormError):
            wl.verify_anchor_log(bad_anchor, pub)
    rolled = tmp_path / "rolled_ledger.jsonl"
    rolled.write_bytes(_join(_lines(path.read_bytes())[:2]))
    with pytest.raises(wl.WormError, match="截断|回滚"):
        wl.verify_ledger_with_anchor(rolled, anchor, pub, pin=pin)
    with pytest.raises(wl.WormError):
        wl.verify_ledger_with_anchor(tmp_path / "missing_ledger.jsonl", anchor, pub)
    empty = tmp_path / "empty_ledger.jsonl"
    empty.write_bytes(b"")
    with pytest.raises(wl.WormError):
        wl.verify_ledger_with_anchor(empty, anchor, pub)
    fork = tmp_path / "fork_anchor.jsonl"
    orig_lines = _lines(path.read_bytes())
    fork.write_bytes(_join(orig_lines[:2]))
    for j in range(2):
        wl.WormLedger(fork).append({"evil": j}, at=102 + j)
    with pytest.raises(wl.WormError, match="前缀|分叉|回滚"):
        wl.verify_ledger_with_anchor(fork, anchor, pub)
    # 锚点日志回滚到旧前缀（只剩 rec1）：本地自校验通过（无外部 pin 检不出旧锚点副本回滚，诚实边界），
    # 但用之前保存在外部的 pin 校验 → 拒绝
    old_anchor = tmp_path / "old_anchor_copy.jsonl"
    old_anchor.write_bytes(_join(alines[:1]))
    old_view = wl.verify_anchor_log(old_anchor, pub)
    assert old_view["count"] == 1 and old_view["checkpoint"] == cp1
    assert wl.verify_ledger_with_anchor(path, old_anchor, pub)["ok"] is True
    with pytest.raises(wl.WormError):
        wl.verify_anchor_against_pin(old_anchor, pin, pub)
    with pytest.raises(wl.WormError):
        wl.verify_ledger_with_anchor(path, old_anchor, pub, pin=pin)
    for key, value in {
        "index": 1, "digest": "0" * 64, "ledger_id": "x", "checkpoint_count": 3,
        "checkpoint_head": "1" * 64, "format": "x",
    }.items():
        bad_pin = dict(pin)
        bad_pin[key] = value
        with pytest.raises(wl.WormError):
            wl.verify_anchor_against_pin(anchor, bad_pin, pub)
    ledger.append({"i": 5}, at=105)
    cp3 = wl.create_checkpoint(path, seed, at=400)
    rec3 = wl.anchor_checkpoint(anchor, cp3, pub, at=401)
    assert rec3["index"] == 3 and rec3["prev"] == rec2["digest"]
    res_pin = wl.verify_ledger_with_anchor(path, anchor, pub, pin=pin)
    assert res_pin["ok"] is True and res_pin["pin_checked"] is True and res_pin["anchor_count"] == 3
    assert res_pin["checkpoint_count"] == 5 and res_pin["ledger_count"] == 5
    assert len(_lines(anchor.read_bytes())) == 3


def test_real_subprocess_concurrent_appends_serialize(tmp_path: Path):
    path = tmp_path / "concurrent.jsonl"
    wl.WormLedger.create(path)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env.setdefault("PYTHONUTF8", "1")
    workers, iters = 3, 4
    procs = []
    for wid in range(workers):
        procs.append(subprocess.Popen(
            [sys.executable, "-c", WORKER, str(path), str(wid), str(iters)],
            cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ))
    for proc in procs:
        out, err = proc.communicate(timeout=90)
        assert proc.returncode == 0, (proc.returncode, out, err)
    view = wl.verify_ledger(path, include_entries=True)
    assert view["count"] == workers * iters
    payloads = [e["payload"] for e in view["entries"]]
    assert sorted((p["worker"], p["i"]) for p in payloads) == sorted((w, i) for w in range(workers) for i in range(iters))
    assert [e["seq"] for e in view["entries"]] == list(range(1, workers * iters + 1))
    assert not Path(str(path) + ".lock").exists()
    assert not Path(str(path) + ".lock.guard").exists()
