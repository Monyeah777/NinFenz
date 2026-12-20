"""Ed25519 签名/验签/密钥管理（nf-signature/1）真实测试。

覆盖：RFC 8032 黄金向量、可选 cryptography 交叉验证、keygen 私钥不泄露与 ACL、
域分离、canonical payload、任意文件旁路 .sig、内容/签名/公钥/信封篡改全拒。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import ed25519_sign as es  # noqa: E402

RFC8032_V1_SEED = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
RFC8032_V1_PUB = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
RFC8032_V1_SIG = (
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555"
    "fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
)


def _keypair(tmp_path: Path, name: str = "signer"):
    seed_path = tmp_path / f"{name}.seed"
    pub_path = tmp_path / f"{name}.pub"
    info = es.generate_keypair(seed_path, pub_path)
    return seed_path, pub_path, info


def test_rfc8032_vector1_and_real_signature_bytes(tmp_path: Path):
    seed = bytes.fromhex(RFC8032_V1_SEED)
    assert es.public_key_from_seed(seed).hex() == RFC8032_V1_PUB
    impl = es._load_impl()
    assert impl.public_key(seed).hex() == RFC8032_V1_PUB
    assert impl.sign(seed, b"").hex() == RFC8032_V1_SIG  # RFC 8032 TEST 1（空消息原始签名）
    env = es.sign_bytes(seed, "rfc.test/1", b"")
    # 域分离：对 domain 前缀后的消息签名，不再等于未分离的 RFC 空消息签名
    assert env["signature"] != RFC8032_V1_SIG
    assert impl.verify(bytes.fromhex(RFC8032_V1_PUB), es.signing_message("rfc.test/1", b""), bytes.fromhex(env["signature"]))
    assert env["key_id"] == es.key_fingerprint(bytes.fromhex(RFC8032_V1_PUB))
    assert env["payload_sha256"] == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert es.verify_bytes(env, b"", RFC8032_V1_PUB, expected_domain="rfc.test/1") is True
    # 文件种子路径与 bytes/hex 种子必须得到同一签名（确定性 Ed25519）
    seed_path = tmp_path / "rfc.seed"
    seed_path.write_bytes(seed)
    assert es.sign_bytes(seed_path, "rfc.test/1", b"")["signature"] == env["signature"]
    assert es.sign_bytes(RFC8032_V1_SEED, "rfc.test/1", b"")["signature"] == env["signature"]
    assert seed_path.read_bytes() == seed  # 含 0x0a 的种子必须按原始 32 字节保存（Windows 无 CRLF 翻译）


def test_cross_verify_with_cryptography_when_available(tmp_path: Path):
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption, PublicFormat
    except Exception:  # pragma: no cover - 环境无 cryptography 时跳过，不冒充已验
        pytest.skip("cryptography 不在场，跳过交叉验证（RFC 8032 向量已独立验证）")
    seed_path, pub_path, _info = _keypair(tmp_path)
    seed = seed_path.read_bytes()
    pub = es.load_public_key(pub_path)
    data = b"cross-check \x00\xff payload"
    env = es.sign_bytes(seed_path, "cross.test/1", data)
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    assert priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) == pub
    # 确定性：cryptography 对域分离消息的签名必须与模块签名逐字节一致
    assert priv.sign(es.signing_message("cross.test/1", data)).hex() == env["signature"]
    Ed25519PublicKey.from_public_bytes(pub).verify(bytes.fromhex(env["signature"]), es.signing_message("cross.test/1", data))
    # 反向：cryptography 签的签名，模块也必须验过
    foreign_sig = priv.sign(es.signing_message("cross.test/1", data))
    env2 = dict(env)
    env2["signature"] = foreign_sig.hex()
    assert es.verify_bytes(env2, data, pub, expected_domain="cross.test/1") is True
    # 与 RFC 8032 向量一致（seed -> pub / 原始空消息 sig）
    rfc_priv = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(RFC8032_V1_SEED))
    assert rfc_priv.sign(b"").hex() == RFC8032_V1_SIG


def test_keygen_private_key_never_leaks_and_permissions(tmp_path: Path):
    seed_path, pub_path, info = _keypair(tmp_path)
    seed = seed_path.read_bytes()
    assert len(seed) == 32
    assert set(info.keys()) == {
        "format", "alg", "key_id", "public_key", "private_key_path", "public_key_path",
        "private_key_acl_restricted",
    }
    assert info["format"] == "nf-keypair-info/1" and info["alg"] == "Ed25519"
    assert seed.hex() not in json.dumps(info, ensure_ascii=False)
    assert seed not in json.dumps(info).encode()
    assert info["public_key"] == es.public_key_from_seed(seed).hex()
    assert info["key_id"] == es.key_fingerprint(bytes.fromhex(info["public_key"]))
    # 公钥文件是 canonical JSON 且自洽
    pub_obj = json.loads(pub_path.read_bytes().decode("utf-8"))
    assert set(pub_obj.keys()) == {"format", "alg", "key_id", "public_key"}
    assert es.load_public_key(pub_path) == bytes.fromhex(info["public_key"])
    assert es.load_public_key(pub_obj) == bytes.fromhex(info["public_key"])
    # 私钥不出现于签名信封
    env = es.sign_bytes(seed_path, "leak.test/1", b"payload")
    assert seed.hex() not in json.dumps(env)
    assert seed.hex() not in es.envelope_bytes(env).decode("utf-8")
    if os.name == "nt":
        assert info["private_key_acl_restricted"] is True
    else:
        assert info["private_key_acl_restricted"] is True
        assert (seed_path.stat().st_mode & 0o077) == 0
    # 不覆盖已有密钥（默认拒绝），显式 overwrite 才换新密钥
    old_seed = seed_path.read_bytes()
    with pytest.raises(FileExistsError):
        es.generate_keypair(seed_path, pub_path)
    assert seed_path.read_bytes() == old_seed
    info2 = es.generate_keypair(seed_path, pub_path, overwrite=True)
    assert info2["key_id"] != info["key_id"]
    assert seed_path.read_bytes() != old_seed
    # 同一路径私钥/公钥拒绝
    with pytest.raises(es.SignatureError):
        es.generate_keypair(tmp_path / "same.key", tmp_path / "same.key")
    # 私钥错误长度/内容错误不泄露原文
    bad = tmp_path / "bad.seed"
    bad.write_bytes(b"too-short-secret")
    with pytest.raises(es.SignatureError) as exc_info:
        es.load_seed(bad)
    assert "too-short-secret" not in str(exc_info.value)


def test_domain_separation_canonical_payload_and_determinism(tmp_path: Path):
    seed_path, pub_path, _ = _keypair(tmp_path, "k1")
    seed_path2, pub_path2, _ = _keypair(tmp_path, "k2")
    data = b"same bytes"
    env_a = es.sign_bytes(seed_path, "nf.domain-a/1", data)
    env_a2 = es.sign_bytes(seed_path, "nf.domain-a/1", data)
    env_b = es.sign_bytes(seed_path, "nf.domain-b/1", data)
    assert env_a == env_a2  # Ed25519 确定性 + 信封无时间戳
    assert env_a["signature"] != env_b["signature"]
    assert es.verify_bytes(env_a, data, pub_path) is True
    assert es.verify_bytes(env_b, data, pub_path) is True
    assert es.verify_bytes(env_a, data, pub_path, expected_domain="nf.domain-a/1") is True
    assert es.verify_bytes(env_a, data, pub_path, expected_domain="nf.domain-b/1") is False
    with pytest.raises(es.SignatureError, match="域"):
        es.verify_bytes_strict(env_a, data, pub_path, expected_domain="nf.domain-b/1")
    # 把信封 domain 改成另一域也不能通过（签名覆盖 domain 前缀 + payload 摘要也变？payload 相同）
    forged_domain = dict(env_a)
    forged_domain["domain"] = "nf.domain-b/1"
    assert es.verify_bytes(forged_domain, data, pub_path) is False
    # 用 domain-b 的签名塞进 domain-a 信封 → 失败
    swapped = dict(env_a)
    swapped["signature"] = env_b["signature"]
    assert es.verify_bytes(swapped, data, pub_path, expected_domain="nf.domain-a/1") is False
    # 同一域下把 byte payload 的签名拿来验 canonical JSON（或反之）必须失败
    env_canon = es.sign_canonical(seed_path, "nf.canon/1", {"b": 1, "a": 2})
    assert es.verify_canonical(env_canon, {"a": 2, "b": 1}, pub_path, expected_domain="nf.canon/1") is True
    assert es.verify_canonical(env_canon, {"a": 3, "b": 1}, pub_path) is False
    assert es.verify_bytes(env_canon, b'{"a":2,"b":1}', pub_path, expected_domain="nf.canon/1") is True
    # 非 canonical payload（浮点）拒绝签名
    with pytest.raises(es.SignatureError):
        es.sign_canonical(seed_path, "nf.canon/1", {"x": 1.5})
    # 非法 domain 拒绝（空串/空白/换行/过长）
    for bad_domain in ["", " has space", "a\nb", "-lead", "x" * 200, 123, None]:
        with pytest.raises(es.SignatureError):
            es.sign_bytes(seed_path, bad_domain, b"x")
    # 另一把钥匙验不过
    assert es.verify_bytes(env_a, data, pub_path2) is False


def test_tamper_matrix_rejects_everything(tmp_path: Path):
    seed_path, pub_path, _ = _keypair(tmp_path, "victim")
    data = b"protected content"
    env = es.sign_bytes(seed_path, "nf.tamper/1", data)
    assert es.verify_bytes(env, data, pub_path) is True
    # 内容改动（同长度/追加/清空）
    for tampered in [b"protected contenT", b"protected content!", b"", b"x" * 18]:
        assert es.verify_bytes(env, tampered, pub_path) is False
    # 签名翻转每位/截断/非法 hex/大写不合法编码
    sig = env["signature"]
    for pos in (0, 10, 63, 64, 127):
        mutated = ("1" if sig[pos] == "0" else "0")
        bad_env = dict(env)
        bad_env["signature"] = sig[:pos] + mutated + sig[pos + 1:]
        assert es.verify_bytes(bad_env, data, pub_path) is False
    for bad_sig in [sig[:-2], sig + "00", sig.upper(), "zz" * 64, "", None, 42]:
        bad_env = dict(env)
        bad_env["signature"] = bad_sig
        assert es.verify_bytes(bad_env, data, pub_path) is False
    # 篡改 payload_sha256 / key_id / domain / format / alg / 增删字段
    mutations = {
        "payload_sha256": "0" * 64,
        "key_id": "0" * 64,
        "domain": "nf.other/1",
        "format": "nf-signature/2",
        "alg": "HMAC-SHA256",
    }
    for key, value in mutations.items():
        bad_env = dict(env)
        bad_env[key] = value
        assert es.verify_bytes(bad_env, data, pub_path) is False
    extra = dict(env)
    extra["extra"] = 1
    assert es.verify_bytes(extra, data, pub_path) is False
    missing = dict(env)
    missing.pop("alg")
    assert es.verify_bytes(missing, data, pub_path) is False
    for bad_envelope in [None, [], "sig", 1, {}]:
        assert es.verify_bytes(bad_envelope, data, pub_path) is False
    # 公钥改动/换钥/坏编码
    pub = es.load_public_key(pub_path)
    for bad_pub in [bytes([pub[0] ^ 1]) + pub[1:], b"short", b"", "zz" * 32, None]:
        assert es.verify_bytes(env, data, bad_pub) is False
    # strict 给出具体拒绝原因
    with pytest.raises(es.SignatureError):
        es.verify_bytes_strict(env, b"changed", pub_path)


def test_sign_file_sidecar_roundtrip_and_tamper(tmp_path: Path):
    seed_path, pub_path, _ = _keypair(tmp_path, "file-signer")
    artifact = tmp_path / "manifest.json"
    artifact.write_bytes(b'{"files":[],"manifest_digest":"abc"}')
    env = es.sign_file(artifact, seed_path)
    sig_path = artifact.with_name(artifact.name + ".sig")
    assert sig_path.exists()
    assert env["domain"] == "nf.file/1"
    assert sig_path.read_bytes() == es.envelope_bytes(env)
    assert es.verify_file(artifact, sig_path, pub_path) is True
    assert es.verify_file(artifact, sig_path, pub_path, expected_domain="nf.file/1") is True
    assert es.verify_file(artifact, sig_path, pub_path, expected_domain="nf.artifact/1") is False
    # 原文件被改 → 旁路 .sig 验不过
    artifact.write_bytes(artifact.read_bytes() + b" ")
    assert es.verify_file(artifact, sig_path, pub_path) is False
    with pytest.raises(es.SignatureError):
        es.verify_file_strict(artifact, sig_path, pub_path)
    # 恢复原文件后改签名文件 → 验不过
    artifact.write_bytes(b'{"files":[],"manifest_digest":"abc"}')
    assert es.verify_file(artifact, sig_path, pub_path) is True
    sig_obj = es.load_envelope(sig_path)
    sig_obj["signature"] = ("1" if sig_obj["signature"][0] == "0" else "0") + sig_obj["signature"][1:]
    es.save_envelope(sig_path, sig_obj)
    assert es.verify_file(artifact, sig_path, pub_path) is False
    # 用另一域名重签并输出到显式 out 路径
    out = tmp_path / "custom.sig"
    env2 = es.sign_file(artifact, seed_path, domain="nf.artifact/1", out_path=out)
    assert out.exists() and es.verify_file(artifact, out, pub_path, expected_domain="nf.artifact/1") is True
    assert env2["key_id"] == env["key_id"]
