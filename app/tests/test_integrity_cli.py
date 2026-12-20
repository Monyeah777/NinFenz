"""独立完整性 CLI（python -m nf_app.integrity_cli）真实子进程 + 旁路 .sig 集成测试。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import ed25519_sign as es  # noqa: E402


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _run(*args: str) -> tuple[subprocess.CompletedProcess, dict | None]:
    proc = subprocess.run(
        [sys.executable, "-m", "nf_app.integrity_cli", *args],
        cwd=str(REPO), env=_env(), capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    obj = None
    if len(lines) == 1:
        try:
            obj = json.loads(lines[0])
        except json.JSONDecodeError:
            obj = None
    return proc, obj


def test_cli_keygen_sign_verify_ledger_checkpoint_anchor_flow(tmp_path: Path):
    priv = tmp_path / "keys" / "signer.seed"
    pub = tmp_path / "keys" / "signer.pub"
    proc, out = _run("keygen", "--private", str(priv), "--public", str(pub))
    assert proc.returncode == 0 and out["ok"] is True, (proc.stdout, proc.stderr)
    assert out["alg"] == "Ed25519" and out["format"] == "nf-keypair-info/1"
    assert priv.stat().st_size == 32 and priv.read_bytes().hex() not in proc.stdout
    assert priv.read_bytes().hex() not in proc.stderr
    assert len(out["key_id"]) == 64
    # 默认拒绝覆盖已有密钥
    proc2, out2 = _run("keygen", "--private", str(priv), "--public", str(pub))
    assert proc2.returncode == 1 and out2["ok"] is False and "已存在" in out2["error"]
    # 签任意文件 → 默认旁路 <input>.sig
    artifact = tmp_path / "artifact.json"
    artifact.write_bytes(b'{"format":"nf-demo/1","files":[],"digest":"abc"}')
    proc, out = _run("sign", "--input", str(artifact), "--key", str(priv), "--domain", "nf.file/1")
    assert proc.returncode == 0 and out["ok"] is True
    sig = artifact.with_name(artifact.name + ".sig")
    assert sig.exists() and out["signature_path"] == str(sig)
    assert out["domain"] == "nf.file/1" and out["key_id"] == json.loads(pub.read_text(encoding="utf-8"))["key_id"]
    assert priv.read_bytes().hex() not in proc.stdout
    proc, out = _run("verify", "--input", str(artifact), "--signature", str(sig), "--public", str(pub), "--domain", "nf.file/1")
    assert proc.returncode == 0 and out["ok"] is True and out["verified"] is True
    proc, out = _run("verify", "--input", str(artifact), "--signature", str(sig), "--public", str(pub), "--domain", "nf.other/1")
    assert proc.returncode == 1 and out["ok"] is False and out["verified"] is False and "域" in out["error"]
    artifact.write_bytes(artifact.read_bytes() + b" ")
    proc, out = _run("verify", "--input", str(artifact), "--signature", str(sig), "--public", str(pub))
    assert proc.returncode == 1 and out["ok"] is False and out["verified"] is False
    artifact.write_bytes(b'{"format":"nf-demo/1","files":[],"digest":"abc"}')
    # ledger-init → append（字面量与 @文件）→ verify
    ledger = tmp_path / "ledger.jsonl"
    proc, out = _run("ledger-init", "--ledger", str(ledger))
    assert proc.returncode == 0 and out["ok"] is True
    proc, out = _run("ledger-append", "--ledger", str(ledger), "--payload", '{"event":"a"}', "--at", "100")
    assert proc.returncode == 0 and out["ok"] is True and out["entry"]["seq"] == 1
    payload_file = tmp_path / "payload.json"
    payload_file.write_text('{"event":"b","n":2}', encoding="utf-8")
    proc, out = _run("ledger-append", "--ledger", str(ledger), "--payload", "@" + str(payload_file), "--at", "101")
    assert proc.returncode == 0 and out["entry"]["seq"] == 2 and out["entry"]["payload"] == {"event": "b", "n": 2}
    proc, out = _run("ledger-verify", "--ledger", str(ledger), "--entries")
    assert proc.returncode == 0 and out["ledger"]["ok"] is True and out["ledger"]["count"] == 2
    assert [e["payload"] for e in out["ledger"]["entries"]] == [{"event": "a"}, {"event": "b", "n": 2}]
    # checkpoint-create → checkpoint-verify
    cp_path = tmp_path / "checkpoint.json"
    proc, out = _run("checkpoint-create", "--ledger", str(ledger), "--key", str(priv), "--out", str(cp_path), "--at", "200")
    assert proc.returncode == 0 and out["ok"] is True and out["checkpoint"]["count"] == 2
    assert priv.read_bytes().hex() not in proc.stdout
    proc, out = _run("checkpoint-verify", "--ledger", str(ledger), "--checkpoint", str(cp_path), "--public", str(pub))
    assert proc.returncode == 0 and out["ok"] is True and out["ledger"]["checkpoint_count"] == 2
    # 篡改 checkpoint 的 head → 验签/结构失败，exit 1
    cp_obj = json.loads(cp_path.read_text(encoding="utf-8"))
    cp_obj["head"] = ("0" if cp_obj["head"][0] != "0" else "1") + cp_obj["head"][1:]
    bad_cp = tmp_path / "bad_checkpoint.json"
    bad_cp.write_text(json.dumps(cp_obj), encoding="utf-8")
    proc, out = _run("checkpoint-verify", "--ledger", str(ledger), "--checkpoint", str(bad_cp), "--public", str(pub))
    assert proc.returncode == 1 and out["ok"] is False
    # anchor-append → anchor-pin → anchor-verify（带 pin 与 ledger）
    anchor = tmp_path / "external" / "anchor.jsonl"
    proc, out = _run("anchor-append", "--anchor", str(anchor), "--checkpoint", str(cp_path), "--public", str(pub), "--at", "201")
    assert proc.returncode == 0 and out["ok"] is True and out["record"]["index"] == 1
    pin_path = tmp_path / "external" / "pin.json"
    proc, out = _run("anchor-pin", "--anchor", str(anchor), "--public", str(pub), "--out", str(pin_path))
    assert proc.returncode == 0 and out["ok"] is True and pin_path.exists() and out["pin"]["index"] == 1
    proc, out = _run("anchor-verify", "--anchor", str(anchor), "--ledger", str(ledger), "--public", str(pub), "--pin", str(pin_path))
    assert proc.returncode == 0 and out["ok"] is True and out["anchor"]["pin_checked"] is True
    # 回滚锚点日志只剩空/旧 → 带 pin 的 CLI 验证 exit 1
    anchor.write_bytes(b"")
    proc, out = _run("anchor-verify", "--anchor", str(anchor), "--ledger", str(ledger), "--public", str(pub), "--pin", str(pin_path))
    assert proc.returncode == 1 and out["ok"] is False
    # 未受信公钥验证 → exit 1
    priv2, pub2 = tmp_path / "keys" / "other.seed", tmp_path / "keys" / "other.pub"
    proc, _ = _run("keygen", "--private", str(priv2), "--public", str(pub2))
    assert proc.returncode == 0
    proc, out = _run("checkpoint-verify", "--ledger", str(ledger), "--checkpoint", str(cp_path), "--public", str(pub2))
    assert proc.returncode == 1 and out["ok"] is False
    # 不存在的文件 → JSON 错误信封 + exit 1
    proc, out = _run("verify", "--input", str(tmp_path / "missing"), "--signature", str(sig), "--public", str(pub))
    assert proc.returncode == 1 and out["ok"] is False


def test_cli_txn_apply_list_recover(tmp_path: Path):
    base = tmp_path / "base"
    jr = tmp_path / "journal"
    base.mkdir()
    (base / "a.txt").write_bytes(b"A0")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({
        "txid": "cli-txn-1",
        "writes": {"a.txt": "A1", "sub/b.txt": "B1"},
        "deletes": [],
    }), encoding="utf-8")
    proc, out = _run("txn-apply", "--base", str(base), "--journal-root", str(jr), "--spec", str(spec))
    assert proc.returncode == 0 and out["ok"] is True, (proc.stdout, proc.stderr)
    receipt = out["receipt"]
    assert receipt["state"] == "committed" and receipt["txid"] == "cli-txn-1"
    assert (base / "a.txt").read_bytes() == b"A1" and (base / "sub" / "b.txt").read_bytes() == b"B1"
    proc, out = _run("txn-list", "--journal-root", str(jr))
    assert proc.returncode == 0 and out["transactions"][0]["txid"] == "cli-txn-1" and out["transactions"][0]["state"] == "committed"
    proc, out = _run("txn-recover", "--journal-root", str(jr))
    assert proc.returncode == 0 and out["recovered"] == []
    # 越界目标拒绝，exit 1，不创建越界文件
    bad_spec = tmp_path / "bad_spec.json"
    bad_spec.write_text(json.dumps({"writes": {"../escape.txt": "x"}}), encoding="utf-8")
    proc, out = _run("txn-apply", "--base", str(base), "--journal-root", str(jr), "--spec", str(bad_spec))
    assert proc.returncode == 1 and out["ok"] is False
    assert not (tmp_path / "escape.txt").exists() and not (base.parent / "escape.txt").exists()
    # 幂等：同 txid 同 spec 重放 replayed=True
    proc, out = _run("txn-apply", "--base", str(base), "--journal-root", str(jr), "--spec", str(spec))
    assert proc.returncode == 0 and out["receipt"]["replayed"] is True
    assert (base / "a.txt").read_bytes() == b"A1"


def test_sidecar_signatures_for_v7_style_artifacts_without_touching_originals(tmp_path: Path):
    """通用旁路签名可直接给 V7-52/51/80 等产物加 .sig：不改原文件字节，不依赖那些模块。"""
    priv = tmp_path / "signer.seed"
    pub = tmp_path / "signer.pub"
    es.generate_keypair(priv, pub)
    artifacts = {
        "checksums.nf-export-checksum.json": ("nf.export-checksum/1", {"format": "nf-export-checksum/1", "manifest_digest": "a" * 64, "files": [{"path": "readme.md", "sha256": "b" * 64, "bytes": 12}]}),
        "archive-pack.json": ("nf.preservation-archive/1", {"format": "nf-preservation-archive/1", "archive_digest": "c" * 64, "packs": []}),
        "review-package.json": ("nf.review-package/1", {"format": "nf-review-package/1", "readonly": True, "pack_digest": "d" * 64, "blocks": []}),
    }
    for name, (domain, obj) in artifacts.items():
        path = tmp_path / name
        raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        path.write_bytes(raw)
        env = es.sign_file(path, priv, domain=domain)
        sig_path = path.with_name(path.name + ".sig")
        assert sig_path.exists() and es.load_envelope(sig_path) == env
        assert es.verify_file(path, sig_path, pub, expected_domain=domain) is True
        assert path.read_bytes() == raw  # 原件字节完全未动
        # 用其他产物域名验不过（域分离）
        other_domain = next(d for d, _ in artifacts.values() if d != domain)
        assert es.verify_file(path, sig_path, pub, expected_domain=other_domain) is False
    # .sig 文件是 canonical JSON（无尾换行）
    for name in artifacts:
        sig_path = tmp_path / (name + ".sig")
        obj = es.load_envelope(sig_path)
        assert sig_path.read_bytes() == es.envelope_bytes(obj)
