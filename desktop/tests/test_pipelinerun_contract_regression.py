"""Regression cases for GraphSpec identity, layer admission and dependency order."""
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from core import pipelinerun as pr

ROOT = str(Path(__file__).resolve().parents[2])
P82 = "community/长文本与小说创作域包/pipelines/P82_长文本与小说创作装配流管线.md"
M01, M02 = "长文本与小说创作:M01", "长文本与小说创作:M02"


class TestPipelineContractRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = pr._module_files(ROOT)

    def graph(self, overrides=None, **kw):
        kw.setdefault("index", self.index)
        return pr.graph(P82, ROOT, overrides=overrides, **kw)

    @staticmethod
    def members(g, layer):
        return [m["id"] for s in g["steps"] if s["layer"] == layer for m in s["modules"]]

    def test_baseline_layers(self):
        g = self.graph()
        self.assertEqual(g["issues"], [])
        self.assertEqual(self.members(g, "P40"), [M01])
        self.assertEqual(self.members(g, "P60"), [M02])

    def test_reject_disallowed_qualified_override(self):
        g = self.graph({"P40": [M02]})
        self.assertTrue(g["issues"])
        self.assertEqual(self.members(g, "P40"), [])
        self.assertEqual(self.members(g, "P60"), [M02])

    def test_bare_override_is_not_success(self):
        g = self.graph({"P40": ["M02"]})
        self.assertTrue(g["issues"])
        self.assertEqual(self.members(g, "P40"), [])
        self.assertEqual(self.members(g, "P60"), [M02])

    def test_unknown_category_never_falls_back(self):
        self.assertIsNone(pr._resolve("错误类别:M80", self.index))
        g = self.graph({"P40": ["错误类别:M80"]})
        self.assertTrue(g["issues"])
        self.assertEqual(self.members(g, "P40"), [])

    def test_unknown_layer_is_visible(self):
        g = self.graph({"P99": ["M80"]})
        self.assertTrue(any("P99" in i for i in g["issues"]))

    def test_explicit_empty_required_layer_is_hard_not_default(self):
        baseline = self.graph()
        g = self.graph({"P40": []})
        self.assertTrue(any("非可选层不能清空：P40" in i for i in g["issues"]))
        self.assertEqual(self.members(g, "P40"), [])
        self.assertEqual(self.members(g, "P60"), [M02])
        self.assertEqual(g["stats"]["core_base"], baseline["stats"]["core_base"])

    def test_explicit_empty_optional_layer_is_not_default(self):
        pl = pr.load_pipeline_file(str(Path(ROOT) / P82))
        pl.layer("P40").optional = True
        with patch.object(pr, "load_pipeline_file", return_value=pl):
            baseline = self.graph()
            g = self.graph({"P40": []})
        self.assertEqual(baseline["issues"], [])
        self.assertEqual(self.members(baseline, "P40"), [M01])
        self.assertEqual(g["issues"], [])
        self.assertEqual(self.members(g, "P40"), [])
        self.assertEqual(self.members(g, "P60"), [M02])
        self.assertEqual(g["stats"]["core_base"], baseline["stats"]["core_base"])

    def test_explicit_empty_skeleton_preserves_core(self):
        baseline = self.graph()
        g = self.graph({"P00": []})
        self.assertEqual(g, baseline)

    def test_missing_registry_core_is_hard(self):
        g = self.graph(core=["错误类别:M00"])
        self.assertTrue(any("核心基座模块未在仓库找到：错误类别:M00" in i for i in g["issues"]))

    def test_valid_replacement_changes_only_target_layer(self):
        pl = pr.load_pipeline_file(str(Path(ROOT) / P82))
        alt = "合成:M91"
        rec = deepcopy(self.index[M01])
        rec.update(id="M91", cat_id=alt, path="community/合成域包/modules/M91.md")
        idx = dict(self.index)
        idx[alt] = rec
        pl.layer("P40").allowed_modules.append(alt)
        with patch.object(pr, "load_pipeline_file", return_value=pl):
            g = self.graph({"P40": [alt]}, index=idx)
        self.assertEqual(g["issues"], [])
        self.assertEqual(self.members(g, "P40"), [alt])
        self.assertEqual(self.members(g, "P60"), [M02])

    def test_unrestricted_allowed_and_bad_allowlist(self):
        pl = pr.load_pipeline_file(str(Path(ROOT) / P82))
        pl.layer("P40").allowed_modules = []
        with patch.object(pr, "load_pipeline_file", return_value=pl):
            g = self.graph({"P40": [M01]})
        self.assertEqual(g["issues"], [])
        self.assertEqual(self.members(g, "P40"), [M01])
        pl.layer("P40").allowed_modules = ["不存在:M99"]
        with patch.object(pr, "load_pipeline_file", return_value=pl):
            g = self.graph()
        self.assertTrue(any("允许集引用无效" in i for i in g["issues"]))
        self.assertEqual(self.members(g, "P40"), [])

    def test_unique_identity_alias_and_collisions(self):
        rec = deepcopy(self.index[M01])
        rec.update(id="M91", cat_id="甲:M91", path="community/甲/modules/M91.md")
        other = deepcopy(rec)
        other.update(cat_id="乙:M91", path="community/乙/modules/M91.md")
        index = pr._index_records([rec, other])
        self.assertIsNone(pr._resolve("M91", index))
        self.assertEqual(pr._resolve("甲类:M91", index)["cat_id"], "甲:M91")
        dup = deepcopy(rec)
        dup.update(path="community/甲/modules/M91_duplicate.md")
        index = pr._index_records([rec, dup])
        self.assertIsNone(pr._resolve("甲:M91", index))
        self.assertIn("甲:M91", index.ambiguous)

    def test_invalid_mount_does_not_publish(self):
        rec = deepcopy(self.index[M02])
        rec.update(outputs=["synthetic_token"], publish=["synthetic_event"])
        idx = dict(self.index)
        idx = {key: rec if value["cat_id"] == M02 else value for key, value in idx.items()}
        # Only selected in the inadmissible layer; remove its legitimate P60 selection.
        pl = pr.load_pipeline_file(str(Path(ROOT) / P82))
        pl.layer("P60").default_modules = []
        with patch.object(pr, "load_pipeline_file", return_value=pl):
            g = self.graph({"P40": [M02]}, index=idx)
        self.assertTrue(g["issues"])
        self.assertNotIn("synthetic_token", g["tokens"])
        self.assertNotIn("synthetic_event", g["events"]["published"])

    def test_determinism(self):
        self.assertEqual(self.graph(), self.graph())

    def test_domain_pack_wizard_admission(self):
        from core import domain_pack_wizard as wizard
        with tempfile.TemporaryDirectory() as tmp:
            params = {"domain": "测试收口域", "category": "测试收口域",
                      "pack_id": "测试收口域包", "title": "测试收口域包",
                      "description": "独立临时验证"}
            draft = wizard.new_draft(tmp, ROOT, params, at="2026-12-17T00:00:00Z")
            valid = wizard.validate_draft(tmp, ROOT, draft["id"], at="2026-12-17T00:00:10Z")
            self.assertEqual(valid["state"], "validated")
            f = next(f for f in draft["files"] if f["kind"] == "pipeline")
            content = f["content"].replace('default_modules: ["测试收口域:M01"]',
                                           'default_modules: ["测试收口域:M02"]', 1)
            self.assertNotEqual(content, f["content"])
            wizard.edit_draft(tmp, ROOT, draft["id"], file_path=f["path"], content=content)
            invalid = wizard.validate_draft(tmp, ROOT, draft["id"], at="2026-12-17T00:00:10Z")
            self.assertEqual(invalid["state"], "invalid")
            self.assertTrue(any(i["source"] == "pipelinerun" and "模块不在允许集" in i["message"]
                                and i["path"] == f["path"]
                                for i in invalid["validation"]["issues"]))

    def test_invalid_override_value_is_rejected(self):
        with self.assertRaises(ValueError):
            self.graph({"P40": "M02"})

    def test_forward_dependency_is_hard(self):
        idx = {m: deepcopy(self.index[m]) for m in (M01, M02)}
        idx[M01].update(inputs=[M02], publish=[], subscribe=[], io_types={})
        idx[M02].update(inputs=[], publish=[], subscribe=[], io_types={})
        # The P82 core-only allowlists are valid but the tiny test index omits
        # them intentionally. Only assert the specific dependency judgement.
        g = self.graph(index=idx, core=[])
        self.assertTrue(any("依赖序违约" in i and M02 in i for i in g["issues"]))
        self.assertFalse(any(n["category"] == "跨包/外部依赖" and M02 in n["detail"]
                             for n in g["notes"]))
