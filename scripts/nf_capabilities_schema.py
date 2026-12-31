"""能力注册表 schema 构建子域：字段规格解析 → typed-closed input_schema / output_schema / examples。

从 scripts/nf_capabilities.py 拆出的内聚子域；数据表来自 nf_capabilities_tables /
nf_capabilities_request_specs / nf_capabilities_schema_overrides_{a,b}，nf_capabilities 原样重导出
这些名字以保持既有调用面。
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import nf_tools

try:
    from nf_app.capability_contract import validate_instance
except ImportError as exc:
    raise SystemExit("缺少 nf_app.capability_contract（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc

from nf_capabilities_request_specs import EXTRA_REQUEST_SPECS
from nf_capabilities_schema_overrides_a import DOCUMENTED_SCHEMA_OVERRIDES as _OVERRIDES_A
from nf_capabilities_schema_overrides_b import DOCUMENTED_SCHEMA_OVERRIDES as _OVERRIDES_B
from nf_capabilities_tables import (
    ANY_FIELDS,
    ARRAY_FIELDS,
    BOOL_FIELDS,
    DIGEST_FIELDS,
    EXAMPLES,
    GOLDEN_WRITE_EXAMPLES,
    INT_FIELDS,
    OBJECT_ARRAY_FIELDS,
    OBJECT_FIELDS,
    STRING_ARRAY_FIELDS,
    STRING_FIELDS,
    UNION_FIELDS,
)

ROOT = Path(__file__).resolve().parents[1]
REQUEST_ALIASES = nf_tools.REQUEST_ALIASES
DOCUMENTED_SCHEMA_OVERRIDES = dict(_OVERRIDES_A)
DOCUMENTED_SCHEMA_OVERRIDES.update(_OVERRIDES_B)


def _split_segments(text: str) -> list[str]:
    """按顶层逗号/分号切段；括号/反引号里的逗号不切（保留默认值、范围说明）。"""
    segs: list[str] = []
    buf: list[str] = []
    depth = 0
    in_tick = False
    for ch in text:
        if ch == "`":
            in_tick = not in_tick
            buf.append(ch)
            continue
        if not in_tick:
            if ch in "([{（":
                depth += 1
            elif ch in ")]}）":
                depth = max(0, depth - 1)
            elif ch in ",，;；" and depth == 0:
                segs.append("".join(buf))
                buf = []
                continue
        buf.append(ch)
    if buf:
        segs.append("".join(buf))
    return segs


def _field_specs(request: str) -> dict[str, dict]:
    """解析请求字段说明 → {field: {optional, array, contexts}}（字段名只来自反引号）。"""
    out: dict[str, dict] = {}
    for seg in _split_segments(request or ""):
        for m in re.finditer(r"`([^`]+)`", seg):
            raw = m.group(1).strip()
            if "{" in raw.split(":", 1)[0] or "}" in raw.split(":", 1)[0]:
                continue
            after = seg[m.end():m.end() + 1].strip()
            head = raw.split(":", 1)[0]
            for part in re.split(r"[/,+]", head):
                part = part.strip()
                if not part:
                    continue
                optional = part.endswith("?") or after == "?"
                array = part.endswith("[]")
                name = part.rstrip("?").removesuffix("[]").strip()
                if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                    continue
                ctx = seg[m.end():].lstrip("? ").strip(" :：")
                slot = out.setdefault(name, {"optional": False, "array": False, "contexts": []})
                slot["optional"] = slot["optional"] or optional
                slot["array"] = slot["array"] or array
                if ctx and ctx not in slot["contexts"]:
                    slot["contexts"].append(ctx[:500])
    return out


def _enum_values(ctx: str) -> list[str]:
    """从说明里抽 slash 枚举（如 insert/update/delete/move），拒绝 schema 名。"""
    candidates: list[str] = []
    candidates.extend(re.findall(r"[（(]([^）)]*)[）)]", ctx))
    bare = re.sub(r"^[:：]\s*", "", ctx)
    bare = re.sub(r"^\[([^\]]+)\]", r"\1", bare)
    candidates.insert(0, bare.split("（", 1)[0].strip())
    for cand in candidates:
        s = cand.replace("**", "").strip().strip("`[]")
        if not s or "nf-" in s or " " in s or len(s) > 120:
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)+", s):
            continue
        vals = [v.strip() for v in s.split("/")]
        if all(v and len(v) <= 24 and v.lower() not in ("true", "false") for v in vals):
            return vals
    return []


def _explicit_type(ctx: str) -> str | None:
    m = re.match(r"^\s*(int|integer|str|string|bool|boolean|object|array|dir)\b", ctx)
    if not m:
        return None
    return {"int": "integer", "integer": "integer", "str": "string", "string": "string",
            "dir": "string", "bool": "boolean", "boolean": "boolean",
            "object": "object", "array": "array"}[m.group(1)]


def _default_value(ctx: str) -> object | None:
    m = re.search(r"默认\s*([^\s，,）)]+)", ctx)
    if not m:
        return None
    raw = m.group(1).strip("`").strip()
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r'"[^"]*"', raw):
        return raw[1:-1]
    if re.fullmatch(r"[A-Za-z0-9_.-]+", raw):
        return raw
    return None


def _field_type(name: str, spec: dict, explicit: object, enum: list) -> object:
    """字段名/说明 → JSON Schema type（保守判定；未知值默认 string）。"""
    if enum:
        return "array" if (spec.get("array") or (name in ARRAY_FIELDS)) else "string"
    if explicit:
        return explicit
    if spec.get("array"):
        return "array"
    if name in INT_FIELDS:
        return "integer"
    if name in BOOL_FIELDS:
        return "boolean"
    if name in OBJECT_FIELDS:
        return "object"
    if name == "inputs" and (spec.get("array") or name in UNION_FIELDS and "array" in UNION_FIELDS[name]):
        return "array" if spec.get("array") else UNION_FIELDS[name]
    if name in UNION_FIELDS:
        return list(UNION_FIELDS[name])
    if name in ARRAY_FIELDS:
        return "array"
    if name in STRING_FIELDS:
        return "string"
    return "string"


def _array_items(name: str, enum: list) -> dict:
    if enum:
        return {"type": "string", "enum": enum}
    if name in STRING_ARRAY_FIELDS or name == "inputs":
        return {"type": "string"}
    if name in OBJECT_ARRAY_FIELDS:
        return {"type": "object"}
    return {}


def _typed_default(ctx: str, typ: object, enum: list) -> object:
    default = _default_value(ctx)
    if default is None or typ not in ("integer", "boolean", "string"):
        return None
    num_ok = typ == "integer" and isinstance(default, int) and not isinstance(default, bool)
    bool_ok = typ == "boolean" and isinstance(default, bool)
    str_ok = typ == "string" and isinstance(default, str) and not enum
    if num_ok or bool_ok or str_ok or (enum and default in enum):
        return default
    return None


def _apply_numeric_bounds(schema: dict, typ: object, ctx: str) -> None:
    numeric = typ in ("integer", "number") or (isinstance(typ, list)
                                             and ("integer" in typ or "number" in typ))
    if not numeric:
        return
    if "≥" in ctx or ">=" in ctx:
        m = re.search(r"(?:≥|>=)\s*(\d+)", ctx)
        if m:
            schema["minimum"] = int(m.group(1))
    if "≤" in ctx or "<=" in ctx:
        m = re.search(r"(?:≤|<=)\s*(\d+)", ctx)
        if m:
            schema["maximum"] = int(m.group(1))
    m = re.search(r"(\d+)\s*[–—\-~]\s*(\d+)", ctx)
    if m:
        schema["minimum"] = int(m.group(1))
        schema["maximum"] = int(m.group(2))


def _is_digest_field(name: str, ctx: str) -> bool:
    return bool(name in DIGEST_FIELDS and (name.endswith("_digest") or name.endswith("_sha256")
                                           or name in ("digest", "sha256", "bytes_sha") or "64" in ctx))


def _property_schema(name: str, spec: dict) -> dict:
    ctx = " ".join(spec.get("contexts") or []).strip()
    enum = _enum_values(ctx)
    explicit = _explicit_type(ctx)
    schema: dict = {}
    if ctx:
        schema["description"] = ctx[:240]
    if name in ANY_FIELDS and explicit is None and not enum:
        return schema
    typ = _field_type(name, spec, explicit, enum)
    schema["type"] = typ
    if typ == "array" or (isinstance(typ, list) and "array" in typ):
        schema["items"] = _array_items(name, enum)
    if enum and typ != "array":
        schema["enum"] = enum
    default = _typed_default(ctx, typ, enum)
    if default is not None:
        schema["default"] = default
    _apply_numeric_bounds(schema, typ, ctx)
    if _is_digest_field(name, ctx):
        schema["pattern"] = "^[0-9a-f]{64}$"
    return schema



def _input_schema(o: dict, doc: dict) -> dict:
    name = o["name"]
    if not o.get("documented"):
        extra = EXTRA_REQUEST_SPECS.get(name)
        if extra:
            schema = {
                "type": "object",
                "properties": copy.deepcopy(extra.get("properties") or {}),
                "required": list(extra.get("required") or []),
                "additionalProperties": False,
                "description": "CLI.md §3 未登记；字段按 core handler 静态核对补录",
                "x-schema-source": "core-handler",
            }
            if extra.get("anyOf"):
                schema["anyOf"] = copy.deepcopy(extra["anyOf"])
            return schema
        return {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
            "description": "未文档化 op：字段尚未从 CLI.md §3 取得，按核心实现校验",
        }
    request = o.get("request") or ""
    specs = _field_specs(request)
    if not specs and name in REQUEST_ALIASES:
        alias, omit = REQUEST_ALIASES[name]
        specs = _field_specs((doc.get(alias) or {}).get("request", ""))
        for key in omit:
            specs.pop(key, None)
    props = {field: _property_schema(field, spec) for field, spec in sorted(specs.items())}
    required = sorted(field for field, spec in specs.items() if not spec.get("optional"))
    if name.startswith("iade-"):
        # core 里所有 iade-* 入口都走 now(req)，可接可选的确定性 created_at（CLI.md 个别行省略）。
        props.setdefault("created_at", {"type": "string"})
    override = DOCUMENTED_SCHEMA_OVERRIDES.get(name)
    if override:
        schema = {
            "type": "object",
            "properties": copy.deepcopy(override.get("properties") or {}),
            "required": list(override.get("required") or []),
            "additionalProperties": False,
            "description": "CLI.md 简写按 core handler 补正（斜杠备选/对象类型）",
            "x-schema-source": "cli-doc+core-handler",
        }
        if override.get("anyOf"):
            schema["anyOf"] = copy.deepcopy(override["anyOf"])
        return schema
    # 已文档化 op 一律封闭（无字段即不接受额外字段）；未文档 op 在 build 开头已用开放对象。
    ap = False
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": ap,
        **({"x-request-alias": REQUEST_ALIASES[name][0]} if not specs and name in REQUEST_ALIASES else {}),
    }


def _output_schema(o: dict) -> dict:
    name = o["name"]
    if name == "canonical":
        return {
            "type": "object",
            "properties": {
                "canonical": {"type": "string"},
                "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            },
            "required": ["canonical", "digest"],
            "additionalProperties": False,
            "description": "规范 JSON 文本与其 sha256 digest",
        }
    result = (o.get("result") or "").strip()
    return {
        "type": "object",
        "description": (result[:500] if result else "输出以核心信封 result 为准"),
        "additionalProperties": True,
    }


def _errors(o: dict) -> list[str]:
    found = re.findall(r"NF-[A-Z]+-\d+", (o.get("request") or "") + " " + (o.get("result") or "")
                       + " " + (o.get("exit") or ""))
    return sorted(set(found))


def _replace_fixture_paths(value: object) -> object:
    """golden 请求里的 $fixtures/ / fixtures/ 改成仓库相对路径（只用于 examples 文档）。"""
    if isinstance(value, str):
        if value.startswith("$fixtures/"):
            return "app/fixtures/" + value[len("$fixtures/"):]
        if value.startswith("fixtures/"):
            return "app/fixtures/golden/" + value
        return value
    if isinstance(value, list):
        return [_replace_fixture_paths(x) for x in value]
    if isinstance(value, dict):
        return {k: _replace_fixture_paths(v) for k, v in value.items()}
    return value


def _golden_examples() -> dict[str, list[dict]]:
    """从既有协议 golden 夹具收 examples（只在 input/output 都过自身 schema 时收）。

    不是新造成功样例：只搬运仓库里已经存在的请求/期望结果；失败样例不收，
    过不了当前 schema 的样例也不收（由 warnings 保留欠账）。
    """
    out: dict[str, list[dict]] = {}
    ops_dir = ROOT / "app" / "fixtures" / "golden" / "ops"
    if ops_dir.is_dir():
        for f in sorted(ops_dir.glob("*/*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):  # 静默跳过理由：可选面缺失按缺省处理
                continue
            if not isinstance(d, dict) or "request" not in d:
                continue
            if (d.get("expect") or {}).get("ok") is not True:
                continue
            exp = d.get("expected") or {}
            if exp.get("ok") is not True or "result" not in exp:
                continue
            out.setdefault(f.parent.name, []).append({
                "name": "%s-%s" % (f.parent.name, f.stem),
                "input": _replace_fixture_paths(d["request"]),
                "output": exp["result"],
            })
    golden_dir = ROOT / "app" / "fixtures" / "golden" / "golden"
    if golden_dir.is_dir():
        for case in sorted(golden_dir.iterdir()):
            meta_p, req_p, exp_p = case / "meta.json", case / "request.json", case / "expected.json"
            if not (meta_p.is_file() and req_p.is_file() and exp_p.is_file()):
                continue
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
                req = json.loads(req_p.read_text(encoding="utf-8"))
                exp = json.loads(exp_p.read_text(encoding="utf-8"))
            except (OSError, ValueError):  # 静默跳过理由：可选面缺失按缺省处理
                continue
            op = meta.get("op")
            if not isinstance(op, str) or exp.get("ok") is not True or "result" not in exp:
                continue
            out.setdefault(op, []).append({
                "name": "%s-%s" % (op, case.name),
                "input": _replace_fixture_paths(req),
                "output": exp["result"],
            })
    return out


def _load_captured_write_examples() -> dict[str, list[dict]]:
    """V6-04 S5：临时沙箱实跑 core 捕获的写能力 golden（输入/输出，路径已归一化）。

    只在 curated/golden-fixture 没有 examples 时作为 fallback 使用；captured 是实跑结果，
    不是 schema 骨架。
    """
    if not GOLDEN_WRITE_EXAMPLES.is_file():
        return {}
    try:
        doc = json.loads(GOLDEN_WRITE_EXAMPLES.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
        return {}
    if doc.get("schema") != "nf-capability-golden/1":
        return {}
    out = doc.get("examples")
    return out if isinstance(out, dict) else {}


def _examples_for(name: str, inp: dict, out: dict, golden: dict[str, list[dict]],
                  captured: dict[str, list[dict]] | None = None) -> list[dict]:
    result = copy.deepcopy(EXAMPLES.get(name, []))
    seen = {x.get("name") for x in result}
    for ex in golden.get(name, []):
        if ex.get("name") in seen:
            continue
        if validate_instance(ex.get("input"), inp):
            continue
        if "output" in ex and validate_instance(ex["output"], out):
            continue
        result.append(ex)
        seen.add(ex.get("name"))
    if not result:
        for ex in (captured or {}).get(name, []):
            if validate_instance(ex.get("input"), inp):
                continue
            if "output" in ex and validate_instance(ex["output"], out):
                continue
            result.append(copy.deepcopy(ex))
            break
    return result


def _shape_value(name: str, schema: dict) -> object:
    """为一个 input_schema 字段造最小的合法占位值（只用于 input-shape 例，不声称可执行成功）。"""
    if not isinstance(schema, dict):
        return {}
    if "enum" in schema and schema["enum"]:
        return copy.deepcopy(schema["enum"][0])
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    typ = schema.get("type")
    if isinstance(typ, list):
        typ = next((t for t in typ if t != "null"), None)
    if typ == "string":
        if name in DIGEST_FIELDS or schema.get("pattern") == "^[0-9a-f]{64}$":
            return "0" * 64
        return "example-" + name
    if typ in ("integer", "number"):
        return int(schema.get("minimum", 1))
    if typ == "boolean":
        return False
    if typ == "array":
        min_items = int(schema.get("minItems", 0))
        if min_items <= 0:
            return []
        item = schema.get("items") if isinstance(schema.get("items"), dict) else {}
        return [_shape_value(name, item) for _ in range(min_items)]
    if typ == "object":
        return {}
    if isinstance(schema.get("allOf"), list):
        return {}
    return {}


def _shape_example(name: str, schema: dict) -> dict:
    """写能力缺 golden 示例时的最小 input-shape（无 output，不是成功回执）。

    名称固定带 `-input-shape` 后缀，warnings() 会把它单列为「契约通过、未实跑」的
    欠账；validate() 只按 input_schema 验证，不伪造 output。
    """
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = list(schema.get("required") or [])
    payload = {field: _shape_value(field, props.get(field) or {}) for field in required}
    if isinstance(schema.get("anyOf"), list):
        for alt in schema["anyOf"]:
            if not isinstance(alt, dict) or not alt.get("required"):
                continue
            need = list(alt["required"])
            if not any(k in payload for k in need):
                for field in need:
                    payload.setdefault(field, _shape_value(field, props.get(field) or {}))
                break
    return {"name": name + "-input-shape", "input": payload}
