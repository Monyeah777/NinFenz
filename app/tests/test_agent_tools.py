"""agent-tools.json 是生成物：与 agent_policy 一致，Daily 30。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "app" / "agent-tools.json"


def test_agent_tools_regenerable() -> None:
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "agent_tools.py"), "--check"],
                       cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    assert p.returncode == 0, p.stderr.decode("utf-8", errors="replace")


def test_daily_and_pro_counts() -> None:
    d = json.loads(OUT.read_text(encoding="utf-8"))
    assert d["schema"] == "nf-agent-tools/1"
    assert d["counts"]["daily"] == 30
    assert d["counts"]["pro"] >= 115
    assert any(t["name"] == "audit-append" for t in d["pro"])
    assert not any(t["name"] == "audit-append" for t in d["daily"])
