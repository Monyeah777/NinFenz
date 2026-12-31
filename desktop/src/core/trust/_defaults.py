"""trust 子包的默认根：仓库根（按 ``__file__`` 解析，与进程 cwd 无关）。

历史：默认值曾是 ``root='.'``，端到端测试只在「从仓库根跑」时通过；CI 分片器的
cwd 是 ``desktop/``，于是 protocol/trust/*.schema.json 全部解析不到。
与 core 其它模块（`Path(__file__).resolve().parents[3]`）同一口径。
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ROOT = str(REPO_ROOT)
