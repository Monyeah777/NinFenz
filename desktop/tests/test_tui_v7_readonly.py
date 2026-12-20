"""Phase0.3：TUI 的 V7 只读子命令白名单（经 scripts/nf.py 转发到 nf_app.cli）。"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_tui():
    spec = importlib.util.spec_from_file_location("nf_tui_v7_under_test", ROOT / "tui" / "nf.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TUI = _load_tui()


class V7ReadonlyAllowlistTest(unittest.TestCase):
    def test_allowlist_is_curated_readonly_and_not_in_known_top(self):
        self.assertTrue(TUI.TUI_V7_READONLY)
        self.assertEqual(set(TUI.TUI_V7_TOP_SET), {top for top, _sub in TUI.TUI_V7_READONLY})
        banned = {
            "save", "create", "update", "delete", "remove", "freeze", "unfreeze", "apply",
            "merge", "install", "uninstall", "promote", "finalize", "select", "adopt",
            "discard", "scan", "pause", "resume", "add", "lock", "unlock", "instantiate",
            "next", "replay", "run", "export", "import", "edit", "fill", "reopen",
        }
        self.assertFalse({sub for _top, sub in TUI.TUI_V7_READONLY} & banned)
        # V7 顶层刻意不进 KNOWN_TOP：selftest 要求 KNOWN_TOP 与 nf argparse 面逐条一致。
        self.assertFalse(set(TUI.TUI_V7_TOP_SET) & set(TUI.KNOWN_TOP))

    def test_unlisted_or_write_v7_subcommands_are_refused(self):
        for argv in (["production-template", "save", "--json"],
                     ["plugin-debug", "replay"], ["production-template"]):
            with self.assertRaises(TUI.RefusedError):
                TUI.dispatch(ROOT, None, argv)

    def test_write_flag_on_allowed_readonly_still_needs_confirmation(self):
        with self.assertRaises(TUI.RefusedError):
            TUI.dispatch(ROOT, None, ["production-template", "show", "--out", "x.json"])

    def test_real_v7_readonly_runs_through_tui_dispatch_and_nf_forward(self):
        res = TUI.dispatch(ROOT, sys.executable, ["plugin-debug", "capabilities", "--json"])
        self.assertEqual(0, res.code, res.err)
        doc = json.loads(res.out)
        self.assertTrue(doc["ok"])
        self.assertEqual("nf-plugin-debug-capabilities/1", doc["result"]["schema"])
        res2 = TUI.dispatch(ROOT, sys.executable,
                            ["production-template", "list", "--root", ".", "--json"])
        self.assertEqual(0, res2.code, res2.err)
        doc2 = json.loads(res2.out)
        self.assertTrue(doc2["ok"])
        self.assertEqual("nf-production-template-list/1", doc2["result"]["schema"])


if __name__ == "__main__":
    unittest.main()
