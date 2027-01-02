#!/usr/bin/env python3
"""独立依赖供应链复扫器契约：脚本可导入、报告/triage 结构完备且不隐瞒 OPEN/UNKNOWN。

为什么：W0 独立复扫的输入 hash、工具/DB 时间、UNKNOWN 必须可核；新脚本也需可执行面入口
（test_script_orphans 的孤儿棘轮）。本件只做结构与在场判定，不联网、不复算 OSV。
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import supply_chain_scan as scs  # noqa: E402

REPORT = ROOT / "results" / "security" / "supply-chain-scan.json"
TRIAGE = ROOT / "results" / "security" / "supply-chain-triage.json"


class SupplyChainScanContractTest(unittest.TestCase):
    def test_script_surface(self):
        self.assertEqual("nf-supply-chain-scan/1", scs.SCHEMA)
        self.assertTrue(callable(scs.scan))
        self.assertTrue(callable(scs.main))
        self.assertTrue(scs.OSV_BATCH.startswith("https://"))

    def test_committed_report_is_structured(self):
        doc = json.loads(REPORT.read_text(encoding="utf-8"))
        self.assertEqual(scs.SCHEMA, doc["schema"])
        self.assertTrue(doc["generated_at"].endswith("Z"))
        self.assertTrue(doc["osv_queried_at"].endswith("Z"))
        inputs = doc["inputs"]
        self.assertGreater(len(inputs), 10)
        for row in inputs:
            self.assertTrue(row["ecosystem"] and row["path"])
            self.assertEqual(64, len(row["sha256"]))
        eco = doc["ecosystems"]
        for key in ("Python", "Rust", ".NET", "NPM", "Android", "Swift", "CI"):
            self.assertIn(key, eco)
        self.assertEqual([], eco["CI"]["unpinned"])
        for key in ("known_vulnerabilities", "informational_advisories", "unknown_or_blocked"):
            self.assertIn(key, doc["summary"])
        self.assertEqual(len(doc["findings"]), doc["summary"]["known_vulnerabilities"])
        self.assertEqual(len(doc["unknown"]), doc["summary"]["unknown_or_blocked"])
        self.assertEqual(len(doc["informational"]), doc["summary"]["informational_advisories"])

    def test_triage_does_not_hide_open_items(self):
        tri = json.loads(TRIAGE.read_text(encoding="utf-8"))
        self.assertEqual("nf-supply-chain-triage/1", tri["schema"])
        for key in ("fixed", "informational", "open_exceptions", "unknown"):
            self.assertIsInstance(tri[key], list)
        self.assertTrue(tri["fixed"])
        if tri["open_exceptions"]:
            self.assertTrue(
                any(x.get("approval") == "pending-author" for x in tri["open_exceptions"])
            )


if __name__ == "__main__":
    unittest.main()
