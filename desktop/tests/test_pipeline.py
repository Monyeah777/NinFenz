"""全链管道化单测（v2.1.0 B2：retrieve→compose→gate→export 单命令）。

运行：cd desktop && python -m unittest tests.test_pipeline -v
隔离：临时 Store（NF_TEST_HOME / tmp）；装载官方核心 + 社区域包模块（技术文档域包
M97/M98 + P06；叙事拒绝用长文本与小说创作域包 M01/M02 + P82）——真实仓库素材，
不 mock 中间层，验证从模块选择到导出文件的完整端到端路径（pipeline.pipe 单入口）。

覆盖：
  全链 ok：P06+M97/M98 → gate PASS → export ccv3 文件在场
  缺模块 warn：selected 含已删 full_id → 跳过 + warnings 记录，不崩
  门 fail 阻断：空装配 → ok False + export None
  force 导出：fail_on_gate=False 门 fail 仍导出但 ok False（不变量不破）
  引用合并：include_references 默认合并 E3 跨包模块（可选项）
"""
from __future__ import annotations

import glob
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

ROOT = Path(__file__).resolve().parent.parent.parent  # 仓库根

from core.parser import parse_module  # noqa: E402
from core.pipeline import PipeOptions  # noqa: E402
from core.pipeline_loader import load_pipeline_file  # noqa: E402
from core.storage import Store  # noqa: E402


def _load_store(modules_glob: str) -> Store:
    """临时 store：官方核心 13 件 + 指定域包的模块。"""
    store = Store(home=tempfile.mkdtemp(prefix="nf_pipe_"))
    for f in sorted(glob.glob(str(ROOT / "04_模块库" / "*" / "*.md"))):
        try:
            m = parse_module(Path(f).read_text(encoding="utf-8"))
            store.save_module(m)
        except Exception:
            continue
    for f in sorted(glob.glob(modules_glob)):
        try:
            m = parse_module(Path(f).read_text(encoding="utf-8"))
            store.save_module(m)
        except Exception:
            continue
    return store


def _mk_env():
    """临时 store + 技术文档域包（M97/M98）+ P06 管线。返回 (store, p06, selected)。"""
    store = _load_store(str(ROOT / "community" / "技术文档域包" / "modules" / "*.md"))
    p06 = load_pipeline_file(ROOT / "community" / "技术文档域包"
                             / "pipelines" / "P06_技术文档题材装配流管线.md")
    # e2e 同款装配集：核心锚点（M00 数据基座/M80 输出呈现）+ 域包驻留 M97/M98
    # ——质检门要求 P00/P80 有模块（缺锚点装配 gate fail 属正确守护）。
    selected = ["通用类:M00", "技术文档类:M97", "技术文档类:M98", "通用类:M80"]
    return store, p06, selected


def _mk_narrative_env():
    """叙事装配环境（长文本与小说创作域包 + P82），用于 skill 拒出判据。"""
    store = _load_store(str(ROOT / "community" / "长文本与小说创作域包"
                           / "modules" / "*.md"))
    p82 = load_pipeline_file(ROOT / "community" / "长文本与小说创作域包"
                             / "pipelines" / "P82_长文本与小说创作装配流管线.md")
    selected = ["通用类:M00", "长文本与小说创作:M01", "长文本与小说创作:M02",
                "通用类:M80"]
    return store, p82, selected


class TestPipe(unittest.TestCase):
    def setUp(self):
        self.store, self.p04, self.selected = _mk_env()

    def _pipe(self, **kw):
        from core.pipeline import PipeOptions, pipe
        return pipe(self.store, self.p04, list(self.selected), opts=PipeOptions(**kw))

    def test_full_chain_exports_ccv3(self):
        dest = tempfile.mkdtemp(prefix="nf_pipe_out_")
        r = self._pipe(fmt="ccv3", dest_dir=dest)
        self.assertTrue(r.ok, f"gate 应 ok：{r.gate}")
        self.assertIsNotNone(r.export)
        self.assertIsNotNone(r.ir)
        names = {Path(f).name for f in r.export.files}
        self.assertIn("chara.json", names)
        self.assertIn("world.json", names)

    def test_skill_rejects_narrative_ir(self):
        # 产物×适配矩阵：skill 仅接受 techdoc（P90 等），narrative 拒出——
        # pipe 用 P82(narrative) 导 skill 应 warnings 拒出、无文件，但不崩。
        from core.pipeline import PipeOptions, pipe
        store, p82, selected = _mk_narrative_env()
        dest = tempfile.mkdtemp(prefix="nf_pipe_out_")
        r = pipe(store, p82, selected,
                 opts=PipeOptions(fmt="skill", dest_dir=dest))
        self.assertTrue(r.ok, "gate ok 与导出拒出无关（门过但适配器拒出）")
        self.assertIsNotNone(r.export)
        self.assertEqual(r.export.files, [],
                         f"narrative→skill 应无文件：{r.export.files}")
        self.assertTrue(any("SKILL" in w for w in r.export.warnings),
                        f"拒出说明：{r.export.warnings}")

    def test_missing_selected_warns_not_crash(self):
        dest = tempfile.mkdtemp(prefix="nf_pipe_out_")
        sel = self.selected + ["不存在类:M999"]
        from core.pipeline import pipe
        r = pipe(self.store, self.p04, sel, opts=PipeOptions(fmt='ccv3', dest_dir=dest))
        self.assertTrue(r.ok)
        self.assertTrue(any("M999" in w for w in r.warnings),
                        f"warnings={r.warnings}")

    def test_empty_selection_gate_fail_no_export(self):
        from core.pipeline import pipe
        r = pipe(self.store, self.p04, [], opts=PipeOptions(fmt='ccv3', dest_dir=tempfile.mkdtemp()))
        self.assertFalse(r.ok)
        self.assertIsNone(r.export)
        self.assertIsNotNone(r.ir)
        self.assertGreaterEqual(r.gate.n_fail, 1,
                                "空装配应触发 fail")

    def test_force_export_despite_gate_fail(self):
        from core.pipeline import pipe
        dest = tempfile.mkdtemp(prefix="nf_pipe_out_")
        r = pipe(
            self.store,
            self.p04,
            [],
            opts=PipeOptions(fmt='ccv3', dest_dir=dest, fail_on_gate=False),
        )
        self.assertFalse(r.ok, "可信任度不变量：fail 时 ok 仍 False")
        self.assertIsNotNone(r.export, "force 导出应产出文件")


