"""APP_FEATURES.md 必须由 features.json 生成，防手改漂移。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "app/docs/APP_FEATURES.md"


def test_doc_is_generated_from_registry() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/app_features_doc.py"), "--check"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = DOC.read_text(encoding="utf-8")
    assert "NF App 功能全表" in text
    modules = json.loads((ROOT / "app/fixtures/app/features.json").read_text(encoding="utf-8"))["modules"]
    for module in modules:
        assert f"| {module['id']} {module['name']} |" in text, module["id"]
