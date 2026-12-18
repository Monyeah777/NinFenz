"""V7-13 条件路由（nf-conditional-route/1）纯 Python 引擎。

规则集由有序 rules 组成：when 条件 AST（all/any/not + 字段比较 eq/ne/in/not_in/gt/gte/lt/lte/contains/exists）
→ choose 目标（branch 和/或真实 recipe_id + 可选 recipe_version/recipe_digest）；default 可选（choose|null）。
evaluate 对事实 facts（language/length/domain/has_data 及 custom.*）按 order 升序逐条求值，首个匹配即选中；
trace 记录已求值每条规则及每个条件的 matched/reason；无命中时用 default 兜底，否则明确 no_match 失败。
save 必须 --confirm、校验失败零写、同 id 同内容幂等 already、不同内容拒绝覆盖。
本模块只写 <root>/conditional-routes/<id>.json；不执行分支、不改 recipe store、不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, digest, loads_strict
from .errors import AppError
from .io_utils import read_json, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-conditional-route/1"
DECISION_SCHEMA = "nf-conditional-route-decision/1"
VALIDATION_SCHEMA = "nf-conditional-route-validation/1"
TEST_SCHEMA = "nf-conditional-route-test-report/1"
VERIFY_SCHEMA = "nf-conditional-route-verify/1"
SHOW_SCHEMA = "nf-conditional-route-show/1"
LIST_SCHEMA = "nf-conditional-route-list/1"
SAVE_SCHEMA = "nf-conditional-route-save/1"
FACTS_VALIDATION_SCHEMA = "nf-conditional-route-facts-validation/1"
CASES_VALIDATION_SCHEMA = "nf-conditional-route-cases-validation/1"

ROUTE_ID_RE = re.compile(r"^cr_[a-z0-9][a-z0-9_-]{1,62}$")
RULE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
CUSTOM_FIELD_RE = re.compile(r"^custom\.[a-z][a-z0-9_]{0,31}$")
VER_RE = re.compile(r"^(0|[1-9][0-9]*)\.([0-9]+)\.([0-9]+)$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

ALL_OPS = ("eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "contains", "exists")
STRING_OPS = ("eq", "ne", "in", "not_in", "contains", "exists")
INTEGER_OPS = ("eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "exists")
BOOLEAN_OPS = ("eq", "ne", "in", "not_in", "exists")
CUSTOM_OPS = ALL_OPS
ORDERED_OPS = ("gt", "gte", "lt", "lte")

# 内置事实字段：类型 + 允许的 operator。
BUILTIN_FIELDS = {
    "language": {"type": "string", "ops": STRING_OPS},
    "length": {"type": "integer", "ops": INTEGER_OPS},
    "domain": {"type": "string", "ops": STRING_OPS},
    "has_data": {"type": "boolean", "ops": BOOLEAN_OPS},
}
MAX_RULES = 1000
MAX_NAME_LEN = 200
MAX_REASON_LEN = 2000
MAX_ACTOR_LEN = 128
VALID_CODES = tuple(f"NF-CR-{i:03d}" for i in range(1, 10))


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- paths/helpers

def schema_path(name: str) -> Path:
    return schema_dir() / "conditional-route" / name


def routes_dir(root: Path) -> Path:
    return Path(root) / "conditional-routes"


def route_digest(doc: dict) -> str:
    """sha256(canonical(route 去掉 route_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "route_digest"})


