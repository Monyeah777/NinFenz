#!/usr/bin/env python3
"""v3 验收机检（§9.1 十项 + §9.3 四条）：只跑本地命令，产出可复跑的 JSON/清单。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v3-融合式系统-2026-12-02.md` §9。
本脚本**不冒充**真机/外部实测：标 AUTHOR 的项只登记“需作者触发”，不因命令绿就改状态。

跑：python app/scripts/v3_acceptance.py
输出：results/app/V3_ACCEPTANCE.json（含每项状态/证据/命令与退出码）
退出码：0 = 所有 must 检查通过；1 = 有失败；2 = 用法/IO。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULT = ROOT / "results" / "app" / "V3_ACCEPTANCE.json"

#: 每项：(id, 条款, 状态口径, 证据, 命令)。状态口径：
#: pass = 本次命令实跑通过；code = 由 JVM 单测守（本次不跑 Gradle）；author = 需真机/作者触发。
CHECKS: list[dict] = [
    {
        "id": "9.1-1",
        "clause": "旧项目升级：原样打开，refs/history 不变",
        "status": "pass",
        "evidence": "app/tests/test_e2e_first_loop.py；JVM ProjectCompatTest / ProjectDetailMountTest",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_e2e_first_loop.py", "-q"],
    },
    {
        "id": "9.1-2",
        "clause": "Quick→Expert：同一 project/spec/graph/draft，digest 一致",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_quick_and_expert_share_one_project；JVM QuickProjectEnvelopeTest",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "quick_and_expert"],
    },
    {
        "id": "9.1-3",
        "clause": "Expert→Quick：同一对象，编辑不丢",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py（同一 draft 文件读回）；JVM LinkedDraftResolverTest",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "quick_and_expert or text_edit"],
    },
    {
        "id": "9.1-4",
        "clause": "飞行模式 10 任务（核心级）",
        "status": "pass",
        "evidence": "app/scripts/offline_e2e.py 11 步；App 级 10 任务仍为 AUTHOR（真机飞行模式）",
        "argv": [sys.executable, "app/scripts/offline_e2e.py"],
    },
    {
        "id": "9.1-5",
        "clause": "Pack 更新：overlay/draft 保留，base 只读，可回滚",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_pack_update_keeps_draft_and_overlay",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "pack_update"],
    },
    {
        "id": "9.1-6",
        "clause": "导出对账：同输入同字节（同 plan 重导出）",
        "status": "pass",
        "evidence": "app/tests/test_e2e_first_loop.py（zip 逐字节）；JVM ExportVerifierTest",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_e2e_first_loop.py", "-q"],
    },
    {
        "id": "9.1-7",
        "clause": "Agent→手动：Agent 写的块可见、可撤销",
        "status": "code",
        "evidence": "JVM AgentFlagshipFlowTest / AgentRunnerTest / AgentVerifierTest",
        "argv": None,
    },
    {
        "id": "9.1-8",
        "clause": "对象唯一：drafts 不存 sections/slots；recipes 不存正文/结构",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py（schema + 写入路径静态机检）",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "schema or writers or purity"],
    },
    {
        "id": "9.1-9",
        "clause": "Pro 全 op / Daily 30",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_daily_is_thirty_pro_covers_every_op",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "daily_is_thirty"],
    },
    {
        "id": "9.1-10",
        "clause": "Pro 审计/离线、Daily 不可见（代码侧）",
        "status": "code",
        "evidence": "CLI dev audit list（19 个审计/证据/CCOS op）；Android Pro 控制台审计/Pack/Agent 过滤；"
                    "Desktop Local API（--local-api，仅 127.0.0.1）。真机飞行模式仍为 AUTHOR。",
        "argv": [sys.executable, "-m", "nf_app", "--json", "dev", "audit", "list"],
    },
    {
        "id": "9.3-1",
        "clause": "新 schema 不出现第二份 sections/slots（Draft 只 slot_ref）",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_draft_schema_has_no_structure_tree",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "no_structure_tree"],
    },
    {
        "id": "9.3-2",
        "clause": "Draft/Recipe 不直接写 spec/、pipeline/、pack/",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_draft_and_recipe_writers_do_not_touch_structure_dirs",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "structure_dirs or pure_json"],
    },
    {
        "id": "9.3-3",
        "clause": "Draft 改文本后 Spec 结构不变",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_text_edit_does_not_change_spec_structure",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "text_edit"],
    },
    {
        "id": "9.3-4",
        "clause": "Recipe 编译 Plan 与手动 Graph 编译同 digest",
        "status": "pass",
        "evidence": "app/tests/test_v3_contracts.py::test_recipe_compile_matches_manual_graph_compile",
        "argv": [sys.executable, "-m", "pytest", "app/tests/test_v3_contracts.py",
                 "-q", "-k", "recipe_compile_matches"],
    },
]


def _run(argv: list[str]) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "app" / "cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(argv, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=env, check=False)
    out = proc.stdout.decode("utf-8", errors="replace")
    return proc.returncode, out.strip().splitlines()[-1] if out.strip() else ""


def main() -> int:
    results = []
    failed = 0
    for check in CHECKS:
        row = {k: v for k, v in check.items() if k != "argv"}
        if check["argv"] is None:
            row["ran"] = False
            row["exit"] = None
            results.append(row)
            continue
        code, tail = _run(check["argv"])
        row["ran"] = True
        row["exit"] = code
        row["tail"] = tail
        row["ok"] = code == 0
        if code != 0 and check["status"] == "pass":
            failed += 1
        results.append(row)

    by_id = {row["id"]: row for row in results}
    def ok(check_id: str) -> bool:
        row = by_id.get(check_id)
        return bool(row and row.get("exit") == 0)

    metrics = {
        "old_project_open_rate": 1.0 if ok("9.1-1") else None,
        "quick_expert_roundtrip_rate": 1.0 if ok("9.1-2") and ok("9.1-3") else None,
        "offline_tasks_core": "11/11" if ok("9.1-4") else None,
        "pack_overlay_preserved_rate": 1.0 if ok("9.1-5") else None,
        "export_bytes_equal_rate": 1.0 if ok("9.1-6") else None,
        "duplicate_source_count": 0 if ok("9.3-1") and ok("9.3-2") else None,
        "quick_first_draft_3min_5clicks": "AUTHOR（用户计时，agent 不代签）",
    }
    payload = {
        "schema": "nf-v3-acceptance/1",
        "metrics": metrics,
        "source": ".nf-logs/research/NF-APP-生产优先大方案-v3-融合式系统-2026-12-02.md §9",
        "checks": results,
        "summary": {
            "pass": sum(1 for r in results if r.get("status") == "pass" and r.get("exit") == 0),
            "code": sum(1 for r in results if r.get("status") == "code"),
            "author": sum(1 for r in results if r.get("status") == "author"),
            "failed": failed,
        },
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps(payload["summary"], ensure_ascii=False, sort_keys=True))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
