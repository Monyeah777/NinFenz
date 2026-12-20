#!/usr/bin/env python
"""V6-65 能力索引自动生成器 CLI（stdlib）。

用法（仓库根）：
    python scripts/nf_capability_index.py --write      # 一键重生成 app/capability-index.json + llms.txt / AGENT_START 生成区
    python scripts/nf_capability_index.py --check      # 只读：过期/篡改校验，失败 exit 1
    python scripts/nf_capability_index.py --verify     # 只读：--check + 索引 JSON Schema 校验
    python scripts/nf_capability_index.py --show [--op <name>] [--domain <d>] [--json]
    python scripts/nf_capability_index.py --search <kw> [--json]
    python scripts/nf_capability_index.py --capture-examples  # 重新实跑捕获 verified-examples.json（抽样）
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app" / "cli") not in sys.path:
    sys.path.insert(0, str(ROOT / "app" / "cli"))

try:
    from nf_app.capability_index import main  # noqa: E402
except ImportError as exc:
    raise SystemExit("缺少 nf_app.capability_index（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc

if __name__ == "__main__":
    raise SystemExit(main())
