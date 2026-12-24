# UX P0-1 · 用户可见内部术语清理报告（2026-12-24）

- Timeline: tree=tree-9feff3696d8fd064, tasks=ux-p0-1（ux-terms）
- 工作区：`D:\NinFenz`（共享工作区，无 commit）。
- 结论：H1/标题读屏名/按钮/复选项/纯字面 StatusText/两个空态字面量的内部术语已清理；新增静态设计门锁住这些面并给剩余证据面设棘轮；构建与相关门通过。

## 做了什么

### 1. 扫描口径与基线（修前）

术语正则：`V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id`（忽略大小写，含 NF-XX 错误码）。

- `Pages/*.xaml` 可见属性（Text/Content/Header/PlaceholderText/ToolTip）含术语 209 条：H1（TitleTextBlockStyle / HeadingLevel=Level1）47 条、Button Content 10 条、CheckBox Content 2 条、其余正文/Hint 150 条。
- 标题/按钮的 `AutomationProperties.Name` 含术语 18 条：14 个 H1 标题 + 4 个按钮（例如 `刷新装配视图：外部变更后获得新 view_digest`）。
- `Pages/*.xaml.cs` 的 `*StatusText.Text = ...` 赋值含术语 75 条：25 条纯字面量提示 + 50 条带动态证据拼接。另有 2 条空态/空预览字面量（`SchemaPreviewText`、`SelectedFormText`）与 1 条复选项引导语（`ack 前请先勾选…`）。
- i18n 现状：Pages 的静态文本全部走 `x:Uid`（1893 个元素 / 1939 个静态文本属性），zh-CN 资源必须与 XAML 逐字一致、en-US 必须非空且译文不含 CJK。

### 2. 本批改写（用户语言；证据仍留在系统里）

- **47 个 H1 标题**：去掉 V6 编号、`nf-*` 协议名和 `digest/schema` 规格堆叠，改成短句任务语言，zh-CN 与 en-US 同时重写。例：
  - `装配视图（V6-62 · nf-assembly-view/1）：一个屏看全一条链 — 输入槽 → 做法 → 运行 → 产物 → 交付` → `装配视图：一屏看全输入、做法、运行、产物与交付`。
  - `AI 动作 = 类型化操作（V6-47 · nf-ai-action/1 …）` → `AI 动作：先预览，再确认，可撤销`。
- **14 个 H1 的 `AutomationProperties.Name`** 同步改为同一句用户语言（读屏不再念 V6/协议/字段清单）。
- **10 个按钮 Content**：例 `按当前 digest 刷新` → `刷新装配视图`；`展开可满足性预检（V6-05）` → `展开可满足性预检`；`保存 statement（if_match_digest；写）` → `保存要点陈述（写入）`；`展开「从目标倒推」(V6-06)` → `展开「从目标倒推」`。
- **4 个按钮的 `AutomationProperties.Name`** 同步用户语言。
- **2 个复选项 Content**：ComboWorkbench 的 soft-ack 选项改为 `我已知悉该提示的风险并显式确认（严重问题不能跳过）`；Recording 的 `保存为新的 nf-recipe` → `保存为新的做法`。ComboWorkbenchPage.xaml.cs 的 ack 引导语同步改为「我已知悉该提示的风险并显式确认」。
- **25 条纯字面 `*StatusText` 提示**全部改成用户语言，不再出现 NF-XX/V6/nf-*/digest/schema。例：`[NF-FPR-023]` 状态 → `没有可显示的已保存输入指纹锁，请先构建或保存一份`；`报告复核… report_digest=…` 类提示改为「报告自检/复核」结果语句。错误详情与证据仍由 `ErrorText`（`Err(res)`）、原始结果 TextBox 输出。
- **2 个空态/空预览字面量**：`（校验未通过，暂无编译 schema；先修 issues）` → `（校验未通过，暂无可用类型；请先修复问题）`；`尚未选择交付形态：新建生产单必选 delivery_form（未选不得建单 NF-DF-007）` → `尚未选择交付形态：新建生产单前请先选一种`。
- **i18n 同步**：49 个页面 XAML 的 59 个可见属性（47 Text + 10 Button Content + 2 CheckBox Content）与 zh-CN/en-US 的 59 个资源值逐一同步；XAML 字面量、zh-CN 资源逐字一致，en-US 同步翻译。未改变 x:Uid 数（1893）、静态文本属性数（1939）、按钮数（685）、x:Uid 命名。
- **证据未删除**：只改 H1/按钮/复选项/纯字面状态文案；页面正文 Hint、原始 JSON/结果 TextBox、`ErrorText` 的 `Err(res)` 输出、服务层协议名/错误码全部保留。复核了 47 个被改标题里被移除的每一条 `V6-*`/`nf-*` token：其仍存在于 `app/windows/src` 的 `.cs`/`.xaml` 其他位置（0 个页面的 token 从源码消失）。
- **未触碰**：MainWindow 导航结构/导航资源（ux-shell 在改）；OrdersPage 列表结构/事件（ux-orders 在改；我只改了 FromGoalToggleButton 的 Content 并在落盘后通知 ux-orders，ux-orders 已在其上完成列表重排并保留该文案）；未改任何既有 baseline/threshold、GATES/SELF_AUDIT/conftest/tests list，未 commit、未 git reset。

