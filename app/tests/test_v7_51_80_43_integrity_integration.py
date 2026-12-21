"""task-196：V7-51 preservation archive / V7-80 review package / V7-43 build receipt 可选 .sig 集成 + build receipt 写入锁/事务。

覆盖：三者 verify/show 无 .sig 旧输出不变；有 .sig 且可信公钥正确 → valid/current 且 signature_check 有效；
缺 key、错 key、域错、签名篡改、非普通文件、产物被改 → 明确 sig_* issue + invalid（verify/show 的既有 fail-closed）；
环境变量 NF_INTEGRITY_TRUSTED_KEYS；schema 校验；build_receipt.generate 接 FileLock+FileTransaction 的异常回滚、
真实 os._exit 崩溃恢复、并发 generate。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import build_receipt as br  # noqa: E402
from nf_app import ed25519_sign as es  # noqa: E402
from nf_app import preservation_archive as pa  # noqa: E402
from nf_app import review_pack as rvp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

PAR_FX = REPO / "app" / "fixtures" / "preservation_archive"
PAR_EX = loads_strict((PAR_FX / "examples.json").read_bytes())
RVP_FX = REPO / "app" / "fixtures" / "review_pack"
RVP_EX = loads_strict((RVP_FX / "examples.json").read_bytes())
BRC_FX = REPO / "app" / "fixtures" / "build_receipt"
BRC_EX = json.loads((BRC_FX / "examples.json").read_text(encoding="utf-8"))
BRC_AT = BRC_EX["at"]
BRC_BY = BRC_EX["by"]
BRC_RID = BRC_EX["receipt"]["id"]
BRC_RECORD = BRC_EX["record"]["id"]
RVP_AT = "2026-12-20T01:30:00Z"
RVP_BY = "human:author"


def _keys(tmp_path: Path):
    seed = tmp_path / "signer.seed"
    pub = tmp_path / "signer.pub"
    seed2 = tmp_path / "other.seed"
    pub2 = tmp_path / "other.pub"
    es.generate_keypair(seed, pub)
    es.generate_keypair(seed2, pub2)
    return seed, pub, seed2, pub2


def _validate(schema_path: Path, obj: dict) -> None:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(obj))
    assert not errs, [(list(e.absolute_path), e.message[:200]) for e in errs][:5]


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NF_CLI_DIR"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _has_code(issues: list[dict], code: str) -> bool:
    return any(i.get("code") == code for i in issues)


def _sig_valid(x: dict) -> bool:
    sc = x.get("signature_check")
    return isinstance(sc, dict) and sc.get("valid") is True and sc.get("status") == "valid"


def test_preservation_archive_optional_sig_verify_show(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    seed, pub, _seed2, pub2 = _keys(tmp_path)
    work = tmp_path / "par"
    shutil.copytree(PAR_FX / "root", work)
    rel = PAR_EX["packs"]["1.0.0"]["archive_path"]
    archive = work / rel
    sig = Path(str(archive) + ".sig")
    # 无 .sig：旧输出完全不变
    base = pa.verify(root=work)
    _validate(REPO / "app/schema/preservation_archive/nf-preservation-verify.schema.json", base)
    assert base["verified"] is True and base["state"] == "valid" and "signature_check" not in base
    item0 = next(i for i in base["items"] if i["path"] == rel and i["kind"] == "archive")
    assert "signature_check" not in item0
    assert base["verify_digest"] == digest({k: v for k, v in base.items() if k != "verify_digest"})
    show0 = pa.show_archive(rel, root=work)
    _validate(REPO / "app/schema/preservation_archive/nf-preservation-show.schema.json", show0)
    assert show0["state"] == "valid" and "signature_check" not in show0
    assert show0["show_digest"] == digest({k: v for k, v in show0.items() if k != "show_digest"})
    # 加旁路 .sig
    es.sign_file(archive, seed, domain="nf.preservation-archive/1", out_path=sig)
    assert sig.exists()
    # 缺可信公钥：明确 sig_trust_missing，invalid（item 与 show）
    no_key = pa.verify(root=work)
    _validate(REPO / "app/schema/preservation_archive/nf-preservation-verify.schema.json", no_key)
    assert no_key["verified"] is False and no_key["state"] == "invalid"
    it = next(i for i in no_key["items"] if i["path"] == rel and i["kind"] == "archive")
    assert it["valid"] is False and _has_code(it["issues"], "sig_trust_missing")
    assert it["signature_check"]["valid"] is False
    show_nk = pa.show_archive(rel, root=work)
    assert show_nk["state"] == "invalid" and _has_code(show_nk["issues"], "sig_trust_missing")
    assert show_nk["signature_check"]["valid"] is False
    # 正确 trusted key → valid；show 同样；schema/digest 自洽
    ok = pa.verify(root=work, trusted_public_keys=[pub])
    _validate(REPO / "app/schema/preservation_archive/nf-preservation-verify.schema.json", ok)
    assert ok["verified"] is True and ok["state"] == "valid"
    it_ok = next(i for i in ok["items"] if i["path"] == rel and i["kind"] == "archive")
    assert _sig_valid(it_ok) and it_ok["signature_check"]["key_id"] == hashlib.sha256(es.load_public_key(pub)).hexdigest()
    assert ok["verify_digest"] == digest({k: v for k, v in ok.items() if k != "verify_digest"})
    show_ok = pa.show_archive(rel, root=work, trusted_public_keys=[pub])
    _validate(REPO / "app/schema/preservation_archive/nf-preservation-show.schema.json", show_ok)
    assert show_ok["state"] == "valid" and _sig_valid(show_ok)
    assert show_ok["show_digest"] == digest({k: v for k, v in show_ok.items() if k != "show_digest"})
    # 环境变量驱动（不显式传参）
    monkeypatch.setenv("NF_INTEGRITY_TRUSTED_KEYS", str(pub))
    assert pa.verify(root=work)["verified"] is True
    assert pa.show_archive(rel, root=work)["state"] == "valid"
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    # 错 key → sig_untrusted_key invalid
    wrong = pa.verify(root=work, trusted_public_keys=[pub2])
    assert wrong["verified"] is False and _has_code(next(i for i in wrong["items"] if i["path"] == rel)["issues"], "sig_untrusted_key")
    assert pa.show_archive(rel, root=work, trusted_public_keys=[pub2])["state"] == "invalid"
    # 签名篡改 → sig_invalid
    saved = sig.read_bytes()
    env_obj = loads_strict(saved)
    flipped = dict(env_obj)
    flipped["signature"] = ("0" if env_obj["signature"][0] != "0" else "1") + env_obj["signature"][1:]
    sig.write_bytes(canonical_bytes(flipped))
    bad_sig = pa.verify(root=work, trusted_public_keys=[pub])
    assert bad_sig["verified"] is False and _has_code(next(i for i in bad_sig["items"] if i["path"] == rel)["issues"], "sig_invalid")
    # 域错 → sig_domain_mismatch
    es.sign_file(archive, seed, domain="nf.other/1", out_path=sig)
    bad_dom = pa.verify(root=work, trusted_public_keys=[pub])
    assert bad_dom["verified"] is False and _has_code(next(i for i in bad_dom["items"] if i["path"] == rel)["issues"], "sig_domain_mismatch")
    # 非普通文件 → sig_not_regular
    sig.unlink()
    sig.mkdir()
    bad_nonreg = pa.verify(root=work, trusted_public_keys=[pub])
    assert bad_nonreg["verified"] is False and _has_code(next(i for i in bad_nonreg["items"] if i["path"] == rel)["issues"], "sig_not_regular")
    sig.rmdir()
    # 原签名恢复后改档案字节 → sig_payload_mismatch（签名不再匹配）
    sig.write_bytes(saved)
    assert pa.verify(root=work, trusted_public_keys=[pub])["verified"] is True
    raw = archive.read_bytes()
    archive.write_bytes(raw + b" ")
    tampered = pa.verify(root=work, trusted_public_keys=[pub])
    assert tampered["verified"] is False
    it_t = next(i for i in tampered["items"] if i["path"] == rel)
    assert _has_code(it_t["issues"], "sig_payload_mismatch") and it_t["signature_check"]["valid"] is False
    assert pa.show_archive(rel, root=work, trusted_public_keys=[pub])["state"] == "invalid"




def _review_root(tmp_path: Path, name: str = "rvp_root") -> tuple[Path, str, Path]:
    root = tmp_path / name
    rd = root / "review-docs"
    rd.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(RVP_FX / "source_doc.json", rd / "rvd_launch_notes.json")
    exp = rvp.export_doc(root, "rvd_launch_notes", at=RVP_AT, by=RVP_BY)
    pid = exp["package"]["id"] if isinstance(exp.get("package"), dict) else RVP_EX["package"]["id"]
    pfile = root / "review-packages" / pid / "package.json"
    return root, pid, pfile


def test_review_package_optional_sig_verify_show(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    seed, pub, _seed2, pub2 = _keys(tmp_path)
    root, pid, pfile = _review_root(tmp_path)
    sig = pfile.parent / "package.json.sig"
    VS = REPO / "app/schema/review_pack/nf-review-verify.schema.json"
    SS = REPO / "app/schema/review_pack/nf-review-show.schema.json"
    base = rvp.verify(root)
    _validate(VS, base)
    assert base["state"] == "current" and base["verified"] is True
    assert "signature_check" not in base and all("signature_check" not in p for p in base["packages"])
    show0 = rvp.show_package(root, pid)
    _validate(SS, show0)
    assert show0["state"] == "current" and "signature_check" not in show0
    assert show0["show_digest"] == rvp._digest_obj({k: v for k, v in show0.items() if k != "show_digest"})
    es.sign_file(pfile, seed, domain="nf.review-package/1", out_path=sig)
    # 缺 key → verify 抛 NF-RVP-003，result 中明确 sig_trust_missing / signature_check invalid
    with pytest.raises(AppError) as e_nk:
        rvp.verify(root)
    assert e_nk.value.code == "NF-RVP-003" and isinstance(e_nk.value.result, dict)
    _validate(VS, e_nk.value.result)
    res_nk = e_nk.value.result
    assert res_nk["state"] == "invalid" and res_nk["verified"] is False
    assert _has_code(res_nk["issues"], "sig_trust_missing")
    assert res_nk["signature_check"]["valid"] is False and res_nk["packages"][0]["signature_check"]["valid"] is False
    with pytest.raises(AppError) as e_nk_show:
        rvp.show_package(root, pid)
    assert e_nk_show.value.code == "NF-RVP-003" and "sig_trust_missing" in str(e_nk_show.value)
    # 正确 key → current + signature_check valid；show 同样；schema/digest 自洽
    ok = rvp.verify(root, trusted_public_keys=[pub])
    _validate(VS, ok)
    assert ok["state"] == "current" and ok["verified"] is True and _sig_valid(ok)
    assert ok["packages"][0]["signature_check"]["valid"] is True
    assert ok["result_digest"] == rvp._digest_obj({k: v for k, v in ok.items() if k != "result_digest"})
    show_ok = rvp.show_package(root, pid, trusted_public_keys=[pub])
    _validate(SS, show_ok)
    assert show_ok["state"] == "current" and _sig_valid(show_ok)
    assert show_ok["show_digest"] == rvp._digest_obj({k: v for k, v in show_ok.items() if k != "show_digest"})
    # 环境变量
    monkeypatch.setenv("NF_INTEGRITY_TRUSTED_KEYS", str(pub))
    assert rvp.verify(root)["state"] == "current"
    assert rvp.show_package(root, pid)["signature_check"]["valid"] is True
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    # 错 key
    with pytest.raises(AppError) as e_wrong:
        rvp.verify(root, trusted_public_keys=[pub2])
    assert e_wrong.value.code == "NF-RVP-003" and _has_code(e_wrong.value.result["issues"], "sig_untrusted_key")
    # 签名篡改 → sig_invalid
    saved = sig.read_bytes()
    env_obj = loads_strict(saved)
    flipped = dict(env_obj)
    flipped["signature"] = ("0" if env_obj["signature"][0] != "0" else "1") + env_obj["signature"][1:]
    sig.write_bytes(canonical_bytes(flipped))
    with pytest.raises(AppError) as e_tam:
        rvp.verify(root, trusted_public_keys=[pub])
    assert e_tam.value.code == "NF-RVP-003" and _has_code(e_tam.value.result["issues"], "sig_invalid")
    # 域错
    es.sign_file(pfile, seed, domain="nf.other/1", out_path=sig)
    with pytest.raises(AppError) as e_dom:
        rvp.verify(root, trusted_public_keys=[pub])
    assert _has_code(e_dom.value.result["issues"], "sig_domain_mismatch")
    # 非普通文件
    sig.unlink()
    sig.mkdir()
    with pytest.raises(AppError) as e_nr:
        rvp.verify(root, trusted_public_keys=[pub])
    assert _has_code(e_nr.value.result["issues"], "sig_not_regular")
    sig.rmdir()
    # 原签名恢复后改 package 字节 → sig_payload_mismatch（加上既有 package 非canonical等 invalid）
    sig.write_bytes(saved)
    assert rvp.verify(root, trusted_public_keys=[pub])["state"] == "current"
    raw = pfile.read_bytes()
    pfile.write_bytes(raw + b" ")
    with pytest.raises(AppError) as e_pay:
        rvp.verify(root, trusted_public_keys=[pub])
    assert e_pay.value.code == "NF-RVP-003"
    assert _has_code(e_pay.value.result["issues"], "sig_payload_mismatch")


def _brc_root(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "brcroot"
    shutil.copytree(BRC_FX / "root", root)
    return root, root / BRC_EX["receipt"]["path"]


def test_build_receipt_optional_sig_verify_show(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    seed, pub, _seed2, pub2 = _keys(tmp_path)
    root, rcpt = _brc_root(tmp_path)
    sig = Path(str(rcpt) + ".sig")
    VS = REPO / "app/schema/build_receipt/nf-build-receipt-verify.schema.json"
    SS = REPO / "app/schema/build_receipt/nf-build-receipt-show.schema.json"
    base = br.verify(BRC_RID, root=root)
    _validate(VS, base)
    assert base["state"] == "current" and base["verified"] is True
    assert "signature_check" not in base and all("signature_check" not in i for i in base["items"])
    assert base["verify_digest"] == digest({k: v for k, v in base.items() if k != "verify_digest"})
    show0 = br.show(BRC_RID, root=root)
    _validate(SS, show0)
    assert show0["state"] == "current" and show0["verified"] is True and "signature_check" not in show0
    assert show0["show_digest"] == digest({k: v for k, v in show0.items() if k != "show_digest"})
    es.sign_file(rcpt, seed, domain="nf.build-receipt/1", out_path=sig)
    # 缺 key → invalid（issue kind=integrity），verify 返回 invalid 结果；show 抛 NF-BRC-003 带 result
    nk = br.verify(BRC_RID, root=root)
    _validate(VS, nk)
    assert nk["state"] == "invalid" and nk["verified"] is False
    assert _has_code(nk["issues"], "sig_trust_missing") and nk["signature_check"]["valid"] is False
    assert nk["items"][0]["signature_check"]["valid"] is False
    assert nk["verify_digest"] == digest({k: v for k, v in nk.items() if k != "verify_digest"})
    with pytest.raises(AppError) as e_show_nk:
        br.show(BRC_RID, root=root)
    assert e_show_nk.value.code == "NF-BRC-003"
    res_show = getattr(e_show_nk.value, "result", None)
    assert isinstance(res_show, dict) and res_show["state"] == "invalid"
    assert _has_code(res_show["issues"], "sig_trust_missing") and "signature_check" in res_show
    # 正确 key → current；show valid；schema/digest
    ok = br.verify(BRC_RID, root=root, trusted_public_keys=[pub])
    _validate(VS, ok)
    assert ok["state"] == "current" and ok["verified"] is True and _sig_valid(ok)
    assert ok["items"][0]["signature_check"]["valid"] is True
    assert ok["verify_digest"] == digest({k: v for k, v in ok.items() if k != "verify_digest"})
    show_ok = br.show(BRC_RID, root=root, trusted_public_keys=[pub])
    _validate(SS, show_ok)
    assert show_ok["state"] == "current" and _sig_valid(show_ok) and _sig_valid(show_ok["verify"])
    assert show_ok["show_digest"] == digest({k: v for k, v in show_ok.items() if k != "show_digest"})
    # 环境变量
    monkeypatch.setenv("NF_INTEGRITY_TRUSTED_KEYS", str(pub))
    assert br.verify(BRC_RID, root=root)["state"] == "current"
    assert br.show(BRC_RID, root=root)["signature_check"]["valid"] is True
    monkeypatch.delenv("NF_INTEGRITY_TRUSTED_KEYS", raising=False)
    # 错 key
    wrong = br.verify(BRC_RID, root=root, trusted_public_keys=[pub2])
    assert wrong["state"] == "invalid" and _has_code(wrong["issues"], "sig_untrusted_key")
    # 签名篡改
    saved = sig.read_bytes()
    env_obj = loads_strict(saved)
    flipped = dict(env_obj)
    flipped["signature"] = ("0" if env_obj["signature"][0] != "0" else "1") + env_obj["signature"][1:]
    sig.write_bytes(canonical_bytes(flipped))
    tam = br.verify(BRC_RID, root=root, trusted_public_keys=[pub])
    assert tam["state"] == "invalid" and _has_code(tam["issues"], "sig_invalid")
    # 域错
    es.sign_file(rcpt, seed, domain="nf.other/1", out_path=sig)
    dom = br.verify(BRC_RID, root=root, trusted_public_keys=[pub])
    assert dom["state"] == "invalid" and _has_code(dom["issues"], "sig_domain_mismatch")
    # 非普通文件
    sig.unlink()
    sig.mkdir()
    nonreg = br.verify(BRC_RID, root=root, trusted_public_keys=[pub])
    assert nonreg["state"] == "invalid" and _has_code(nonreg["issues"], "sig_not_regular")
    sig.rmdir()
    # 原签名恢复后改 receipt 原始字节 → sig_payload_mismatch
    sig.write_bytes(saved)
    assert br.verify(BRC_RID, root=root, trusted_public_keys=[pub])["state"] == "current"
    raw = rcpt.read_bytes()
    rcpt.write_bytes(raw + b" ")
    pay = br.verify(BRC_RID, root=root, trusted_public_keys=[pub])
    assert pay["state"] == "invalid" and _has_code(pay["issues"], "sig_payload_mismatch")


def test_build_receipt_generate_lock_txn_rollback_crash_and_concurrency(tmp_path: Path, monkeypatch):
    root, _fixture_rcpt = _brc_root(tmp_path)
    outdir = tmp_path / "newout"
    out_path = outdir / "generated.json"
    jr = br._receipt_txn_journal_root(root, out_path)
    # 1) 普通异常故障注入：after_apply:0（目标已替换）立即回滚 → 新回执不存在/原字节保持
    def boom(stage: str) -> None:
        if stage == "after_apply:0":
            raise RuntimeError("injected build-receipt txn failure")
    monkeypatch.setattr(br, "_txn_failpoint", boom)
    with pytest.raises(RuntimeError, match="injected"):
        br.generate(BRC_RECORD, root=root, at=BRC_AT, by=BRC_BY, out=out_path)
    assert not out_path.exists()
    assert jr.parent != root and root not in jr.parents and jr.parent.name == ".nf-build-receipt-txn"
    # 2) 重试成功；回执可独立 verify（当前 receipt 路径）；已定局 journal 清理
    monkeypatch.setattr(br, "_txn_failpoint", None)
    gen = br.generate(BRC_RECORD, root=root, at=BRC_AT, by=BRC_BY, out=out_path)
    assert out_path.exists()
    written = loads_strict(out_path.read_bytes())
    assert written["id"] == gen["id"] == BRC_RID and written["receipt_digest"] == gen["receipt_digest"]
    vr = br.verify(str(out_path), root=root)
    _validate(REPO / "app/schema/build_receipt/nf-build-receipt-verify.schema.json", vr)
    assert vr["state"] == "current" and vr["verified"] is True
    assert not list((jr / "journals").glob("*.json"))
    assert not (jr / "generate.lock").exists() and not (jr / "txn.lock").exists()
    # 3) 真实 os._exit(23) 硬崩（prepared / after_apply:0）后，下一次 generate 锁内恢复并成功写入
    crash_worker = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import build_receipt as br
root, record, out_path, fail_at = sys.argv[1:5]
def hook(stage):
    if stage == fail_at:
        os._exit(23)
br._txn_failpoint = hook
br.generate(record, root=root, at=os.environ["NF_TEST_AT"], by=os.environ["NF_TEST_BY"], out=out_path)
'''
    env = _env()
    env["NF_TEST_AT"] = BRC_AT
    env["NF_TEST_BY"] = BRC_BY
    for fail_at in ("prepared", "after_apply:0"):
        crash_out = tmp_path / "crashout" / (fail_at.replace(":", "-") + ".json")
        proc = subprocess.run(
            [sys.executable, "-c", crash_worker, str(root), BRC_RECORD, str(crash_out), fail_at],
            cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        assert proc.returncode == 23, (fail_at, proc.returncode, proc.stdout, proc.stderr)
        cjr = br._receipt_txn_journal_root(root, crash_out)
        assert list((cjr / "journals").glob("*.json")), fail_at
        if fail_at == "prepared":
            assert not crash_out.exists()
        # 下一次 generate 自动恢复旧事务后完成新写入
        gen2 = br.generate(BRC_RECORD, root=root, at=BRC_AT, by=BRC_BY, out=crash_out)
        assert crash_out.exists() and gen2["id"] == BRC_RID
        v2 = br.verify(str(crash_out), root=root)
        assert v2["state"] == "current" and v2["verified"] is True
        assert not list((cjr / "journals").glob("*.json"))
    # 4) 3 个真实子进程并发 generate 同一 out：锁串行，全部成功、最终回执有效、无锁/journal 残留
    conc_out = tmp_path / "conc" / "shared-receipt.json"
    node = r'''
import os, sys
sys.path.insert(0, os.environ["NF_CLI_DIR"])
from nf_app import build_receipt as br
res = br.generate(os.environ["NF_TEST_RECORD"], root=sys.argv[1], at=os.environ["NF_TEST_AT"], by=os.environ["NF_TEST_BY"], out=sys.argv[2])
print(res["id"])
'''
    env2 = _env()
    env2.update({"NF_TEST_RECORD": BRC_RECORD, "NF_TEST_AT": BRC_AT, "NF_TEST_BY": BRC_BY})
    procs = [subprocess.Popen([sys.executable, "-c", node, str(root), str(conc_out)], cwd=str(REPO), env=env2,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8") for _ in range(3)]
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, (p.returncode, out, err)
        assert BRC_RID in out
    assert conc_out.exists()
    vc = br.verify(str(conc_out), root=root)
    assert vc["state"] == "current" and vc["verified"] is True
    cjr = br._receipt_txn_journal_root(root, conc_out)
    assert not list((cjr / "journals").glob("*.json"))
    assert not (cjr / "generate.lock").exists() and not (cjr / "generate.lock.guard").exists()
    assert not (cjr / "txn.lock").exists() and not (cjr / "txn.lock.guard").exists()
