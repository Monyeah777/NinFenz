#!/usr/bin/env python3
"""v5 元能力册验收：跑 60 格矩阵 + 10 条行为探针，产出可复跑 JSON/表。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v5-元能力册-2026-12-02.md`。
矩阵：`app/fixtures/v5/meta.json`；探针：`app/scripts/v5_probes.py`（真实 core）。
本脚本不跑 Gradle：`code` 格只校验 JVM 用例存在，由门禁 :app:testDebugUnitTest 跑；
`author` 只登记「需真机/作者」，不因命令绿就改状态。

跑：python app/scripts/v5_acceptance.py
输出：results/app/V5_ACCEPTANCE.json、results/app/V5_META.md
退出码：0 = 无 todo/failed 且所有 done/code/bounded 证据齐；1 = 有失败；2 = 用法/IO。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MATRIX = ROOT / "app" / "fixtures" / "v5" / "meta.json"
JSON_OUT = ROOT / "results" / "app" / "V5_ACCEPTANCE.json"
MD_OUT = ROOT / "results" / "app" / "V5_META.md"
sys.path.insert(0, str(ROOT / "app" / "scripts"))

import v5_probes  # noqa: E402

STATUSES = ("done", "code", "bounded", "todo", "author", "out", "failed")


def _check_refs(cell: dict) -> list[str]:
    problems: list[str] = []
    for ref in cell.get("tests", []):
        path_part, _, test_name = ref.partition("::")
        path = ROOT / path_part
        if not path.is_file():
            problems.append(f"用例文件不存在：{path_part}")
            continue
        if test_name and test_name not in path.read_text(encoding="utf-8"):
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
    cells = doc.get("cells") or []
    if not cells:
        print("矩阵没有 cells", file=sys.stderr)
        return 2

    names = sorted({n for c in cells for n in c["cell"].get("probes", [])})
    probe_results: dict[str, dict] = {}
    for name in names:
        fn = v5_probes.PROBES.get(name)
        if fn is None:
            probe_results[name] = {"ok": False, "error": "未知探针"}
            continue
        try:
            probe_results[name] = {"ok": True, "detail": fn()}
        except Exception as exc:  # noqa: BLE001
            probe_results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    counts = {s: 0 for s in STATUSES}
    problems: list[dict] = []
    for row in cells:
        cell = row["cell"]
        status = cell.get("status", "todo")
        counts[status] = counts.get(status, 0) + 1
        ref_problems = _check_refs(cell)
        if status == "done":
            if not cell.get("probes"):
                ref_problems.append("done 未挂探针")
            for name in cell.get("probes", []):
                result = probe_results.get(name)
                if not result or not result.get("ok"):
                    ref_problems.append(f"探针失败 {name}: {(result or {}).get('error', '未知')}")
        elif status == "code":
            if not cell.get("tests"):
                ref_problems.append("code 未挂 JVM 用例")
        elif status == "bounded":
            if not cell.get("missing"):
                ref_problems.append("bounded 未列 missing")
            if not (cell.get("probes") or cell.get("tests")):
                ref_problems.append("bounded 无证据")
            for name in cell.get("probes", []):
                result = probe_results.get(name)
                if not result or not result.get("ok"):
                    ref_problems.append(f"探针失败 {name}: {(result or {}).get('error', '未知')}")
        elif status == "author":
            if not cell.get("author"):
                ref_problems.append("author 未写原因")
        elif status == "todo":
            pass
        elif status == "out":
            if not cell.get("out"):
                ref_problems.append("out 未写理由")
        else:
            ref_problems.append(f"未知状态：{status}")
        if ref_problems:
            problems.append({"id": row["id"], "title": row["title"], "level": row["level"], "problems": ref_problems})

    summary = {
        "cells": len(cells),
        **{s: counts.get(s, 0) for s in STATUSES},
        "probe_count": len(names),
        "failed_probes": sorted(n for n, r in probe_results.items() if not r.get("ok")),
        "problem_cells": len(problems),
    }
    result = {
        "schema": "nf-v5-acceptance/1",
        "source": doc.get("source"),
        "probes": {n: r for n, r in sorted(probe_results.items())},
        "cells": cells,
        "problems": problems,
        "summary": summary,
    }
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    lines = [
        "# v5 元能力册逐格状态（10 元功能 × 6 面）",
        "",
        "> 生成物：`python app/scripts/v5_acceptance.py`。矩阵见 `app/fixtures/v5/meta.json`，",
        "> 行为探针见 `app/scripts/v5_probes.py`（真实 core）。手改本文件会被下一次生成覆盖。",
        "",
        f"> 汇总：{len(cells)} 格 = "
        + " / ".join(f"{s} {counts.get(s, 0)}" for s in STATUSES)
        + f"；探针 {len(names)} 条，失败 {len(summary['failed_probes'])} 条；问题格 {len(problems)}。",
        "",
        "| 元功能 | 面 | 状态 | 能力 | 验收 | 证据 / 缺口 |",
        "|---|---|---|---|---|---|",
    ]
    for row in cells:
        cell = row["cell"]
        evidence = ", ".join(cell.get("probes", []) + cell.get("tests", [])) or (cell.get("missing") or "-")
        accept = str(cell.get("accept") or "").replace("|", "/")
        lines.append(
            f"| {row['title']} | {row['level']} | {cell.get('status')} | {cell.get('text')} | {accept} | {evidence} |"
        )
    if problems:
        lines += ["", "## 问题格", ""]
        for problem in problems:
            lines.append(f"- {problem['title']} / {problem['level']}: {'；'.join(problem['problems'])}")
    MD_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    print(f"cells={len(cells)} " + " ".join(f"{s}={counts.get(s, 0)}" for s in STATUSES)
          + f" probes={len(names)} failed_probes={len(summary['failed_probes'])} problems={len(problems)}")
    for name, res in sorted(probe_results.items()):
        if not res.get("ok"):
            print(f"  probe {name}: {res.get('error')}")
    for problem in problems[:20]:
        print(f"  {problem['title']}/{problem['level']}: {'；'.join(problem['problems'])}")
    exit_code = 0 if (counts.get("todo", 0) == 0 and not problems and not summary["failed_probes"]) else 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
