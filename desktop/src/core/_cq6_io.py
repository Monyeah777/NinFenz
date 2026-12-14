"""cq6_scorecard 私有叶子件：评分面的 JSON / 文本读取兜底。

评分器读证据件时「缺件 = 按缺失计分」，不能因单件不可读中断整张评分卡；
故这里保持静默回退语义（{} / ""），由各维 scorer 自己在 gaps 里如实记账。
门面 `core.cq6_scorecard` 与实现件 `core._cq6_dims` 共用本件，
从而不再互 import（2026-12-14 拆掉 `_cq6_dims ⇄ cq6_scorecard` 模块级环）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


def read_json(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 缺件/坏件按缺失处理，由各维 scorer 在 gaps 里如实记账
        return {}
    return doc if isinstance(doc, dict) else {}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""
