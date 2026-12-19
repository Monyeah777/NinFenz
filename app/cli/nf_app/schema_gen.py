"""V7-81 声明式 schema 生成器（nf-declarative-schema/1，纯 Python）。

唯一真源 = canonical JSON+LF 的 source schema（JSON Schema Draft 2020-12 子集 + x-form）。
确定性生成四件：types.py / validator.py / form.json / docs.md（另加 manifest.json 钉摘要）。
`generate --write` 写全部；`check`/`verify` 只读重算对比发现漂移/篡改；无时间戳、无随机。
"""
from __future__ import annotations

import hashlib
import json
import keyword
import os
import re
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, loads_strict, sha256_hex
from .errors import AppError

GENERATOR = "nf-declarative-schema/1"
SOURCE_SCHEMA_URL = "https://json-schema.org/draft/2020-12/schema"
SOURCE_SCHEMA_ID = "https://ninfenz.local/schema/schema_gen/nf-declarative-schema-source.schema.json"
MANIFEST_SCHEMA = "nf-schema-gen-manifest/1"
FORM_SCHEMA = "nf-schema-gen-form/1"
PROJECT_SOURCE_NAME = "schema.json"
GENERATED_DIR = "generated"
MANIFEST_NAME = "manifest.json"
ARTIFACT_SPECS = (("types", "types.py"), ("validator", "validator.py"), ("form", "form.json"), ("docs", "docs.md"))
ARTIFACT_KINDS = tuple(kind for kind, _ in ARTIFACT_SPECS)
ARTIFACT_PATHS = tuple(name for _, name in ARTIFACT_SPECS)
EXPECTED_OUT_FILES = frozenset(ARTIFACT_PATHS + (MANIFEST_NAME,))
WIDGETS = ("text", "textarea", "email", "select", "radio", "checkbox", "number")
TYPES = ("string", "integer", "boolean")
KEYWORD_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
ID_RE = re.compile(r"^nf-generated:[a-z][a-z0-9-]{1,47}$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

ROOT_KEYS = {"$schema", "$id", "title", "version", "description", "type", "properties", "required",
             "additionalProperties", "examples"}
ROOT_REQUIRED = ("$schema", "$id", "title", "version", "type", "properties", "additionalProperties", "examples")
PROP_KEYS = {"type", "title", "description", "pattern", "minLength", "maxLength", "minimum", "maximum",
             "enum", "default", "x-form"}
XFORM_KEYS = {"widget", "label", "options", "section", "order"}
CONSTRAINT_KEYS = ("pattern", "minLength", "maxLength", "minimum", "maximum", "enum")


def _err(code: str, message: str, *, path: str | None = None, fix: str | None = None, result: Any = None) -> AppError:
    return AppError(code, message=message, path=path, fix=fix, result=result)


def _bad(message: str, path: str | None = None) -> AppError:
    return _err("NF-SCG-001", message, path=path,
                fix="source schema 必须是 canonical JSON+LF（UTF-8 无 BOM）且只使用受支持的 Draft 2020-12 子集 + x-form；按报错 path 修正后重试")


def marker(digest6: str) -> str:
    return "GENERATED from digest " + digest6 + " DO NOT EDIT"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _pointer(token: Any) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def _canonical_lf(value: Any) -> bytes:
    return canonical_bytes(value) + b"\n"


def _digest_lf(value: Any) -> str:
    return sha256_hex(_canonical_lf(value))


# ------------------------------------------------------------------ source schema subset
def _type_matches(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return _is_int(value)
    return False


def _json_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_int(a) and _is_int(b):
        return a == b
    if type(a) is not type(b):
        return False
    return a == b


def _constraint_error(name: str, value: Any, spec: dict, path: str) -> str | None:
    """返回单条字段值违反约束的消息；通过返回 None。"""
    expected = spec["type"]
    if not _type_matches(value, expected):
        return "字段 %s 必须是 %s" % (name, expected)
    if expected == "string":
        if "minLength" in spec and len(value) < spec["minLength"]:
            return "字段 %s 长度 %d 小于 minLength=%d" % (name, len(value), spec["minLength"])
        if "maxLength" in spec and len(value) > spec["maxLength"]:
            return "字段 %s 长度 %d 大于 maxLength=%d" % (name, len(value), spec["maxLength"])
        if "pattern" in spec and re.search(spec["pattern"], value) is None:
            return "字段 %s 不匹配 pattern=%s" % (name, spec["pattern"])
    if expected == "integer":
        if "minimum" in spec and value < spec["minimum"]:
            return "字段 %s 值 %d 小于 minimum=%d" % (name, value, spec["minimum"])
        if "maximum" in spec and value > spec["maximum"]:
            return "字段 %s 值 %d 大于 maximum=%d" % (name, value, spec["maximum"])
    if "enum" in spec and not any(_json_equal(value, item) for item in spec["enum"]):
        return "字段 %s 的值不在 enum 中" % name
    return None


def validate_instance(schema: dict, value: Any) -> list[dict]:
    """对受支持子集的实例做校验；返回 [{path, keyword, message}]（合法=[]）。"""
    errors: list[dict] = []

    def add(path: str, kw: str, message: str) -> None:
        errors.append({"path": path, "keyword": kw, "message": message})

    if not isinstance(value, dict):
        add("", "type", "值必须是 object")
        return errors
    props = schema["properties"]
    for name in schema.get("required", []):
        if name not in value:
            add("/" + _pointer(name), "required", "缺少必填字段: " + name)
    for name, spec in props.items():
        if name not in value:
            continue
        item = value[name]
        path = "/" + _pointer(name)
        expected = spec["type"]
        if not _type_matches(item, expected):
            add(path, "type", "字段 %s 必须是 %s" % (name, expected))
            continue
        if expected == "string":
            if "minLength" in spec and len(item) < spec["minLength"]:
                add(path, "minLength", "字段 %s 长度 %d 小于 minLength=%d" % (name, len(item), spec["minLength"]))
            if "maxLength" in spec and len(item) > spec["maxLength"]:
                add(path, "maxLength", "字段 %s 长度 %d 大于 maxLength=%d" % (name, len(item), spec["maxLength"]))
            if "pattern" in spec and re.search(spec["pattern"], item) is None:
                add(path, "pattern", "字段 %s 不匹配 pattern=%s" % (name, spec["pattern"]))
        elif expected == "integer":
            if "minimum" in spec and item < spec["minimum"]:
                add(path, "minimum", "字段 %s 值 %d 小于 minimum=%d" % (name, item, spec["minimum"]))
            if "maximum" in spec and item > spec["maximum"]:
                add(path, "maximum", "字段 %s 值 %d 大于 maximum=%d" % (name, item, spec["maximum"]))
        if "enum" in spec and not any(_json_equal(item, choice) for choice in spec["enum"]):
            add(path, "enum", "字段 %s 的值不在 enum 中" % name)
    for name in sorted(value.keys()):
        if name not in props:
            add("/" + _pointer(name), "additionalProperties", "不允许的额外字段: " + str(name))
    return errors


def _validate_xform(name: str, spec: dict, path: str) -> dict:
    prop_type = spec["type"]
    if "x-form" not in spec:
        xform: dict = {}
    else:
        xform = spec["x-form"]
        if not isinstance(xform, dict):
            raise _bad("x-form 必须是对象", path + ".x-form")
        unknown = sorted(set(xform) - XFORM_KEYS)
        if unknown:
            raise _bad("x-form 含不支持的字段 %s" % unknown, path + ".x-form." + unknown[0])
    if "label" in xform and (not isinstance(xform["label"], str) or not xform["label"].strip() or len(xform["label"]) > 80):
        raise _bad("x-form.label 必须是非空字符串且 <=80 字符", path + ".x-form.label")
    if "section" in xform and (not isinstance(xform["section"], str) or not xform["section"].strip() or len(xform["section"]) > 60):
        raise _bad("x-form.section 必须是非空字符串且 <=60 字符", path + ".x-form.section")
    if "order" in xform and (not _is_int(xform["order"]) or xform["order"] < 0 or xform["order"] > 999):
        raise _bad("x-form.order 必须是 0..999 整数", path + ".x-form.order")
    enum = spec.get("enum")
    if "widget" in xform:
        widget = xform["widget"]
        if widget not in WIDGETS:
            raise _bad("x-form.widget 不受支持: %r（允许 %s）" % (widget, list(WIDGETS)), path + ".x-form.widget")
    else:
        if enum is not None:
            widget = "select"
        elif prop_type == "string":
            widget = "text"
        elif prop_type == "integer":
            widget = "number"
        else:
            widget = "checkbox"
    if widget in ("text", "textarea", "email") and prop_type != "string":
        raise _bad("widget=%s 只适用于 string 字段" % widget, path + ".x-form.widget")
    if widget == "number" and prop_type != "integer":
        raise _bad("widget=number 只适用于 integer 字段", path + ".x-form.widget")
    if widget == "checkbox" and prop_type != "boolean":
        raise _bad("widget=checkbox 只适用于 boolean 字段", path + ".x-form.widget")
    if widget in ("select", "radio"):
        if enum is None:
            raise _bad("widget=%s 需要字段声明 enum" % widget, path + ".x-form.widget")
        if prop_type not in ("string", "integer"):
            raise _bad("widget=%s 只适用于 string|integer 的 enum 字段" % widget, path + ".x-form.widget")
    elif enum is not None:
        raise _bad("字段声明 enum 时 widget 必须是 select 或 radio（按源取默认 select）", path + ".x-form.widget")
    options_in = xform.get("options")
    if options_in is not None and widget not in ("select", "radio"):
        raise _bad("x-form.options 仅用于 widget=select|radio 的 enum 字段", path + ".x-form.options")
    labels: dict[str, str] = {}
    if options_in is not None:
        if not isinstance(options_in, list) or not (2 <= len(options_in) <= 64):
            raise _bad("x-form.options 必须是 2..64 项的数组", path + ".x-form.options")
        for i, opt in enumerate(options_in):
            opath = "%s.x-form.options[%d]" % (path, i)
            if not isinstance(opt, dict) or set(opt) != {"value", "label"}:
                raise _bad("option 必须是 {value,label} 且无多余字段", opath)
            val = opt["value"]
            if not isinstance(opt["label"], str) or not opt["label"].strip() or len(opt["label"]) > 80:
                raise _bad("option.label 必须是非空字符串且 <=80 字符", opath + ".label")
            if prop_type == "string" and not isinstance(val, str):
                raise _bad("option.value 必须是 string", opath + ".value")
            if prop_type == "integer" and not _is_int(val):
                raise _bad("option.value 必须是 integer", opath + ".value")
            if not any(_json_equal(val, choice) for choice in enum):
                raise _bad("option.value %r 不在 schema.enum 中" % (val,), opath + ".value")
            key = json.dumps(val, ensure_ascii=False)
            if key in labels:
                raise _bad("option.value 重复: %r" % (val,), opath + ".value")
            labels[key] = opt["label"]
        if len(labels) != len(enum):
            raise _bad("x-form.options 的 value 集合必须与 enum 完全一致（%d != %d）" % (len(labels), len(enum)), path + ".x-form.options")
    options: list[dict] = []
    if enum is not None:
        for choice in enum:
            key = json.dumps(choice, ensure_ascii=False)
            label = labels.get(key, str(choice))
            options.append({"value": choice, "label": label})
    return {"widget": widget, "label": xform.get("label"), "section": xform.get("section"),
            "order": xform.get("order"), "options": options}


def compile_schema(source_obj: Any, *, path: str = "$") -> dict:
    """校验 source schema（closed Draft 2020-12 子集+x-form）并编译为规范模型。非法→NF-SCG-001。"""
    if not isinstance(source_obj, dict):
        raise _bad("source schema 顶层必须是 JSON 对象", path)
    unknown = sorted(set(source_obj) - ROOT_KEYS)
    if unknown:
        raise _bad("source schema 含不支持的关键字: %s" % unknown[0], path + "." + unknown[0])
    missing = [key for key in ROOT_REQUIRED if key not in source_obj]
    if missing:
        raise _bad("source schema 缺少必填关键字: %s" % missing[0], path + "." + missing[0])
    if source_obj["$schema"] != SOURCE_SCHEMA_URL:
        raise _bad("$schema 必须是 " + SOURCE_SCHEMA_URL, path + ".$schema")
    sid = source_obj["$id"]
    if not isinstance(sid, str) or not ID_RE.match(sid):
        raise _bad("$id 必须匹配 nf-generated:<小写 slug>（2..48 字符）", path + ".$id")
    title = source_obj["title"]
    if not isinstance(title, str) or not title.strip() or len(title) > 80:
        raise _bad("title 必须是非空字符串且 <=80 字符", path + ".title")
    version = source_obj["version"]
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise _bad("version 必须是 MAJOR.MINOR.PATCH 三段整数", path + ".version")
    description = source_obj.get("description", "")
    if not isinstance(description, str) or len(description) > 500:
        raise _bad("description 必须是 <=500 字符的字符串", path + ".description")
    if source_obj["type"] != "object":
        raise _bad("只支持顶层 type=object 的 schema", path + ".type")
    if source_obj["additionalProperties"] is not False:
        raise _bad("additionalProperties 必须是 false（closed object）", path + ".additionalProperties")
    props = source_obj["properties"]
    if not isinstance(props, dict) or not (1 <= len(props) <= 64):
        raise _bad("properties 必须是 1..64 个字段的对象", path + ".properties")
    for name in props:
        if not isinstance(name, str) or not KEYWORD_RE.match(name) or keyword.iskeyword(name) or name.startswith("__"):
            raise _bad("字段名必须是合法 Python 标识符且非关键字/双下划线开头: %r" % (name,), path + ".properties." + str(name))
    required = source_obj.get("required", [])
    if not isinstance(required, list):
        raise _bad("required 必须是字符串数组", path + ".required")
    for i, name in enumerate(required):
        if not isinstance(name, str):
            raise _bad("required[%d] 必须是字符串" % i, path + ".required[%d]" % i)
        if name not in props:
            raise _bad("required 引用了不存在的字段: %r" % name, path + ".required[%d]" % i)
    if len(set(required)) != len(required):
        raise _bad("required 含重复字段", path + ".required")
    fields: list[dict] = []
    for index, (name, spec) in enumerate(props.items()):
        fpath = path + ".properties." + name
        if not isinstance(spec, dict):
            raise _bad("字段 %s 的 schema 必须是对象" % name, fpath)
        unknown = sorted(set(spec) - PROP_KEYS)
        if unknown:
            raise _bad("字段 %s 含不支持的关键字: %s" % (name, unknown[0]), fpath + "." + unknown[0])
        if "type" not in spec:
            raise _bad("字段 %s 缺少 type" % name, fpath + ".type")
        ptype = spec["type"]
        if ptype not in TYPES:
            raise _bad("字段 %s 的 type 不受支持: %r（仅 string|integer|boolean）" % (name, ptype), fpath + ".type")
        if "title" in spec and (not isinstance(spec["title"], str) or not spec["title"].strip() or len(spec["title"]) > 80):
            raise _bad("字段 %s 的 title 必须是非空字符串且 <=80 字符" % name, fpath + ".title")
        if "description" in spec and (not isinstance(spec["description"], str) or len(spec["description"]) > 500):
            raise _bad("字段 %s 的 description 必须是 <=500 字符的字符串" % name, fpath + ".description")
        constraints: dict[str, Any] = {}
        if ptype == "string":
            if "minLength" in spec:
                if not _is_int(spec["minLength"]) or spec["minLength"] < 0:
                    raise _bad("minLength 必须是 >=0 的整数", fpath + ".minLength")
                constraints["minLength"] = spec["minLength"]
            if "maxLength" in spec:
                if not _is_int(spec["maxLength"]) or spec["maxLength"] < 1:
                    raise _bad("maxLength 必须是 >=1 的整数", fpath + ".maxLength")
                constraints["maxLength"] = spec["maxLength"]
            if "minLength" in constraints and "maxLength" in constraints and constraints["minLength"] > constraints["maxLength"]:
                raise _bad("minLength 不能大于 maxLength", fpath + ".minLength")
            if "pattern" in spec:
                if not isinstance(spec["pattern"], str) or not (1 <= len(spec["pattern"]) <= 300):
                    raise _bad("pattern 必须是 1..300 字符的字符串", fpath + ".pattern")
                try:
                    re.compile(spec["pattern"])
                except re.error as exc:
                    raise _bad("pattern 不是合法正则: %s" % exc, fpath + ".pattern")
                constraints["pattern"] = spec["pattern"]
        else:
            for bad_key in ("pattern", "minLength", "maxLength"):
                if bad_key in spec:
                    raise _bad("关键字 %s 仅适用于 string 字段（当前 type=%s）" % (bad_key, ptype), fpath + "." + bad_key)
        if ptype == "integer":
            if "minimum" in spec:
                if not _is_int(spec["minimum"]):
                    raise _bad("minimum 必须是整数", fpath + ".minimum")
                constraints["minimum"] = spec["minimum"]
            if "maximum" in spec:
                if not _is_int(spec["maximum"]):
                    raise _bad("maximum 必须是整数", fpath + ".maximum")
                constraints["maximum"] = spec["maximum"]
            if "minimum" in constraints and "maximum" in constraints and constraints["minimum"] > constraints["maximum"]:
                raise _bad("minimum 不能大于 maximum", fpath + ".minimum")
        else:
            for bad_key in ("minimum", "maximum"):
                if bad_key in spec:
                    raise _bad("关键字 %s 仅适用于 integer 字段（当前 type=%s）" % (bad_key, ptype), fpath + "." + bad_key)
        if "enum" in spec:
            enum = spec["enum"]
            if ptype not in ("string", "integer"):
                raise _bad("enum 仅支持 string|integer 字段", fpath + ".enum")
            if not isinstance(enum, list) or not (2 <= len(enum) <= 64):
                raise _bad("enum 必须是 2..64 项的数组", fpath + ".enum")
            for i, item in enumerate(enum):
                if not _type_matches(item, ptype):
                    raise _bad("enum[%d] 类型必须与字段 type=%s 一致" % (i, ptype), fpath + ".enum[%d]" % i)
            if len({json.dumps(x, ensure_ascii=False) for x in enum}) != len(enum):
                raise _bad("enum 含重复值", fpath + ".enum")
            for i, item in enumerate(enum):
                cmsg = _constraint_error(name, item, {"type": ptype, **{k: v for k, v in constraints.items() if k != "enum"}}, fpath)
                if cmsg is not None:
                    raise _bad("enum[%d] 与字段约束不自洽: %s" % (i, cmsg), fpath + ".enum[%d]" % i)
            constraints["enum"] = list(enum)
        xform = _validate_xform(name, spec, fpath)
        if "default" in spec:
            cmsg = _constraint_error(name, spec["default"], {"type": ptype, **constraints}, fpath)
            if cmsg is not None:
                raise _bad("default 与字段约束不自洽: " + cmsg, fpath + ".default")
        label = xform["label"] or spec.get("title") or name
        section = xform["section"] or "General"
        fields.append({
            "name": name, "label": label, "type": ptype, "required": name in required,
            "description": spec.get("description", ""), "widget": xform["widget"],
            "section": section, "declared_order": xform["order"], "source_index": index,
            "options": xform["options"], "constraints": constraints,
            "has_default": "default" in spec, "default": spec.get("default"),
        })
    # 有效顺序：x-form.order 优先（未给的按 source 属性插入序排在已给之后），同键按 source 顺序稳定排序
    fields.sort(key=lambda f: (f["declared_order"] if f["declared_order"] is not None else 100000 + f["source_index"], f["source_index"]))
    for effective, field in enumerate(fields):
        field["order"] = effective
        field.pop("source_index", None)
    examples = source_obj["examples"]
    if not isinstance(examples, list) or not (1 <= len(examples) <= 5):
        raise _bad("examples 必须是 1..5 个对象的数组（供 docs 示例与有效样例）", path + ".examples")
    for i, example in enumerate(examples):
        if not isinstance(example, dict):
            raise _bad("examples[%d] 必须是对象" % i, path + ".examples[%d]" % i)
        errs = validate_instance(source_obj, example)
        if errs:
            raise _bad("examples[%d] 不是合法样例: %s (%s)" % (i, errs[0]["message"], errs[0]["path"]), path + ".examples[%d]" % i)
    sections: list[dict] = []
    by_name: dict[str, dict] = {}
    for field in fields:
        sec = by_name.get(field["section"])
        if sec is None:
            sec = {"name": field["section"], "field_names": []}
            by_name[field["section"]] = sec
            sections.append(sec)
        sec["field_names"].append(field["name"])
    slug = sid.split(":", 1)[1]
    class_name = "".join(part[:1].upper() + part[1:] for part in re.split(r"[-_]", slug) if part)
    if not class_name or class_name[0].isdigit():
        class_name = "Schema" + class_name
    if class_name in {"TypedDict", "Required", "NotRequired", "Literal", "List", "Dict", "Optional", "Union", "Any", "str", "int", "bool"}:
        class_name += "Model"
    return {"id": sid, "slug": slug, "class_name": class_name, "title": title, "version": version,
            "description": description, "fields": fields, "sections": sections,
            "required": list(required), "examples": examples, "source": source_obj}


# ------------------------------------------------------------------ generators
def _type_annotation(field: dict) -> str:
    enum = field["constraints"].get("enum")
    if enum is not None:
        base = "Literal[" + ", ".join(repr(value) for value in enum) + "]"
    elif field["type"] == "string":
        base = "str"
    elif field["type"] == "integer":
        base = "int"
    else:
        base = "bool"
    return ("Required[" if field["required"] else "NotRequired[") + base + "]"


def _gen_types(model: dict, digest6: str) -> bytes:
    lines = [
        "# " + marker(digest6),
        '"""Generated TypedDict for ' + model["id"] + '. DO NOT EDIT."""',
        "",
        "from typing import Literal, NotRequired, Required, TypedDict",
        "",
        "SCHEMA_ID = " + repr(model["id"]),
        "SCHEMA_VERSION = " + repr(model["version"]),
        "SOURCE_DIGEST = " + repr(digest6),
        "REQUIRED_FIELDS = " + repr(tuple(f["name"] for f in model["fields"] if f["required"])),
        "OPTIONAL_FIELDS = " + repr(tuple(f["name"] for f in model["fields"] if not f["required"])),
        "FIELD_ORDER = " + repr(tuple(f["name"] for f in model["fields"])),
        "",
        "",
        "class " + model["class_name"] + "(TypedDict, total=False):",
    ]
    for field in model["fields"]:
        lines.append("    " + field["name"] + ": " + _type_annotation(field))
    lines.append("")
    lines.append("")
    lines.append("__all__ = [" + ", ".join(repr(x) for x in [model["class_name"], "SCHEMA_ID", "SCHEMA_VERSION", "SOURCE_DIGEST", "REQUIRED_FIELDS", "OPTIONAL_FIELDS", "FIELD_ORDER"]) + "]")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


_VALIDATOR_BODY = """
def _type_ok(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return False


def _pointer_escape(token):
    return str(token).replace("~", "~0").replace("/", "~1")


def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def validate(obj):
    errors = []

    def add(path, kw, message):
        errors.append({"path": path, "keyword": kw, "message": message})

    if not isinstance(obj, dict):
        add("", "type", "值必须是 object")
        return errors
    props = SCHEMA["properties"]
    for name in SCHEMA.get("required", []):
        if name not in obj:
            add("/" + _pointer_escape(name), "required", "缺少必填字段: " + name)
    for name, spec in props.items():
        if name not in obj:
            continue
        value = obj[name]
        path = "/" + _pointer_escape(name)
        expected = spec["type"]
        if not _type_ok(value, expected):
            add(path, "type", "字段 %s 必须是 %s" % (name, expected))
            continue
        if expected == "string":
            if "minLength" in spec and len(value) < spec["minLength"]:
                add(path, "minLength", "字段 %s 长度 %d 小于 minLength=%d" % (name, len(value), spec["minLength"]))
            if "maxLength" in spec and len(value) > spec["maxLength"]:
                add(path, "maxLength", "字段 %s 长度 %d 大于 maxLength=%d" % (name, len(value), spec["maxLength"]))
            if "pattern" in spec and re.search(spec["pattern"], value) is None:
                add(path, "pattern", "字段 %s 不匹配 pattern=%s" % (name, spec["pattern"]))
        elif expected == "integer":
            if "minimum" in spec and value < spec["minimum"]:
                add(path, "minimum", "字段 %s 值 %d 小于 minimum=%d" % (name, value, spec["minimum"]))
            if "maximum" in spec and value > spec["maximum"]:
                add(path, "maximum", "字段 %s 值 %d 大于 maximum=%d" % (name, value, spec["maximum"]))
        if "enum" in spec and not any(_eq(value, choice) for choice in spec["enum"]):
            add(path, "enum", "字段 %s 的值不在 enum 中" % name)
    for name in sorted(obj.keys()):
        if name not in props:
            add("/" + _pointer_escape(name), "additionalProperties", "不允许的额外字段: " + str(name))
    return errors


def is_valid(obj):
    return not validate(obj)


def errors(obj):
    return validate(obj)
"""


def _gen_validator(model: dict, digest6: str) -> bytes:
    lines = [
        "# " + marker(digest6),
        '"""Generated validator for ' + model["id"] + '. DO NOT EDIT."""',
        "import re",
        "",
        "SOURCE_DIGEST = " + repr(digest6),
        "SCHEMA_ID = " + repr(model["id"]),
        "SCHEMA_VERSION = " + repr(model["version"]),
        "SCHEMA = " + repr(model["source"]),
        "",
    ]
    body = _VALIDATOR_BODY.strip("\n").split("\n")
    lines.extend(body)
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _field_form(field: dict) -> dict:
    out = {
        "name": field["name"], "label": field["label"], "type": field["type"],
        "required": field["required"], "widget": field["widget"], "section": field["section"],
        "order": field["order"], "description": field["description"],
        "options": [dict(opt) for opt in field["options"]],
        "constraints": dict(field["constraints"]),
    }
    if field["has_default"]:
        out["default"] = field["default"]
    return out


def _gen_form(model: dict, digest6: str) -> bytes:
    obj = {
        "_generated": marker(digest6),
        "schema": FORM_SCHEMA,
        "id": model["id"],
        "title": model["title"],
        "version": model["version"],
        "source_digest": digest6,
        "field_count": len(model["fields"]),
        "required": list(model["required"]),
        "fields": [_field_form(field) for field in model["fields"]],
        "sections": [{"name": s["name"], "field_names": list(s["field_names"])} for s in model["sections"]],
    }
    return _canonical_lf(obj)


def _md_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def _constraints_text(constraints: dict) -> str:
    parts: list[str] = []
    if "pattern" in constraints:
        parts.append("pattern=`" + constraints["pattern"] + "`")
    if "minLength" in constraints:
        parts.append("minLength=" + str(constraints["minLength"]))
    if "maxLength" in constraints:
        parts.append("maxLength=" + str(constraints["maxLength"]))
    if "minimum" in constraints:
        parts.append("minimum=" + str(constraints["minimum"]))
    if "maximum" in constraints:
        parts.append("maximum=" + str(constraints["maximum"]))
    if "enum" in constraints:
        parts.append("enum=" + " / ".join(repr(v) for v in constraints["enum"]))
    return "; ".join(parts) if parts else "—"


def _gen_docs(model: dict, digest6: str) -> bytes:
    lines = [
        "<!-- " + marker(digest6) + " -->",
        "# " + model["title"],
        "",
        "- schema: `" + GENERATOR + "`",
        "- $id: `" + model["id"] + "`",
        "- version: `" + model["version"] + "`",
        "- source_digest: `" + digest6 + "`",
    ]
    if model["description"]:
        lines += ["", model["description"]]
    lines += ["", "## 字段表", "", "| 字段 | 标签 | 类型 | 必填 | 分组 | 约束 | 默认 | 说明 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for field in model["fields"]:
        default = json.dumps(field["default"], ensure_ascii=False) if field["has_default"] else "—"
        row = ["`" + field["name"] + "`", _md_cell(field["label"]), field["type"],
               "是" if field["required"] else "否", _md_cell(field["section"]),
               _md_cell(_constraints_text(field["constraints"])), _md_cell(default),
               _md_cell(field["description"] or "—")]
        lines.append("| " + " | ".join(row) + " |")
    lines += ["", "## 表单分组", ""]
    for sec in model["sections"]:
        lines.append("- **" + sec["name"] + "**: " + ", ".join("`" + n + "`" for n in sec["field_names"]))
    machine = {field["name"]: {"type": field["type"], "required": field["required"],
                               "section": field["section"], "widget": field["widget"],
                               "constraints": field["constraints"]} for field in model["fields"]}
    lines += ["", "## 约束（机器可读）", "", "```json", json.dumps(machine, ensure_ascii=False, indent=2), "```"]
    lines += ["", "## 示例", ""]
    for i, example in enumerate(model["examples"]):
        lines += ["### 示例 " + str(i + 1), "", "```json",
                  json.dumps(example, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(lines).rstrip("\n").encode("utf-8") + b"\n"


def generate_artifacts(model: dict, digest6: str) -> dict[str, bytes]:
    return {
        "types": _gen_types(model, digest6),
        "validator": _gen_validator(model, digest6),
        "form": _gen_form(model, digest6),
        "docs": _gen_docs(model, digest6),
    }


def build_manifest(model: dict, raw: bytes, digest6: str, source_name: str, blobs: dict[str, bytes]) -> tuple[bytes, str]:
    artifacts = []
    for kind, name in ARTIFACT_SPECS:
        data = blobs[kind]
        artifacts.append({"kind": kind, "path": name, "sha256": sha256_hex(data), "bytes": len(data)})
    base = {
        "_generated": marker(digest6),
        "schema": MANIFEST_SCHEMA,
        "generator": GENERATOR,
        "id": model["id"],
        "title": model["title"],
        "version": model["version"],
        "source_path": source_name,
        "source_sha256": sha256_hex(raw),
        "source_digest": digest6,
        "source_bytes": len(raw),
        "artifacts": artifacts,
    }
    manifest_digest = _digest_lf(base)
    obj = dict(base)
    obj["manifest_digest"] = manifest_digest
    return _canonical_lf(obj), manifest_digest


# ------------------------------------------------------------------ loading / paths
def _read_source(path: Path) -> tuple[bytes, dict, dict, str]:
    if not path.exists():
        raise _err("NF-SCG-002", "source schema 不存在: %s" % path, path=str(path),
                   fix="检查 --project/--source 路径；或先 nf schema-gen init NAME --project DIR")
    if not path.is_file():
        raise _bad("source schema 不是普通文件: %s" % path, str(path))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _bad("读取 source schema 失败: %s" % exc, str(path))
    if raw.startswith(b"\xef\xbb\xbf"):
        raise _bad("source schema 不得带 UTF-8 BOM", str(path))
    if b"\r" in raw:
        raise _bad("source schema 必须使用 LF 换行（不得含 CR/CRLF）", str(path))
    if not raw.endswith(b"\n"):
        raise _bad("source schema 必须以 LF 结尾", str(path))
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError) as exc:
        raise _bad("source schema 不是严格 JSON: %s" % exc, str(path))
    try:
        canon = canonical_bytes(obj) + b"\n"
    except CanonicalError as exc:
        raise _bad("source schema 不可 canonical 化: %s" % exc, str(path))
    if canon != raw:
        raise _bad("source schema 必须是 canonical JSON+LF（sort_keys/无空白/无浮点）", str(path))
    model = compile_schema(obj)
    digest6 = sha256_hex(canon)
    return raw, model, obj, digest6


def _load_inputs(project, source, out) -> tuple[Path, Path, Path, bytes, dict, str]:
    project_dir = Path(project if project is not None else ".")
    source_path = Path(source) if source else (project_dir / PROJECT_SOURCE_NAME)
    out_dir = Path(out) if out else (project_dir / GENERATED_DIR)
    raw, model, _obj, digest6 = _read_source(source_path)
    return project_dir, source_path, out_dir, raw, model, digest6


def _build_expected(raw: bytes, model: dict, digest6: str, source_path: Path) -> dict:
    blobs = generate_artifacts(model, digest6)
    manifest_bytes, manifest_digest = build_manifest(model, raw, digest6, source_path.name, blobs)
    return {"blobs": blobs, "manifest_bytes": manifest_bytes, "manifest_digest": manifest_digest}


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(".nf-tmp-" + str(os.getpid()) + "-" + path.name)
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _first_diff_line(expected: bytes, actual: bytes) -> int:
    exp_lines = expected.split(b"\n")
    act_lines = actual.split(b"\n")
    for i in range(max(len(exp_lines), len(act_lines))):
        left = exp_lines[i] if i < len(exp_lines) else None
        right = act_lines[i] if i < len(act_lines) else None
        if left != right:
            return i + 1
    return 1


# ------------------------------------------------------------------ generate / init
def generate(*, project=None, source=None, out=None, write: bool = False) -> dict:
    project_dir, source_path, out_dir, raw, model, digest6 = _load_inputs(project, source, out)
    expected = _build_expected(raw, model, digest6, source_path)
    blobs = expected["blobs"]
    manifest_bytes = expected["manifest_bytes"]
    artifact_meta: list[dict] = []
    changed = False
    statuses: dict[str, str] = {}
    for kind, name in ARTIFACT_SPECS:
        target = out_dir / name
        old = target.read_bytes() if target.is_file() else None
        data = blobs[kind]
        if old is None:
            status = "new"; changed = True
        elif old != data:
            status = "changed"; changed = True
        else:
            status = "current"
        statuses[name] = status
        artifact_meta.append({"kind": kind, "path": name, "sha256": sha256_hex(data), "bytes": len(data), "status": status})
    mtarget = out_dir / MANIFEST_NAME
    mold = mtarget.read_bytes() if mtarget.is_file() else None
    manifest_changed = mold != manifest_bytes
    changed = changed or manifest_changed
    written: list[str] = []
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
        for kind, name in ARTIFACT_SPECS:
            if statuses[name] != "current":
                _atomic_write(out_dir / name, blobs[kind])
                written.append(name)
        if manifest_changed:
            _atomic_write(mtarget, manifest_bytes)
            written.append(MANIFEST_NAME)
    result = {
        "schema": "nf-schema-gen-generate/1",
        "action": "generate",
        "dry_run": not write,
        "written": written,
        "changed": bool(changed),
        "already": not changed,
        "source": {"path": str(source_path), "name": source_path.name, "sha256": sha256_hex(raw),
                   "digest": digest6, "bytes": len(raw), "id": model["id"], "title": model["title"],
                   "version": model["version"], "field_count": len(model["fields"])},
        "out_dir": str(out_dir),
        "artifacts": artifact_meta,
        "manifest": {"path": str(mtarget), "name": MANIFEST_NAME, "sha256": sha256_hex(manifest_bytes),
                     "bytes": len(manifest_bytes), "manifest_digest": expected["manifest_digest"],
                     "changed": bool(manifest_changed)},
    }
    result["result_digest"] = _digest_lf(result)
    return result


def init_project(name: str, *, project=None, title: str | None = None) -> dict:
    if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9-]{1,47}$", name or ""):
        raise _bad("NAME 必须匹配 ^[a-z][a-z0-9-]{1,47}$（用于 $id= nf-generated:<NAME>）")
    project_dir = Path(project if project is not None else ".")
    source_path = project_dir / PROJECT_SOURCE_NAME
    if source_path.exists():
        raise _err("NF-SCG-001", "source schema 已存在，拒绝覆盖: %s" % source_path, path=str(source_path),
                   fix="换一个 --project 目录，或手工编辑现有 schema.json 后运行 nf schema-gen generate --write")
    src_title = title if title is not None else name
    if not isinstance(src_title, str) or not src_title.strip() or len(src_title) > 80:
        raise _bad("--title 必须是非空字符串且 <=80 字符")
    obj = {
        "$schema": SOURCE_SCHEMA_URL,
        "$id": "nf-generated:" + name,
        "title": src_title,
        "version": "0.1.0",
        "type": "object",
        "properties": {
            "name": {"type": "string", "title": "名称", "description": "必填名称", "minLength": 1,
                     "maxLength": 80, "x-form": {"widget": "text", "section": "基本信息", "order": 0}},
        },
        "required": ["name"],
        "additionalProperties": False,
        "examples": [{"name": "示例"}],
    }
    model = compile_schema(obj)
    data = _canonical_lf(obj)
    project_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(source_path, data)
    result = {
        "schema": "nf-schema-gen-init/1",
        "action": "init",
        "project_dir": str(project_dir),
        "source_path": str(source_path),
        "source_sha256": sha256_hex(data),
        "source_digest": sha256_hex(data),
        "id": model["id"], "title": model["title"], "version": model["version"],
        "written": [PROJECT_SOURCE_NAME],
        "changed": True,
    }
    result["result_digest"] = _digest_lf(result)
    return result


# ------------------------------------------------------------------ diagnostics (check / verify / show)
def _issue(code: str, kind: str, artifact: str, path: str, mismatch: str, message: str, **extra) -> dict:
    out = {"code": code, "kind": kind, "artifact": artifact, "path": path, "mismatch": mismatch, "message": message}
    for key, value in extra.items():
        if value is not None:
            out[key] = value
    return out


def _manifest_issues(obj: Any, raw: bytes, expected: dict, raw_source: bytes, digest6: str, current_source_sha: str) -> list[dict]:
    issues: list[dict] = []
    art = MANIFEST_NAME

    def bad(code: str, mismatch: str, message: str, **extra) -> None:
        issues.append(_issue(code, "invalid", art, art, mismatch, message, **extra))

    if b"\r" in raw or not raw.endswith(b"\n") or raw.startswith(b"\xef\xbb\xbf"):
        bad("manifest_not_canonical", "canonical", "manifest.json 必须是 UTF-8 无 BOM、LF 结尾、无 CR")
    try:
        parsed = loads_strict(raw)
    except (JsonParseError, CanonicalError) as exc:
        bad("manifest_json_invalid", "json", "manifest.json 不是严格 JSON: %s" % exc)
        return issues
    if not isinstance(parsed, dict):
        bad("manifest_schema_invalid", "schema", "manifest.json 顶层必须是对象")
        return issues
    if canonical_bytes(parsed) + b"\n" != raw:
        bad("manifest_not_canonical", "canonical", "manifest.json 不是 canonical JSON+LF")
    expected_keys = {"_generated", "schema", "generator", "id", "title", "version", "source_path",
                     "source_sha256", "source_digest", "source_bytes", "artifacts", "manifest_digest"}
    if set(parsed) != expected_keys:
        missing = sorted(expected_keys - set(parsed))
        extra = sorted(set(parsed) - expected_keys)
        bad("manifest_schema_invalid", "schema", "manifest.json 字段集合不符（缺 %s，多 %s）" % (missing, extra))
    if parsed.get("schema") != MANIFEST_SCHEMA:
        bad("manifest_schema_invalid", "schema", "manifest.schema 必须是 " + MANIFEST_SCHEMA)
    if parsed.get("generator") != GENERATOR:
        bad("manifest_schema_invalid", "generator", "manifest.generator 必须是 " + GENERATOR)
    md = parsed.get("manifest_digest")
    if not isinstance(md, str) or not HEX64_RE.match(md):
        bad("manifest_digest_mismatch", "manifest_digest", "manifest.manifest_digest 必须是 64 位小写 hex")
    else:
        body = {k: v for k, v in parsed.items() if k != "manifest_digest"}
        try:
            recomputed = _digest_lf(body)
        except (CanonicalError, TypeError, ValueError) as exc:
            bad("manifest_schema_invalid", "schema", "manifest 不可 canonical: %s" % exc)
        else:
            if recomputed != md:
                bad("manifest_digest_mismatch", "manifest_digest", "manifest.manifest_digest 与内容复算不符", expected_sha256=recomputed, actual_sha256=md)
    src_digest = parsed.get("source_digest")
    src_sha = parsed.get("source_sha256")
    if not isinstance(src_digest, str) or not HEX64_RE.match(src_digest):
        bad("manifest_schema_invalid", "source_digest", "manifest.source_digest 必须是 hex64")
    if not isinstance(src_sha, str) or not HEX64_RE.match(src_sha):
        bad("manifest_schema_invalid", "source_sha256", "manifest.source_sha256 必须是 hex64")
    if not _is_int(parsed.get("source_bytes")) or parsed.get("source_bytes") < 0:
        bad("manifest_schema_invalid", "source_bytes", "manifest.source_bytes 必须是非负整数")
    if isinstance(src_digest, str) and parsed.get("_generated") != marker(src_digest):
        issues.append(_issue("manifest_marker_mismatch", "invalid", art, art, "marker",
                             "manifest._generated 不是 GENERATED from digest <source_digest> DO NOT EDIT"))
    # 当前源与 manifest 绑定关系：source_sha 变 = 源在生成后变过（stale）；sha 同但 digest 不符 = manifest 自洽性无效
    if isinstance(src_sha, str) and src_sha == current_source_sha and isinstance(src_digest, str) and src_digest != digest6:
        bad("manifest_source_digest_mismatch", "source_digest", "manifest.source_sha256 与当前源一致但 source_digest 不符")
    for key in ("id", "title", "version", "source_path"):
        if not isinstance(parsed.get(key), str) or not parsed.get(key):
            bad("manifest_schema_invalid", key, "manifest.%s 必须是非空字符串" % key)
    arts = parsed.get("artifacts")
    if not isinstance(arts, list) or len(arts) != len(ARTIFACT_SPECS):
        bad("manifest_artifacts_mismatch", "artifacts", "manifest.artifacts 必须恰好列出 types/validator/form/docs 四件")
    else:
        for i, (kind, name) in enumerate(ARTIFACT_SPECS):
            entry = arts[i]
            if not isinstance(entry, dict) or set(entry) != {"kind", "path", "sha256", "bytes"}:
                bad("manifest_schema_invalid", "artifacts[%d]" % i, "artifact[%d] 必须是 {kind,path,sha256,bytes}" % i)
                continue
            if entry.get("kind") != kind or entry.get("path") != name:
                bad("manifest_artifacts_mismatch", "artifacts[%d]" % i, "artifact[%d] 必须是 kind=%s,path=%s" % (i, kind, name))
            if not isinstance(entry.get("sha256"), str) or not HEX64_RE.match(entry["sha256"]):
                bad("manifest_schema_invalid", "artifacts[%d].sha256" % i, "artifact.sha256 必须是 hex64")
            if not _is_int(entry.get("bytes")) or entry["bytes"] < 0:
                bad("manifest_schema_invalid", "artifacts[%d].bytes" % i, "artifact.bytes 必须是非负整数")
    return issues


def _marker_status(kind: str, actual: bytes, expected_marker: str) -> str | None:
    exp = expected_marker.encode("utf-8")
    if kind == "form":
        try:
            obj = loads_strict(actual)
        except (JsonParseError, CanonicalError):
            return "invalid_json"
        if not isinstance(obj, dict):
            return "invalid_json"
        value = obj.get("_generated")
        if value == expected_marker:
            return None
        if isinstance(value, str) and value.startswith("GENERATED from digest ") and value.endswith(" DO NOT EDIT"):
            return "digest"
        return "missing"
    first = actual.split(b"\n", 1)[0]
    if exp in first:
        return None
    text = first.decode("utf-8", errors="replace")
    if "GENERATED from digest " in text and " DO NOT EDIT" in text:
        return "digest"
    return "missing"


def _diagnose(project, source, out, *, mode: str, expect_digest: str | None = None, integrity: bool = True) -> tuple[dict, dict, dict, Path, Path, Path]:
    project_dir, source_path, out_dir, raw, model, digest6 = _load_inputs(project, source, out)
    expected = _build_expected(raw, model, digest6, source_path)
    blobs = expected["blobs"]
    manifest_expected = expected["manifest_bytes"]
    expected_manifest_digest = expected["manifest_digest"]
    issues: list[dict] = []
    mpath = out_dir / MANIFEST_NAME
    mraw = mpath.read_bytes() if mpath.is_file() else None
    parsed_manifest: dict | None = None
    manifest_status = "missing"
    manifest_actual_digest = None
    manifest_digest_ok = False
    manifest_source_digest = digest6
    if mraw is None:
        issues.append(_issue("manifest_missing", "drift", MANIFEST_NAME, MANIFEST_NAME, "missing",
                             "generated/manifest.json 缺失；尚未 generate --write 或已被删除"))
    else:
        minvalid = _manifest_issues(None, mraw, expected, raw, digest6, sha256_hex(raw)) if integrity else []
        issues.extend(minvalid)
        try:
            candidate = loads_strict(mraw)
            if isinstance(candidate, dict):
                parsed_manifest = candidate
                if isinstance(candidate.get("manifest_digest"), str):
                    manifest_actual_digest = candidate.get("manifest_digest")
                if isinstance(candidate.get("source_digest"), str):
                    manifest_source_digest = candidate.get("source_digest")
                if isinstance(candidate.get("source_sha256"), str) and candidate.get("source_sha256") != sha256_hex(raw):
                    issues.append(_issue("source_changed", "drift", MANIFEST_NAME, "source_sha256", "source_sha256",
                                         "source schema 在生成后已变化（manifest.source_sha256 与当前源字节 sha256 不符）；请重新 generate --write",
                                         expected_sha256=sha256_hex(raw), actual_sha256=candidate.get("source_sha256")))
                body = {k: v for k, v in candidate.items() if k != "manifest_digest"}
                if isinstance(candidate.get("manifest_digest"), str):
                    try:
                        manifest_digest_ok = _digest_lf(body) == candidate.get("manifest_digest")
                    except (CanonicalError, TypeError, ValueError):
                        manifest_digest_ok = False
        except (JsonParseError, CanonicalError, TypeError, ValueError):
            parsed_manifest = None
        if mraw != manifest_expected:
            issues.append(_issue("manifest_content_drift", "drift", MANIFEST_NAME, MANIFEST_NAME, "content",
                                 "manifest.json 与从当前 source 重算的期望字节不一致",
                                 line=_first_diff_line(manifest_expected, mraw),
                                 expected_sha256=sha256_hex(manifest_expected), actual_sha256=sha256_hex(mraw)))
        if minvalid:
            manifest_status = "invalid"
        elif mraw != manifest_expected:
            manifest_status = "drift"
        else:
            manifest_status = "current"
    # 期望 marker 以 manifest 记录的 source_digest 为准（源变未重生成时不误判为 marker 篡改）
    expected_marker = marker(manifest_source_digest)
    artifact_rows: list[dict] = []
    for kind, name in ARTIFACT_SPECS:
        target = out_dir / name
        actual = target.read_bytes() if target.is_file() else None
        expected_data = blobs[kind]
        row = {"kind": kind, "path": name, "expected_sha256": sha256_hex(expected_data), "expected_bytes": len(expected_data),
               "actual_sha256": sha256_hex(actual) if actual is not None else None,
               "actual_bytes": len(actual) if actual is not None else None}
        if actual is None:
            row["status"] = "missing"
            issues.append(_issue("artifact_missing", "drift", name, name, "missing",
                                 "生成物缺失: %s；请运行 nf schema-gen generate --write" % name))
        else:
            if integrity:
                mstat = _marker_status(kind, actual, expected_marker)
                if mstat == "invalid_json":
                    issues.append(_issue("artifact_invalid_json", "invalid", name, name, "json",
                                         "%s 不是合法 JSON" % name))
                elif mstat == "missing":
                    issues.append(_issue("marker_missing", "invalid", name, name, "marker",
                                         "%s 首行缺少 GENERATED from digest <digest> DO NOT EDIT 标记" % name))
                elif mstat == "digest":
                    issues.append(_issue("marker_digest_mismatch", "invalid", name, name, "marker",
                                         "%s 的 GENERATED marker digest 与 manifest.source_digest 不一致" % name))
            if integrity and parsed_manifest is not None and isinstance(parsed_manifest.get("artifacts"), list):
                for entry in parsed_manifest["artifacts"]:
                    if isinstance(entry, dict) and entry.get("path") == name:
                        if isinstance(entry.get("sha256"), str) and entry["sha256"] != sha256_hex(actual):
                            issues.append(_issue("artifact_sha256_mismatch", "invalid", name, name, "sha256",
                                                 "manifest 中 %s 的 sha256 与实际文件不符（生成物被改动或 manifest 被改）" % name,
                                                 expected_sha256=entry["sha256"], actual_sha256=sha256_hex(actual)))
                        if _is_int(entry.get("bytes")) and entry["bytes"] != len(actual):
                            issues.append(_issue("artifact_bytes_mismatch", "invalid", name, name, "bytes",
                                                 "manifest 中 %s 的 bytes 与实际文件长度不符" % name))
                        break
            if actual != expected_data:
                row["status"] = "drift"
                issues.append(_issue("artifact_content_drift", "drift", name, name, "content",
                                     "%s 与从当前 source 重算的期望字节不一致（内容漂移/陈旧）" % name,
                                     line=_first_diff_line(expected_data, actual), artifact_kind=kind,
                                     expected_sha256=sha256_hex(expected_data), actual_sha256=sha256_hex(actual)))
            else:
                row["status"] = "current"
        artifact_rows.append(row)
    extra_names: list[str] = []
    if out_dir.is_dir():
        for p in sorted(out_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(out_dir).as_posix()
            if "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            if rel not in EXPECTED_OUT_FILES:
                extra_names.append(rel)
                issues.append(_issue("extra_artifact", "drift", rel, rel, "extra",
                                     "generated 目录存在四件与 manifest 之外的额外文件: %s" % rel))
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX64_RE.match(expect_digest):
            raise _bad("--expect-digest 必须是 64 位小写 hex")
        if manifest_actual_digest != expect_digest:
            issues.append(_issue("expected_digest_mismatch", "drift", MANIFEST_NAME, "manifest_digest", "expected_digest",
                                 "--expect-digest 与当前 manifest_digest 不符",
                                 expected_sha256=expect_digest, actual_sha256=manifest_actual_digest))
    invalid_count = sum(1 for i in issues if i["kind"] == "invalid")
    drift_count = sum(1 for i in issues if i["kind"] == "drift")
    state = "invalid" if invalid_count else ("drift" if drift_count else "current")
    report = {
        "schema": "nf-schema-gen-verify/1" if mode == "verify" else "nf-schema-gen-check/1",
        "scope": "schema-gen",
        "state": state,
        "verified": state == "current",
        "project_dir": str(project_dir),
        "source": {"path": str(source_path), "name": source_path.name, "sha256": sha256_hex(raw),
                   "digest": digest6, "bytes": len(raw), "id": model["id"], "title": model["title"],
                   "version": model["version"], "field_count": len(model["fields"])},
        "out_dir": str(out_dir),
        "manifest": {"path": str(mpath), "name": MANIFEST_NAME, "present": mraw is not None,
                     "sha256": sha256_hex(mraw) if mraw is not None else None,
                     "bytes": len(mraw) if mraw is not None else None,
                     "expected_sha256": sha256_hex(manifest_expected), "expected_bytes": len(manifest_expected),
                     "manifest_digest": manifest_actual_digest, "expected_manifest_digest": expected_manifest_digest,
                     "digest_integrity": manifest_digest_ok, "status": manifest_status},
        "artifacts": artifact_rows,
        "extra_files": extra_names,
        "issues": issues,
        "summary": {
            "artifacts": len(ARTIFACT_SPECS),
            "current": sum(1 for a in artifact_rows if a["status"] == "current"),
            "drift": sum(1 for a in artifact_rows if a["status"] == "drift"),
            "missing": sum(1 for a in artifact_rows if a["status"] == "missing"),
            "extra": len(extra_names),
            "invalid_issues": invalid_count, "drift_issues": drift_count, "issues": len(issues),
            "manifest": manifest_status,
        },
    }
    report["result_digest"] = _digest_lf(report)
    return report, model, expected, project_dir, source_path, out_dir


def _require_current(report: dict) -> None:
    if report["state"] == "current":
        return
    code = "NF-SCG-003" if report["state"] == "invalid" else "NF-SCG-004"
    first = report["issues"][0] if report["issues"] else None
    if report["state"] == "invalid":
        message = "schema-gen 完整性无效（invalid，被篡改/语义不自洽，fail-closed 零写）: %d 项问题" % len(report["issues"])
        fix = "不要手改 generated 四件或 manifest.json；从可信来源恢复，或用 nf schema-gen generate --write 从真源 source schema 重新生成；verify 不修复"
    else:
        message = "schema-gen 内容漂移/已 stale（drift）: %d 项问题；请用 nf schema-gen generate --write 从当前 source 重新生成四件" % len(report["issues"])
        fix = "运行 nf schema-gen generate --write（只改 source schema，不手改生成物）；再 nf schema-gen check/verify 确认 current"
    raise AppError(code, message=message, path=first["path"] if first else None, fix=fix, result=report)


def check(*, project=None, source=None, out=None, expect_digest: str | None = None) -> dict:
    report = _diagnose(project, source, out, mode="check", expect_digest=expect_digest, integrity=False)[0]
    _require_current(report)
    return report


def verify(*, project=None, source=None, out=None, expect_digest: str | None = None) -> dict:
    report = _diagnose(project, source, out, mode="verify", expect_digest=expect_digest)[0]
    _require_current(report)
    return report


def show(*, project=None, source=None, out=None) -> dict:
    report, model, expected, project_dir, source_path, out_dir = _diagnose(project, source, out, mode="check", integrity=True)
    fields = []
    for f in model["fields"]:
        item = {k: f[k] for k in ("name", "label", "type", "required", "widget", "section", "order", "options", "constraints", "description")}
        if f["has_default"]:
            item["default"] = f["default"]
        fields.append(item)
    generated_present = report["manifest"]["present"] or any(a["actual_sha256"] for a in report["artifacts"])
    if report["state"] == "current":
        state = "current"
    elif not generated_present:
        state = "ungenerated"
    elif report["state"] == "drift":
        state = "stale"
    else:
        state = report["state"]
    result = {
        "schema": "nf-schema-gen-show/1",
        "id": model["id"], "title": model["title"], "version": model["version"],
        "description": model["description"],
        "project_dir": str(project_dir),
        "source": {"path": str(source_path), "sha256": report["source"]["sha256"], "digest": report["source"]["digest"],
                   "bytes": report["source"]["bytes"], "field_count": len(model["fields"])},
        "fields": fields,
        "sections": model["sections"],
        "examples": model["examples"],
        "state": state,
        "generated": {"present": generated_present, "manifest_digest": report["manifest"]["manifest_digest"],
                      "artifact_status": {a["path"]: a["status"] for a in report["artifacts"]}},
        "issues": report["issues"],
    }
    result["show_digest"] = _digest_lf(result)
    if report["state"] == "invalid":
        first = report["issues"][0] if report["issues"] else None
        raise AppError("NF-SCG-003", message="schema-gen 完整性无效（invalid，fail-closed）: %d 项问题" % len(report["issues"]),
                       path=first["path"] if first else None, result=result)
    return result


def validate_data(*, project=None, source=None, data: bytes, data_name: str = "<data>") -> dict:
    project_dir, source_path, out_dir, raw, model, digest6 = _load_inputs(project, source, None)
    if data.startswith(b"\xef\xbb\xbf"):
        raise _bad("待校验数据不得带 UTF-8 BOM", data_name)
    try:
        value = loads_strict(data)
    except (JsonParseError, CanonicalError) as exc:
        raise _bad("待校验数据不是严格 JSON: %s" % exc, data_name)
    errs = validate_instance(model["source"], value)
    result = {
        "schema": "nf-schema-gen-validate/1",
        "valid": not errs,
        "error_count": len(errs),
        "errors": errs,
        "source_digest": digest6,
        "data_sha256": sha256_hex(data),
    }
    result["result_digest"] = _digest_lf(result)
    if errs:
        first = errs[0]
        raise AppError("NF-SCG-005", message="生成的 schema 校验未通过: %d 项错误（首项 %s @ %s）" % (len(errs), first["keyword"], first["path"] or "/"),
                       path=first["path"] or None, fix="按 errors[] 的 path/keyword 修正输入对象（或调整 source schema 后重新 generate --write）", result=result)
    return result


def load_source_public(path) -> tuple[bytes, dict, str]:
    """供测试/外部调用：读取并编译 source schema，返回 (raw, model, source_digest)。"""
    raw, model, _obj, digest6 = _read_source(Path(path))
    return raw, model, digest6
