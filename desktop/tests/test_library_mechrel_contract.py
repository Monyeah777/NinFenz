#!/usr/bin/env python3
"""library/NF-MECHREL-Monyeah777-1 契约：机制条目必须「frontmatter 十字段合法 + 自包含 + 投影一致 + 回执新鲜 + 零题材语汇」。

为什么必须有：本条目是馆藏里的**机制口径样本**（不含任何域内容），它示范的是「口径怎么写才可复算」。
它的风险面与装配样本不同：内容必须自包含（读者拿走即用，不能只是索引），必须有可执行的不变量
与反例，且**不得混入任何题材语汇**（否则机制条目会退化成某域说明书）。

范围：只判本条与其投影/回执的自洽（不改正文语义）。同族判据：
test_library_index_contract.py（目录与须知）/ test_alias_contract.py（转译表）/
library.verify（图书馆门）/ check34（馆藏面）。
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "desktop" / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import library as lib  # noqa: E402

ENTRY = ROOT / "library" / "NF-MECHREL-Monyeah777-1.md"
ENTRY_ID = "NF-MECHREL-Monyeah777-1"
INDEX = ROOT / "library" / "INDEX.md"
RECEIPTS = ROOT / "library" / "RECEIPTS.json"
INTAKE = ROOT / "library" / "intake.json"

REQUIRED = ("id", "type", "title", "description", "author", "rating", "license",
            "generated", "verified", "status", "stale_after", "sources",
            "attestation", "attested_at")
FORBIDDEN = ("叙事", "情感", "恋爱", "情敌", "旧样本", "生存", "幽灵", "NPC",
             "叙事", "小说", "角色扮演", "剧情", "世界书")
SECTIONS = ("## 0. 适用面", "## 1. 口径", "## 2. 最小实现", "## 3. 不变量与反例", "## 4. 与仓库现有件的关系", "## 5. 自检清单")


def text() -> str:
    return ENTRY.read_text(encoding="utf-8")


def fm() -> dict:
    return lib.parse_frontmatter(text())[0]


class TestEntryContract(unittest.TestCase):
    def test_frontmatter_complete(self):
        data = fm()
        for key in REQUIRED:
            self.assertTrue(data.get(key), "frontmatter 缺字段：%s" % key)
        self.assertEqual(data["id"], ENTRY_ID)
        self.assertEqual(ENTRY.stem, ENTRY_ID, "id 必须与文件名同名")

    def test_rating_in_vocabulary(self):
        vocab = ((json.loads(INTAKE.read_text(encoding="utf-8")).get("rating") or {})
                 .get("vocabulary") or [])
        self.assertIn(fm()["rating"], vocab)

    def test_license_dual_source(self):
        self.assertEqual(fm()["license"], "MIT")
        row = [l for l in INDEX.read_text(encoding="utf-8").splitlines()
               if l.startswith("| %s |" % ENTRY_ID)]
        self.assertTrue(row, "INDEX 投影缺本条目行")
        self.assertIn("MIT", row[0])

    def test_attestation_matches_content(self):
        att = str(fm().get("attestation") or "")
        self.assertEqual(len(att), 64, "attestation 应为 64 位 hex")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", att))
        issues, _warns, _stats = lib.verify(str(ROOT))
        self.assertEqual([i for i in issues if ENTRY_ID in i], [])

    def test_receipt_fresh(self):
        doc = json.loads(RECEIPTS.read_text(encoding="utf-8"))
        rows = [e for e in doc.get("entries") or [] if e.get("id") == ENTRY_ID]
        self.assertEqual(len(rows), 1, "回执应恰有一条")
        self.assertEqual(rows[0]["digest"], fm()["attestation"],
                         "回执 digest 与 frontmatter attestation 不一致（需 nf library receipts --write）")

    def test_self_contained_sections(self):
        body = text()
        for sec in SECTIONS:
            self.assertIn(sec, body, "缺段落：%s" % sec)
        for marker in ("最小实现", "不变量", "反例"):
            self.assertIn(marker, body, "缺自包含要素：%s" % marker)
        self.assertNotIn("TODO", body)
        self.assertNotIn("待补", body)

    def test_no_domain_vocabulary(self):
        body = text()
        hits = [w for w in FORBIDDEN if w in body]
        self.assertEqual(hits, [], "机制条目混入题材语汇：%s" % hits)

    def test_projection_and_search(self):
        self.assertEqual(lib.check_projection(str(ROOT)), [])
        self.assertTrue(lib.search("衰减", str(ROOT), limit=1))


if __name__ == "__main__":
    unittest.main()
