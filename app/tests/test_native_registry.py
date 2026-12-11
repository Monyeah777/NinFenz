from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/gen_native_registry.py"
MATRIX = ROOT / "fixtures/app/platforms.json"


def test_native_registry_is_current() -> None:
    result = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "ok: native registry" in result.stdout


def test_native_registry_covers_matrix() -> None:
    modules = json.loads(MATRIX.read_text(encoding="utf-8"))["modules"]
    assert len(modules) == 38
    # 生成器按 source 生成；这里只验证源模块数，生成一致性由 --check 负责。
    assert len({m["id"] for m in modules}) == 38
