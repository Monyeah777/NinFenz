# Windows IADE 逐页 H1 / 主 CTA / 状态面审计（2026-12-26 复跑）

> 生成脚本：\`results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/ux_states_page_audit.py\`；可复跑：\`python <script> --write\`。只读扫描 \`app/windows/src/NFStudio.App/Pages/*.xaml\`。

## 汇总

- 页面数：82
- 有 TitleTextBlockStyle / HeadingLevel=Level1 H1 的页面：82
- H1 含内部术语（V6-/nf-/digest/schema/next_action_id）的页面：0
- 有 AccentButtonStyle（主色主 CTA 候选）的页面：82
- 按钮数 >= 2 的页面：74；按钮总数：693
- 有 ProgressRing/加载命名锚点的页面：1；有 Empty*/State* 命名锚点的页面：17

## 逐页（H1 / 按钮数 / 主 CTA 候选 / 状态锚点）

| 页面 | H1（用户看到的标题） | 按钮数 | Accent 主 CTA 候选 | 空状态/加载命名锚点 | H1 含内部术语 |
|---|---|---:|---|---|---|
| AgentPage | Agent Plan Check | 2 | Check plan | — |  |
| AiActionsPage | AI 动作：先预览，再确认，可撤销 | 13 | preview（不写目标） | — |  |
| AiLedgerPage | AI 运行史料：每次 AI 运行都可追溯 | 8 | 追加史料（写 op） | — |  |
| AiPage | Inline AI (optional) | 2 | Generate | — |  |
| AssemblyViewPage | 装配视图：一屏看全输入、做法、运行、产物与交付 | 9 | 加载装配链（只读） | — |  |
| BackupPage | Backup | 2 | Create backup | — |  |
| BatchPage | Batch | 5 | Run folder batch… | — |  |
| BlocksPage | Blocks | 1 | — | — |  |
| BoardPage | Board | 5 | Queue job | — |  |
| CandidatesPage | 候选区：AI 的改动先审后合 | 10 | 提交到候选区（不改目标） | — |  |
| CardPage | 长文转图文卡片：一卡一点，来源可追 | 8 | _刷新列表（只读） | — |  |
| CcosPage | CCOS | 4 | Build CCOS task | — |  |
| ComboWorkbenchPage | 组合工作台：跨领域自由组合 | 22 | 只读试算并集/去重/用量/缺口 | — |  |
| CommandPalettePage | Commands | 4 | Compose plan | — |  |
| ConsistencyPage | 形态间一致性检查：同一事实，各形态一致 | 8 | 运行检查（_只读 check） | — |  |
| ConstraintPage | 约束包：可复用、可版本化的规则集合 | 9 | 检测文本 | ErrorState / ToggleStateText / ViolationsEmptyState |  |
| ContextPage | 上下文装配单：AI 当时看到了什么 | 12 | 装配并保存清单 | — |  |
| DatasetPage | 数据槽位：有约定的结构化输入 | 21 | 导入并保存数据集（需确认） | — |  |
| DeliveryFormPage | 交付形态注册表：选择内容的交付样式 | 4 | _校验交付（只读，可重复） | — |  |
| DeliveryPage | Delivery | 1 | Create package | — |  |
| DiffPage | 产物对照：比较两次装配结果 | 9 | 比较（只读） | — |  |
| DomainPackWizardPage | 域包制作向导：从模板到本地安装 | 11 | 生成完整草案（protocol/modules/pipelines/assets/samples/README） | DraftsState / StateText |  |
| EditorPage | 编辑 | 10 | 装配 | — |  |
| EnvironmentPage | 环境指纹：记录并比较运行环境 | 7 | 采集环境指纹（只读） | — |  |
| EvidenceGapPage | 证据缺口提示：没有来源的内容先待证 | 6 | audit 审计缺口（只读） | GapStateText |  |
| ExportPage | 导出 | 6 | 导出 | — |  |
| FormPreviewPage | 形态专用预览：导出前先看成品样子 | 5 | 生成形态专用预览（只读） | — |  |
| FormTemplatePage | 形态模板与样例库：选一个起点开始写 | 9 | 以此形态开一单 | — |  |
| HumanConfirmPage | 人工确认点：重要内容由具名的人确认 | 9 | confirm 单条确认 | — |  |
| IadePage | IADE | 29 | 在统一工作台打开 | — |  |
| ImpactPage | 影响面分析：改动前先看会影响什么 | 8 | 预演影响面（只读） | — |  |
| ImportPage | Import | 3 | Import | — |  |
| IncrementalPage | Incremental | 1 | Compare | — |  |
| InductionPage | 样例反推向导：从样例反推做法 | 7 | 载入样张并生成候选（start） | ErrorState / IssuesEmptyState |  |
| InputLockPage | 输入指纹锁：记录并校验这次用了哪些输入 | 6 | 构建输入指纹锁（只读） | DiffEmptyState / DiffErrorState / EntriesEmptyState / ErrorState |  |
| LengthPage | 长度预算：实时查看用量与超限 | 7 | 加载模板预算（只读） | — |  |
| LibraryPage | Library | 1 | Refresh | EmptyState |  |
| LocalModelPage | 本地模型接入：断网也能运行 | 11 | 保存本地配置（写 op） | — |  |
| MappingPage | 数据输入映射：把表格列对应到输入字段 | 9 | 应用并导入（需确认） | — |  |
| MergePage | Merge | 1 | Merge | — |  |
| MigrationPage | Migration | 2 | Plan | — |  |
| MyActionsPage | 我的动作：保存、复用、逐步执行 | 8 | 运行我的动作（逐步骤结果） | — |  |
| NumberPage | 可复算数字：公式透明，结果可验 | 10 | 重算预览（只读） | — |  |
| ObjectModelerPage | 对象类型建模：定义字段，自动生成表单 | 18 | 新建实例（自动表单） | — |  |
| OfflineTaskPackagePage | 离线任务包：导出、带走、导回校验 | 12 | 导出 zip（写 op） | — |  |
| OrderDetailPage | 生产单详情 | 18 | — | ErrorState / LoadingState |  |
| OrdersPage | 生产单 | 13 | 新建生产单 | EmptyStateCta / EmptyStateExplain / EmptyStateGlyph / EmptyStatePanel / EmptyStateTitle |  |
| OutlinePage | Outline | 8 | Generate section | — |  |
| PackageSourcePage | 离线包源：添加来源、安装与审计 | 9 | 安装（需确认） | — |  |
| PackPage | Packs | 2 | Install Pack… | — |  |
| PerformancePage | Performance | 1 | Measure P0 | — |  |
| PointPage | 要点单元：一份要点，多处引用 | 7 | 新建要点（写；需勾选确认） | EditStatementBox / NewStatementBox / PreviewStateText |  |
| PortablePage | Portable | 3 | Export | — |  |
| ProjectDetailPage | Project Detail | 1 | Review | ErrorState |  |
| ProjectionPage | 同源多形投影：一次编辑，多处更新 | 7 | _重投影受影响 | — |  |
| ProjectionSpecPage | 形态投影声明：用数据描述如何呈现 | 7 | _应用声明（写 graph） | — |  |
| ProtectionLockPage | 保护锁定：锁定受保护的内容与字段 | 7 | 创建保护锁（写 op） | — |  |
| ProviderPage | 模型供应商与路由：按需选择可用方案 | 13 | 计算路由（列出全部候选） | — |  |
| QaPage | 长文转问答：每个回答都带来源 | 9 | _确认该条（--confirm） | — |  |
| ReaderPage | （无 Title H1） | 8 | Print… | — |  |
| ReadingSetPage | 最小读集：只读完成任务所需的材料 | 10 | build 生成读集（只读） | — |  |
| RebuildPage | 重建验证：确认交付结果可重复 | 6 | 一键重建验证（只读） | EntriesEmptyState / ErrorState |  |
| RecipePage | Recipes | 14 | 看做法卡 | — |  |
| RecordingPage | 录制为做法：把操作变成可复用流程 | 12 | 开始录制（start） | — |  |
| ReferenceImpactPage | 引用影响：谁在用这份内容 | 6 | 谁在用（只读） | — |  |
| ReflowPage | 回槽向导：从成稿反推做法 | 6 | 载入交付物（start） | ErrorState / IssuesEmptyState |  |
| RegressionPage | 样例回归集：改完之后逐例验证 | 9 | 运行样例回归（只读） | CasesEmptyState / ErrorState |  |
| ReviewPage | Review | 2 | Approve | — |  |
| SearchPage | Search | 1 | — | EmptyState |  |
| SecurityPage | Security | 3 | Scan | — |  |
| SettingsPage | Settings | 3 | Apply AI settings | — |  |
| SharePage | Share | 4 | Copy Markdown | — |  |
| SlotTasksPage | 槽位任务：给每个位置一份可验收的输出 | 9 | 保存任务合同 | ErrorState / IssuesEmptyState |  |
| StalePage | 数据陈旧标记：哪些内容需要更新 | 7 | 检查数据陈旧（只读） | AllFreshState / ErrorState / ReportsEmptyState |  |
| StartPage | 按交付形态起步 | 10 | 选这个形态 → | ErrorState / SampleEmptyState / StateIdBox / TemplateEmptyState |  |
| StylePage | Style | 5 | Apply | — |  |
| TaskCenterPage | 任务中心：所有长任务一处查看 | 11 | 运行 / 继续（写 op） | — |  |
| TranslatePage | Translate (optional) | 5 | Translate current body | — |  |
| ValidationPage | Validation | 5 | Validate project | — |  |
| VariablesPage | 可变项：声明、冻结、刷新 | 8 | 解析当前变量（只读） | — |  |
| WorkbenchPage | IADE · 工作台 | 81 | 装配并校验 | — |  |
| WorkspaceBundlePage | 工作区便携包：换台机器也能继续 | 8 | 导出 zip（写 op） | — |  |

## 待办口径

- 本审计只记录现状，不改任何页面。第一批修正在 SUBAGENT-UX-STATES-REPORT.md 列明。
- H1 用户语言规则：不含 V6-xx / nf-* / digest / schema / next-action-id（UX review §4.2）。
- 每页只允许 1 个主色实心主 CTA；其余用 Secondary/Ghost。
