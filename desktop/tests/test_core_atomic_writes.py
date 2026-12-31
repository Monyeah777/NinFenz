"""在仓产物的写入口必须走 `atomic_write`（半截件不留）——**模块级机械普查**。

为什么（2026-10-01 取证）：`atomic_write` 的模块 docstring 早写明「已发布产物的写入口仍是
裸 `open(path, "w")`……agent 密集重复调用下，读者可能读到半截内容」，仓库也转过两批；但没有
判据盯着，于是又长出 8 处：`payload_harvest`（写 `protocol/event_registry.json` /
`type_backlog.json`）、`perf_budget`（写 `perf_budget.json`）、`pipelinerun`（写
`pipeline_advisory.json`）、`protocol_golden`（写 `protocol/generated/*`）、
`transparency_log`（写 `receipt_chain.json`）、`verify_report`（写
`verification_report.json`）、`regression_score`（写 `score_baseline.json`）、
`skill_adapter` / `steelman`（交付件）。本件把「core 里有写 sink 就得引用 atomic_write」
做成常驻判据；**只写用户态/临时**的模块逐条列进 `REVIEWED_NO_ATOMIC` 并写明理由。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "desktop" / "src" / "core"

SINKS = re.compile(r"\.write_text\(|\.write_bytes\(|open\([^)]*['\"]w|json\.dump\(")
#: 自身/缓存实现不参与（前者就是 atomic_write 本体；后者早用 tmp+os.replace，见其 docstring）
SKIP_STEMS = {"atomic_write", "disk_cache"}
#: 已复核：有写 sink 但**只写用户态/临时路径**，不算在仓产物
REVIEWED_NO_ATOMIC = {
    "crosscheck": "只写 tempfile 工作目录里的截断/坏件样本（出作用域即销毁，非仓产物）",
    "storage": "只写 NF_HOME 用户库（Store 自有语义；本波未纳入）",
    "watch": "只写 NF_HOME 监听状态",
    "http_api": "只写进程私有临时目录（请求体/对象落盘后即销毁，非仓产物）",
}
#: 脚本面已复核例外（N9 取证）：写的是**用户态**非在仓产物，且该件按设计保持纯 stdlib 热路径——
#: 为它 import core 会把 Windows 快路从 ≈50ms 拖回 ≈390ms（本文件 docstring 的立项依据）。
REVIEWED_NO_ATOMIC_SCRIPTS = {
    "scripts/nf_client.py": "只写 NF_FASTPATH_MARKER 指定的用户态标记（热路径刻意零 core 依赖）",
    "scripts/ccos_chain.py": "只写进程私有临时目录里的演示证据包（出作用域即销毁，非仓产物）",
    "scripts/device_acceptance.py": "只写 TEMP 下的验收草稿（设备侧真源在 /sdcard；非仓产物）",
    "scripts/issue_license.py": "只写本机私钥（0600，拒覆盖）与 --out 指定的用户态授权码 CSV（非仓产物）",
}


def modules_with_sinks() -> dict:
    """→ `{模块名: 命中行号}`：core 里有写 sink 的模块。"""
    out = {}
    for p in sorted(CORE.glob("*.py")):
        if p.stem in SKIP_STEMS:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        hits = [i for i, ln in enumerate(text.splitlines(), 1) if SINKS.search(ln)]
        if hits:
            out[p.stem] = hits
    return out


class CoreAtomicWriteTest(unittest.TestCase):
    def test_scanner_is_not_vacuous(self):
        self.assertGreater(len(modules_with_sinks()), 10, "普查没扫到模块（判据可能已失效）")

    def test_all_artifact_writers_use_atomic_write(self):
        missing = []
        for stem in modules_with_sinks():
            if stem in REVIEWED_NO_ATOMIC:
                continue
            text = (CORE / ("%s.py" % stem)).read_text(encoding="utf-8", errors="replace")
            if "atomic_write" not in text:
                missing.append(stem)
        self.assertEqual([], sorted(missing),
                         "有写 sink 却没用 atomic_write 的 core 模块（在仓产物须原子落盘；"
                         "只写用户态/临时路径的请登记进 REVIEWED_NO_ATOMIC 并写明理由）：%s"
                         % sorted(missing))

    def test_reviewed_allowlist_is_not_stale(self):
        """已复核清单**只减不增**：某模块补上了 atomic_write 就该从清单里划掉。"""
        live = modules_with_sinks()
        stale = []
        for stem in REVIEWED_NO_ATOMIC:
            if stem not in live:
                stale.append("%s（已无写 sink 或已删）" % stem)
                continue
            text = (CORE / ("%s.py" % stem)).read_text(encoding="utf-8", errors="replace")
            if "atomic_write" in text:
                stale.append("%s（已接入 atomic_write）" % stem)
        self.assertEqual([], sorted(stale), "REVIEWED_NO_ATOMIC 有失效条目：%s" % sorted(stale))

    def test_script_and_bot_faces_use_atomic_write_too(self):
        """**脚本面**（`scripts/*.py` + `.github/scripts/*.py`）的落盘同样要原子。

        依据（2026-10-01 三批普查）：核心模块那件只管 `desktop/src/core/*.py`；随后两批才补到
        `scripts/nf.py`（11 处裸写：`render --dest` / `pipeline new` / 模块头就地改 /
        `attest|bench|state-front|st-validate --out` / `review --write` / `assemble --save|--build`
        / 会话状态）、其余 `scripts/*.py`（8 处：验证卡册 / 取证报告 / GEO 导出 / 他证状态表 /
        FDE 样例 / 冒烟产物 / 自包含样本）与两个**入库机器人**（`.github/scripts/*`，写的是
        **公开边界**的馆藏件）。本件把整片脚本面钉住：不得再有裸写 sink。
        """
        faces = [ROOT / "scripts" / "nf.py"] + sorted((ROOT / "scripts").glob("*.py")) \
            + sorted((ROOT / ".github" / "scripts").glob("*.py")) \
            + sorted((ROOT / "scripts" / "nf_commands").glob("*.py"))  # Port Graph 拆分后的命令分片
        raw = {}
        for p in dict.fromkeys(faces):          # 去重（nf.py 在上面的 glob 里会出现两次）
            text = p.read_text(encoding="utf-8", errors="replace")
            bad = [i for i, ln in enumerate(text.splitlines(), 1)
                   if SINKS.search(ln) and "atomic_write" not in ln]
            rel = p.relative_to(ROOT).as_posix()
            if rel in REVIEWED_NO_ATOMIC_SCRIPTS:
                # 已复核例外：仍须自证「例外仍必要」——该件若已无裸写 sink（或那行已走
                # atomic_write），清单就该划掉，不许长霉。
                self.assertTrue(bad,
                                "%s 已无需例外（无裸写 sink），请从 REVIEWED_NO_ATOMIC_SCRIPTS 划掉"
                                % rel)
                continue
            if bad:
                raw[rel] = bad
        self.assertEqual({}, raw,
                         "脚本面有裸写 sink（在仓产物/交付件须走 atomic_write）：%s" % raw)

    def test_script_allowlist_is_exact(self):
        """脚本面例外清单**逐条在场**（防清单长霉：文件改名/删除/已原子化都要当场红）。"""
        for rel, why in REVIEWED_NO_ATOMIC_SCRIPTS.items():
            p = ROOT / rel
            self.assertTrue(p.is_file(), "REVIEWED_NO_ATOMIC_SCRIPTS 列了不在场的文件：%s" % rel)
            self.assertTrue(why, "%s 的例外理由不许留空" % rel)


if __name__ == "__main__":
    unittest.main()
