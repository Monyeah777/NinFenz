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


DIALECT_KEY = "x-schema-dialect"
DIALECT_FULL = "full"
FULL_TYPES = ("string", "integer", "number", "boolean", "object", "array", "null")
FULL_FORMATS = ("email", "date", "date-time", "time", "uri", "uri-reference", "uuid", "regex", "ipv4", "ipv6", "hostname", "json-pointer")
WIDGETS_FULL = WIDGETS + ("group", "array", "hidden")
XFORM_KEYS_FULL = XFORM_KEYS
FULL_MAX_JSON_DEPTH = 64


# 完整方言（x-schema-dialect=full）的校验引擎源码：既内嵌进生成的 validator.py，也在本模块 exec 用于
# compile 阶段校验默认值/枚举/示例/根 examples，保证「源内校验」与生成物校验逐字同源、语义一致。
_FULL_ENGINE_SOURCE = r'''_MAX_DEPTH = 128
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(?:[Zz]|([+-])(\d{2}):(\d{2}))$")
_DATETIME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(?:[Zz]|([+-])(\d{2}):(\d{2}))$")
_URI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[^\s<>\"\\^{|}]*$")
_URIREF_RE = re.compile(r"^[^\s<>\"\\^{|}]*$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_IPV4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")
_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9-]+$")
_JSON_POINTER_RE = re.compile(r"^(?:/(?:[^~/]|~[01])*)*$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{1,4}$")


def _finite(value):
    if isinstance(value, float):
        return value == value and value != float("inf") and value != float("-inf")
    return True


def _type_ok(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, float) and _finite(value) and value.is_integer()
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and _finite(value)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return True


def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_eq(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _pointer_escape(token):
    return str(token).replace("~", "~0").replace("/", "~1")


def _resolve_ref(ref, root):
    if not isinstance(ref, str) or not ref.startswith("#"):
        return None
    ptr = ref[1:]
    if ptr == "":
        return root
    if not ptr.startswith("/"):
        return None
    node = root
    for raw in ptr[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        elif isinstance(node, list):
            if not token.isdigit():
                return None
            index = int(token)
            if index >= len(node):
                return None
            node = node[index]
        else:
            return None
    return node


def _decimal_parts(value):
    if isinstance(value, int):
        return value, 0
    text = repr(float(value)).lower()
    sign = 1
    if text.startswith("-"):
        sign = -1
        text = text[1:]
    elif text.startswith("+"):
        text = text[1:]
    exp = 0
    if "e" in text:
        text, etext = text.split("e", 1)
        exp = int(etext)
    if "." in text:
        intpart, frac = text.split(".", 1)
        digits = int(intpart + frac)
        scale = len(frac) - exp
    else:
        digits = int(text)
        scale = -exp
    return sign * digits, scale


def _multiple_of(value, divisor):
    if isinstance(divisor, bool) or divisor == 0:
        return False
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        a, sa = _decimal_parts(value)
        b, sb = _decimal_parts(divisor)
    except (ValueError, OverflowError):
        return False
    if b == 0:
        return False
    if sb >= sa:
        if sb - sa > 400:
            return False
        num = a * (10 ** (sb - sa))
        den = b
    else:
        if sa - sb > 400:
            return False
        num = a
        den = b * (10 ** (sa - sb))
    if den < 0:
        num, den = -num, -den
    return num % den == 0


def _valid_date(year, month, day):
    if month < 1 or month > 12 or day < 1:
        return False
    days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    if month == 2 and ((year % 4 == 0 and year % 100 != 0) or year % 400 == 0):
        return day <= 29
    return day <= days[month - 1]


def _valid_time_parts(hour, minute, second, off_hour, off_minute):
    if hour > 23 or minute > 59 or second > 60:
        return False
    if off_hour > 23 or off_minute > 59:
        return False
    return True


def _valid_time_text(value):
    m = _TIME_RE.match(value)
    if not m:
        return False
    oh = int(m.group(6)) if m.group(6) is not None else 0
    om = int(m.group(7)) if m.group(7) is not None else 0
    return _valid_time_parts(int(m.group(1)), int(m.group(2)), int(m.group(3)), oh, om)


def _ipv6_group_ok(text):
    return _HEX_RE.match(text) is not None


def _ipv6_ok(value):
    if not value or "%" in value:
        return False
    if ":::" in value or value.count("::") > 1:
        return False
    if "." in value:
        idx = value.rfind(":")
        if idx < 0:
            return False
        ip = value[idx + 1:]
        if not _IPV4_RE.match(ip):
            return False
        octets = [int(x) for x in ip.split(".")]
        hex_tail = "%x:%x" % ((octets[0] << 8) + octets[1], (octets[2] << 8) + octets[3])
        value = value[:idx + 1] + hex_tail
    if "::" in value:
        left, right = value.split("::", 1)
        lgroups = left.split(":") if left else []
        rgroups = right.split(":") if right else []
        groups = lgroups + rgroups
        if any(not _ipv6_group_ok(g) for g in groups):
            return False
        return len(groups) < 8
    groups = value.split(":")
    return len(groups) == 8 and all(_ipv6_group_ok(g) for g in groups)


def _hostname_ok(value):
    if not value or len(value) > 253:
        return False
    text = value[:-1] if value.endswith(".") else value
    if not text:
        return False
    for label in text.split("."):
        if not label or len(label) > 63:
            return False
        if label[0] == "-" or label[-1] == "-":
            return False
        if _HOST_LABEL_RE.match(label) is None:
            return False
    return True


def _format_ok(value, fmt):
    if fmt == "email":
        if len(value) > 254 or _EMAIL_RE.match(value) is None:
            return False
        local = value.rsplit("@", 1)[0]
        return 0 < len(local) <= 64
    if fmt == "date":
        m = _DATE_RE.match(value)
        return bool(m) and _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if fmt == "time":
        return _valid_time_text(value)
    if fmt == "date-time":
        m = _DATETIME_RE.match(value)
        if not m:
            return False
        if not _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3))):
            return False
        oh = int(m.group(9)) if m.group(9) is not None else 0
        om = int(m.group(10)) if m.group(10) is not None else 0
        return _valid_time_parts(int(m.group(4)), int(m.group(5)), int(m.group(6)), oh, om)
    if fmt == "uri":
        return _URI_RE.match(value) is not None
    if fmt == "uri-reference":
        return _URIREF_RE.match(value) is not None
    if fmt == "uuid":
        return _UUID_RE.match(value) is not None
    if fmt == "regex":
        try:
            re.compile(value)
        except re.error:
            return False
        return True
    if fmt == "ipv4":
        return _IPV4_RE.match(value) is not None
    if fmt == "ipv6":
        return _ipv6_ok(value)
    if fmt == "hostname":
        return _hostname_ok(value)
    if fmt == "json-pointer":
        return _JSON_POINTER_RE.match(value) is not None
    return True


def _validate_node(spec, value, path, errors, root, depth):
    def add(keyword, message):
        errors.append({"path": path, "keyword": keyword, "message": message})

    if depth > _MAX_DEPTH:
        add("depth", "递归校验深度超过上限 %d" % _MAX_DEPTH)
        return
    if not isinstance(spec, dict):
        add("schema", "schema 节点必须是对象")
        return
    if "$ref" in spec:
        target = _resolve_ref(spec["$ref"], root)
        if target is None:
            add("$ref", "无法解析 $ref: " + str(spec["$ref"]))
            return
        _validate_node(target, value, path, errors, root, depth + 1)
        return
    if "type" in spec:
        expected = spec["type"]
        if isinstance(expected, str):
            allowed = [expected]
        elif isinstance(expected, list):
            allowed = expected
        else:
            allowed = []
        if not any(_type_ok(value, item) for item in allowed):
            add("type", "值必须是 " + "|".join(str(x) for x in allowed))
    if "const" in spec and not _eq(value, spec["const"]):
        add("const", "值必须等于 const 常量")
    if "enum" in spec and not any(_eq(value, choice) for choice in spec["enum"]):
        add("enum", "值不在 enum 中")
    if isinstance(value, str):
        length = len(value)
        if "minLength" in spec and length < spec["minLength"]:
            add("minLength", "字符串长度 %d 小于 minLength=%d" % (length, spec["minLength"]))
        if "maxLength" in spec and length > spec["maxLength"]:
            add("maxLength", "字符串长度 %d 大于 maxLength=%d" % (length, spec["maxLength"]))
        if "pattern" in spec and re.search(spec["pattern"], value) is None:
            add("pattern", "字符串不匹配 pattern=%s" % spec["pattern"])
        if "format" in spec and not _format_ok(value, spec["format"]):
            add("format", "字符串不满足 format=%s" % spec["format"])
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in spec and value < spec["minimum"]:
            add("minimum", "数值 %s 小于 minimum=%s" % (value, spec["minimum"]))
        if "maximum" in spec and value > spec["maximum"]:
            add("maximum", "数值 %s 大于 maximum=%s" % (value, spec["maximum"]))
        if "exclusiveMinimum" in spec and not value > spec["exclusiveMinimum"]:
            add("exclusiveMinimum", "数值 %s 必须大于 exclusiveMinimum=%s" % (value, spec["exclusiveMinimum"]))
        if "exclusiveMaximum" in spec and not value < spec["exclusiveMaximum"]:
            add("exclusiveMaximum", "数值 %s 必须小于 exclusiveMaximum=%s" % (value, spec["exclusiveMaximum"]))
        if "multipleOf" in spec and not _multiple_of(value, spec["multipleOf"]):
            add("multipleOf", "数值 %s 不是 multipleOf=%s 的整数倍" % (value, spec["multipleOf"]))
    if isinstance(value, list):
        if "minItems" in spec and len(value) < spec["minItems"]:
            add("minItems", "数组长度 %d 小于 minItems=%d" % (len(value), spec["minItems"]))
        if "maxItems" in spec and len(value) > spec["maxItems"]:
            add("maxItems", "数组长度 %d 大于 maxItems=%d" % (len(value), spec["maxItems"]))
        if spec.get("uniqueItems") is True:
            duplicate = None
            for i in range(len(value)):
                for j in range(i + 1, len(value)):
                    if _eq(value[i], value[j]):
                        duplicate = (i, j)
                        break
                if duplicate is not None:
                    break
            if duplicate is not None:
                add("uniqueItems", "数组元素必须唯一（索引 %d 与 %d 重复）" % duplicate)
        if "items" in spec:
            for i, item in enumerate(value):
                _validate_node(spec["items"], item, path + "/" + str(i), errors, root, depth + 1)
        if "contains" in spec:
            count = 0
            for item in value:
                if _is_valid_sub(spec["contains"], item, root, depth + 1):
                    count += 1
            minc = spec.get("minContains", 1)
            maxc = spec.get("maxContains")
            if count < minc:
                keyword = "minContains" if "minContains" in spec else "contains"
                add(keyword, "数组满足 contains 的元素数 %d 小于 %d" % (count, minc))
            if maxc is not None and count > maxc:
                add("maxContains", "数组满足 contains 的元素数 %d 大于 maxContains=%d" % (count, maxc))
    if isinstance(value, dict):
        props = spec.get("properties") or {}
        required = spec.get("required") or []
        for name in required:
            if name not in value:
                errors.append({"path": path + "/" + _pointer_escape(name), "keyword": "required",
                               "message": "缺少必填字段: " + str(name)})
        if "minProperties" in spec and len(value) < spec["minProperties"]:
            add("minProperties", "对象属性数 %d 小于 minProperties=%d" % (len(value), spec["minProperties"]))
        if "maxProperties" in spec and len(value) > spec["maxProperties"]:
            add("maxProperties", "对象属性数 %d 大于 maxProperties=%d" % (len(value), spec["maxProperties"]))
        patterns = spec.get("patternProperties") or {}
        name_schema = spec.get("propertyNames")
        extra_schema = spec.get("additionalProperties")
        for name in sorted(value.keys()):
            child = path + "/" + _pointer_escape(name)
            if name_schema is not None and not _is_valid_sub(name_schema, name, root, depth + 1):
                add("propertyNames", "属性名 %s 不满足 propertyNames" % name)
            matched = False
            if name in props:
                matched = True
                _validate_node(props[name], value[name], child, errors, root, depth + 1)
            for pattern in patterns:
                if re.search(pattern, name) is not None:
                    matched = True
                    _validate_node(patterns[pattern], value[name], child, errors, root, depth + 1)
            if not matched and extra_schema is not None:
                if extra_schema is False:
                    errors.append({"path": child, "keyword": "additionalProperties",
                                   "message": "不允许的额外字段: " + str(name)})
                elif isinstance(extra_schema, dict):
                    _validate_node(extra_schema, value[name], child, errors, root, depth + 1)
    for part in spec.get("allOf", []):
        _validate_node(part, value, path, errors, root, depth + 1)
    if "anyOf" in spec:
        if not any(_is_valid_sub(part, value, root, depth + 1) for part in spec["anyOf"]):
            add("anyOf", "值不满足 anyOf 的任何分支")
    if "oneOf" in spec:
        count = sum(1 for part in spec["oneOf"] if _is_valid_sub(part, value, root, depth + 1))
        if count != 1:
            add("oneOf", "值必须恰好匹配 oneOf 的 1 个分支（实际 %d）" % count)


def _is_valid_sub(spec, value, root, depth):
    probe = []
    _validate_node(spec, value, "", probe, root, depth + 1)
    return not probe


def _validate_subschema(root, spec, value):
    errors = []
    _validate_node(spec, value, "", errors, root, 0)
    return errors


def validate(obj):
    return _validate_subschema(SCHEMA, SCHEMA, obj)


def is_valid(obj):
    return not validate(obj)


def errors(obj):
    return validate(obj)'''
