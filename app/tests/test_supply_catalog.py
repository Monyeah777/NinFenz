"""供给目录：许可未清必须阻断，不允许把原始大语料直接发布。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("supply_catalog", ROOT / "app/scripts/supply_catalog.py")
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MOD)

CATALOG = ROOT / "app/fixtures/supply/sources.json"


def _doc():
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def test_catalog_valid_and_all_licenses_pending():
    doc = _doc()
    assert MOD.validate(doc) == []
    statuses = {s["license_status"] for s in doc["sources"]}
    assert statuses <= {"cleared", "needs-review", "licensed-only", "prohibited"}
    assert "needs-review" in statuses or "licensed-only" in statuses


def test_published_requires_cleared_license():
    doc = _doc()
    doc["sources"][0]["nf_status"] = "published"
    errors = MOD.validate(doc)
    assert any("published" in e for e in errors)


def test_missing_license_is_rejected():
    doc = _doc()
    del doc["sources"][0]["license_status"]
    errors = MOD.validate(doc)
    assert any("license_status" in e for e in errors)


def test_plan_blocks_uncleared_source():
    proc = __import__("subprocess").run(
        [__import__("sys").executable, str(ROOT / "app/scripts/supply_catalog.py"), "plan", "cci-4.0"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["blocked"] is True
