"""Pro 自定义工具声明校验：schema + ops 必须已登记。"""

from __future__ import annotations

from typing import Any

from .agent_policy import all_ops
from .errors import AppError
from .schemas import validate


def validate_tool_spec(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-tool-spec", spec)
    if issues:
        raise AppError("NF-E-002", message=f"工具声明不满足 nf-tool-spec/1: {issues[0]['message']}", path=issues[0]["path"])
    known = set(all_ops())
    unknown = [op for op in spec.get("ops") or [] if op not in known]
    if unknown:
        raise AppError("NF-E-002", message=f"未知 op: {', '.join(unknown)}", path="$.ops", fix="只用 nf-tools.json 已登记的 op")
    return {"schema": "nf-tool-spec-check/1", "ok": True, "ops": list(spec.get("ops") or [])}
