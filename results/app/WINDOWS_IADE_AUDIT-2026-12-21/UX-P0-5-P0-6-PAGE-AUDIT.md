# Windows IADE 逐页 H1 / 主 CTA / 状态面审计（2026-12-24）

> 生成脚本：\`results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/ux_states_page_audit.py\`；可复跑：\`python <script> --write\`。只读扫描 \`app/windows/src/NFStudio.App/Pages/*.xaml\`。

## 汇总

- 页面数：82
- 有 TitleTextBlockStyle / HeadingLevel=Level1 H1 的页面：82
- H1 含内部术语（V6-/nf-/digest/schema/next_action_id）的页面：0
- 有 AccentButtonStyle（主色主 CTA 候选）的页面：8
- 按钮数 >= 2 的页面：74；按钮总数：690
- 有 ProgressRing/加载命名锚点的页面：1；有 Empty*/State* 命名锚点的页面：10

## 逐页（H1 / 按钮数 / 主 CTA 候选 / 状态锚点）

| 页面 | H1（用户看到的标题） | 按钮数 | Accent 主 CTA 候选 | 空状态/加载命名锚点 | H1 含内部术语 |
|---|---|---:|---|---|---|
| AgentPage | Agent Plan Check | 2 | — | — |  |
| AiActionsPage | AI 动作：先预览，再确认，可撤销 | 13 | — | — |  |
| AiLedgerPage | AI 运行史料：每次 AI 运行都可追溯 | 8 | — | — |  |
| AiPage | Inline AI (optional) | 2 | — | — |  |
| AssemblyViewPage | 装配视图：一屏看全输入、做法、运行、产物与交付 | 9 | — | — |  |
| BackupPage | Backup | 2 | Create backup | — |  |
| BatchPage | Batch | 5 | — | — |  |
| BlocksPage | Blocks | 0 | — | — |  |
| BoardPage | Board | 5 | — | — |  |
| CandidatesPage | 候选区：AI 的改动先审后合 | 10 | — | — |  |
| CardPage | 长文转图文卡片：一卡一点，来源可追 | 8 | — | — |  |
| CcosPage | CCOS | 4 | — | — |  |
| ComboWorkbenchPage | 组合工作台：跨领域自由组合 | 22 | — | — |  |
| CommandPalettePage | Commands | 4 | — | — |  |
| ConsistencyPage | 形态间一致性检查：同一事实，各形态一致 | 8 | — | — |  |
| ConstraintPage | 约束包：可复用、可版本化的规则集合 | 9 | — | ToggleStateText |  |
| ContextPage | 上下文装配单：AI 当时看到了什么 | 12 | — | — |  |
| DatasetPage | 数据槽位：有约定的结构化输入 | 21 | — | — |  |
| DeliveryFormPage | 交付形态注册表：选择内容的交付样式 | 4 | — | — |  |
| DeliveryPage | Delivery | 1 | Create package | — |  |
| DiffPage | 产物对照：比较两次装配结果 | 9 | — | — |  |
| DomainPackWizardPage | 域包制作向导：从模板到本地安装 | 11 | — | StateText |  |
| EditorPage | Editor | 9 | — | — |  |
| EnvironmentPage | 环境指纹：记录并比较运行环境 | 7 | — | — |  |
| EvidenceGapPage | 证据缺口提示：没有来源的内容先待证 | 6 | — | GapStateText |  |
| ExportPage | Export | 6 | — | — |  |
| FormPreviewPage | 形态专用预览：导出前先看成品样子 | 5 | — | — |  |
| FormTemplatePage | 形态模板与样例库：选一个起点开始写 | 9 | — | — |  |
| HumanConfirmPage | 人工确认点：重要内容由具名的人确认 | 9 | — | — |  |
| IadePage | IADE | 29 | — | — |  |
| ImpactPage | 影响面分析：改动前先看会影响什么 | 8 | — | — |  |
| ImportPage | Import | 3 | — | — |  |
| IncrementalPage | Incremental | 1 | — | — |  |
| InductionPage | 样例反推向导：从样例反推做法 | 7 | — | — |  |
| InputLockPage | 输入指纹锁：记录并校验这次用了哪些输入 | 6 | — | — |  |
| LengthPage | 长度预算：实时查看用量与超限 | 7 | — | — |  |
| LibraryPage | Library | 1 | Refresh | EmptyState |  |
| LocalModelPage | 本地模型接入：断网也能运行 | 11 | — | — |  |
| MappingPage | 数据输入映射：把表格列对应到输入字段 | 9 | — | — |  |
| MergePage | Merge | 1 | Merge | — |  |
| MigrationPage | Migration | 2 | — | — |  |
| MyActionsPage | 我的动作：保存、复用、逐步执行 | 8 | — | — |  |
| NumberPage | 可复算数字：公式透明，结果可验 | 10 | — | — |  |
| ObjectModelerPage | 对象类型建模：定义字段，自动生成表单 | 18 | — | — |  |
| OfflineTaskPackagePage | 离线任务包：导出、带走、导回校验 | 12 | — | — |  |
| OrderDetailPage | 生产单详情 | 18 | — | ErrorState / LoadingState |  |
| OrdersPage | 生产单 | 13 | 新建生产单 | EmptyStateCta / EmptyStateExplain / EmptyStateGlyph / EmptyStatePanel / EmptyStateTitle |  |
| OutlinePage | Outline | 8 | — | — |  |
| PackageSourcePage | 离线包源：添加来源、安装与审计 | 9 | — | — |  |
| PackPage | Packs | 2 | — | — |  |
| PerformancePage | Performance | 1 | — | — |  |
| PointPage | 要点单元：一份要点，多处引用 | 7 | — | EditStatementBox / NewStatementBox / PreviewStateText |  |
| PortablePage | Portable | 3 | — | — |  |
| ProjectDetailPage | Project Detail | 1 | — | ErrorState |  |
| ProjectionPage | 同源多形投影：一次编辑，多处更新 | 7 | — | — |  |
| ProjectionSpecPage | 形态投影声明：用数据描述如何呈现 | 7 | — | — |  |
| ProtectionLockPage | 保护锁定：锁定受保护的内容与字段 | 7 | — | — |  |
| ProviderPage | 模型供应商与路由：按需选择可用方案 | 13 | — | — |  |
| QaPage | 长文转问答：每个回答都带来源 | 9 | — | — |  |
| ReaderPage | （无 Title H1） | 8 | — | — |  |
| ReadingSetPage | 最小读集：只读完成任务所需的材料 | 10 | — | — |  |
| RebuildPage | 重建验证：确认交付结果可重复 | 6 | — | — |  |
| RecipePage | Recipes | 14 | — | — |  |
| RecordingPage | 录制为做法：把操作变成可复用流程 | 12 | — | — |  |
| ReferenceImpactPage | 引用影响：谁在用这份内容 | 6 | — | — |  |
| ReflowPage | 回槽向导：从成稿反推做法 | 6 | — | — |  |
| RegressionPage | 样例回归集：改完之后逐例验证 | 9 | — | — |  |
| ReviewPage | Review | 2 | — | — |  |
| SearchPage | Search | 0 | — | EmptyState |  |
| SecurityPage | Security | 3 | — | — |  |
| SettingsPage | Settings | 3 | Apply AI settings | — |  |
| SharePage | Share | 4 | — | — |  |
| SlotTasksPage | 槽位任务：给每个位置一份可验收的输出 | 9 | — | — |  |
| StalePage | 数据陈旧标记：哪些内容需要更新 | 7 | — | — |  |
| StartPage | 按交付形态起步 | 10 | — | StateIdBox |  |
| StylePage | Style | 5 | — | — |  |
| TaskCenterPage | 任务中心：所有长任务一处查看 | 11 | — | — |  |
| TranslatePage | Translate (optional) | 5 | — | — |  |
| ValidationPage | Validation | 5 | — | — |  |
| VariablesPage | 可变项：声明、冻结、刷新 | 8 | — | — |  |
| WorkbenchPage | IADE · 工作台 | 81 | 保存块 / 装配并校验 / 执行 | — |  |
| WorkspaceBundlePage | 工作区便携包：换台机器也能继续 | 8 | — | — |  |

## 待办口径

- 本审计只记录现状，不改任何页面。第一批修正在 SUBAGENT-UX-STATES-REPORT.md 列明。
- H1 用户语言规则：不含 V6-xx / nf-* / digest / schema / next-action-id（UX review §4.2）。
- 每页只允许 1 个主色实心主 CTA；其余用 Secondary/Ghost。
