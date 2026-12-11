"""评估集校验：schema + task id 唯一 + metrics 非空。"""

from __future__ import annotations

from typing import Any

from .errors import AppError
from .schemas import validate


def validate_eval(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-eval", spec)
    if issues:
        raise AppError("NF-E-002", message=f"评估集不满足 nf-eval/1: {issues[0]['message']}", path=issues[0]["path"])
    ids = [t.get("id") for t in spec.get("tasks") or []]
    if len(ids) != len(set(ids)):
        raise AppError("NF-E-002", message="task id 重复", path="$.tasks")
    if len(set(spec.get("metrics") or [])) != len(spec.get("metrics") or []):
        raise AppError("NF-E-002", message="metrics 重复", path="$.metrics")
    return {"schema": "nf-eval-check/1", "ok": True, "tasks": len(ids)}
