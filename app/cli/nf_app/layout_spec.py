"""布局声明校验：schema + custom 页尺寸必须给宽高。"""

from __future__ import annotations

from typing import Any

from .errors import AppError
from .schemas import validate


def validate_layout(spec: dict[str, Any]) -> dict[str, Any]:
    issues = validate("nf-layout-spec", spec)
    if issues:
        raise AppError("NF-E-002", message=f"布局不满足 nf-layout-spec/1: {issues[0]['message']}", path=issues[0]["path"])
    if (spec.get("page") or {}).get("size") == "custom":
        page = spec["page"]
        if not page.get("width_mm") or not page.get("height_mm"):
            raise AppError("NF-E-002", message="custom 页面必须给 width_mm/height_mm", path="$.page")
    return {"schema": "nf-layout-spec-check/1", "ok": True}
