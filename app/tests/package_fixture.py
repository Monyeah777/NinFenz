"""V6-20 离线包源测试夹具：nf-package-manifest/1 签名包、分目录/zip 源、nf-trust-root/1。

只用于测试/夹具生成；签名用 cryptography Ed25519（与核心 evidence::verify_payload 同一算法/载荷约定：
signature = {alg,value,public_key,key_fingerprint}，载荷 = canonical(manifest 去掉 signature)）。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_APP = Path(__file__).resolve().parents[1]
_CLI = _APP / "cli"
if str(_CLI) not in sys.path:
    sys.path.insert(0, str(_CLI))
from nf_app.canonical import canonical_bytes, digest  # noqa: E402

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat  # noqa: E402

ZERO64 = "0" * 64


def keypair(seed: bytes) -> tuple[Ed25519PrivateKey, str, str]:
    if len(seed) != 32:
        seed = hashlib.sha256(seed).digest()
    key = Ed25519PrivateKey.from_private_bytes(seed)
    pub = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return key, pub.hex(), hashlib.sha256(pub).hexdigest()


def _seed_bytes(seed: Any) -> bytes:
    if isinstance(seed, bytes):
        return seed if len(seed) == 32 else hashlib.sha256(seed).digest()
    if isinstance(seed, str):
        return hashlib.sha256(seed.encode("utf-8")).digest()
    return hashlib.sha256(b"default-v620-seed").digest()


def sign_manifest(manifest: Dict[str, Any], seed: Any = "v620-test-seed") -> Dict[str, Any]:
    key, pub, fp = keypair(_seed_bytes(seed))
    body = {k: v for k, v in manifest.items() if k != "signature"}
    sig = key.sign(canonical_bytes(body))
    out = dict(manifest)
    out["signature"] = {
        "alg": "ed25519",
        "value": sig.hex(),
        "public_key": pub,
        "key_fingerprint": fp,
    }
    return out


def trust_root(seed: Any = "v620-test-seed", root_id: str = "root-1", status: str = "active",
               revoked: bool = False, not_before: str = "2026-01-01T00:00:00Z",
               not_after: str = "2030-01-01T00:00:00Z") -> Dict[str, Any]:
    _, pub, fp = keypair(_seed_bytes(seed))
    doc = {
        "schema": "nf-trust-root/1",
        "roots": [{
            "id": root_id, "alg": "ed25519", "public_key": pub, "fingerprint": fp,
            "not_before": not_before, "not_after": not_after, "status": status,
        }],
        "revoked": [fp] if revoked else [],
    }
    return doc


def write_trust(path: Path, doc: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(doc))
    return path


def file_rows(files: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for p in sorted(files):
        data = files[p]
        if isinstance(data, str):
            data = data.encode("utf-8")
        rows.append({"path": p, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    return rows


def manifest_digest(manifest: Dict[str, Any]) -> str:
    return digest({k: v for k, v in manifest.items() if k != "signature"})


def build_manifest(pid: str, version: str, files: Dict[str, Any], *, kind: str = "template",
                   release_version: int = 1, created_at: str = "2026-12-17T00:00:00Z",
                   title: Optional[str] = None, license: str = "MIT",
                   requires: Optional[List[Dict[str, str]]] = None,
                   seed: Any = "v620-test-seed", sign: bool = True) -> Dict[str, Any]:
    rows = file_rows(files)
    mf: Dict[str, Any] = {
        "schema": "nf-package-manifest/1",
        "id": pid,
        "kind": kind,
        "version": version,
        "release_version": release_version,
        "title": title or (pid + " title"),
        "license": license,
        "created_at": created_at,
        "files": rows,
        "tree_digest": digest(rows),
        "requires": requires or [],
    }
    if sign:
        mf = sign_manifest(mf, seed)
    return mf


def write_package_dir(dest: Path, manifest: Dict[str, Any], files: Dict[str, Any]) -> Path:
    """把包文件 + nf-package.json 写进 dest（不清空 dest 其它内容）。"""
    dest.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        if isinstance(data, str):
            data = data.encode("utf-8")
        p = dest / Path(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (dest / "nf-package.json").write_bytes(canonical_bytes(manifest))
    return dest


def make_source(root: Path, packages: Dict[str, Dict[str, Any]]) -> Path:
    """packages: {dir_name: {"manifest":..., "files": {...}}}；dir_name '' 表示根包。"""
    root.mkdir(parents=True, exist_ok=True)
    for dirname, spec in packages.items():
        dest = root if not dirname else root / dirname
        write_package_dir(dest, spec["manifest"], spec["files"])
    return root


def zip_source(source_dir: Path, zip_path: Path) -> Path:
    """把 folder 源打成确定性 zip（entry = 相对 POSIX 路径）。"""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    entries = sorted(p for p in source_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in entries:
            rel = p.relative_to(source_dir).as_posix()
            zi = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, p.read_bytes())
    return zip_path


def tree(root: Path) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    if root.exists():
        for p in sorted(root.rglob("*")):
            if p.is_file():
                out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def simple_domain_pack_files(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    files: Dict[str, Any] = {
        "README.md": "# Demo domain pack\n",
        "protocol.yaml": "protocol:\n  schema_version: \"2\"\n  package:\n    conformance: \"L1\"\n    id: demo-pack\n    name: Demo Pack\n    version: 1.0.0\n    pipeline: P901\n",
    }
    if extra:
        files.update(extra)
    return files
