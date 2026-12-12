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
| W6 | ADE 图/任务/diff/apply/rollback | PARTIAL | block/claim/artifact/code/dataset 节点；`nf-artifact-*` schemas；缺完整浮动/停靠、语言级 code 编辑 |
| W7 | Android 独立 UI、本地装配、同步 | PARTIAL | 五页签 Workbench；Android 2037 tests；本地装配/交付/sync 已有；非桌面式三车道 |

## 已跑命令

```text
VS MSBuild NFStudio.App Debug AnyCPU → 0 error
cargo test --offline → 全部通过（含 ops_quick/ops_capability/iade）
python -m pytest test_schema_valid.py test_schema_negative.py → 581 passed
dotnet run NFStudio.App.Core.Tests → PASS: layout clamp/roundtrip + agent policy
Android :app:testDebugUnitTest --offline --no-daemon → 2037 / 0 failed / 4 skipped
```

## 未完成/未验

- WinUI 全量 UIA smoke 在复杂 UI 下会超时；W1–W5 早前 PASS，加入 ADE/卡形态后未记全量 PASS。
- 四卡形态是基础样式切换，不是四套完整模板。
- 浮动/停靠只有实时只读浮出，没有完整 dock/双向联动。
- ADE code 用通用文本编辑，无语言级测试。
- Agent 只有报告写路径，不是通用自主执行。
- Android 是五页签工作台，不是桌面式三车道同视图；ADE apply/rollback 在桌面。
- `nf conformance` 27/27，但批准记录失效，待作者批准。
