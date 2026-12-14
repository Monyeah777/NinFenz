#!/usr/bin/env python3
"""gate_native check2/4/5/6 的变异自证：坏输入必须给出对应 FAIL 文案（不静默通过）。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "desktop" / "src"))
from core import gate_native  # noqa: E402

VERIFY = (ROOT / "verify.sh").read_text(encoding="utf-8")


class GateNativeMutationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _write(self, rel, text=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def _fails(self, rows):
        return [m for s, m in rows if s == gate_native.FAIL]

    def test_check2_catches_unqualified_id(self):
        self._write("04_模块库/通用类/M10_节拍推进.md", "# M10\n")
        self._write("04_模块库/事件类/M22_事件编排.md", "# M22\n")
        self._write("02_联动注册表.md", "通用:M10 事件:M22\n")
        self._write("06_Agent执行协议.md", "这里裸写 M10 没有类别词\n")
        self._write("07_官方核心出厂与社区预设导航.md", "安全\n")
        msgs = self._fails(gate_native.check2(VERIFY, self.root))
        self.assertTrue(any("06_Agent执行协议.md 含 1 处" in m for m in msgs), msgs)

    def test_check4_catches_missing_visibility_token(self):
        self._write("06_Agent执行协议.md", "只有事实管线\n")
        self._write("04_模块库/通用类/M23_可见性边界.md", "可见性裁剪\n")
        msgs = self._fails(gate_native.check4(VERIFY, self.root))
        self.assertTrue(any("06 §4 缺可见性层名" in m for m in msgs), msgs)

    def test_check5_catches_missing_gate_token(self):
        self._write("04_模块库/通用类/M80_输出质检门.md", "pass: warn: fail:\n")
        self._write("06_Agent执行协议.md", "pass warn fail\n")
        msgs = self._fails(gate_native.check5(VERIFY, self.root))
        self.assertTrue(any("M80 gate 缺" in m for m in msgs), msgs)

    def test_check6_catches_missing_navigation(self):
        self._write("README.md", "没有指向导航\n")
        msgs = self._fails(gate_native.check6(VERIFY, self.root))
        self.assertTrue(any("README 缺指向" in m for m in msgs), msgs)


if __name__ == "__main__":
    unittest.main()