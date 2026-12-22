#!/usr/bin/env python3
"""plan_token 写盘接线（2026-12-15）：写路径必须消费一次性计划令牌，不再是纪律。

判据：
1. delivery.write_pack 无令牌 → DeliveryError code=PLAN-TOKEN-REQUIRED，且不落盘；
2. 确认语不符 / 过期 / 摘要不符 / 已消费 → PLAN-TOKEN-REJECTED，且不落盘；
3. 正确令牌 → 写包成功且 token.consumed=True，同一令牌复用被拒；
4. CLI `nf plan-token issue/digest/show` 可用；
5. CLI `nf assemble --build` 无令牌 rc≠0 且不写，带令牌 rc=0；
6. CLI `nf agent run --assembly --deliver` 无令牌 rc≠0，带令牌 rc=0。
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import delivery as dv  # noqa: E402
from core import plan_token as pt  # noqa: E402

SCRIPT = ROOT / "scripts" / "nf.py"
CONFIRM = "确认写盘-20261215"


def _pack(dest="tmp_plan_token_pack", text="hello plan token"):
    manifest = {"schema": "nf-delivery/1", "version": 1,
                "files": [{"path": "artifact.md", "role": "artifact", "digest": "x", "size": 1}]}
    return {"manifest": manifest, "files": {"artifact.md": text}, "dest_rel": dest}


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300)


class WriteGateCore(unittest.TestCase):
    def test_required_without_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack()
            with self.assertRaises(dv.DeliveryError) as cm:
                dv.write_pack(pack, tmp)
            self.assertEqual("PLAN-TOKEN-REQUIRED", cm.exception.code)
            self.assertFalse((Path(tmp) / pack["dest_rel"]).exists(),
                             "无令牌不得落盘")

    def test_wrong_confirm_expired_digest_rejected_and_not_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack()
            subject = dv.pack_subject_digest(pack)
            # 确认语不符
            tok = pt.issue("plan", subject, CONFIRM, 60, now=100)
            with self.assertRaises(dv.DeliveryError) as cm:
                dv.write_pack(pack, tmp, plan_token=tok, confirm_phrase="不对", now=110)
            self.assertEqual("PLAN-TOKEN-REJECTED", cm.exception.code)
            # 过期
            tok2 = pt.issue("plan", subject, CONFIRM, 10, now=100)
            with self.assertRaises(dv.DeliveryError) as cm2:
                dv.write_pack(pack, tmp, plan_token=tok2, confirm_phrase=CONFIRM, now=200)
            self.assertEqual("PLAN-TOKEN-REJECTED", cm2.exception.code)
            # 被作用对象已变
            tok3 = pt.issue("plan", "0" * 64, CONFIRM, 60, now=100)
            with self.assertRaises(dv.DeliveryError) as cm3:
                dv.write_pack(pack, tmp, plan_token=tok3, confirm_phrase=CONFIRM, now=110)
            self.assertEqual("PLAN-TOKEN-REJECTED", cm3.exception.code)
            self.assertFalse((Path(tmp) / pack["dest_rel"]).exists(),
                             "被拒的写盘不得留下文件")

    def test_happy_path_single_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack()
            subject = dv.pack_subject_digest(pack)
            tok = pt.issue("plan", subject, CONFIRM, 60, now=100)
            base = dv.write_pack(pack, tmp, plan_token=tok, confirm_phrase=CONFIRM, now=110)
            self.assertTrue((base / "artifact.md").is_file())
            self.assertTrue(tok["consumed"], "消费必须置 consumed")
            with self.assertRaises(dv.DeliveryError) as cm:
                dv.write_pack(pack, tmp, plan_token=tok, confirm_phrase=CONFIRM, now=111)
            self.assertEqual("PLAN-TOKEN-REJECTED", cm.exception.code)

    def test_token_file_roundtrip_marks_consumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack()
            tok = pt.issue("plan", dv.pack_subject_digest(pack), CONFIRM, 60, now=100)
            path = Path(tmp) / "token.json"
            pt.save(path, tok)
            loaded = pt.load(path)
            ok, _ = pt.consume(loaded, CONFIRM, dv.pack_subject_digest(pack), 110)
            self.assertTrue(ok)
            pt.save(path, loaded)
            again = pt.load(path)
            self.assertTrue(again.get("consumed"))
            with self.assertRaises(dv.DeliveryError) as cm:
                dv.write_pack(pack, tmp, plan_token=again, confirm_phrase=CONFIRM, now=111)
            self.assertEqual("PLAN-TOKEN-REJECTED", cm.exception.code)


class WriteGateCli(unittest.TestCase):
    def test_plan_token_cli_issue_show_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "subject.txt"
            f.write_text("hello", encoding="utf-8")
            got = _run("plan-token", "digest", str(f))
            self.assertEqual(0, got.returncode, got.stderr[-400:])
            self.assertEqual(pt.digest_text("hello"), got.stdout.strip())
            tok = Path(tmp) / "token.json"
            issued = _run("plan-token", "issue", "--plan", "计划", "--subject-digest",
                          pt.digest_text("hello"), "--confirm-phrase", CONFIRM,
                          "--out", str(tok))
            self.assertEqual(0, issued.returncode, issued.stderr[-400:])
            self.assertTrue(tok.is_file())
            shown = _run("plan-token", "show", str(tok), "--json")
            self.assertEqual(0, shown.returncode, shown.stderr[-400:])
            self.assertEqual(CONFIRM, json.loads(shown.stdout)["confirm"])

    def test_assemble_build_requires_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ["assemble", "旧样本生存+生存+单世界", "--build", "--dest", tmp]
            denied = _run(*base)
            self.assertNotEqual(0, denied.returncode)
            self.assertIn("计划令牌", denied.stderr)
            self.assertEqual([], list(Path(tmp).glob("完整版_*.md")),
                             "无令牌不得写成品")
            digest = re.search(r"[0-9a-f]{64}", denied.stderr).group(0)
            tok = Path(tmp) / "token.json"
            issued = _run("plan-token", "issue", "--plan", "组装成品", "--subject-digest",
                          digest, "--confirm-phrase", CONFIRM, "--out", str(tok))
            self.assertEqual(0, issued.returncode, issued.stderr[-400:])
            ok = _run(*base, "--plan-token", str(tok), "--confirm-phrase", CONFIRM)
            self.assertEqual(0, ok.returncode, ok.stderr[-400:])
            self.assertTrue(list(Path(tmp).glob("完整版_*.md")))
            # 一次性：复用同一令牌必须被拒
            again = _run(*base, "--plan-token", str(tok), "--confirm-phrase", CONFIRM)
            self.assertNotEqual(0, again.returncode)
            self.assertIn("计划令牌", again.stderr)

    def test_agent_deliver_requires_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ["agent", "run", "--adapter", "mock", "--intent",
                    "spec/intents/sample-document.json", "--assembly", "--deliver", "--sidecar"]
            denied = _run(*base)
            self.assertNotEqual(0, denied.returncode)
            self.assertIn("计划令牌", denied.stderr)
            digest = re.search(r"[0-9a-f]{64}", denied.stderr).group(0)
            tok = Path(tmp) / "token.json"
            issued = _run("plan-token", "issue", "--plan", "交付写盘", "--subject-digest",
                          digest, "--confirm-phrase", CONFIRM, "--out", str(tok))
            self.assertEqual(0, issued.returncode, issued.stderr[-400:])
            ok = _run(*base, "--plan-token", str(tok), "--confirm-phrase", CONFIRM)
            self.assertEqual(0, ok.returncode, ok.stderr[-400:])
            self.assertIn("交付包", ok.stdout)


if __name__ == "__main__":
    unittest.main()
