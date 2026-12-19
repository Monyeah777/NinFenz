"""V7-40 形态包（form pack）：nf-form-pack/1 声明式形态 manifest + 本地形态库。

形态包 = 自包含 JSON manifest：id / name / version(semver) / form_kind / publisher /
description / output_schema(JSON Schema Draft 2020-12) / projection(declarative-v1 受限解释器，
不执行任意代码) / samples(input→expected_output+expected_digest) / preview(title+template) /
core_min? / pack_digest?。启用后 nf form-pack project --kind <form_kind> 即可投射新形态，
无需修改任何 Python 核心代码。

存储（--root 下自有 store，不读写其它 V7/V6 store）：
- form-packs/installed/<pack_id>@<version>.json   nf-form-pack-installed/1（manifest + record_digest）
- form-packs/enabled.json                          nf-form-pack-enabled/1（enabled 列表 + enabled_digest）

命令语义：validate/preview/list/show/verify 只读零写；install --confirm 按 pack_digest 入库；
enable/disable 改 enabled 注册表（同 form_kind 冲突拒绝）；project --kind 只对已启用形态可用。
tamper（digest 不符、closed 违背、符号链接、额外条目、样例/投射不再自洽）一律 NF-FPK-003 fail-closed。

纯 Python CLI/模块；不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .paths import schema_dir

MANIFEST_SCHEMA = "nf-form-pack/1"
INSTALLED_SCHEMA = "nf-form-pack-installed/1"
ENABLED_SCHEMA = "nf-form-pack-enabled/1"
VALIDATION_SCHEMA = "nf-form-pack-validation/1"
PREVIEW_SCHEMA = "nf-form-pack-preview/1"
INSTALL_SCHEMA = "nf-form-pack-install-result/1"
OPERATION_SCHEMA = "nf-form-pack-operation/1"
LIBRARY_SCHEMA = "nf-form-pack-library/1"
SHOW_SCHEMA = "nf-form-pack-show/1"
PROJECTION_SCHEMA = "nf-form-pack-projection/1"
VERIFY_SCHEMA = "nf-form-pack-verify/1"

STORE_DIR = "form-packs"
INSTALLED_DIR = "form-packs/installed"
ENABLED_REL = "form-packs/enabled.json"
PROJECTION_KIND = "declarative-v1"
CORE_VERSION = "0.4.0"
RESERVED_KINDS = frozenset({"source", "long", "card", "qa"})

PACK_ID_RE = re.compile(r"^fpk_[a-z0-9][a-z0-9_-]{2,47}$")
KIND_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
SAMPLE_ID_RE = re.compile(r"^smp_[a-z0-9][a-z0-9_-]{1,40}$")
FIELD_RE = re.compile(r"^[a-z][a-zA-Z0-9_]{0,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
POINTER_RE = re.compile(r"^(?:/(?:[^~/]|~[01])*)*$")
AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
INDEX_RE = re.compile(r"^[0-9]+$")
INSTALLED_FILE_RE = re.compile(r"^fpk_[a-z0-9][a-z0-9_-]{2,47}@[0-9A-Za-z.+-]+\.json$")

MAX_SOURCE_BYTES = 2_000_000
MAX_INPUT_BYTES = 1_000_000
MAX_SCHEMA_BYTES = 65_536
MAX_OUTPUT_BYTES = 262_144
MAX_PROJECTION_DEPTH = 12
MAX_PROJECTION_NODES = 256
MAX_TEMPLATE = 1000
MAX_PLACEHOLDERS = 32
MAX_POINTER = 200

VALIDATION_CHECKS = [
    "manifest-closed", "semver", "core-min", "form-kind", "output-schema",
    "projection-ops", "preview-template", "sample-projection", "sample-digests",
    "sample-output-schema",
]
VERIFY_CHECKS = [
    "store-closed", "installed-records", "pack-digests", "manifest-closed",
    "output-schemas", "projection-ops", "preview-templates", "sample-digests",
    "enabled-registry", "enabled-pins", "enabled-unique-kinds",
]

OWN_SCHEMAS = {
    "manifest": ("nf-form-pack.schema.json", MANIFEST_SCHEMA),
    "installed": ("nf-form-pack-installed.schema.json", INSTALLED_SCHEMA),
    "enabled": ("nf-form-pack-enabled.schema.json", ENABLED_SCHEMA),
}


# --------------------------------------------------------------------------- errors / digest helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _tamper(msg: str, path: str | None = None):
    raise AppError("NF-FPK-003", message="形态库被篡改或损坏：" + msg, path=path)


def _bad(code: str, prefix: str):
    def bad(msg: str, path: str | None = None):
        _err(code, prefix + msg, path=path)
    return bad


def _sealed(res: dict, field: str) -> dict:
    res[field] = digest(res)
    return res


def _body_digest(manifest: Any) -> str:
    body = {k: v for k, v in manifest.items() if k != "pack_digest"}
    return digest(body)


def _enabled_digest(entries: list) -> str:
    return digest({"schema": ENABLED_SCHEMA, "enabled": entries})


def _json_equal(a: Any, b: Any) -> bool:
    """严格 JSON 相等（bool 与 int 不互等；对象键集与数组顺序均须一致）。"""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _rel(path: Path, rootp: Path) -> str:
    try:
        return str(path.relative_to(rootp)).replace("\\", "/")
    except ValueError:
        return str(path)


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


# --------------------------------------------------------------------------- own JSON Schemas
@lru_cache(maxsize=None)
def _own_validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads(
        (schema_dir() / "form_pack" / file_name).read_text(encoding="utf-8")
    )
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _first_error(validator, obj: Any) -> tuple[str, str]:
    errs = sorted(validator.iter_errors(obj), key=lambda e: list(e.absolute_path))
    if not errs:
        return "", ""
    e = errs[0]
    return "/".join(str(x) for x in e.absolute_path), str(e.message)[:300]


# --------------------------------------------------------------------------- semver
def _parse_semver(v: str):
    m = SEMVER_RE.fullmatch(v) if isinstance(v, str) else None
    if m is None:
        return None
    pre = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), pre.split(".") if pre else None)


def _semver_cmp(a: str, b: str) -> int:
    pa, pb = _parse_semver(a), _parse_semver(b)
    if pa is None or pb is None:
        raise ValueError("bad semver")
    if pa[:3] != pb[:3]:
        return -1 if pa[:3] < pb[:3] else 1
    xa, xb = pa[3], pb[3]
    if xa is None and xb is None:
        return 0
    if xa is None:
        return 1
    if xb is None:
        return -1
    for x, y in zip(xa, xb):
        if x == y:
            continue
        nx, ny = INDEX_RE.fullmatch(x) is not None, INDEX_RE.fullmatch(y) is not None
        if nx and ny:
            return -1 if int(x) < int(y) else 1
        if nx != ny:
            return -1 if nx else 1
        return -1 if x < y else 1
    if len(xa) == len(xb):
        return 0
    return -1 if len(xa) < len(xb) else 1


# --------------------------------------------------------------------------- JSON pointer / template
def _walk(root: Any, pointer: str):
    cur = root
    if pointer == "":
        return True, cur
    for raw in pointer[1:].split("/"):
        tok = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not INDEX_RE.fullmatch(tok):
                return False, None
            idx = int(tok)
            if idx >= len(cur):
                return False, None
            cur = cur[idx]
        else:
            return False, None
    return True, cur


def _fmt_scalar(v: Any) -> str:
    if isinstance(v, str):
        return v
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "null"
    if isinstance(v, int):
        return str(v)
    return canonical_bytes(v).decode("utf-8")


def _template_parts(tpl: Any, bad, where: str) -> list[tuple[str, str]]:
    if not isinstance(tpl, str) or not (1 <= len(tpl) <= MAX_TEMPLATE):
        bad(where + " 必须是 1.." + str(MAX_TEMPLATE) + " 字符字符串", where)
    parts: list[tuple[str, str]] = []
    i = 0
    n = 0
    while i < len(tpl):
        j = tpl.find("{{", i)
        k = tpl.find("}}", i)
        if k != -1 and (j == -1 or k < j):
            bad(where + " 出现未配对的 }}", where)
        if j == -1:
            parts.append(("lit", tpl[i:]))
            break
        if j > i:
            parts.append(("lit", tpl[i:j]))
        e = tpl.find("}}", j + 2)
        if e == -1:
            bad(where + " 出现未闭合的 {{", where)
        p = tpl[j + 2:e]
        if not p or p != p.strip() or not p.startswith("/") or not POINTER_RE.fullmatch(p) or len(p) > MAX_POINTER:
            bad(where + " 占位符必须形如 {{/items/0/q}}（输出 JSON Pointer）：" + repr(p), where)
        n += 1
        if n > MAX_PLACEHOLDERS:
            bad(where + " 占位符超过 " + str(MAX_PLACEHOLDERS) + " 个", where)
        parts.append(("ph", p))
        i = e + 2
    return parts


def _render_template(tpl: str, root: Any, code: str) -> str:
    bad = _bad(code, "形态包校验失败：")
    parts = _template_parts(tpl, bad, "template")
    out: list[str] = []
    for kind, val in parts:
        if kind == "lit":
            out.append(val)
        else:
            found, v = _walk(root, val)
            if not found:
                _err(code, "template 占位符路径缺失：{{" + val + "}}")
            out.append(_fmt_scalar(v))
    return "".join(out)


# --------------------------------------------------------------------------- projection check
def _check_pointer(pointer: Any, pbad, where: str) -> None:
    if not isinstance(pointer, str) or len(pointer) > MAX_POINTER:
        pbad(where + " 必须是 ≤" + str(MAX_POINTER) + " 字符的 JSON Pointer", where)
    if pointer != "" and not POINTER_RE.fullmatch(pointer):
        pbad(where + " 不是合法 JSON Pointer：", where)


def _check_predicate(pred: Any, pbad, where: str) -> None:
    if not isinstance(pred, dict) or set(pred) != {"path", "equals"}:
        pbad(where + " 必须是 {path,equals}（闭合）", where)
    _check_pointer(pred["path"], pbad, where + ".path")
    eq = pred["equals"]
    if isinstance(eq, float) or not isinstance(eq, (str, int, bool, type(None))):
        pbad(where + ".equals 只能是字符串/整数/布尔/null", where + ".equals")


def _check_projection(projection: Any, bad) -> None:
    def pbad(msg: str, path: str | None = None):
        bad("projection 非法：" + msg, path)

    if projection.get("kind") != PROJECTION_KIND:
        pbad("kind 必须是 " + PROJECTION_KIND, "projection.kind")
    fields = projection["fields"]
    if not (1 <= len(fields) <= 64):
        pbad("fields 必须是 1..64 个字段")
    seen: set[str] = set()
    for f in fields:
        if f["name"] in seen:
            pbad("输出字段名重复：" + f["name"], "projection.fields")
        seen.add(f["name"])
    counter = [0]

    def walk(node: Any, depth: int, where: str) -> None:
        counter[0] += 1
        if depth > MAX_PROJECTION_DEPTH:
            pbad("节点嵌套超过 " + str(MAX_PROJECTION_DEPTH) + " 层", where)
        if counter[0] > MAX_PROJECTION_NODES:
            pbad("节点总数超过 " + str(MAX_PROJECTION_NODES), where)
        if not isinstance(node, dict) or "op" not in node:
            pbad("节点必须是含 op 的对象", where)
        op = node["op"]
        if op == "path":
            _check_pointer(node.get("path"), pbad, where + ".path")
        elif op == "template":
            _template_parts(node.get("template"), pbad, where + ".template")
        elif op == "const":
            if "value" not in node:
                pbad("const 节点缺少 value", where)
        elif op == "map":
            _check_pointer(node.get("path"), pbad, where + ".path")
            if "where" in node:
                _check_predicate(node["where"], pbad, where + ".where")
            walk(node.get("item"), depth + 1, where + ".item")
        elif op == "object":
            ofs = node.get("fields")
            if not isinstance(ofs, list) or not (1 <= len(ofs) <= 32):
                pbad("object.fields 必须是 1..32 个字段", where)
            names: set[str] = set()
            for i, f in enumerate(ofs):
                if not isinstance(f, dict) or "name" not in f or "node" not in f:
                    pbad("object.fields[" + str(i) + "] 需要 name/node", where)
                if f["name"] in names:
                    pbad("object 字段名重复：" + f["name"], where)
                names.add(f["name"])
                walk(f["node"], depth + 1, where + ".fields[" + str(i) + "].node")
        elif op == "count":
            _check_pointer(node.get("path"), pbad, where + ".path")
            if "where" in node:
                _check_predicate(node["where"], pbad, where + ".where")
        else:
            pbad("未知 op（declarative-v1 只允许 path/template/const/map/object/count）：" + repr(op), where + ".op")

    for i, f in enumerate(fields):
        walk(f["node"], 1, "projection.fields[" + str(i) + "].node")


def _check_output_schema(schema: Any, bad) -> None:
    from jsonschema import Draft202012Validator, SchemaError

    if not isinstance(schema, dict) or not schema:
        bad("output_schema 必须是非空 JSON Schema 对象", "output_schema")
    declared = schema.get("$schema")
    if declared is not None and declared != "https://json-schema.org/draft/2020-12/schema":
        bad("output_schema.$schema 仅支持 Draft 2020-12", "output_schema.$schema")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        bad("output_schema 不是有效 JSON Schema：" + str(exc)[:300], "output_schema")
    if schema.get("type") != "object":
        bad("output_schema 顶层必须声明 type: object", "output_schema.type")

    def walk(node: Any, where: str) -> None:
        if isinstance(node, dict):
            if "$id" in node:
                bad("output_schema 不允许 $id（只支持本地引用）", where + "/$id")
            for key in ("$ref", "$dynamicRef"):
                if key in node:
                    v = node[key]
                    if not isinstance(v, str) or not (v.startswith("#/") or v == "#" or v.startswith("#$")):
                        bad("output_schema." + key + " 只能是本地 #/... 引用（不联网取 schema）", where + "/" + key)
            for key, val in node.items():
                walk(val, where + "/" + key)
        elif isinstance(node, list):
            for i, val in enumerate(node):
                walk(val, where + "/" + str(i))

    walk(schema, "output_schema")
    try:
        size = len(canonical_bytes(schema))
    except CanonicalError as exc:
        bad("output_schema 含不可 canonical 的值：" + str(exc), "output_schema")
        return
    if size > MAX_SCHEMA_BYTES:
        bad("output_schema 序列化超过 " + str(MAX_SCHEMA_BYTES) + " 字节", "output_schema")


# --------------------------------------------------------------------------- projection evaluation
def _resolve_path(root: Any, pointer: str, default: Any, has_default: bool, code: str) -> Any:
    found, val = _walk(root, pointer)
    if found:
        return val
    if has_default:
        return copy.deepcopy(default)
    _err(code, "投射失败：路径缺失 " + pointer + "（JSON Pointer 相对当前输入/数组元素）")


def _match(item: Any, where: dict) -> bool:
    found, v = _walk(item, where["path"])
    return found and _json_equal(v, where["equals"])


def _eval_node(node: dict, root: Any, code: str, depth: int = 1, counter: list | None = None) -> Any:
    if counter is None:
        counter = [0]
    counter[0] += 1
    if depth > MAX_PROJECTION_DEPTH or counter[0] > MAX_PROJECTION_NODES:
        _err(code, "投射失败：projection 执行超限（深度/节点数）")
    op = node.get("op")
    if op == "path":
        has_default = "default" in node
        return _resolve_path(root, node["path"], node.get("default"), has_default, code)
    if op == "template":
        return _render_template(node["template"], root, code)
    if op == "const":
        return copy.deepcopy(node.get("value"))
    if op == "map":
        found, arr = _walk(root, node["path"])
        if not found:
            _err(code, "投射失败：map 路径缺失 " + node["path"])
        if not isinstance(arr, list):
            _err(code, "投射失败：map 路径 " + node["path"] + " 需要数组，实际是 " + type(arr).__name__)
        out = []
        for item in arr:
            if "where" in node and not _match(item, node["where"]):
                continue
            out.append(_eval_node(node["item"], item, code, depth + 1, counter))
        return out
    if op == "object":
        return {f["name"]: _eval_node(f["node"], root, code, depth + 1, counter) for f in node["fields"]}
    if op == "count":
        found, val = _walk(root, node["path"])
        if not found:
            _err(code, "投射失败：count 路径缺失 " + node["path"])
        if "where" in node:
            if not isinstance(val, list):
                _err(code, "投射失败：count+where 需要数组，实际 " + node["path"] + " 是 " + type(val).__name__)
            return sum(1 for item in val if _match(item, node["where"]))
        if isinstance(val, (list, dict, str)):
            return len(val)
        _err(code, "投射失败：count 需要数组/对象/字符串，实际 " + node["path"] + " 是 " + type(val).__name__)
    _err(code, "投射失败：projection 含未知 op " + repr(op))


def _project(projection: dict, input_value: Any, code: str) -> dict:
    counter = [0]
    out: dict[str, Any] = {}
    for f in projection["fields"]:
        out[f["name"]] = _eval_node(f["node"], input_value, code, 1, counter)
    try:
        raw = canonical_bytes(out)
    except CanonicalError as exc:
        _err(code, "投射输出不可 canonical：" + str(exc))
    if len(raw) > MAX_OUTPUT_BYTES:
        _err(code, "投射输出超过 " + str(MAX_OUTPUT_BYTES) + " 字节")
    return out


def _check_output(schema: dict, value: Any, bad, ctx: str) -> None:
    from jsonschema import Draft202012Validator

    errs = sorted(Draft202012Validator(schema).iter_errors(value), key=lambda e: list(e.absolute_path))
    if errs:
        e = errs[0]
        p = "/" + "/".join(str(x) for x in e.absolute_path)
        bad(ctx + " 不符合 output_schema：" + p + "：" + str(e.message)[:240], "output_schema")


# --------------------------------------------------------------------------- manifest validation
def _validate_manifest(manifest: Any, *, stored: bool) -> dict:
    code = "NF-FPK-003" if stored else "NF-FPK-001"
    prefix = "已安装形态包被篡改或损坏：" if stored else "形态包校验失败："
    bad = _bad(code, prefix)
    if not isinstance(manifest, dict):
        bad("manifest 顶层必须是 JSON 对象")
    path, msg = _first_error(_own_validator(OWN_SCHEMAS["manifest"][0]), manifest)
    if msg:
        bad("manifest 不符合 nf-form-pack/1 closed schema：" + (path or "$") + "：" + msg, path or None)
    declared = manifest.get("pack_digest")
    computed = _body_digest(manifest)
    if declared is not None and declared != computed:
        _err("NF-FPK-003",
             prefix + "manifest.pack_digest 与内容复算不符（被篡改或未重签）：declared=" + str(declared)
             + " computed=" + computed, path="pack_digest")
    kind = manifest["form_kind"]
    if kind in RESERVED_KINDS:
        bad("form_kind " + repr(kind) + " 是核心保留形态名（source/long/card/qa），禁止覆盖", "form_kind")
    core_min = manifest.get("core_min")
    if core_min is not None:
        if _parse_semver(core_min) is None:
            bad("core_min 不是合法 semver：" + repr(core_min), "core_min")
        if _semver_cmp(core_min, CORE_VERSION) > 0:
            bad("core_min=" + core_min + " 高于当前支持的 " + CORE_VERSION + "（不兼容，拒绝）", "core_min")
    _check_output_schema(manifest["output_schema"], bad)
    _check_projection(manifest["projection"], bad)
    _template_parts(manifest["preview"]["template"], bad, "preview.template")

    samples = manifest["samples"]
    seen: set[str] = set()
    sample_results: list[dict] = []
    projection = manifest["projection"]
    schema = manifest["output_schema"]
    for s in samples:
        sid = s["id"]
        if sid in seen:
            bad("样例 id 重复：" + sid, "samples")
        seen.add(sid)
        inp = s["input"]
        exp = s["expected_output"]
        exp_d = digest(exp)
        try:
            actual = _project(projection, inp, code)
        except AppError as exc:
            bad("样例 " + sid + " 投射失败：" + str(exc.message), "samples/" + sid)
        if not _json_equal(actual, exp):
            bad("样例 " + sid + " 投射结果与 expected_output 不一致（actual_digest=" + digest(actual)
                + "，expected_output_digest=" + exp_d + "）", "samples/" + sid)
        if "expected_digest" in s and s["expected_digest"] != exp_d:
            bad("样例 " + sid + " expected_digest 与 expected_output 复算不符（declared="
                + s["expected_digest"] + "，computed=" + exp_d + "）", "samples/" + sid)
        _check_output(schema, actual, bad, "样例 " + sid + " 输出")
        sample_results.append({
            "id": sid, "actual_digest": digest(actual), "expected_digest": exp_d, "schema_valid": True,
        })
    return {
        "pack_id": manifest["id"],
        "name": manifest["name"],
        "version": manifest["version"],
        "form_kind": kind,
        "publisher": manifest["publisher"],
        "description": manifest["description"],
        "pack_digest": computed,
        "samples": sample_results,
        "manifest": manifest,
    }


# --------------------------------------------------------------------------- source loading
def _load_source_manifest(pack_path: Any) -> dict:
    if not isinstance(pack_path, str) or not pack_path.strip():
        _err("NF-FPK-001", "缺少形态包路径（PACK_DIR 或 manifest.json）", path="pack")
    p = Path(pack_path).expanduser()
    if p.is_dir():
        p = p / "manifest.json"
    if not p.exists():
        _err("NF-FPK-002", "形态包不存在或缺少 manifest.json：" + str(p), path=str(pack_path))
    if not p.is_file():
        _err("NF-FPK-002", "形态包路径不是普通文件：" + str(p), path=str(pack_path))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-FPK-002", "形态包 manifest 读取失败：" + str(exc)[:160], path=str(pack_path))
    if len(raw) > MAX_SOURCE_BYTES:
        _err("NF-FPK-001", "manifest 超过 " + str(MAX_SOURCE_BYTES) + " 字节上限", path=str(pack_path))
    try:
        manifest = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err("NF-FPK-001", "manifest 不是合法 JSON（禁 BOM/重复键/浮点/坏语法）：" + str(exc)[:200],
             path=str(pack_path))
    return manifest


def _load_input_json(input_path: Any) -> dict:
    if not isinstance(input_path, str) or not input_path.strip():
        _err("NF-FPK-001", "缺少输入文件路径（或 - 表示 stdin）", path="input")
    if input_path == "-":
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    else:
        p = Path(input_path).expanduser()
        if not p.is_file():
            _err("NF-FPK-002", "输入文件不存在：" + str(p), path=str(input_path))
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-FPK-002", "输入文件读取失败：" + str(exc)[:160], path=str(input_path))
    if len(raw) > MAX_INPUT_BYTES:
        _err("NF-FPK-001", "输入超过 " + str(MAX_INPUT_BYTES) + " 字节上限", path=str(input_path))
    try:
        value = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err("NF-FPK-001", "输入不是合法 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:200], path=str(input_path))
    if not isinstance(value, dict):
        _err("NF-FPK-001", "输入顶层必须是 JSON 对象", path=str(input_path))
    return value


def _select_input(manifest: dict, *, sample: Any, input_path: Any):
    if sample is not None and input_path is not None:
        _err("NF-FPK-001", "--sample 与 --input 互斥，只能给一个")
    if sample is not None:
        for s in manifest["samples"]:
            if s["id"] == sample:
                return "sample", s["id"], copy.deepcopy(s["input"])
        _err("NF-FPK-002", "样例不存在：" + repr(sample) + "（可用：" + ", ".join(s["id"] for s in manifest["samples"]) + "）",
             path="sample")
    if input_path is not None:
        return "input", None, _load_input_json(input_path)
    s = manifest["samples"][0]
    return "sample", s["id"], copy.deepcopy(s["input"])


def _project_payload(manifest: dict, info: dict, input_value: dict, *, source_kind: str, sample_id: Any,
                     code: str) -> dict:
    output = _project(manifest["projection"], input_value, code)
    bad = _bad(code, "形态包校验失败：")
    _check_output(manifest["output_schema"], output, bad, "投射输出")
    text = _render_template(manifest["preview"]["template"], output, code)
    return {
        "pack_id": info["pack_id"], "name": manifest["name"], "version": info["version"],
        "form_kind": info["form_kind"], "pack_digest": info["pack_digest"],
        "source": {"kind": source_kind, "sample_id": sample_id},
        "input": input_value, "output": output, "output_digest": digest(output),
        "preview": {"title": manifest["preview"]["title"], "text": text},
    }


# --------------------------------------------------------------------------- public read-only: validate / preview
def validate(pack_path: str) -> dict:
    manifest = _load_source_manifest(pack_path)
    info = _validate_manifest(manifest, stored=False)
    res = {
        "schema": VALIDATION_SCHEMA, "valid": True,
        "pack_id": info["pack_id"], "name": manifest["name"], "version": info["version"],
        "form_kind": info["form_kind"], "pack_digest": info["pack_digest"],
        "sample_count": len(info["samples"]), "samples": info["samples"],
        "checks": list(VALIDATION_CHECKS),
    }
    return _sealed(res, "validation_digest")


def preview(pack_path: str, *, sample: str | None = None, input_path: str | None = None) -> dict:
    manifest = _load_source_manifest(pack_path)
    info = _validate_manifest(manifest, stored=False)
    source_kind, sample_id, input_value = _select_input(manifest, sample=sample, input_path=input_path)
    payload = _project_payload(manifest, info, input_value, source_kind=source_kind, sample_id=sample_id,
                               code="NF-FPK-001")
    res = {"schema": PREVIEW_SCHEMA, **payload}
    return _sealed(res, "preview_digest")


# --------------------------------------------------------------------------- store: installed records & registry
def _check_own_or_tamper(key: str, obj: Any, rel: str) -> None:
    file_name, label = OWN_SCHEMAS[key]
    path, msg = _first_error(_own_validator(file_name), obj)
    if msg:
        _tamper(rel + " 不符合 " + label + " closed schema：" + (path or "$") + "：" + msg, rel)


def _load_installed_record(path: Path, rootp: Path) -> dict:
    rel = _rel(path, rootp)
    if path.is_symlink() or not path.is_file():
        _tamper("已安装记录缺失或不是普通文件：" + rel, rel)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _tamper(rel + " 读取失败：" + str(exc)[:160], rel)
    try:
        record = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper(rel + " 不是合法 JSON（重复键/浮点/坏语法）：" + str(exc)[:160], rel)
    _check_own_or_tamper("installed", record, rel)
    body = {k: v for k, v in record.items() if k != "record_digest"}
    if digest(body) != record["record_digest"]:
        _tamper(rel + " 的 record_digest 复算不符（已安装记录被改而未重签）", rel)
    expected = record["pack_id"] + "@" + record["version"] + ".json"
    if path.name != expected:
        _tamper(rel + " 文件名与记录 pack_id@version 不一致（应为 " + expected + "）", rel)
    info = _validate_manifest(record["manifest"], stored=True)
    for key in ("pack_id", "version", "form_kind", "pack_digest"):
        if record[key] != info[key]:
            _tamper(rel + " 的 " + key + " 与 manifest 不一致", rel)
    if record["manifest"].get("pack_digest") != info["pack_digest"]:
        _tamper(rel + " 的 manifest 缺少或不符 pack_digest", rel)
    return record


def _check_store_layout(rootp: Path) -> None:
    store = rootp / STORE_DIR
    if store.is_symlink():
        _tamper(STORE_DIR + " 不能是符号链接", STORE_DIR)
    if not store.exists():
        return
    if not store.is_dir():
        _tamper(STORE_DIR + " 不是目录", STORE_DIR)
    for child in sorted(store.iterdir()):
        if child.name not in ("installed", "enabled.json"):
            _tamper(STORE_DIR + "/ 出现未知条目：" + child.name + "（closed store）", STORE_DIR + "/" + child.name)
    inst = store / "installed"
    if inst.is_symlink():
        _tamper(INSTALLED_DIR + " 不能是符号链接", INSTALLED_DIR)
    if inst.exists() and not inst.is_dir():
        _tamper(INSTALLED_DIR + " 不是目录", INSTALLED_DIR)
    if inst.is_dir():
        for p in sorted(inst.iterdir()):
            if p.is_symlink() or not p.is_file() or not INSTALLED_FILE_RE.fullmatch(p.name):
                _tamper(INSTALLED_DIR + "/ 出现未知条目：" + p.name + "（closed store，只允许 <pack_id>@<version>.json）",
                        INSTALLED_DIR + "/" + p.name)


def _iter_installed(rootp: Path) -> list[dict]:
    store = rootp / STORE_DIR
    if store.is_symlink():
        _tamper(STORE_DIR + " 不能是符号链接", STORE_DIR)
    if not store.exists():
        return []
    if not store.is_dir():
        _tamper(STORE_DIR + " 不是目录", STORE_DIR)
    for child in sorted(store.iterdir()):
        if child.name not in ("installed", "enabled.json"):
            _tamper(STORE_DIR + "/ 出现未知条目：" + child.name + "（closed store）", STORE_DIR + "/" + child.name)
    inst = store / "installed"
    if inst.is_symlink():
        _tamper(INSTALLED_DIR + " 不能是符号链接", INSTALLED_DIR)
    if not inst.exists():
        return []
    if not inst.is_dir():
        _tamper(INSTALLED_DIR + " 不是目录", INSTALLED_DIR)
    records: list[dict] = []
    for p in sorted(inst.iterdir()):
        if p.is_symlink() or not p.is_file() or not p.name.endswith(".json"):
            _tamper(INSTALLED_DIR + "/ 出现未知条目：" + p.name + "（closed store，只允许 <pack_id>@<version>.json）",
                    INSTALLED_DIR + "/" + p.name)
        records.append(_load_installed_record(p, rootp))
    return records


def _read_registry(rootp: Path) -> tuple[list[dict], str]:
    _check_store_layout(rootp)
    store = rootp / STORE_DIR
    if store.is_symlink():
        _tamper(STORE_DIR + " 不能是符号链接", STORE_DIR)
    p = rootp / ENABLED_REL
    if not p.exists() and not p.is_symlink():
        return [], _enabled_digest([])
    if p.is_symlink() or not p.is_file():
        _tamper("enabled 注册表不是普通文件：" + ENABLED_REL, ENABLED_REL)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _tamper(ENABLED_REL + " 读取失败：" + str(exc)[:160], ENABLED_REL)
    try:
        reg = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper(ENABLED_REL + " 不是合法 JSON：" + str(exc)[:160], ENABLED_REL)
    _check_own_or_tamper("enabled", reg, ENABLED_REL)
    entries = reg["enabled"]
    if _enabled_digest(entries) != reg["enabled_digest"]:
        _tamper(ENABLED_REL + " 的 enabled_digest 复算不符（注册表被改而未重签）", ENABLED_REL)
    keys: set[tuple[str, str]] = set()
    kinds: set[str] = set()
    for e in entries:
        key = (e["pack_id"], e["version"])
        if key in keys:
            _tamper(ENABLED_REL + " 中 pack 重复启用：" + e["pack_id"] + "@" + e["version"], ENABLED_REL)
        keys.add(key)
        if e["form_kind"] in kinds:
            _tamper(ENABLED_REL + " 中 form_kind 重复启用：" + e["form_kind"], ENABLED_REL)
        kinds.add(e["form_kind"])
    return entries, reg["enabled_digest"]


def _ensure_store_dir(rootp: Path, d: Path) -> None:
    if d.is_symlink():
        _tamper(_rel(d, rootp) + " 不能是符号链接", _rel(d, rootp))
    if d.exists() and not d.is_dir():
        _tamper(_rel(d, rootp) + " 不是目录", _rel(d, rootp))
    d.mkdir(parents=True, exist_ok=True)
    if d.is_symlink() or not d.is_dir():
        _tamper(_rel(d, rootp) + " 不是目录", _rel(d, rootp))


def _write_registry(rootp: Path, entries: list[dict]) -> str:
    store = rootp / STORE_DIR
    if store.is_symlink():
        _tamper(STORE_DIR + " 不能是符号链接", STORE_DIR)
    if store.exists() and not store.is_dir():
        _tamper(STORE_DIR + " 不是目录", STORE_DIR)
    _ensure_store_dir(rootp, store)
    reg = {"schema": ENABLED_SCHEMA, "enabled": entries, "enabled_digest": _enabled_digest(entries)}
    _atomic_write(rootp / ENABLED_REL, canonical_bytes(reg) + b"\n")
    return reg["enabled_digest"]


def _resolve_installed(records: list[dict], pack_id: Any, version: Any) -> dict:
    if not isinstance(pack_id, str) or not pack_id.strip():
        _err("NF-FPK-001", "缺少 PACK_ID（nf form-pack list 查看已安装形态包）", path="pack_id")
    if version is not None:
        for r in records:
            if r["pack_id"] == pack_id and r["version"] == version:
                return r
        _err("NF-FPK-002", "未安装形态包 " + pack_id + "@" + str(version) + "；用 nf form-pack list 查看已安装",
             path="pack_id")
    matches = [r for r in records if r["pack_id"] == pack_id]
    if not matches:
        _err("NF-FPK-002", "未安装形态包 " + pack_id + "；用 nf form-pack list 查看已安装", path="pack_id")
    if len(matches) > 1:
        _err("NF-FPK-001", "形态包 " + pack_id + " 已安装多个版本（"
             + ", ".join(r["version"] for r in matches) + "），请用 --version 指定", path="version")
    return matches[0]


# --------------------------------------------------------------------------- public write: install / enable / disable
def _normalize_at(at: Any) -> str:
    if at is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-FPK-001", "--at 必须是 ISO8601 时间（如 2026-12-19T12:00:00Z）", path="at")
    try:
        datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        _err("NF-FPK-001", "--at 不是合法 ISO8601 时间：" + repr(at), path="at")
    return at


def _install_result(record: dict, idempotent: bool) -> dict:
    res = {
        "schema": INSTALL_SCHEMA, "action": "install", "installed": True, "idempotent": idempotent,
        "pack_id": record["pack_id"], "version": record["version"], "form_kind": record["form_kind"],
        "pack_digest": record["pack_digest"], "installed_at": record["installed_at"],
        "path": INSTALLED_DIR + "/" + record["pack_id"] + "@" + record["version"] + ".json",
        "record_digest": record["record_digest"],
    }
    return _sealed(res, "install_digest")


def install(rootp: Path, pack_path: str, *, confirm: bool = False, at: str | None = None) -> dict:
    if not confirm:
        _err("NF-FPK-004", "install 写入形态库需要显式 --confirm（缺省零写）", path="confirm")
    manifest = _load_source_manifest(pack_path)
    info = _validate_manifest(manifest, stored=False)
    stamp = _normalize_at(at)
    store = rootp / STORE_DIR
    inst = store / "installed"
    if store.is_symlink() or inst.is_symlink():
        _tamper("form-packs 或 form-packs/installed 不能是符号链接", STORE_DIR)
    if store.exists() and not store.is_dir():
        _tamper(STORE_DIR + " 不是目录", STORE_DIR)
    if inst.exists() and not inst.is_dir():
        _tamper(INSTALLED_DIR + " 不是目录", INSTALLED_DIR)
    path = inst / (info["pack_id"] + "@" + info["version"] + ".json")
    if path.exists() or path.is_symlink():
        existing = _load_installed_record(path, rootp)
        if existing["pack_digest"] == info["pack_digest"]:
            return _install_result(existing, True)
        _err("NF-FPK-005",
             "版本冲突：" + info["pack_id"] + "@" + info["version"] + " 已安装且 pack_digest 不同（已装 "
             + existing["pack_digest"] + "，新包 " + info["pack_digest"] + "）；拒绝覆盖，零写",
             path=INSTALLED_DIR + "/" + path.name)
    stored_manifest = copy.deepcopy(manifest)
    stored_manifest["pack_digest"] = info["pack_digest"]
    record: dict[str, Any] = {
        "schema": INSTALLED_SCHEMA, "pack_id": info["pack_id"], "version": info["version"],
        "form_kind": info["form_kind"], "pack_digest": info["pack_digest"], "installed_at": stamp,
        "manifest": stored_manifest,
    }
    record["record_digest"] = digest(record)
    _ensure_store_dir(rootp, store)
    _ensure_store_dir(rootp, inst)
    _atomic_write(path, canonical_bytes(record) + b"\n")
    return _install_result(record, False)


def _operation_result(action: str, changed: bool, rec: dict, enabled: bool, enabled_digest: str) -> dict:
    res = {
        "schema": OPERATION_SCHEMA, "action": action, "changed": changed,
        "pack_id": rec["pack_id"], "version": rec["version"], "form_kind": rec["form_kind"],
        "pack_digest": rec["pack_digest"], "enabled": enabled,
        "enabled_path": ENABLED_REL, "enabled_digest": enabled_digest,
    }
    return _sealed(res, "operation_digest")


def enable(rootp: Path, pack_id: str, version: str | None = None) -> dict:
    records = _iter_installed(rootp)
    rec = _resolve_installed(records, pack_id, version)
    entries, current = _read_registry(rootp)
    key = (rec["pack_id"], rec["version"])
    if any((e["pack_id"], e["version"]) == key for e in entries):
        return _operation_result("enable", False, rec, True, current)
    conflict = next((e for e in entries if e["form_kind"] == rec["form_kind"]), None)
    if conflict is not None:
        _err("NF-FPK-005",
             "启用冲突：form_kind " + rec["form_kind"] + " 已由 " + conflict["pack_id"] + "@" + conflict["version"]
             + " 启用；先 nf form-pack disable " + conflict["pack_id"] + " --version " + conflict["version"]
             + " 再 enable，零写", path="enabled")
    entry = {"pack_id": rec["pack_id"], "version": rec["version"], "form_kind": rec["form_kind"],
             "pack_digest": rec["pack_digest"]}
    new_entries = sorted(entries + [entry], key=lambda e: (e["form_kind"], e["pack_id"], e["version"]))
    new_digest = _write_registry(rootp, new_entries)
    return _operation_result("enable", True, rec, True, new_digest)


def disable(rootp: Path, pack_id: str, version: str | None = None) -> dict:
    records = _iter_installed(rootp)
    rec = _resolve_installed(records, pack_id, version)
    entries, current = _read_registry(rootp)
    remain = [e for e in entries if not (e["pack_id"] == rec["pack_id"] and e["version"] == rec["version"])]
    if len(remain) == len(entries):
        return _operation_result("disable", False, rec, False, current)
    new_digest = _write_registry(rootp, remain)
    return _operation_result("disable", True, rec, False, new_digest)


# --------------------------------------------------------------------------- public read-only: list / show / project / verify
def _library(rootp: Path) -> tuple[dict, int]:
    records = _iter_installed(rootp)
    entries, _ = _read_registry(rootp)
    by_key = {(r["pack_id"], r["version"]): r for r in records}
    for e in entries:
        r = by_key.get((e["pack_id"], e["version"]))
        if r is None:
            _tamper("enabled 注册表引用了未安装的形态包：" + e["pack_id"] + "@" + e["version"], ENABLED_REL)
        if r["pack_digest"] != e["pack_digest"] or r["form_kind"] != e["form_kind"]:
            _tamper("enabled 注册表条目与已安装记录 digest/form_kind 不一致：" + e["pack_id"] + "@" + e["version"],
                    ENABLED_REL)
    enabled_keys = {(e["pack_id"], e["version"]) for e in entries}
    packs = []
    checked = 0
    for r in sorted(records, key=lambda x: (x["pack_id"], x["version"])):
        manifest = r["manifest"]
        checked += len(manifest["samples"])
        packs.append({
            "pack_id": r["pack_id"], "name": manifest["name"], "version": r["version"],
            "form_kind": r["form_kind"], "publisher": manifest["publisher"],
            "pack_digest": r["pack_digest"], "installed_at": r["installed_at"],
            "sample_count": len(manifest["samples"]),
            "enabled": (r["pack_id"], r["version"]) in enabled_keys,
        })
    res = {
        "schema": LIBRARY_SCHEMA, "packs": packs, "enabled": [dict(e) for e in entries],
        "counts": {"installed": len(packs), "enabled": len(entries)},
    }
    return _sealed(res, "library_digest"), checked


def list_library(rootp: Path) -> dict:
    res, _ = _library(rootp)
    return res


def show(rootp: Path, pack_id: str, version: str | None = None) -> dict:
    records = _iter_installed(rootp)
    rec = _resolve_installed(records, pack_id, version)
    entries, _ = _read_registry(rootp)
    enabled = any(e["pack_id"] == rec["pack_id"] and e["version"] == rec["version"] for e in entries)
    manifest = rec["manifest"]
    res = {
        "schema": SHOW_SCHEMA, "pack_id": rec["pack_id"], "version": rec["version"],
        "form_kind": rec["form_kind"], "name": manifest["name"], "publisher": manifest["publisher"],
        "pack_digest": rec["pack_digest"], "installed_at": rec["installed_at"],
        "record_digest": rec["record_digest"], "enabled": enabled,
        "sample_count": len(manifest["samples"]), "manifest": manifest,
    }
    return _sealed(res, "show_digest")


def project(rootp: Path, kind: str, *, sample: str | None = None, input_path: str | None = None) -> dict:
    if not isinstance(kind, str) or not kind.strip():
        _err("NF-FPK-001", "project 需要 --kind <form_kind>（用 nf form-pack list 查看已启用形态）", path="kind")
    if sample is not None and input_path is not None:
        _err("NF-FPK-001", "--sample 与 --input 互斥，只能给一个")
    entries, _ = _read_registry(rootp)
    matches = [e for e in entries if e["form_kind"] == kind]
    if not matches:
        _err("NF-FPK-006",
             "form_kind " + repr(kind) + " 未启用或不存在：先 nf form-pack enable <PACK_ID> [--version V]，"
             "再用 nf form-pack list 确认已启用；零写", path="kind")
    e = matches[0]
    rec = _load_installed_record(rootp / INSTALLED_DIR / (e["pack_id"] + "@" + e["version"] + ".json"), rootp)
    if rec["pack_digest"] != e["pack_digest"] or rec["form_kind"] != e["form_kind"]:
        _tamper("enabled 注册表与已安装形态包 digest/form_kind 不一致：" + e["pack_id"] + "@" + e["version"],
                ENABLED_REL)
    manifest = rec["manifest"]
    info = _validate_manifest(manifest, stored=True)
    source_kind, sample_id, input_value = _select_input(manifest, sample=sample, input_path=input_path)
    payload = _project_payload(manifest, info, input_value, source_kind=source_kind, sample_id=sample_id,
                               code="NF-FPK-001")
    res = {"schema": PROJECTION_SCHEMA, **payload}
    return _sealed(res, "projection_digest")


def verify(rootp: Path) -> dict:
    try:
        lib, checked = _library(rootp)
    except AppError as exc:
        report: dict[str, Any] = {
            "schema": VERIFY_SCHEMA, "verified": False,
            "counts": {"installed": 0, "enabled": 0, "checked_samples": 0},
            "checks": [], "packs": [],
            "issues": [{"kind": "tamper", "path": exc.path, "message": str(exc.message)}],
        }
        _sealed(report, "verify_digest")
        _err("NF-FPK-003", "形态库 verify 失败：" + str(exc.message), result=report, path=exc.path)
    packs = [{
        "pack_id": p["pack_id"], "version": p["version"], "form_kind": p["form_kind"],
        "pack_digest": p["pack_digest"], "enabled": p["enabled"],
    } for p in lib["packs"]]
    res = {
        "schema": VERIFY_SCHEMA, "verified": True,
        "counts": {"installed": lib["counts"]["installed"], "enabled": lib["counts"]["enabled"],
                   "checked_samples": checked},
        "checks": list(VERIFY_CHECKS), "packs": packs, "issues": [],
    }
    return _sealed(res, "verify_digest")