def _safe_route_digest(doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    try:
        return route_digest(doc)
    except (CanonicalError, TypeError, ValueError):
        return None


def _issue(code: str, path: str, reason: str, fix: str) -> dict:
    return {"code": code, "path": path, "reason": reason, "fix": fix}


def _type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _type_ok(tname: str, v: Any) -> bool:
    if tname == "string":
        return isinstance(v, str)
    if tname == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if tname == "boolean":
        return isinstance(v, bool)
    return False


def _scalar_ok(v: Any) -> bool:
    return isinstance(v, (str, int, bool))  # bool is subclass of int but allowed as scalar


def _scalar_eq(a: Any, b: Any) -> bool:
    """严格标量相等：boolean 与 integer 不互等（True != 1）。"""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return type(a) is type(b) and a == b


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v + '"'
    if v is None:
        return "null"
    if isinstance(v, list):
        return "[" + ", ".join(_fmt(x) for x in v) + "]"
    return str(v)


def _ver_tuple(version: str) -> tuple[int, int, int]:
    m = VER_RE.fullmatch(version) if isinstance(version, str) else None
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _json_path(error) -> str:
    path = "$"
    for p in error.absolute_path:
        if isinstance(p, int):
            path += f"[{p}]"
        else:
            path += f".{p}"
    if error.validator == "required":
        m = re.search(r"'([^']+)' is a required property", error.message)
        if m:
            path += "." + m.group(1)
    elif error.validator in ("additionalProperties", "unevaluatedProperties"):
        m = re.search(r"\('([^']+)' was unexpected\)", error.message)
        if m:
            path += "." + m.group(1)
    return path


def _load_schema(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _structural_issues(doc: Any) -> list[dict]:
    """用闭合 JSON Schema 做结构预检；返回 NF-CR-001 issues。"""
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    try:
        schema = _load_schema(schema_path("nf-conditional-route.schema.json"))
        validator = Draft202012Validator(schema)
    except (OSError, ValueError) as exc:  # pragma: no cover
        return [_issue("NF-CR-001", "$", f"route schema 不可读: {exc}", "检查安装目录 app/schema/conditional-route/")]
    errs = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out = []
    for e in errs:
        out.append(_issue("NF-CR-001", _json_path(e), f"schema 不合法: {e.message}",
                          "按 app/schema/conditional-route/nf-conditional-route.schema.json 修复该 path"))
    return out


def _load_store(root: Path) -> dict:
    from .recipe_composition import _load_recipe_store
    return _load_recipe_store(Path(root))


def _raise_first(issues: list[dict], prefix: str, *, result: Any = None) -> None:
    first = issues[0]
    raise AppError(first["code"], message=f"{prefix}：{first['reason']}（共 {len(issues)} 条，按 issues path 修复）",
                   fix=first["fix"], path=first["path"], result=result)


def _raise_priority(issues: list[dict], prefix: str, *, result: Any = None) -> None:
    """多个 issue 时按安全优先级挑首个抛错：digest(003) > schema(001) > semantic(002)。"""
    chosen = None
    for code in ("NF-CR-003", "NF-CR-001", "NF-CR-002"):
        chosen = next((i for i in issues if i["code"] == code), None)
        if chosen is not None:
            break
    if chosen is None:
        chosen = issues[0]
    raise AppError(chosen["code"], message=f"{prefix}：{chosen['reason']}（共 {len(issues)} 条）",
                   fix=chosen["fix"], path=chosen["path"], result=result)


# --------------------------------------------------------------------------- condition semantic validation

def _field_spec(field: str) -> dict | None:
    if field in BUILTIN_FIELDS:
        return BUILTIN_FIELDS[field]
    if isinstance(field, str) and CUSTOM_FIELD_RE.fullmatch(field):
        return {"type": "custom", "ops": CUSTOM_OPS}
    return None


def _check_compare(cond: dict, path: str) -> list[dict]:
    issues: list[dict] = []
    field = cond["field"]
    op = cond["op"]
    spec = _field_spec(field)
    if spec is None:
        return [_issue("NF-CR-002", path + ".field",
                       f"未知 field {field!r}：允许 language/length/domain/has_data 或 custom.<name>(小写字母开头)",
                       "改用内置事实字段，或把自定义事实命名为 custom.<name>（如 custom.tone）")]
    if op not in ALL_OPS:
        return [_issue("NF-CR-002", path + ".op", f"未知 operator {op!r}；允许 {', '.join(ALL_OPS)}",
                       "改用支持的 operator：eq/ne/in/not_in/gt/gte/lt/lte/contains/exists")]
    if op not in spec["ops"]:
        return [_issue("NF-CR-002", path + ".op",
                       f"operator {op} 不适用于 field {field}（类型 {spec['type']}）；该字段允许 {', '.join(spec['ops'])}",
                       f"把 {field} 的比较改为允许的 operator 之一")]
    has_value = "value" in cond
    value = cond.get("value")
    if op == "exists":
        if has_value:
            issues.append(_issue("NF-CR-002", path + ".value", "exists 不接受 value（判断字段存在且非 null）",
                                 "删除 value；需要判断不存在时用 not + exists"))
        return issues
    if not has_value:
        return [_issue("NF-CR-002", path + ".value", f"operator {op} 需要 value",
                       "补上 value（类型必须匹配字段/operator）")]
    tname = spec["type"]
    if op in ("in", "not_in"):
        if not isinstance(value, list) or not value:
            return [_issue("NF-CR-002", path + ".value", f"operator {op} 的 value 必须是非空数组",
                           "例如 {\"field\":\"language\",\"op\":\"in\",\"value\":[\"en\",\"de\"]}")]
        for j, item in enumerate(value):
            if not _scalar_ok(item):
                issues.append(_issue("NF-CR-002", f"{path}.value[{j}]", f"{op} 的数组元素必须是标量（字符串/整数/布尔）",
                                     "只用标量值"))
            elif tname != "custom" and not _type_ok(tname, item):
                issues.append(_issue("NF-CR-002", f"{path}.value[{j}]",
                                     f"{op} 的数组元素类型应为 {tname}，实际为 {_type_name(item)}",
                                     f"把数组元素改成 {tname}（字段 {field} 的类型）"))
        return issues
    if op == "contains":
        if not isinstance(value, str):
            return [_issue("NF-CR-002", path + ".value", "contains 的 value 必须是字符串（子串包含）",
                           "给出字符串子串，如 domain contains \"legal\"")]
        return issues
    if op in ORDERED_OPS:
        if not (isinstance(value, int) and not isinstance(value, bool)):
            return [_issue("NF-CR-002", path + ".value",
                           f"{op} 的 value 必须是整数（仅数值比较），实际为 {_type_name(value)} {_fmt(value)}",
                           "给整数值；字符串/布尔不支持大小比较")]
        return issues
    # eq / ne
    if not _scalar_ok(value):
        return [_issue("NF-CR-002", path + ".value", f"{op} 的 value 必须是标量（字符串/整数/布尔）",
                       "不要给数组/对象；集合比较用 in/not_in")]
    if tname != "custom" and not _type_ok(tname, value):
        return [_issue("NF-CR-002", path + ".value",
                       f"{op} 的 value 类型应为 {tname}，实际为 {_type_name(value)}（字段 {field}）",
                       f"把 value 改成 {tname} 类型")]
    if tname == "custom" and not _scalar_ok(value):  # pragma: no cover - 已拦
        return issues
    return issues


def _check_condition(cond: Any, path: str) -> list[dict]:
    """语义检查条件 AST（结构已由 closed schema 保证）；返回 NF-CR-002 issues。"""
    if not isinstance(cond, dict):
        return [_issue("NF-CR-002", path, "条件必须是对象", "用 {all:[...]}/{any:[...]}/{not:...}/{field,op,value}")]
    if "all" in cond or "any" in cond:
        key = "all" if "all" in cond else "any"
        children = cond[key]
        if not isinstance(children, list) or not children:
            return [_issue("NF-CR-002", path + "." + key, f"{key} 条件数组不能为空",
                           f"{key} 至少给出一个子条件（结构 schema 也要求 minItems 1）")]
        issues: list[dict] = []
        for i, child in enumerate(children):
            issues.extend(_check_condition(child, f"{path}.{key}[{i}]"))
        return issues
    if "not" in cond:
        return _check_condition(cond["not"], path + ".not")
    return _check_compare(cond, path)


# --------------------------------------------------------------------------- contradiction / unreachable

def _atom(cond: dict) -> tuple[dict, bool] | None:
    """把简单 not(compare) 归一成 (compare, negated)；其他组合返回 None。"""
    if "field" in cond and "op" in cond:
        return cond, False
    if "not" in cond and isinstance(cond["not"], dict) and "field" in cond["not"] and "op" in cond["not"]:
        neg = dict(cond["not"])
        negops = {"eq": "ne", "ne": "eq", "in": "not_in", "not_in": "in"}
        if neg.get("op") in negops:
            neg["op"] = negops[neg["op"]]
            return neg, False
        return cond["not"], True
    return None


def _contradiction(cond: dict, path: str) -> dict | None:
    """轻量静态矛盾检查：只看 all 顶层合取（含简单 not 归一）；发现不可满足给 path/fix。"""
    atoms: list[tuple[dict, str]] = []
    if "all" in cond:
        for i, child in enumerate(cond["all"]):
            norm = _atom(child)
            if norm is not None and not norm[1]:
                atoms.append((norm[0], f"{path}.all[{i}]"))
    elif "field" in cond:
        atoms.append((cond, path))
    else:
        return None
    by_field: dict[str, list[tuple[dict, str]]] = {}
    for atom, p in atoms:
        by_field.setdefault(atom["field"], []).append((atom, p))
    for field, items in by_field.items():
        spec = _field_spec(field) or {}
        ftype = spec.get("type")
        eq_vals: list[tuple[Any, str]] = []
        ne_vals: list[tuple[Any, str]] = []
        in_sets: list[tuple[list, str]] = []
        not_in_sets: list[tuple[list, str]] = []
        lower: tuple[int, str] | None = None
        upper: tuple[int, str] | None = None
        for atom, p in items:
            op = atom["op"]
            v = atom.get("value")
            if op == "eq":
                eq_vals.append((v, p))
            elif op == "ne":
                ne_vals.append((v, p))
            elif op == "in":
                in_sets.append((v, p))
            elif op == "not_in":
                not_in_sets.append((v, p))
            elif op in ORDERED_OPS and isinstance(v, int) and not isinstance(v, bool):
                if op == "gt":
                    b = (v + 1, p)
                    lower = b if lower is None or b[0] > lower[0] else lower
                elif op == "gte":
                    b = (v, p)
                    lower = b if lower is None or b[0] > lower[0] else lower
                elif op == "lt":
                    b = (v - 1, p)
                    upper = b if upper is None or b[0] < upper[0] else upper
                else:  # lte
                    b = (v, p)
                    upper = b if upper is None or b[0] < upper[0] else upper
        if eq_vals:
            first_v, first_p = eq_vals[0]
            for v, p in eq_vals[1:]:
                if not _scalar_eq(v, first_v):
                    return _issue("NF-CR-002", p,
                                  f"条件矛盾：{field} 同时 eq {_fmt(first_v)} 与 eq {_fmt(v)}，永远不可能满足",
                                  f"删掉冲突的 eq 分支或改为 any（{first_p} 与 {p}）")
            for v, p in ne_vals:
                if _scalar_eq(v, first_v):
                    return _issue("NF-CR-002", p,
                                  f"条件矛盾：{field} 同时 eq 与 ne {_fmt(v)}",
                                  "删掉 eq/ne 冲突之一")
            for vals, p in in_sets:
                if not any(_scalar_eq(first_v, x) for x in vals):
                    return _issue("NF-CR-002", p,
                                  f"条件矛盾：{field} eq {_fmt(first_v)} 不在 in {_fmt(vals)} 中",
                                  "让 in 包含 eq 值或删掉冲突条件")
            for vals, p in not_in_sets:
                if any(_scalar_eq(first_v, x) for x in vals):
                    return _issue("NF-CR-002", p,
                                  f"条件矛盾：{field} eq {_fmt(first_v)} 同时被 not_in {_fmt(vals)} 排除",
                                  "删除冲突的 not_in/eq 条件之一")
        for vals, p in in_sets:
            for vals2, p2 in not_in_sets:
                if all(any(_scalar_eq(x, y) for y in vals2) for x in vals):
                    return _issue("NF-CR-002", p2,
                                  f"条件矛盾：{field} 的 in {_fmt(vals)} 全部被 not_in {_fmt(vals2)} 排除",
                                  "放宽 in 或 not_in 使至少一个候选值可满足")
        if lower is not None and upper is not None and lower[0] > upper[0]:
            return _issue("NF-CR-002", upper[1],
                          f"条件矛盾：{field} 的数值下界 {lower[0]} > 上界 {upper[0]}（范围为空）",
                          "调整 gt/gte/lt/lte 边界使下界 <= 上界")
        if ftype == "boolean" and len({v for v, _ in eq_vals}) and len(eq_vals) > 1:
            pass
    return None


# --------------------------------------------------------------------------- choose semantic validation + resolution

def _validate_choose(choose: dict, path: str, store: dict) -> tuple[list[dict], dict | None]:
    """校验 choose 目标并解析真实 recipe 引用 → (issues, resolved_target|None)。"""
    issues: list[dict] = []
    rid = choose.get("recipe_id")
    if rid is None:
        if "recipe_version" in choose or "recipe_digest" in choose:
            issues.append(_issue("NF-CR-002", path + ".recipe_id",
                                 "recipe_version/recipe_digest 只能与 recipe_id 一起使用",
                                 "补上 recipe_id，或删除 recipe_version/recipe_digest（仅 branch 目标）"))
        return issues, None
    bucket = store["index"].get(rid)
    if not bucket:
        if rid in store.get("ids", set()):
            reason = f"recipe_id {rid} 在 store 中存在文件但不满足 nf-recipe/1（invalid）"
        else:
            reason = f"choose 目标 recipe_id {rid} 不存在于 <root>/recipes store"
        issues.append(_issue("NF-CR-002", path + ".recipe_id", reason,
                             "把 recipe_id 改成 <root>/recipes 中真实存在的 nf-recipe/1 id，或用 nf conditional-route validate 检查"))
        return issues, None
    valid_entries = [e for e in bucket.values() if not e.get("conflict")]
    if not valid_entries:
        return [_issue("NF-CR-002", path + ".recipe_id", f"recipe_id {rid} 在 store 中没有无冲突的有效版本",
                       "修复 store 中同 id+version 冲突的 recipe 文件")], None
    entry = None
    ver = choose.get("recipe_version")
    if ver is not None:
        entry = bucket.get(ver)
        if entry is None:
            if (rid, ver) in store.get("invalid", {}):
                reason = f"recipe {rid}@{ver} 在 store 中不满足 nf-recipe/1（invalid）"
            else:
                reason = f"recipe {rid}@{ver} 不存在于 store"
            issues.append(_issue("NF-CR-002", path + ".recipe_version", reason,
                                 "改用 store 中存在的版本，或省略 recipe_version 取最新有效版本"))
            return issues, None
        if entry.get("conflict"):
            return [_issue("NF-CR-002", path + ".recipe_version", f"recipe {rid}@{ver} 在 store 中同版本多文件冲突",
                           "修复 store 冲突")], None
    dg = choose.get("recipe_digest")
    if dg is not None:
        if entry is not None:
            if entry["digest"] != dg:
                issues.append(_issue("NF-CR-002", path + ".recipe_digest",
                                     f"recipe_digest 不符：声明 {dg}，{rid}@{entry['version']} 实际 canonical digest 为 {entry['digest']}",
                                     "用 nf recipe 真实文件的 canonical digest 重算 route_digest；不要手改 recipe_digest"))
                return issues, None
        else:
            matches = [e for e in valid_entries if e["digest"] == dg]
            if not matches:
                issues.append(_issue("NF-CR-002", path + ".recipe_digest",
                                     f"recipe_digest {dg} 不匹配 recipe {rid} 的任何有效版本",
                                     "重算真实 recipe 的 canonical digest 或删除 recipe_digest"))
                return issues, None
            entry = sorted(matches, key=lambda e: _ver_tuple(e["version"]))[-1]
    if entry is None:
        entry = sorted(valid_entries, key=lambda e: _ver_tuple(e["version"]))[-1]
    return issues, {"recipe_id": rid, "version": entry["version"], "digest": entry["digest"]}


# --------------------------------------------------------------------------- core _check_doc

def _check_doc(doc: Any, root: Path, store: dict | None = None) -> tuple[list[dict], dict, dict]:
    """返回 (issues, checks, ctx)。不抛错；validate/show/evaluate/test/verify/save 共用。"""
    checks = {"schema": False, "digest": False, "rules": False, "conditions": False,
              "choose": False, "default": False}
    issues: list[dict] = []
    ctx: dict[str, Any] = {"store": None, "resolved_rules": {}, "resolved_default": None, "recipes_checked": 0}
    if not isinstance(doc, dict):
        issues.append(_issue("NF-CR-001", "$", "route 顶层必须是 JSON 对象",
                             "按 nf-conditional-route/1 给出 {schema,id,name,version,rules,default,created,by,route_digest}"))
        return issues, checks, ctx
    structural = _structural_issues(doc)
    if structural:
        issues.extend(structural)
        return issues, checks, ctx
    checks["schema"] = True
    computed = _safe_route_digest(doc)
    if computed is None:
        issues.append(_issue("NF-CR-001", "$", "route 不可 canonical（含浮点/非法类型/非法键）",
                             "只用整数/字符串/布尔/null/对象/数组；不要写浮点"))
    elif computed != doc["route_digest"]:
        issues.append(_issue("NF-CR-003", "$.route_digest",
                             f"route_digest 不符：声明 {doc['route_digest']}，复算 {computed}（route 被改或未重算摘要）",
                             "以 sha256(canonical(route 去掉 route_digest)) 重算并写回；不要手改已存 route"))
    else:
        checks["digest"] = True
    if store is None:
        try:
            store = _load_store(Path(root))
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-CR-002", "$.rules", f"recipe store 不可读: {exc}",
                                 "检查 <root>/recipes/*.json 与 app/schema/nf-recipe.schema.json"))
            return issues, checks, ctx
    ctx["store"] = store
    rules = doc["rules"]
    rule_issues: list[dict] = []
    cond_issues: list[dict] = []
    choose_issues: list[dict] = []
    default_issues: list[dict] = []
    seen_ids: dict[str, int] = {}
    seen_orders: dict[int, int] = {}
    for i, rule in enumerate(rules):
        p = f"$.rules[{i}]"
        rid = rule["id"]
        if rid in seen_ids:
            rule_issues.append(_issue("NF-CR-002", p + ".id",
                                      f"rule id 重复：{rid!r} 已在 rules[{seen_ids[rid]}] 使用",
                                      "每个 rule id 必须唯一（给不同规则不同 id）"))
        else:
            seen_ids[rid] = i
        order = rule["order"]
        if order in seen_orders:
            rule_issues.append(_issue("NF-CR-002", p + ".order",
                                      f"rule order 重复：{order} 已在 rules[{seen_orders[order]}] 使用",
                                      "order 必须唯一整数；求值按 order 升序"))
        else:
            seen_orders[order] = i
        cond_issues.extend(_check_condition(rule["when"], p + ".when"))
        contra = _contradiction(rule["when"], p + ".when")
        if contra is not None:
            cond_issues.append(contra)
        cissues, resolved = _validate_choose(rule["choose"], p + ".choose", store)
        choose_issues.extend(cissues)
        if "recipe_id" in rule["choose"]:
            ctx["recipes_checked"] += 1
        if resolved is not None:
            ctx["resolved_rules"][rid] = resolved
    # 不可达：按求值顺序，更早规则 when 与更晚规则 canonical 完全相同 → 后者永远选不到
    ordered = sorted(enumerate(rules), key=lambda t: (t[1]["order"], t[0]))
    seen_cond: dict[str, str] = {}
    for idx, rule in ordered:
        try:
            key = digest(rule["when"])
        except CanonicalError:  # pragma: no cover
            continue
        if key in seen_cond:
            cond_issues.append(_issue("NF-CR-002", f"$.rules[{idx}].when",
                                      f"规则 {rule['id']!r} 不可达：when 与更早求值的规则 {seen_cond[key]!r} 完全相同",
                                      "删除重复规则或修改 when 使其可达"))
        else:
            seen_cond[key] = rule["id"]
    default = doc.get("default")
    if default is None:
        checks["default"] = True
    else:
        dissues, default_resolved = _validate_choose(default, "$.default", store)
        default_issues.extend(dissues)
        if "recipe_id" in default:
            ctx["recipes_checked"] += 1
        if default_resolved is not None:
            ctx["resolved_default"] = default_resolved
    checks["rules"] = not rule_issues
    checks["conditions"] = not cond_issues
    checks["choose"] = not choose_issues
    checks["default"] = not default_issues
    issues.extend(rule_issues)
    issues.extend(cond_issues)
    issues.extend(choose_issues)
    issues.extend(default_issues)
    return issues, checks, ctx


