"""T-01: feature ledger schema/columns/evidence existence for all 82 pages."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21" / "WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json"


def test_feature_ledger_has_8_columns_and_82_page_rows() -> None:
    doc = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-windows-feature-ledger/1"
    assert doc["columns"] == ["id", "title", "requirement", "status", "owner", "evidence", "test", "notes"]
    entries = doc["entries"]
    assert len(entries) == 82 and len({e["id"] for e in entries}) == 82
    for e in entries:
        assert set(doc["columns"]) <= set(e)
        assert e["status"] in ("done", "partial", "not-started")
        assert (ROOT / e["evidence"]).is_file(), e["evidence"]
        assert (ROOT / e["test"]).is_file(), e["test"]
    assert sum(1 for e in entries if e["status"] == "done") == 0, "anchors are not full happy/error coverage yet"
