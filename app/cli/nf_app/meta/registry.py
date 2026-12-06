"""本地离线元能力 registry：安装/列出版本/激活/回滚/删除/校验/打包。

目录布局（root 可由 --root / NF_META_ROOT 指定）：
  index.json                              active 指针
  objects/<kind>/<id>/<version>.json      nf-meta-compiled/1 + installed_at/source

对象文件是唯一真源；index 只是缓存，丢了可从对象文件重建（rebuild_index）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from ..canonical import digest
from ..errors import AppError
from ..io_utils import ensure_dir, read_json, write_json_atomic
from .core import (
    KINDS,
    canonical_kind,
    compile_meta,
    default_registry_root,
    now_utc,
    require_structural,
    spec_digest,
    validate_version,
    version_key,
)

INDEX_SCHEMA = "nf-meta-registry/1"
OBJECT_SCHEMA = "nf-meta-compiled/1"


def _key(kind: str, oid: str) -> str:
    return f"{kind}/{oid}"


def _safe_part(value: str, what: str) -> str:
    if not isinstance(value, str) or not value or "/" in value or "\\" in value or ".." in value:
        raise AppError("NF-E-002", message=f"{what} 含非法路径字符: {value!r}", fix="用 schema 允许的 id/version")
    return value


class MetaRegistry:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root).expanduser().resolve() if root else default_registry_root()

    # ------------------------------------------------------------- 基础
    @property
    def index_path(self) -> Path:
        return self.root / "index.json"

    def object_path(self, kind: str, oid: str, version: str) -> Path:
        kind = canonical_kind(kind)
        _safe_part(oid, "id")
        _safe_part(version, "version")
        return self.root / "objects" / kind / oid / f"{version}.json"

    def _empty_index(self) -> dict[str, Any]:
        return {"schema": INDEX_SCHEMA, "updated_at": now_utc(), "active": {}}

    def _load_index(self) -> dict[str, Any]:
        if not self.index_path.is_file():
            return self._empty_index()
        doc = read_json(self.index_path)
        if not isinstance(doc, dict) or doc.get("schema") != INDEX_SCHEMA or not isinstance(doc.get("active"), dict):
            raise AppError(
                "NF-E-004",
                message=f"registry index 损坏: {self.index_path}",
                fix="从 objects/ 重建：nf meta registry rebuild",
            )
        return doc

    def _save_index(self, index: dict[str, Any]) -> None:
        index["updated_at"] = now_utc()
        write_json_atomic(self.index_path, index)

    def _write_object(self, obj: dict[str, Any], *, source: str) -> None:
        path = self.object_path(str(obj["kind"]), str(obj["id"]), str(obj["version"]))
        payload = dict(obj)
        payload["installed_at"] = now_utc()
        payload["source"] = source
        write_json_atomic(path, payload)

    def _read_object(self, kind: str, oid: str, version: str) -> dict[str, Any]:
        path = self.object_path(kind, oid, version)
        if not path.is_file():
            raise AppError(
                "NF-E-004",
                message=f"元对象不存在: {kind}/{oid}@{version}",
                fix="用 nf meta list 查看已安装版本",
            )
        obj = read_json(path)
        if not isinstance(obj, dict) or obj.get("schema") != OBJECT_SCHEMA:
            raise AppError("NF-E-004", message=f"元对象文件损坏: {path}", fix="重新安装该对象")
        return obj

    # ------------------------------------------------------------- 安装
    def install(
        self,
        kind: str,
        spec: dict[str, Any],
        *,
        compiled: dict[str, Any] | None = None,
        source: str = "local",
        activate: bool = True,
    ) -> dict[str, Any]:
        kind = canonical_kind(kind)
        require_structural(kind, spec)
        oid = _safe_part(str(spec.get("id") or ""), "id")
        version = validate_version(spec.get("version"))
        if compiled is None:
            envelope = compile_meta(kind, spec, registry=self)
        else:
            envelope = {
                "schema": OBJECT_SCHEMA,
                "kind": kind,
                "id": oid,
                "version": version,
                "digest": spec_digest(spec),
                "compiled_digest": digest(compiled),
                "spec": spec,
                "compiled": compiled,
            }
        if envelope.get("id") != oid or envelope.get("version") != version:
            raise AppError("NF-E-002", message="compiled 的 id/version 与 spec 不一致", fix="重新编译")
        self._write_object(envelope, source=source)
        index = self._load_index()
        if activate:
            index["active"][_key(kind, oid)] = version
            self._save_index(index)
        return self.show(kind, oid, version)

    # ------------------------------------------------------------- 查询
    def versions(self, kind: str, oid: str) -> list[str]:
        kind = canonical_kind(kind)
        _safe_part(oid, "id")
        base = self.root / "objects" / kind / oid
        if not base.is_dir():
            return []
        rows = [p.stem for p in base.glob("*.json") if p.is_file()]
        return sorted(rows, key=version_key)

    def list(self, kind: str | None = None) -> dict[str, Any]:
        index = self._load_index()
        active = index.get("active") or {}
        rows: list[dict[str, Any]] = []
        kinds = [canonical_kind(kind)] if kind else list(KINDS)
        for k in kinds:
            base = self.root / "objects" / k
            if not base.is_dir():
                continue
            for obj_dir in sorted(base.iterdir()):
                if not obj_dir.is_dir():
                    continue
                for version in self.versions(k, obj_dir.name):
                    obj = self._read_object(k, obj_dir.name, version)
                    rows.append({
                        "kind": k,
                        "id": obj.get("id"),
                        "version": version,
                        "digest": obj.get("digest"),
                        "active": active.get(_key(k, str(obj.get("id")))) == version,
                        "title": (obj.get("spec") or {}).get("title"),
                        "installed_at": obj.get("installed_at"),
                    })
        rows.sort(key=lambda r: (r["kind"], str(r["id"]), version_key(str(r["version"]))))
        return {"schema": "nf-meta-list/1", "root": str(self.root), "count": len(rows), "objects": rows}

    def show(self, kind: str, oid: str, version: str | None = None) -> dict[str, Any]:
        kind = canonical_kind(kind)
        if version is None:
            version = self._active_version(kind, oid)
        obj = self._read_object(kind, oid, version)
        index = self._load_index()
        obj["active"] = index.get("active", {}).get(_key(kind, oid)) == version
        return obj

    def resolve(self, kind: str, oid: str) -> dict[str, Any]:
        kind = canonical_kind(kind)
        version = self._active_version(kind, oid)
        return self._read_object(kind, oid, version)

    def _active_version(self, kind: str, oid: str) -> str:
        index = self._load_index()
        version = (index.get("active") or {}).get(_key(kind, oid))
        if version:
            return str(version)
        rows = self.versions(kind, oid)
        if not rows:
            raise AppError("NF-E-004", message=f"registry 没有 {kind}/{oid}", fix="先 nf meta install")
        return rows[-1]

    # ------------------------------------------------------------- 演化
    def activate(self, kind: str, oid: str, version: str) -> dict[str, Any]:
        kind = canonical_kind(kind)
        if version not in self.versions(kind, oid):
            raise AppError("NF-E-004", message=f"版本未安装: {kind}/{oid}@{version}", fix="先安装该版本")
        index = self._load_index()
        index["active"][_key(kind, oid)] = version
        self._save_index(index)
        return self.show(kind, oid, version)

    def rollback(self, kind: str, oid: str, to: str | None = None) -> dict[str, Any]:
        kind = canonical_kind(kind)
        rows = self.versions(kind, oid)
        if not rows:
            raise AppError("NF-E-004", message=f"registry 没有 {kind}/{oid}", fix="先安装")
        current = self._active_version(kind, oid)
        if to is None:
            older = [v for v in rows if version_key(v) < version_key(current)]
            if not older:
                raise AppError("NF-E-003", message=f"{kind}/{oid}@{current} 没有更早版本可回滚", fix="显式给 --to")
            to = older[-1]
        if to == current:
            return self.show(kind, oid, current)
        return self.activate(kind, oid, to)

    def remove(self, kind: str, oid: str, version: str | None = None) -> dict[str, Any]:
        kind = canonical_kind(kind)
        rows = self.versions(kind, oid)
        if not rows:
            raise AppError("NF-E-004", message=f"registry 没有 {kind}/{oid}", fix="先安装")
        target = version or self._active_version(kind, oid)
        if target not in rows:
            raise AppError("NF-E-004", message=f"版本未安装: {target}", fix="nf meta list 查看")
        path = self.object_path(kind, oid, target)
        path.unlink()
        index = self._load_index()
        key = _key(kind, oid)
        remaining = self.versions(kind, oid)
        if index.get("active", {}).get(key) == target:
            if remaining:
                index["active"][key] = remaining[-1]
            else:
                index["active"].pop(key, None)
        self._save_index(index)
        return {"schema": "nf-meta-remove/1", "kind": kind, "id": oid, "version": target, "remaining": remaining}

    # ------------------------------------------------------------- 校验/打包
    def verify(self) -> dict[str, Any]:
        problems: list[dict[str, str]] = []
        index = self._load_index()
        for k in KINDS:
            base = self.root / "objects" / k
            if not base.is_dir():
                continue
            for obj_dir in sorted(base.iterdir()):
                if not obj_dir.is_dir():
                    continue
                for version in self.versions(k, obj_dir.name):
                    try:
                        obj = self._read_object(k, obj_dir.name, version)
                    except AppError as exc:
                        problems.append({"kind": k, "id": obj_dir.name, "version": version, "problem": exc.message or ""})
                        continue
                    spec = obj.get("spec") or {}
                    if digest(spec) != obj.get("digest"):
                        problems.append({"kind": k, "id": obj_dir.name, "version": version, "problem": "spec digest 不匹配"})
                    if digest(obj.get("compiled") or {}) != obj.get("compiled_digest"):
                        problems.append({"kind": k, "id": obj_dir.name, "version": version, "problem": "compiled digest 不匹配"})
        for key, version in (index.get("active") or {}).items():
            kind, _, oid = key.partition("/")
            if version not in self.versions(kind, oid):
                problems.append({"kind": kind, "id": oid, "version": str(version), "problem": "active 指向未安装版本"})
        return {"schema": "nf-meta-verify/1", "ok": not problems, "root": str(self.root), "problems": problems}

    def rebuild_index(self) -> dict[str, Any]:
        active: dict[str, str] = {}
        for k in KINDS:
            base = self.root / "objects" / k
            if not base.is_dir():
                continue
            for obj_dir in sorted(base.iterdir()):
                if not obj_dir.is_dir():
                    continue
                rows = self.versions(k, obj_dir.name)
                if rows:
                    active[_key(k, obj_dir.name)] = rows[-1]
        index = {"schema": INDEX_SCHEMA, "updated_at": now_utc(), "active": active}
        self._save_index(index)
        return {"schema": "nf-meta-registry/1", "rebuilt": len(active), "root": str(self.root)}

    def export_pack(self, pack_id: str, version: str = "1.0.0", *, ids: Iterable[str] | None = None) -> dict[str, Any]:
        wanted = set(ids or [])
        items: list[dict[str, Any]] = []
        for row in self.list()["objects"]:
            oid = str(row["id"])
            if wanted and oid not in wanted and f"{row['kind']}/{oid}" not in wanted:
                continue
            obj = self._read_object(str(row["kind"]), oid, str(row["version"]))
            items.append({
                "kind": obj["kind"],
                "id": obj["id"],
                "version": obj["version"],
                "digest": obj["digest"],
                "spec": obj["spec"],
                "compiled": obj["compiled"],
            })
        if not items:
            raise AppError("NF-E-003", message="registry 为空，无法打包", fix="先安装元对象")
        items.sort(key=lambda i: (i["kind"], i["id"], version_key(i["version"])))
        pack = {
            "schema": "nf-meta-pack/1",
            "id": pack_id,
            "version": validate_version(version),
            "created_at": now_utc(),
            "items": items,
        }
        from ..schemas import validate as schema_validate

        issues = schema_validate("nf-meta-pack", pack)
        if issues:
            raise AppError("NF-E-002", message=f"meta pack 不合法: {issues[0]['message']}", path=issues[0]["path"])
        return pack

    def import_pack(self, pack: dict[str, Any], *, source: str = "pack", activate: bool = True) -> dict[str, Any]:
        from ..schemas import validate as schema_validate

        issues = schema_validate("nf-meta-pack", pack)
        if issues:
            raise AppError("NF-E-002", message=f"meta pack 不合法: {issues[0]['message']}", path=issues[0]["path"])
        installed: list[dict[str, Any]] = []
        for i, item in enumerate(pack.get("items") or []):
            spec = item.get("spec")
            compiled = item.get("compiled")
            if not isinstance(spec, dict) or not isinstance(compiled, dict):
                raise AppError("NF-E-002", message=f"pack item[{i}] spec/compiled 必须是对象", path=f"$.items[{i}]")
            if spec_digest(spec) != item.get("digest"):
                raise AppError(
                    "NF-E-003",
                    message=f"pack item[{i}] digest 与 spec 不匹配（拒绝导入）",
                    path=f"$.items[{i}].digest",
                    fix="重新导出 pack；不要手改 spec",
                )
            obj = self.install(
                str(item.get("kind")),
                spec,
                compiled=compiled,
                source=source,
                activate=activate,
            )
            installed.append({"kind": obj["kind"], "id": obj["id"], "version": obj["version"], "digest": obj["digest"]})
        return {"schema": "nf-meta-import/1", "ok": True, "count": len(installed), "items": installed}
