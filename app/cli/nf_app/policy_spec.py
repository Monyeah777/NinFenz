"""Pro 策略声明校验：schema + 同 subject/name 不重复。"""

from __future__ import annotations

from typing import Any

from .errors import AppError
from .schemas import validate


def validate_policy(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-policy", spec)
    if issues:
        raise AppError("NF-E-002", message=f"策略不满足 nf-policy/1: {issues[0]['message']}", path=issues[0]["path"])
    seen: set[tuple[str, str]] = set()
    for i, rule in enumerate(spec.get("rules") or []):
        key = (str(rule.get("subject")), str(rule.get("name")))
        if key in seen:
            raise AppError("NF-E-002", message=f"重复规则: {key[0]}/{key[1]}", path=f"$.rules[{i}]")
        seen.add(key)
    return {"schema": "nf-policy-check/1", "ok": True, "rules": len(seen)}
