#!/usr/bin/env python3
"""MME 公开契约（nf-mme-contract/1）判据：形状可复核 + 诚实边界 + 缺口带 owner/next。"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import mme_contract as mc  # noqa: E402


class MmeContractTest(unittest.TestCase):
    def setUp(self):
        self.doc = mc.load(str(ROOT))

    def test_repo_contract_is_valid(self):
        self.assertEqual([], mc.check(str(ROOT)))
        rep = mc.build_report(str(ROOT))
        self.assertTrue(rep["ok"])
        self.assertEqual("local-prototype", rep["status"])
        self.assertGreater(rep["gaps"], 0)

    def test_position_and_status_honest(self):
        self.assertEqual("CCOS", self.doc["position"]["belongs_to"])
        self.assertEqual("cognition", self.doc["position"]["layer"])
        self.assertIn(self.doc["status"], mc.STATUSES)
        self.assertFalse(self.doc["source"]["tracked"],
                         "原型仍在本地档案，不得写成已入公开仓")

    def test_readonly_bridge_flags(self):
        bridge = next(i for i in self.doc["interfaces"] if i["id"] == "mme-plan")
        self.assertTrue(bridge["readonly"])
        self.assertFalse(bridge["executes"])
        self.assertFalse(bridge["writes_episode"])
        self.assertEqual("mme-request/1", bridge["schema_in"])
        self.assertEqual("mme-plan/1", bridge["schema_out"])

    def test_mutations_are_rejected(self):
        bad = copy.deepcopy(self.doc)
        bad["status"] = "done"
        self.assertTrue(any("status" in i for i in mc.validate(bad, str(ROOT))))
        bad = copy.deepcopy(self.doc)
        bad["position"]["belongs_to"] = "standalone"
        self.assertTrue(any("belongs_to" in i for i in mc.validate(bad, str(ROOT))))
        bad = copy.deepcopy(self.doc)
        bad["gaps"][0]["owner"] = ""
        self.assertTrue(any("owner" in i for i in mc.validate(bad, str(ROOT))))
        bad = copy.deepcopy(self.doc)
        bridge = next(i for i in bad["interfaces"] if i["id"] == "mme-plan")
        bridge["executes"] = True
        self.assertTrue(any("executes" in i for i in mc.validate(bad, str(ROOT))))
        bad = copy.deepcopy(self.doc)
        del bad["gaps"]
        self.assertTrue(mc.validate(bad, str(ROOT)))

    def test_public_doc_exists(self):
        self.assertTrue((ROOT / mc.DOC_REL).is_file())


if __name__ == "__main__":
    unittest.main()
