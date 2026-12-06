#!/usr/bin/env python3
"""v4 扩展册验收：跑 114 格矩阵 + 行为探针，产出可复跑 JSON/表。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v4-功能扩展册-2026-12-02.md`。
矩阵：`app/fixtures/v4/extensions.json`；探针：`app/scripts/v4_probes.py`（真实 release 核心）。
本脚本**不跑 Gradle**：`code` 格只校验 JVM 用例存在，由门禁 `:app:testDebugUnitTest` 跑；
`author` 格只登记「需真机/作者」，不因命令绿就改状态。

跑：python app/scripts/v4_acceptance.py
输出：results/app/V4_ACCEPTANCE.json、results/app/V4_EXTENSIONS.md
退出码：0 = 所有 done/code/bounded 格证据齐；1 = 有失败；2 = 用法/IO。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MATRIX = ROOT / "app" / "fixtures" / "v4" / "extensions.json"
JSON_OUT = ROOT / "results" / "app" / "V4_ACCEPTANCE.json"
MD_OUT = ROOT / "results" / "app" / "V4_EXTENSIONS.md"
sys.path.insert(0, str(ROOT / "app" / "scripts"))

import v4_probes  # noqa: E402

LEVELS = ("MVP", "V1", "V2")


def _check_test_refs(cell: dict) -> list[str]:
    problems: list[str] = []
    for ref in cell.get("tests", []):
        path_part, _, test_name = ref.partition("::")
        path = ROOT / path_part
        if not path.is_file():
            problems.append(f"用例文件不存在：{path_part}")
            continue
        if test_name not in path.read_text(encoding="utf-8"):
            problems.append(f"{path_part} 里没有用例 {test_name}")
    for evidence in cell.get("evidence", []):
        if not (ROOT / evidence).exists():
            problems.append(f"证据文件不存在：{evidence}")
    return problems


def main() -> int:
    if not MATRIX.is_file():
        print(f"缺少矩阵：{MATRIX}", file=sys.stderr)
        return 2
    doc = json.loads(MATRIX.read_text(encoding="utf-8"))

    names = sorted({n for m in doc["modules"] for lv in LEVELS
                    for n in m["levels"][lv].get("probes", [])})
    unknown = [n for n in names if n not in v4_probes.PROBES]
    probe_results: dict[str, dict] = {}
    for name in names:
        if name in unknown:
            continue
        try:
            probe_results[name] = {"ok": True, "detail": v4_probes.PROBES[name]()}
        except Exception as exc:  # noqa: BLE001
            probe_results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    cells: list[dict] = []
    counts = {s: 0 for s in ("done", "code", "bounded", "todo", "author", "out", "failed")}
    for module in doc["modules"]:
        for level in LEVELS:
            cell = module["levels"][level]
            status = cell["status"]
            problems = _check_test_refs(cell)
            if status == "done":
                if not cell.get("probes"):
                    problems.append("done 未挂探针")
                for name in cell.get("probes", []):
                    r = probe_results.get(name)
                    if r is None:
                        problems.append(f"未知探针：{name}")
                    elif not r["ok"]:
                        problems.append(f"探针失败 {name}: {r['error']}")
            elif status == "code":
                if not cell.get("tests"):
                    problems.append("code 未挂 JVM 用例")
            elif status == "bounded":
                if not cell.get("missing"):
                    problems.append("bounded 未列 missing")
                if not (cell.get("probes") or cell.get("tests")):
                    problems.append("bounded 无证据")
                for name in cell.get("probes", []):
                    r = probe_results.get(name)
                    if r is None or not r["ok"]:
                        problems.append(f"探针失败 {name}: {(r or {}).get('error', '未知')}")
            elif status == "todo":
                pass
            elif status == "author":
                if not cell.get("author"):
                    problems.append("author 未写原因")
            elif status == "out":
                if not cell.get("out"):
                    problems.append("out 未写理由")

            verdict = status if not problems else "failed"
            counts[verdict] = counts.get(verdict, 0) + 1
            cells.append({
                "id": module["id"],
                "level": level,
                "status": status,
                "verdict": verdict,
                "text": cell["text"],
                "accept": cell["accept"],
                "probes": cell.get("probes", []),
                "tests": cell.get("tests", []),
                "missing": cell.get("missing", []),
                "problems": problems,
            })

    payload = {
        "schema": "nf-v4-acceptance/1",
        "source": str(MATRIX.relative_to(ROOT)).replace("\\", "/"),
        "probes": probe_results,
        "cells": cells,
        "summary": {
            "cells": len(cells),
            "done": counts["done"],
            "code": counts["code"],
            "bounded": counts["bounded"],
            "todo": counts["todo"],
            "author": counts["author"],
            "out": counts["out"],
            "failed": counts["failed"],
            "probe_count": len(probe_results),
            "failed_probes": [k for k, v in probe_results.items() if not v["ok"]],
        },
    }
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_bytes((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    lines = [
        "# v4 扩展册逐格状态（38 模块 × MVP/V1/V2）",
        "",
        "> 生成物：`python app/scripts/v4_acceptance.py`。矩阵见 `app/fixtures/v4/extensions.json`，",
        "> 行为探针见 `app/scripts/v4_probes.py`（真实 core）。手改本文件会被下一次生成覆盖。",
        "",
        f"> 汇总：114 格 = done {counts['done']} / code {counts['code']} / bounded {counts['bounded']}"
        f" / todo {counts['todo']} / author {counts['author']} / out {counts['out']} / failed {counts['failed']}；"
        f"探针 {len(probe_results)} 条，失败 {len(payload['summary']['failed_probes'])} 条。",
        "",
        "| 模块 | 级 | 状态 | 单元格 | 验收 | 证据 / 缺口 |",
        "|---|---|---|---|---|---|",
    ]
    for c in cells:
        evidence = ", ".join(c["probes"] or c["tests"]) or "—"
        if c["missing"]:
            evidence += "｜缺口：" + "；".join(c["missing"])
        if c["problems"]:
            evidence += "｜⚠ " + "；".join(c["problems"])
        lines.append(f"| {c['id']} | {c['level']} | {c['verdict']} | {c['text']} | {c['accept']} | {evidence} |")
    lines.append("")
    MD_OUT.write_bytes("\n".join(lines).encode("utf-8"))

    print(json.dumps({"schema": "nf-v4-acceptance/1", "summary": payload["summary"]}, ensure_ascii=False))
    return 0 if counts["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
