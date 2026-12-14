#!/usr/bin/env python3
"""LAYERS 的「声明但不扫描」面：结构化元数据必须可核验，防口头声明。"""
import fnmatch
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DeclaredNotScannedTest(unittest.TestCase):
    def setUp(self):
        doc = json.loads((ROOT / "protocol" / "LAYERS.json").read_text(encoding="utf-8"))
        self.engine = next(t for t in doc["tiers"] if t.get("id") == "engine")
        self.source = self.engine["source"]

    def test_entries_are_structured_and_present(self):
        rows = self.source.get("declared_not_scanned") or []
        self.assertGreaterEqual(len(rows), 6, rows)
        for row in rows:
            with self.subTest(path=row.get("path")):
                self.assertTrue(row.get("path"))
                self.assertTrue(row.get("reason"))
                self.assertTrue(row.get("evidence"))
                self.assertTrue((ROOT / row["path"]).is_dir(), row["path"])

    def test_declared_paths_stay_out_of_scanned_globs(self):
        globs = self.source.get("globs") or []
        for row in self.source.get("declared_not_scanned") or []:
            rel = row["path"].replace("\\", "/")
            for g in globs:
                self.assertFalse(fnmatch.fnmatch(rel, g),
                                 f"{rel} 不应被扫描 glob {g} 命中")


if __name__ == "__main__":
    unittest.main()
