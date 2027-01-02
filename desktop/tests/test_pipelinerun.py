"""管线抽象执行（dry-run → GraphSpec）单测。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import pipelinerun as pr  # noqa: E402

ROOT = str(Path(__file__).resolve().parents[2])


class TestPipelineDryRun(unittest.TestCase):
    def test_graph_shape(self):
        g = pr.graph("community/长文本与小说创作域包/pipelines/"
                     "P82_长文本与小说创作装配流管线.md", ROOT)
        self.assertEqual(g["schema"], "nf-graphspec/1")
        self.assertEqual(g["pipeline"]["id"], "P82")
        self.assertGreaterEqual(len(g["steps"]), 9)
        self.assertGreaterEqual(g["stats"]["core_base"], 10)
        self.assertIn("issues", g)
        self.assertIn("notes", g)

    def test_sweep_zero_hard_issues(self):
        issues, tot = pr.sweep(ROOT)
        self.assertEqual(issues, [])
        self.assertGreaterEqual(tot["pipelines"], 8)

    def test_missing_pipeline_raises(self):
        with self.assertRaises(ValueError):
            pr.graph("no/such/pipeline.md", ROOT)

    def test_layer_override(self):
        p = ("community/长文本与小说创作域包/pipelines/"
             "P82_长文本与小说创作装配流管线.md")
        g = pr.graph(p, ROOT, overrides={"P40": ["M02"]})
        layers = {s["layer"]: [m["id"] for m in s["modules"]] for s in g["steps"]}
        self.assertEqual(layers["P40"], [])
        self.assertEqual(layers["P60"], ["长文本与小说创作:M02"])
        self.assertTrue(any("P40" in issue for issue in g["issues"]))


if __name__ == "__main__":
    unittest.main()
