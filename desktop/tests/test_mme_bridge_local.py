#!/usr/bin/env python3
"""MME 只读桥（CCOS → MME）本地闭环证据：mme-request/1 → mme-plan/1。

MME 原型在作者本地档案 `.nf-logs/MME-Core/v3`（未入公开仓）；不在场时 skip——
本文件的存在是「只读环可执行」的判据，不代表主进程已接入，也不冒充任务完成。
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / ".nf-logs" / "MME-Core" / "v3" / "runtime" / "ccos_bridge.py"


def _run(request):
    return subprocess.run([sys.executable, str(BRIDGE)], input=json.dumps(request),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120)


@unittest.skipUnless(BRIDGE.is_file(), "本地 MME 原型不在场（.nf-logs/MME-Core/v3）")
class MmeReadonlyBridgeLocal(unittest.TestCase):
    def test_handle_ok(self):
        proc = _run({"schema": "mme-request/1", "goal": "给一篇需求写方法组合",
                     "mode": "design", "signals": []})
        self.assertEqual(0, proc.returncode, proc.stderr[-300:])
        doc = json.loads(proc.stdout)
        self.assertTrue(doc.get("ok"), doc)
        self.assertEqual("mme-plan/1", doc.get("schema"))
        for key in ("working", "plan", "needs_review", "stop_condition"):
            self.assertIn(key, doc)

    def test_invalid_request_fails_closed(self):
        proc = _run({"schema": "wrong", "goal": "x"})
        self.assertNotEqual(0, proc.returncode)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc.get("ok"))
        self.assertEqual("mme.invalid_request", doc["error"]["code"])


if __name__ == "__main__":
    unittest.main()