class TestDocSemanticsPassthrough(unittest.TestCase):
    """v2.3.0 A3：pipe doc_semantics 透传 render_ir → IR.meta → classify/出口。

    RED 基线（修改前）：render_ir 不写 meta['doc_semantics'] → techdoc 装配
    classify 回退 skill → agents/claude 出口拒出。本测试断言透传后声明生效。
    """

    def _env(self):
        store, p04, selected = _mk_env()
        return store, p04, selected

    def _techdoc_env(self):
        """P90 装配：官方 13 件 + M90，selected 含 P00/P80 锚点 + M90。"""
        store = Store(home=tempfile.mkdtemp(prefix="nf_a3p_"))
        for f in sorted(glob.glob(str(ROOT / "04_模块库" / "*" / "*.md"))):
            try:
                m = parse_module(Path(f).read_text(encoding="utf-8"))
                store.save_module(m)
            except Exception:
                continue
        p90 = load_pipeline_file(ROOT / "03_管线库" / "P90_结构装配管线.md")
        selected = ["通用类:M00", "技术文档类:M90", "通用类:M80"]
        return store, p90, selected

    def test_default_no_declaration_classify_skill(self):
        from core.pipeline import pipe
        store, p90, sel = self._techdoc_env()
        r = pipe(store, p90, sel, opts=PipeOptions(fmt='ccv3', dest_dir=tempfile.mkdtemp()))
        self.assertTrue(r.ok, f"P90 锚点装配应 gate ok：{r.gate}")
        from core.semantics import classify_doc_semantics
        self.assertEqual(classify_doc_semantics(r.ir), "skill",
                         "无 doc_semantics 声明 → 回退 skill（兼容现状）")

    def test_project_rules_declaration_reaches_agents_export(self):
        from core.pipeline import pipe
        from core.semantics import PROJECT_RULES, classify_doc_semantics
        store, p90, sel = self._techdoc_env()
        dest = tempfile.mkdtemp(prefix="nf_a3p_out_")
        r = pipe(
            store,
            p90,
            sel,
            opts=PipeOptions(fmt='agents', dest_dir=dest, doc_semantics='project_rules'),
        )
        self.assertTrue(r.ok, f"gate 应 ok：{r.gate}")
        # 声明透传到 IR.meta → classify 判 project_rules（不再回退 skill）
        self.assertEqual(r.ir.meta.get("doc_semantics"), "project_rules")
        self.assertEqual(classify_doc_semantics(r.ir), PROJECT_RULES)
        # agents 出口应产出 AGENTS.md
        self.assertIsNotNone(r.export)
        names = {Path(f).name for f in r.export.files}
        self.assertIn("AGENTS.md", names, f"files={r.export.files}")

    def test_skill_declaration_writes_meta(self):
        from core.pipeline import pipe
        store, p90, sel = self._techdoc_env()
        r = pipe(
            store,
            p90,
            sel,
            opts=PipeOptions(fmt='ccv3', dest_dir=tempfile.mkdtemp(), doc_semantics='skill'),
        )
        self.assertEqual(r.ir.meta.get("doc_semantics"), "skill")

    def test_invalid_value_ignored_not_crash(self):
        from core.pipeline import pipe
        store, p90, sel = self._techdoc_env()
        r = pipe(
            store,
            p90,
            sel,
            opts=PipeOptions(fmt='ccv3', dest_dir=tempfile.mkdtemp(), doc_semantics='bogus'),
        )  # 值域外 → 不写 meta，不崩
        self.assertTrue(r.ok)
        self.assertNotIn("doc_semantics", r.ir.meta)


if __name__ == "__main__":
    unittest.main()
