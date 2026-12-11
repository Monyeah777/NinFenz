"""v5 元能力探针与验收守门：探针全过 + 60 格矩阵无 todo/问题。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "scripts"))

from v5_probes import PROBES  # noqa: E402


@pytest.mark.parametrize("name", sorted(PROBES))
def test_probe(name: str) -> None:
    detail = PROBES[name]()
    assert isinstance(detail, dict)


def test_v5_acceptance_has_no_todo_or_problems() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/v5_acceptance.py")],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "todo=0" in proc.stdout
    assert "problems=0" in proc.stdout
    assert "failed_probes=0" in proc.stdout
