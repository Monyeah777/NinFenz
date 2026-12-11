"""离线 11 任务 E2E：只跑本地核心，不联网。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_offline_e2e_all_steps() -> None:
    p = subprocess.run(
        [sys.executable, str(ROOT / "app" / "scripts" / "offline_e2e.py")],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False,
    )
    assert p.returncode == 0, p.stderr.decode("utf-8", errors="replace")[-2000:]
    out = json.loads(p.stdout.decode("utf-8"))
    assert out["passed"] == out["total"] == 11
