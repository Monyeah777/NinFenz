"""V7-52 export-checksum × 完整性库（Ed25519 旁路 .sig + FileLock/FileTransaction + WORM anchor/pin）集成测试。

覆盖：无 .sig 旧输出完全向后兼容；有 .sig 且可信公钥正确 → valid；缺/错 key、域错、签名被改、
清单被改/重签 → 明确 signature_check code + invalid + CLI exit 3；generate 崩溃/异常回滚/重试与
多进程并发（锁串行）；export-checksum verify→WORM 账本+签名 checkpoint+外部锚点日志+pin 校验；
旧 V7-52 自身 e2e 由 test_v7_52_e2e.py 另行全量回归。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import ed25519_sign as es  # noqa: E402
from nf_app import export_checksum as xc  # noqa: E402
from nf_app import integrity_integration as ii  # noqa: E402
from nf_app import worm_ledger as wl  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

FX_ROOT = REPO / "app" / "fixtures" / "export_checksum" / "root"
SCHEMA_ROOT = REPO / "app" / "schema" / "export_checksum"
EX_AT = "2026-12-19T16:00:00Z"
EX_BY = "human:checksum-fixture"


def _work(tmp_path: Path, name: str = "export") -> Path:
    d = tmp_path / name
    shutil.copytree(FX_ROOT, d)
    return d


def _keys(tmp_path: Path, name: str = "signer"):
    seed = tmp_path / f"{name}.seed"
    pub = tmp_path / f"{name}.pub"
    info = es.generate_keypair(seed, pub)
    return seed, pub, info


def _validate(kind: str, obj: dict) -> None:
    files = {
        "verify": "nf-export-checksum-verify.schema.json",
        "show": "nf-export-checksum-show.schema.json",
        "list": "nf-export-checksum-list.schema.json",
    }
    schema = json.loads((SCHEMA_ROOT / files[kind]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(obj))
    assert not errs, [(list(e.absolute_path), e.message[:200]) for e in errs][:5]


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _codes(doc: dict) -> list[str]:
    out = [i["code"] for i in doc.get("issues", [])]
    for it in doc.get("items", []):
        out += [i["code"] for i in it.get("issues", [])]
    if isinstance(doc.get("signature_check"), dict):
        out += [i["code"] for i in doc["signature_check"].get("issues", [])]
    return out


def test_optional_sig_verify_show_list_and_tamper_matrix(tmp_path: Path, monkeypatch):
    d = _work(tmp_path)
    seed, pub, info = _keys(tmp_path)
    seed2, pub2, _ = _keys(tmp_path, "other")
    # 1) 无 .sig：旧输出/摘要不变，不出现 signature_check 字段
    base = xc.verify(d)
    _validate("verify", base)
    assert base["valid"] is True and base["state"] == "valid"
    assert "signature_check" not in base
    assert base["verify_digest"] == digest({k: v for k, v in base.items() if k != "verify_digest"})
    show0 = xc.show(d)
    _validate("show", show0)
    assert "signature_check" not in show0
    lst0 = xc.list_manifests(tmp_path)
    _validate("list", lst0)
    assert all("signature_check" not in r for r in lst0["manifests"])
    # 2) 加旁路 .sig（xc.sign_manifest / nf integrity sign 等价）
    signed = xc.sign_manifest(d, seed)
    sig_path = d / xc.MANIFEST_SIG_NAME
    assert sig_path.exists() and signed["domain"] == xc.SIGNATURE_DOMAIN
    assert signed["key_id"] == info["key_id"] and signed["algorithm"] == "Ed25519"
    # .sig 本身不计 unexpected；verify 未提供可信公钥时明确 sig_trust_missing 并 invalid
    unsigned_verify = xc.verify(d)
    _validate("verify", unsigned_verify)
    assert unsigned_verify["valid"] is False and unsigned_verify["state"] == "invalid"
    assert "signature_check" in unsigned_verify
    sc = unsigned_verify["signature_check"]
    assert sc["present"] is True and sc["valid"] is False and sc["status"] == "invalid"
    assert "sig_trust_missing" in _codes(unsigned_verify)
    assert unsigned_verify["unexpected"] == []  # .sig 是已知工具产物，不算 unexpected 文件
    assert unsigned_verify["verify_digest"] == digest({k: v for k, v in unsigned_verify.items() if k != "verify_digest"})
    # 3) 可信公钥正确 → valid；多 key 列表按 key_id 选中
    for keys in ([pub], [pub2, pub], [es.load_public_key(pub)]):
        v = xc.verify(d, trusted_public_keys=keys)
        _validate("verify", v)
        assert v["valid"] is True and v["state"] == "valid" and v["unexpected"] == []
        assert v["signature_check"]["valid"] is True and v["signature_check"]["status"] == "valid"
        assert v["signature_check"]["key_id"] == info["key_id"]
        assert v["signature_check"]["issues"] == []
    # show / list 同样验证签名并保持 schema/digest 自洽
    for fn in (lambda: xc.show(d, trusted_public_keys=[pub]), lambda: xc.list_manifests(tmp_path, trusted_public_keys=[pub])):
        obj = fn()
        _validate("show" if "show_digest" in obj else "list", obj)
        if "show_digest" in obj:
            assert obj["valid"] is True and obj["signature_check"]["valid"] is True
        else:
            row = obj["manifests"][0]
            assert row["valid"] is True and row["signature_check"]["valid"] is True
    # 无公钥时 show/list 也明确报 signature_check 问题并使该项 invalid（fail-closed）
    sh = xc.show(d)
    _validate("show", sh)
    assert sh["valid"] is False and "sig_trust_missing" in _codes(sh)
    lv = xc.list_manifests(tmp_path)
    _validate("list", lv)
    assert lv["counts"]["valid"] == 0 and lv["manifests"][0]["valid"] is False
    assert "sig_trust_missing" in _codes(lv["manifests"][0])
    # 4) 错 key / 混合错 key env / 损坏公钥路径 → 明确 issue
    wrong = xc.verify(d, trusted_public_keys=[pub2])
    _validate("verify", wrong)
    assert wrong["valid"] is False and "sig_untrusted_key" in _codes(wrong)
    bad_env_dir = tmp_path / "badkeys"
    bad_env_dir.mkdir()
    bad_pub = bad_env_dir / "bad.pub"
    bad_pub.write_bytes(b"not a public key")
    bad = xc.verify(d, trusted_public_keys=[pub, bad_pub])
    _validate("verify", bad)
    assert bad["valid"] is False and "sig_trust_invalid" in _codes(bad)
    # 环境变量 NF_INTEGRITY_TRUSTED_KEYS（os.pathsep 分隔）驱动库与真实 CLI
    monkeypatch.setenv("NF_INTEGRITY_TRUSTED_KEYS", str(pub))
    v_env = xc.verify(d)
    assert v_env["valid"] is True and v_env["signature_check"]["valid"] is True
    r, env = _cli(["export-checksum", "verify", str(d), "--json"])
    assert r.returncode == 0 and env["ok"] is True and env["result"]["signature_check"]["valid"] is True
    _validate("verify", env["result"])
    r, env = _cli(["export-checksum", "show", str(d), "--json"])
    assert r.returncode == 0 and env["ok"] is True and env["result"]["signature_check"]["valid"] is True
    # 5) 篡改矩阵：签名位翻转 / 信封坏 / 域错 / 清单改（签名不再匹配）
    saved_sig = sig_path.read_bytes()
    env_obj = loads_strict(saved_sig)
    flipped = dict(env_obj)
    flipped["signature"] = ("0" if env_obj["signature"][0] != "0" else "1") + env_obj["signature"][1:]
    sig_path.write_bytes(canonical_bytes(flipped))
    v_bad_sig = xc.verify(d, trusted_public_keys=[pub])
    _validate("verify", v_bad_sig)
    assert v_bad_sig["valid"] is False and "sig_invalid" in _codes(v_bad_sig)
    r, env = _cli(["export-checksum", "verify", str(d), "--json"])
    assert r.returncode == 3 and env["ok"] is False and env["error"]["code"] == "NF-XCS-003"
    assert env["result"]["signature_check"]["valid"] is False
    sig_path.write_bytes(b"not-json")
    v_mal = xc.verify(d, trusted_public_keys=[pub])
    assert v_mal["valid"] is False and "sig_malformed" in _codes(v_mal)
    # 域错：用其他 domain 重签 → sig_domain_mismatch
    es.sign_file(d / xc.MANIFEST_NAME, seed, domain="nf.other/1", out_path=sig_path)
    v_dom = xc.verify(d, trusted_public_keys=[pub])
    _validate("verify", v_dom)
    assert v_dom["valid"] is False and "sig_domain_mismatch" in _codes(v_dom)
    # 原签名恢复；随后改清单原始字节（保持原 detached 也失效，且 .sig payload 不匹配）
    sig_path.write_bytes(saved_sig)
    assert xc.verify(d, trusted_public_keys=[pub])["valid"] is True
    mpath = d / xc.MANIFEST_NAME
    old_m = mpath.read_bytes()
    mpath.write_bytes(old_m + b" ")
    v_payload = xc.verify(d, trusted_public_keys=[pub])
    _validate("verify", v_payload)
    assert v_payload["valid"] is False and "sig_payload_mismatch" in _codes(v_payload)
    mpath.write_bytes(old_m)
    # 攻击者重造自洽清单+detached（无签名私钥）：旧 .sig 不匹配 → 仍 invalid
    doc = loads_strict(old_m)
    doc["by"] = "evil"
    doc["id"] = xc._manifest_id(doc)
    doc["manifest_digest"] = xc._manifest_digest(doc)
    new_m = canonical_bytes(doc) + b"\n"
    dd = loads_strict((d / xc.DIGEST_NAME).read_bytes())
    dd["manifest_digest"] = doc["manifest_digest"]
    dd["manifest_sha256"] = sha256_hex(new_m)
    dd["bytes"] = len(new_m)
    mpath.write_bytes(new_m)
    (d / xc.DIGEST_NAME).write_bytes(canonical_bytes(dd) + b"\n")
    v_rewrite = xc.verify(d, trusted_public_keys=[pub])
    _validate("verify", v_rewrite)
    assert v_rewrite["valid"] is False
    assert any(c.startswith("sig_") for c in _codes(v_rewrite))
    assert v_rewrite["signature_check"]["valid"] is False
    # 6) .sig 为目录/符号链接 → 明确拒绝（不跟链接）
    mpath.write_bytes(old_m)
    d2 = _work(tmp_path, "sigdir")
    sig_dir = d2 / xc.MANIFEST_SIG_NAME
    sig_dir.mkdir()
    v_dir = xc.verify(d2, trusted_public_keys=[pub])
    assert v_dir["valid"] is False and "sig_not_regular" in _codes(v_dir)
    # .sig 位置不是文件也不应被当作 unexpected
    assert v_dir["unexpected"] == []


def _cli(args: list[str]):
    r = run_cli(*args)
    # run_cli 只接受 --json 放末尾/前均可；直接解析 stdout 单行信封
    raw = r.stdout.strip()
    env = json.loads(raw) if raw else None
    return r, env


def test_generate_transaction_lock_exception_rollback_and_retry(tmp_path: Path, monkeypatch):
    d = _work(tmp_path)
    seed, pub, _ = _keys(tmp_path)
    # 首次无 .sig 基准
    g0 = xc.generate(d, at=EX_AT, by=EX_BY)
    assert g0["action"] in ("updated", "unchanged", "created")
    assert xc.verify(d)["valid"] is True
    m_before = (d / xc.MANIFEST_NAME).read_bytes()
    d_before = (d / xc.DIGEST_NAME).read_bytes()
    # 故障注入（普通异常）：after_apply:0 时立即整体回滚，两个产物字节回到 before
    def boom(stage: str) -> None:
        if stage == "after_apply:0":
            raise RuntimeError("injected export-checksum txn failure")
    monkeypatch.setattr(xc, "_txn_failpoint", boom)
    with pytest.raises(RuntimeError, match="injected"):
        xc.generate(d, at="2026-12-20T01:00:00Z", by="human:boom")
    assert (d / xc.MANIFEST_NAME).read_bytes() == m_before
    assert (d / xc.DIGEST_NAME).read_bytes() == d_before
    v_old = xc.verify(d)
    assert v_old["valid"] is True and v_old["state"] == "valid"
    monkeypatch.setattr(xc, "_txn_failpoint", None)
    # 事务 journal 位于导出目录外兄弟隐藏目录；失败事务已 rolled_back，recover 无待处理
    jr = xc._txn_journal_root(d)
    assert jr.parent == d.parent / xc.TXN_DIR_NAME
    assert xc.recover_generate(d) == []
    assert not (d / xc.TXN_DIR_NAME).exists()
    # 正常重试：updated 成功，双文件一致并通过 verify
    g1 = xc.generate(d, at="2026-12-20T01:00:00Z", by="human:retry")
    assert g1["action"] == "updated" and g1["changed"] is True
    v_new = xc.verify(d)
    assert v_new["valid"] is True and v_new["state"] == "valid"
    assert v_new["verify_digest"] == digest({k: v for k, v in v_new.items() if k != "verify_digest"})
    # 再次同参 generate：幂等 unchanged 且产物 mtime 不变
    snap_m = (d / xc.MANIFEST_NAME).stat().st_mtime_ns
    snap_d = (d / xc.DIGEST_NAME).stat().st_mtime_ns
    g2 = xc.generate(d, at="2026-12-20T01:00:00Z", by="human:retry")
    assert g2["action"] == "unchanged" and g2["changed"] is False
    assert (d / xc.MANIFEST_NAME).stat().st_mtime_ns == snap_m
    assert (d / xc.DIGEST_NAME).stat().st_mtime_ns == snap_d
    assert not (d / ".nf-export-checksum-txn").exists()
    assert not list(d.rglob(".nf-txn-tmp-*"))


def test_generate_hard_crash_recovery_and_concurrent_processes(tmp_path: Path):
    d = _work(tmp_path, "crash")
    m_before = (d / xc.MANIFEST_NAME).read_bytes()
    d_before = (d / xc.DIGEST_NAME).read_bytes()
    child = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import export_checksum as xc
d = sys.argv[1]
def hook(stage):
    if stage == "after_apply:0":
        os._exit(23)
xc._txn_failpoint = hook
xc.generate(d, at="2026-12-21T01:00:00Z", by="human:crash")
'''
    env = _env()
    env["NF_CLI_DIR"] = str(CLI_DIR)
    proc = subprocess.run([sys.executable, "-c", child, str(d)], cwd=str(REPO), env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 23, (proc.returncode, proc.stdout, proc.stderr)
    # 硬崩后：manifest 已替换、digest 还是旧的 → verify 必失败（中间态可见，但可恢复）
    assert (d / xc.MANIFEST_NAME).read_bytes() != m_before
    assert (d / xc.DIGEST_NAME).read_bytes() == d_before
    v_broken = xc.verify(d)
    assert v_broken["valid"] is False
    # 下一次 generate 在锁内自动 roll-forward 旧事务，然后发现字节已一致 → unchanged
    g = xc.generate(d, at="2026-12-21T01:00:00Z", by="human:crash")
    assert g["action"] == "unchanged"
    v_ok = xc.verify(d)
    assert v_ok["valid"] is True and v_ok["state"] == "valid"
    assert xc.recover_generate(d) == []
    jr = xc._txn_journal_root(d)
    assert ft_committed_count(jr) >= 1
    assert not list(jr.glob("staged/*")) and not list(jr.glob("backups/*"))
    # 并发：4 个真实子进程同时 generate 同一导出目录；锁串行 → 恰好 1 个 created，其余 unchanged
    dc = _work(tmp_path, "concurrent")
    runner = r'''
import json, os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import export_checksum as xc
res = xc.generate(sys.argv[1], at="2026-12-21T02:00:00Z", by="human:concurrent")
print(json.dumps({"action": res["action"], "changed": res["changed"]}))
'''
    procs = [
        subprocess.Popen([sys.executable, "-c", runner, str(dc)], cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(4)
    ]
    outs = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, (p.returncode, out, err)
        outs.append(json.loads(out.strip().splitlines()[-1]))
    assert sorted(o["action"] for o in outs) == ["unchanged", "unchanged", "unchanged", "updated"], outs
    assert xc.verify(dc)["valid"] is True
    assert xc.recover_generate(dc) == []
    assert not (xc._txn_journal_root(dc) / "generate.lock").exists()
    assert not (xc._txn_journal_root(dc) / "generate.lock.guard").exists()


def ft_committed_count(journal_root: Path) -> int:
    jdir = journal_root / "journals"
    if not jdir.exists():
        return 0
    count = 0
    for p in jdir.glob("*.json"):
        obj = loads_strict(p.read_bytes())
        if obj.get("state") == "committed":
            count += 1
    return count


def test_export_checksum_anchor_worm_ledger_checkpoint_pin_and_cli(tmp_path: Path):
    d = _work(tmp_path)
    seed, pub, info = _keys(tmp_path, "audit")
    seed2, pub2, _ = _keys(tmp_path, "other-audit")
    xc.sign_manifest(d, seed)
    ledger = tmp_path / "audit" / "ledger.jsonl"
    anchor = tmp_path / "external" / "anchor.jsonl"
    pin_path = tmp_path / "external" / "pin.json"
    res = ii.export_checksum_anchor(
        d, ledger_path=ledger, anchor_path=anchor, private_key=seed,
        trusted_public_keys=[pub], pin_out=pin_path, at=1000,
    )
    assert res["ok"] is True and res["anchored"] is True and res["entry"]["seq"] == 1
    assert res["checkpoint"]["count"] == 1 and res["checkpoint"]["key_id"] == info["key_id"]
    assert res["anchor_record"]["index"] == 1 and res["signature_checked"] is True
    assert res["signature_key_id"] == info["key_id"]
    assert pin_path.exists() and pin_path.read_bytes() == canonical_bytes(res["pin"])
    assert wl.verify_ledger(ledger)["count"] == 1
    pin = loads_strict(pin_path.read_bytes())
    ver = ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub], pin=pin)
    assert ver["verified"] is True and ver["entry_seq"] == 1 and ver["pin_checked"] is True
    assert ver["signature_checked"] is True and ver["signature_valid"] is True
    assert ver["verify_digest"] == res["verify_digest"]
    assert ver["manifest_digest"] == res["manifest_digest"]
    # 未签清单（无 .sig）也能锚定/校验，但 signature_checked=False（可选不强迫签名）
    d2 = _work(tmp_path, "unsigned")
    ledger2, anchor2 = tmp_path / "u" / "ledger.jsonl", tmp_path / "u" / "anchor.jsonl"
    r2 = ii.export_checksum_anchor(d2, ledger_path=ledger2, anchor_path=anchor2, private_key=seed,
                                   trusted_public_keys=[pub], at=1001)
    assert r2["signature_checked"] is False and r2["signature_key_id"] is None
    v2 = ii.export_checksum_anchor_verify(d2, ledger_path=ledger2, anchor_path=anchor2, trusted_public_keys=[pub])
    assert v2["verified"] is True and v2["signature_checked"] is False and v2["pin_checked"] is False
    # 当前导出文件被改 → 锚定校验拒绝
    target = d / "build-receipt" / "artifacts" / "final.md"
    saved = target.read_bytes()
    target.write_bytes(saved + b"tampered")
    with pytest.raises(wl.WormError):
        ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub], pin=pin)
    target.write_bytes(saved)
    assert ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub], pin=pin)["verified"] is True
    # 账本截断（删最后一条）→ 锚点/pin 校验拒绝
    saved_ledger = ledger.read_bytes()
    ledger.write_bytes(b"")
    with pytest.raises(wl.WormError):
        ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub], pin=pin)
    ledger.write_bytes(saved_ledger)
    # 再改清单并重签、重生成、再次锚定 → 新锚点 index=2；旧 pin 仍可验（append-only 延伸）
    xc.generate(d, at="2026-12-21T03:00:00Z", by="human:second")
    xc.sign_manifest(d, seed)
    res3 = ii.export_checksum_anchor(d, ledger_path=ledger, anchor_path=anchor, private_key=seed,
                                     trusted_public_keys=[pub], at=1002)
    assert res3["entry"]["seq"] == 2 and res3["anchor_record"]["index"] == 2
    assert res3["checkpoint"]["count"] == 2
    assert ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub], pin=pin)["anchor_count"] == 2
    new_pin = res3["pin"]
    # 把外部 anchor 日志回滚到旧副本（只留第 1 条）→ 新 pin 校验拒绝（旧副本回滚检测）
    old_anchor = tmp_path / "external" / "anchor_old.jsonl"
    anchor_lines = anchor.read_bytes()[:-1].split(b"\n")
    old_anchor.write_bytes(anchor_lines[0] + b"\n")
    with pytest.raises(wl.WormError):
        ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=old_anchor, trusted_public_keys=[pub], pin=new_pin)
    # 当前结果换回旧导出状态（使用先前备份文件？）→ 用 generate 旧 at/by 但在新 pin 下被锚点日志拒绝；
    # 简化：未带 pin 用旧 anchor(只有 cp1) + 旧结果不匹配 → 拒绝
    d_old = _work(tmp_path, "oldstate")
    xc.sign_manifest(d_old, seed)
    with pytest.raises(wl.WormError):
        ii.export_checksum_anchor_verify(d_old, ledger_path=ledger, anchor_path=old_anchor, trusted_public_keys=[pub])
    # 错 key 验签 → WormError
    with pytest.raises(wl.WormError):
        ii.export_checksum_anchor_verify(d, ledger_path=ledger, anchor_path=anchor, trusted_public_keys=[pub2], pin=new_pin)
    # 独立 CLI（nf integrity 透传的同一入口）走通 anchor + verify + pin；错误场景 exit 1
    led3 = tmp_path / "cli" / "ledger.jsonl"
    anc3 = tmp_path / "cli" / "anchor.jsonl"
    pin3 = tmp_path / "cli" / "pin.json"
    r, env = _cli(["integrity", "xcs-anchor", "--dir", str(d), "--ledger", str(led3), "--anchor", str(anc3),
                   "--key", str(seed), "--public", str(pub), "--pin-out", str(pin3), "--at", "2000", "--json"])
    assert r.returncode == 0 and env["ok"] is True and env["result"]["anchored"] is True
    r, env = _cli(["integrity", "xcs-anchor-verify", "--dir", str(d), "--ledger", str(led3), "--anchor", str(anc3),
                   "--public", str(pub), "--pin", str(pin3), "--json"])
    assert r.returncode == 0 and env["ok"] is True and env["result"]["verified"] is True
    assert env["result"]["pin_checked"] is True and env["result"]["signature_checked"] is True
    # 用错公钥走 CLI → exit 1 JSON error
    r, env = _cli(["integrity", "xcs-anchor-verify", "--dir", str(d), "--ledger", str(led3), "--anchor", str(anc3),
                   "--public", str(pub2), "--pin", str(pin3), "--json"])
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"]
