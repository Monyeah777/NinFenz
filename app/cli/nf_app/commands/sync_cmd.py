"""nf sync：同步包文件层（status/export/import/merge/resolve）。

- 核心 op（sync-*）只做纯 JSON；本模块负责目录/zip、原子写、manifest 校验。
- v1 是显式同步包；不联网、无账号、不自动后台同步。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .. import core
from ..canonical import canonical_bytes
from ..errors import AppError
from ..io_utils import read_bytes, read_json, write_bytes_atomic, write_json_atomic
from ..schemas import validate as schema_validate
from .common import Outcome, format_human

MANIFEST_SCHEMA = "nf-sync-manifest/1"
MAX_BUNDLE_FILES = 10_000
MAX_BUNDLE_BYTES = 2 * 1024 * 1024 * 1024


def _read_json_arg(path: str, label: str) -> Any:
    p = Path(path)
    if not p.is_file():
        raise AppError("NF-E-004", message=f"{label} 文件不存在: {p}", fix="检查路径")
    return read_json(p)


def _write_out(doc: Any, out: str | None) -> None:
    if out:
        write_json_atomic(Path(out), doc)


def _bundle_id(bundle: dict) -> str:
    return str(bundle.get("bundle_id", ""))


def _object_sources(objects: Any) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not isinstance(objects, list):
        return out
    for row in objects:
        if not isinstance(row, dict):
            continue
        key = f"{row.get('kind')}:{row.get('id')}"
        out[key] = row
    return out


def _object_bytes(source: dict, digest: str) -> bytes | None:
    payload = source.get("payload")
    if payload is not None:
        data = canonical_bytes(payload)
        actual = hashlib.sha256(data).hexdigest()
        if actual != digest:
            raise AppError(
                "NF-E-002",
                message=f"对象 payload 与 digest 不一致: {source.get('kind')}:{source.get('id')}",
                fix="重算 payload digest，或从源端重新导出",
            )
        return data
    path = source.get("path")
    if isinstance(path, str) and path:
        data = read_bytes(Path(path))
        return data
    return None


def _write_bundle_dir(bundle: dict, sources: dict[str, dict], root: Path) -> None:
    objects_dir = root / "objects"
    objects_dir.mkdir(parents=True, exist_ok=True)
    files: list[dict] = []
    for row in bundle.get("objects", []):
        key = f"{row.get('kind')}:{row.get('id')}"
        source = sources.get(key)
        if source is None:
            continue
        data = _object_bytes(source, str(row.get("digest", "")))
        if data is None:
            continue
        rel = f"objects/{row['digest']}"
        target = root / rel
        write_bytes_atomic(target, data)
        files.append({"path": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    sync_bytes = canonical_bytes(bundle)
    write_bytes_atomic(root / "sync.json", sync_bytes)
    files.append({"path": "sync.json", "size": len(sync_bytes), "sha256": hashlib.sha256(sync_bytes).hexdigest()})
    manifest = {"schema": MANIFEST_SCHEMA, "files": sorted(files, key=lambda f: f["path"])}
    write_json_atomic(root / "manifest.json", manifest, canonical=True)


def _make_zip(bundle_dir: Path, target: Path) -> None:
    tmp = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(bundle_dir.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(bundle_dir).as_posix())
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()


def _safe_join(root: Path, rel: str) -> Path:
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        raise AppError("NF-E-002", message=f"bundle 路径非法: {rel}", fix="拒绝绝对路径/..")
    target = (root / rel).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise AppError("NF-E-002", message=f"bundle 路径逃逸: {rel}", fix="拒绝越界路径")
    return target


def _extract_zip(bundle: Path) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="nf-sync-"))
    try:
        with zipfile.ZipFile(bundle) as zf:
            names = zf.namelist()
            if len(names) > MAX_BUNDLE_FILES:
                raise AppError("NF-E-002", message="bundle 文件数超限", fix="拆分同步包")
            total = sum(int(i.file_size) for i in zf.infolist())
            if total > MAX_BUNDLE_BYTES:
                raise AppError("NF-E-002", message="bundle 解压后超限", fix="拆分同步包")
            for info in zf.infolist():
                if info.is_dir():
                    continue
                _safe_join(tmp, info.filename)
                zf.extract(info, tmp)
        return tmp
    except (zipfile.BadZipFile, OSError) as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise AppError("NF-E-002", message=f"bundle zip 不可读: {exc}", fix="重新导出/检查文件") from exc


def _verify_bundle_dir(root: Path) -> dict:
    sync_path = root / "sync.json"
    manifest_path = root / "manifest.json"
    if not sync_path.is_file() or not manifest_path.is_file():
        raise AppError("NF-E-002", message="bundle 缺 sync.json 或 manifest.json", fix="重新导出")
    bundle = read_json(sync_path)
    errors = schema_validate("nf-sync-bundle", bundle)
    if errors:
        raise AppError(
            "NF-E-002",
            message=f"sync.json 结构非法: {errors[0]['message']}",
            fix="按 nf-sync-bundle schema 修复",
            path=errors[0]["path"],
        )
    manifest = read_json(manifest_path)
    if manifest.get("schema") != MANIFEST_SCHEMA or not isinstance(manifest.get("files"), list):
        raise AppError("NF-E-002", message="manifest.json 非法", fix="重新导出")
    for row in manifest["files"]:
        rel = str(row.get("path", ""))
        target = _safe_join(root, rel)
        if not target.is_file():
            raise AppError("NF-E-002", message=f"bundle 缺文件: {rel}", fix="重新导出")
        data = target.read_bytes()
        if len(data) != int(row.get("size", -1)):
            raise AppError("NF-E-002", message=f"bundle 文件大小不符: {rel}", fix="重新导出")
        if hashlib.sha256(data).hexdigest() != row.get("sha256"):
            raise AppError("NF-E-002", message=f"bundle 文件摘要不符: {rel}", fix="重新导出")
    for row in bundle.get("objects", []):
        target = root / "objects" / str(row.get("digest", ""))
        if not target.is_file():
            raise AppError("NF-E-002", message=f"bundle 缺对象: {row.get('id')}", fix="重新导出")
        if hashlib.sha256(target.read_bytes()).hexdigest() != row.get("digest"):
            raise AppError("NF-E-002", message=f"bundle 对象摘要不符: {row.get('id')}", fix="重新导出")
    return bundle


def cmd_sync_status(args) -> Outcome:
    state = _read_json_arg(args.state, "state")
    objects = _read_json_arg(args.objects, "objects")
    req = {"state": state, "objects": objects if isinstance(objects, list) else objects.get("objects", [])}
    result = core.call_ok("sync-status", req)
    _write_out(result, args.out)
    return Outcome(result=result, human=format_human("同步状态", [("新增", result["counts"]["added"]), ("变更", result["counts"]["changed"]), ("删除", result["counts"]["removed"])]))


def cmd_sync_export(args) -> Outcome:
    req = _read_json_arg(args.input, "input")
    result = core.call_ok("sync-export", req)
    out = Path(args.out)
    if out.exists():
        raise AppError("NF-E-003", message=f"输出已存在: {out}", fix="换一个新路径（不覆盖已有同步包）")
    if args.zip:
        tmp = Path(tempfile.mkdtemp(prefix="nf-sync-export-"))
        try:
            _write_bundle_dir(result, _object_sources(req.get("objects")), tmp)
            _make_zip(tmp, out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="nf-sync-export-"))
        try:
            _write_bundle_dir(result, _object_sources(req.get("objects")), tmp)
            os.replace(tmp, out)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    human = format_human("同步包已导出", [("bundle", result["bundle_id"]), ("对象", len(result["objects"])), ("输出", str(out))])
    return Outcome(result={"bundle": result, "out": str(out)}, human=human)


def cmd_sync_import(args) -> Outcome:
    src = Path(args.bundle)
    if not src.exists():
        raise AppError("NF-E-004", message=f"bundle 不存在: {src}", fix="检查路径")
    tmp: Path | None = None
    root = src
    if src.is_file():
        tmp = _extract_zip(src)
        root = tmp
    try:
        bundle = _verify_bundle_dir(root)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    _write_out(bundle, args.out)
    return Outcome(result=bundle, human=format_human("同步包校验通过", [("bundle", bundle["bundle_id"]), ("对象", len(bundle["objects"])), ("墓碑", len(bundle.get("tombstones", [])))]))


def cmd_sync_merge(args) -> Outcome:
    req = {
        "project_id": args.project_id,
        "base": _read_json_arg(args.base, "base"),
        "local": _read_json_arg(args.local, "local"),
        "remote": _read_json_arg(args.remote, "remote"),
    }
    result = core.call_ok("sync-merge", req)
    _write_out(result, args.out)
    human = format_human("同步合并", [("对象", result["counts"]["objects"]), ("冲突", result["counts"]["conflicts"]), ("ok", str(result["ok"]).lower())])
    return Outcome(result=result, human=human)


def cmd_sync_resolve(args) -> Outcome:
    resolutions = []
    for choice in args.choose:
        key, sep, resolution = choice.partition("=")
        kind, sep2, object_id = key.partition(":")
        if not sep or not sep2 or resolution not in {"local", "remote", "merge"}:
            raise AppError("NF-E-003", message=f"--choose 格式错误: {choice}", fix="用 draft:d_demo=remote（local/remote/merge）")
        resolutions.append({"object_kind": kind, "object_id": object_id, "resolution": {"local": "keep_local", "remote": "keep_remote", "merge": "merge"}[resolution]})
    req = {
        "project_id": args.project_id,
        "base": _read_json_arg(args.base, "base"),
        "local": _read_json_arg(args.local, "local"),
        "remote": _read_json_arg(args.remote, "remote"),
        "resolutions": resolutions,
    }
    result = core.call_ok("sync-apply", req)
    _write_out(result, args.out)
    human = format_human("同步冲突处理", [("对象", result["counts"]["objects"]), ("未解决", result["counts"]["unresolved"]), ("ok", str(result["ok"]).lower())])
    return Outcome(result=result, human=human)
