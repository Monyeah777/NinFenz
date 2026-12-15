"""nf-capability-registry/1 的消费侧最小校验器（stdlib-only）。

能力注册表的 input_schema 是 JSON Schema 2020-12 的子集；CLI 的
`dev run` 与 MCP 的 `nf_op`/registry 生成工具在调用核心之前共用本模块，
保证同一能力的必填、类型、枚举、边界与 unknown 字段判定同源。

这里不冒充完整 JSON Schema 实现：只支持注册表生成器实际使用的关键字
（type/enum/const/required/properties/additionalProperties/items/min/max/
pattern/minLength/maxLength/minItems/maxItems/$ref/oneOf/anyOf/allOf）。
遇到不认识的关键字不改变判定（fail-open 仅限注释性关键字），但注册表
自身由 tests 用 Draft202012Validator 全量验证。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def registry_path() -> Path:
    """app/cli/nf_app/capability_contract.py → app/capability-registry.json。"""
    return Path(__file__).resolve().parents[2] / "capability-registry.json"


def load_registry(path: str | Path | None = None) -> dict:
    p = Path(path) if path else registry_path()
    doc = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("capability registry 顶层必须是对象")
    return doc


def find_entry(registry: dict, name: str) -> dict | None:
    for entry in registry.get("entries") or []:
        if isinstance(entry, dict) and entry.get("name") == name:
            return entry
    return None


def _pointer(path: str, key: str) -> str:
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def _is_type(value: Any, wanted: str) -> bool:
    if wanted == "null":
        return value is None
    if wanted == "boolean":
        return isinstance(value, bool)
    if wanted == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if wanted == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if wanted == "string":
        return isinstance(value, str)
    if wanted == "array":
        return isinstance(value, list)
    if wanted == "object":
        return isinstance(value, dict)
    return True


def _resolve_ref(root: Any, ref: str) -> Any:
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    cur = root
    for raw in ref[2:].split("/"):
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list) and key.isdigit():
            idx = int(key)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def validate_instance(value: Any, schema: Any, root: Any = None, path: str = "") -> list[dict]:
    """返回 [{path, message, fix}]；空列表 = 通过。path 是 JSON Pointer。"""
    root = schema if root is None else root
    ptr = path or ""
    if not isinstance(schema, dict):
        return []
    if "$ref" in schema:
        target = _resolve_ref(root, schema["$ref"])
        if target is None:
            return [{"path": ptr or "/", "message": "无法解析 $ref: %s" % schema["$ref"],
                     "fix": "检查注册表 input_schema 的 $ref"}]
        return validate_instance(value, target, root, ptr)
    issues: list[dict] = []
    if "oneOf" in schema and isinstance(schema["oneOf"], list):
        valid = 0
        for alt in schema["oneOf"]:
            if not validate_instance(value, alt, root, ptr):
                valid += 1
        if valid != 1:
            issues.append({"path": ptr or "/", "message": "须恰好满足 oneOf 的一个分支",
                           "fix": "按能力卡 input_schema 的 oneOf 收窄取值"})
        return issues
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        if not any(not validate_instance(value, alt, root, ptr) for alt in schema["anyOf"]):
            issues.append({"path": ptr or "/", "message": "不满足 anyOf 任一分支",
                           "fix": "按 input_schema 的 anyOf 传参"})
    if "allOf" in schema and isinstance(schema["allOf"], list):
        for alt in schema["allOf"]:
            issues.extend(validate_instance(value, alt, root, ptr))

    declared = schema.get("type")
    if isinstance(declared, str):
        declared = [declared]
    if isinstance(declared, list) and declared:
        if not any(_is_type(value, t) for t in declared):
            issues.append({"path": ptr or "/",
                           "message": "类型须为 %s（实际 %s）" % ("/".join(declared), type(value).__name__),
                           "fix": "按 input_schema 的 type 传值"})
            return issues
    if "const" in schema and value != schema["const"]:
        issues.append({"path": ptr or "/", "message": "须等于 %r" % (schema["const"],),
                       "fix": "使用注册表声明的常量值"})
    if "enum" in schema and isinstance(schema["enum"], list) and value not in schema["enum"]:
        issues.append({"path": ptr or "/", "message": "须为 %s 之一" % schema["enum"],
                       "fix": "按 input_schema 的 enum 取值"})
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            issues.append({"path": ptr or "/", "message": "长度不得小于 %s" % schema["minLength"],
                           "fix": "补足字符串长度"})
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            issues.append({"path": ptr or "/", "message": "长度不得超过 %s" % schema["maxLength"],
                           "fix": "缩短字符串"})
        if "pattern" in schema and isinstance(schema["pattern"], str):
            if re.search(schema["pattern"], value) is None:
                issues.append({"path": ptr or "/", "message": "不匹配 pattern %s" % schema["pattern"],
                               "fix": "按 input_schema 的 pattern 修正"})
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            issues.append({"path": ptr or "/", "message": "不得小于 %s" % schema["minimum"],
                           "fix": "增大到 minimum 以上"})
        if "maximum" in schema and value > schema["maximum"]:
            issues.append({"path": ptr or "/", "message": "不得大于 %s" % schema["maximum"],
                           "fix": "减小到 maximum 以下"})
    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            issues.append({"path": ptr or "/", "message": "数组至少 %s 项" % schema["minItems"],
                           "fix": "补足数组项"})
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            issues.append({"path": ptr or "/", "message": "数组至多 %s 项" % schema["maxItems"],
                           "fix": "删减数组项"})
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(value):
                issues.extend(validate_instance(item, schema["items"], root, _pointer(ptr, str(i))))
    if isinstance(value, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for req in schema.get("required") or []:
            if req not in value:
                issues.append({"path": _pointer(ptr, str(req)) or "/",
                               "message": "缺少必填字段 %s" % req,
                               "fix": "按 input_schema.required 补上该字段"})
        for key, val in value.items():
            if key in props:
                issues.extend(validate_instance(val, props[key], root, _pointer(ptr, key)))
            else:
                extra = schema.get("additionalProperties", True)
                if extra is False:
                    issues.append({"path": _pointer(ptr, key),
                                   "message": "未登记的字段 %s" % key,
                                   "fix": "删除该字段，或只在注册表 input_schema 里声明"})
                elif isinstance(extra, dict):
                    issues.extend(validate_instance(val, extra, root, _pointer(ptr, key)))
    return issues


def validate_request(registry: dict, name: str, payload: Any) -> list[dict]:
    entry = find_entry(registry, name)
    if entry is None:
        return [{"path": "/op", "message": "未知能力：%s" % name,
                 "fix": "按 capability-registry 的 entries[].name 调用"}]
    if not isinstance(payload, dict):
        return [{"path": "/", "message": "请求体必须是对象",
                 "fix": "按 input_schema 传 JSON object"}]
    return validate_instance(payload, entry.get("input_schema") or {})


def format_issues(name: str, issues: list[dict], *, source: str = "input_schema") -> str:
    first = issues[:4]
    tail = "" if len(issues) <= 4 else " 等 %d 项" % len(issues)
    body = "；".join("%s: %s" % (i.get("path") or "/", i.get("message")) for i in first)
    return "能力 %s 参数不合 %s：%s%s（修复指引：%s）" % (
        name, source, body, tail, first[0].get("fix") if first else "按 input_schema 传参")
