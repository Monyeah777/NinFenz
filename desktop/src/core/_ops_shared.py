"""core.ops 私有叶子件：分级 / runbook / 演练词表与存在性判据。

门面 `core.ops` 与实现件 `core._ops_checks` 共用本件，从而不再互 import
（2026-12-14 拆掉 `_ops_checks ⇄ ops` 模块级环；对外面仍从 `core.ops` 取这些名字）。
"""
from __future__ import annotations

from pathlib import Path

SEVERITIES = ("S0", "S1", "S2", "S3")
DR_KINDS = ("tabletop", "recovery", "disclosure", "vendor-exit")
#: runbook 必备步骤（删任一步 = 流程缺口，判据必须红）
EXPECTED_RUNBOOK = ("IR-01", "IR-02", "IR-03", "IR-04", "IR-05", "IR-06", "IR-07")
GUIDE = "修复指引："


def exists(root: str, rel: str) -> bool:
    return (Path(root) / rel).exists()