### 3. 静态设计门（防止回归）

新增 `app/tests/test_windows_ux_terms.py`（5 条，复用同一术语正则，不新增/修改任何 baseline 文件）：

1. `test_page_titles_have_no_internal_terms`：全部 TitleTextBlockStyle / HeadingLevel=Level1 的 `Text`、`AutomationProperties.Name`（静态值）与对应 zh/en 资源必须 0 术语；并断言仍能找到 ≥60 个标题（防空跑）。
2. `test_buttons_and_checkboxes_have_no_internal_terms`：Button/CheckBox/RadioButton/ToggleSwitch 的静态 Content/Header 与对应 zh/en 资源 0 术语；并断言 Button 仍 ≥600（防空跑）。
3. `test_pure_literal_status_text_has_no_internal_terms`：`Pages/*.xaml.cs` 里纯字面量（或两字面量三元）的 `*StatusText.Text` 赋值 0 术语。
4. `test_remaining_visible_terms_are_ratchet_only_down`：存量棘轮（只许降）——Pages/*.xaml 可见属性含术语 ≤150、AutomationProperties.Name 含术语 ≤481、`*StatusText` 动态字面量片段含术语 ≤94。
5. `test_gate_counterexamples_are_red`：反例自测（V6/nf/digest/schema/next-action-id 能被抓到；纯字面、动态、非 StatusText 与干净文案分类正确）。

同步更新两处相关 typed-view 测试的字面锚点（不放宽控件/行为断言）：`test_windows_diff_typed_view.py`（4 条 DiffPage 状态文案改新文案；页内不再字面锚定的 NF-AD 码改由 `Err(res)` 断言，保留仍存在码与行为断言）、`test_windows_combo_workbench_typed_view.py`（ack 引导语新文案）。

### 4. 触及文件

- 页面 XAML 49 个：47 个标题页（AiActions、AiLedger、AssemblyView、Candidates、Card、ComboWorkbench、Consistency、Constraint、Context、Dataset、DeliveryForm、Diff、DomainPackWizard、Environment、EvidenceGap、FormPreview、FormTemplate、HumanConfirm、Impact、Induction、InputLock、Length、LocalModel、Mapping、MyActions、Number、ObjectModeler、OfflineTaskPackage、PackageSource、Point、Projection、ProjectionSpec、ProtectionLock、Provider、Qa、ReadingSet、Rebuild、Recording、ReferenceImpact、Reflow、Regression、SlotTasks、Stale、Start、TaskCenter、Variables、WorkspaceBundle）+ OrderDetailPage.xaml（按钮）+ OrdersPage.xaml（按钮）。
- 页面 code-behind 13 个：Diff/DomainPackWizard/Induction/InputLock/ObjectModeler/Recording/ReferenceImpact/Reflow/Regression/Start/Variables（纯字面状态）+ DeliveryForm（空态）+ ComboWorkbench（ack 引导语）。
- `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（各 59 个值）。
- `app/tests/test_windows_ux_terms.py`（新）、`app/tests/test_windows_diff_typed_view.py`、`app/tests/test_windows_combo_workbench_typed_view.py`。
- 本报告。

## 验证证据

- **MSBuild Release x64**（VS 2022 Community MSBuild，`NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64`）：exit 0，`errors=0`，`warnings=0`；产物 `NFStudio.App.dll` 生成。
- **新门** `python -m pytest app/tests/test_windows_ux_terms.py -q`：`5 passed`。
- **Windows 静态/typed 相关面**：`pytest app/tests/test_windows_*.py --ignore=test_windows_e2e_journeys.py -q` → `120 passed, 1 failed`；唯一失败为既有 `test_windows_gates_freshness_green_blocking`（GATES/SELF_AUDIT head 旧于当前 HEAD；按约束未动这些文件/未刷新基线；与本次改动无关）。
- **质量棘轮**：`python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`--self-test` → ok（3 regressions detected, decrease allowed）。
- **i18n lint**：`python scripts/windows_i18n_lint.py --check` → `ok true, xaml_untagged 0, cjk_code_literals 2926 == baseline 2926`；`test_windows_i18n_resources.py` 全通过（zh 逐字一致、en 已译、1893/1939 计数不变、PRI 生成开启）。
- **相关静态门**：xaml_wellformed、v6_pages、v6_page_behaviors、doc_numbers、quality_ratchet、internal_quality_ratchet 等均在上述 120 passed 中。
- **未采信/未跑**：`NFStudio.App.Core.Tests` 与并发会话的同一 exe 互锁（pid 972 占用输出），输出出现既有的 `nav: en title hit works` 失败，非本任务所属面，未据此下结论；重 UI 的 `test_windows_e2e_journeys.py` 与 UiSmoke 未跑（本批仅改文案/资源，无行为逻辑改动）。
- 协作记录：落地后通知 ux-orders 只改了 OrdersPage 的 FromGoalToggleButton Content；其随后完成列表重排并保留该文案。中途其编辑中的 2 个门失败（dynamic_attrs 10 vs 2、缺 OnEmptyStateCta）已通报，在其收口后复跑已消失。a02-combo 确认不改 XAML/resw，本批仅改其 .cs 中一条 ack 引导语并同步其测试锚点；a02-combo 的 typed-view 测试复跑通过。

## 遗留（下一批 P0-1 可继续）

1. **正文/分节标题 150 条可见属性**仍含术语（HintText、加粗分节标签，例如 `AssemblyViewPage` 的 `详情 detail（同一 view_digest / node_digest）`、`OrderDetailPage_TextBlock_07` 的 `可满足性预检（V6-05 …）`、各页 1)…6) 规格段）。这些是信息密度/证据层的下一批；需逐页确认不破坏 V6 contract 的文案锚点。
2. **AutomationProperties.Name 481 条**仍含术语：130 按钮（长操作描述）、327 文本、23 复选项、1 标题/其他；本批只清零 H1 与内容违规按钮的 18 条。读屏语言可作为 P1 无障碍批次继续清。
3. **动态 `*StatusText` 50 条 / 94 个含术语字面量片段**保留：多为结果证据（`report_digest=…`、`type_digest=…`、计数等）。本批给它们设了棘轮；后续应把证据移到可展开「证据与高级」区，状态只留人话。
4. **可折叠证据区未新建**：现有页面只有 IadePage 有 Expander；本轮受 i18n 锁（1939 静态文本属性、1893 x:Uid、zh/en 逐字匹配）与质量棘轮（page_x_uid 不许涨）约束，没有新增 XAML 元素；被移除的协议名/错误码仍存在于原始输出、Hint 文本、服务层与 ErrorText。建议在 P0-5/P0-6 的统一 PageHeader/EvidenceDrawer 组件里集中承载，而不是在 49 页各加 Expander。
5. ComboWorkbench 的 `OrderLinkText` 空态 `V6-07 地址：尚未建单（…）` 仍保留在代码里（a02-combo 的 typed-view 锚点测试锁定该字面量）；SlotTasksPage 的 `VerdictText` 三元状态 `重算 digest/status` 等也未在本批改。

## 设计偏差

- 题面要求「保留在可折叠证据区」，本批没有新增可折叠控件：新增 `x:Uid`/静态文本属性会同时打破 i18n 详情计数与质量棘轮（且不允许改基线），因此本批选择不改变信息删除、仅改 H1/按钮/状态文案；证据保留在已有的原始输出/正文证据说明里，可折叠容器留给 P0-5/P0-6 的统一组件。已核对被删标题 token 都未从源码消失。
- 为使 Diff/Combo 的 typed-view 旧文案锚点与新用户语言一致，修改了这两个相关测试的字面锚点（未改控件、事件、服务调用、行为断言）。
- 所有改动保留在共享工作区未提交；其中包含并发队友的改动，最终合并/提交由 lead 负责。