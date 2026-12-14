#!/usr/bin/env python3
"""nf_commands 分片契约：每个模块暴露 run(args, root)，且 nf.py 有薄壳软导入。"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CMDS = ROOT / "scripts" / "nf_commands"
NF = ROOT / "scripts" / "nf.py"


class NfCommandsContractTest(unittest.TestCase):
    def test_each_module_exposes_run(self):
        files = sorted(p for p in CMDS.glob("*.py") if p.name != "__init__.py")
        self.assertGreaterEqual(len(files), 9, files)
        nf_src = NF.read_text(encoding="utf-8")
        for p in files:
            with self.subTest(module=p.name):
                tree = ast.parse(p.read_text(encoding="utf-8"))
                runs = [n for n in tree.body
                        if isinstance(n, ast.FunctionDef) and n.name == "run"]
                self.assertEqual(1, len(runs), f"{p.name} 必须有且仅有一个 run")
                self.assertGreaterEqual(len(runs[0].args.args), 2,
                                        f"{p.name}.run 至少接 args/root")
                self.assertIn(f"from nf_commands.{p.stem} import run", nf_src)

    def test_all_command_wrappers_are_migrated(self):
        """绞杀者收口：nf.py 里不再有命令体留在 _cmd_* 内（全部是薄壳）。"""
        tree = ast.parse(NF.read_text(encoding="utf-8"))
        src_text = NF.read_text(encoding="utf-8")
        legacy = []
        for n in tree.body:
            if isinstance(n, ast.FunctionDef) and n.name.startswith("_cmd_"):
                seg = ast.get_source_segment(src_text, n) or ""
                if "from nf_commands." not in seg:
                    legacy.append(n.name)
        self.assertEqual([], legacy, f"仍有未迁命令体：{legacy}")

    def test_wrappers_have_soft_import(self):
        tree = ast.parse(NF.read_text(encoding="utf-8"))
        for n in tree.body:
            if not (isinstance(n, ast.FunctionDef) and n.name.startswith("_cmd_")):
                continue
            src = ast.get_source_segment(NF.read_text(encoding="utf-8"), n) or ""
            if "from nf_commands." not in src:
                continue
            self.assertIn("except ImportError", src, f"{n.name} 缺软导入守卫")
            self.assertIn("return 2", src, f"{n.name} 缺缺件退出码 2")


if __name__ == "__main__":
    unittest.main()
