"""真实 Ed25519 签名 / 验签 / 密钥管理（nf-signature/1）。

实现复用 desktop/src/core/ed25519.py 的纯标准库 RFC 8032 实现（public_key/sign/verify），
密钥由 os.urandom(32) 生成（绝不用 random 模块），不依赖第三方密码库。

格式：
- 私钥种子文件：恰好 32 字节原始种子，POSIX chmod 0600 / Windows 用 icacls 尽量只保留当前用户；
- 公钥文件：canonical JSON {"format":"nf-public-key/1","alg":"Ed25519","key_id":..,"public_key":<hex>}；
- detached 签名信封：canonical JSON（无尾换行），字段固定为
  format/alg/domain/key_id/payload_sha256/signature；签名对象是
  b"nf-sig-v1\0" + domain + b"\0" + payload_bytes，domain 做域分离。

注意：签名只证明「持有私钥者对这段 bytes 的认可」；公钥的可信来源（信任根）由调用方负责。
本模块任何返回值/异常都不包含私钥种子。
"""
from __future__ import annotations

import getpass
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes, loads_strict, sha256_hex

SIGNATURE_FORMAT = "nf-signature/1"
PUBLIC_KEY_FORMAT = "nf-public-key/1"
ALGORITHM = "Ed25519"
DOMAIN_PREFIX = b"nf-sig-v1\x00"
PRIVATE_KEY_BYTES = 32
PUBLIC_KEY_BYTES = 32
SIGNATURE_BYTES = 64
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_HEX_RE = re.compile(r"^[0-9a-f]+$")
_SIG_KEYS = frozenset({"format", "alg", "domain", "key_id", "payload_sha256", "signature"})
_PUB_KEYS = frozenset({"format", "alg", "key_id", "public_key"})
_ed25519_impl = None


class SignatureError(ValueError):
    """签名信封/公钥/私钥格式或验签失败。"""


def _load_impl():
    """加载 desktop/src/core/ed25519.py（可用 NF_ED25519_PATH 覆盖）。"""
    global _ed25519_impl
    if _ed25519_impl is not None:
        return _ed25519_impl
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    override = os.environ.get("NF_ED25519_PATH")
    if override:
        candidates.append(Path(override))
    candidates.append(here.parents[3] / "desktop" / "src" / "core" / "ed25519.py")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        spec = importlib.util.spec_from_file_location("_nf_bundled_ed25519", str(candidate))
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not all(callable(getattr(module, name, None)) for name in ("sign", "verify", "public_key")):
            raise SignatureError(f"Ed25519 实现缺少 API: {candidate}")
        _ed25519_impl = module
        return module
    raise SignatureError("找不到 Ed25519 实现（desktop/src/core/ed25519.py）；可用 NF_ED25519_PATH 指定")


