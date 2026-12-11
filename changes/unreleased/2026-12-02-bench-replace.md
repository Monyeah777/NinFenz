type: feat
note: 量出「替换重算」的核心下界：新增 `scripts/bench_replace.py`（随包真实图与规范，N 次取 p50/p95；默认预算 1000ms，超了 exit 1）——本机 graph-compile p50 11ms、plan-replace p50 10ms、合计 p50 22ms / p95 25ms。文档口径写明：这是**核心下界**，不含 App UI 与设备差异，端到端 ≤1s 仍须真机掐表。补 1 条用例（宽松 3s bbox 防"慢到离谱"的回归，实际数字随输出记录）
surface: scripts
