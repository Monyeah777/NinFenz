"""V6-64 适配器契约引擎（nf-adapter-package/1）。

纯 Python 声明式适配器包：manifest 里只有 JSON Schema + 受限安全 transform 原语
（csv_to_records / records_to_csv / rename_keys / select_keys / identity），
不执行任意代码、不起子进程。运行时从 <root>/adapters/<id>/package.json 发现、
校验、执行、报告失败位置；新增一种格式只需放入/安装一个适配器包，不改核心代码。

契约方向（codec 对偶）：
- import: input_schema → transform.import → output_schema
- export: output_schema → transform.export → input_schema
  （input_schema 描述外部线格式，output_schema 描述规范数据模型；both 才做 round_trip）
- round_trip: import → export → import，末态与首态 canonical_equal 或按 compare_fields 的 semantic_equal
"""
from __future__ import annotations

import copy
import csv
import io
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from . import compat
from .canonical import CanonicalError, canonical_text, digest, digest_excluding

PACKAGE_SCHEMA = "nf-adapter-package/1"
RUN_SCHEMA = "nf-adapter-run/1"
TEST_REPORT_SCHEMA = "nf-adapter-test-report/1"
VERIFY_SCHEMA = "nf-adapter-verify/1"
LIST_SCHEMA = "nf-adapter-list/1"
SHOW_SCHEMA = "nf-adapter-show/1"
ADD_SCHEMA = "nf-adapter-add/1"
REMOVE_SCHEMA = "nf-adapter-remove/1"

CONTRACT_VERSION = "1.0.0"
SUPPORTED_CONTRACT_RANGE = ">=1.0.0 <2.0.0"
DIRECTIONS = ("import", "export", "both")
OPS = ("csv_to_records", "records_to_csv", "rename_keys", "select_keys", "identity")
TOP_KEYS = ("schema", "id", "format", "direction", "contract_version", "description",
            "input_schema", "output_schema", "transform", "examples", "round_trip", "adapter_digest")
MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_INPUT_BYTES = 4 * 1024 * 1024
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_FORMAT_RE = re.compile(r"^[a-z0-9][a-z0-9_.+-]*$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class AdapterError(Exception):
    """适配器域失败：错误码 + 消息 + 位置(path) + 修复建议(fix)。CLI 层转 AppError。"""

    def __init__(self, code: str, message: str, path: str = "$", fix: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.fix = fix or "按 nf adapter --help 与 app/schema/adapters/nf-adapter-package.schema.json 修正适配器包"


# --------------------------------------------------------------------------- 基础工具

def _jp(parts: Any) -> str:
    out = "$"
    for part in parts:
        if isinstance(part, int):
            out += "[%d]" % part
        else:
            out += "." + str(part)
    return out


def _rooted(base: str, rel: str) -> str:
    return base if rel == "$" else base + rel[1:]


def _closed(obj: Any, allowed: set[str] | tuple[str, ...], path: str, what: str, code: str = "NF-ADP-001") -> None:
    if not isinstance(obj, dict):
        raise AdapterError(code, "%s 必须是 JSON 对象" % what, path, "按 schema 写成对象（闭合字段）")
    extra = sorted(set(obj) - set(allowed))
    if extra:
        raise AdapterError(code, "%s 含未知字段：%s" % (what, ", ".join(extra)), path + "." + extra[0],
                           "删除未知字段（闭合 schema: additionalProperties=false）")


def _schema_errors(schema: dict, value: Any) -> list[dict]:
    from jsonschema import Draft202012Validator  # 延迟导入：adapter --help 不为校验付出启动成本

    out: list[dict] = []
    for e in Draft202012Validator(schema).iter_errors(value):
        parts = list(e.absolute_path)
        if e.validator == "required" and isinstance(e.instance, dict) and isinstance(e.validator_value, list):
            missing = [k for k in e.validator_value if k not in e.instance]
            if missing:
                parts = parts + [missing[0]]
        out.append({"parts": parts, "path": _jp(parts), "message": e.message, "validator": e.validator})
    out.sort(key=lambda x: (x["path"], x["message"]))
    return out


def _canon_text(value: Any) -> str:
    try:
        return canonical_text(value)
    except CanonicalError:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _first_diff(a: Any, b: Any, path: str = "$") -> dict | None:
    """canonical 值比较；返回首个不同位置 {path, expected, actual} 或 None。"""
    if type(a) is not type(b):
        return {"path": path, "expected": b, "actual": a}
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            sub = path + "." + str(key)
            if key not in a or key not in b:
                return {"path": sub, "expected": b.get(key), "actual": a.get(key)}
            d = _first_diff(a[key], b[key], sub)
            if d is not None:
                return d
        return None
    if isinstance(a, list):
        for i in range(min(len(a), len(b))):
            d = _first_diff(a[i], b[i], path + "[%d]" % i)
            if d is not None:
                return d
        if len(a) != len(b):
            return {"path": path + "[%d]" % min(len(a), len(b)), "expected": b, "actual": a}
        return None
    if a != b:
        return {"path": path, "expected": b, "actual": a}
    return None


def _clamp(text: Any, limit: int = 160) -> str:
    s = text if isinstance(text, str) else _canon_text(text)
    return s if len(s) <= limit else s[: limit - 3] + "..."


# --------------------------------------------------------------------------- manifest 校验

def compute_adapter_digest(doc: dict) -> str:
    """adapter_digest = sha256(canonical(包去掉 adapter_digest))。"""
    return digest_excluding(doc, ["adapter_digest"])


def _check_json_schema(schema: Any, path: str, name: str) -> None:
    from jsonschema import Draft202012Validator, SchemaError

    if not isinstance(schema, dict):
        raise AdapterError("NF-ADP-001", "%s 必须是 JSON Schema 对象（不能为空）" % name, path,
                           "写 Draft 2020-12 JSON Schema，如 {\"type\":\"string\",\"minLength\":1}")
    if not schema:
        raise AdapterError("NF-ADP-001", "%s 是空 schema：契约不能没有约束" % name, path,
                           "至少声明 type/required/properties 之一；禁止空 schema")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise AdapterError("NF-ADP-001", "%s 不是合法的 Draft 2020-12 JSON Schema：%s" % (name, exc.message),
                           path, "按 JSON Schema 2020-12 修正 %s" % name) from exc


def _check_columns(columns: Any, path: str) -> None:
    if not isinstance(columns, list) or not columns:
        raise AdapterError("NF-ADP-005", "columns 必须是非空字符串数组", path, "写成 [\"id\",\"name\"]")
    seen: set[str] = set()
    for i, col in enumerate(columns):
        if not isinstance(col, str) or not col.strip():
            raise AdapterError("NF-ADP-005", "columns[%d] 必须是非空字符串" % i, "%s[%d]" % (path, i), "列名不能为空")
        if col in seen:
            raise AdapterError("NF-ADP-005", "columns 重复：%s" % col, "%s[%d]" % (path, i), "列名必须唯一")
        seen.add(col)


def _check_delimiter(value: Any, path: str) -> None:
    if not isinstance(value, str) or len(value) != 1 or value in "\r\n\"":
        raise AdapterError("NF-ADP-005", "delimiter 必须是单个非换行/非引号字符", path, "例：\",\" 或 \";\"")


def _validate_op(spec: Any, path: str) -> dict:
    if not isinstance(spec, dict):
        raise AdapterError("NF-ADP-005", "transform.%s 必须是对象 {op:...}" % path.split(".")[-1], path, "写 {\"op\":\"csv_to_records\",...}")
    op = spec.get("op")
    if not isinstance(op, str) or op not in OPS:
        raise AdapterError("NF-ADP-005", "未知 transform op：%r（仅允许安全原语：%s）" % (op, ", ".join(OPS)),
                           path + ".op", "只使用白名单原语 %s；不支持任意代码/表达式/命令" % ", ".join(OPS))
    norm: dict = {"op": op}
    if op == "csv_to_records":
        _closed(spec, {"op", "delimiter", "columns", "header", "types"}, path, "csv_to_records", code="NF-ADP-005")
        delim = spec.get("delimiter", ",")
        _check_delimiter(delim, path + ".delimiter")
        _check_columns(spec.get("columns"), path + ".columns")
        header = spec.get("header", True)
        if not isinstance(header, bool):
            raise AdapterError("NF-ADP-005", "csv_to_records.header 必须是布尔", path + ".header", "true=首行是列名；false=无表头")
        types = spec.get("types", {})
        if not isinstance(types, dict):
            raise AdapterError("NF-ADP-005", "csv_to_records.types 必须是对象（列名→类型）", path + ".types", "类型仅 string/integer/boolean")
        cols = set(spec["columns"])
        for col, typ in types.items():
            if col not in cols:
                raise AdapterError("NF-ADP-005", "types.%s 不是 columns 里的列" % col, path + ".types." + str(col), "types 的键必须是 columns 中的列名")
            if typ not in ("string", "integer", "boolean"):
                raise AdapterError("NF-ADP-005", "types.%s 类型 %r 不受支持" % (col, typ), path + ".types." + str(col), "仅支持 string/integer/boolean（canonical 禁浮点）")
        norm.update({"delimiter": delim, "columns": list(spec["columns"]), "header": header, "types": dict(types)})
    elif op == "records_to_csv":
        _closed(spec, {"op", "delimiter", "columns", "include_header"}, path, "records_to_csv", code="NF-ADP-005")
        delim = spec.get("delimiter", ",")
        _check_delimiter(delim, path + ".delimiter")
        _check_columns(spec.get("columns"), path + ".columns")
        include_header = spec.get("include_header", True)
        if not isinstance(include_header, bool):
            raise AdapterError("NF-ADP-005", "records_to_csv.include_header 必须是布尔", path + ".include_header", "true/false")
        norm.update({"delimiter": delim, "columns": list(spec["columns"]), "include_header": include_header})
    elif op == "rename_keys":
        _closed(spec, {"op", "map"}, path, "rename_keys", code="NF-ADP-005")
        mapping = spec.get("map")
        if not isinstance(mapping, dict) or not mapping:
            raise AdapterError("NF-ADP-005", "rename_keys.map 必须是非空对象（旧键→新键）", path + ".map", "写成 {\"old\":\"new\"}")
        targets: set[str] = set()
        for old, new in mapping.items():
            if not isinstance(old, str) or not old or not isinstance(new, str) or not new:
                raise AdapterError("NF-ADP-005", "rename_keys.map 的键值必须是非空字符串", path + ".map", "旧键与新键都要非空")
            if new in targets:
                raise AdapterError("NF-ADP-005", "rename_keys.map 的新键重复：%s" % new, path + ".map." + old, "多个旧键不能映射到同一新键")
            targets.add(new)
        norm.update({"map": dict(mapping)})
    elif op == "select_keys":
        _closed(spec, {"op", "keys"}, path, "select_keys", code="NF-ADP-005")
        keys = spec.get("keys")
        if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not k for k in keys) or len(set(keys)) != len(keys):
            raise AdapterError("NF-ADP-005", "select_keys.keys 必须是非空、唯一、非空字符串数组", path + ".keys", "写成 [\"id\",\"name\"]")
        norm.update({"keys": list(keys)})
    else:
        _closed(spec, {"op"}, path, "identity", code="NF-ADP-005")
    return norm


def validate_package(doc: Any, *, verify_digest: bool = True) -> dict:
    """校验 nf-adapter-package/1；返回归一化后的 manifest（transform 补默认值）。失败抛 AdapterError。"""
    if not isinstance(doc, dict):
        raise AdapterError("NF-ADP-001", "适配器包顶层必须是 JSON 对象", "$", "按 app/schema/adapters/nf-adapter-package.schema.json 书写")
    _closed(doc, TOP_KEYS, "$", "适配器包")
    if "schema" not in doc:
        raise AdapterError("NF-ADP-001", "缺 schema 字段", "$.schema", "写 \"schema\":\"nf-adapter-package/1\"")
    if doc["schema"] != PACKAGE_SCHEMA:
        if isinstance(doc["schema"], str) and doc["schema"].startswith("nf-adapter-package/"):
            raise AdapterError("NF-ADP-003", "适配器包 schema 版本不受支持：%s（本运行时只支持 %s）" % (doc["schema"], PACKAGE_SCHEMA),
                               "$.schema", "使用 nf-adapter-package/1 的适配器包，或升级运行时")
        raise AdapterError("NF-ADP-001", "schema 必须是 %s，实际 %r" % (PACKAGE_SCHEMA, doc["schema"]), "$.schema",
                           "写 \"schema\":\"nf-adapter-package/1\"")
    for key in ("id", "format", "direction", "contract_version", "input_schema", "output_schema",
                "transform", "examples", "round_trip", "adapter_digest"):
        if key not in doc:
            raise AdapterError("NF-ADP-001", "缺必填字段 %s" % key, "$." + key, "按 schema 补齐 %s（闭合契约，不能缺）" % key)
    aid = doc["id"]
    if not isinstance(aid, str) or not _ID_RE.match(aid):
        raise AdapterError("NF-ADP-001", "id 必须匹配 ^[a-z0-9][a-z0-9_.-]*$，实际 %r" % (aid,), "$.id", "例：csv_rows（小写字母/数字/_.-；不允许路径分隔符）")
    if not isinstance(doc["format"], str) or not _FORMAT_RE.match(doc["format"]):
        raise AdapterError("NF-ADP-001", "format 必须匹配 ^[a-z0-9][a-z0-9_.+-]*$，实际 %r" % (doc["format"],), "$.format", "例：csv / xlsx-rows")
    if doc["direction"] not in DIRECTIONS:
        raise AdapterError("NF-ADP-001", "direction 必须是 import|export|both，实际 %r" % (doc["direction"],), "$.direction", "写 import、export 或 both")
    if "description" in doc and (not isinstance(doc["description"], str) or not doc["description"].strip()):
        raise AdapterError("NF-ADP-001", "description 必须是非空字符串", "$.description", "写可读说明，或删掉该可选字段")
    try:
        cv = compat.parse_semver(doc["contract_version"], "$.contract_version")
    except compat.CompatError as exc:
        raise AdapterError("NF-ADP-001", "contract_version 非法：%s" % exc.message, "$.contract_version", "写成语义化版本 MAJOR.MINOR.PATCH，如 1.0.0") from exc
    if not compat.satisfies(cv, SUPPORTED_CONTRACT_RANGE):
        raise AdapterError("NF-ADP-003", "适配器契约版本 %s 不受本运行时支持（支持范围 %s）" % (doc["contract_version"], SUPPORTED_CONTRACT_RANGE),
                           "$.contract_version", "把 contract_version 改成满足 %s 的版本，或换匹配的运行时" % SUPPORTED_CONTRACT_RANGE)
    _check_json_schema(doc["input_schema"], "$.input_schema", "input_schema")
    _check_json_schema(doc["output_schema"], "$.output_schema", "output_schema")
    direction = doc["direction"]
    needed = ("import", "export") if direction == "both" else (direction,)
    transform = doc["transform"]
    _closed(transform, needed, "$.transform", "transform", code="NF-ADP-005")
    norm_transform: dict = {}
    for d in needed:
        if d not in transform:
            raise AdapterError("NF-ADP-005", "direction=%s 需要 transform.%s" % (direction, d), "$.transform." + d,
                               "为每个声明的方向写安全原语，如 {\"op\":\"identity\"}")
        norm_transform[d] = _validate_op(transform[d], "$.transform." + d)
    if not isinstance(doc["adapter_digest"], str) or not _HEX64.match(doc["adapter_digest"]):
        raise AdapterError("NF-ADP-001", "adapter_digest 必须是 64 位小写十六进制 sha256", "$.adapter_digest", "重算 adapter_digest = sha256(canonical(包去掉 adapter_digest))")
    if verify_digest:
        try:
            expected = compute_adapter_digest(doc)
        except CanonicalError as exc:
            raise AdapterError("NF-ADP-001", "适配器包无法 canonical 序列化：%s" % exc, "$", "去掉浮点数（canonical 只允许整数）") from exc
        if expected != doc["adapter_digest"]:
            raise AdapterError("NF-ADP-002", "adapter_digest 与包内容不一致：期望 %s，实际 %s（包被改动或摘要过期）" % (expected, doc["adapter_digest"]),
                               "$.adapter_digest", "恢复包原内容；或重算 adapter_digest = sha256(canonical(包去掉 adapter_digest))")
    examples = doc["examples"]
    if not isinstance(examples, list) or not examples:
        raise AdapterError("NF-ADP-001", "examples 必须是非空数组（每个样例 {name,direction,input,output}）", "$.examples", "至少给一个样例")
    names: set[str] = set()
    norm_examples: list[dict] = []
    for i, ex in enumerate(examples):
        p = "$.examples[%d]" % i
        _closed(ex, {"name", "direction", "input", "output"}, p, "example")
        name = ex.get("name")
        if not isinstance(name, str) or not name.strip():
            raise AdapterError("NF-ADP-001", "example.name 必须是非空字符串", p + ".name", "给每个样例唯一名字，如 basic")
        if name in names:
            raise AdapterError("NF-ADP-001", "example.name 重复：%s" % name, p + ".name", "样例名必须唯一")
        names.add(name)
        d = ex.get("direction")
        if d not in ("import", "export"):
            raise AdapterError("NF-ADP-001", "example.direction 必须是 import|export，实际 %r" % (d,), p + ".direction", "写 import 或 export")
        if direction != "both" and d != direction:
            raise AdapterError("NF-ADP-001", "适配器 direction=%s 不支持 %s 样例" % (direction, d), p + ".direction", "样例方向必须被适配器 direction 覆盖")
        if "input" not in ex or "output" not in ex:
            raise AdapterError("NF-ADP-001", "example 缺 input 或 output", p, "每个样例必须同时给 input 与 output")
        norm_examples.append({"name": name, "direction": d, "input": ex["input"], "output": ex["output"]})
    rt = doc["round_trip"]
    if rt is None:
        if direction == "both":
            raise AdapterError("NF-ADP-001", "direction=both 必须有 round_trip 断言（不能为 null）", "$.round_trip", "写 {\"assert\":\"canonical_equal\"} 或 {\"assert\":\"semantic_equal\",\"compare_fields\":[...]}")
        norm_rt = None
    else:
        _closed(rt, {"assert", "compare_fields"}, "$.round_trip", "round_trip")
        if rt.get("assert") == "canonical_equal":
            if "compare_fields" in rt:
                raise AdapterError("NF-ADP-001", "canonical_equal 不接受 compare_fields", "$.round_trip.compare_fields", "删掉 compare_fields，或用 semantic_equal")
            norm_rt = {"assert": "canonical_equal"}
        elif rt.get("assert") == "semantic_equal":
            fields = rt.get("compare_fields")
            if not isinstance(fields, list) or not fields or any(not isinstance(f, str) or not f for f in fields) or len(set(fields)) != len(fields):
                raise AdapterError("NF-ADP-001", "semantic_equal 需要非空、唯一、字符串数组 compare_fields", "$.round_trip.compare_fields", "例：\"compare_fields\":[\"id\",\"name\"]")
            norm_rt = {"assert": "semantic_equal", "compare_fields": list(fields)}
        else:
            raise AdapterError("NF-ADP-001", "round_trip.assert 只能是 canonical_equal|semantic_equal，实际 %r" % (rt.get("assert"),), "$.round_trip.assert", "写 canonical_equal 或 semantic_equal")
    # 样例的声明输入/输出也必须满足对应方向的 schema（把坏样例挡在安装前）
    for i, ex in enumerate(norm_examples):
        d = ex["direction"]
        if d == "import":
            in_schema, out_schema = doc["input_schema"], doc["output_schema"]
        else:
            in_schema, out_schema = doc["output_schema"], doc["input_schema"]
        for field, schema in (("input", in_schema), ("output", out_schema)):
            errs = _schema_errors(schema, ex[field])
            if errs:
                first = errs[0]
                raise AdapterError("NF-ADP-001", "样例 %s 的 %s 不符合 schema：%s" % (ex["name"], field, first["message"]),
                                   "$.examples[%d].%s%s" % (i, field, "" if first["path"] == "$" else first["path"][1:]),
                                   "让样例 %s.%s 满足对应 schema（共 %d 处，首处 %s）" % (ex["name"], field, len(errs), first["path"]))
    norm = dict(doc)
    norm["transform"] = norm_transform
    norm["examples"] = norm_examples
    norm["round_trip"] = norm_rt
    return norm


# --------------------------------------------------------------------------- transform 原语

def _coerce(raw: str, typ: str, path: str) -> Any:
    if typ == "string":
        return raw
    if typ == "integer":
        if not re.match(r"^-?(0|[1-9][0-9]*)$", raw):
            raise AdapterError("NF-ADP-007", "列值 %r 不能按 integer 解析" % raw, path, "修正该列，或把 types 里该列改成 string")
        return int(raw)
    if raw == "true":
        return True
    if raw == "false":
        return False
    raise AdapterError("NF-ADP-007", "列值 %r 不能按 boolean 解析（只接受 true/false）" % raw, path, "修正该列，或把 types 里该列改成 string")


def _cell_text(value: Any, path: str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return value
    raise AdapterError("NF-ADP-007", "CSV 单元格只接受 string/integer/boolean，实际 %s" % type(value).__name__, path,
                       "去掉 null/数组/对象，或在 transform 前用 select_keys/rename_keys 规整")


def apply_transform(spec: dict, value: Any, base_path: str = "$.input") -> Any:
    """执行一个已校验的安全原语；确定性、无 IO、无动态代码、无子进程。"""
    op = spec.get("op")
    if op == "identity":
        return copy.deepcopy(value)
    if op == "csv_to_records":
        if not isinstance(value, str):
            raise AdapterError("NF-ADP-007", "csv_to_records 需要字符串输入，实际 %s" % type(value).__name__, base_path, "把 CSV 文本作为 JSON 字符串传入")
        cols = spec["columns"]
        try:
            rows = list(csv.reader(io.StringIO(value), delimiter=spec["delimiter"]))
        except csv.Error as exc:
            raise AdapterError("NF-ADP-007", "CSV 解析失败：%s" % exc, base_path, "检查分隔符/引号转义") from exc
        rows = [r for r in rows if r]
        if spec["header"]:
            if not rows:
                raise AdapterError("NF-ADP-007", "CSV 缺表头行（columns=%s）" % ",".join(cols), base_path, "首行写列名，或把 header 设为 false")
            if rows[0] != cols:
                raise AdapterError("NF-ADP-007", "CSV 表头 %r 与 columns %r 不一致" % (rows[0], cols), base_path + "[0]",
                                   "首行写成 %r（分隔符 %r）" % (spec["delimiter"].join(cols), spec["delimiter"]))
            rows = rows[1:]
        out: list[dict] = []
        for i, row in enumerate(rows):
            if len(row) != len(cols):
                raise AdapterError("NF-ADP-007", "CSV 数据第 %d 行有 %d 列，期望 %d 列" % (i + 1, len(row), len(cols)),
                                   "%s[%d]" % (base_path, i), "修正该行列数（注意引号转义），或调整 csv_to_records.columns")
            rec: dict = {}
            for col, raw in zip(cols, row):
                rec[col] = _coerce(raw, spec["types"].get(col, "string"), "%s[%d].%s" % (base_path, i, col))
            out.append(rec)
        return out
    if op == "records_to_csv":
        if not isinstance(value, list):
            raise AdapterError("NF-ADP-007", "records_to_csv 需要对象数组输入，实际 %s" % type(value).__name__, base_path, "传入记录数组")
        cols = spec["columns"]
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=spec["delimiter"], lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        if spec["include_header"]:
            writer.writerow(cols)
        for i, rec in enumerate(value):
            p = "%s[%d]" % (base_path, i)
            if not isinstance(rec, dict):
                raise AdapterError("NF-ADP-007", "记录必须是对象，实际 %s" % type(rec).__name__, p, "每条记录写成 {列名: 值}")
            row = []
            for col in cols:
                if col not in rec:
                    raise AdapterError("NF-ADP-007", "记录缺列 %s（records_to_csv.columns）" % col, p + "." + col,
                                       "给该记录补 %s，或从 records_to_csv.columns 删掉该列" % col)
                row.append(_cell_text(rec[col], p + "." + col))
            writer.writerow(row)
        return buf.getvalue()
    if op == "rename_keys":
        if not isinstance(value, dict):
            raise AdapterError("NF-ADP-007", "rename_keys 需要对象输入，实际 %s" % type(value).__name__, base_path, "传入 JSON 对象")
        out_obj = dict(value)
        for old, new in spec["map"].items():
            if old not in out_obj or old == new:
                continue
            if new in out_obj:
                raise AdapterError("NF-ADP-007", "rename_keys 目标键 %s 已存在（源 %s）" % (new, old), base_path + "." + new,
                                   "改用不冲突的新键，或先用 select_keys 去掉旧键")
            out_obj[new] = out_obj.pop(old)
        return out_obj
    if op == "select_keys":
        if not isinstance(value, dict):
            raise AdapterError("NF-ADP-007", "select_keys 需要对象输入，实际 %s" % type(value).__name__, base_path, "传入 JSON 对象")
        return {k: copy.deepcopy(value[k]) for k in spec["keys"] if k in value}
    raise AdapterError("NF-ADP-005", "未知 transform op：%r" % (op,), base_path, "仅允许安全原语：%s" % ", ".join(OPS))


# --------------------------------------------------------------------------- store / 读取

def _read_json(path: Path, what: str, missing_code: str = "NF-ADP-004") -> Any:
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise AdapterError(missing_code, "%s 不存在：%s" % (what, path), "$", "确认路径；适配器包放 <root>/adapters/<id>/package.json") from exc
    except OSError as exc:
        raise AdapterError("NF-ADP-012", "%s 不可读：%s（%s）" % (what, path, exc), "$", "确认路径与读权限") from exc
    if len(raw) > MAX_PACKAGE_BYTES:
        raise AdapterError("NF-ADP-012", "%s 超过大小上限 %d 字节" % (what, MAX_PACKAGE_BYTES), "$", "精简适配器包（schema/样例）")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AdapterError("NF-ADP-012", "%s 不是 UTF-8：%s" % (what, exc), "$", "以 UTF-8 保存 JSON") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AdapterError("NF-ADP-012", "%s 不是合法 JSON：%s（第 %d 行第 %d 列）" % (what, exc.msg, exc.lineno, exc.colno), "$",
                           "修正 JSON 语法后重试") from exc


def _check_id(aid: Any) -> str:
    if not isinstance(aid, str) or not _ID_RE.match(aid):
        raise AdapterError("NF-ADP-004", "非法 adapter id：%r" % (aid,), "$.id", "id 只允许 ^[a-z0-9][a-z0-9_.-]*$（不允许路径分隔符/..）；先 nf adapter list")
    return aid


def adapters_dir(root: Path) -> Path:
    return root / "adapters"


def package_path(root: Path, aid: str) -> Path:
    _check_id(aid)
    return adapters_dir(root) / aid / "package.json"


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def load_package(root: Path, aid: str, *, verify_digest: bool = True) -> tuple[dict, dict, Path]:
    root = root.resolve()
    path = package_path(root, aid)
    if not path.is_file():
        raise AdapterError("NF-ADP-004", "未找到 adapter id=%s（%s）" % (aid, path), "$.id",
                           "nf adapter list --root <root> 查看可用 id；或 nf adapter add --from <目录或zip> --root <root> --confirm")
    doc = _read_json(path, "适配器包")
    norm = validate_package(doc, verify_digest=verify_digest)
    return doc, norm, path


# --------------------------------------------------------------------------- 只读命令用

def list_packages(root: Path) -> dict:
    root = root.resolve()
    adir = adapters_dir(root)
    entries: list[dict] = []
    if adir.is_dir():
        for child in sorted(adir.iterdir(), key=lambda p: p.name):
            if not child.is_dir():
                continue
            pj = child / "package.json"
            rel = _rel(pj, root)
            try:
                doc, norm, _ = load_package(root, child.name)
                entries.append({"id": norm["id"], "dir": child.name, "valid": True, "path": rel,
                                "format": norm["format"], "direction": norm["direction"],
                                "contract_version": norm["contract_version"], "adapter_digest": norm["adapter_digest"],
                                "examples": len(norm["examples"]), "disabled": False})
            except AdapterError as exc:
                entries.append({"id": child.name, "dir": child.name, "valid": False, "path": rel,
                                "disabled": False, "error": {"code": exc.code, "message": exc.message, "path": exc.path, "fix": exc.fix}})
    body = {"schema": LIST_SCHEMA, "root": str(root), "count": len(entries),
            "valid_count": sum(1 for e in entries if e["valid"]),
            "invalid_count": sum(1 for e in entries if not e["valid"]), "adapters": entries}
    body["list_digest"] = digest_excluding(body, ["list_digest"])
    return body


def show_package(root: Path, aid: str) -> dict:
    root = root.resolve()
    doc, norm, path = load_package(root, aid)
    body = {"schema": SHOW_SCHEMA, "path": _rel(path, root), "adapter": doc,
            "adapter_digest": doc["adapter_digest"],
            "contract": {"actual": doc["contract_version"], "runtime": CONTRACT_VERSION, "supported": SUPPORTED_CONTRACT_RANGE}}
    body["show_digest"] = digest_excluding(body, ["show_digest"])
    return body


def verify_package(root: Path, aid: str) -> dict:
    doc, norm, path = load_package(root, aid)
    checks = [{"id": "manifest", "ok": True, "detail": "id=%s format=%s direction=%s" % (doc["id"], doc["format"], doc["direction"])},
              {"id": "digest", "ok": True, "detail": "adapter_digest 与 canonical 内容一致"},
              {"id": "contract", "ok": True, "detail": "contract_version=%s 满足 %s" % (doc["contract_version"], SUPPORTED_CONTRACT_RANGE)},
              {"id": "input_schema", "ok": True, "detail": "Draft 2020-12 JSON Schema 合法且非空"},
              {"id": "output_schema", "ok": True, "detail": "Draft 2020-12 JSON Schema 合法且非空"}]
    for d, spec in norm["transform"].items():
        checks.append({"id": "transform:" + d, "ok": True, "detail": "op=" + spec["op"] + "（白名单安全原语）"})
    checks.append({"id": "examples", "ok": True, "detail": "%d 个样例输入/输出均满足对应 schema" % len(norm["examples"])})
    if norm["round_trip"] is not None:
        rt = norm["round_trip"]
        checks.append({"id": "round_trip", "ok": True, "detail": rt["assert"] + ((" compare_fields=" + ",".join(rt.get("compare_fields", []))) if rt["assert"] == "semantic_equal" else "")})
    body = {"schema": VERIFY_SCHEMA, "ok": True, "adapter_id": doc["id"], "adapter_digest": doc["adapter_digest"],
            "path": _rel(path, root), "contract_version": doc["contract_version"], "checks": checks}
    body["verify_digest"] = digest_excluding(body, ["verify_digest"])
    return body


# --------------------------------------------------------------------------- run

def run_adapter(root: Path, aid: str, direction: str, input_value: Any) -> dict:
    if direction not in ("import", "export"):
        raise AdapterError("NF-ADP-011", "direction 必须是 import|export，实际 %r" % (direction,), "$.direction", "run 时 direction 只能写 import 或 export")
    doc, norm, _ = load_package(root, aid)
    if doc["direction"] not in ("both", direction):
        raise AdapterError("NF-ADP-011", "适配器 %s 的 direction=%s，不支持 %s" % (aid, doc["direction"], direction), "$.direction",
                           "换成被支持的方向，或给适配器包声明 direction=both 并提供对应 transform")
    if direction == "import":
        in_schema, out_schema, in_label, out_label = doc["input_schema"], doc["output_schema"], "input_schema", "output_schema"
    else:
        in_schema, out_schema, in_label, out_label = doc["output_schema"], doc["input_schema"], "output_schema", "input_schema"
    errs = _schema_errors(in_schema, input_value)
    if errs:
        first = errs[0]
        more = ("；其余 %d 处：%s" % (len(errs) - 1, ", ".join(e["path"] for e in errs[1:4]))) if len(errs) > 1 else ""
        raise AdapterError("NF-ADP-006", "输入不符合 %s：%s%s" % (in_label, first["message"], more), first["path"],
                           "按适配器 %s 的 %s 修正输入（首错位置 %s）" % (aid, in_label, first["path"]))
    try:
        out = apply_transform(norm["transform"][direction], input_value, "$.input")
    except AdapterError:
        raise
    except Exception as exc:  # 原语实现不允许任意异常穿出成 traceback
        raise AdapterError("NF-ADP-007", "transform.%s 执行失败：%s: %s" % (direction, type(exc).__name__, exc), "$.input",
                           "检查输入形状是否满足该 transform 的前置条件") from exc
    errs = _schema_errors(out_schema, out)
    if errs:
        first = errs[0]
        more = ("；其余 %d 处：%s" % (len(errs) - 1, ", ".join(e["path"] for e in errs[1:4]))) if len(errs) > 1 else ""
        raise AdapterError("NF-ADP-008", "适配器输出不符合 %s：%s%s" % (out_label, first["message"], more), first["path"],
                           "修正 transform.%s 使其产出满足 %s 的数据（首错位置 %s：%s）" % (direction, out_label, first["path"], first["message"]))
    try:
        input_digest = digest(input_value)
        output_digest = digest(out)
    except CanonicalError as exc:
        raise AdapterError("NF-ADP-012", "输入/输出无法 canonical 摘要：%s" % exc, "$", "canonical 只允许整数/字符串/布尔/数组/对象，禁止浮点") from exc
    body = {"schema": RUN_SCHEMA, "ok": True, "adapter_id": doc["id"], "format": doc["format"], "direction": direction,
            "contract_version": doc["contract_version"], "adapter_digest": doc["adapter_digest"],
            "input_digest": input_digest, "output": out, "output_digest": output_digest}
    body["run_digest"] = digest_excluding(body, ["run_digest"])
    return body


# --------------------------------------------------------------------------- test

def _issue(check_id: str, ex: dict, index: int, stage: str, path: str, reason: str, fix: str) -> dict:
    return {"check_id": check_id, "example": ex["name"], "index": index, "stage": stage,
            "path": path, "reason": reason, "fix": fix}


def _project(value: Any, fields: list[str]) -> Any:
    if isinstance(value, list):
        return [_project(v, fields) for v in value]
    if isinstance(value, dict):
        return {k: value[k] for k in fields if k in value}
    return value


def test_adapter(root: Path, aid: str) -> dict:
    """跑 examples（schema + transform + 期望输出比对）与 round_trip；返回 nf-adapter-test-report/1。"""
    doc, norm, _ = load_package(root, aid)
    checks: list[dict] = []
    issues: list[dict] = []
    examples = norm["examples"]
    for idx, ex in enumerate(examples):
        name = ex["name"]
        d = ex["direction"]
        cid = "example:" + name
        if d == "import":
            in_schema, out_schema, in_label, out_label = doc["input_schema"], doc["output_schema"], "input_schema", "output_schema"
        else:
            in_schema, out_schema, in_label, out_label = doc["output_schema"], doc["input_schema"], "output_schema", "input_schema"
        in_base = "$.examples[%d].input" % idx
        out_base = "$.examples[%d].output" % idx
        before = len(issues)
        errs = _schema_errors(in_schema, ex["input"])
        if errs:
            first = errs[0]
            issues.append(_issue(cid, ex, idx, "input_schema", _rooted(in_base, first["path"]),
                                 "样例 input 不符合 %s：%s" % (in_label, first["message"]),
                                 "修正样例 %s.input 使其满足 %s（首错 %s）" % (name, in_label, first["path"])))
        else:
            try:
                actual = apply_transform(norm["transform"][d], ex["input"], in_base)
            except AdapterError as exc:
                issues.append(_issue(cid, ex, idx, "transform", exc.path, "transform.%s 执行失败：%s" % (d, exc.message), exc.fix))
            else:
                errs = _schema_errors(out_schema, actual)
                if errs:
                    first = errs[0]
                    issues.append(_issue(cid, ex, idx, "output_schema", _rooted(out_base, first["path"]),
                                         "transform.%s 的输出不符合 %s：%s" % (d, out_label, first["message"]),
                                         "修正 transform.%s 或 %s（首错 %s：%s）" % (d, out_label, first["path"], first["message"])))
                else:
                    diff = _first_diff(actual, ex["output"])
                    if diff is not None:
                        issues.append(_issue(cid, ex, idx, "output_mismatch", _rooted(out_base, diff["path"]),
                                             "样例期望输出与 transform.%s 实际输出不一致（%s）：期望 %s，实际 %s" % (d, diff["path"], _clamp(diff["expected"]), _clamp(diff["actual"])),
                                             "让 transform.%s 产出样例 %s.output，或修正样例的期望输出后重算 adapter_digest" % (d, name)))
        checks.append({"id": cid, "kind": "example", "example": name, "index": idx, "ok": len(issues) == before})
    rt = norm["round_trip"]
    round_trips = 0
    if doc["direction"] == "both" and rt is not None:
        for idx, ex in enumerate(examples):
            name = ex["name"]
            d = ex["direction"]
            other = "export" if d == "import" else "import"
            cid = "round_trip:" + name
            before = len(issues)
            round_trips += 1
            b1 = "$.round_trip[%d].import" % idx
            b2 = "$.round_trip[%d].export" % idx
            b3 = "$.round_trip[%d].reimport" % idx
            try:
                step1 = apply_transform(norm["transform"][d], ex["input"], b1)
                step2 = apply_transform(norm["transform"][other], step1, b2)
                step3 = apply_transform(norm["transform"][d], step2, b3)
            except AdapterError as exc:
                issues.append(_issue(cid, ex, idx, "round_trip", exc.path, "round_trip 在 transform 处中断：%s" % exc.message, exc.fix))
            else:
                rt_out_schema = doc["output_schema"] if d == "import" else doc["input_schema"]
                errs = _schema_errors(rt_out_schema, step3)
                if errs:
                    first = errs[0]
                    issues.append(_issue(cid, ex, idx, "round_trip", _rooted("$.round_trip[%d]" % idx, first["path"]),
                                         "round_trip 末态不符合 schema：%s" % first["message"],
                                         "让 transform.%s 与 transform.%s 互逆，使往返末态满足 schema" % (d, other)))
                else:
                    if rt["assert"] == "semantic_equal":
                        fields = rt["compare_fields"]
                        diff = _first_diff(_project(step3, fields), _project(step1, fields))
                    else:
                        diff = _first_diff(step3, step1)
                    if diff is not None:
                        issues.append(_issue(cid, ex, idx, "round_trip", _rooted("$.round_trip[%d]" % idx, diff["path"]),
                                             "round_trip(%s→%s→%s) 末态与首态不等价（%s）：期望 %s，实际 %s" % (d, other, d, diff["path"], _clamp(diff["expected"]), _clamp(diff["actual"])),
                                             "让 transform.import 与 transform.export 互逆，或调整 round_trip.%s" % (rt["assert"] + ("/compare_fields" if rt["assert"] == "semantic_equal" else ""))))
            checks.append({"id": cid, "kind": "round_trip", "example": name, "index": idx, "ok": len(issues) == before})
    passed = sum(1 for c in checks if c["ok"])
    report = {"schema": TEST_REPORT_SCHEMA, "ok": False, "adapter_id": doc["id"], "adapter_digest": doc["adapter_digest"],
              "contract_version": doc["contract_version"], "examples_checked": len(examples),
              "round_trips_checked": round_trips, "checks_count": len(checks), "passed": passed,
              "failed": len(checks) - passed, "issues": issues, "checks": checks}
    report["ok"] = len(issues) == 0 and len(checks) > 0
    report["report_digest"] = digest_excluding(report, ["report_digest"])
    return report


# --------------------------------------------------------------------------- add / remove

def _read_source_package(source: Path) -> dict:
    """--from 支持目录（含 package.json）或 zip（根 package.json / 唯一 <dir>/package.json）。"""
    source = Path(source)
    if source.is_dir():
        pj = source / "package.json"
        if not pj.is_file():
            raise AdapterError("NF-ADP-004", "来源目录缺 package.json：%s" % source, "$", "给含 package.json 的适配器包目录，或 .zip")
        return _read_json(pj, "适配器包")
    if source.is_file() and source.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(source) as zf:
                names = [n for n in zf.namelist() if n == "package.json" or (n.count("/") == 1 and n.endswith("/package.json"))]
                if len(names) != 1:
                    raise AdapterError("NF-ADP-001", "zip 适配器包必须恰有一个根 package.json（或 <dir>/package.json），实际 %d 个" % len(names), "$",
                                       "重新打包：package.json 放 zip 根目录（或唯一一层目录内），不要嵌套/多个")
                info = zf.getinfo(names[0])
                if info.file_size > MAX_PACKAGE_BYTES:
                    raise AdapterError("NF-ADP-012", "zip 内 package.json 超过大小上限 %d 字节" % MAX_PACKAGE_BYTES, "$", "精简适配器包")
                raw = zf.read(info)
        except zipfile.BadZipFile as exc:
            raise AdapterError("NF-ADP-012", "不是合法 zip：%s" % source, "$", "重新打包为 zip 或用目录 --from") from exc
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError("NF-ADP-012", "zip 内 package.json 不是合法 UTF-8 JSON：%s" % exc, "$", "修正 JSON 后重新打包") from exc
    if source.is_file():
        return _read_json(source, "适配器包清单")
    raise AdapterError("NF-ADP-004", "来源不存在：%s" % source, "$", "给适配器包目录（含 package.json）、package.json 或 .zip")


def add_adapter(root: Path, source: Path) -> dict:
    """校验来源包（含 test 全过）后安装到 <root>/adapters/<id>/package.json。调用方负责 --confirm 闸。"""
    root = root.resolve()
    doc = _read_source_package(source)
    norm = validate_package(doc)
    # 安装前必须通过全部 examples 与 round_trip，坏适配器不落盘
    dest_dir = adapters_dir(root) / norm["id"]
    dest = dest_dir / "package.json"
    if dest.is_file():
        try:
            existing = _read_json(dest, "已安装适配器包")
        except AdapterError:
            existing = None
        if isinstance(existing, dict) and existing.get("adapter_digest") == doc["adapter_digest"]:
            body = {"schema": ADD_SCHEMA, "adapter_id": norm["id"], "adapter_digest": doc["adapter_digest"],
                    "path": _rel(dest, root), "added": False, "already": True}
            body["add_digest"] = digest_excluding(body, ["add_digest"])
            return body
        raise AdapterError("NF-ADP-010", "已安装 adapter id=%s 但内容摘要不同（已装不可静默覆盖）" % norm["id"], "$.id",
                           "先 nf adapter remove --id %s --root <root> --confirm，再 add；或换一个 adapter id" % norm["id"])
    # 试运行：直接对来源 doc 跑 test（不依赖 dest 已存在）
    report = _test_doc(doc, norm)
    if not report["ok"]:
        first = report["issues"][0] if report["issues"] else {}
        raise AdapterError("NF-ADP-009", "适配器 %s 未通过样例/round_trip 测试，拒绝安装（failed=%d/%d；首错 %s：%s）" % (
                           norm["id"], report["failed"], report["checks_count"], first.get("check_id"), first.get("reason")),
                           first.get("path", "$"), "先修适配器包：%s" % first.get("fix", "运行 nf adapter test 查看 issues"))
    dest_dir.mkdir(parents=True, exist_ok=True)
    from .io_utils import write_json_atomic
    write_json_atomic(dest, doc, canonical=True)
    body = {"schema": ADD_SCHEMA, "adapter_id": norm["id"], "adapter_digest": doc["adapter_digest"],
            "path": _rel(dest, root), "added": True, "already": False, "examples_checked": report["examples_checked"],
            "passed": report["passed"], "failed": report["failed"], "report_digest": report["report_digest"]}
    body["add_digest"] = digest_excluding(body, ["add_digest"])
    return body


def _test_doc(doc: dict, norm: dict) -> dict:
    """对已校验 doc（不一定在 store 里）跑与 test_adapter 相同的检查。"""
    import tempfile

    # 复用 test_adapter：写入临时 root 的 adapters/<id>/package.json（仅临时目录，非用户 root）
    with tempfile.TemporaryDirectory(prefix="nf-adapter-test-") as tmp:
        tdir = Path(tmp) / "adapters" / norm["id"]
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "package.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return test_adapter(Path(tmp), norm["id"])


def remove_adapter(root: Path, aid: str) -> dict:
    root = root.resolve()
    _check_id(aid)
    base = adapters_dir(root).resolve()
    target = (base / aid).resolve()
    if target.parent != base:
        raise AdapterError("NF-ADP-004", "拒绝删除 <root>/adapters 之外的路径：%s" % target, "$.id", "只允许删除 <root>/adapters/<id> 目录")
    if not target.is_dir():
        raise AdapterError("NF-ADP-004", "未找到 adapter id=%s（%s）" % (aid, target), "$.id", "nf adapter list --root <root> 查看已安装适配器")
    pj = target / "package.json"
    if not pj.is_file():
        raise AdapterError("NF-ADP-004", "目录 %s 不是适配器包（缺 package.json），拒绝删除" % target, "$.id", "确认 id；只删除 nf adapter add 安装的适配器目录")
    shutil.rmtree(target)
    body = {"schema": REMOVE_SCHEMA, "adapter_id": aid, "removed": True, "path": _rel(target, root)}
    body["remove_digest"] = digest_excluding(body, ["remove_digest"])
    return body
