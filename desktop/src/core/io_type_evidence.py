"""Event-scoped I/O type evidence; historical concrete declarations remain reviewable."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

KINDS = ("string", "integer", "number", "boolean", "array", "object",
         "event", "state", "untyped")
EVENT_REGISTRY = "protocol/event_registry.json"


def registry_events(root: str = ".") -> dict[str, Any]:
    try:
        data = json.loads((Path(root) / EVENT_REGISTRY).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 无法读取证据时不推断新类型
        return {}
    events = data.get("events") if isinstance(data, dict) else None
    return events if isinstance(events, dict) else {}


def _fields(body: Any) -> dict[str, Any]:
    fields = body.get("fields") if isinstance(body, dict) else None
    return fields if isinstance(fields, dict) else {}


def _kind(spec: Any) -> str:
    kind = spec.get("type") if isinstance(spec, dict) else None
    return kind if kind in KINDS else "untyped"


def legacy_field_types(events: dict[str, Any]) -> dict[str, str]:
    """原首个合法同名字段口径，仅供已有声明兼容性复核。"""
    out: dict[str, str] = {}
    for body in events.values():
        for field, spec in _fields(body).items():
            kind = spec.get("type") if isinstance(spec, dict) else None
            if kind in KINDS:
                out.setdefault(field, kind)
    return out


def event_field_types(root: str = ".") -> dict[str, str]:
    """历史 API：返回旧的全局字段面，不作为新增类型的直接证据。"""
    return legacy_field_types(registry_events(root))


def published_kind(field: str, published: list[str], events: dict[str, Any]) -> str:
    """仅自身发布事件中同名字段的全体已知声明一致，才能收窄。"""
    if not isinstance(published, list) or any(
            not isinstance(event, str) or not isinstance(events.get(event), dict)
            for event in published):
        return "untyped"
    kinds = {_kind(fields[field]) for event in published
             if field in (fields := _fields(events[event]))}
    return next(iter(kinds)) if len(kinds) == 1 else "untyped"


def output_evidence(mc: dict[str, Any], previous: dict | None,
                    events: dict[str, Any], legacy: dict[str, str]) -> dict[str, str]:
    """只新增直接有证的类型；旧有合法全局推导结果不自动降级。"""
    publish = (mc.get("events") or {}).get("publish") or []
    old = (previous or {}).get("outputs") or {}
    out = {}
    for field in map(str, mc.get("outputs") or []):
        kind = published_kind(field, publish, events)
        if kind == "untyped" and old.get(field) == legacy.get(field):
            kind = legacy.get(field, "untyped")
        out[field] = kind
    return out
