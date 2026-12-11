"""Pro 自定义块声明校验：schema + 不覆盖内置块。"""

from __future__ import annotations

from typing import Any

from .errors import AppError
from .schemas import validate

BUILTIN_TYPES = {"heading", "paragraph", "list", "quote", "code", "table", "image", "math", "diagram", "divider"}


def validate_block_spec(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-block-spec", spec)
    if issues:
        raise AppError("NF-E-002", message=f"块声明不满足 nf-block-spec/1: {issues[0]['message']}", path=issues[0]["path"])
    if spec.get("type") in BUILTIN_TYPES:
        raise AppError("NF-E-002", message=f"不能覆盖内置块类型: {spec.get('type')}", path="$.type", fix="用新的自定义 type")
    return {"schema": "nf-block-spec-check/1", "ok": True, "type": spec.get("type")}
