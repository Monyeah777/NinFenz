"""V7-85 域包脚手架 CLI（nf-domain-scaffold/1，纯 Python）。

版本化脚手架模板（nf-scaffold-template/1）→ new 生成域包（nf-domain-package/1）：
manifest + schema + sample + contract tests + README；生成即可 validate current、test pass；
upgrade --dry-run/--confirm 按模板版本升级 managed 文件并保留 authored 自定义文件；
dev-link 在 <root>/dev-links.json 本地登记（不改 PATH/PYTHONPATH/site-packages/全局环境）。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import fixtures_dir

NL = b"\n"
BOM = b"\xef\xbb\xbf"
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
NAME_RE = re.compile(r"^[a-z][a-z0-9][a-z0-9-]{1,38}$")
TEMPLATE_NAME_RE = re.compile(r"^[a-z][a-z0-9][a-z0-9-]{1,47}$")
ID_RE = re.compile(r"^dpkg_[a-z0-9][a-z0-9_]{1,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REL_PATH_RE = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
ROLES = ("readme", "schema", "example", "contract_test", "doc")
MAX_FILE_BYTES = 1024 * 1024
PACKAGE_VERSION = "0.1.0"
DEFAULT_TEMPLATE = "nf-domain-basic"
MANIFEST_KEYS = {
    "schema", "id", "name", "title", "version", "description", "template_ref",
    "schema_file", "examples", "contract_tests", "managed_paths", "files_manifest", "package_digest",
}
TEMPLATE_KEYS = {
    "schema", "name", "version", "description", "parameters", "files", "managed_paths",
    "change_summary", "template_digest",
}
REGISTRY_KEYS = {"schema", "links", "registry_digest"}
LINK_KEYS = {"name", "path", "package_id", "package_version", "package_digest"}
SCHEMA_KEYWORDS = {
    "$schema", "$id", "title", "description", "type", "properties", "required",
    "additionalProperties", "enum", "minLength", "maxLength", "minimum", "maximum",
    "items", "maxItems", "minItems",
}
JSON_TYPES = {"string", "integer", "number", "boolean", "object", "array", "null"}


def _err(code: str, message: str | None = None, fix: str | None = None, result: Any = None, path: str | None = None):
    raise AppError(code, message=message, fix=fix, result=result, path=path)


def _canonical_lf(value: Any) -> bytes:
    return canonical_bytes(value) + NL


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".nf-tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _is_semver(value: Any) -> bool:
    return isinstance(value, str) and bool(SEMVER_RE.match(value))


def _semver_key(value: str) -> tuple:
    m = SEMVER_RE.match(value)
    if not m:
        return (0, 0, 0, 0, value)
    major, minor, patch, pre, _build = m.groups()
    return (int(major), int(minor), int(patch), 0 if pre else 1, pre or "")


def _title_from_name(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split("-") if part)


def _id_from_name(name: str) -> str:
    return "dpkg_" + name.replace("-", "_")


def _is_rel_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 200:
        return False
    if value != value.strip() or "\\" in value or value.startswith("/") or ":" in value:
        return False
    if not REL_PATH_RE.match(value):
        return False
    return all(seg not in ("", ".", "..") for seg in value.split("/"))


def _read_exact_json(path: Path, label: str, err_code: str) -> dict:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err(err_code, f"{label} 不可读: {path}: {exc}")
    if raw.startswith(BOM):
        _err(err_code, f"{label} 带 UTF-8 BOM: {path}")
    if b"\r" in raw:
        _err(err_code, f"{label} 含 CRLF/CR（必须 LF）: {path}")
    if not raw.endswith(NL):
        _err(err_code, f"{label} 缺尾 LF: {path}")
    try:
        obj = loads_strict(raw.decode("utf-8"))
    except Exception as exc:
        _err(err_code, f"{label} JSON 非法: {path}: {exc}")
    if not isinstance(obj, dict):
        _err(err_code, f"{label} 必须是 JSON 对象: {path}")
    if canonical_bytes(obj) + NL != raw:
        _err(err_code, f"{label} 不是 canonical JSON+LF: {path}")
    return obj


# ---------------------------------------------------------------- schema subset
def _schema_node_errors(node: Any, path: str = "$") -> list:
    errs: list = []
    if not isinstance(node, dict):
        return [f"{path}: schema 节点必须是对象"]
    extra = set(node) - SCHEMA_KEYWORDS
    if extra:
        errs.append(f"{path}: 未知 schema 关键字 {sorted(extra)}")
    t = node.get("type")
    if t is not None and t not in JSON_TYPES:
        errs.append(f"{path}: 未知 type {t!r}")
    if "properties" in node:
        props = node["properties"]
        if not isinstance(props, dict):
            errs.append(f"{path}: properties 必须是对象")
        else:
            for key, sub in props.items():
                if not isinstance(key, str) or not key:
                    errs.append(f"{path}: properties 键必须是非空字符串")
                    continue
                errs.extend(_schema_node_errors(sub, f"{path}/properties/{key}"))
    if "required" in node:
        req = node["required"]
        if not isinstance(req, list) or not all(isinstance(x, str) and x for x in req):
            errs.append(f"{path}: required 必须是非空字符串数组")
        elif len(set(req)) != len(req):
            errs.append(f"{path}: required 重复")
        elif isinstance(node.get("properties"), dict):
            missing = [x for x in req if x not in node["properties"]]
            if missing:
                errs.append(f"{path}: required 未在 properties 声明 {missing}")
    if "additionalProperties" in node and not isinstance(node["additionalProperties"], bool):
        errs.append(f"{path}: additionalProperties 必须是布尔")
    if "enum" in node:
        enum = node["enum"]
        if not isinstance(enum, list) or not enum:
            errs.append(f"{path}: enum 必须是非空数组")
        else:
            for item in enum:
                if not (item is None or isinstance(item, (str, int, bool))):
                    errs.append(f"{path}: enum 仅支持 string/integer/boolean/null 标量")
    for key in ("minLength", "maxLength", "minItems", "maxItems"):
        if key in node and (not isinstance(node[key], int) or isinstance(node[key], bool) or node[key] < 0):
            errs.append(f"{path}: {key} 必须是非负整数")
    for key in ("minimum", "maximum"):
        if key in node and (not isinstance(node[key], int) or isinstance(node[key], bool)):
            errs.append(f"{path}: {key} 必须是整数")
    if isinstance(node.get("minLength"), int) and isinstance(node.get("maxLength"), int):
        if node["minLength"] > node["maxLength"]:
            errs.append(f"{path}: minLength > maxLength")
    if isinstance(node.get("minItems"), int) and isinstance(node.get("maxItems"), int):
        if node["minItems"] > node["maxItems"]:
            errs.append(f"{path}: minItems > maxItems")
    if "items" in node:
        errs.extend(_schema_node_errors(node["items"], f"{path}/items"))
    return errs


def _schema_errors(schema: Any) -> list:
    errs: list = []
    if not isinstance(schema, dict):
        return ["schema 必须是非空对象"]
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        errs.append("schema.$schema 必须是 Draft 2020-12 标识")
    if not isinstance(schema.get("$id"), str) or not schema.get("$id"):
        errs.append("schema.$id 必须是非空字符串")
    if schema.get("type") != "object":
        errs.append("schema.type 必须是 object")
    if not isinstance(schema.get("properties"), dict) or not schema.get("properties"):
        errs.append("schema.properties 必须是非空对象")
    if "required" in schema and not isinstance(schema["required"], list):
        errs.append("schema.required 必须是数组")
    errs.extend(_schema_node_errors(schema))
    return errs


def _value_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_ok(expected: str, value: Any) -> bool:
    if expected == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool))
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return False


def _scalar_same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return type(a) is type(b) and a == b


def _data_errors(schema: dict, data: Any, path: str = "/") -> list:
    errs: list = []
    expected = schema.get("type")
    if isinstance(expected, str) and not _type_ok(expected, data):
        errs.append({"path": path, "message": f"期望 {expected}，实际 {_value_type(data)}"})
        return errs
    if "enum" in schema and not any(_scalar_same(data, e) for e in schema["enum"]):
        errs.append({"path": path, "message": f"值不在 enum 中: {data!r}"})
    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            errs.append({"path": path, "message": f"字符串长度 {len(data)} < minLength {schema['minLength']}"})
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errs.append({"path": path, "message": f"字符串长度 {len(data)} > maxLength {schema['maxLength']}"})
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errs.append({"path": path, "message": f"值 {data} < minimum {schema['minimum']}"})
        if "maximum" in schema and data > schema["maximum"]:
            errs.append({"path": path, "message": f"值 {data} > maximum {schema['maximum']}"})
    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            errs.append({"path": path, "message": f"数组长度 {len(data)} < minItems {schema['minItems']}"})
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errs.append({"path": path, "message": f"数组长度 {len(data)} > maxItems {schema['maxItems']}"})
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(data):
                errs.extend(_data_errors(schema["items"], item, f"{path}{i}/"))
    if isinstance(data, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for key in schema.get("required", []):
            if key not in data:
                errs.append({"path": path, "message": f"缺少必填字段 {key}"})
        for key, value in data.items():
            if key in props and isinstance(props[key], dict):
                errs.extend(_data_errors(props[key], value, f"{path}{key}/"))
            elif schema.get("additionalProperties") is False:
                errs.append({"path": f"{path}{key}/", "message": f"未声明字段 {key}"})
    return errs


# ---------------------------------------------------------------- templates
def templates_root(templates_dir: str | Path | None = None) -> Path:
    if templates_dir:
        return Path(templates_dir)
    return fixtures_dir() / "domain_scaffold" / "templates"


def _version_dirs(name_dir: Path) -> list:
    if not name_dir.is_dir():
        return []
    dirs = [p for p in name_dir.iterdir() if p.is_dir() and _is_semver(p.name) and (p / "template.json").is_file()]
    return sorted(dirs, key=lambda p: _semver_key(p.name), reverse=True)


def _parse_template_spec(spec: Any) -> tuple:
    if not isinstance(spec, str) or not spec.strip() or spec != spec.strip():
        _err("NF-DSC-001", f"模板引用非法: {spec!r}（应为 NAME 或 NAME@X.Y.Z）")
    parts = spec.split("@")
    if len(parts) > 2:
        _err("NF-DSC-001", f"模板引用非法: {spec!r}（@ 只能出现一次）")
    name = parts[0]
    if not TEMPLATE_NAME_RE.match(name):
        _err("NF-DSC-001", f"模板名非法: {name!r}（^[a-z][a-z0-9][a-z0-9-]{{1,47}}$）")
    version = parts[1] if len(parts) == 2 else None
    if version is not None and not _is_semver(version):
        _err("NF-DSC-001", f"模板版本不是 SemVer: {version!r}（应为 X.Y.Z）")
    return name, version


def _tpl_bad(message: str):
    _err("NF-DSC-007", f"脚手架模板源无效/被篡改: {message}",
         fix="不要手改内置脚手架模板；用原始仓库夹具恢复 template.json 与 files/ 后重试")


def _actual_template(record: dict, tpl_dir: Path) -> tuple:
    actual_files: list = []
    for entry in record["files"]:
        rel = entry["path"]
        fp = tpl_dir / "files" / rel
        if not fp.is_file():
            _tpl_bad(f"模板文件缺失: {rel}")
        raw = fp.read_bytes()
        if b"\r" in raw:
            _tpl_bad(f"模板文件含 CR（必须 LF）: {rel}")
        actual_files.append({"path": rel, "role": entry["role"], "sha256": sha256_hex(raw), "bytes": len(raw)})
    payload: dict = {
        "schema": record["schema"],
        "name": record["name"],
        "version": record["version"],
        "description": record["description"],
        "parameters": record["parameters"],
        "files": actual_files,
        "managed_paths": record["managed_paths"],
        "change_summary": record.get("change_summary", ""),
    }
    return digest(payload), actual_files


def _load_template(name: str, version: str, templates_dir: Any = None, *, check_digest: bool = True) -> dict:
    root = templates_root(templates_dir)
    tpl_dir = root / name / version
    tp = tpl_dir / "template.json"
    if not tpl_dir.is_dir() or not tp.is_file():
        _err("NF-DSC-002", f"模板未找到: {name}@{version}（在 {root} 下）",
             fix="用 nf domain-scaffold templates 查看可用模板与版本；或检查 --templates 目录")
    rec = _read_exact_json(tp, "模板清单 template.json", "NF-DSC-007")
    if set(rec) != TEMPLATE_KEYS:
        _tpl_bad(f"template.json 字段非 closed 集合: {sorted(set(rec) ^ TEMPLATE_KEYS)}")
    if rec.get("schema") != "nf-scaffold-template/1":
        _tpl_bad("schema 必须为 nf-scaffold-template/1")
    if rec.get("name") != name or rec.get("version") != version or not _is_semver(version):
        _tpl_bad("模板 name/version 与目录不一致或非 SemVer")
    if not isinstance(rec.get("description"), str) or not rec["description"]:
        _tpl_bad("description 必须是非空字符串")
    if not isinstance(rec.get("change_summary"), str):
        _tpl_bad("change_summary 必须是字符串")
    files = rec.get("files")
    if not isinstance(files, list) or not (1 <= len(files) <= 64):
        _tpl_bad("files 必须是 1..64 项数组")
    seen: set = set()
    roles: dict = {}
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {"path", "role", "sha256", "bytes"}:
            _tpl_bad("files 项必须是 closed {path,role,sha256,bytes}")
        if not _is_rel_path(entry["path"]) or entry["path"] in seen:
            _tpl_bad(f"模板文件路径非法或重复: {entry.get('path')!r}")
        if entry["role"] not in ROLES:
            _tpl_bad(f"未知文件角色: {entry.get('role')!r}")
        if not isinstance(entry["sha256"], str) or not HEX64_RE.match(entry["sha256"]):
            _tpl_bad(f"模板文件 sha256 非法: {entry.get('path')}")
        if not isinstance(entry["bytes"], int) or isinstance(entry["bytes"], bool) or not (1 <= entry["bytes"] <= MAX_FILE_BYTES):
            _tpl_bad(f"模板文件 bytes 非法: {entry.get('path')}")
        seen.add(entry["path"])
        roles[entry["role"]] = roles.get(entry["role"], 0) + 1
    if rec.get("managed_paths") != sorted(seen):
        _tpl_bad("managed_paths 必须等于排序后的 files 路径集合")
    if roles.get("schema") != 1 or roles.get("readme", 0) < 1 or roles.get("example", 0) < 1 or roles.get("contract_test", 0) < 1:
        _tpl_bad("模板必须恰有 1 个 schema，且至少 1 个 readme/example/contract_test")
    params = rec.get("parameters")
    if not isinstance(params, dict) or set(params) != {"name", "title", "id", "package_version"}:
        _tpl_bad("parameters 必须恰含 name/title/id/package_version")
    try:
        if params["name"].get("required") is not True or not isinstance(params["name"].get("pattern"), str):
            _tpl_bad("parameters.name 必须登记 required+pattern")
        if params["title"].get("derive") != "title_from_name" or params["id"].get("derive") != "dpkg_id_from_name":
            _tpl_bad("parameters.title/id derive 非受支持派生规则")
        if params["package_version"].get("default") != PACKAGE_VERSION:
            _tpl_bad(f"parameters.package_version.default 必须为 {PACKAGE_VERSION}")
    except AttributeError:
        _tpl_bad("parameters 项必须是对象")
    recorded = rec.get("template_digest")
    if not isinstance(recorded, str) or not HEX64_RE.match(recorded):
        _tpl_bad("template_digest 必须是 hex64")
    actual_digest, actual_files = _actual_template(rec, tpl_dir)
    if check_digest and recorded != actual_digest:
        _tpl_bad(f"template_digest 不符（记录 {recorded[:12]}… 实际 {actual_digest[:12]}…）：模板源文件被改动")
    return {
        "name": name,
        "version": version,
        "dir": str(tpl_dir),
        "record": rec,
        "recorded_digest": recorded,
        "actual_digest": actual_digest,
        "files": actual_files,
    }


def _render_template(tpl: dict, pkg_name: str, pkg_version: str) -> list:
    values = {
        "name": pkg_name,
        "title": _title_from_name(pkg_name),
        "id": _id_from_name(pkg_name),
        "version": pkg_version,
        "template_name": tpl["name"],
        "template_version": tpl["version"],
    }
    if not NAME_RE.match(pkg_name):
        _err("NF-DSC-001", f"域包名非法: {pkg_name!r}（^[a-z][a-z0-9][a-z0-9-]{{1,38}}$）")
    if not _is_semver(pkg_version):
        _err("NF-DSC-001", f"域包版本非法: {pkg_version!r}")
    tdir = Path(tpl["dir"])
    out: list = []
    token = re.compile(r"\{\{([a-z_]+)\}\}")

    def _sub(match):
        key = match.group(1)
        if key not in values:
            _tpl_bad(f"模板含未知占位符 {{{{{key}}}}}: {match.group(0)}")
        return values[key]

    for entry in tpl["record"]["files"]:
        raw = (tdir / "files" / entry["path"]).read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            _tpl_bad(f"模板文件不是 UTF-8: {entry['path']}")
        rendered = token.sub(_sub, text)
        if re.search(r"\{\{[a-z_]+\}\}", rendered):
            _tpl_bad(f"模板占位符未替换: {entry['path']}")
        if "\r" in rendered:
            _tpl_bad(f"渲染结果含 CR: {entry['path']}")
        data = rendered.encode("utf-8")
        out.append({"path": entry["path"], "role": entry["role"], "data": data, "sha256": sha256_hex(data), "bytes": len(data)})
    out.sort(key=lambda f: f["path"])
    return out


def _make_manifest(name: str, tpl: dict, rendered: list, pkg_version: str) -> dict:
    files_manifest = [{"path": f["path"], "role": f["role"], "sha256": f["sha256"], "bytes": f["bytes"]} for f in rendered]
    schema_files = [f["path"] for f in rendered if f["role"] == "schema"]
    examples = [f["path"] for f in rendered if f["role"] == "example"]
    contracts = [f["path"] for f in rendered if f["role"] == "contract_test"]
    title = _title_from_name(name)
    manifest: dict = {
        "schema": "nf-domain-package/1",
        "id": _id_from_name(name),
        "name": name,
        "title": title,
        "version": pkg_version,
        "description": f"{title} 域包（由 {tpl['name']}@{tpl['version']} 生成）",
        "template_ref": {"name": tpl["name"], "version": tpl["version"], "digest": tpl["actual_digest"]},
        "schema_file": schema_files[0],
        "examples": examples,
        "contract_tests": contracts,
        "managed_paths": sorted(f["path"] for f in rendered),
        "files_manifest": files_manifest,
    }
    manifest["package_digest"] = digest(manifest)
    return manifest


def list_templates(templates_dir: Any = None) -> dict:
    root = templates_root(templates_dir)
    if not root.is_dir():
        _err("NF-DSC-002", f"模板目录未找到: {root}", fix="用 --templates 指向含 <name>/<version>/template.json 的目录")
    groups: list = []
    names = sorted(p.name for p in root.iterdir() if p.is_dir() and TEMPLATE_NAME_RE.match(p.name))
    for name in names:
        dirs = _version_dirs(root / name)
        if not dirs:
            continue
        versions: list = []
        latest_version = dirs[0].name
        for vd in dirs:
            tpl = _load_template(name, vd.name, templates_dir, check_digest=True)
            rec = tpl["record"]
            versions.append({
                "version": vd.name,
                "digest": tpl["actual_digest"],
                "description": rec["description"],
                "change_summary": rec.get("change_summary", ""),
                "file_count": len(tpl["files"]),
                "managed_paths": rec["managed_paths"],
                "latest": vd.name == latest_version,
            })
        groups.append({
            "name": name,
            "description": versions[0]["description"],
            "latest_version": latest_version,
            "version_count": len(versions),
            "versions": versions,
        })
    report: dict = {
        "schema": "nf-domain-scaffold-templates/1",
        "templates_dir": str(root),
        "templates": groups,
        "count": len(groups),
        "version_count": sum(g["version_count"] for g in groups),
        "names": [g["name"] for g in groups],
        "list_digest": digest([{"name": g["name"], "versions": [{"version": v["version"], "digest": v["digest"]} for v in g["versions"]]} for g in groups]),
    }
    report["result_digest"] = digest(report)
    return report


def show_template(spec: str, templates_dir: Any = None) -> dict:
    name, version = _parse_template_spec(spec)
    root = templates_root(templates_dir)
    if version is None:
        dirs = _version_dirs(root / name)
        if not dirs:
            _err("NF-DSC-002", f"模板未找到: {name}（在 {root} 下）")
        version = dirs[0].name
    tpl = _load_template(name, version, templates_dir, check_digest=True)
    rec = tpl["record"]
    available = [vd.name for vd in _version_dirs(root / name)]
    template = {
        "name": name,
        "version": version,
        "description": rec["description"],
        "change_summary": rec.get("change_summary", ""),
        "parameters": rec["parameters"],
        "managed_paths": rec["managed_paths"],
        "files": [{"path": f["path"], "role": f["role"], "sha256": f["sha256"], "bytes": f["bytes"]} for f in tpl["files"]],
        "template_digest": tpl["actual_digest"],
    }
    report: dict = {
        "schema": "nf-domain-scaffold-show-template/1",
        "state": "current",
        "template": template,
        "available_versions": available,
        "latest_version": available[0] if available else version,
    }
    report["result_digest"] = digest(report)
    return report


def diff_templates(name: str, version_a: str, version_b: str, templates_dir: Any = None) -> dict:
    for v in (version_a, version_b):
        if not _is_semver(v):
            _err("NF-DSC-001", f"版本不是 SemVer: {v!r}")
    a = _load_template(name, version_a, templates_dir, check_digest=True)
    b = _load_template(name, version_b, templates_dir, check_digest=True)
    amap = {f["path"]: f for f in a["files"]}
    bmap = {f["path"]: f for f in b["files"]}
    changed, added, removed, unchanged = [], [], [], []
    for path in sorted(set(amap) & set(bmap)):
        if amap[path]["sha256"] != bmap[path]["sha256"]:
            changed.append({"path": path, "role": bmap[path]["role"], "old_sha256": amap[path]["sha256"], "new_sha256": bmap[path]["sha256"], "old_bytes": amap[path]["bytes"], "new_bytes": bmap[path]["bytes"]})
        else:
            unchanged.append(path)
    for path in sorted(set(bmap) - set(amap)):
        added.append({"path": path, "role": bmap[path]["role"], "new_sha256": bmap[path]["sha256"], "new_bytes": bmap[path]["bytes"]})
    for path in sorted(set(amap) - set(bmap)):
        removed.append({"path": path, "role": amap[path]["role"], "old_sha256": amap[path]["sha256"], "old_bytes": amap[path]["bytes"]})
    changed.sort(key=lambda x: x["path"])
    report: dict = {
        "schema": "nf-domain-scaffold-diff/1",
        "template": name,
        "from": {"version": version_a, "digest": a["actual_digest"]},
        "to": {"version": version_b, "digest": b["actual_digest"]},
        "changes": {"changed": changed, "added": added, "removed": removed, "unchanged": unchanged},
        "counts": {"changed": len(changed), "added": len(added), "removed": len(removed), "unchanged": len(unchanged)},
        "identical": a["actual_digest"] == b["actual_digest"],
        "diff_digest": digest({"template": name, "from": a["actual_digest"], "to": b["actual_digest"], "changed": changed, "added": added, "removed": removed}),
    }
    report["result_digest"] = digest(report)
    return report


# ---------------------------------------------------------------- new
def new_package(name: str, template: str | None, out: str | Path, templates_dir: Any = None) -> dict:
    if not isinstance(name, str) or not NAME_RE.match(name):
        _err("NF-DSC-001", f"域包名非法: {name!r}（^[a-z][a-z0-9][a-z0-9-]{{1,38}}$，小写字母开头，可含数字与 -）",
             fix="换一个合法的小写短横线名字，如 release-ops；坏输入零写")
    spec = template if template is not None else DEFAULT_TEMPLATE
    tname, tversion = _parse_template_spec(spec)
    root = templates_root(templates_dir)
    if tversion is None:
        dirs = _version_dirs(root / tname)
        if not dirs:
            _err("NF-DSC-002", f"模板未找到: {tname}（在 {root} 下）")
        tversion = dirs[0].name
    tpl = _load_template(tname, tversion, templates_dir, check_digest=True)
    rendered = _render_template(tpl, name, PACKAGE_VERSION)
    manifest = _make_manifest(name, tpl, rendered, PACKAGE_VERSION)
    if not isinstance(out, (str, Path)) or not str(out):
        _err("NF-DSC-001", "缺少 --out 输出目录")
    outp = Path(out)
    if outp.exists():
        _err("NF-DSC-005", f"输出目录已存在，拒绝覆盖（零写）: {outp}",
             fix="换一个新的 --out 路径，或先人工移走已有目录")
    if outp.parent.exists() and not outp.parent.is_dir():
        _err("NF-DSC-001", f"--out 的父路径不是目录: {outp.parent}")
    try:
        outp.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        _err("NF-DSC-005", f"输出目录已存在，拒绝覆盖（零写）: {outp}")
    except OSError as exc:
        _err("NF-DSC-001", f"无法创建输出目录 {outp}: {exc}")
    try:
        for f in rendered:
            _write_atomic(outp / f["path"], f["data"])
        _write_atomic(outp / "manifest.json", _canonical_lf(manifest))
    except BaseException:
        shutil.rmtree(outp, ignore_errors=True)
        raise
    files = [{"path": f["path"], "role": f["role"], "sha256": f["sha256"], "bytes": f["bytes"]} for f in rendered]
    report: dict = {
        "schema": "nf-domain-scaffold-new/1",
        "action": "new",
        "name": name,
        "id": manifest["id"],
        "title": manifest["title"],
        "version": PACKAGE_VERSION,
        "out": str(outp.resolve()),
        "template_ref": manifest["template_ref"],
        "files": files,
        "managed_paths": manifest["managed_paths"],
        "manifest_path": str((outp / "manifest.json").resolve()),
        "package_digest": manifest["package_digest"],
        "validation": {"state": "current", "valid": True, "current": True},
    }
    report["result_digest"] = digest(report)
    return report


# ---------------------------------------------------------------- validate
def _manifest_shape_errors(m: Any) -> list:
    errs: list = []
    if not isinstance(m, dict):
        return ["manifest 必须是对象"]
    if set(m) != MANIFEST_KEYS:
        return [f"manifest 字段非 closed 集合: 缺少 {sorted(MANIFEST_KEYS - set(m))} 多出 {sorted(set(m) - MANIFEST_KEYS)}"]
    if m["schema"] != "nf-domain-package/1":
        errs.append("manifest.schema 必须为 nf-domain-package/1")
    name = m["name"]
    if not isinstance(name, str) or not NAME_RE.match(name):
        errs.append("manifest.name 非法")
    else:
        if m["id"] != _id_from_name(name):
            errs.append("manifest.id 必须等于 dpkg_<name 下划线>")
        if m["title"] != _title_from_name(name):
            errs.append("manifest.title 必须等于 name 的标题派生")
    if not isinstance(m["version"], str) or not _is_semver(m["version"]):
        errs.append("manifest.version 必须是 SemVer")
    if not isinstance(m["description"], str) or not m["description"] or len(m["description"]) > 500:
        errs.append("manifest.description 必须是非空短字符串")
    ref = m["template_ref"]
    if not isinstance(ref, dict) or set(ref) != {"name", "version", "digest"}:
        errs.append("manifest.template_ref 必须恰含 name/version/digest")
    else:
        if not isinstance(ref["name"], str) or not TEMPLATE_NAME_RE.match(ref["name"]):
            errs.append("template_ref.name 非法")
        if not isinstance(ref["version"], str) or not _is_semver(ref["version"]):
            errs.append("template_ref.version 必须是 SemVer")
        if not isinstance(ref["digest"], str) or not HEX64_RE.match(ref["digest"]):
            errs.append("template_ref.digest 必须是 hex64")
    fm = m["files_manifest"]
    if not isinstance(fm, list) or not (1 <= len(fm) <= 64):
        errs.append("files_manifest 必须是 1..64 项数组")
        return errs
    seen: set = set()
    roles: dict = {}
    for entry in fm:
        if not isinstance(entry, dict) or set(entry) != {"path", "role", "sha256", "bytes"}:
            errs.append("files_manifest 项必须是 closed {path,role,sha256,bytes}")
            continue
        if not _is_rel_path(entry["path"]) or entry["path"] == "manifest.json" or entry["path"] in seen:
            errs.append(f"files_manifest.path 非法或重复: {entry.get('path')!r}")
            continue
        if entry["role"] not in ROLES:
            errs.append(f"files_manifest.role 未知: {entry.get('role')!r}")
        if not isinstance(entry["sha256"], str) or not HEX64_RE.match(entry["sha256"]):
            errs.append(f"files_manifest.sha256 非法: {entry['path']}")
        if not isinstance(entry["bytes"], int) or isinstance(entry["bytes"], bool) or not (1 <= entry["bytes"] <= MAX_FILE_BYTES):
            errs.append(f"files_manifest.bytes 非法: {entry['path']}")
        seen.add(entry["path"])
        roles[entry["role"]] = roles.get(entry["role"], 0) + 1
    if m["managed_paths"] != sorted(seen):
        errs.append("managed_paths 必须等于排序后的 files_manifest 路径集合")
    if m["schema_file"] not in seen:
        errs.append("schema_file 必须在 files_manifest 中")
    elif not any(e["path"] == m["schema_file"] and e["role"] == "schema" for e in fm if isinstance(e, dict)):
        errs.append("schema_file 必须指向 role=schema 的文件")
    if roles.get("schema") != 1:
        errs.append("files_manifest 必须恰有 1 个 schema")
    for key, role in (("examples", "example"), ("contract_tests", "contract_test")):
        value = m[key]
        if not isinstance(value, list) or not value or not all(isinstance(x, str) for x in value):
            errs.append(f"manifest.{key} 必须是非空路径数组")
        else:
            for path in value:
                if path not in seen or not any(e["path"] == path and e["role"] == role for e in fm if isinstance(e, dict)):
                    errs.append(f"manifest.{key} 项必须指向 role={role} 的受管文件: {path!r}")
    if not isinstance(m["package_digest"], str) or not HEX64_RE.match(m["package_digest"]):
        errs.append("package_digest 必须是 hex64")
    elif digest({k: v for k, v in m.items() if k != "package_digest"}) != m["package_digest"]:
        errs.append("package_digest 与 manifest 内容不符")
    return errs


def _inspect_package(pkg_dir: str | Path, templates_dir: Any = None) -> dict:
    pkg = Path(pkg_dir)
    if not pkg.exists():
        _err("NF-DSC-002", f"域包目录未找到: {pkg}", fix="确认路径；用 nf domain-scaffold new 生成域包骨架")
    issues: list = []

    def add(kind: str, code: str, message: str, path: str | None = None) -> None:
        item = {"kind": kind, "code": code, "message": message}
        if path is not None:
            item["path"] = path
        issues.append(item)

    report: dict = {
        "schema": "nf-domain-scaffold-validate/1",
        "package_dir": str(pkg.resolve()),
        "state": "invalid",
        "valid": False,
        "current": False,
        "package": None,
        "template": None,
        "issues": issues,
        "issue_count": 0,
        "checks": {},
        "result_digest": "",
    }
    manifest: dict | None = None
    mpath = pkg / "manifest.json" if pkg.is_dir() else None
    if mpath is None or not mpath.is_file():
        add("invalid", "manifest_missing", "缺少 manifest.json（或域包路径不是目录）")
    else:
        raw = mpath.read_bytes()
        if raw.startswith(BOM) or b"\r" in raw or not raw.endswith(NL):
            add("invalid", "manifest_not_canonical", "manifest.json 不是 UTF-8 无 BOM + LF 的 canonical JSON+LF")
        else:
            try:
                obj = loads_strict(raw.decode("utf-8"))
            except Exception as exc:
                add("invalid", "manifest_not_canonical", f"manifest.json JSON 非法: {exc}")
            else:
                if canonical_bytes(obj) + NL != raw:
                    add("invalid", "manifest_not_canonical", "manifest.json 不是 canonical JSON+LF（键序/空白被改动）")
                elif not isinstance(obj, dict):
                    add("invalid", "manifest_not_canonical", "manifest.json 必须是 JSON 对象")
                else:
                    manifest = obj
    shape_ok = False
    if manifest is not None:
        shape_errs = _manifest_shape_errors(manifest)
        for message in shape_errs:
            add("invalid", "manifest_schema", message)
        shape_ok = not shape_errs
    if shape_ok and manifest is not None:
        report["package"] = {
            "name": manifest["name"], "id": manifest["id"], "title": manifest["title"],
            "version": manifest["version"], "package_digest": manifest["package_digest"],
            "template_ref": manifest["template_ref"],
        }
        files_ok = 0
        for entry in manifest["files_manifest"]:
            rel = entry["path"]
            full = pkg / rel
            try:
                full.resolve().relative_to(pkg.resolve())
            except ValueError:
                add("invalid", "file_path_escape", "受管文件路径越出域包目录", path=rel)
                continue
            if not full.is_file():
                add("invalid", "file_missing", f"受管文件缺失: {rel}", path=rel)
                continue
            data = full.read_bytes()
            if len(data) != entry["bytes"] or sha256_hex(data) != entry["sha256"]:
                add("invalid", "file_tampered", f"受管文件字节与 files_manifest 不符（被篡改）: {rel}", path=rel)
            else:
                files_ok += 1
        schema_valid = False
        schema: Any = None
        schema_path = pkg / manifest["schema_file"]
        if schema_path.is_file():
            try:
                schema = loads_strict(schema_path.read_bytes().decode("utf-8"))
            except Exception as exc:
                add("invalid", "schema_invalid", f"schema 文件 JSON 非法: {exc}", path=manifest["schema_file"])
            else:
                serrs = _schema_errors(schema)
                if serrs:
                    for message in serrs:
                        add("invalid", "schema_invalid", message, path=manifest["schema_file"])
                else:
                    schema_valid = True
        examples_ok = 0
        for rel in manifest["examples"]:
            ep = pkg / rel
            if not ep.is_file():
                continue
            try:
                data = loads_strict(ep.read_bytes().decode("utf-8"))
            except Exception as exc:
                add("invalid", "example_invalid", f"样例 JSON 非法: {exc}", path=rel)
                continue
            if not schema_valid:
                continue
            derrs = _data_errors(schema, data)
            if derrs:
                add("invalid", "example_invalid", "样例不符合 schema: " + "; ".join(f"{e['path']} {e['message']}" for e in derrs[:5]), path=rel)
            else:
                examples_ok += 1
        report["checks"] = {
            "manifest": True,
            "files_checked": len(manifest["files_manifest"]),
            "files_ok": files_ok,
            "schema": schema_valid,
            "examples_checked": len(manifest["examples"]),
            "examples_ok": examples_ok,
            "contract_tests": len(manifest["contract_tests"]),
        }
        pin = manifest["template_ref"]
        tdir = templates_root(templates_dir) / pin["name"] / pin["version"]
        treport: dict = {"name": pin["name"], "version": pin["version"], "digest": pin["digest"], "present": tdir.is_dir(), "checked": False}
        report["template"] = treport
        if not tdir.is_dir() or not (tdir / "template.json").is_file():
            add("stale", "template_missing", f"模板源未找到 {pin['name']}@{pin['version']}，无法确认 current")
        else:
            tpl = None
            try:
                tpl = _load_template(pin["name"], pin["version"], templates_dir, check_digest=False)
            except AppError as exc:
                if exc.code == "NF-DSC-002":
                    add("stale", "template_missing", f"模板源未找到 {pin['name']}@{pin['version']}，无法确认 current")
                else:
                    add("invalid", "template_invalid", f"模板源无效/被篡改: {exc.message}")
            if tpl is not None:
                treport["recorded_digest"] = tpl["recorded_digest"]
                treport["actual_digest"] = tpl["actual_digest"]
                if tpl["recorded_digest"] != pin["digest"]:
                    add("stale", "template_pin_mismatch", "模板清单摘要与域包 pin 不一致（模板已发布新内容或 pin 过期）；需 upgrade")
                elif tpl["actual_digest"] != pin["digest"]:
                    add("stale", "template_source_changed", "模板源文件在生成后被修改：模板源→stale，需按新模板升级/重新生成")
                else:
                    try:
                        rendered = _render_template(tpl, manifest["name"], manifest["version"])
                    except AppError as exc:
                        add("invalid", "template_invalid", str(exc.message))
                    else:
                        treport["checked"] = True
                        rmap = {f["path"]: f for f in rendered}
                        mmap = {f["path"]: f for f in manifest["files_manifest"]}
                        if set(rmap) != set(mmap):
                            add("invalid", "template_content_mismatch", "manifest.managed_paths 与当前模板渲染结果不一致")
                        for path in sorted(set(rmap) & set(mmap)):
                            if rmap[path]["sha256"] != mmap[path]["sha256"]:
                                add("invalid", "template_content_mismatch", "受管文件与当前模板渲染结果不一致（疑似被改后重签 manifest）", path=path)
    has_invalid = any(i["kind"] == "invalid" for i in issues)
    has_stale = any(i["kind"] == "stale" for i in issues)
    state = "invalid" if has_invalid else ("stale" if has_stale else "current")
    report["state"] = state
    report["valid"] = state == "current"
    report["current"] = state == "current"
    report["issue_count"] = len(issues)
    report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
    return report


def _raise_for_report(report: dict):
    kind = report["state"]
    first = report["issues"][0] if report["issues"] else {"code": "unknown", "message": "校验失败"}
    if kind == "invalid":
        code = "NF-DSC-007" if any(i["code"] == "template_invalid" for i in report["issues"]) else "NF-DSC-003"
        _err(code, f"域包完整性无效（fail-closed，{report['issue_count']} 个 issue）: {first['message']}",
             fix="不要手改 manifest.json/受管文件；用 nf domain-scaffold validate DIR --json 查看 issues；必要时用 new 重新生成",
             result=report)
    _err("NF-DSC-004", f"域包已 stale（相对模板源，{report['issue_count']} 个 issue）: {first['message']}",
         fix="用 nf domain-scaffold upgrade DIR --dry-run 预览，再 --confirm 升级到当前模板版本；或重新 new",
         result=report)


def validate_package(pkg_dir: str | Path, templates_dir: Any = None) -> dict:
    report = _inspect_package(pkg_dir, templates_dir)
    if report["state"] != "current":
        _raise_for_report(report)
    return report


def _load_valid_manifest(pkg: Path, templates_dir: Any = None) -> dict:
    validate_package(pkg, templates_dir)
    return _read_exact_json(pkg / "manifest.json", "域包 manifest.json", "NF-DSC-003")


# ---------------------------------------------------------------- test
def test_package(pkg_dir: str | Path, templates_dir: Any = None) -> dict:
    pkg = Path(pkg_dir)
    before = validate_package(pkg, templates_dir)
    manifest = _read_exact_json(pkg / "manifest.json", "域包 manifest.json", "NF-DSC-003")
    tests: list = []
    passed_count = 0
    for rel in manifest["contract_tests"]:
        path = pkg / rel
        item: dict = {"path": rel, "ok": False, "returncode": None}
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(path)], cwd=str(pkg),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False,
            )
        except subprocess.TimeoutExpired:
            item["error"] = "contract test 超时（30s）"
        except OSError as exc:
            item["error"] = f"无法运行契约测试: {exc}"
        else:
            item["returncode"] = proc.returncode
            out = proc.stdout.decode("utf-8", errors="replace").strip()
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            parsed = None
            for line in reversed(out.splitlines()):
                try:
                    parsed = loads_strict(line)
                except Exception:
                    continue
                break
            if proc.returncode == 0 and isinstance(parsed, dict) and parsed.get("ok") is True:
                item["ok"] = True
                item["checks"] = parsed.get("checks", [])
                item["contract_digest"] = parsed.get("contract_digest")
            else:
                item["error"] = (err or out or "契约测试未输出 ok=true JSON")[-800:]
        if item["ok"]:
            passed_count += 1
        tests.append(item)
    passed = passed_count == len(tests) and len(tests) > 0
    report: dict = {
        "schema": "nf-domain-scaffold-test/1",
        "package_dir": str(pkg.resolve()),
        "package": before["package"],
        "state": "passed" if passed else "failed",
        "passed": passed,
        "passed_count": passed_count,
        "failed_count": len(tests) - passed_count,
        "tests": tests,
    }
    report["result_digest"] = digest(report)
    if not passed:
        _err("NF-DSC-006", f"契约测试未通过（{passed_count}/{len(tests)} passed）",
             fix="查看 result.tests[].error；修复受管契约测试或域包数据后重跑 nf domain-scaffold test DIR", result=report)
    return report


# ---------------------------------------------------------------- upgrade
def _inspect_for_upgrade(pkg: Path, templates_dir: Any = None) -> dict:
    """升级前检查：允许受管文件被本地修改/缺失（后续报告 conflicts，不静默覆盖）；
    其余 invalid/stale（manifest 非法、摘要被改、模板源异常等）仍 fail-closed。"""
    inspect = _inspect_package(pkg, templates_dir)
    allowed = {"file_tampered", "file_missing"}
    blocking = [i for i in inspect["issues"] if i["code"] not in allowed]
    if blocking:
        state = "invalid" if any(i["kind"] == "invalid" for i in blocking) else "stale"
        trimmed = dict(inspect)
        trimmed["issues"] = blocking
        trimmed["issue_count"] = len(blocking)
        trimmed["state"] = state
        trimmed["valid"] = False
        trimmed["current"] = False
        trimmed["result_digest"] = digest({k: v for k, v in trimmed.items() if k != "result_digest"})
        _raise_for_report(trimmed)
    return inspect


def _upgrade_plan(pkg: Path, to_template: str, templates_dir: Any = None) -> tuple:
    before = _inspect_for_upgrade(pkg, templates_dir)
    manifest = _read_exact_json(pkg / "manifest.json", "域包 manifest.json", "NF-DSC-003")
    pin = manifest["template_ref"]
    if "@" in to_template:
        tname, tversion = _parse_template_spec(to_template)
        if tname != pin["name"]:
            _err("NF-DSC-001", f"--to-template 不能跨模板名升级: 当前模板 {pin['name']}，目标 {tname}")
    else:
        tname = pin["name"]
        tversion = to_template
        if not _is_semver(tversion):
            _err("NF-DSC-001", f"--to-template 必须是 SemVer 版本号: {to_template!r}")
    target = _load_template(tname, tversion, templates_dir, check_digest=True)
    from_ref = {"name": pin["name"], "version": pin["version"], "digest": pin["digest"]}
    to_ref = {"name": tname, "version": tversion, "digest": target["actual_digest"]}
    rendered = _render_template(target, manifest["name"], manifest["version"])
    new_manifest = _make_manifest(manifest["name"], target, rendered, manifest["version"])
    new_files = {f["path"]: f for f in rendered}
    old_files = {f["path"]: f for f in manifest["files_manifest"]}
    old_managed = set(old_files)
    new_managed = set(new_files)
    disk_paths = sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*") if p.is_file() and p.name != "manifest.json")
    authored = [p for p in disk_paths if p not in old_managed]
    changed, added, removed, unchanged = [], [], [], []
    for path in sorted(old_managed & new_managed):
        if old_files[path]["sha256"] != new_files[path]["sha256"]:
            changed.append({"path": path, "role": new_files[path]["role"], "old_sha256": old_files[path]["sha256"], "new_sha256": new_files[path]["sha256"], "old_bytes": old_files[path]["bytes"], "new_bytes": new_files[path]["bytes"]})
        else:
            unchanged.append(path)
    for path in sorted(new_managed - old_managed):
        added.append({"path": path, "role": new_files[path]["role"], "new_sha256": new_files[path]["sha256"], "new_bytes": new_files[path]["bytes"]})
    for path in sorted(old_managed - new_managed):
        removed.append({"path": path, "role": old_files[path]["role"], "old_sha256": old_files[path]["sha256"], "old_bytes": old_files[path]["bytes"]})
    conflicts: list = []
    for path in sorted(old_managed):
        fp = pkg / path
        if not fp.is_file():
            if path in new_managed:
                conflicts.append({"code": "locally_modified_managed", "path": path, "message": f"受管文件缺失（本地已删除），不能静默处理: {path}"})
            continue
        disk = fp.read_bytes()
        if sha256_hex(disk) == old_files[path]["sha256"]:
            continue
        target_file = new_files.get(path)
        if target_file is not None and disk == target_file["data"]:
            continue
        conflicts.append({"code": "locally_modified_managed", "path": path, "message": f"受管文件被本地修改，不能静默覆盖: {path}"})
    for path in sorted(new_managed - old_managed):
        fp = pkg / path
        if fp.exists() and (not fp.is_file() or fp.read_bytes() != new_files[path]["data"]):
            conflicts.append({"code": "authored_path_collision", "path": path, "message": f"新模板的受管路径被已有自定义文件占用: {path}"})
    authored_preserved = [p for p in authored if p not in new_managed]
    would_write = sorted(["manifest.json"] + [c["path"] for c in changed] + [a["path"] for a in added])
    would_remove = [r["path"] for r in removed]
    already_current = (from_ref == to_ref)
    plan_payload = {
        "schema": "nf-domain-scaffold-upgrade-plan/1",
        "from": from_ref, "to": to_ref,
        "changed": changed, "added": added, "removed": removed, "unchanged": unchanged,
        "conflicts": conflicts, "authored_preserved": authored_preserved,
        "would_write": would_write, "would_remove": would_remove,
    }
    plan: dict = {
        "from": from_ref, "to": to_ref, "already_current": already_current,
        "changed": changed, "added": added, "removed": removed, "unchanged": unchanged,
        "conflicts": conflicts, "authored_preserved": authored_preserved,
        "would_write": would_write, "would_remove": would_remove,
        "plan_digest": digest(plan_payload),
        "rendered": rendered, "new_manifest": new_manifest, "before": before,
        "old_manifest": manifest,
    }
    return plan, manifest


def upgrade_package(pkg_dir: str | Path, to_template: str, confirm: bool = False, dry_run: bool = False, templates_dir: Any = None) -> dict:
    if confirm and dry_run:
        _err("NF-DSC-001", "--dry-run 与 --confirm 互斥（二选一；不传默认 dry-run）")
    pkg = Path(pkg_dir)
    if not pkg.is_dir():
        _err("NF-DSC-002", f"域包目录未找到: {pkg}")
    do_confirm = bool(confirm) and not bool(dry_run)
    plan, manifest = _upgrade_plan(pkg, to_template, templates_dir)
    report: dict = {
        "schema": "nf-domain-scaffold-upgrade/1",
        "mode": "confirm" if do_confirm else "dry-run",
        "dry_run": not do_confirm,
        "confirmed": do_confirm,
        "package_dir": str(pkg.resolve()),
        "from": plan["from"],
        "to": plan["to"],
        "already_current": plan["already_current"],
        "changes": {
            "changed": plan["changed"], "added": plan["added"],
            "removed": plan["removed"], "unchanged": plan["unchanged"],
        },
        "counts": {
            "changed": len(plan["changed"]), "added": len(plan["added"]),
            "removed": len(plan["removed"]), "unchanged": len(plan["unchanged"]),
            "conflicts": len(plan["conflicts"]), "authored": len(plan["authored_preserved"]),
        },
        "authored_preserved": plan["authored_preserved"],
        "conflicts": plan["conflicts"],
        "would_write": plan["would_write"],
        "would_remove": plan["would_remove"],
        "plan_digest": plan["plan_digest"],
        "applied": False,
        "changed": False,
        "written": [],
        "removed": [],
        "state_before": "current",
        "state_after": "current",
        "result_digest": "",
    }
    if plan["already_current"] or not do_confirm:
        report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
        return report
    if plan["conflicts"]:
        report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
        first = plan["conflicts"][0]
        _err("NF-DSC-005", f"升级冲突（零写，{len(plan['conflicts'])} 项）: {first['message']}",
             fix="先用 --dry-run 查看 conflicts；人工处理被修改的受管文件/占用路径（备份或移走）后再 --confirm；自定义 authored 文件不会被改写",
             result=report)
    rendered = {f["path"]: f for f in plan["rendered"]}
    written: list = []
    removed: list = []
    for item in plan["changed"] + plan["added"]:
        path = item["path"]
        data = rendered[path]["data"]
        fp = pkg / path
        if fp.is_file() and fp.read_bytes() == data:
            continue
        _write_atomic(fp, data)
        written.append(path)
    for item in plan["removed"]:
        path = item["path"]
        fp = pkg / path
        if fp.is_file():
            fp.unlink()
            removed.append(path)
            parent = fp.parent
            while parent != pkg and parent.is_dir():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
    _write_atomic(pkg / "manifest.json", _canonical_lf(plan["new_manifest"]))
    written.append("manifest.json")
    after = validate_package(pkg, templates_dir)
    report["applied"] = True
    report["changed"] = bool(written or removed)
    report["written"] = sorted(written)
    report["removed"] = sorted(removed)
    report["state_after"] = after["state"]
    report["validation"] = {"state": after["state"], "valid": after["valid"], "current": after["current"]}
    report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
    return report


# ---------------------------------------------------------------- dev-link registry
def _registry_path(root: Path) -> Path:
    return root / "dev-links.json"


def _registry_shape_errors(reg: Any) -> list:
    errs: list = []
    if not isinstance(reg, dict) or set(reg) != REGISTRY_KEYS:
        return ["dev-links.json 字段必须是 closed {schema,links,registry_digest}"]
    if reg["schema"] != "nf-dev-links/1":
        errs.append("schema 必须为 nf-dev-links/1")
    if not isinstance(reg["registry_digest"], str) or not HEX64_RE.match(reg["registry_digest"]):
        errs.append("registry_digest 必须是 hex64")
    links = reg["links"]
    if not isinstance(links, list) or len(links) > 1000:
        errs.append("links 必须是 0..1000 项数组")
        return errs
    names: set = set()
    for entry in links:
        if not isinstance(entry, dict) or set(entry) != LINK_KEYS:
            errs.append("links 项必须是 closed {name,path,package_id,package_version,package_digest}")
            continue
        if not isinstance(entry["name"], str) or not NAME_RE.match(entry["name"]) or entry["name"] in names:
            errs.append(f"link.name 非法或重复: {entry.get('name')!r}")
        names.add(entry.get("name"))
        path = entry["path"]
        if not isinstance(path, str) or not path or len(path) > 1000 or any(ch in path for ch in ("\x00", "\r", "\n")):
            errs.append(f"link.path 非法: {entry.get('name')}")
        else:
            parts = re.split(r"[\\/]", path)
            if ".." in parts:
                errs.append(f"link.path 不允许 ..: {entry.get('name')}")
        if not isinstance(entry["package_id"], str) or not ID_RE.match(entry["package_id"]):
            errs.append(f"link.package_id 非法: {entry.get('name')}")
        if not isinstance(entry["package_version"], str) or not _is_semver(entry["package_version"]):
            errs.append(f"link.package_version 非法: {entry.get('name')}")
        if not isinstance(entry["package_digest"], str) or not HEX64_RE.match(entry["package_digest"]):
            errs.append(f"link.package_digest 必须是 hex64: {entry.get('name')}")
    return errs


def _read_registry(root: Path, must_exist: bool = False) -> dict | None:
    path = _registry_path(root)
    if not path.is_file():
        if must_exist:
            _err("NF-DSC-002", f"本地 dev-link 注册表不存在: {path}", fix="先运行 nf domain-scaffold dev-link DIR 登记本地域包")
        return None
    reg = _read_exact_json(path, "dev-link 注册表 dev-links.json", "NF-DSC-003")
    errs = _registry_shape_errors(reg)
    if errs:
        _err("NF-DSC-003", "dev-link 注册表无效: " + "; ".join(errs[:4]),
             fix="不要手改 dev-links.json；用 nf domain-scaffold unlink NAME 或重新 dev-link 重建，或人工移走损坏的 dev-links.json 后重新登记")
    if digest({k: v for k, v in reg.items() if k != "registry_digest"}) != reg["registry_digest"]:
        _err("NF-DSC-003", "dev-link 注册表 registry_digest 与内容不符（被篡改）",
             fix="不要手改 dev-links.json；从备份恢复或移走损坏的 dev-links.json 后重新 dev-link")
    return reg


def _write_registry(root: Path, links: list) -> dict:
    reg: dict = {"schema": "nf-dev-links/1", "links": sorted(links, key=lambda e: e["name"])}
    reg["registry_digest"] = digest(reg)
    root.mkdir(parents=True, exist_ok=True)
    _write_atomic(_registry_path(root), _canonical_lf(reg))
    return reg


def _target_of(root: Path, stored: str) -> Path:
    p = Path(stored)
    if not p.is_absolute():
        p = root / p
    return p.resolve()


def dev_link(pkg_dir: str | Path, root: str | Path | None = None, templates_dir: Any = None) -> dict:
    rootp = Path(root if root is not None else ".").resolve()
    pkg = Path(pkg_dir).resolve()
    validate_package(pkg, templates_dir)
    manifest = _read_exact_json(pkg / "manifest.json", "域包 manifest.json", "NF-DSC-003")
    reg = _read_registry(rootp, must_exist=False)
    links = list(reg["links"]) if reg else []
    try:
        rel = pkg.relative_to(rootp)
        stored = rel.as_posix()
    except ValueError:
        stored = pkg.as_posix()
    entry = {
        "name": manifest["name"],
        "path": stored,
        "package_id": manifest["id"],
        "package_version": manifest["version"],
        "package_digest": manifest["package_digest"],
    }
    existing = next((e for e in links if e["name"] == entry["name"]), None)
    already = False
    if existing is not None:
        if existing == entry:
            already = True
        else:
            _err("NF-DSC-005", f"dev-link 冲突（零写）：{entry['name']} 已登记到 {existing['path']}（digest {existing['package_digest'][:12]}…），本次目标 {stored}（digest {entry['package_digest'][:12]}…）",
                 fix="link 名唯一：先 nf domain-scaffold unlink NAME 再重新 dev-link；不会静默覆盖已有链接", result=None)
    if not already:
        links.append(entry)
        reg = _write_registry(rootp, links)
    report: dict = {
        "schema": "nf-domain-scaffold-dev-link/1",
        "action": "dev-link",
        "root": rootp.as_posix(),
        "registry_path": str(_registry_path(rootp).resolve()),
        "link": entry,
        "target": pkg.as_posix(),
        "already": already,
        "written": not already,
        "link_count": len(reg["links"]) if reg else len(links),
        "registry_digest": reg["registry_digest"] if reg else digest({"schema": "nf-dev-links/1", "links": []}),
        "global_env_modified": False,
    }
    report["result_digest"] = digest(report)
    return report


def unlink(name: str, root: str | Path | None = None) -> dict:
    if not isinstance(name, str) or not NAME_RE.match(name):
        _err("NF-DSC-001", f"link 名非法: {name!r}")
    rootp = Path(root if root is not None else ".").resolve()
    reg = _read_registry(rootp, must_exist=True)
    assert reg is not None
    removed = next((e for e in reg["links"] if e["name"] == name), None)
    if removed is None:
        _err("NF-DSC-002", f"dev-link 未找到: {name}", fix="用 nf domain-scaffold links 查看已登记链接")
    links = [e for e in reg["links"] if e["name"] != name]
    new_reg = _write_registry(rootp, links)
    report: dict = {
        "schema": "nf-domain-scaffold-unlink/1",
        "action": "unlink",
        "root": rootp.as_posix(),
        "registry_path": str(_registry_path(rootp).resolve()),
        "name": name,
        "removed": removed,
        "remaining": len(new_reg["links"]),
        "registry_digest": new_reg["registry_digest"],
        "package_files_touched": False,
    }
    report["result_digest"] = digest(report)
    return report


def _link_items(rootp: Path, reg: dict | None, templates_dir: Any) -> list:
    items: list = []
    for entry in (reg["links"] if reg else []):
        target = _target_of(rootp, entry["path"])
        item: dict = {
            "name": entry["name"],
            "path": entry["path"],
            "target": target.as_posix(),
            "package_id": entry["package_id"],
            "package_version": entry["package_version"],
            "package_digest": entry["package_digest"],
            "state": "stale",
            "reason": None,
            "hint": None,
            "target_state": None,
            "actual_package_digest": None,
        }
        if not target.is_dir() or not (target / "manifest.json").is_file():
            item["reason"] = "target_missing"
            item["hint"] = f"链接目标已移走或缺失（{target.as_posix()}）：用 nf domain-scaffold dev-link <新路径> 重新登记（先 unlink {entry['name']}），或 nf domain-scaffold unlink {entry['name']}"
            items.append(item)
            continue
        inspect = _inspect_package(target, templates_dir)
        item["target_state"] = inspect["state"]
        actual = inspect["package"]["package_digest"] if inspect.get("package") else None
        item["actual_package_digest"] = actual
        if inspect["state"] != "current":
            item["reason"] = "target_invalid" if inspect["state"] == "invalid" else "target_stale"
            item["issue_codes"] = sorted({i["code"] for i in inspect["issues"]})
            item["hint"] = f"被 link 的域包不再 current（{inspect['state']}）：用 nf domain-scaffold validate DIR --json 查看 issues；修复/升级后重跑 links，或 unlink {entry['name']}"
        elif inspect["package"]["name"] != entry["name"] or inspect["package"]["id"] != entry["package_id"]:
            item["reason"] = "target_replaced"
            item["hint"] = f"链接路径上的域包已换成另一个包：先 unlink {entry['name']} 再重新 dev-link"
        elif actual != entry["package_digest"] or inspect["package"]["version"] != entry["package_version"]:
            item["reason"] = "package_changed"
            item["hint"] = f"被 link 的域包摘要/版本已变化：先 nf domain-scaffold unlink {entry['name']} 再重新 dev-link 登记新摘要"
        else:
            item["state"] = "current"
        items.append(item)
    return items


def list_links(root: str | Path | None = None, templates_dir: Any = None) -> dict:
    rootp = Path(root if root is not None else ".").resolve()
    reg = _read_registry(rootp, must_exist=False)
    items = _link_items(rootp, reg, templates_dir)
    current_count = sum(1 for i in items if i["state"] == "current")
    report: dict = {
        "schema": "nf-domain-scaffold-links/1",
        "root": rootp.as_posix(),
        "registry_path": str(_registry_path(rootp).resolve()),
        "registry_present": reg is not None,
        "registry_digest": reg["registry_digest"] if reg else None,
        "links": items,
        "count": len(items),
        "current_count": current_count,
        "stale_count": len(items) - current_count,
        "list_digest": digest({"schema": "nf-domain-scaffold-links-list/1", "registry_digest": reg["registry_digest"] if reg else None, "links": [{"name": i["name"], "path": i["path"], "package_digest": i["package_digest"], "state": i["state"], "reason": i["reason"]} for i in items]}),
    }
    report["result_digest"] = digest(report)
    return report


def verify_links(root: str | Path | None = None, templates_dir: Any = None) -> dict:
    rootp = Path(root if root is not None else ".").resolve()
    try:
        listed = list_links(rootp, templates_dir)
    except AppError as exc:
        if exc.code == "NF-DSC-003":
            report: dict = {
                "schema": "nf-domain-scaffold-verify/1",
                "root": rootp.as_posix(),
                "registry_path": str(_registry_path(rootp).resolve()),
                "registry_present": _registry_path(rootp).is_file(),
                "registry_digest": None,
                "state": "invalid",
                "valid": False,
                "current": False,
                "verified": False,
                "links": [],
                "counts": {"links": 0, "current": 0, "stale": 0, "invalid": 1},
                "issues": [{"kind": "invalid", "code": "registry_invalid", "message": exc.message or "dev-link 注册表无效"}],
                "issue_count": 1,
                "state_digest": digest({"schema": "nf-domain-scaffold-verify-state/1", "registry": "invalid"}),
                "result_digest": "",
            }
            report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
            raise AppError(exc.code, message=exc.message, fix=exc.fix, result=report)
        raise
    issues: list = []
    for item in listed["links"]:
        if item["state"] != "current":
            issues.append({"kind": "stale", "code": "link_" + str(item["reason"]), "message": f"链接 {item['name']} 已 stale: {item['reason']}", "target": item["name"]})
    state = "stale" if issues else "current"
    report = {
        "schema": "nf-domain-scaffold-verify/1",
        "root": listed["root"],
        "registry_path": listed["registry_path"],
        "registry_present": listed["registry_present"],
        "registry_digest": listed["registry_digest"],
        "state": state,
        "valid": state == "current",
        "current": state == "current",
        "verified": True,
        "links": listed["links"],
        "counts": {"links": listed["count"], "current": listed["current_count"], "stale": listed["stale_count"], "invalid": 0},
        "issues": issues,
        "issue_count": len(issues),
        "state_digest": digest({"schema": "nf-domain-scaffold-verify-state/1", "registry_digest": listed["registry_digest"], "links": [{"name": i["name"], "path": i["path"], "package_digest": i["package_digest"], "state": i["state"]} for i in listed["links"]]}),
        "result_digest": "",
    }
    report["result_digest"] = digest({k: v for k, v in report.items() if k != "result_digest"})
    if state != "current":
        _err("NF-DSC-004", f"dev-link 校验 stale（{len(issues)} 个链接失效）: {issues[0]['message']}",
             fix="按 result.links[].hint 处理：重新 dev-link 目标路径或 unlink 失效链接；verify 不自动修复", result=report)
    return report
