"""app/schema/*.schema.json 的加载与本地结构校验（jsonschema 2020-12）。

注意：本地 jsonschema 只做结构面 pre-flight；语义面（引用/拓扑/预算/规则）的
最终权威是 Rust 核心的 validate 类 op。
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from .paths import schema_dir


@lru_cache(maxsize=1)
def schema_names() -> tuple[str, ...]:
    return tuple(sorted(p.name[: -len(".schema.json")] for p in schema_dir().glob("*.schema.json")))


def _file_for(stem: str):
    if stem == "nf-asset-v2":
        return schema_dir() / "asset" / f"{stem}.schema.json"
    return schema_dir() / f"{stem}.schema.json"


@lru_cache(maxsize=128)
def load_schema(stem: str) -> dict:
    path = _file_for(stem)
    if not path.is_file():
        raise KeyError(f"没有这个 schema: {stem}（可用: {', '.join(schema_names())}）")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=128)
def validator(stem: str) -> Any:
    # 延迟导入：`nf cap show/list` 等不校验请求的命令不再为 CLI 启动付出
    # jsonschema/format 依赖（rfc3987-syntax 等）约 1s 的导入成本。
    from jsonschema import Draft202012Validator  # noqa: PLC0415

    return Draft202012Validator(load_schema(stem))


#: 双版本族：`<stem>/2` 走 `<stem>-v2` 文件（与核心 `schema::auto_name` 同一张映射表：
#: Rust 侧是手写关键字子集、Python 侧是真 jsonschema，版本选件必须由代码钉死，不能各写一套）。
V2_FAMILIES = frozenset({"nf-pipeline-graph", "nf-assembly-plan", "nf-agent-trace", "nf-asset"})


def resolve_stem(stem: str, doc: Any) -> str:
    """按文档自述的 schema 版本选真源；单版本族原样返回。"""
    kind = doc.get("schema") if isinstance(doc, dict) else None
    if isinstance(kind, str) and kind.endswith("/2") and stem in V2_FAMILIES:
        return stem + "-v2"
    return stem


def _pointer(parts: Any) -> str:
    out = ""
    for part in parts:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += "/" + str(part)
    return out or "$"


def validate(stem: str, doc: Any) -> list[dict]:
    """返回按 path 排序的结构错误列表 [{path,message}]；空列表 = 通过。"""
    errors = []
    for err in validator(resolve_stem(stem, doc)).iter_errors(doc):
        errors.append({"path": _pointer(list(err.absolute_path)), "message": err.message})
    errors.sort(key=lambda e: (e["path"], e["message"]))
    return errors


def first_error(stem: str, doc: Any) -> dict | None:
    errors = validate(stem, doc)
    return errors[0] if errors else None
