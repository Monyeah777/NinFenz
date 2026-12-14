"""组合运行时调度单测（v2.0.x-E3：resolve_combination references 运行时消费）。

运行：cd desktop && python -m unittest tests.test_composer -v
覆盖：组合包-检索栈 P109 registry references → 引用模块从 source 包 parse 装载
     （大语言模型 / 向量库与检索管线 / 嵌入与检索表示）；引用缺失 warn；
     build_assembly 合并入装配。
真实 repo 依赖：community/组合包-检索栈 及其 references 的源域包。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.storage import Store  # noqa: E402
from core.models import fid_key  # noqa: E402
from core.pipeline_loader import load_pipeline_file  # noqa: E402
from core.composer import (  # noqa: E402
    resolve_combination, build_assembly, Combination)

_REPO = Path(__file__).resolve().parents[2]


def _store_with_techdoc():
    """Store 装载技术文档域包 M97/M98（当 selected 用；composer 只解析 references）。"""
    store = Store(home=tempfile.mkdtemp(prefix="nf_com_"))
    from core.parser import parse_module
    pkg = _REPO / "community" / "技术文档域包" / "modules"
    for f in sorted(pkg.glob("*.md")):
        try:
            store.save_module(parse_module(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return store


def _p109():
    return load_pipeline_file(
        _REPO / "community" / "组合包-检索栈" / "pipelines" /
        "P109_组合包-检索栈装配流管线.md")


class TestResolveCombination(unittest.TestCase):
    def setUp(self):
        self.store = _store_with_techdoc()
        self.p109 = _p109()

    def test_references_resolved_from_registry(self):
        combo = resolve_combination(self.store, self.p109)
        self.assertIsInstance(combo, Combination)
        # own 由调用方 selected 决定（build_assembly 填）；本函数验 references
        self.assertEqual(combo.warnings, [])
        refs = {fid_key(m.full_id) for m in combo.reference_modules}
        self.assertIn("大语言模型:M01", refs)
        self.assertIn("向量库与检索管线:M01", refs)
        self.assertIn("嵌入与检索表示:M01", refs)

    def test_reference_module_has_content(self):
        combo = resolve_combination(self.store, self.p109)
        self.assertTrue(combo.reference_modules, "references 应解析出引用模块")
        for m in combo.reference_modules:
            self.assertTrue(m.source_md or m.logic,
                            f"{m.full_id} 无正文——引用模块应装载 source 内容")

    def test_no_reference_protocol_empty(self):
        # 官方 P01（registry 无 protocols 条目）→ references 空，无引用模块
        p01 = load_pipeline_file(_REPO / "03_管线库" / "P01_标准管线.md")
        combo = resolve_combination(self.store, p01)
        self.assertEqual(combo.reference_modules, [])


class TestBuildAssembly(unittest.TestCase):
    def setUp(self):
        self.store = _store_with_techdoc()
        self.p109 = _p109()

    def test_assembly_merges_references(self):
        sel = list(self.store.list_modules())   # M97/M98 全选
        mods = build_assembly(self.store, self.p109, sel,
                              include_references=True)
        full = {fid_key(m.full_id) for m in mods}
        self.assertIn("技术文档:M97", full)
        # references 运行时入装配（大语言模型 M01 正文进 mods）
        self.assertIn("大语言模型:M01", full,
                      f"引用模块未入装配：{sorted(full)}")

    def test_include_references_off_keeps_own(self):
        sel = list(self.store.list_modules())
        mods = build_assembly(self.store, self.p109, sel,
                              include_references=False)
        full = {fid_key(m.full_id) for m in mods}
        self.assertIn("技术文档:M97", full)
        self.assertFalse(any(f.startswith("大语言模型:")
                             for f in full), f"关闭 references 后不应并入：{sorted(full)}")

    def test_conditions_exclude_selected(self):
        # v2.5.0 Wave2 2b 条件组合：conditions 剔除 selected 中的模块
        sel = list(self.store.list_modules())
        mods = build_assembly(self.store, self.p109, sel,
                              conditions={"M97": False})
        full = {fid_key(m.full_id) for m in mods}
        self.assertNotIn("技术文档:M97", full, f"M97 应被条件剔除：{sorted(full)}")
        self.assertIn("技术文档:M98", full)

    def test_conditions_exclude_reference(self):
        # 条件剔除 references 引用模块（大语言模型 M01；selected 无 M01，互不误伤）
        sel = list(self.store.list_modules())
        mods = build_assembly(self.store, self.p109, sel,
                              conditions={"M01": False})
        full = {fid_key(m.full_id) for m in mods}
        self.assertFalse(any(f.endswith(":M01") for f in full),
                         f"引用 M01 应被条件剔除：{sorted(full)}")
        self.assertIn("技术文档:M97", full)

    def test_conditions_undeclared_included(self):
        # 未声明的模块默认包含（不误伤）
        sel = list(self.store.list_modules())
        mods = build_assembly(self.store, self.p109, sel,
                              conditions={"M01": False})
        full = {fid_key(m.full_id) for m in mods}
        self.assertIn("技术文档:M97", full, "未声明 M97 应保留")
        self.assertTrue(any(f.endswith(":M02") for f in full),
                        f"未声明的引用模块 M02 应保留：{sorted(full)}")


if __name__ == "__main__":
    unittest.main()
