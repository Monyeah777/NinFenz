"""`nf diff`：结构化差异、兼容判定与契约演进时间线。"""
from __future__ import annotations

from core import contract_history


def run(args, root: str) -> int:
    """nf diff：结构化差异、兼容判定与契约演进时间线。"""
    from core import contract_history
    return contract_history.run(args, root)
