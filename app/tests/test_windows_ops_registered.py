"""Windows 原生面调用的 core op 必须在 `app/nf-tools.json` 登记。

为什么：Windows 不在 `app/scripts/app_ops.py` 的扫描面（那份清单只覆盖 Android/Desktop/CLI），
而 `nf-tools.json` 又被 `include_str!` 进 core 作为 `graph/2` 的 op 白名单。Windows 调了未登记
的 op（或别名）会出现「代码有、计划不可用」。本测试把「C# 调用 == 登记表」钉成判据。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WINDOWS_SRC = ROOT / "app" / "windows" / "src"
TOOLS = ROOT / "app" / "nf-tools.json"

CALL = re.compile(r'\bCall\(\s*"([a-z][a-z0-9-]*)"')


def _calls() -> set[str]:
    found: set[str] = set()
    for path in sorted(WINDOWS_SRC.rglob("*.cs")):
        posix = path.as_posix()
        if "/bin/" in posix or "/obj/" in posix:
            continue
        found.update(CALL.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return found


def test_windows_calls_are_registered() -> None:
    calls = _calls()
    assert len(calls) >= 50, f"扫描面异常：只找到 {len(calls)} 个 op 调用"
    registered = {o["name"] for o in json.loads(TOOLS.read_text(encoding="utf-8"))["ops"]}
    unknown = sorted(calls - registered)
    assert not unknown, f"Windows 调用了未登记 op: {unknown}（先改 scripts/nf_tools.py 再 --write）"