_FULL_NS: dict[str, Any] = {"re": re}
exec(_FULL_ENGINE_SOURCE, _FULL_NS)  # noqa: S102 - 固定内置源码，仅注册纯函数；不接收外部输入
_FULL_VALIDATE_SUB = _FULL_NS["_validate_subschema"]


def _full_validate_subschema(root: dict, spec: Any, value: Any) -> list[dict]:
    return _FULL_VALIDATE_SUB(root, spec, value)


def _loads_relaxed(raw: bytes) -> Any:
    """解析完整方言 source/数据：允许 JSON number（有限浮点），仍禁 BOM/重复键/NaN/Infinity/超深。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        raise JsonParseError("禁止 UTF-8 BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise JsonParseError("非 UTF-8 输入: %s" % exc)

    def pairs(pairs_list):
        seen: set = set()
        for key, _val in pairs_list:
            if key in seen:
                raise JsonParseError("重复键: " + key)
            seen.add(key)
        return dict(pairs_list)

    def reject_constant(token):
        raise JsonParseError("禁止 NaN/Infinity: " + token)

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=reject_constant)
    except RecursionError as exc:
        raise JsonParseError("JSON 深度超过上限 %d" % FULL_MAX_JSON_DEPTH) from exc
    except json.JSONDecodeError as exc:
        raise JsonParseError("JSON 语法错误: %s" % exc) from exc
    if _full_json_depth(value) > FULL_MAX_JSON_DEPTH:
        raise JsonParseError("JSON 深度超过上限 %d" % FULL_MAX_JSON_DEPTH)
    return value


def _full_json_depth(value: Any) -> int:
    if isinstance(value, dict):
        return 1 + max((_full_json_depth(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_full_json_depth(v) for v in value), default=0)
    return 1


def _canonical_full_bytes(value: Any) -> bytes:
    """完整方言 canonical JSON bytes：sort_keys/无空白/ensure_ascii=False，允许有限 JSON number。"""
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise CanonicalError("不可 canonical 化: %s" % exc) from exc
    return text.encode("utf-8")


def _canonical_lf_full(value: Any) -> bytes:
    return _canonical_full_bytes(value) + b"\n"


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
    if isinstance(schema, dict) and schema.get(DIALECT_KEY) == DIALECT_FULL:
        return _full_validate_subschema(schema, schema, value)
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


def _compile_legacy(source_obj: Any, *, path: str = "$") -> dict:
    """旧扁平方言（无 x-schema-dialect）的编译；保持 V7-81 原始字节/错误语义不变。"""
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


def _build_sections(fields: list[dict]) -> list[dict]:
    sections: list[dict] = []
    by_name: dict[str, dict] = {}
    for field in fields:
        sec = by_name.get(field["section"])
        if sec is None:
            sec = {"name": field["section"], "field_names": []}
            by_name[field["section"]] = sec
            sections.append(sec)
        sec["field_names"].append(field["name"])
    return sections


def _node_effective_title(node: dict, ctx: dict, seen: frozenset = frozenset()) -> str | None:
    if node.get("title"):
        return node["title"]
    if id(node) in seen:
        return None
    nxt = seen | {id(node)}
    if node.get("kind") == "ref":
        return _node_effective_title(node["target"], ctx, nxt)
    if node.get("kind") == "allOf":
        for part in node.get("parts", []):
            title = _node_effective_title(part, ctx, nxt)
            if title:
                return title
    return None


def _node_effective_description(node: dict, ctx: dict, seen: frozenset = frozenset()) -> str:
    if node.get("description"):
        return node["description"]
    if id(node) in seen:
        return ""
    nxt = seen | {id(node)}
    if node.get("kind") == "ref":
        return _node_effective_description(node["target"], ctx, nxt)
    if node.get("kind") in ("allOf", "union"):
        for part in node.get("parts", node.get("variants", [])):
            desc = _node_effective_description(part, ctx, nxt)
            if desc:
                return desc
    return ""


def _node_effective_default(node: dict, ctx: dict, seen: frozenset = frozenset()) -> tuple[bool, Any]:
    if node.get("has_default"):
        return True, node.get("default")
    if id(node) in seen:
        return False, None
    nxt = seen | {id(node)}
    if node.get("kind") == "ref":
        return _node_effective_default(node["target"], ctx, nxt)
    if node.get("kind") == "allOf":
        for part in node.get("parts", []):
            has, val = _node_effective_default(part, ctx, nxt)
            if has:
                return has, val
    return False, None


def _node_enum(node: dict, ctx: dict, seen: frozenset = frozenset()) -> list | None:
    if id(node) in seen:
        return None
    nxt = seen | {id(node)}
    if node.get("kind") == "ref":
        return _node_enum(node["target"], ctx, nxt)
    if node.get("kind") in ("scalar", "any", "object", "array"):
        enum = (node.get("constraints") or {}).get("enum")
        return list(enum) if isinstance(enum, list) else None
    return None


def _node_view(node: dict, ctx: dict, seen: frozenset = frozenset()) -> tuple[str, Any]:
    if id(node) in seen:
        return "any", None
    nxt = seen | {id(node)}
    kind = node.get("kind")
    if kind == "ref":
        return _node_view(node["target"], ctx, nxt)
    if kind == "allOf":
        if _object_view(node, ctx) is not None:
            return "object", None
        types = []
        for part in node["parts"]:
            types.append(_node_view(part, ctx, nxt)[0])
        if len(set(types)) == 1 and types[0] not in ("union", "allOf", "any", "object", "array"):
            return types[0], None
        return "allOf", None
    if kind == "union":
        return "union", None
    if kind == "object":
        return "object", None
    if kind == "array":
        return "array", None
    if kind == "any":
        return "any", None
    return node.get("type", "any"), None


def _node_type_name(node: dict, ctx: dict, seen: frozenset = frozenset()) -> str:
    if id(node) in seen:
        return "any"
    nxt = seen | {id(node)}
    kind = node.get("kind")
    if kind == "ref":
        return _node_type_name(node["target"], ctx, nxt)
    if kind == "object":
        return "object"
    if kind == "array":
        return "array"
    if kind == "scalar":
        return node.get("type", "any")
    if kind == "any":
        return "any"
    if kind == "union":
        return node.get("keyword", "oneOf")
    if kind == "allOf":
        if _object_view(node, ctx) is not None:
            return "object"
        parts = {_node_type_name(part, ctx, nxt) for part in node["parts"]}
        if len(parts) == 1:
            only = next(iter(parts))
            if only not in ("object", "union", "allOf", "any"):
                return only
        return "allOf"
    return "any"


def _merge_object_views(views: list[dict], node: dict, ctx: dict) -> dict:
    merged_fields: list[dict] = []
    index: dict[str, int] = {}
    required: set[str] = set()
    aps: list[Any] = []
    patterns: list[tuple] = []
    pnames = None
    mins: list[int] = []
    maxs: list[int] = []
    for view in views:
        for field in view["fields"]:
            name = field["name"]
            if name in index:
                merged_fields[index[name]] = dict(field)
            else:
                index[name] = len(merged_fields)
                merged_fields.append(dict(field))
        required.update(view["required"])
        ap = view["additionalProperties"]
        if ap is False:
            aps.append(False)
        elif ap is not None:
            aps.append(ap)
        patterns.extend(view["patternProperties"])
        if view["propertyNames"] is not None:
            pnames = view["propertyNames"]
        c = view["constraints"]
        if "minProperties" in c:
            mins.append(c["minProperties"])
        if "maxProperties" in c:
            maxs.append(c["maxProperties"])
    for i, field in enumerate(merged_fields):
        field["required"] = field["name"] in required
        field["source_index"] = i
    merged_fields.sort(key=lambda f: (f["declared_order"] if f["declared_order"] is not None else 100000 + f["source_index"], f["source_index"]))
    for eff, field in enumerate(merged_fields):
        field["order"] = eff
        field.pop("source_index", None)
    ap_final: Any = False if False in aps else (aps[-1] if aps else None)
    constraints: dict[str, Any] = {}
    if mins:
        constraints["minProperties"] = max(mins)
    if maxs:
        constraints["maxProperties"] = min(maxs)
    return {
        "node": node, "fields": merged_fields, "sections": _build_sections(merged_fields),
        "required": [f["name"] for f in merged_fields if f["required"]],
        "additionalProperties": ap_final, "patternProperties": patterns, "propertyNames": pnames,
        "constraints": constraints, "merged": True,
    }


def _object_view(node: dict, ctx: dict, seen: frozenset = frozenset()) -> dict | None:
    if id(node) in seen:
        return None
    nxt = seen | {id(node)}
    kind = node.get("kind")
    if kind == "object":
        return {
            "node": node, "fields": node.get("fields", []), "sections": node.get("sections", []),
            "required": list(node.get("required", [])),
            "additionalProperties": node.get("additionalProperties"),
            "patternProperties": list(node.get("patternProperties", [])),
            "propertyNames": node.get("propertyNames"),
            "constraints": dict(node.get("constraints", {})), "merged": False,
        }
    if kind == "ref":
        return _object_view(node["target"], ctx, nxt)
    if kind == "allOf":
        views = []
        for part in node["parts"]:
            view = _object_view(part, ctx, nxt)
            if view is None:
                return None
            views.append(view)
        return _merge_object_views(views, node, ctx)
    return None


_LOWER_CONSTRAINTS = frozenset({"minLength", "minItems", "minProperties", "minContains", "minimum", "exclusiveMinimum"})
_UPPER_CONSTRAINTS = frozenset({"maxLength", "maxItems", "maxProperties", "maxContains", "maximum", "exclusiveMaximum"})


def _merge_constraint_dict(dst: dict, src: dict) -> None:
    for key, val in src.items():
        if key not in dst:
            dst[key] = val
        elif key in _LOWER_CONSTRAINTS and _is_number(dst[key]) and _is_number(val):
            dst[key] = max(dst[key], val)
        elif key in _UPPER_CONSTRAINTS and _is_number(dst[key]) and _is_number(val):
            dst[key] = min(dst[key], val)
        elif key == "uniqueItems":
            dst[key] = bool(dst[key] or val)
        elif key in ("enum", "const"):
            continue
        elif key in ("pattern", "format"):
            if dst[key] != val:
                dst[key] = val
        else:
            dst[key] = val


def _effective_constraints(node: dict, ctx: dict, seen: frozenset = frozenset()) -> dict:
    if id(node) in seen:
        return {}
    nxt = seen | {id(node)}
    kind = node.get("kind")
    if kind == "ref":
        return _effective_constraints(node["target"], ctx, nxt)
    if kind in ("scalar", "object", "array", "any"):
        return dict(node.get("constraints", {}))
    if kind == "union":
        return {}
    if kind == "allOf":
        view = _object_view(node, ctx)
        if view is not None:
            return dict(view["constraints"])
        merged: dict[str, Any] = {}
        for part in node["parts"]:
            _merge_constraint_dict(merged, _effective_constraints(part, ctx, nxt))
        return merged
    return {}


def _json_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _validate_xform_full(name: str, spec: dict, node: dict, path: str, ctx: dict) -> dict:
    xform = spec.get("x-form", {})
    view_type, _ = _node_view(node, ctx)
    enum = _node_enum(node, ctx)
    enum_scalar = enum is not None and all(_json_scalar(v) for v in enum)
    if "widget" in xform:
        widget = xform["widget"]
        if widget not in WIDGETS_FULL:
            raise _bad("x-form.widget 不受支持: %r（允许 %s）" % (widget, list(WIDGETS_FULL)), path + ".x-form.widget")
    else:
        if enum_scalar:
            widget = "select"
        elif view_type == "object":
            widget = "group"
        elif view_type == "array":
            widget = "array"
        elif view_type == "string":
            widget = "text"
        elif view_type in ("integer", "number"):
            widget = "number"
        elif view_type == "boolean":
            widget = "checkbox"
        elif view_type == "null":
            widget = "hidden"
        elif view_type in ("union", "allOf"):
            widget = "group"
        else:
            widget = "text"
    if widget in ("text", "textarea", "email") and view_type != "string" and view_type != "any":
        raise _bad("widget=%s 只适用于 string 字段" % widget, path + ".x-form.widget")
    if widget in ("text", "textarea", "email") and view_type == "any" and widget == "email":
        raise _bad("widget=%s 只适用于 string 字段" % widget, path + ".x-form.widget")
    if widget == "number" and view_type not in ("integer", "number"):
        raise _bad("widget=number 只适用于 integer|number 字段", path + ".x-form.widget")
    if widget == "checkbox" and view_type != "boolean":
        raise _bad("widget=checkbox 只适用于 boolean 字段", path + ".x-form.widget")
    if widget == "group" and view_type not in ("object", "union", "allOf"):
        raise _bad("widget=group 只适用于 object/anyOf/oneOf/allOf 字段", path + ".x-form.widget")
    if widget == "array" and view_type != "array":
        raise _bad("widget=array 只适用于 array 字段", path + ".x-form.widget")
    if widget == "hidden" and view_type not in ("null", "any"):
        raise _bad("widget=hidden 只适用于 null 字段", path + ".x-form.widget")
    if widget in ("select", "radio"):
        if enum is None:
            raise _bad("widget=%s 需要字段声明 enum" % widget, path + ".x-form.widget")
        if not enum_scalar:
            raise _bad("widget=%s 仅适用于标量 enum 字段" % widget, path + ".x-form.widget")
    elif enum_scalar:
        raise _bad("字段声明 enum 时 widget 必须是 select 或 radio（按源取默认 select）", path + ".x-form.widget")
    options_in = xform.get("options")
    if options_in is not None and widget not in ("select", "radio"):
        raise _bad("x-form.options 仅用于 widget=select|radio 的 enum 字段", path + ".x-form.options")
    labels: dict[str, str] = {}
    if options_in is not None:
        if not isinstance(options_in, list) or not (1 <= len(options_in) <= 64):
            raise _bad("x-form.options 必须是 1..64 项的数组", path + ".x-form.options")
        if enum is None:
            raise _bad("x-form.options 需要字段声明 enum", path + ".x-form.options")
        for i, opt in enumerate(options_in):
            opath = "%s.x-form.options[%d]" % (path, i)
            if not isinstance(opt, dict) or set(opt) != {"value", "label"}:
                raise _bad("option 必须是 {value,label} 且无多余字段", opath)
            val = opt["value"]
            if not isinstance(opt["label"], str) or not opt["label"].strip() or len(opt["label"]) > 80:
                raise _bad("option.label 必须是非空字符串且 <=80 字符", opath + ".label")
            if not _json_scalar(val):
                raise _bad("option.value 必须是 JSON 标量（string|number|boolean|null）", opath + ".value")
            if not any(_json_equal_deep(val, choice) for choice in enum):
                raise _bad("option.value %r 不在 schema.enum 中" % (val,), opath + ".value")
            key = _json_key(val)
            if key in labels:
                raise _bad("option.value 重复: %r" % (val,), opath + ".value")
            labels[key] = opt["label"]
        if len(labels) != len(enum):
            raise _bad("x-form.options 的 value 集合必须与 enum 完全一致（%d != %d）" % (len(labels), len(enum)), path + ".x-form.options")
    options: list[dict] = []
    if enum is not None and enum_scalar:
        for choice in enum:
            key = _json_key(choice)
            options.append({"value": choice, "label": labels.get(key, str(choice))})
    return {"widget": widget, "label": xform.get("label"), "section": xform.get("section"),
            "order": xform.get("order"), "options": options}


def _build_full_object_fields(node: dict, ctx: dict) -> None:
    fields: list[dict] = []
    required_set = set(node.get("required", []))
    for index, (name, prop_spec, child, fpath) in enumerate(node.get("raw_props", [])):
        xform = _validate_xform_full(name, prop_spec, child, fpath, ctx)
        if "default" in prop_spec:
            has_default, default = True, prop_spec["default"]
        else:
            has_default, default = _node_effective_default(child, ctx)
        desc = prop_spec.get("description")
        if desc is None:
            desc = _node_effective_description(child, ctx)
        title = _node_effective_title(child, ctx)
        label = xform["label"] or title or name
        section = xform["section"] or "General"
        fields.append({
            "name": name, "label": label, "type": _node_type_name(child, ctx), "required": name in required_set,
            "description": desc or "", "widget": xform["widget"], "section": section,
            "declared_order": xform["order"], "source_index": index, "options": xform["options"],
            "constraints": _effective_constraints(child, ctx), "has_default": has_default,
            "default": default, "node": child,
        })
    fields.sort(key=lambda f: (f["declared_order"] if f["declared_order"] is not None else 100000 + f["source_index"], f["source_index"]))
    for effective, field in enumerate(fields):
        field["order"] = effective
        field.pop("source_index", None)
    node["fields"] = fields
    node["sections"] = _build_sections(fields)




# ------------------------------------------------------------------ full dialect (x-schema-dialect=full)
FULL_NODE_KEYS = frozenset({
    "$ref", "type", "title", "description", "default", "examples", "x-form",
    "enum", "const", "minLength", "maxLength", "pattern", "format",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "properties", "required", "additionalProperties", "patternProperties", "propertyNames",
    "minProperties", "maxProperties", "items", "minItems", "maxItems", "uniqueItems",
    "contains", "minContains", "maxContains", "anyOf", "oneOf", "allOf",
})
FULL_ROOT_KEYS = frozenset({
    "$schema", "$id", "title", "version", "description", "type", "properties", "required",
    "additionalProperties", "examples", DIALECT_KEY, "$defs", "patternProperties",
    "propertyNames", "minProperties", "maxProperties",
})
FULL_ROOT_REQUIRED = ("$schema", "$id", "title", "version", "type", "properties", "examples")
FULL_ANNOTATION_KEYS = frozenset({"title", "description", "default", "examples", "x-form"})
DEF_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,47}$")
FULL_DISPLAY_NAMES = {
    "str", "int", "float", "bool", "list", "dict", "Any", "Literal", "NotRequired", "Required",
    "TypedDict", "Union", "Optional", "None", "Schema", "ForwardRef",
}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _json_equal_deep(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_json_equal_deep(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_json_equal_deep(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _json_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _canonical_ref(ref: str) -> str:
    if ref == "#":
        return "#"
    tokens = ref[2:].split("/")
    return "#/" + "/".join(_pointer(tok.replace("~1", "/").replace("~0", "~")) for tok in tokens)


def _resolve_local_ref(root: dict, ref: str) -> Any:
    if ref == "#":
        return root
    node: Any = root
    for raw in ref[2:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            return None
    return node


def _path_from_pointer(pointer: str) -> str:
    if pointer == "#":
        return "$"
    return "$." + ".".join(tok.replace("~1", "/").replace("~0", "~") for tok in pointer[2:].split("/"))


def _check_meta(spec: dict, path: str) -> None:
    if "title" in spec and (not isinstance(spec["title"], str) or not spec["title"].strip() or len(spec["title"]) > 80):
        raise _bad("title 必须是非空字符串且 <=80 字符", path + ".title")
    if "description" in spec and (not isinstance(spec["description"], str) or len(spec["description"]) > 500):
        raise _bad("description 必须是 <=500 字符的字符串", path + ".description")
    if "x-form" in spec:
        xf = spec["x-form"]
        if not isinstance(xf, dict):
            raise _bad("x-form 必须是对象", path + ".x-form")
        unknown = sorted(set(xf) - XFORM_KEYS)
        if unknown:
            raise _bad("x-form 含不支持的字段 %s" % unknown, path + ".x-form." + unknown[0])
        if "label" in xf and (not isinstance(xf["label"], str) or not xf["label"].strip() or len(xf["label"]) > 80):
            raise _bad("x-form.label 必须是非空字符串且 <=80 字符", path + ".x-form.label")
        if "section" in xf and (not isinstance(xf["section"], str) or not xf["section"].strip() or len(xf["section"]) > 60):
            raise _bad("x-form.section 必须是非空字符串且 <=60 字符", path + ".x-form.section")
        if "order" in xf and (not _is_int(xf["order"]) or xf["order"] < 0 or xf["order"] > 999):
            raise _bad("x-form.order 必须是 0..999 整数", path + ".x-form.order")


def _infer_type_for_no_type(spec: dict, ctx: dict) -> str:
    if any(k in spec for k in ("properties", "required", "additionalProperties", "patternProperties", "propertyNames",
                               "minProperties", "maxProperties")):
        return "object"
    if any(k in spec for k in ("items", "minItems", "maxItems", "uniqueItems", "contains", "minContains", "maxContains")):
        return "array"
    values = None
    if "enum" in spec and isinstance(spec["enum"], list) and spec["enum"]:
        values = list(spec["enum"])
    elif "const" in spec:
        values = [spec["const"]]
    if values is not None:
        kinds = set()
        for val in values:
            if val is None:
                kinds.add("null")
            elif isinstance(val, bool):
                kinds.add("boolean")
            elif isinstance(val, int):
                kinds.add("integer")
            elif isinstance(val, float):
                kinds.add("number")
            elif isinstance(val, str):
                kinds.add("string")
            elif isinstance(val, list):
                kinds.add("array")
            else:
                kinds.add("object")
        if kinds == {"integer", "number"}:
            return "number"
        if len(kinds) == 2 and "null" in kinds:
            return next(k for k in kinds if k != "null")
        if len(kinds) == 1:
            return next(iter(kinds))
    return "any"


def _compile_at(ctx: dict, pointer: str, spec: Any, path: str, active_refs: frozenset) -> dict:
    cache = ctx["cache"]
    if pointer in cache:
        return cache[pointer]
    node: dict = {}
    cache[pointer] = node
    ctx["nodes"].append(node)
    _compile_node_into(node, spec, pointer, path, active_refs | {pointer}, ctx)
    return node


def _compile_node_into(node: dict, spec: Any, pointer: str, path: str, active_refs: frozenset, ctx: dict, root: bool = False) -> None:
    if not isinstance(spec, dict):
        raise _bad("schema 节点必须是对象", path)
    unknown = sorted(set(spec) - FULL_NODE_KEYS)
    if unknown:
        raise _bad("source schema 含不支持的关键字: %s" % unknown[0], path + "." + unknown[0])
    node["pointer"] = pointer
    node["spec"] = spec
    _check_meta(spec, path)
    node["title"] = spec.get("title")
    node["description"] = spec.get("description", "")
    node["has_default"] = "default" in spec
    node["default"] = spec.get("default")
    node["examples"] = list(spec["examples"]) if isinstance(spec.get("examples"), list) else []
    node["constraints"] = {}
    node["nullable"] = False
    if "$ref" in spec:
        extra = sorted(set(spec) - {"$ref"} - FULL_ANNOTATION_KEYS)
        if extra:
            raise _bad("与 $ref 同级的校验关键字不受支持: %s" % extra[0], path + "." + extra[0])
        ref = spec["$ref"]
        if not isinstance(ref, str) or not (ref == "#" or ref.startswith("#/")):
            raise _bad("$ref 必须是本地 JSON Pointer（# 或 #/...）", path + ".$ref")
        target_raw = _resolve_local_ref(ctx["source"], ref)
        if target_raw is None:
            raise _bad("$ref 无法解析到 source 内的节点: %s" % ref, path + ".$ref")
        ref_ptr = _canonical_ref(ref)
        if ref_ptr in active_refs:
            raise _bad("循环 $ref 未经 properties/items 消费数据（不支持同层递归引用）", path + ".$ref")
        target = _compile_at(ctx, ref_ptr, target_raw, _path_from_pointer(ref_ptr), active_refs)
        node.update({"kind": "ref", "type": "ref", "ref": ref_ptr, "target": target})
        _check_node_values(node, spec, path, ctx)
        return
    comps = [key for key in ("anyOf", "oneOf", "allOf") if key in spec]
    if comps:
        key = comps[0]
        if len(comps) > 1:
            raise _bad("anyOf/oneOf/allOf 不能在同一节点并用", path + "." + comps[1])
        allowed = {key} | FULL_ANNOTATION_KEYS
        extra = sorted(set(spec) - allowed)
        if extra:
            raise _bad("组合节点不支持同级关键字: %s" % extra[0], path + "." + extra[0])
        arr = spec[key]
        if not isinstance(arr, list) or not (1 <= len(arr) <= 16):
            raise _bad("%s 必须是 1..16 个 schema 的数组" % key, path + "." + key)
        children = []
        for i, sub in enumerate(arr):
            child = _compile_at(ctx, pointer + "/" + key + "/" + str(i), sub, path + "." + key + "[%d]" % i, active_refs)
            children.append(child)
        if key == "allOf":
            node.update({"kind": "allOf", "type": "allOf", "parts": children})
        else:
            node.update({"kind": "union", "type": key, "keyword": key, "variants": children})
        _check_node_values(node, spec, path, ctx)
        return
    raw_type = spec.get("type")
    nullable = False
    if isinstance(raw_type, list):
        if not raw_type or len(raw_type) > 2 or len(set(raw_type)) != len(raw_type) or not all(isinstance(x, str) for x in raw_type):
            raise _bad("type 数组必须是 [T, \"null\"] 或单元素类型数组", path + ".type")
        bad_types = [x for x in raw_type if x not in FULL_TYPES]
        if bad_types:
            raise _bad("type 不受支持: %r（允许 %s）" % (bad_types[0], list(FULL_TYPES)), path + ".type")
        if len(raw_type) == 2:
            if "null" not in raw_type:
                raise _bad("type 数组仅支持可空联合 [T, \"null\"]；其它联合请用 anyOf/oneOf", path + ".type")
            base_type = next(x for x in raw_type if x != "null")
            nullable = True
        else:
            base_type = raw_type[0]
    elif raw_type is None:
        base_type = _infer_type_for_no_type(spec, ctx)
    elif isinstance(raw_type, str):
        if raw_type not in FULL_TYPES:
            raise _bad("type 不受支持: %r（允许 %s）" % (raw_type, list(FULL_TYPES)), path + ".type")
        base_type = raw_type
    else:
        raise _bad("type 必须是字符串或类型数组", path + ".type")
    if root and base_type != "object":
        raise _bad("只支持顶层 type=object 的 schema", path + ".type")
    common = {"type", "enum", "const"} | FULL_ANNOTATION_KEYS
    allowed_by_type = {
        "string": common | {"minLength", "maxLength", "pattern", "format"},
        "integer": common | {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"},
        "number": common | {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"},
        "boolean": common, "null": common, "any": common,
        "object": common | {"properties", "required", "additionalProperties", "patternProperties",
                            "propertyNames", "minProperties", "maxProperties"},
        "array": common | {"items", "minItems", "maxItems", "uniqueItems", "contains", "minContains", "maxContains"},
    }
    extra = sorted(set(spec) - allowed_by_type[base_type])
    if extra:
        key = extra[0]
        if key in ("pattern", "minLength", "maxLength", "format"):
            raise _bad("关键字 %s 仅适用于 string 字段（当前 type=%s）" % (key, base_type), path + "." + key)
        if key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"):
            raise _bad("关键字 %s 仅适用于 integer|number 字段（当前 type=%s）" % (key, base_type), path + "." + key)
        raise _bad("关键字 %s 仅适用于其它类型的字段（当前 type=%s）" % (key, base_type), path + "." + key)
    node["type"] = base_type
    node["nullable"] = nullable
    if base_type == "string":
        node["kind"] = "scalar"
        _compile_string_constraints(node, spec, path)
    elif base_type in ("integer", "number"):
        node["kind"] = "scalar"
        _compile_number_constraints(node, spec, path)
    elif base_type in ("boolean", "null"):
        node["kind"] = "scalar"
    elif base_type == "any":
        node["kind"] = "any"
    elif base_type == "array":
        node["kind"] = "array"
        _compile_array_node(node, spec, pointer, path, active_refs, ctx)
    else:
        node["kind"] = "object"
        _compile_object_node(node, spec, pointer, path, active_refs, ctx, root)
    _compile_enum_const(node, spec, path, ctx)
    _check_node_values(node, spec, path, ctx)


def _compile_string_constraints(node: dict, spec: dict, path: str) -> None:
    constraints = node["constraints"]
    for key in ("minLength", "maxLength"):
        if key in spec:
            if not _is_int(spec[key]) or spec[key] < 0:
                raise _bad("%s 必须是 >=0 的整数" % key, path + "." + key)
            constraints[key] = spec[key]
    if "minLength" in constraints and "maxLength" in constraints and constraints["minLength"] > constraints["maxLength"]:
        raise _bad("minLength 不能大于 maxLength", path + ".minLength")
    if "pattern" in spec:
        if not isinstance(spec["pattern"], str) or not (1 <= len(spec["pattern"]) <= 300):
            raise _bad("pattern 必须是 1..300 字符的字符串", path + ".pattern")
        try:
            re.compile(spec["pattern"])
        except re.error as exc:
            raise _bad("pattern 不是合法正则: %s" % exc, path + ".pattern")
        constraints["pattern"] = spec["pattern"]
    if "format" in spec:
        if not isinstance(spec["format"], str) or spec["format"] not in FULL_FORMATS:
            raise _bad("format 不受支持: %r（允许 %s）" % (spec["format"], list(FULL_FORMATS)), path + ".format")
        constraints["format"] = spec["format"]


def _compile_number_constraints(node: dict, spec: dict, path: str) -> None:
    constraints = node["constraints"]
    for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"):
        if key not in spec:
            continue
        val = spec[key]
        if not _is_number(val):
            raise _bad("%s 必须是 JSON number" % key, path + "." + key)
        if key == "multipleOf" and not val > 0:
            raise _bad("multipleOf 必须大于 0", path + ".multipleOf")
        constraints[key] = val
    if "minimum" in constraints and "maximum" in constraints and constraints["minimum"] > constraints["maximum"]:
        raise _bad("minimum 不能大于 maximum", path + ".minimum")
    if "minimum" in constraints and "exclusiveMaximum" in constraints and constraints["minimum"] >= constraints["exclusiveMaximum"]:
        raise _bad("minimum 必须小于 exclusiveMaximum", path + ".minimum")
    if "exclusiveMinimum" in constraints and "maximum" in constraints and constraints["exclusiveMinimum"] >= constraints["maximum"]:
        raise _bad("exclusiveMinimum 必须小于 maximum", path + ".exclusiveMinimum")
    if "exclusiveMinimum" in constraints and "exclusiveMaximum" in constraints and constraints["exclusiveMinimum"] >= constraints["exclusiveMaximum"]:
        raise _bad("exclusiveMinimum 必须小于 exclusiveMaximum", path + ".exclusiveMinimum")


def _compile_array_node(node: dict, spec: dict, pointer: str, path: str, active_refs: frozenset, ctx: dict) -> None:
    constraints = node["constraints"]
    if "items" in spec:
        if not isinstance(spec["items"], dict):
            raise _bad("items 必须是单个 schema 对象（不支持 tuple 形式）", path + ".items")
        node["items"] = _compile_at(ctx, pointer + "/items", spec["items"], path + ".items", frozenset())
    else:
        node["items"] = None
    for key in ("minItems", "maxItems", "minContains", "maxContains"):
        if key in spec:
            if not _is_int(spec[key]) or spec[key] < 0:
                raise _bad("%s 必须是 >=0 的整数" % key, path + "." + key)
            constraints[key] = spec[key]
    if "minItems" in constraints and "maxItems" in constraints and constraints["minItems"] > constraints["maxItems"]:
        raise _bad("minItems 不能大于 maxItems", path + ".minItems")
    if "uniqueItems" in spec:
        if not isinstance(spec["uniqueItems"], bool):
            raise _bad("uniqueItems 必须是布尔值", path + ".uniqueItems")
        constraints["uniqueItems"] = spec["uniqueItems"]
    if "contains" in spec:
        if not isinstance(spec["contains"], dict):
            raise _bad("contains 必须是 schema 对象", path + ".contains")
        node["contains"] = _compile_at(ctx, pointer + "/contains", spec["contains"], path + ".contains", frozenset())
    else:
        node["contains"] = None
        if "minContains" in spec or "maxContains" in spec:
            raise _bad("minContains/maxContains 需要同时声明 contains", path + ".contains")
    if "minContains" in constraints and "maxContains" in constraints and constraints["minContains"] > constraints["maxContains"]:
        raise _bad("minContains 不能大于 maxContains", path + ".minContains")


def _compile_object_node(node: dict, spec: dict, pointer: str, path: str, active_refs: frozenset, ctx: dict, root: bool) -> None:
    constraints = node["constraints"]
    props = spec.get("properties", {})
    if not isinstance(props, dict):
        raise _bad("properties 必须是对象", path + ".properties")
    if root and not (1 <= len(props) <= 64):
        raise _bad("properties 必须是 1..64 个字段的对象", path + ".properties")
    if not root and len(props) > 64:
        raise _bad("properties 最多 64 个字段", path + ".properties")
    raw_props = []
    for name, prop_spec in props.items():
        if not isinstance(name, str) or not KEYWORD_RE.match(name) or keyword.iskeyword(name) or name.startswith("__"):
            raise _bad("字段名必须是合法 Python 标识符且非关键字/双下划线开头: %r" % (name,), path + ".properties." + str(name))
        fpath = path + ".properties." + name
        if not isinstance(prop_spec, dict):
            raise _bad("字段 %s 的 schema 必须是对象" % name, fpath)
        child = _compile_at(ctx, pointer + "/properties/" + _pointer(name), prop_spec, fpath, frozenset())
        raw_props.append((name, prop_spec, child, fpath))
    node["raw_props"] = raw_props
    required = spec.get("required", [])
    if not isinstance(required, list):
        raise _bad("required 必须是字符串数组", path + ".required")
    for i, name in enumerate(required):
        if not isinstance(name, str):
            raise _bad("required[%d] 必须是字符串" % i, path + ".required[%d]" % i)
        if name not in props:
            raise _bad("required 引用了不存在的字段: %r" % name, path + ".required[%d]" % i)
    if len(set(required)) != len(required):
        raise _bad("required 含重复字段", path + ".required")
    node["required"] = list(required)
    ap = spec.get("additionalProperties", None)
    if ap is None:
        node["additionalProperties"] = None
    elif ap is False:
        node["additionalProperties"] = False
    elif isinstance(ap, dict):
        node["additionalProperties"] = _compile_at(ctx, pointer + "/additionalProperties", ap, path + ".additionalProperties", frozenset())
    else:
        raise _bad("additionalProperties 必须是 false 或 schema 对象", path + ".additionalProperties")
    patterns = spec.get("patternProperties")
    pattern_props = []
    if patterns is not None:
        if not isinstance(patterns, dict) or len(patterns) > 32:
            raise _bad("patternProperties 必须是对象（最多 32 条）", path + ".patternProperties")
        for pat, pspec in patterns.items():
            ppath = path + ".patternProperties." + str(pat)
            if not isinstance(pat, str) or not (1 <= len(pat) <= 300):
                raise _bad("patternProperties 的键必须是 1..300 字符的正则", ppath)
            try:
                re.compile(pat)
            except re.error as exc:
                raise _bad("patternProperties 的键不是合法正则: %s" % exc, ppath)
            if not isinstance(pspec, dict):
                raise _bad("patternProperties 的值必须是 schema 对象", ppath)
            child = _compile_at(ctx, pointer + "/patternProperties/" + _pointer(pat), pspec, ppath, frozenset())
            pattern_props.append((pat, child))
    node["patternProperties"] = pattern_props
    if "propertyNames" in spec:
        if not isinstance(spec["propertyNames"], dict):
            raise _bad("propertyNames 必须是 schema 对象", path + ".propertyNames")
        node["propertyNames"] = _compile_at(ctx, pointer + "/propertyNames", spec["propertyNames"], path + ".propertyNames", frozenset())
    else:
        node["propertyNames"] = None
    for key in ("minProperties", "maxProperties"):
        if key in spec:
            if not _is_int(spec[key]) or spec[key] < 0:
                raise _bad("%s 必须是 >=0 的整数" % key, path + "." + key)
            constraints[key] = spec[key]
    if "minProperties" in constraints and "maxProperties" in constraints and constraints["minProperties"] > constraints["maxProperties"]:
        raise _bad("minProperties 不能大于 maxProperties", path + ".minProperties")


def _compile_enum_const(node: dict, spec: dict, path: str, ctx: dict) -> None:
    constraints = node["constraints"]
    if "enum" in spec:
        enum = spec["enum"]
        if not isinstance(enum, list) or not (1 <= len(enum) <= 64):
            raise _bad("enum 必须是 1..64 项的数组", path + ".enum")
        for i in range(len(enum)):
            for j in range(i + 1, len(enum)):
                if _json_equal_deep(enum[i], enum[j]):
                    raise _bad("enum 含重复值", path + ".enum")
        probe = {k: v for k, v in spec.items() if k not in ("enum", "const")}
        for i, item in enumerate(enum):
            errs = _full_validate_subschema(ctx["source"], probe, item)
            if errs:
                raise _bad("enum[%d] 与字段约束不自洽: %s" % (i, errs[0]["message"]), path + ".enum[%d]" % i)
        constraints["enum"] = list(enum)
    if "const" in spec:
        probe = {k: v for k, v in spec.items() if k != "const"}
        errs = _full_validate_subschema(ctx["source"], probe, spec["const"])
        if errs:
            raise _bad("const 与字段约束不自洽: %s" % errs[0]["message"], path + ".const")
        constraints["const"] = spec["const"]


def _check_node_values(node: dict, spec: dict, path: str, ctx: dict) -> None:
    constraints = node["constraints"]
    if "enum" in spec and "enum" not in constraints:
        raise _bad("enum 必须是 1..64 项的数组", path + ".enum")
    if "default" in spec:
        errs = _full_validate_subschema(ctx["source"], spec, spec["default"])
        if errs:
            raise _bad("default 与字段约束不自洽: " + errs[0]["message"], path + ".default")
    if "examples" in spec:
        if not isinstance(spec["examples"], list) or not (1 <= len(spec["examples"]) <= 10):
            raise _bad("examples 必须是 1..10 项的数组", path + ".examples")
        for i, example in enumerate(spec["examples"]):
            errs = _full_validate_subschema(ctx["source"], spec, example)
            if errs:
                raise _bad("examples[%d] 不是合法样例: %s (%s)" % (i, errs[0]["message"], errs[0]["path"]),
                           path + ".examples[%d]" % i)


def _compile_full(source_obj: Any, *, path: str = "$") -> dict:
    if not isinstance(source_obj, dict):
        raise _bad("source schema 顶层必须是 JSON 对象", path)
    unknown = sorted(set(source_obj) - FULL_ROOT_KEYS)
    if unknown:
        raise _bad("source schema 含不支持的关键字: %s" % unknown[0], path + "." + unknown[0])
    missing = [key for key in FULL_ROOT_REQUIRED if key not in source_obj]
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
    props = source_obj["properties"]
    if not isinstance(props, dict) or not (1 <= len(props) <= 64):
        raise _bad("properties 必须是 1..64 个字段的对象", path + ".properties")
    examples = source_obj["examples"]
    if not isinstance(examples, list) or not (1 <= len(examples) <= 5):
        raise _bad("examples 必须是 1..5 个对象的数组（供 docs 示例与有效样例）", path + ".examples")
    defs = source_obj.get("$defs", {})
    if not isinstance(defs, dict) or len(defs) > 64:
        raise _bad("$defs 必须是对象（最多 64 条）", path + ".$defs")
    for dname in defs:
        if not isinstance(dname, str) or not DEF_NAME_RE.match(dname):
            raise _bad("$defs 的键必须是 ^[A-Za-z_][A-Za-z0-9_-]{0,47}$: %r" % (dname,), path + ".$defs." + str(dname))
    ctx: dict = {"source": source_obj, "cache": {}, "nodes": []}
    root_spec = {k: v for k, v in source_obj.items() if k not in ("$schema", "$id", "title", "version", "description", "$defs", DIALECT_KEY)}
    root_node = _compile_at(ctx, "#", root_spec, "$", frozenset())
    root_node["type"] = "object"
    root_node["kind"] = "object"
    for dname in sorted(defs):
        dptr = "#/$defs/" + _pointer(dname)
        _compile_at(ctx, dptr, defs[dname], "$.$defs." + dname, frozenset())
    for node in ctx["nodes"]:
        if node.get("kind") == "object":
            _build_full_object_fields(node, ctx)
    for i, example in enumerate(examples):
        if not isinstance(example, dict):
            raise _bad("examples[%d] 必须是对象" % i, path + ".examples[%d]" % i)
        errs = validate_instance(source_obj, example)
        if errs:
            raise _bad("examples[%d] 不是合法样例: %s (%s)" % (i, errs[0]["message"], errs[0]["path"]),
                       path + ".examples[%d]" % i)
    slug = sid.split(":", 1)[1]
    class_name = "".join(part[:1].upper() + part[1:] for part in re.split(r"[-_]", slug) if part)
    if not class_name or class_name[0].isdigit():
        class_name = "Schema" + class_name
    if class_name in FULL_DISPLAY_NAMES:
        class_name += "Model"
    return {
        "dialect": DIALECT_FULL, "id": sid, "slug": slug, "class_name": class_name, "title": title,
        "version": version, "description": description, "fields": root_node["fields"],
        "sections": root_node["sections"], "required": list(root_node.get("required", [])),
        "examples": examples, "source": source_obj, "root": root_node, "defs": defs,
    }


def compile_schema(source_obj: Any, *, path: str = "$") -> dict:
    """校验 source schema 并编译为规范模型。x-schema-dialect=full 启用完整方言；否则旧扁平方言。非法→NF-SCG-001。"""
    if isinstance(source_obj, dict) and source_obj.get(DIALECT_KEY) == DIALECT_FULL:
        return _compile_full(source_obj, path=path)
    return _compile_legacy(source_obj, path=path)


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
    if "format" in constraints:
        parts.append("format=" + str(constraints["format"]))
    if "minimum" in constraints:
        parts.append("minimum=" + str(constraints["minimum"]))
    if "maximum" in constraints:
        parts.append("maximum=" + str(constraints["maximum"]))
    if "exclusiveMinimum" in constraints:
        parts.append("exclusiveMinimum=" + str(constraints["exclusiveMinimum"]))
    if "exclusiveMaximum" in constraints:
        parts.append("exclusiveMaximum=" + str(constraints["exclusiveMaximum"]))
    if "multipleOf" in constraints:
        parts.append("multipleOf=" + str(constraints["multipleOf"]))
    if "minItems" in constraints:
        parts.append("minItems=" + str(constraints["minItems"]))
    if "maxItems" in constraints:
        parts.append("maxItems=" + str(constraints["maxItems"]))
    if "uniqueItems" in constraints:
        parts.append("uniqueItems=" + ("true" if constraints["uniqueItems"] else "false"))
    if "minContains" in constraints:
        parts.append("minContains=" + str(constraints["minContains"]))
    if "maxContains" in constraints:
        parts.append("maxContains=" + str(constraints["maxContains"]))
    if "minProperties" in constraints:
        parts.append("minProperties=" + str(constraints["minProperties"]))
    if "maxProperties" in constraints:
        parts.append("maxProperties=" + str(constraints["maxProperties"]))
    if "enum" in constraints:
        parts.append("enum=" + " / ".join(repr(v) for v in constraints["enum"]))
    if "const" in constraints:
        parts.append("const=" + repr(constraints["const"]))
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


# ------------------------------------------------------------------ full dialect generators
FULL_FORM_MAX_DEPTH = 4
BT = chr(96)
BT3 = BT * 3
STRUCTURAL_FORM_KEYS = ("fields", "sections", "items", "variants", "allOf", "recursive", "ref",
                        "additionalProperties", "additionalPropertiesSchema", "patternProperties",
                        "propertyNames", "contains", "nullable")


def _camel(text: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", text) if p]
    out = "".join(p[:1].upper() + p[1:] for p in parts)
    return out or "Node"


def _safe_class_name(name: str) -> str:
    if not name or name[0].isdigit():
        name = "Schema" + name
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        name = re.sub(r"[^A-Za-z0-9_]", "_", name)
    if not name or name[0].isdigit():
        name = "Schema" + name
    if keyword.iskeyword(name) or name in FULL_DISPLAY_NAMES:
        name += "Model"
    return name


def _ensure_class(ctx: dict, node: dict, view: dict, hint: str) -> str:
    key = node["pointer"] + ("#merged" if view.get("merged") else "")
    classes = ctx["classes"]
    if key in classes:
        return classes[key]["name"]
    model = ctx["model"]
    pointer = node["pointer"]
    if pointer == "#":
        base = model["class_name"]
    elif pointer.startswith("#/$defs/"):
        base = _camel(pointer[len("#/$defs/"):].replace("~1", "/").replace("~0", "~"))
    else:
        base = hint or _camel(pointer.replace("/", "_"))
    base = _safe_class_name(base)
    name = base
    suffix = 2
    while name in ctx["used_names"]:
        name = base + str(suffix)
        suffix += 1
    ctx["used_names"].add(name)
    entry = {"name": name, "rows": []}
    classes[key] = entry
    rows = []
    for field in view["fields"]:
        child_hint = name + _camel(field["name"])
        rows.append((field["name"], _full_annotation(field["node"], ctx, child_hint), field["required"]))
    entry["rows"] = rows
    return name


def _full_annotation(node: dict, ctx: dict, hint: str, seen: frozenset = frozenset()) -> str:
    if id(node) in seen:
        return "Any"
    nxt = seen | {id(node)}
    kind = node.get("kind")
    if kind == "ref":
        base = _full_annotation(node["target"], ctx, hint, nxt)
    elif kind == "object":
        view = _object_view(node, ctx)
        if view is None:
            base = "dict[str, Any]"
        elif not view["fields"]:
            ap = view["additionalProperties"]
            patterns = view["patternProperties"]
            if isinstance(ap, dict):
                val = _full_annotation(ap, ctx, hint + "Value", nxt)
            elif patterns:
                val = _full_annotation(patterns[0][1], ctx, hint + "Pattern", nxt)
            else:
                val = "Any"
            base = "dict[str, " + val + "]"
        else:
            base = chr(34) + _ensure_class(ctx, node, view, hint) + chr(34)
    elif kind == "array":
        item = node.get("items")
        if item is None:
            base = "list[Any]"
        else:
            base = "list[" + _full_annotation(item, ctx, hint + "Item", nxt) + "]"
    elif kind == "allOf":
        view = _object_view(node, ctx)
        if view is not None:
            if view["fields"]:
                base = chr(34) + _ensure_class(ctx, node, view, hint) + chr(34)
            else:
                ap = view["additionalProperties"]
                patterns = view["patternProperties"]
                if isinstance(ap, dict):
                    val = _full_annotation(ap, ctx, hint + "Value", nxt)
                elif patterns:
                    val = _full_annotation(patterns[0][1], ctx, hint + "Pattern", nxt)
                else:
                    val = "Any"
                base = "dict[str, " + val + "]"
        else:
            parts = []
            for part in node["parts"]:
                expr = _full_annotation(part, ctx, hint, nxt)
                if expr not in parts:
                    parts.append(expr)
            base = parts[0] if len(parts) == 1 else "Any"
    elif kind == "union":
        items = []
        for i, part in enumerate(node["variants"]):
            expr = _full_annotation(part, ctx, hint + "Variant" + str(i), nxt)
            if expr not in items:
                items.append(expr)
        base = items[0] if len(items) == 1 else ("Union[" + ", ".join(items) + "]")
    elif kind == "scalar":
        constraints = node.get("constraints") or {}
        if "enum" in constraints and all(_json_scalar(v) for v in constraints["enum"]):
            try:
                base = "Literal[" + ", ".join(repr(v) for v in constraints["enum"]) + "]"
            except TypeError:
                base = _scalar_py_type(node.get("type", "any"))
        elif "const" in constraints and _json_scalar(constraints["const"]):
            try:
                base = "Literal[" + repr(constraints["const"]) + "]"
            except TypeError:
                base = _scalar_py_type(node.get("type", "any"))
        else:
            base = _scalar_py_type(node.get("type", "any"))
    elif kind == "any":
        constraints = node.get("constraints") or {}
        if "enum" in constraints and all(_json_scalar(v) for v in constraints["enum"]):
            try:
                base = "Literal[" + ", ".join(repr(v) for v in constraints["enum"]) + "]"
            except TypeError:
                base = "Any"
        else:
            base = "Any"
    else:
        base = "Any"
    if node.get("nullable"):
        base = "Union[" + base + ", None]"
    return base


def _scalar_py_type(ptype: str) -> str:
    return {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "null": "None"}.get(ptype, "Any")


def _gen_types_full(model: dict, digest6: str) -> bytes:
    ctx = {"model": model, "source": model["source"], "classes": {}, "used_names": set()}
    root = model["root"]
    root_view = _object_view(root, ctx)
    _ensure_class(ctx, root, root_view, model["class_name"])
    classes = sorted(ctx["classes"].values(), key=lambda entry: entry["name"])
    lines = [
        "# " + marker(digest6),
        '"""Generated TypedDict for ' + model["id"] + '. DO NOT EDIT."""',
        "",
        "from typing import Any, Literal, NotRequired, Required, TypedDict, Union",
        "",
        "SCHEMA_ID = " + repr(model["id"]),
        "SCHEMA_VERSION = " + repr(model["version"]),
        "SOURCE_DIGEST = " + repr(digest6),
        "DIALECT = " + repr(DIALECT_FULL),
        "REQUIRED_FIELDS = " + repr(tuple(f["name"] for f in model["fields"] if f["required"])),
        "OPTIONAL_FIELDS = " + repr(tuple(f["name"] for f in model["fields"] if not f["required"])),
        "FIELD_ORDER = " + repr(tuple(f["name"] for f in model["fields"])),
        "CLASS_NAMES = " + repr(tuple(entry["name"] for entry in classes)),
        "",
    ]
    for entry in classes:
        lines += ["", "class " + entry["name"] + "(TypedDict, total=False):"]
        if not entry["rows"]:
            lines.append("    pass")
        for fname, ann, required in entry["rows"]:
            wrapper = "Required[" if required else "NotRequired["
            lines.append("    " + fname + ": " + wrapper + ann + "]")
    lines.append("")
    all_names = [entry["name"] for entry in classes] + ["SCHEMA_ID", "SCHEMA_VERSION", "SOURCE_DIGEST", "DIALECT",
                                                          "REQUIRED_FIELDS", "OPTIONAL_FIELDS", "FIELD_ORDER", "CLASS_NAMES"]
    lines.append("__all__ = [" + ", ".join(repr(x) for x in all_names) + "]")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _gen_validator_full(model: dict, digest6: str) -> bytes:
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
    lines.extend(_FULL_ENGINE_SOURCE.strip("\n").split("\n"))
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _full_default_widget(node: dict, ctx: dict) -> str:
    view_type, _ = _node_view(node, ctx)
    enum = _node_enum(node, ctx)
    if enum is not None and all(_json_scalar(v) for v in enum):
        return "select"
    if view_type == "object":
        return "group"
    if view_type == "array":
        return "array"
    if view_type == "string":
        return "text"
    if view_type in ("integer", "number"):
        return "number"
    if view_type == "boolean":
        return "checkbox"
    if view_type == "null":
        return "hidden"
    if view_type in ("union", "allOf"):
        return "group"
    return "text"


def _full_bare_form(node: Any, ctx: dict, seen_refs: frozenset, depth: int, hint: str) -> dict:
    if node is None:
        return {"type": "any", "widget": "text", "constraints": {}, "options": [], "description": ""}
    kind = node.get("kind")
    if kind == "ref":
        ref = node.get("ref", "")
        target = node["target"]
        if ref in seen_refs or depth >= FULL_FORM_MAX_DEPTH:
            out = {
                "type": _node_type_name(target, ctx), "widget": _full_default_widget(target, ctx),
                "constraints": _effective_constraints(target, ctx), "options": _full_options_for_node(target, ctx),
                "description": _node_effective_description(node, ctx), "ref": ref, "recursive": True,
            }
            hasd, dval = _node_effective_default(node, ctx)
            if hasd:
                out["default"] = dval
            return out
        out = dict(_full_bare_form(target, ctx, seen_refs | {ref}, depth + 1, hint))
        out["ref"] = ref
        desc = node.get("description")
        if desc:
            out["description"] = desc
        return out
    hasd, dval = _node_effective_default(node, ctx)
    out = {
        "type": _node_type_name(node, ctx), "widget": _full_default_widget(node, ctx),
        "constraints": _effective_constraints(node, ctx), "options": _full_options_for_node(node, ctx),
        "description": _node_effective_description(node, ctx),
    }
    if hasd:
        out["default"] = dval
    if node.get("nullable"):
        out["nullable"] = True
    if kind == "object":
        view = _object_view(node, ctx)
        out["type"] = "object"
        out["widget"] = "group"
        out["fields"] = [_full_field_form(field, ctx, seen_refs, depth, hint + _camel(field["name"])) for field in view["fields"]]
        out["sections"] = [{"name": sec["name"], "field_names": list(sec["field_names"])} for sec in view["sections"]]
        _add_full_object_meta(out, view, ctx, seen_refs, depth, hint)
    elif kind == "array":
        out["type"] = "array"
        out["widget"] = "array"
        out["items"] = _full_bare_form(node.get("items"), ctx, seen_refs, depth + 1, hint + "Item")
        if node.get("contains") is not None:
            out["contains"] = _full_bare_form(node["contains"], ctx, seen_refs, depth + 1, hint + "Contains")
    elif kind == "union":
        out["type"] = node.get("keyword", "oneOf")
        out["widget"] = "group"
        out["variants"] = [_full_bare_form(part, ctx, seen_refs, depth + 1, hint + "Variant" + str(i))
                           for i, part in enumerate(node["variants"])]
    elif kind == "allOf":
        view = _object_view(node, ctx)
        if view is not None:
            out["type"] = "object"
            out["widget"] = "group"
            out["fields"] = [_full_field_form(field, ctx, seen_refs, depth, hint + _camel(field["name"])) for field in view["fields"]]
            out["sections"] = [{"name": sec["name"], "field_names": list(sec["field_names"])} for sec in view["sections"]]
            _add_full_object_meta(out, view, ctx, seen_refs, depth, hint)
            out["allOf"] = [_full_bare_form(part, ctx, seen_refs, depth + 1, hint + "Part" + str(i))
                            for i, part in enumerate(node["parts"])]
        else:
            out["type"] = "allOf"
            out["widget"] = "group"
            out["allOf"] = [_full_bare_form(part, ctx, seen_refs, depth + 1, hint + "Part" + str(i))
                            for i, part in enumerate(node["parts"])]
    return out


def _add_full_object_meta(out: dict, view: dict, ctx: dict, seen_refs: frozenset, depth: int, hint: str) -> None:
    ap = view["additionalProperties"]
    if ap is False:
        out["additionalProperties"] = False
    elif isinstance(ap, dict):
        out["additionalPropertiesSchema"] = _full_bare_form(ap, ctx, seen_refs, depth + 1, hint + "Value")
    if view["patternProperties"]:
        out["patternProperties"] = [
            {"pattern": pat, "schema": _full_bare_form(pspec, ctx, seen_refs, depth + 1, hint + "Pattern" + str(i))}
            for i, (pat, pspec) in enumerate(view["patternProperties"])
        ]
    if view["propertyNames"] is not None:
        out["propertyNames"] = _full_bare_form(view["propertyNames"], ctx, seen_refs, depth + 1, hint + "Name")


def _full_options_for_node(node: dict, ctx: dict) -> list[dict]:
    enum = _node_enum(node, ctx)
    if enum is not None and all(_json_scalar(v) for v in enum):
        return [{"value": choice, "label": str(choice)} for choice in enum]
    return []


def _full_field_form(field: dict, ctx: dict, seen_refs: frozenset, depth: int, hint: str) -> dict:
    out = {
        "name": field["name"], "label": field["label"], "type": field["type"],
        "required": field["required"], "widget": field["widget"], "section": field["section"],
        "order": field["order"], "description": field["description"],
        "options": [dict(opt) for opt in field["options"]],
        "constraints": dict(field["constraints"]),
    }
    if field["has_default"]:
        out["default"] = field["default"]
    node = field["node"]
    bare = _full_bare_form(node, ctx, seen_refs, depth, hint)
    for key in STRUCTURAL_FORM_KEYS:
        if key in bare:
            out[key] = bare[key]
    if node.get("nullable"):
        out["nullable"] = True
    return out


def full_form_document(model: dict, digest6: str) -> dict:
    ctx = {"model": model, "source": model["source"]}
    root = model["root"]
    fields = [_full_field_form(field, ctx, frozenset(), 0, model["class_name"] + _camel(field["name"]))
              for field in root["fields"]]
    return {
        "_generated": marker(digest6),
        "schema": FORM_SCHEMA,
        "dialect": DIALECT_FULL,
        "id": model["id"],
        "title": model["title"],
        "version": model["version"],
        "source_digest": digest6,
        "field_count": len(fields),
        "required": list(root.get("required", [])),
        "fields": fields,
        "sections": [{"name": sec["name"], "field_names": list(sec["field_names"])} for sec in root["sections"]],
    }


def _gen_form_full(model: dict, digest6: str) -> bytes:
    return _canonical_lf_full(full_form_document(model, digest6))


def _full_doc_walk(out: list[str], path: str, label: str, node: dict, required: bool, section: str) -> None:
    default = json.dumps(node["default"], ensure_ascii=False) if "default" in node else "—"
    row = [
        BT + path + BT, _md_cell(label or "—"), str(node.get("type", "any")),
        "是" if required else "否", _md_cell(section or "—"),
        _md_cell(_constraints_text(node.get("constraints") or {})),
        _md_cell(default), _md_cell(node.get("description") or "—"),
    ]
    out.append("| " + " | ".join(row) + " |")
    for child in node.get("fields") or []:
        _full_doc_walk(out, path + "." + child["name"], child.get("label") or child["name"], child,
                       bool(child.get("required")), child.get("section") or "—")
    if "items" in node:
        item = node["items"]
        _full_doc_walk(out, path + "[]", "数组元素", item, False, "—")
    for i, variant in enumerate(node.get("variants") or []):
        _full_doc_walk(out, path + "<variant " + str(i + 1) + ">", "分支 " + str(i + 1), variant, False, "—")
    for i, part in enumerate(node.get("allOf") or []):
        _full_doc_walk(out, path + "<allOf " + str(i + 1) + ">", "allOf " + str(i + 1), part, False, "—")


def _full_doc_sections(lines: list[str], prefix: str, node: dict) -> None:
    for sec in node.get("sections") or []:
        names = ", ".join(BT + n + BT for n in sec["field_names"])
        lines.append("- **" + prefix + " / " + sec["name"] + "**: " + names)
    for child in node.get("fields") or []:
        _full_doc_sections(lines, prefix + "." + child["name"], child)
    if "items" in node:
        _full_doc_sections(lines, prefix + "[]", node["items"])


def _full_doc_combos(lines: list[str], prefix: str, node: dict) -> None:
    if node.get("variants") is not None:
        mode = node.get("type", "oneOf")
        lines.append("- " + BT + prefix + BT + ": " + str(mode) + "（" + str(len(node["variants"])) + " 分支）")
        for i, variant in enumerate(node["variants"]):
            _full_doc_combos(lines, prefix + "<variant " + str(i + 1) + ">", variant)
    if node.get("allOf") is not None:
        lines.append("- " + BT + prefix + BT + ": allOf（" + str(len(node["allOf"])) + " 部分）")
        for i, part in enumerate(node["allOf"]):
            _full_doc_combos(lines, prefix + "<allOf " + str(i + 1) + ">", part)
    for child in node.get("fields") or []:
        _full_doc_combos(lines, prefix + "." + child["name"], child)
    if "items" in node:
        _full_doc_combos(lines, prefix + "[]", node["items"])


def _gen_docs_full(model: dict, digest6: str) -> bytes:
    form = full_form_document(model, digest6)
    lines = [
        "<!-- " + marker(digest6) + " -->",
        "# " + model["title"],
        "",
        "- schema: " + BT + GENERATOR + BT,
        "- dialect: " + BT + DIALECT_FULL + BT,
        "- $id: " + BT + model["id"] + BT,
        "- version: " + BT + model["version"] + BT,
        "- source_digest: " + BT + digest6 + BT,
    ]
    if model["description"]:
        lines += ["", model["description"]]
    lines += ["", "## 字段表", "", "| 字段 | 标签 | 类型 | 必填 | 分组 | 约束 | 默认 | 说明 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for field in form["fields"]:
        _full_doc_walk(lines, field["name"], field["label"], field, field["required"], field["section"])
    lines += ["", "## 表单分组", ""]
    for sec in form["sections"]:
        lines.append("- **" + sec["name"] + "**: " + ", ".join(BT + n + BT for n in sec["field_names"]))
    for field in form["fields"]:
        _full_doc_sections(lines, field["name"], field)
    combo_lines: list[str] = []
    for field in form["fields"]:
        _full_doc_combos(combo_lines, field["name"], field)
    if combo_lines:
        lines += ["", "## 组合（oneOf/anyOf/allOf）", ""] + combo_lines
    if model.get("defs"):
        lines += ["", "## 类型定义（$defs）", "", BT3 + "json",
                  json.dumps(model["defs"], ensure_ascii=False, indent=2), BT3]
    machine = {field["name"]: field for field in form["fields"]}
    lines += ["", "## 约束（机器可读）", "", BT3 + "json", json.dumps(machine, ensure_ascii=False, indent=2), BT3]
    lines += ["", "## 示例", ""]
    for i, example in enumerate(model["examples"]):
        lines += ["### 示例 " + str(i + 1), "", BT3 + "json",
                  json.dumps(example, ensure_ascii=False, indent=2), BT3, ""]
    return "\n".join(lines).rstrip("\n").encode("utf-8") + b"\n"


def generate_artifacts(model: dict, digest6: str) -> dict[str, bytes]:
    if model.get("dialect") == DIALECT_FULL:
        return {
            "types": _gen_types_full(model, digest6),
            "validator": _gen_validator_full(model, digest6),
            "form": _gen_form_full(model, digest6),
            "docs": _gen_docs_full(model, digest6),
        }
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
        probe = _loads_relaxed(raw)
    except (JsonParseError, CanonicalError):
        probe = None
    if isinstance(probe, dict) and probe.get(DIALECT_KEY) == DIALECT_FULL:
        try:
            full_canon = _canonical_full_bytes(probe) + b"\n"
        except CanonicalError as exc:
            raise _bad("source schema 不可 canonical 化: %s" % exc, str(path))
        if full_canon != raw:
            raise _bad("source schema 必须是 canonical JSON+LF（full 方言：sort_keys/无空白，允许 JSON number）", str(path))
        model = compile_schema(probe)
        digest6 = sha256_hex(raw)
        return raw, model, probe, digest6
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
            try:
                obj = _loads_relaxed(actual)
            except (JsonParseError, CanonicalError, ValueError):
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
    if model.get("dialect") == DIALECT_FULL:
        result["show_digest"] = sha256_hex(_canonical_lf_full(result))
    else:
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
    if model.get("dialect") == DIALECT_FULL:
        try:
            value = _loads_relaxed(data)
        except (JsonParseError, CanonicalError) as exc:
            raise _bad("待校验数据不是严格 JSON: %s" % exc, data_name)
    else:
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