def validate_domain(domain: Any) -> str:
    if not isinstance(domain, str) or not _DOMAIN_RE.fullmatch(domain):
        raise SignatureError("签名域非法：需匹配 [A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
    return domain


def key_fingerprint(public_key: bytes) -> str:
    """公钥指纹 = sha256(32 字节公钥) 的 64 位小写十六进制，同时用作 key_id。"""
    pub = _as_public_bytes(public_key)
    return hashlib.sha256(pub).hexdigest()


def _as_public_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        pub = bytes(value)
    elif isinstance(value, str):
        if len(value) == PUBLIC_KEY_BYTES * 2 and _HEX_RE.fullmatch(value):
            pub = bytes.fromhex(value)
        else:
            raise SignatureError("公钥需为 32 字节 bytes 或 64 位十六进制")
    else:
        raise SignatureError("公钥类型不支持")
    if len(pub) != PUBLIC_KEY_BYTES:
        raise SignatureError("Ed25519 公钥必须是 32 字节")
    return pub


def public_key_from_seed(seed: bytes) -> bytes:
    seed = _as_seed_bytes(seed)
    pub = _load_impl().public_key(seed)
    if len(pub) != PUBLIC_KEY_BYTES:  # pragma: no cover - 实现防御
        raise SignatureError("Ed25519 实现返回异常长度公钥")
    return pub


def _as_seed_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        seed = bytes(value)
    elif isinstance(value, str):
        if len(value) == PRIVATE_KEY_BYTES * 2 and _HEX_RE.fullmatch(value):
            seed = bytes.fromhex(value)
        else:
            raise SignatureError("私钥种子需为 32 字节原始数据或 64 位十六进制")
    else:
        raise SignatureError("私钥种子类型不支持")
    if len(seed) != PRIVATE_KEY_BYTES:
        raise SignatureError("Ed25519 种子必须是 32 字节")
    return seed


def generate_seed() -> bytes:
    """密码学安全随机种子（os.urandom）。"""
    seed = os.urandom(PRIVATE_KEY_BYTES)
    if len(seed) != PRIVATE_KEY_BYTES:  # pragma: no cover
        raise SignatureError("系统随机源返回长度异常")
    return seed


def signing_message(domain: str, data: bytes) -> bytes:
    """通用域分离待签字节：nf-sig-v1 \0 domain \0 data。"""
    validate_domain(domain)
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SignatureError("待签 payload 必须是 bytes")
    return DOMAIN_PREFIX + domain.encode("ascii") + b"\x00" + bytes(data)


def sign_bytes(private_key: Any, domain: str, data: bytes) -> dict:
    """对任意 bytes 签名，返回 nf-signature/1 信封（不含私钥）。

    private_key 可为种子文件路径 / 32 字节种子 / 64 位十六进制种子。
    """
    seed = load_seed(private_key)
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SignatureError("待签 payload 必须是 bytes")
    raw = bytes(data)
    validate_domain(domain)
    impl = _load_impl()
    pub = impl.public_key(seed)
    signature = impl.sign(seed, signing_message(domain, raw))
    if not impl.verify(pub, signing_message(domain, raw), signature):  # pragma: no cover
        raise SignatureError("自检验签失败：Ed25519 实现异常")
    return {
        "format": SIGNATURE_FORMAT,
        "alg": ALGORITHM,
        "domain": domain,
        "key_id": hashlib.sha256(pub).hexdigest(),
        "payload_sha256": sha256_hex(raw),
        "signature": bytes(signature).hex(),
    }


def sign_canonical(private_key: Any, domain: str, payload: Any) -> dict:
    """对任意 JSON 值（canonical bytes）签名。"""
    try:
        data = canonical_bytes(payload)
    except CanonicalError as exc:
        raise SignatureError(f"payload 不可 canonical: {exc}") from exc
    return sign_bytes(private_key, domain, data)


def verify_bytes(envelope: Any, data: bytes, public_key: Any, *, expected_domain: str | None = None) -> bool:
    """严格验签；任何格式/类型/长度/内容异常一律 False（绝不 fail-open）。"""
    try:
        return _verify_bytes_strict(envelope, data, public_key, expected_domain=expected_domain)
    except Exception:
        return False


def _verify_bytes_strict(envelope: Any, data: bytes, public_key: Any, *, expected_domain: str | None = None) -> bool:
    if not isinstance(envelope, dict) or set(envelope.keys()) != _SIG_KEYS:
        raise SignatureError("签名信封字段不合法或不是对象")
    if envelope.get("format") != SIGNATURE_FORMAT or envelope.get("alg") != ALGORITHM:
        raise SignatureError("签名信封 format/alg 不支持")
    domain = envelope.get("domain")
    validate_domain(domain)
    if expected_domain is not None and domain != validate_domain(expected_domain):
        raise SignatureError("签名域不匹配（域分离拒绝）")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SignatureError("待验 payload 必须是 bytes")
    raw = bytes(data)
    if not isinstance(envelope.get("payload_sha256"), str) or envelope["payload_sha256"] != sha256_hex(raw):
        raise SignatureError("payload 摘要不匹配（内容被改）")
    pub = _load_public_key(public_key)
    if envelope.get("key_id") != hashlib.sha256(pub).hexdigest():
        raise SignatureError("key_id 与公钥不匹配（公钥/信封不配套）")
    sig_hex = envelope.get("signature")
    if not isinstance(sig_hex, str) or len(sig_hex) != SIGNATURE_BYTES * 2 or not _HEX_RE.fullmatch(sig_hex):
        raise SignatureError("签名编码非法")
    sig = bytes.fromhex(sig_hex)
    if not _load_impl().verify(pub, signing_message(domain, raw), sig):
        raise SignatureError("Ed25519 验签失败（签名/内容/公钥被改或域不符）")
    return True


def verify_bytes_strict(envelope: Any, data: bytes, public_key: Any, *, expected_domain: str | None = None) -> bool:
    """同 verify_bytes，但失败时抛 SignatureError 并带原因。"""
    return _verify_bytes_strict(envelope, data, public_key, expected_domain=expected_domain)


def verify_canonical(envelope: Any, payload: Any, public_key: Any, *, expected_domain: str | None = None) -> bool:
    try:
        data = canonical_bytes(payload)
    except CanonicalError:
        return False
    return verify_bytes(envelope, data, public_key, expected_domain=expected_domain)


def verify_canonical_strict(envelope: Any, payload: Any, public_key: Any, *, expected_domain: str | None = None) -> bool:
    try:
        data = canonical_bytes(payload)
    except CanonicalError as exc:
        raise SignatureError(f"payload 不可 canonical: {exc}") from exc
    return verify_bytes_strict(envelope, data, public_key, expected_domain=expected_domain)


def _parse_public_key_bytes(raw: bytes) -> bytes:
    try:
        text = raw.decode("utf-8")
        obj = loads_strict(text)
    except Exception as exc:
        raise SignatureError("公钥文件不是合法 canonical JSON") from exc
    return _parse_public_key_obj(obj)


def _parse_public_key_obj(obj: Any) -> bytes:
    if not isinstance(obj, dict) or set(obj.keys()) != _PUB_KEYS:
        raise SignatureError("公钥对象字段不合法")
    if obj.get("format") != PUBLIC_KEY_FORMAT or obj.get("alg") != ALGORITHM:
        raise SignatureError("公钥 format/alg 不支持")
    hex_value = obj.get("public_key")
    if not isinstance(hex_value, str) or len(hex_value) != PUBLIC_KEY_BYTES * 2 or not _HEX_RE.fullmatch(hex_value):
        raise SignatureError("公钥编码非法")
    pub = bytes.fromhex(hex_value)
    if obj.get("key_id") != hashlib.sha256(pub).hexdigest():
        raise SignatureError("公钥 key_id 不自洽")
    return pub


def load_public_key(source: Any) -> bytes:
    """加载公钥：公钥文件路径 / 公钥 JSON 对象 / 32 字节 / 64 位 hex。"""
    if isinstance(source, dict):
        return _parse_public_key_obj(source)
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        if len(raw) == PUBLIC_KEY_BYTES:
            return raw
        return _parse_public_key_bytes(raw)
    if isinstance(source, Path):
        return _parse_public_key_bytes(source.read_bytes())
    if isinstance(source, str):
        p = Path(source)
        if p.is_file():
            return _parse_public_key_bytes(p.read_bytes())
        if len(source) == PUBLIC_KEY_BYTES * 2 and _HEX_RE.fullmatch(source):
            return bytes.fromhex(source)
        raise SignatureError("公钥来源无效：既不是存在的文件也不是 64 位十六进制")
    raise SignatureError("公钥来源类型不支持")


_load_public_key = load_public_key


def load_seed(source: Any) -> bytes:
    """加载私钥种子（路径 / 32 字节 / 64 位 hex）；错误消息绝不回显种子内容。"""
    if isinstance(source, (bytes, bytearray)):
        return _as_seed_bytes(source)
    if isinstance(source, Path):
        raw = source.read_bytes()
        return _as_seed_bytes(raw)
    if isinstance(source, str):
        p = Path(source)
        if p.is_file():
            return _as_seed_bytes(p.read_bytes())
        if len(source) == PRIVATE_KEY_BYTES * 2 and _HEX_RE.fullmatch(source):
            return bytes.fromhex(source)
        raise SignatureError("私钥种子来源无效：既不是存在的文件也不是 64 位十六进制")
    raise SignatureError("私钥种子来源类型不支持")


def public_key_file_bytes(pub: bytes) -> bytes:
    pub = _as_public_bytes(pub)
    return canonical_bytes({
        "format": PUBLIC_KEY_FORMAT,
        "alg": ALGORITHM,
        "key_id": hashlib.sha256(pub).hexdigest(),
        "public_key": pub.hex(),
    })


def _write_new_file(path: Path, data: bytes, mode: int, *, overwrite: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(str(path), flags, mode)
        try:
            _write_all(fd, data)
            os.fsync(fd)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.close(fd)
        return
    fd, tmp_name = tempfile.mkstemp(prefix=".nf-key-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        _write_all(fd, data)
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp, path)
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:  # pragma: no cover
            raise OSError("写入未推进")
        view = view[written:]


def restrict_private_permissions(path: Path) -> bool:
    """尽量把私钥限制为仅当前用户可读写；返回是否成功施加限制。"""
    path = Path(path)
    if os.name == "nt":
        user = os.environ.get("USERNAME") or getpass.getuser()
        try:
            proc = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            os.chmod(path, 0o600)
            return False
        except OSError:
            return False
    try:
        os.chmod(path, 0o600)
        return (os.stat(path).st_mode & 0o077) == 0
    except OSError:
        return False


def generate_keypair(private_path: Any, public_path: Any, *, overwrite: bool = False) -> dict:
    """生成 Ed25519 密钥对；私钥种子只写入文件、从不返回/打印。

    已存在任一目标且 overwrite=False 时先拒绝（不覆盖既有密钥）。
    """
    priv = Path(private_path)
    pub_path = Path(public_path)
    if priv.resolve() == pub_path.resolve():
        raise SignatureError("私钥与公钥不能写同一路径")
    if not overwrite:
        if priv.exists():
            raise FileExistsError(f"私钥文件已存在（拒绝覆盖）: {priv}")
        if pub_path.exists():
            raise FileExistsError(f"公钥文件已存在（拒绝覆盖）: {pub_path}")
    seed = generate_seed()
    pub = public_key_from_seed(seed)
    pub_bytes = public_key_file_bytes(pub)
    _write_new_file(priv, seed, 0o600, overwrite=overwrite)
    try:
        _write_new_file(pub_path, pub_bytes, 0o644, overwrite=overwrite)
    except BaseException:
        if not overwrite:
            try:
                priv.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    acl_restricted = restrict_private_permissions(priv)
    return {
        "format": "nf-keypair-info/1",
        "alg": ALGORITHM,
        "key_id": hashlib.sha256(pub).hexdigest(),
        "public_key": pub.hex(),
        "private_key_path": str(priv),
        "public_key_path": str(pub_path),
        "private_key_acl_restricted": bool(acl_restricted),
    }


def envelope_bytes(envelope: dict) -> bytes:
    return canonical_bytes(envelope)


def save_envelope(path: Any, envelope: dict) -> Path:
    target = Path(path)
    _write_new_file(target, canonical_bytes(envelope), 0o644, overwrite=True)
    return target


def load_envelope(path: Any) -> dict:
    try:
        obj = loads_strict(Path(path).read_bytes())
    except Exception as exc:
        raise SignatureError(f"签名信封读取/解析失败: {path}") from exc
    if not isinstance(obj, dict):
        raise SignatureError("签名信封不是 JSON 对象")
    return obj


def sign_file(input_path: Any, private_key: Any, *, domain: str = "nf.file/1", out_path: Any = None) -> dict:
    """为任意文件生成旁路 detached 签名（默认 <input>.sig），返回信封。"""
    source = Path(input_path)
    data = source.read_bytes()
    envelope = sign_bytes(private_key, domain, data)
    target = Path(out_path) if out_path is not None else source.with_name(source.name + ".sig")
    save_envelope(target, envelope)
    return envelope


def verify_file(input_path: Any, signature_path: Any, public_key: Any, *, expected_domain: str | None = None) -> bool:
    try:
        data = Path(input_path).read_bytes()
        envelope = load_envelope(signature_path)
        return _verify_bytes_strict(envelope, data, public_key, expected_domain=expected_domain)
    except Exception:
        return False


def verify_file_strict(input_path: Any, signature_path: Any, public_key: Any, *, expected_domain: str | None = None) -> bool:
    data = Path(input_path).read_bytes()
    envelope = load_envelope(signature_path)
    return _verify_bytes_strict(envelope, data, public_key, expected_domain=expected_domain)
