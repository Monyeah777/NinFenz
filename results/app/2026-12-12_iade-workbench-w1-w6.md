# IADE 统一工作台 W1–W6 实现记录（2026-12-12）

> 本件记录 Windows 原生统一工作台已落地的能力与未完成项；不是“完整 IADE”宣称。
> 产品定位：P15 IDE+ADE 统一工作台。

## 已落地

- W1：`WorkbenchPage` 三车道壳、Studio/Simple/ADE 预设、布局保存/恢复、深浅主题、断点宽度。
- W2：core `workbench-graph` 只读投影；可载入真实 `nf-module/1` 文件，对象带/四形态显示；Agent 报告使用当前载入模块。三类模块来源结构（正式/文档结构；临时圈选待接）。
- W3：`draft-create → workbench-assemble-v2 → plan/2 → assemble → validate L0 → 导出 md/docx/zip/json` 已接入；PlanList/ResultBox。
- W4：`iade-claim-*` CRUD、claims.json、claim 图节点/`derived_from`、证据层开关、三源 demo（PDF+MD+HTML 各 1 标注/claim）。
- W5：四级权限档 Safe/Balanced/Power/Custom、免责声明、审计档、只读 agent 计划/执行；新增 `agent-report-v2`：按策略装配报告；`agent-plan-execute` 在显式 grant 下允许 `assemble`/`export` 两个写工具；WinUI 新增“Agent 导出结果”使用该路径。core 新增 `nf-agent-policy/1` 与 `agent-policy-resolve`，危险档无免责回退 Safe。
- W6：ADE 图列表、`nf-artifact-task/1` 任务、`nf-artifact-patch/1` 块替换、apply/rollback（block + claim + artifact/code/dataset 节点）；对象带/卡片/括号带/层叠块四形态独立布局面板（同一数据轻量呈现）。

## P2 UI 点验

- 2026-12-13：core full / App.Core smoke / Android 2037 回归通过；搜索分页 1-20/21-40/41-60（末页）、修复 `rebuilt_blocks=1`、默认目录资产导出 + 验证 manifest 全部 PASS；最近 manifest 跨启动记住。
- 复跑：`pwsh -File scripts/verify_p2_iade.ps1`。
- 明细：`results/app/2026-12-12_iade-p2-check.md`。

## 验证

```text
Windows publish → .nf-logs/workbench-publish2：75 文件 / 52.5 MB（框架依赖绿色目录）；启动 PASS（NF Studio 窗口存活）；发布目录 minimal UIA → IADE · Studio PASS
```

```text
VS MSBuild NFStudio.App.csproj Debug AnyCPU → 0 error
cargo test --offline --test iade workbench_graph → 1 passed
python -m pytest app/tests/test_schema_valid.py app/tests/test_schema_negative.py → 581 passed
Android :app:testDebugUnitTest --offline --no-daemon → 2037 tests / 0 failures / 4 skipped
WorkbenchSmoke --core（启动/预设/正式模块/claim/证据/Agent/plan2/L0）→ PASS；App.Core smoke（布局 clamp/roundtrip + Agent 策略）→ PASS；Agent 报告由 core 单测 `agent_report_respects_read_only_policy` 覆盖；加入 ADE/卡形态后 WinUI UIA provider 出现超时，最新全量 smoke 未记 PASS；Android 单测已复跑：2037 / 0 failed / 4 skipped
```

## 未完成 / 不能宣称

- W3 已产出 `nf-assembly-plan/2`（workbench-assemble-v2），接入 `assemble-run` 检查点与恢复/回滚；交付支持 md/docx/zip/json；docx 把 `[^id]` 转 Word 原生 footnote；office_render 实测正文上标 1、页脚显示“1 Q3 财报，第 4 页”；三源 fixture → claim → v2 → docx 有端到端测试；UI 引用已收敛 core claims，未定位 claim 状态可见；重复 claim 会引用不同出现位置。
- W4 三源合并装配；claim 记录 `span` + `sentence_span` + `sentence`，引用优先插在句末，无句 span 退回文本命中，并生成脚注表。
- W5 已有 `agent-report-v2` 与显式 grant 写路径，并新增通用步骤编排（工具 + JSON 参数 + 计划/执行）。
- W6 四形态已有独立布局面板，正式模块可拖入 Agent 车道；先确认，再按策略生成模块报告；三车道都支持实时浮出/停靠；三车道浮出都可操作：左可切换文档、中可编辑同步、右可生成计划/报告；ADE 支持 block/claim/artifact/code/dataset，并绑定图摘要，图变化后任务 stale 拒绝 apply；code/artifact 选中后载入通用编辑器。
- W7 Android 独立 UI：≥1200dp 三车道（资料/装配/右侧 Agent/ADE/交付/同步），≥840dp 导航栏，窄屏页签；ADE 本地 apply/rollback。macOS 按需。
- 未做目标机 Windows App Runtime 验证、正式截图矩阵、P2 剩余 UI 点验。

## 下一步

1. W6 浮动面板改为可编辑/双向联动；
2. `assemble-run` 检查点模式接 UI；
3. 三源报告 claim 语义级引用；
4. CCOS 外部后端/通用自主执行；
5. Android 桌面式三车道适配。


## 0.4 深化（2026-12-13）

- 四卡形态：对象带/卡片/括号带/层叠块均有载入/编辑/拖给 agent/状态，可独立交互。
- 布局：全局/项目/任务作用域；四卡舒适/紧凑密度并持久化；
- ADE：顶栏常驻任务/应用/回滚（Alt+T/A/Z 访问键）、多步任务计划/顺序应用、多级回滚栈、task/patch trace 落盘；code 语言标签、行号、RichEditBox 编辑器内高亮、行号随编辑滚动、JSON/括号检查、格式化、通用编辑 + apply/rollback；patch 行级 diff；diff/检查抽成 `WorkbenchCodeOps` 并有测试。
- Agent：通用步骤编排、自动编排、单步执行/取消/继续、计划落盘/恢复/启动自动恢复、步骤移除/重试；写工具受 grant 限制；CCOS 派单/导入接右车道。
- claims：`span` + `sentence_span` + `sentence`，引用优先句末；搜索命中高亮、标题/正文过滤、标题排序、命中定位正文、搜索历史/清空/单条删除、回车搜索、控件分行、清空查询；claim 可填多个证据 block。
- Android：≥1200dp 三车道；ADE 本地 apply/rollback、批量替换 patch、行级 diff，block graph/task/patch JSON，图边添加/去重/撤销/落盘，图节点/边画布，两点连边/拖拽连边，多选节点批量 patch；`replaceText`/图边单测覆盖；病理预算 5s 吸收 CI 抖动。
- 验证：`pwsh -File scripts/verify_workbench_full.ps1` PASS（core + Agent 编排 + P2 + minimal）；Android 2037 tests；发布目录 `workbench-publish51` minimal PASS；真实 PDF 已支持 ASCII85/Flate + ToUnicode CMap，并按句切块；中文/英文真实 PDF 均可读。core full + schema 581 + Android 2037 + App.Core code ops 全通过。
