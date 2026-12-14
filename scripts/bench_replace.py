#!/usr/bin/env python3
# nf-io: inputs=app/android/app/src/main/assets/creator-pack outputs=-
"""量「替换重算」的核心耗时（C3 验收里 `≤1s` 的那一段）。

量什么 / 不量什么
-----------------
- **量**：`graph-compile`（替换后的重编译）+ `plan-replace`（三方合并）这两步的核心耗时，
  用随包 creator-pack 的真实图与规范，跑 N 次取 p50/p95。
- **不量**：App UI 状态更新、文件 IO、设备 CPU 差异——这些只能在真机上看。
  所以这里的数字是**下界**：核心都很慢的话，端到端一定更慢；核心很快不代表端到端达标。

用法：
    python scripts/bench_replace.py --runs 20
    python scripts/bench_replace.py --runs 20 --json
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "app" / "core" / "target" / "release" / "nf-app-core.exe"
PACK = ROOT / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"
BUDGET_MS = 1000


def _call(op: str, req: dict) -> tuple[dict, float]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [str(CORE), op, "--in", "-"],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        timeout=120,
        check=False,
    )
    ms = (time.perf_counter() - t0) * 1000
    return json.loads(proc.stdout.decode("utf-8")), ms


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))]


def run(runs: int) -> dict:
    if not CORE.is_file():
        raise SystemExit(f"核心不存在：{CORE}（修复指引：先 cd app/core && cargo build --release）")
    graph = json.loads((PACK / "pipeline" / "main.nfg.json").read_text(encoding="utf-8"))
    spec = json.loads((PACK / "spec" / "main.nfspec.json").read_text(encoding="utf-8"))

    plan, _ = _call("graph-compile", {"graph": graph, "spec": spec})
    if plan.get("exit") != 0:
        raise SystemExit(f"初始编译失败：{plan.get('error')}（修复指引：核对随包图与规范是否被改坏）")
    swapped = json.loads(json.dumps(graph))
    for node in swapped["nodes"]:
        if node.get("kind") == "module":
            node["module_ref"] = {"id": "mod-brief", "version": "1.0.0"}
            break
    new_plan, _ = _call("graph-compile", {"graph": swapped, "spec": spec})
    if new_plan.get("exit") != 0:
        raise SystemExit(f"替换后编译失败：{new_plan.get('error')}（修复指引：确认 mod-brief 在随包 modules/ 里）")

    compiles: list[float] = []
    replaces: list[float] = []
    totals: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        c, ms_c = _call("graph-compile", {"graph": swapped, "spec": spec})
        r, ms_r = _call("plan-replace", {"old": plan["result"], "new": c["result"]})
        totals.append((time.perf_counter() - t0) * 1000)
        compiles.append(ms_c)
        replaces.append(ms_r)
        if c.get("exit") != 0 or r.get("exit") != 0:
            raise SystemExit(f"第 {len(totals)} 次失败：{c.get('error') or r.get('error')}（修复指引：单次复跑该 op 看具体错误码）")

    return {
        "runs": runs,
        "budget_ms": BUDGET_MS,
        "compile_ms": {"p50": round(_pct(compiles, 0.5), 1), "p95": round(_pct(compiles, 0.95), 1)},
        "replace_ms": {"p50": round(_pct(replaces, 0.5), 1), "p95": round(_pct(replaces, 0.95), 1)},
        "total_ms": {
            "p50": round(_pct(totals, 0.5), 1),
            "p95": round(_pct(totals, 0.95), 1),
            "max": round(max(totals), 1),
        },
        "within_budget": _pct(totals, 0.95) <= BUDGET_MS,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 不支持的流没有 reconfigure ⇒ 保持原编码
            pass
    ap = argparse.ArgumentParser(description="量替换重算的核心耗时（下界，不含 App UI/设备）")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.runs < 1:
        print("--runs 必须 ≥1", file=sys.stderr)
        return 2
    result = run(args.runs)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if result["within_budget"] else 1
    print("替换重算（核心侧，%d 次）" % result["runs"])
    print("  graph-compile  p50 %sms · p95 %sms" % (result["compile_ms"]["p50"], result["compile_ms"]["p95"]))
    print("  plan-replace   p50 %sms · p95 %sms" % (result["replace_ms"]["p50"], result["replace_ms"]["p95"]))
    print("  合计           p50 %sms · p95 %sms · max %sms（预算 %dms）"
          % (result["total_ms"]["p50"], result["total_ms"]["p95"], result["total_ms"]["max"], result["budget_ms"]))
    print("  说明：这是**核心下界**，不含 App UI 与设备差异；端到端仍需真机计时。")
    return 0 if result["within_budget"] else 1


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
