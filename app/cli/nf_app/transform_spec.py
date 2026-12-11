"""Pro 变换声明校验：schema + 输出必须是 suggestion。"""

from __future__ import annotations

from typing import Any

from .errors import AppError
from .schemas import validate


def validate_transform(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-transform", spec)
    if issues:
        raise AppError("NF-E-002", message=f"变换声明不满足 nf-transform/1: {issues[0]['message']}", path=issues[0]["path"])
    if spec.get("output") != "suggestion":
        raise AppError("NF-E-002", message="变换只能输出 suggestion", path="$.output")
    return {"schema": "nf-transform-check/1", "ok": True, "kind": spec.get("kind")}