def build_validation(doc: Any, root: Path | str, *, store: dict | None = None) -> dict:
    root = Path(root)
    issues, _checks, ctx = _check_doc(doc, root, store)
    if isinstance(doc, dict):
        rid = doc.get("id") if isinstance(doc.get("id"), str) else None
        rdig = doc.get("route_digest") if isinstance(doc.get("route_digest"), str) else None
        n_rules = len(doc["rules"]) if isinstance(doc.get("rules"), list) else 0
    else:
        rid = rdig = None
        n_rules = 0
    report = {
        "schema": VALIDATION_SCHEMA,
        "valid": not issues,
        "route_id": rid,
        "route_digest": rdig,
        "issues": issues,
        "summary": {"rules_count": n_rules, "error_count": len(issues),
                    "codes": list(dict.fromkeys(i["code"] for i in issues))},
    }
    report["validation_digest"] = digest(report)
    return report


def validate_route(doc: Any, root: Path | str) -> list[dict]:
    return build_validation(doc, root)["issues"]


# --------------------------------------------------------------------------- target loading (read-only)

def load_target(root: Path, ref: str | None = None, file_path: str | None = None) -> tuple[Any, dict]:
    """按位置参数(route id 或 .json 路径) 或 --file 读取 route（只读，不建目录）。"""
    if ref and file_path:
        raise AppError("NF-CR-006", message="目标的 route id/路径 与 --file 只能给一个",
                       fix="用 nf conditional-route <cmd> <id|route.json> 或 ... --file <route.json>", path="$")
    if not ref and not file_path:
        raise AppError("NF-CR-006", message="需要 route id 或 --file <route.json>",
                       fix="给出 <root>/conditional-routes/ 里的 route id，或 --file route.json", path="$")
    if file_path:
        p = Path(file_path)
        if not p.is_file():
            raise AppError("NF-CR-005", message=f"route 文件不存在: {file_path}",
                           fix="检查 --file 路径；或先 nf conditional-route save ... --confirm", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-CR-001", message=f"route 文件不是合法 JSON: {file_path}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    raw = str(ref)
    p = Path(raw)
    if p.is_file() or raw.lower().endswith(".json"):
        if not p.is_file():
            raise AppError("NF-CR-005", message=f"route 文件不存在: {raw}",
                           fix="检查路径；或给出 <root>/conditional-routes/ 中已保存的 route id", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-CR-001", message=f"route 文件不是合法 JSON: {raw}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    if not ROUTE_ID_RE.fullmatch(raw):
        raise AppError("NF-CR-006", message=f"route 目标既不是已存在的 .json 文件，也不是合法 id（cr_...）: {raw!r}",
                       fix="用 nf conditional-route list 查看已保存 route id", path="$")
    sp = routes_dir(root) / f"{raw}.json"
    if not sp.is_file():
        raise AppError("NF-CR-005", message=f"条件路由不存在: {raw}（期望 {sp}）",
                       fix="用 nf conditional-route list 查看已保存 route；或先 save", path=str(sp))
    try:
        doc = read_json(sp)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-CR-001", message=f"已保存 route 不是合法 JSON: {sp}: {exc}",
                       fix="从备份恢复或重新 save 合法 route；不要手改 store 文件", path=str(sp)) from exc
    return doc, {"kind": "store", "path": str(sp)}


# --------------------------------------------------------------------------- save / list / show (write + read-only)

def save_route(root: Path | str, doc: Any, *, confirm: bool = False, store: dict | None = None) -> dict:
    """保存 route 到 <root>/conditional-routes/<id>.json；必须 confirm；非法零写。"""
    root = Path(root)
    if not confirm:
        raise AppError("NF-CR-006", message="save 必须显式 --confirm；未写任何文件",
                       fix="确认规则后加 --confirm 再 save", path="$")
    validation_store = store
    issues, checks, _ctx = _check_doc(doc, root, validation_store)
    if issues:
        validation = build_validation(doc, root, store=validation_store)
        _raise_priority(issues, "save 被拒（零写）", result={"validation": validation, "issues": issues, "written": False})
    assert isinstance(doc, dict)
    path = routes_dir(root) / f"{doc['id']}.json"
    status = "created"
    written = True
    if path.exists():
        try:
            existing = read_json(path)
        except Exception:  # noqa: BLE001
            existing = None
        if existing == doc:
            status = "already"
            written = False
        else:
            raise AppError("NF-CR-007", message=f"条件路由 id 已存在且内容不同: {doc['id']}（{path}）；未覆盖任何文件",
                           fix="换一个新 route id（或新名称/新规则生成新 id）；不要覆盖旧 route", path="$.id",
                           result={"written": False, "route_id": doc["id"]})
    if status == "created":
        write_json_atomic(path, doc, canonical=False)
    result = {
        "schema": SAVE_SCHEMA,
        "status": status,
        "route_id": doc["id"],
        "name": doc["name"],
        "version": doc["version"],
        "rules_count": len(doc["rules"]),
        "route_digest": doc["route_digest"],
        "path": str(path),
        "written": written,
    }
    result["validation_digest"] = build_validation(doc, root, store=validation_store)["validation_digest"]
    return result


def list_routes(root: Path | str) -> dict:
    root = Path(root)
    d = routes_dir(root)
    entries: list[dict] = []
    store = None
    try:
        store = _load_store(root)
    except Exception:  # noqa: BLE001
        store = None
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            entries.append({"id": p.stem, "name": None, "version": None, "rules_count": 0, "route_digest": None,
                            "valid": False, "issue_count": 1, "codes": ["NF-CR-001"], "path": rel,
                            "reason": str(exc)[:200]})
            continue
        validation = build_validation(doc, root, store=store) if store is not None else build_validation(doc, root)
        entries.append({
            "id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else p.stem,
            "name": doc.get("name") if isinstance(doc, dict) and isinstance(doc.get("name"), str) else None,
            "version": doc.get("version") if isinstance(doc, dict) and isinstance(doc.get("version"), int) else None,
            "rules_count": validation["summary"]["rules_count"],
            "route_digest": doc.get("route_digest") if isinstance(doc, dict) and isinstance(doc.get("route_digest"), str) else None,
            "valid": validation["valid"],
            "issue_count": len(validation["issues"]),
            "codes": validation["summary"]["codes"],
            "path": rel,
        })
    entries.sort(key=lambda e: (str(e.get("id") or ""), str(e.get("path") or "")))
    report = {"schema": LIST_SCHEMA, "routes": entries, "count": len(entries)}
    report["list_digest"] = digest(report)
    return report


def show_route(root: Path | str, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, source = load_target(root, ref, file_path)
    if not isinstance(doc, dict) or _structural_issues(doc):
        validation = build_validation(doc, root)
        _raise_first(validation["issues"], "show 需要结构合法 route", result={"validation": validation})
    computed = _safe_route_digest(doc)
    if computed != doc["route_digest"]:
        validation = build_validation(doc, root)
        issue = next((i for i in validation["issues"] if i["code"] == "NF-CR-003"), None) or _issue(
            "NF-CR-003", "$.route_digest",
            f"route_digest 不符：声明 {doc['route_digest']}，复算 {computed}（route 被改或未重算摘要）",
            "以 sha256(canonical(route 去掉 route_digest)) 重算并写回；不要手改已存 route")
        raise AppError("NF-CR-003", message=f"show 失败（tamper）：{issue['reason']}", fix=issue["fix"],
                       path=issue["path"], result={"validation": validation})
    validation = build_validation(doc, root)
    return {
        "schema": SHOW_SCHEMA,
        "source": source,
        "route": doc,
        "route_digest": doc["route_digest"],
        "recomputed_digest": computed,
        "valid": validation["valid"],
        "issues": validation["issues"],
        "validation_digest": validation["validation_digest"],
    }


# --------------------------------------------------------------------------- facts validation + evaluation

def _validate_facts(facts: Any, base_path: str = "$.facts") -> list[dict]:
    issues: list[dict] = []
    if not isinstance(facts, dict):
        return [_issue("NF-CR-004", base_path, "facts 必须是 JSON 对象（字段 -> 标量值）",
                       "传如 {\"language\":\"en\",\"length\":800,\"domain\":\"legal\",\"has_data\":true}")]
    for k, v in facts.items():
        p = f"{base_path}.{k}"
        if not isinstance(k, str):
            issues.append(_issue("NF-CR-004", base_path, "facts 的键必须是字符串", "用字符串字段名"))
            continue
        if k in BUILTIN_FIELDS:
            tname = BUILTIN_FIELDS[k]["type"]
            if not _type_ok(tname, v):
                issues.append(_issue("NF-CR-004", p, f"facts.{k} 类型应为 {tname}，实际为 {_type_name(v)}",
                                     f"把 facts.{k} 写成 {tname}" + ("（>=0 的整数）" if tname == "integer" else "")))
            elif tname == "integer" and v < 0:
                issues.append(_issue("NF-CR-004", p, f"facts.{k} 不能为负数（实际 {v}）", "给 >= 0 的长度整数"))
        elif CUSTOM_FIELD_RE.fullmatch(k):
            if not _scalar_ok(v):
                issues.append(_issue("NF-CR-004", p, f"自定义事实 {k} 必须是标量（字符串/整数/布尔），实际为 {_type_name(v)}",
                                     "自定义事实只支持标量；不要传对象/数组/null/浮点"))
        else:
            issues.append(_issue("NF-CR-004", p,
                                 f"未知事实字段 {k!r}；允许 language/length/domain/has_data 或 custom.<name>",
                                 "改名为内置字段，或自定义字段用 custom.<小写名>（如 custom.tone）"))
    return issues


def _compare_reason(field: str, op: str, expected: Any, has_expected: bool, present: bool,
                    fv: Any, matched: bool) -> str:
    fact = f"facts.{field}=" + _fmt(fv) if present else f"facts.{field} 缺失"
    if op == "exists":
        return f"{field} exists：{fact} → {'匹配' if matched else '不匹配'}"
    exp = _fmt(expected)
    word = "匹配" if matched else "不匹配"
    return f"{field} {op} {exp}：{fact} → {word}"


def _eval_compare(cond: dict, facts: dict, path: str) -> dict:
    field = cond["field"]
    op = cond["op"]
    has_expected = "value" in cond
    expected = cond.get("value")
    present = field in facts
    fv = facts.get(field) if present else None
    node: dict[str, Any] = {"kind": "compare", "path": path, "field": field, "op": op,
                            "matched": False, "reason": "", "fact_present": present}
    if has_expected:
        node["value"] = expected
    if present:
        node["fact_value"] = fv
    matched = False
    spec = _field_spec(field) or {}
    tname = spec.get("type")
    if op == "exists":
        matched = present and fv is not None
    elif not present:
        matched = False
    elif op in ("eq", "ne"):
        exp_t = tname if tname != "custom" else _type_name(expected)
        compatible = _type_ok(exp_t, fv) if exp_t in ("string", "integer", "boolean") else _scalar_eq(fv, expected)
        if not compatible:
            node["reason"] = f"{field} {op} {_fmt(expected)}：facts.{field}={_fmt(fv)} 类型不匹配（{_type_name(fv)} vs {exp_t}）→ 不匹配"
            return node
        eq = _scalar_eq(fv, expected)
        matched = eq if op == "eq" else not eq
    elif op in ("in", "not_in"):
        exp_t = tname if tname != "custom" else (_type_name(expected[0]) if isinstance(expected, list) and expected else "custom")
        if exp_t in ("string", "integer", "boolean") and not _type_ok(exp_t, fv):
            node["reason"] = f"{field} {op} {_fmt(expected)}：facts.{field}={_fmt(fv)} 类型不匹配（{_type_name(fv)} vs {exp_t}）→ 不匹配"
            return node
        is_in = any(_scalar_eq(fv, x) for x in expected)
        matched = is_in if op == "in" else not is_in
    elif op in ORDERED_OPS:
        if not (_type_ok("integer", fv) and _type_ok("integer", expected)):
            node["reason"] = f"{field} {op} {_fmt(expected)}：facts.{field}={_fmt(fv)} 不是可比较的整数 → 不匹配"
            return node
        if op == "gt":
            matched = fv > expected
        elif op == "gte":
            matched = fv >= expected
        elif op == "lt":
            matched = fv < expected
        else:
            matched = fv <= expected
    elif op == "contains":
        if not (isinstance(fv, str) and isinstance(expected, str)):
            node["reason"] = f"{field} contains {_fmt(expected)}：facts.{field}={_fmt(fv)} 不是字符串 → 不匹配"
            return node
        matched = expected in fv
    node["matched"] = bool(matched)
    node["reason"] = _compare_reason(field, op, expected, has_expected, present, fv, bool(matched))
    return node


def _eval_condition(cond: dict, facts: dict, path: str) -> dict:
    if "all" in cond or "any" in cond:
        key = "all" if "all" in cond else "any"
        results = [_eval_condition(child, facts, f"{path}.{key}[{i}]") for i, child in enumerate(cond[key])]
        matched = all(r["matched"] for r in results) if key == "all" else any(r["matched"] for r in results)
        if key == "all":
            if matched:
                reason = f"all 全部满足（{len(results)} 项）"
            else:
                bad = next(r for r in results if not r["matched"])
                reason = f"all 未全部满足：{bad['reason']}"
        else:
            if matched:
                good = next(r for r in results if r["matched"])
                reason = f"any 至少一项满足：{good['reason']}"
            else:
                reason = f"any 均不满足（{len(results)} 项）"
        return {"kind": key, "path": path, "matched": bool(matched), "reason": reason, "results": results}
    if "not" in cond:
        child = _eval_condition(cond["not"], facts, path + ".not")
        matched = not child["matched"]
        return {"kind": "not", "path": path, "matched": matched,
                "reason": f"not({child['reason']}) → {'匹配' if matched else '不匹配'}", "results": [child]}
    return _eval_compare(cond, facts, path)


def _leaves(node: dict, out: list[dict] | None = None) -> list[dict]:
    if out is None:
        out = []
    if node.get("kind") == "compare":
        out.append(node)
    else:
        for child in node.get("results", []):
            _leaves(child, out)
    return out


def _choose_label(choose: dict) -> str:
    parts = []
    if "branch" in choose:
        parts.append("branch=" + str(choose["branch"]))
    if "recipe_id" in choose:
        s = "recipe=" + str(choose["recipe_id"])
        if "recipe_version" in choose:
            s += "@" + str(choose["recipe_version"])
        parts.append(s)
    return ", ".join(parts) if parts else "(empty)"


def _decide(doc: dict, ctx: dict, facts: dict) -> dict:
    """对已校验的 route/facts 求值；不抛错（no_match 也返回 decision，由调用方决定失败方式）。"""
    facts_copy = copy.deepcopy(facts)
    ordered = sorted(enumerate(doc["rules"]), key=lambda t: (t[1]["order"], t[0]))
    trace: list[dict] = []
    chosen: dict | None = None
    matched_rule_id: str | None = None
    matched_rule: dict | None = None
    eval_rule_ids: set[str] = set()
    for idx, rule in ordered:
        node = _eval_condition(rule["when"], facts_copy, "when")
        leaves = _leaves(node, [])
        matched = bool(node["matched"])
        if matched:
            rreason = f"命中规则 {rule['id']}（order={rule['order']}）：{node['reason']}"
        else:
            rreason = f"未命中规则 {rule['id']}（order={rule['order']}）：{node['reason']}"
        trace.append({"rule_id": rule["id"], "rule_order": rule["order"], "matched": matched,
                      "reason": rreason, "condition_results": leaves, "condition_tree": node})
        eval_rule_ids.add(rule["id"])
        if matched:
            chosen = copy.deepcopy(rule["choose"])
            matched_rule_id = rule["id"]
            matched_rule = rule
            break
    rules_evaluated = len(trace)
    not_evaluated = [r["id"] for _i, r in ordered if r["id"] not in eval_rule_ids]
    resolved_target = None
    default_used = False
    if chosen is not None:
        status = "matched"
        resolved_target = ctx["resolved_rules"].get(matched_rule_id)
        reason = (f"规则 {matched_rule_id} 命中（order={matched_rule['order']}），选择 {_choose_label(chosen)}："
                  f"{trace[-1]['reason']}")
    elif doc.get("default") is not None:
        chosen = copy.deepcopy(doc["default"])
        status = "default"
        default_used = True
        resolved_target = ctx["resolved_default"]
        reason = (f"无规则命中（已求值 {rules_evaluated}/{len(doc['rules'])} 条），使用 default 兜底："
                  f"{_choose_label(chosen)}")
    else:
        status = "no_match"
        reason = f"no_match：无规则命中（已求值 {rules_evaluated}/{len(doc['rules'])} 条），且 default 为 null，不选择任何分支"
    decision = {
        "schema": DECISION_SCHEMA,
        "status": status,
        "route_id": doc["id"],
        "route_version": doc["version"],
        "route_digest": doc["route_digest"],
        "facts": facts_copy,
        "facts_digest": digest(facts_copy),
        "chosen": chosen,
        "resolved_target": resolved_target,
        "matched_rule_id": matched_rule_id,
        "matched": status == "matched",
        "default_used": default_used,
        "no_match": status == "no_match",
        "reason": reason,
        "trace": trace,
        "rules_total": len(doc["rules"]),
        "rules_evaluated": rules_evaluated,
        "not_evaluated_rule_ids": not_evaluated,
    }
    decision["decision_digest"] = digest(decision)
    return decision


def evaluate_route(root: Path | str, *, ref: str | None = None, file_path: str | None = None,
                   facts: Any = None) -> dict:
    """求值并返回 decision；无规则命中且 default=null → NF-CR-008 exit 2（result=decision，含完整 trace）。"""
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    issues, _checks, ctx = _check_doc(doc, root)
    if issues:
        validation = build_validation(doc, root)
        _raise_priority(issues, "evaluate 需要合法 route", result={"validation": validation, "issues": issues, "written": False})
    fissues = _validate_facts(facts)
    if fissues:
        first = fissues[0]
        raise AppError("NF-CR-004", message=f"facts 非法：{first['reason']}（共 {len(fissues)} 条）",
                       fix=first["fix"], path=first["path"],
                       result={"schema": FACTS_VALIDATION_SCHEMA, "valid": False, "issues": fissues, "written": False})
    decision = _decide(doc, ctx, facts)
    if decision["no_match"]:
        raise AppError("NF-CR-008",
                       message="条件路由 no_match：" + decision["reason"],
                       fix="给 route 配置 default 兜底，或补齐规则使该 facts 至少命中一条（用 evaluate 查看 trace）",
                       path="$.default", result=decision)
    return decision


# --------------------------------------------------------------------------- cases / trial test

EXPECTED_KEYS = ("branch", "recipe_id", "rule_id", "default_used", "no_match")


def _validate_cases(cases_obj: Any) -> tuple[list[dict] | None, list[dict]]:
    """接受 cases 列表或 {cases:[...]}；返回 (cases, NF-CR-004 issues)。"""
    issues: list[dict] = []
    if isinstance(cases_obj, dict):
        extra = [k for k in cases_obj if k != "cases"]
        if extra:
            issues.append(_issue("NF-CR-004", "$." + extra[0], f"cases 文件顶层只允许 cases 数组，发现多余字段 {extra[0]!r}",
                                 "用 {\"cases\":[...]} 或直接给数组"))
        cases = cases_obj.get("cases")
    else:
        cases = cases_obj
    if not isinstance(cases, list) or not cases:
        issues.append(_issue("NF-CR-004", "$.cases", "cases 必须是非空数组",
                             "每个 case 给 {name,facts,expected_choice}"))
        return None, issues
    if len(cases) > 1000:
        issues.append(_issue("NF-CR-004", "$.cases", f"cases 过多（{len(cases)} > 1000）", "拆批试跑"))
        return None, issues
    names: dict[str, int] = {}
    for i, case in enumerate(cases):
        p = f"$.cases[{i}]"
        if not isinstance(case, dict):
            issues.append(_issue("NF-CR-004", p, "case 必须是对象 {name,facts,expected_choice}", "改成对象"))
            continue
        allowed = {"name", "facts", "expected_choice"}
        for k in case:
            if k not in allowed:
                issues.append(_issue("NF-CR-004", f"{p}.{k}", f"case 含未知字段 {k!r}", "只给 name/facts/expected_choice"))
        for k in ("name", "facts", "expected_choice"):
            if k not in case:
                issues.append(_issue("NF-CR-004", p + "." + k, f"case 缺必填字段 {k}", f"补上 {k}"))
        name = case.get("name")
        if "name" in case:
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                issues.append(_issue("NF-CR-004", p + ".name", "case name 必须是 1..200 字符的非空字符串", "给可读用例名"))
            elif name in names:
                issues.append(_issue("NF-CR-004", p + ".name", f"case name 重复：{name!r} 已在 cases[{names[name]}] 使用",
                                     "每个 case 用唯一 name"))
            else:
                names[name] = i
        if "facts" in case:
            for fi in _validate_facts(case["facts"], p + ".facts"):
                issues.append(fi)
        if "expected_choice" in case:
            exp = case["expected_choice"]
            ep = p + ".expected_choice"
            if isinstance(exp, str):
                if not exp.strip() or len(exp) > 128:
                    issues.append(_issue("NF-CR-004", ep, "expected_choice 字符串必须非空且 <=128 字符（或 \"no_match\"）",
                                         "给 branch/recipe_id 名，或 \"no_match\""))
            elif isinstance(exp, dict):
                if not exp:
                    issues.append(_issue("NF-CR-004", ep, "expected_choice 对象不能为空", "至少给 branch/recipe_id/rule_id/default_used/no_match 之一"))
                for k in exp:
                    if k not in EXPECTED_KEYS:
                        issues.append(_issue("NF-CR-004", ep + "." + k,
                                             f"expected_choice 未知字段 {k!r}；允许 {', '.join(EXPECTED_KEYS)}",
                                             "只用允许的比较键，或改字符串匹配 branch/recipe_id"))
                for k in ("branch", "recipe_id"):
                    if k in exp and (not isinstance(exp[k], str) or not exp[k].strip()):
                        issues.append(_issue("NF-CR-004", ep + "." + k, f"expected_choice.{k} 必须是非空字符串", "改成非空字符串"))
                if "rule_id" in exp and not (exp["rule_id"] is None or (isinstance(exp["rule_id"], str) and exp["rule_id"].strip())):
                    issues.append(_issue("NF-CR-004", ep + ".rule_id", "expected_choice.rule_id 必须是非空字符串或 null（null 表示期望 default/no_match 无命中规则）", "改成非空字符串或 null"))
                for k in ("default_used", "no_match"):
                    if k in exp and not isinstance(exp[k], bool):
                        issues.append(_issue("NF-CR-004", ep + "." + k, f"expected_choice.{k} 必须是布尔值", "用 true/false"))
            else:
                issues.append(_issue("NF-CR-004", ep, "expected_choice 必须是字符串或对象",
                                     "用 \"branch\" / \"no_match\" 或 {\"branch\":...,\"rule_id\":...}"))
    return cases, issues


def _actual_choice(decision: dict) -> str:
    chosen = decision.get("chosen")
    if decision["no_match"] or not isinstance(chosen, dict):
        return "no_match"
    if "branch" in chosen:
        return str(chosen["branch"])
    if "recipe_id" in chosen:
        return str(chosen["recipe_id"])
    return "no_match"


def _case_compare(case: dict, decision: dict, i: int) -> tuple[bool, str | None, str]:
    exp = case["expected_choice"]
    actual = _actual_choice(decision)
    chosen = decision.get("chosen") if isinstance(decision.get("chosen"), dict) else {}
    if isinstance(exp, str):
        if exp == "no_match":
            if decision["no_match"]:
                return True, None, f"通过：期望 no_match，实际 no_match（{decision['reason']}）"
            return False, f"$.cases[{i}].expected_choice", f"失败：期望 no_match，实际选择了 {actual}（rule={decision['matched_rule_id']}）"
        if actual == exp:
            via = "default 兜底" if decision["default_used"] else f"rule={decision['matched_rule_id']}"
            return True, None, f"通过：期望 {exp}，实际 {actual}（{via}）"
        return False, f"$.cases[{i}].expected_choice", f"失败：期望 {exp}，实际 {actual}（{decision['reason']}）"
    ok = True
    mismatch: str | None = None
    details = []
    for k in EXPECTED_KEYS:
        if k not in exp:
            continue
        want = exp[k]
        if k == "branch":
            got = chosen.get("branch")
        elif k == "recipe_id":
            got = chosen.get("recipe_id")
        elif k == "rule_id":
            got = decision["matched_rule_id"]
        elif k == "default_used":
            got = decision["default_used"]
        else:
            got = decision["no_match"]
        if got != want:
            ok = False
            if mismatch is None:
                mismatch = f"$.cases[{i}].expected_choice.{k}"
            details.append(f"{k} 期望 {want!r} 实际 {got!r}")
    if ok:
        return True, None, f"通过：字段 {', '.join(k for k in EXPECTED_KEYS if k in exp)} 全部符合（actual={actual}）"
    return False, mismatch, "失败：" + "；".join(details) + f"（actual={actual}, status={decision['status']}）"


def test_route(root: Path | str, cases_obj: Any, *, ref: str | None = None, file_path: str | None = None) -> dict:
    """只读试跑：逐 case 求值并按 expected_choice 判定；任一 fail → NF-CR-009 exit 1（result=report）。"""
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    issues, _checks, ctx = _check_doc(doc, root)
    if issues:
        validation = build_validation(doc, root)
        _raise_priority(issues, "test 需要合法 route", result={"validation": validation, "issues": issues, "written": False})
    cases, cissues = _validate_cases(cases_obj)
    if cissues:
        first = cissues[0]
        raise AppError("NF-CR-004", message=f"cases 非法：{first['reason']}（共 {len(cissues)} 条）",
                       fix=first["fix"], path=first["path"],
                       result={"schema": CASES_VALIDATION_SCHEMA, "valid": False, "issues": cissues, "written": False})
    assert cases is not None
    reports: list[dict] = []
    passed = 0
    for i, case in enumerate(cases):
        decision = _decide(doc, ctx, case["facts"])
        ok, mismatch, reason = _case_compare(case, decision, i)
        if ok:
            passed += 1
        reports.append({
            "name": case["name"],
            "passed": ok,
            "expected_choice": copy.deepcopy(case["expected_choice"]),
            "actual_choice": _actual_choice(decision),
            "actual_rule_id": decision["matched_rule_id"],
            "default_used": decision["default_used"],
            "no_match": decision["no_match"],
            "status": decision["status"],
            "reason": reason,
            "mismatch_path": mismatch,
            "trace": decision["trace"],
            "decision_digest": decision["decision_digest"],
        })
    total = len(reports)
    failed = total - passed
    report = {
        "schema": TEST_SCHEMA,
        "route_id": doc["id"],
        "route_digest": doc["route_digest"],
        "total": total,
        "passed": passed,
        "failed": failed,
        "all_passed": failed == 0,
        "failed_cases": [r["name"] for r in reports if not r["passed"]],
        "cases": reports,
    }
    report["report_digest"] = digest(report)
    if failed:
        first_bad = next(r for r in reports if not r["passed"])
        raise AppError("NF-CR-009",
                       message=f"条件路由试跑失败：{failed}/{total} 例未通过；首例 {first_bad['name']!r}：{first_bad['reason']}",
                       fix="查看 report.cases[].expected_choice 与 actual_choice / mismatch_path / trace，修规则或用例后重跑",
                       path=first_bad["mismatch_path"] or "$", result=report)
    return report


# --------------------------------------------------------------------------- verify

def verify_route(root: Path | str, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    issues, checks, ctx = _check_doc(doc, root)
    computed = _safe_route_digest(doc)
    report = {
        "schema": VERIFY_SCHEMA,
        "verified": not issues,
        "route_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else None,
        "route_digest": doc.get("route_digest") if isinstance(doc, dict) and isinstance(doc.get("route_digest"), str) else None,
        "recomputed_digest": computed,
        "checks": checks,
        "issues": issues,
        "rules_checked": len(doc["rules"]) if isinstance(doc, dict) and isinstance(doc.get("rules"), list) else 0,
        "recipes_checked": ctx["recipes_checked"],
    }
    report["verify_digest"] = digest(report)
    if issues:
        _raise_priority(issues, "条件路由 verify 失败", result=report)
    return report
