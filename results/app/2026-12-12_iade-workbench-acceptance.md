# IADE 统一工作台 W0–W7 验收矩阵（2026-12-12）

> 状态：进行中。只记录已跑过的证据；未跑/未完成不写成 PASS。
> 产品定位：P15 IDE+ADE 统一工作台。

| 阶段 | 验收项 | 状态 | 证据 / 缺口 |
|---|---|---|---|
| W0 | 3 预设、4 卡形态、agent/ADE、断点、token 规格 | DONE（待作者视觉确认） | `NF-SUPER-DESIGN-SPEC-2026-12-12.md` |
| W1 | 三车道壳、Studio 首启、布局保存/恢复、深浅主题 | CODE + SMOKE | `WorkbenchPage`；App.Core smoke 布局 clamp/roundtrip |
| W2 | `workbench-graph`、正式 nf-module 对象带 | CODE + CORE TEST | core test `workbench_graph_projects...` |
| W3 | plan/2 → assemble → L0 → md 交付 | CODE + CORE TEST | `workbench-assemble-v2`；`workbench_v2_emits_plan2_and_assembles` |
| W4 | claims CRUD、证据层、三源、引用 | CODE + CORE TEST | claims/graph test；三源 demo；block 级 `[^block]` + 脚注 |
| W5 | 四级策略、免责、只读/报告写路径 | CODE + CORE TEST | `nf-agent-policy/1`、`agent-policy-resolve`、`agent-report-v2`；2 策略测试 + 报告测试 |
| W6 | ADE 图/任务/diff/apply/rollback | DONE（功能） | block/claim/artifact/code/dataset；三车道浮出/停靠；`nf-artifact-*` schemas；code 用通用编辑器 |
| W7 | Android 独立 UI、本地装配、同步 | DONE（独立 UI） | 自适应六页签 Workbench；Android 2037 tests；本地装配/交付/sync；非桌面式三车道 |

## P2 UI 点验（2026-12-13）

- 搜索分页：1-20 / 21-40 / 41-60（已到末页）PASS。
- 修复工作区：删除块缓存后 `rebuilt_blocks=1`，状态可见 PASS。
- 资产导出：默认目录落盘，`nf-iade-asset/1` manifest + `content.md` 校验 PASS。
- 复跑：`pwsh -File scripts/verify_p2_iade.ps1`。
- 明细：`results/app/2026-12-12_iade-p2-check.md`。
- 边界：文件夹选择器自动化仍不可用，资产导出走默认目录。

## 已跑命令

```text
VS MSBuild NFStudio.App Debug AnyCPU → 0 error
cargo test --offline → 全部通过（含 ops_quick/ops_capability/iade）
python -m pytest test_schema_valid.py test_schema_negative.py → 581 passed
dotnet run NFStudio.App.Core.Tests → PASS: layout clamp/roundtrip + agent policy
Android :app:testDebugUnitTest --offline --no-daemon → 2037 / 0 failed / 4 skipped
```

## 未完成/未验

- WinUI 全量 UIA smoke 在复杂 UI 下仍会超时；`--core` 覆盖 W1–W5，minimal 覆盖发布目录。
- 四卡形态已有独立布局面板，但不是四套完整交互模板。
- 三车道浮出已可操作；左/右仍只读，中车道可编辑同步。
- ADE code 用通用文本编辑，无语言级测试。
- Agent 只有报告写路径，不是通用自主执行。
- Android 是自适应六页签工作台，不是桌面式三车道；ADE apply/rollback 在桌面。
- `nf conformance` 27/27，但批准记录失效，待作者批准（治理项，不影响功能）。
