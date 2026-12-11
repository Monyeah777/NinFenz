from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "fixtures/app/platforms.json"
SCHEMA = ROOT / "schema/nf-app-platforms.schema.json"
SCRIPT = ROOT / "scripts/app_platforms.py"


def test_matrix_is_current() -> None:
    result = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "ok:" in result.stdout


def test_matrix_shape_and_status() -> None:
    doc = json.loads(MATRIX.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(doc)
    assert len(doc["modules"]) == 38
    ids = [m["id"] for m in doc["modules"]]
    assert len(ids) == len(set(ids))
    for module in doc["modules"]:
        for level in ("MVP", "V1", "V2"):
            row = module["levels"][level]
            for platform in ("android", "windows", "macos", "cli"):
                assert row[platform] in ("full", "partial", "none")
                if row[platform] == "full":
                    assert row["evidence"], f"{module['id']}/{level}/{platform} full 无 evidence"
        assert module["target"]["windows"] == "full"
        assert module["target"]["macos"] == "full"


def test_desktop_2x_rule_is_frozen_to_baseline() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    import app_platforms

    assert app_platforms.ANDROID_BASELINE == 133.0
    assert app_platforms.DESKTOP_REQUIRED == 266.0
    assert app_platforms.FULL_REQUIRED == 30
    assert app_platforms.SCORE_REQUIRED == 240.0


def test_matrix_has_no_unknown_status() -> None:
    doc = json.loads(MATRIX.read_text(encoding="utf-8"))
    for module in doc["modules"]:
        for level in ("MVP", "V1", "V2"):
            for platform in ("android", "windows", "macos", "cli"):
                assert module["levels"][level][platform] != "unknown"
