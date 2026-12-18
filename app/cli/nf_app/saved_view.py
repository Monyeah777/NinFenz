"""V7-27 保存查询 / 智能视图（nf-saved-view/1）核心模块。纯 Python；未接 Rust op/MCP/Studio。

存储（NF Studio 数据根 root 下）：
- view-items/<id>.json   真实 JSON 对象集（nf-view-item/1：requirement / claim / term 等，带字段）
- saved-views/<id>.json  命名保存的查询（nf-saved-view/1，条件 AST：all|any|not + {field,op,value}）
- view-sidebar.json      固定到侧栏的视图顺序（nf-view-sidebar/1，pinned 数组即顺序）

run 每次对当前 view-items/ 重新求值（不缓存结果）：result 含匹配项 + 每项 explain（哪个条件命中）+
view_digest + dataset_digest + result_digest；每条 item 有 object_ref/path/pointer/digest 可解析回当前对象。
tamper/stale fail-closed：NF-SV-001..005。
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

VIEW_SCHEMA = "nf-saved-view/1"
ITEM_SCHEMA = "nf-view-item/1"
SIDEBAR_SCHEMA = "nf-view-sidebar/1"
RESULT_SCHEMA = "nf-view-result/1"
CREATE_SCHEMA = "nf-saved-view-create/1"
LIST_SCHEMA = "nf-saved-view-list/1"
SHOW_SCHEMA = "nf-saved-view-show/1"
PIN_SCHEMA = "nf-view-pin-result/1"
SIDEBAR_SHOW_SCHEMA = "nf-view-sidebar-show/1"
VERIFY_SCHEMA = "nf-saved-view-verify/1"
RESOLVE_SCHEMA = "nf-view-resolve/1"

ITEMS_DIR = "view-items"
VIEWS_DIR = "saved-views"
SIDEBAR_FILE = "view-sidebar.json"

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VIEW_ID_RE = re.compile(r"^vw_[0-9a-f]{16}$")
ITEM_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

KINDS = ("requirement", "claim", "term")
OPS = ("eq", "ne", "in", "gt", "gte", "lt", "lte", "contains", "exists")
# 字段登记表：字段名 → 类型（str / int / bool / enum / str_list）
FIELDS: dict[str, str] = {
    "id": "str",
    "kind": "enum",
    "title": "str",
    "text": "str",
    "tags": "str_list",
    "owner": "str",
    "signed": "bool",
    "priority": "int",
    "sources_count": "int",
    "sources": "str_list",
    "status": "str",
    "expires_at": "str",
    "aliases": "str_list",
}

ITEM_KEYS = {"schema", "id", "kind", "title", "text", "tags", "owner", "signed", "priority",
             "sources_count", "sources", "status", "expires_at", "aliases"}
ITEM_REQUIRED = {"schema", "id", "kind", "title"}
KIND_REQUIRED = {
    "requirement": ("signed",),
    "claim": ("sources_count",),
    "term": ("status",),
}
VIEW_KEYS = {"schema", "id", "name", "description", "query", "created", "by", "updated", "view_digest"}
VIEW_REQUIRED = {"schema", "id", "name", "query", "created", "by", "updated", "view_digest"}
SIDEBAR_KEYS = {"schema", "pinned", "sidebar_digest"}
SIDEBAR_REQUIRED = SIDEBAR_KEYS
RESULT_KEYS = {"schema", "view_id", "view_name", "view_digest", "dataset_digest", "dataset_count",
               "items", "total", "result_digest"}
RESULT_ITEM_KEYS = {"id", "kind", "object_ref", "path", "pointer", "digest", "matched", "explain"}

MAX_NAME = 80
MAX_DESC = 300
MAX_LABEL = 80
MAX_TITLE = 200
MAX_TEXT = 20000
MAX_STR_VALUE = 500
MAX_LIST_ITEMS = 100
MAX_IN_VALUES = 50
MAX_QUERY_DEPTH = 12
MAX_QUERY_NODES = 100
MAX_VIEWS = 1000
MAX_ITEMS = 5000

_FIX = {
    "NF-SV-001": "按 nf saved-view --help 与 app/schema/saved-views/*.schema.json 修正参数/查询 AST/名称；本次未写任何文件",
    "NF-SV-002": "检查 --root、视图 id/名称、view-items/ 数据集与 object_ref；nf saved-view list / sidebar 查看现有对象；本次零写",
    "NF-SV-003": "数据或视图已变化：重新 nf saved-view run 取新结果；--expect-view-digest/--expect-dataset-digest/--expect-sidebar-digest 不符或旧 result 已过期；本次零写",
    "NF-SV-004": "写操作显式给 --confirm（create 另需 --by）；同名视图不同 query/description 冲突，换名字或复用原 query；本次零写",
    "NF-SV-005": "不要手改 saved-views/、view-sidebar.json、view-items/ 或传入的结果对象；从可信副本恢复或重新 create/run；fail-closed 零写、不自动修复",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix or _FIX[code], path=path, result=result)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _dt(v: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(ord(ch) < 32 for ch in v)


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-SV-001", f"--at 非法（ISO8601，如 2026-12-19T09:00:00Z）: {at!r}", path="$.at")
    return at


def _by_arg(by: Any) -> str:
    if by is None or by == "":
        _err("NF-SV-004", "缺 --by：写操作需要具名执行人", result={"gate": "by"})
    if not _valid_label(by):
        _err("NF-SV-001", f"--by 非法（1..{MAX_LABEL} 字符、首尾无空白、无控制符）: {by!r}", path="$.by")
    return by


def _check_name(name: Any) -> str:
    if not isinstance(name, str) or not (1 <= len(name) <= MAX_NAME) or name != name.strip():
        _err("NF-SV-001", f"name 必须是 1..{MAX_NAME} 字符的非空字符串（首尾无空白）: {name!r}", path="$.name")
    if any(ord(ch) < 32 for ch in name):
        _err("NF-SV-001", "name 不得含控制字符", path="$.name")
    if VIEW_ID_RE.fullmatch(name):
        _err("NF-SV-001", "name 不得与视图 id 形似（vw_<16hex>）", path="$.name")
    return name


def _check_desc(desc: Any) -> str | None:
    if desc is None or desc == "":
        return None
    if not isinstance(desc, str) or len(desc) > MAX_DESC or any(ord(ch) < 32 and ch not in "\t" for ch in desc):
        _err("NF-SV-001", f"description 必须是不超过 {MAX_DESC} 字符的字符串（无控制符）", path="$.description")
    return desc


# --------------------------------------------------------------------------- JSON input helpers

def _parse_input(text: str, *, what: str) -> Any:
    try:
        value = loads_strict(text)
    except JsonParseError as exc:
        _err("NF-SV-001", f"{what} 不是合法 JSON（禁 BOM/重复键/浮点/NaN）: {exc}")
    return value


def read_input_json(source: Any, *, what: str = "--query") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-SV-001", f"{what} 不能为空")
    if source == "-":
        return _parse_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_input(source, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-SV-001", f"{what} 文件不存在: {raw}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-SV-001", f"{what} 读取失败: {exc}")
    return _parse_input(text, what=what)


def _write_file_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- query validation / normalization

def _scalar_ok(ftype: str, v: Any) -> bool:
    if ftype == "str":
        return isinstance(v, str) and len(v) <= MAX_STR_VALUE and "\x00" not in v
    if ftype == "int":
        return _is_int(v)
    if ftype == "bool":
        return isinstance(v, bool)
    if ftype == "enum":
        return isinstance(v, str) and v in KINDS
    if ftype == "str_list":
        return (isinstance(v, list) and len(v) <= MAX_LIST_ITEMS
                and all(isinstance(x, str) and 1 <= len(x) <= MAX_STR_VALUE and "\x00" not in x for x in v))
    return False


def _type_name(ftype: str) -> str:
    return {"str": "字符串", "int": "整数", "bool": "布尔", "enum": "枚举字符串", "str_list": "字符串数组"}[ftype]


def _norm_leaf(node: dict, path: str) -> dict:
    extra = set(node) - {"field", "op", "value"}
    if extra:
        _err("NF-SV-001", f"条件叶节点含未知字段 {sorted(extra)}（只允许 field/op/value）", path=path)
    field = node.get("field")
    if not isinstance(field, str) or field not in FIELDS:
        _err("NF-SV-001", f"未知 field: {field!r}（可用字段: {', '.join(sorted(FIELDS))}）", path=path + ".field")
    op = node.get("op")
    if not isinstance(op, str) or op not in OPS:
        _err("NF-SV-001", f"未知 op: {op!r}（可用 op: {', '.join(OPS)}）", path=path + ".op")
    ftype = FIELDS[field]
    if op == "exists":
        if "value" in node:
            value = node["value"]
            if not isinstance(value, bool):
                _err("NF-SV-001", f"exists 的 value 必须是布尔（缺省 true）: {value!r}", path=path + ".value")
        else:
            value = True
        return {"field": field, "op": op, "value": value}
    if "value" not in node:
        _err("NF-SV-001", f"op={op} 需要 value", path=path + ".value")
    value = node["value"]
    if op in ("eq", "ne"):
        if not _scalar_ok(ftype, value):
            _err("NF-SV-001", f"类型不符：{field} 是{_type_name(ftype)}字段，{op} 的 value 类型不匹配: {value!r}",
                 path=path + ".value")
    elif op == "in":
        if ftype not in ("str", "int", "bool", "enum"):
            _err("NF-SV-001", f"in 不支持{_type_name(ftype)}字段 {field}（数组字段请用 contains）", path=path + ".op")
        if not isinstance(value, list) or not (1 <= len(value) <= MAX_IN_VALUES):
            _err("NF-SV-001", f"in 的 value 必须是非空数组（1..{MAX_IN_VALUES} 项）", path=path + ".value")
        for i, item in enumerate(value):
            if not _scalar_ok(ftype, item):
                _err("NF-SV-001", f"类型不符：in[{i}] 不是{_type_name(ftype)}（字段 {field}）: {item!r}",
                     path=f"{path}.value[{i}]")
    elif op in ("gt", "gte", "lt", "lte"):
        if ftype not in ("str", "int"):
            _err("NF-SV-001", f"{op} 只支持字符串/整数字段，字段 {field} 是{_type_name(ftype)}", path=path + ".op")
        if not _scalar_ok(ftype, value):
            _err("NF-SV-001", f"类型不符：{op} 的 value 必须是{_type_name(ftype)}（字段 {field}）: {value!r}",
                 path=path + ".value")
    elif op == "contains":
        if ftype == "str":
            if not (isinstance(value, str) and 1 <= len(value) <= MAX_STR_VALUE and "\x00" not in value):
                _err("NF-SV-001", f"类型不符：contains 作用于字符串字段 {field} 时 value 必须是非空字符串",
                     path=path + ".value")
        elif ftype == "str_list":
            if not (isinstance(value, str) and 1 <= len(value) <= MAX_STR_VALUE and "\x00" not in value):
                _err("NF-SV-001", f"类型不符：contains 作用于数组字段 {field} 时 value 必须是字符串",
                     path=path + ".value")
        else:
            _err("NF-SV-001", f"contains 只支持字符串/字符串数组字段，字段 {field} 是{_type_name(ftype)}", path=path + ".op")
    else:  # pragma: no cover - OPS 已穷举
        _err("NF-SV-001", f"未知 op: {op!r}", path=path + ".op")
    return {"field": field, "op": op, "value": value}


def normalize_query(query: Any) -> dict:
    """校验并规范化条件 AST：{all:[...]}|{any:[...]}|{not:node}|{field,op,value}（接受 {compare:leaf} 语法糖）。"""
    counter = [0]

    def walk(node: Any, path: str, depth: int) -> dict:
        counter[0] += 1
        if counter[0] > MAX_QUERY_NODES:
            _err("NF-SV-001", f"查询节点数超过上限 {MAX_QUERY_NODES}", path=path)
        if depth > MAX_QUERY_DEPTH:
            _err("NF-SV-001", f"查询嵌套深度超过上限 {MAX_QUERY_DEPTH}", path=path)
        if not isinstance(node, dict):
            _err("NF-SV-001", f"查询节点必须是对象，实际 {type(node).__name__}", path=path)
        keys = set(node)
        if "compare" in keys:
            if keys != {"compare"}:
                _err("NF-SV-001", "compare 节点只能有 compare 一个键", path=path)
            inner = node["compare"]
            if not isinstance(inner, dict):
                _err("NF-SV-001", "compare 的值必须是叶节点对象 {field,op,value}", path=path + ".compare")
            return _norm_leaf(inner, path + ".compare")
        if keys == {"all"} or keys == {"any"}:
            op = "all" if "all" in keys else "any"
            arr = node[op]
            if not isinstance(arr, list) or len(arr) == 0:
                _err("NF-SV-001", f"{op} 必须是非空数组（至少 1 个子条件）", path=f"{path}.{op}")
            if len(arr) > MAX_QUERY_NODES:
                _err("NF-SV-001", f"{op} 子条件过多（>{MAX_QUERY_NODES}）", path=f"{path}.{op}")
            return {op: [walk(child, f"{path}.{op}[{i}]", depth + 1) for i, child in enumerate(arr)]}
        if keys == {"not"}:
            return {"not": walk(node["not"], path + ".not", depth + 1)}
        if "field" in keys or "op" in keys:
            return _norm_leaf(node, path)
        _err("NF-SV-001", "查询节点必须是 {all:[...]}|{any:[...]}|{not:node}|{field,op,value} 之一", path=path)

    return walk(query, "$.query", 0)


# --------------------------------------------------------------------------- evaluation

def _strict_eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_int(a) and _is_int(b):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_strict_eq(x, y) for x, y in zip(a, b))
    return False


def _compare(op: str, actual: Any, expected: Any, present: bool) -> bool:
    if op == "exists":
        return present is expected
    if not present:
        return False
    if op == "eq":
        return _strict_eq(actual, expected)
    if op == "ne":
        return not _strict_eq(actual, expected)
    if op == "in":
        return any(_strict_eq(actual, x) for x in expected)
    if op in ("gt", "gte", "lt", "lte"):
        if isinstance(actual, bool) or expected is None:
            return False
        if not ((_is_int(actual) and _is_int(expected)) or (isinstance(actual, str) and isinstance(expected, str))):
            return False
        if op == "gt":
            return actual > expected
        if op == "gte":
            return actual >= expected
        if op == "lt":
            return actual < expected
        return actual <= expected
    if op == "contains":
        if isinstance(actual, str) and isinstance(expected, str):
            return expected in actual
        if isinstance(actual, list):
            return any(_strict_eq(x, expected) for x in actual)
        return False
    return False


def evaluate(query: dict, item: dict) -> dict:
    """对单个 item 求值，返回 explain 树（node/matched/children|child|leaf 字段）。"""
    if "all" in query:
        children = [evaluate(c, item) for c in query["all"]]
        return {"node": "all", "matched": all(c["matched"] for c in children), "children": children}
    if "any" in query:
        children = [evaluate(c, item) for c in query["any"]]
        return {"node": "any", "matched": any(c["matched"] for c in children), "children": children}
    if "not" in query:
        child = evaluate(query["not"], item)
        return {"node": "not", "matched": not child["matched"], "child": child}
    field = query["field"]
    op = query["op"]
    expected = query["value"]
    present = field in item
    actual = item.get(field)
    matched = _compare(op, actual, expected, present)
    return {"node": "compare", "field": field, "op": op, "expected": expected, "actual": actual,
            "present": present, "matched": matched}


# --------------------------------------------------------------------------- stored object validation

def _stored_parse(raw: bytes, *, what: str) -> Any:
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-SV-005", f"{what} 不是合法 JSON（禁 BOM/重复键/浮点）: {exc}")


def _check_subset(obj: Any, keys: set, required: set, *, code: str, what: str, path: str) -> None:
    if not isinstance(obj, dict):
        _err(code, f"{what} 必须是对象", path=path)
    extra = set(obj) - keys
    if extra:
        _err(code, f"{what} 含未知字段 {sorted(extra)}（closed）", path=path)
    missing = required - set(obj)
    if missing:
        _err(code, f"{what} 缺字段 {sorted(missing)}", path=path)


def _item_bad(msg: str, path: str):
    _err("NF-SV-005", f"view-items 数据集结构非法：{msg}", path=path)


def _validate_item(item: Any, path: str) -> None:
    if not isinstance(item, dict):
        _item_bad("item 必须是对象", path)
    extra = set(item) - ITEM_KEYS
    if extra:
        _item_bad(f"含未知字段 {sorted(extra)}（closed）", path)
    missing = ITEM_REQUIRED - set(item)
    if missing:
        _item_bad(f"缺字段 {sorted(missing)}", path)
    if item["schema"] != ITEM_SCHEMA:
        _item_bad(f"schema 必须为 {ITEM_SCHEMA}", path + ".schema")
    iid = item["id"]
    if not isinstance(iid, str) or not ITEM_ID_RE.fullmatch(iid):
        _item_bad(f"id 非法: {iid!r}", path + ".id")
    kind = item["kind"]
    if not isinstance(kind, str) or kind not in KINDS:
        _item_bad(f"kind 必须是 {'|'.join(KINDS)}: {kind!r}", path + ".kind")
    title = item["title"]
    if not isinstance(title, str) or not (1 <= len(title) <= MAX_TITLE) or not title.strip():
        _item_bad(f"title 必须是 1..{MAX_TITLE} 字符的非空字符串", path + ".title")
    for k in sorted(set(item) - {"schema", "id", "kind", "title"}):
        ftype = FIELDS[k]
        v = item[k]
        if ftype == "str":
            if not (isinstance(v, str) and len(v) <= (MAX_TEXT if k == "text" else MAX_STR_VALUE) and "\x00" not in v):
                _item_bad(f"{k} 必须是字符串（<= {MAX_TEXT if k == 'text' else MAX_STR_VALUE}）", path + "." + k)
            if k in ("owner", "status") and (not v.strip() or len(v) > 80):
                _item_bad(f"{k} 必须是 1..80 字符的非空字符串", path + "." + k)
            if k == "expires_at":
                ok = isinstance(v, str) and bool(DATE_RE.fullmatch(v))
                if ok:
                    try:
                        datetime.date.fromisoformat(v)
                    except ValueError:
                        ok = False
                if not ok:
                    _item_bad("expires_at 必须是 YYYY-MM-DD 日期", path + ".expires_at")
        elif ftype == "int":
            if not _is_int(v) or v < 0 or v > 1000000:
                _item_bad(f"{k} 必须是 0..1000000 的整数", path + "." + k)
        elif ftype == "bool":
            if not isinstance(v, bool):
                _item_bad(f"{k} 必须是布尔", path + "." + k)
        elif ftype == "str_list":
            if not isinstance(v, list) or len(v) > MAX_LIST_ITEMS:
                _item_bad(f"{k} 必须是字符串数组（<= {MAX_LIST_ITEMS} 项）", path + "." + k)
            seen: set[str] = set()
            for i, el in enumerate(v):
                if not isinstance(el, str) or not (1 <= len(el) <= MAX_STR_VALUE) or "\x00" in el:
                    _item_bad(f"{k}[{i}] 必须是 1..{MAX_STR_VALUE} 字符的字符串", f"{path}.{k}[{i}]")
                if el in seen:
                    _item_bad(f"{k}[{i}] 重复值 {el!r}", f"{path}.{k}[{i}]")
                seen.add(el)
    for req in KIND_REQUIRED[kind]:
        if req not in item:
            _item_bad(f"kind={kind} 的 item 必须带字段 {req}", path)


def _view_bad(msg: str, path: str = "$"):
    _err("NF-SV-005", f"存储视图结构非法（被篡改/损坏）：{msg}", path=path)


def _validate_view_shape(view: Any) -> None:
    if not isinstance(view, dict):
        _view_bad("视图必须是对象")
    extra = set(view) - VIEW_KEYS
    if extra:
        _view_bad(f"含未知字段 {sorted(extra)}（closed）")
    missing = VIEW_REQUIRED - set(view)
    if missing:
        _view_bad(f"缺字段 {sorted(missing)}")
    if view["schema"] != VIEW_SCHEMA:
        _view_bad(f"schema 必须为 {VIEW_SCHEMA}", "$.schema")
    if not isinstance(view["name"], str) or not (1 <= len(view["name"]) <= MAX_NAME) or view["name"] != view["name"].strip():
        _view_bad("name 非法", "$.name")
    if any(ord(ch) < 32 for ch in view["name"]) or VIEW_ID_RE.fullmatch(view["name"]):
        _view_bad("name 含控制符或与 id 形似", "$.name")
    if "description" in view:
        d = view["description"]
        if not isinstance(d, str) or not (1 <= len(d) <= MAX_DESC) or any(ord(ch) < 32 and ch not in "\t" for ch in d):
            _view_bad("description 非法", "$.description")
    if not _valid_at(view["created"]):
        _view_bad("created 不是合法时间", "$.created")
    if not _valid_at(view["updated"]):
        _view_bad("updated 不是合法时间", "$.updated")
    if _dt(view["updated"]) < _dt(view["created"]):
        _view_bad("updated 早于 created", "$.updated")
    if not _valid_label(view["by"]):
        _view_bad("by 非法", "$.by")
    try:
        nq = normalize_query(view["query"])
    except AppError as exc:
        _view_bad(f"query 非法: {exc.message}", "$.query")
    if nq != view["query"]:
        _view_bad("query 不是规范形（须为 all/any/not 或 {field,op,value}，exists 带布尔 value）", "$.query")
    if not isinstance(view["id"], str) or not VIEW_ID_RE.fullmatch(view["id"]):
        _view_bad("id 非法（vw_<16hex>）", "$.id")
    expect_id = view_id_for(view["name"], view["query"], view.get("description"))
    if view["id"] != expect_id:
        _view_bad("id 与 name/query/description 派生不一致", "$.id")
    if not _hex64(view["view_digest"]) or view_digest_of(view) != view["view_digest"]:
        _view_bad("view_digest 与内容不一致", "$.view_digest")


def view_digest_of(view: dict) -> str:
    return digest({k: v for k, v in view.items() if k != "view_digest"})


def view_id_for(name: str, query: dict, description: str | None = None) -> str:
    return "vw_" + digest({"name": name, "query": query, "description": description or ""})[:16]


def sidebar_digest_of(sidebar: dict) -> str:
    return digest({k: v for k, v in sidebar.items() if k != "sidebar_digest"})


def result_digest_of(result: dict) -> str:
    return digest({k: v for k, v in result.items() if k != "result_digest"})


def _empty_sidebar() -> dict:
    sb: dict[str, Any] = {"schema": SIDEBAR_SCHEMA, "pinned": []}
    sb["sidebar_digest"] = sidebar_digest_of(sb)
    return sb


def _load_stored_view(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-SV-005", f"存储视图 {path.name} 读取失败: {exc}")
    obj = _stored_parse(raw, what=f"存储视图 {path.name}")
    if not isinstance(obj, dict):
        _view_bad("顶层必须是对象")
    try:
        if canonical_bytes(obj) != raw:
            _err("NF-SV-005", f"存储视图 {path.name} 不是 canonical 字节（被改/空白重写）", path="$")
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        _err("NF-SV-005", f"存储视图 {path.name} 无法 canonical 化: {exc}")
    _validate_view_shape(obj)
    if path.name != obj["id"] + ".json":
        _view_bad(f"文件名 {path.name} 与 id {obj['id']} 不一致")
    return obj


def _all_views(root: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    names: dict[str, str] = {}
    d = root / VIEWS_DIR
    if d.is_dir():
        files = sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json")
        if len(files) > MAX_VIEWS:
            _err("NF-SV-001", f"saved-views 视图数超过上限 {MAX_VIEWS}")
        for p in files:
            view = _load_stored_view(p)
            if view["id"] in out:
                _view_bad(f"重复视图 id {view['id']}")
            if view["name"] in names:
                _view_bad(f"重复视图 name {view['name']!r}（{names[view['name']]} 与 {view['id']}）")
            out[view["id"]] = view
            names[view["name"]] = view["id"]
    return out


def _read_sidebar(root: Path, *, views: dict[str, dict] | None = None) -> tuple[dict, bool]:
    p = root / SIDEBAR_FILE
    if not p.is_file():
        return _empty_sidebar(), False
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-SV-005", f"view-sidebar.json 读取失败: {exc}")
    obj = _stored_parse(raw, what="view-sidebar.json")
    if not isinstance(obj, dict):
        _err("NF-SV-005", "view-sidebar.json 顶层必须是对象")
    extra = set(obj) - SIDEBAR_KEYS
    if extra:
        _err("NF-SV-005", f"view-sidebar.json 含未知字段 {sorted(extra)}（closed）")
    missing = SIDEBAR_REQUIRED - set(obj)
    if missing:
        _err("NF-SV-005", f"view-sidebar.json 缺字段 {sorted(missing)}")
    if obj["schema"] != SIDEBAR_SCHEMA:
        _err("NF-SV-005", f"view-sidebar.json schema 必须为 {SIDEBAR_SCHEMA}")
    pinned = obj["pinned"]
    if not isinstance(pinned, list) or len(pinned) > MAX_VIEWS:
        _err("NF-SV-005", "view-sidebar.json pinned 必须是数组")
    seen: set[str] = set()
    for i, pid in enumerate(pinned):
        if not isinstance(pid, str) or not VIEW_ID_RE.fullmatch(pid):
            _err("NF-SV-005", f"view-sidebar.json pinned[{i}] 不是合法视图 id: {pid!r}")
        if pid in seen:
            _err("NF-SV-005", f"view-sidebar.json pinned 重复 {pid}")
        seen.add(pid)
    if canonical_bytes(obj) != raw:
        _err("NF-SV-005", "view-sidebar.json 不是 canonical 字节（被改/空白重写）")
    if not _hex64(obj["sidebar_digest"]) or sidebar_digest_of(obj) != obj["sidebar_digest"]:
        _err("NF-SV-005", "view-sidebar.json sidebar_digest 与内容不一致（被改）")
    if views is not None:
        for pid in pinned:
            if pid not in views:
                _err("NF-SV-005", f"view-sidebar.json 固定了不存在的视图 {pid}（被删/篡改）", result={"tamper": "sidebar_pinned_missing"})
    return obj, True


def _resolve_view(root: Path, target: Any, views: dict[str, dict] | None = None) -> dict:
    if not isinstance(target, str) or not target.strip():
        _err("NF-SV-001", f"视图目标必须是视图 id 或名称: {target!r}", path="$.target")
    if views is None:
        views = _all_views(root)
    if VIEW_ID_RE.fullmatch(target):
        view = views.get(target)
        if view is None:
            _err("NF-SV-002", f"视图 {target} 不存在（saved-views/ 中没有）", result={"missing": "view", "id": target})
        return view
    hits = [v for v in views.values() if v["name"] == target]
    if not hits:
        _err("NF-SV-002", f"名为 {target!r} 的视图不存在（也不是合法视图 id）", result={"missing": "view", "name": target})
    if len(hits) > 1:
        _err("NF-SV-005", f"名为 {target!r} 的视图不止一个（存储被篡改）", result={"tamper": "duplicate_name"})
    return hits[0]


# --------------------------------------------------------------------------- dataset

def _dataset_digest(records: list[dict]) -> str:
    return digest({"schema": "nf-view-dataset/1",
                   "items": [{"id": r["id"], "path": r["path"], "digest": r["digest"]} for r in records]})


def _load_dataset(root: Path, *, allow_missing: bool = False) -> tuple[list[dict], str, dict[str, dict]]:
    d = root / ITEMS_DIR
    if not d.is_dir():
        if allow_missing:
            return [], _dataset_digest([]), {}
        _err("NF-SV-002", f"数据集目录不存在: {d}（需要 view-items/*.json）", result={"missing": "dataset"})
    files = sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json")
    if len(files) > MAX_ITEMS:
        _err("NF-SV-005", f"view-items 数据集超过上限 {MAX_ITEMS} 个文件")
    records: list[dict] = []
    by_id: dict[str, dict] = {}
    for p in files:
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-SV-005", f"item 文件 {p.name} 读取失败: {exc}")
        obj = _stored_parse(raw, what=f"item {p.name}")
        _validate_item(obj, "$")
        if p.name != obj["id"] + ".json":
            _item_bad(f"文件名 {p.name} 与 id {obj['id']} 不一致", "$.id")
        try:
            canon = canonical_bytes(obj)
        except Exception as exc:  # noqa: BLE001
            _item_bad(f"无法 canonical 化: {exc}", "$")
        if canon != raw:
            _err("NF-SV-005", f"item 文件 {p.name} 不是 canonical 字节（被改/空白重写）", path="$")
        if obj["id"] in by_id:
            _item_bad(f"重复 item id {obj['id']}", "$.id")
        rec = {"id": obj["id"], "path": f"{ITEMS_DIR}/{p.name}", "digest": sha256_hex(raw), "item": obj}
        records.append(rec)
        by_id[obj["id"]] = rec
    records.sort(key=lambda r: r["id"])
    return records, _dataset_digest(records), by_id


# --------------------------------------------------------------------------- create / list / show

def create(root: Path | str, name: Any, query: Any, *, description: Any = None, confirm: bool = False,
           by: Any = None, at: Any = None) -> dict:
    root = Path(root)
    name_v = _check_name(name)
    query_v = normalize_query(query)
    desc_v = _check_desc(description)
    at_v = _at_arg(at)
    if not confirm:
        _err("NF-SV-004", "create 是写操作：必须显式 --confirm", result={"gate": "confirm"})
    by_v = _by_arg(by)
    views = _all_views(root)
    for v in views.values():
        if v["name"] != name_v:
            continue
        if v["query"] == query_v and v.get("description") == desc_v:
            return {"schema": CREATE_SCHEMA, "already": True, "written": False, "view_id": v["id"],
                    "view_digest": v["view_digest"], "view_path": f"{VIEWS_DIR}/{v['id']}.json", "view": v}
        _err("NF-SV-004", f"重名冲突：已存在视图 {name_v!r}（{v['id']}）但 query/description 不同",
             result={"conflict": "name", "existing_id": v["id"]})
    vid = view_id_for(name_v, query_v, desc_v)
    view: dict[str, Any] = {"schema": VIEW_SCHEMA, "id": vid, "name": name_v, "query": query_v,
                            "created": at_v, "by": by_v, "updated": at_v}
    if desc_v is not None:
        view["description"] = desc_v
    view["view_digest"] = view_digest_of(view)
    _validate_view_shape(view)
    path = root / VIEWS_DIR / (vid + ".json")
    if path.exists():
        _err("NF-SV-005", f"视图文件 {vid}.json 已存在但未被识别为同名视图（存储被篡改）", result={"tamper": "view_exists"})
    _write_file_atomic(path, canonical_bytes(view))
    return {"schema": CREATE_SCHEMA, "already": False, "written": True, "view_id": vid,
            "view_digest": view["view_digest"], "view_path": f"{VIEWS_DIR}/{vid}.json", "view": view}


def list_views(root: Path | str) -> dict:
    root = Path(root)
    views: list[dict] = []
    invalid: list[dict] = []
    d = root / VIEWS_DIR
    if d.is_dir():
        for p in sorted(x for x in d.iterdir() if x.is_file() and x.suffix == ".json"):
            try:
                view = _load_stored_view(p)
            except AppError as exc:
                invalid.append({"file": f"{VIEWS_DIR}/{p.name}", "code": exc.code, "message": exc.message})
                continue
            summary: dict[str, Any] = {"id": view["id"], "name": view["name"], "view_digest": view["view_digest"],
                                       "created": view["created"], "updated": view["updated"], "by": view["by"]}
            if "description" in view:
                summary["description"] = view["description"]
            views.append(summary)
    views.sort(key=lambda v: (v["created"], v["id"]))
    invalid.sort(key=lambda x: x["file"])
    out: dict[str, Any] = {"schema": LIST_SCHEMA, "views": views, "total": len(views), "invalid": invalid}
    out["list_digest"] = digest(out)
    return out


def show(root: Path | str, target: Any) -> dict:
    root = Path(root)
    views = _all_views(root)
    view = _resolve_view(root, target, views)
    sidebar, _exists = _read_sidebar(root, views=None)
    pinned_ids = sidebar["pinned"]
    pinned = view["id"] in pinned_ids
    out: dict[str, Any] = {"schema": SHOW_SCHEMA, "view": view, "pinned": pinned,
                           "pinned_index": pinned_ids.index(view["id"]) if pinned else None,
                           "sidebar_digest": sidebar["sidebar_digest"]}
    out["show_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- run

def _evaluate_view(view: dict, records: list[dict], dataset_digest: str) -> dict:
    items: list[dict] = []
    for rec in records:
        explain = evaluate(view["query"], rec["item"])
        if not explain["matched"]:
            continue
        iid = rec["id"]
        items.append({"id": iid, "kind": rec["item"]["kind"], "object_ref": f"nf://view-item/{iid}",
                      "path": rec["path"], "pointer": "$", "digest": rec["digest"], "matched": True,
                      "explain": explain})
    out: dict[str, Any] = {"schema": RESULT_SCHEMA, "view_id": view["id"], "view_name": view["name"],
                           "view_digest": view["view_digest"], "dataset_digest": dataset_digest,
                           "dataset_count": len(records), "items": items, "total": len(items)}
    out["result_digest"] = result_digest_of(out)
    return out


def _hex_expect(v: Any, flag: str) -> str | None:
    if v is None:
        return None
    if not _hex64(v):
        _err("NF-SV-001", f"{flag} 必须是 64 位小写十六进制摘要: {v!r}")
    return v


def run(root: Path | str, target: Any, *, expect_view_digest: Any = None, expect_dataset_digest: Any = None) -> dict:
    root = Path(root)
    ev = _hex_expect(expect_view_digest, "--expect-view-digest")
    ed = _hex_expect(expect_dataset_digest, "--expect-dataset-digest")
    views = _all_views(root)
    view = _resolve_view(root, target, views)
    if ev is not None and ev != view["view_digest"]:
        _err("NF-SV-003", f"stale：视图 {view['id']} 的当前 view_digest={view['view_digest']} 与 --expect-view-digest={ev} 不符（视图已变）",
             result={"stale": "view_digest", "view_id": view["id"], "current": view["view_digest"]})
    records, ds_digest, _by_id = _load_dataset(root)
    if ed is not None and ed != ds_digest:
        _err("NF-SV-003", f"stale：当前 dataset_digest={ds_digest} 与 --expect-dataset-digest={ed} 不符（数据集已变）",
             result={"stale": "dataset_digest", "current": ds_digest})
    return _evaluate_view(view, records, ds_digest)


# --------------------------------------------------------------------------- pin / unpin / sidebar

def _set_pin(root: Path | str, target: Any, action: str, *, confirm: bool = False,
             expect_sidebar_digest: Any = None) -> dict:
    root = Path(root)
    expect = _hex_expect(expect_sidebar_digest, "--expect-sidebar-digest")
    if not confirm:
        _err("NF-SV-004", f"{action} 是写操作：必须显式 --confirm", result={"gate": "confirm"})
    views = _all_views(root)
    view = _resolve_view(root, target, views)
    sidebar, _exists = _read_sidebar(root, views=views)
    if expect is not None and expect != sidebar["sidebar_digest"]:
        _err("NF-SV-003", f"stale：侧栏当前 sidebar_digest={sidebar['sidebar_digest']} 与 --expect-sidebar-digest={expect} 不符",
             result={"stale": "sidebar_digest", "current": sidebar["sidebar_digest"]})
    pinned_now: list[str] = list(sidebar["pinned"])
    if action == "pin":
        if view["id"] in pinned_now:
            return {"schema": PIN_SCHEMA, "action": "pin", "view_id": view["id"], "view_name": view["name"],
                    "already": True, "changed": False, "pinned": pinned_now,
                    "sidebar_digest": sidebar["sidebar_digest"], "sidebar_path": SIDEBAR_FILE}
        pinned_new = pinned_now + [view["id"]]
    else:
        if view["id"] not in pinned_now:
            return {"schema": PIN_SCHEMA, "action": "unpin", "view_id": view["id"], "view_name": view["name"],
                    "already": True, "changed": False, "pinned": pinned_now,
                    "sidebar_digest": sidebar["sidebar_digest"], "sidebar_path": SIDEBAR_FILE}
        pinned_new = [x for x in pinned_now if x != view["id"]]
    new_sb: dict[str, Any] = {"schema": SIDEBAR_SCHEMA, "pinned": pinned_new}
    new_sb["sidebar_digest"] = sidebar_digest_of(new_sb)
    _write_file_atomic(root / SIDEBAR_FILE, canonical_bytes(new_sb))
    return {"schema": PIN_SCHEMA, "action": action, "view_id": view["id"], "view_name": view["name"],
            "already": False, "changed": True, "pinned": pinned_new,
            "sidebar_digest": new_sb["sidebar_digest"], "sidebar_path": SIDEBAR_FILE}


def pin(root: Path | str, target: Any, *, confirm: bool = False, expect_sidebar_digest: Any = None) -> dict:
    return _set_pin(root, target, "pin", confirm=confirm, expect_sidebar_digest=expect_sidebar_digest)


def unpin(root: Path | str, target: Any, *, confirm: bool = False, expect_sidebar_digest: Any = None) -> dict:
    return _set_pin(root, target, "unpin", confirm=confirm, expect_sidebar_digest=expect_sidebar_digest)


def sidebar_view(root: Path | str) -> dict:
    root = Path(root)
    views = _all_views(root)
    sidebar, _exists = _read_sidebar(root, views=views)
    entries: list[dict] = []
    for i, pid in enumerate(sidebar["pinned"]):
        v = views[pid]
        entry: dict[str, Any] = {"index": i, "id": v["id"], "name": v["name"], "view_digest": v["view_digest"]}
        if "description" in v:
            entry["description"] = v["description"]
        entries.append(entry)
    out: dict[str, Any] = {"schema": SIDEBAR_SHOW_SCHEMA, "pinned": list(sidebar["pinned"]), "count": len(entries),
                           "entries": entries, "sidebar_digest": sidebar["sidebar_digest"]}
    out["show_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- resolve / verify

def _parse_object_ref(target: Any) -> str:
    if not isinstance(target, str) or not target.strip():
        _err("NF-SV-001", f"object_ref 必须是 nf://view-item/<id>、view-items/<id>.json 或 <id>: {target!r}")
    tid = target
    if tid.startswith("nf://view-item/"):
        tid = tid[len("nf://view-item/"):]
    elif tid.startswith(ITEMS_DIR + "/") and tid.endswith(".json"):
        tid = tid[len(ITEMS_DIR) + 1:-len(".json")]
    if not ITEM_ID_RE.fullmatch(tid):
        _err("NF-SV-001", f"object_ref 非法: {target!r}（应为 nf://view-item/<id> / view-items/<id>.json / <id>）")
    return tid


def resolve(root: Path | str, target: Any, pointer: Any = "$") -> dict:
    root = Path(root)
    if pointer != "$":
        _err("NF-SV-001", f"pointer 只支持 $（整个 item 文档根），实际 {pointer!r}（path 为 view-items/<id>.json，pointer=$）")
    iid = _parse_object_ref(target)
    records, ds_digest, by_id = _load_dataset(root)
    rec = by_id.get(iid)
    if rec is None:
        _err("NF-SV-002", f"object_ref 指向的 item {iid} 不存在于 view-items/", result={"missing": "item", "id": iid})
    return {"schema": RESOLVE_SCHEMA, "resolved": True, "object_ref": f"nf://view-item/{iid}", "path": rec["path"],
            "pointer": "$", "digest": rec["digest"], "item": rec["item"], "dataset_digest": ds_digest}


def _run_summary(result: dict) -> dict:
    return {"view_id": result["view_id"], "view_name": result["view_name"], "view_digest": result["view_digest"],
            "total": result["total"], "result_digest": result["result_digest"]}


def _result_summary(result: dict) -> dict:
    return {"view_id": result["view_id"], "view_digest": result["view_digest"],
            "dataset_digest": result["dataset_digest"], "result_digest": result["result_digest"],
            "total": result["total"]}


def _result_bad(msg: str, path: str = "$"):
    _err("NF-SV-005", f"传入的视图结果对象结构非法（被篡改/非 nf-view-result/1）: {msg}", path=path)


def _validate_result_shape(obj: Any) -> None:
    if not isinstance(obj, dict):
        _result_bad("顶层必须是对象")
    extra = set(obj) - RESULT_KEYS
    if extra:
        _result_bad(f"含未知字段 {sorted(extra)}（closed）")
    missing = RESULT_KEYS - set(obj)
    if missing:
        _result_bad(f"缺字段 {sorted(missing)}")
    if obj["schema"] != RESULT_SCHEMA:
        _result_bad(f"schema 必须为 {RESULT_SCHEMA}")
    if not isinstance(obj["view_id"], str) or not VIEW_ID_RE.fullmatch(obj["view_id"]):
        _result_bad("view_id 非法")
    if not isinstance(obj["view_name"], str) or not obj["view_name"]:
        _result_bad("view_name 非法")
    for k in ("view_digest", "dataset_digest", "result_digest"):
        if not _hex64(obj[k]):
            _result_bad(f"{k} 必须是 64 位十六进制")
    for k in ("dataset_count", "total"):
        if not _is_int(obj[k]) or obj[k] < 0:
            _result_bad(f"{k} 必须是非负整数")
    items = obj["items"]
    if not isinstance(items, list):
        _result_bad("items 必须是数组")
    if obj["total"] != len(items):
        _result_bad("total != len(items)")
    seen: set[str] = set()
    for i, it in enumerate(items):
        p = f"$.items[{i}]"
        if not isinstance(it, dict):
            _result_bad(f"{p} 必须是对象", p)
        extra_i = set(it) - RESULT_ITEM_KEYS
        if extra_i:
            _result_bad(f"{p} 含未知字段 {sorted(extra_i)}", p)
        missing_i = RESULT_ITEM_KEYS - set(it)
        if missing_i:
            _result_bad(f"{p} 缺字段 {sorted(missing_i)}", p)
        iid = it["id"]
        if not isinstance(iid, str) or not ITEM_ID_RE.fullmatch(iid):
            _result_bad(f"{p}.id 非法", p + ".id")
        if iid in seen:
            _result_bad(f"{p}.id 重复 {iid}", p + ".id")
        seen.add(iid)
        if it["kind"] not in KINDS:
            _result_bad(f"{p}.kind 非法", p + ".kind")
        if it["object_ref"] != f"nf://view-item/{iid}":
            _result_bad(f"{p}.object_ref 与 id 不一致", p + ".object_ref")
        if it["path"] != f"{ITEMS_DIR}/{iid}.json":
            _result_bad(f"{p}.path 与 id 不一致", p + ".path")
        if it["pointer"] != "$":
            _result_bad(f"{p}.pointer 必须是 $", p + ".pointer")
        if not _hex64(it["digest"]):
            _result_bad(f"{p}.digest 必须是 64 位十六进制", p + ".digest")
        if it["matched"] is not True:
            _result_bad(f"{p}.matched 必须为 true（结果只含匹配项）", p + ".matched")
        ex = it["explain"]
        if not isinstance(ex, dict) or ex.get("node") not in ("compare", "all", "any", "not") or ex.get("matched") is not True:
            _result_bad(f"{p}.explain 必须是 matched=true 的 explain 树", p + ".explain")
    if result_digest_of(obj) != obj["result_digest"]:
        _result_bad("result_digest 与结果内容不一致（被改）", "$.result_digest")


def verify(root: Path | str, target: Any = None, result: Any = None) -> dict:
    root = Path(root)
    if target is not None and (not isinstance(target, str) or not target.strip()):
        _err("NF-SV-001", f"verify 目标必须是视图 id 或名称: {target!r}")
    views = _all_views(root)
    sidebar, sidebar_exists = _read_sidebar(root, views=views)
    selected = _resolve_view(root, target, views) if target is not None else None

    if result is not None:
        _validate_result_shape(result)
        view = views.get(result["view_id"])
        if view is None:
            _err("NF-SV-003", f"stale：结果引用的视图 {result['view_id']} 已不存在", result={"stale": "view_missing"})
        if selected is not None and selected["id"] != view["id"]:
            _err("NF-SV-004", f"--result 属于视图 {view['id']}，与指定目标 {selected['id']} 不一致",
                 result={"conflict": "target_result"})
        if view["view_digest"] != result["view_digest"]:
            _err("NF-SV-003", f"stale：视图 {view['id']} 当前 view_digest={view['view_digest']} 与结果中的 {result['view_digest']} 不符",
                 result={"stale": "view_digest"})
        records, ds_digest, by_id = _load_dataset(root)
        if ds_digest != result["dataset_digest"]:
            _err("NF-SV-003", f"stale：当前 dataset_digest={ds_digest} 与结果中的 {result['dataset_digest']} 不符（数据集已变）",
                 result={"stale": "dataset_digest", "current": ds_digest})
        for i, it in enumerate(result["items"]):
            rec = by_id.get(it["id"])
            if rec is None:
                _err("NF-SV-003", f"stale：结果第 {i} 项 {it['id']} 已不在 view-items/",
                     result={"stale": "item_missing", "item": it["id"]})
            if rec["digest"] != it["digest"]:
                _err("NF-SV-003", f"stale：结果第 {i} 项 {it['id']} 的 digest 与当前 item 文件字节不符",
                     result={"stale": "item_digest", "item": it["id"]})
        fresh = _evaluate_view(view, records, ds_digest)
        if fresh["result_digest"] != result["result_digest"]:
            _err("NF-SV-003", "stale：按当前视图与数据集重算的 result_digest 与传入结果不符（结果已过期）",
                 result={"stale": "result_digest", "current": fresh["result_digest"]})
        resolved = [{"object_ref": it["object_ref"], "path": it["path"], "pointer": it["pointer"],
                     "digest": it["digest"], "resolved": True} for it in result["items"]]
        checks = ["views:valid", f"views:count={len(views)}", "sidebar:valid" if sidebar_exists else "sidebar:default",
                  f"sidebar:pinned={len(sidebar['pinned'])}", "query:valid", f"view:{view['id']}:view_digest={view['view_digest']}",
                  "dataset:valid", f"dataset:items={len(records)}", f"dataset:digest={ds_digest}",
                  f"result:digest={result['result_digest']}", f"result:items={len(result['items'])}",
                  f"refs:resolved={len(resolved)}"]
        out: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": True,
                               "scope": {"kind": "result", "id": view["id"]},
                               "counts": {"views": len(views), "items": len(records), "pinned": len(sidebar["pinned"]),
                                          "result_items": len(result["items"])},
                               "checks": checks, "dataset_digest": ds_digest, "runs": [_run_summary(fresh)],
                               "resolved": resolved, "result": _result_summary(result)}
        out["verify_digest"] = digest(out)
        return out

    records, ds_digest, _by_id = _load_dataset(root, allow_missing=(not views and not sidebar["pinned"]))
    runs: list[dict] = []
    resolved: list[dict] = []
    checks: list[str] = ["views:valid", f"views:count={len(views)}",
                         "sidebar:valid" if sidebar_exists else "sidebar:default",
                         f"sidebar:pinned={len(sidebar['pinned'])}", "dataset:valid",
                         f"dataset:items={len(records)}", f"dataset:digest={ds_digest}"]
    if selected is not None:
        scope = {"kind": "view", "id": selected["id"]}
        run = _evaluate_view(selected, records, ds_digest)
        runs.append(_run_summary(run))
        resolved = [{"object_ref": it["object_ref"], "path": it["path"], "pointer": it["pointer"],
                     "digest": it["digest"], "resolved": True} for it in run["items"]]
        checks.append(f"view:{selected['id']}:valid")
        checks.append(f"view:{selected['id']}:total={run['total']}")
        checks.append(f"view:{selected['id']}:result_digest={run['result_digest']}")
        checks.append(f"refs:resolved={len(resolved)}")
    else:
        scope = {"kind": "all", "id": None}
        for vid in sorted(views, key=lambda x: (views[x]["created"], x)):
            run = _evaluate_view(views[vid], records, ds_digest)
            runs.append(_run_summary(run))
            checks.append(f"view:{vid}:valid")
            checks.append(f"view:{vid}:total={run['total']}")
            checks.append(f"view:{vid}:result_digest={run['result_digest']}")
    out = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope,
           "counts": {"views": len(views), "items": len(records), "pinned": len(sidebar["pinned"]),
                      "result_items": 0},
           "checks": checks, "dataset_digest": ds_digest, "runs": runs, "resolved": resolved, "result": None}
    out["verify_digest"] = digest(out)
    return out
