"""V7-44 verify-only manifest-generate / manifest-import：从当前根生成 nf-verify-only-manifest/1，或导入已签名的同格式清单。"""
from __future__ import annotations

import copy
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import verify_only as vo
from .canonical import JsonParseError, CanonicalError, canonical_bytes, loads_strict


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _root_path(root: Any) -> Path:
    if root is None:
        return vo.default_root()
    return Path(root).expanduser().resolve()


def target_path(root: Any, out: Any, manifest_id: str) -> Path:
    if out:
        p = Path(out).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        return p.resolve()
    return _root_path(root) / vo.STORE_DIR / "manifests" / (manifest_id + ".json")


def _rel_inside(rootp: Path, p: Path) -> str | None:
    try:
        return p.resolve().relative_to(rootp.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def generate(root: Any = None, *, scope: Any = None, exclude: Any = None, out: Any = None,
             confirm: bool = False) -> dict:
    if not confirm:
        vo._err("NF-VFY-001", "manifest-generate 会写清单文件，须显式 --confirm（缺省零写）")
    rootp = _root_path(root)
    if not rootp.is_dir():
        vo._err("NF-VFY-002", f"验证根不存在或不是目录：{rootp}（不会创建）")
    sc = "." if scope is None else scope
    if not isinstance(sc, str) or not sc:
        vo._err("NF-VFY-001", "scope 必须是非空根相对 POSIX 路径或 .")
    if sc != ".":
        prob = vo._path_problem(sc)
        if prob is not None:
            vo._err("NF-VFY-001", f"scope 路径不安全（{prob}）：{sc!r}")
    base, sprob = vo._scope_dir(rootp, sc)
    if sprob is not None or base is None:
        vo._err("NF-VFY-001", f"scope 不可用（{sprob or 'missing'}）：{sc!r}")
    raw_excl = exclude or []
    if isinstance(raw_excl, str):
        raw_excl = [raw_excl]
    excludes: list[str] = []
    for ex in raw_excl:
        if not isinstance(ex, str) or vo._path_problem(ex) is not None:
            vo._err("NF-VFY-001", f"--exclude 路径不安全：{ex!r}")
        excludes.append(ex)
    # 自动排除 verify-only store（默认清单落点）与落在 scope 内的 --out 目标，避免清单把自己/旧清单算作 unexpected
    for auto in ("verify-only",):
        if vo._within_scope(auto + "/manifests/x.json", sc):
            excludes.append(auto)
    if out:
        orel = _rel_inside(rootp, Path(out).expanduser() if Path(out).is_absolute() else (Path.cwd() / Path(out)))
        if orel is not None and vo._within_scope(orel, sc):
            excludes.append(orel)
    excludes = sorted(set(excludes))
    files: list[dict] = []
    for dirpath, dirnames, filenames in os.walk(base, topdown=True, followlinks=False):
        cur = Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            full = cur / d
            rel = full.relative_to(rootp).as_posix()
            if vo._is_excluded(rel, excludes):
                continue
            if full.is_symlink():
                vo._err("NF-VFY-001", f"scope 内有符号链接目录，拒绝生成清单：{rel}")
            kept.append(d)
        dirnames[:] = kept
        for fn in sorted(filenames):
            full = cur / fn
            rel = full.relative_to(rootp).as_posix()
            if vo._is_excluded(rel, excludes):
                continue
            prob = vo._path_problem(rel)
            if prob is not None:
                vo._err("NF-VFY-001", f"文件路径不符合清单安全规则（{prob}）：{rel!r}")
            if full.is_symlink():
                vo._err("NF-VFY-001", f"scope 内有符号链接文件，拒绝生成清单：{rel}")
            if not full.is_file():
                continue
            actual, hprob = vo._hash_regular(full)
            if actual is None:
                vo._err("NF-VFY-002", f"文件不可读：{rel}（{hprob}）")
            files.append({"path": rel, "sha256": actual["sha256"], "bytes": actual["bytes"]})
            if len(files) > vo.MAX_FILES:
                vo._err("NF-VFY-001", f"scope 内文件数超过清单上限 {vo.MAX_FILES}")
    files.sort(key=lambda e: e["path"])
    manifest: dict[str, Any] = {
        "schema": vo.MANIFEST_SCHEMA,
        "tool": {"name": "nf-verify-only", "version": "1"},
        "files": files,
        "scope": sc,
    }
    if excludes:
        manifest["exclude"] = excludes
    manifest = vo.seal_manifest(manifest)
    errs = vo._schema_errors(manifest)
    if errs:
        vo._err("NF-VFY-001", f"生成的清单不符合 {vo.MANIFEST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    data = canonical_bytes(manifest) + b"\n"
    dest = target_path(rootp, out, manifest["id"])
    if dest.exists() and dest.is_dir():
        vo._err("NF-VFY-001", f"输出路径是目录：{dest}")
    if dest.is_symlink():
        vo._err("NF-VFY-003", f"输出路径是符号链接：{dest}")
    old: bytes | None = None
    if dest.is_file():
        try:
            old = dest.read_bytes()
        except OSError:
            old = None
    if old != data:
        _atomic_write(dest, data)
    return manifest


def _read_manifest_file(file: Any) -> bytes:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        p = Path(str(file)).expanduser()
        if not p.is_file():
            vo._err("NF-VFY-002", f"清单文件不存在或不是普通文件：{p}")
        try:
            raw = p.read_bytes()
        except OSError as exc:
            vo._err("NF-VFY-002", f"清单不可读：{p}（{exc}）")
    if len(raw) > vo.MAX_MANIFEST_BYTES:
        vo._err("NF-VFY-001", f"清单过大（{len(raw)} bytes > {vo.MAX_MANIFEST_BYTES}）")
    return raw


def import_manifest(root: Any = None, file: Any = None, *, confirm: bool = False) -> dict:
    if not confirm:
        vo._err("NF-VFY-001", "manifest-import 会写 verify-only/manifests/<id>.json，须显式 --confirm（缺省零写）")
    if file is None:
        vo._err("NF-VFY-001", "manifest-import 需要清单文件路径（或 - 读 stdin）")
    rootp = _root_path(root)
    raw = _read_manifest_file(file)
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        vo._err("NF-VFY-003", f"清单 JSON 不合法（禁 BOM/重复键/浮点）：{exc}")
    errs = vo._schema_errors(obj)
    if errs:
        vo._err("NF-VFY-003", f"清单不符合 {vo.MANIFEST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    if not isinstance(obj, dict):
        vo._err("NF-VFY-003", "清单顶层必须是对象")
    doc = copy.deepcopy(obj)
    computed = vo.manifest_digest(doc)
    if doc["manifest_digest"] != computed:
        vo._err("NF-VFY-003", f"manifest_digest 与内容复算不符（复算 {computed}）")
    want_id = vo.manifest_id(doc)
    if doc["id"] != want_id:
        vo._err("NF-VFY-003", f"清单 id 与复算不符（应为 {want_id}）")
    sc = doc.get("scope", ".")
    if sc != ".":
        prob = vo._path_problem(sc)
        if prob is not None:
            vo._err("NF-VFY-003", f"清单 scope 不安全（{prob}）：{sc!r}")
    excl = doc.get("exclude", [])
    for ex in excl:
        if vo._path_problem(ex) is not None:
            vo._err("NF-VFY-003", f"清单 exclude 路径不安全：{ex!r}")
    seen: set[str] = set()
    for i, ent in enumerate(doc["files"]):
        rel = ent["path"]
        prob = vo._path_problem(rel)
        if prob is not None:
            vo._err("NF-VFY-003", f"清单声明路径不安全（{prob}）：{rel!r}", path=f"/files/{i}/path")
        k = vo._key(rel)
        if k in seen:
            vo._err("NF-VFY-003", f"清单存在重复声明路径：{rel}", path=f"/files/{i}/path")
        seen.add(k)
        if not vo._within_scope(rel, sc):
            vo._err("NF-VFY-003", f"清单声明路径不在 scope 内：{rel}", path=f"/files/{i}/path")
    dest = rootp / vo.MANIFESTS_REL / (doc["id"] + ".json")
    if dest.is_symlink():
        vo._err("NF-VFY-003", f"目标清单路径是符号链接：{dest}")
    old = dest.read_bytes() if dest.is_file() else None
    data = canonical_bytes(doc) + b"\n"
    if old != data:
        _atomic_write(dest, data)
    return doc
