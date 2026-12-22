# L6.4 可维护性 / 代码质量（兼 L6.5 可用性）审计发现 · Windows IADE

- 审计日期：2026-12-21；对象：`app/windows/src/**`（199 个 .cs / 84 个 .xaml，排除 bin/obj）与 App.Core→CoreClient 契约面。
- 取证口径：**S = 静态**（源码 + 可复跑 Python 度量；脚本先剥离注释/字符串，再按花括号配对取方法体，圈复杂度是计数粗估不是 Roslyn 值）；**A = 实测**（本文件仅转引 Lead 的 MSBuild/日志，不冒充自己跑过）；**U = 未验证**。
- 本审计未运行 UIA、未改 app/ 或任何受版本控制文件；脚本与原始输出全部在 `.nf-logs/win-audit-2026-12-21/l64_*`。
- 与 Lead 已确认发现的交集：CQ-01 = F-04；CQ-02 的 AssemblyViewPage 部分 = F-03；CQ-07 = F-05；CQ-13 补 F-02/F-09 的根因。其余为本文件新增。

## 0. 结论速览

| ID | 严重度 | 一句话结论 | 证据等级 |
|---|---|---|---|
| CQ-01 | **S1** | 76 个导航按钮全部塞在无 ScrollViewer 的 180px StackPanel 里；默认窗口最高 800 DIP，按 WinUI 默认 32 DIP 按钮高估算，约 3/4 导航在可视区外，V6 主链只能靠记忆或 Ctrl+K 进入 | S |
| CQ-02 | **S1** | 死代码与未接线不是零散一两个：AssemblyViewPage/Service 整条链不可达；SlotTasksPage 3 个已实现 handler（清单/复核/追溯链）无任何按钮或引用；EditorPage 5 个块插入 handler 无按钮 | S |
| CQ-03 | **S2** | AppServices 是 65 个静态成员（62 个服务对象）的 service locator；82 页中 75 页直接引用 1,182 次，205 处 null-forgiving，状态全局共享且已发生命名遮蔽（Environment 属性盖住 System.Environment） | S/A(转引 Lead) |
| CQ-04 | **S2** | V6 页面是复制粘贴模板：S() 定义 54 份（3 种实现体）、Err() 47 份（已漂成 11 种实现体）、OnBack 48 份完全相同、App.Core 的 Call(op) 包装器 40 份 | S |
| CQ-05 | **S2** | WorkbenchPage 是 2,764 行 God 类：138 个方法、97 处 AppServices 引用；OnAdeApply 143 行、RunAssemble 100 行（分支粗估 61）、OnAgentPlan 96 行（嵌套 6 层） | S |
| CQ-06 | **S2** | 错误被静默吞：289 个 catch 里 75 个空体；43 个 async void 中 31 个方法体内没有 try；provenance 写盘失败仍向用户追加"provenance ..."成功文案 | S |
| CQ-07 | **S2** | 三档模式规则停在 V5：ApplyMode 只裁 21 个旧按钮，76 个按钮中 54 个从不参与任何模式裁剪；46 个 x:Name 在 code-behind 里零引用，OrdersNav 漏注册 | S |
| CQ-08 | **S2** | 可访问性/主题一半到位一半失守：MainWindow 25 个 AccessKey 只有 19 个不同值（V×3/Q×3/I×2/K×2）；151 处 Foreground="Gray" 横跨 76 个 XAML，写死颜色不吃主题/高对比度 | S |
| CQ-09 | S3 | 无静态分析闸门：csproj 无 Analyzer/TreatWarningsAsErrors；Lead scratch 构建在还剩 CS1061 时已暴露 16 条 warning（3×CS0108 Tag 隐藏、CS0649 永不赋值字段、CS0219 未用变量、11×CS8602 可能空引用） | S/A(转引 Lead) |
| CQ-10 | S3 | 本地化零基础设施：x:Uid=0、.resw=0、ResourceLoader=0；85/87 C# 与 82/84 XAML 含硬编码中文 | S |
| CQ-11 | S3 | 契约与文案裸字符串无单一来源：471 个 Call("op") 字面量（431 个不同 op 名）无常量/枚举；"核心服务未就绪" 41 份；180000/15000/30000 等超时散落 | S |
| CQ-12 | S3 | XAML 单行巨型元素：最长 929 字符，118 行 >300 字符；AutomationProperties.Name 里写整段规格；F-01 的未转义 < 正是这种长属性带进来的 | S |
| CQ-13 | S3 | 文档量化偏差的根因：35,118 = 34,920 真实行 + 198 个末尾换行产生的空串；91 只是直接 .Call("...") 的去重数（91），全量 Call 字面量去重是 431；WorkbenchPage 2211→2764、436→462 | S |

先说正面证据（避免只列坏消息）：App.Core 独立构建 0 warning / 0 error（Lead A）；全部 84 个 XAML 的 978 个事件 handler 引用都能在 code-behind 找到同名方法（我们的脚本，4 个 "True" 是正则误报）；XAML 有 1,634 处 AutomationProperties.Name、230 处 LiveSetting；无 TODO/FIXME/HACK，无 NotImplementedException；未发现"零引用的 private 字段"和重复 TabIndex；无参考的 AssemblyViewPage 之外，其余 81 页都有导航引用。

---

## 1. 最要紧的发现

### CQ-01 [S1] 侧栏 76 按钮塞进不滚动的 StackPanel，绝大多数导航按钮在默认窗口里不可见

**结论**：主窗口唯一的导航容器是一个 180px 宽、无 ScrollViewer 的 StackPanel；76 个 Button 全在里面。默认窗口高度最多 800 DIP（≪ 76×32=2,432 DIP 的按钮最低高度，还不算 8 DIP Spacing 与品牌/模式区），V6 新增页面在真实屏幕上绝大多数点不到。

**证据（S）**：
- `app/windows/src/NFStudio.App/MainWindow.xaml:21` `<StackPanel Grid.Row="1" Grid.Column="0" Padding="16" Spacing="8" Background="#111820">` → `:106` `</StackPanel>`；全文件 Select-String "ScrollViewer" = 0 命中。
- `MainWindow.xaml:29-104` 共 76 个 `<Button ... Click="...">`（脚本 l64_applymode.py 计：buttons 76 / with Click 76）。
- `app/windows/src/NFStudio.App.Core/StartupActivation.cs:11-21`：MinHeight=640（:12）；Default() 的 h = Min(800, Max(Min(640, workHeight), 0.8*workHeight))（:18）→ 默认最大 800 DIP。主窗口构造在 `App.xaml.cs:349-351` 用 WindowPlacement.Default/Clamp；标题栏占 32（MainWindow.xaml:18），StackPanel 在 Row=1（≈768 DIP）。
- 估算：WinUI Button 默认最小高 32 DIP → 76×32 = 2,432 DIP；加 Spacing=8×75=600 → 3,032 DIP，再加品牌/模式/说明/版本。默认 800 DIP 只能露出前十几到二十个按钮；即使 4K 全屏也 <2,432。Tab 键聚焦不能替代滚动（无 ScrollViewer 时 Focus 只把按钮带进焦点，不改变可视区）。
- 文档 §4.5 自己承认 V6 新导航多，只补充"XAML 的按钮按 x:Name/Click 可达"——可达性 ≠ 可见性。

**为什么重要**：V6 的 49 个新页（生产单、任务中心、输入锁、投影、AI 动作……）的主要入口在默认窗口下不可见；用户只能靠 Ctrl+K（只覆盖 13 条路由，文档 §4.4）或猜快捷键/改窗口尺寸。与 Lead F-04 是同一发现。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_applymode.py` 见 buttons=76；`Select-String -Path app\windows\src\NFStudio.App\MainWindow.xaml -Pattern ScrollViewer`（0 命中）；`Get-Content app\windows\src\NFStudio.App.Core\StartupActivation.cs | Select-Object -Index (10..20)`。

---

### CQ-02 [S1] 死代码 = 已写了但没接线的 V6 功能：AssemblyView 整条链不可达 + SlotTasks 3 个 handler 无按钮 + Editor 块插入无按钮

**结论**：L6.4 的死代码不只是"多几百行"，有几处是已写好却没有任何 UI 入口的 V6 功能代码。

**证据（S）**：
1. **AssemblyView 不可达**（与 Lead F-03 同一发现）：在 app/windows（含 tests、xaml、csproj、md、ps1）全树搜 "AssemblyView" 只命中自己的 4 个文件 + AppServices 注册：`AssemblyViewPage.xaml`(1)、`AssemblyViewPage.xaml.cs`(15)、`AssemblyViewService.cs`(2)、`AppServices.cs`(2)。无 Navigate(typeof(AssemblyViewPage))、无 new AssemblyViewPage、无测试引用。规模：page 171 行 + xaml 86 行 + service 48 行。
2. **SlotTasksPage（V6-45）3 个已实现 handler 没有任何触发器**：`SlotTasksPage.xaml.cs:242 OnList`（列出任务清单）、`:314 OnVerify`（复核已存任务）、`:329 OnChain`（task→slot→submission→acceptance 追溯链）。它自己的 XAML 的 Click 只有 OnAccept / OnBack / OnCreate / OnModelNameKeyDown / OnPageKeyDown / OnReasonKeyDown / OnSlots / OnSubmit / OnTaskIdKeyDown / OnValidate；XAML 的 6 个按钮是"返回/列出真实槽位（只读）/校验任务合同（只读）/保存任务合同/校验候选输出（只读）/通过并入稿"。全 .cs 搜索 OnList|OnVerify|OnChain 只命中这 3 行声明。
3. **EditorPage 5 个块插入 handler 无按钮**（文档 §8.2 已记）：`EditorPage.xaml.cs:46-55` InsertBlock + OnH1/OnH2/OnList/OnQuote/OnCode；XAML 的 Click 只有 OnReplace / OnPreview / OnReplaceSelected / OnBuild。
4. **其余零引用对象**：`AppServices.Iade`（IadeReceiptService）只在 `AppServices.cs:16,143` 出现，全 src 无 `AppServices.Iade` 引用；`ErrorStage` 只在 AppServices.cs 内部赋值（:92,:109,:133,:254,:262）、从无人读；整套 `IadeReceiptService.cs`(76行)+`IadeSigningService.cs`(115行) 仅被 smoke 测试直接 new；`BatchService.cs`(47行)、`AiRouter.cs`(79行)、`FeatureRegistry.g.cs`(50行) 在 src 内零外部引用（只在测试/自身出现）。
5. 私有方法全量扫描（自身 + 同页 XAML 都没有引用）：16 个，分布于 ComboWorkbenchPage.SelectionObject、EditorPage 5 个 OnH*、ReferenceImpactPage.I、SlotTasksPage 3 个、ComboWorkbenchService.B、InductionService.Err/DigestOf/ReadObj、RecordingService.Err/CanonicalText。

**为什么重要**：这 3+5 个 handler 的缺席意味着对应能力"看起来有代码、实际点不到"；对外按 §18.2 宣称的 V6"槽位任务合同（含复核/追溯）"没有入口，属于能力可达性缺口（可升级为 S1）。死代码持续消耗读者注意力，并让安全/写路径审查产生幻觉（IadeReceiptService 是第二套回执实现，文档 §0-7 已指它未接入，但它仍被 AppServices 构造）。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_unused_methods2.py`（16 行）；`python .nf-logs\win-audit-2026-12-21\l64_deadcode.py`（Iade、ErrorStage 的 0 引用；34 个 core 类型只在定义文件出现，绝大多数是私有 DTO，非缺陷）；`Select-String -Path app\windows\src\NFStudio.App\Pages\SlotTasksPage.xaml -Pattern 'Click='` 对照 `SlotTasksPage.xaml.cs:242,314,329`；`Get-ChildItem app\windows -Recurse -Include *.cs,*.xaml | Where-Object { $_.FullName -notmatch '\\(bin|obj|dist)\\' } | Select-String AssemblyViewPage`。

---

### CQ-03 [S2] AppServices 是 65 个静态成员的 service locator：62 个服务对象手工装配、1,182 处引用，所有页面与全局状态硬耦合

**结论**：整个壳层的依赖注入就是 `static class AppServices`：65 个 public static 属性（64 个 get; private set; = 62 个服务/状态对象 + string? Error + string? ErrorStage；另 1 个 get-only AiConfig）；`EnsureCore()` 166 行里手工 new 出 62 个对象再逐行赋值。每一次页面调用都直接摸全局静态状态。

**证据（S）**：
- `AppServices.cs:12-77` 属性区（65 个 getter）；`:74 AiConfig`；`:75 Error`；`:77 ErrorStage`。
- `AppServices.cs:100-266 EnsureCore()`：166 行，62 处 `= new ...`（l64_appsvc_count.py）。缩进漂移可见（:166-198 、:218-253 的 8 空格缩进夹在 12 空格之间），说明这份列表是手抄维护的。
- l64_coupling.py：`AppServices.*` 在 AppServices.cs 之外 76 个文件共 1,182 处，82 个 page 中 75 个直接引用；488 处 `var x = AppServices.…`；237 处 `AppServices.X is null`；205 处 null-forgiving `AppServices.X!`；`AppServices.Ensure()` 104 处。最重的：WorkbenchPage 97 处、IadePage 65、DatasetPage 46、AiActionsPage 37。
- **命名遮蔽已经是编译错**：`AppServices.cs:49 public static EnvironmentService? Environment { get; private set; }` 在同类的 `:87,89,104,119,122` 里遮住了 `System.Environment.GetEnvironmentVariable / SetEnvironmentVariable`；Lead 在 scratch 里确认这 5 行是 CS1061（lead-findings.md 追加段 Stage4）。另外 `AppServices.cs:87,104` 在 cfix5 日志里还报 CS8602。
- 静态状态是进程级、跨窗口共享：`AppServices.Workbench` 是 ProductionWorkbench 单例（AppServices.cs:12），"New Window"（MainWindow.xaml:29 → App.OnOpenWindow）两个窗口共用一个草稿（文档 §0-2 自认，这是有意的，但属于同一静态设计的代价）。
- 测试面：全部 76 个引用文件都只能靠 `AppServices.Ensure()` 全局 init 才能跑页面对应逻辑；V6 页面 0 单测（Lead F-08）。

**为什么重要**：新人改一个 service 构造函数要动 5 处（属性/局部/赋值/重置/调用），漏一处就是 null；页面无法依赖注入/单测；命名与 BCL 冲突已实际产生编译错误；静态单例让多窗口测试/并行测试互相污染。这是 V6 页面越写越容易 copy-paste 的结构性原因。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_coupling.py`；`python .nf-logs\win-audit-2026-12-21\l64_appsvc_count.py`；`Select-String -Path app\windows\src\NFStudio.App\AppServices.cs -Pattern 'Environment\.'`。

---

### CQ-04 [S2] 复制粘贴的页面模板：S() 54 份、Err() 47 份且已漂成 11 种格式、OnBack 48 份逐字相同、Call(op) 包装器 40 份

**结论**：V6 的 49 个新页基本是把同一段头/尾/错误格式化工具复制出去改文案。同一份 helper 复制 40–54 次，且 Err() 已经出现至少 11 个不同实现体（文案与 fix 引导漂移），每次修错误信息都要改 47 个文件。

**证据（S）**（l64_helpers.py + l64_dup_bodies.py，按花括号取方法体、去空白后分组）：
| 定义 | 定义处 | 不同实现体 | 说明 |
|---|---|---|---|
| `static string S(JsonNode?)` | 54 | 3 | 42 份逐字相同 + 10 份只是形参叫 node + 2 份 catch 返回 "" |
| `static string Err(CoreResponse)` | 47 | 11 | 24 份同体 + 10 份同体 + 4 份同体 + 2 份同体 + 7 个各 1 份的变体（"修复：" / "fix:" / 不同默认文案；l64_dup_bodies.out.txt / l64_err_groups.py） |
| `void OnBack(object, RoutedEventArgs)` | 48 | 1 | 全是 `if (Frame.CanGoBack) Frame.GoBack();` |
| `CoreResponse Call(string op, JsonObject req) => _client.Call(op, req);` | 40 | App.Core | 40 个 service 各一份，都是 1 行 |
| `ShowError(CoreResponse) / ClearErrors() / OnPageKeyDown(...)` | 10 / 9 / 26 | — | 逐页复制 |
| 归一化 6 行窗口跨文件重复 | 86 个窗口 | — | 最大一组是 24 页共用同一段 using；代码级重复见上 |

**实例**：`AiLedgerPage.xaml.cs:32-41`（S/Err 的标准模板，42 份同体）、`ComboWorkbenchPage.xaml.cs:41-58`（变体：形参 node、Err 用 "fix:"）、`DatasetPage.xaml.cs:49`（"修复指引：" 变体）。

**为什么重要**：一次错误消息/错误码呈现调整要改 47 个文件；漂移已经发生（同一 core 错误在 3 个页面显示 3 种格式）；每页 150–250 行中将近一半是模板代码，使真正的领域逻辑更难被 review。抽一个 `PageUiBase : Page`（或 static PageText）即可删掉约千行重复。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_helpers.py`；`python .nf-logs\win-audit-2026-12-21\l64_dup_bodies.py | Select-String '===' -Context 0,8`。

---

### CQ-05 [S2] WorkbenchPage 是 2,764 行 God 类，单方法 100–143 行、分支粗估 61，是全仓最高维护风险点

**结论**：最大的文件 WorkbenchPage.xaml.cs 2,764 行（第 2 名 DatasetPage 1,027 行），一个 partial class 里 138 个方法（第 2 名 52 个），49 个 _field，97 处 AppServices 引用；4 个它自己的方法进入全仓"最长方法"前 5 和"最高分支复杂度"前 11。一个 handler 里同时读控件、调 core、验证、渲染、写盘。

**证据（S）**（l64_metrics.py / l64_cx2.py）：
- 文件规模 2,764 行 / 2,609 非空；第二 1,027（DatasetPage）、第三 932（ObjectModelerPage）、第四 870（OrderDetailPage）、第五 762（ProductionOrderService）。
- 方法：`OnAdeApply` 2259-2401（143 行，分支粗估 47）；`RunAssemble` 2446-2545（100 行，粗估 61，全仓第 2 高）；`OnAgentPlan` 1416-1511（96 行，嵌套 6 层）；`FillAdeNodes` 1755-1824（70 行，粗估 48）。
- 以 `RunAssemble(bool allSources)` 为例（WorkbenchPage.xaml.cs:2445-2545）：读 EvidenceToggle → ClaimList/Open 读多份文档 → 拼 markdown → `workbench.SetText/Build` → 填 ResultBox/PlanList → `Production.Validate(..., "L0")` → 写 `workbench-provenance.json`（try/catch 吞掉失败，见 CQ-06）。没有可单测的纯函数边界。
- 全仓：24 个方法 ≥60 行、4 个 ≥100 行；216 个方法粗估复杂度 ≥15、94 个 ≥25、19 个 ≥40（1,996 个块体方法）。
- 文档 §0-1 与 §6 说 WorkbenchPage code-behind 2,211 行、XAML 436 行；当前实为 2,764 / 462 行（F-09 的又一例）。

**为什么重要**：WorkbenchPage 是 IADE 主工作台（装配→门→交付→回库），每次修复都要在 2,764 行/138 方法里定位；高分支 + 嵌套 6 层 + UI/core 混杂使回归不可测；团队每人改这里都得背诵 49 个字段。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_metrics.py`（Top 30）；`python .nf-logs\win-audit-2026-12-21\l64_cx2.py`；`(Get-Content app\windows\src\NFStudio.App\Pages\WorkbenchPage.xaml.cs).Count`。

---

### CQ-06 [S2] 错误被静默吞掉：289 个 catch 里 75 个空体，43 个 async void 里 31 个无 try；写盘失败下次仍说"provenance ..."成功

**结论**：try/catch 很多（302 个 try），但 26% 的 catch 是空体；全局 UnhandledException 兜底（App.xaml.cs:77-89）会在 async void 抛异常时弹窗，所以不是必崩，但"局部失败无提示、状态半更新"广泛存在。最典型的是持久化写入失败被 catch{} 后，紧接着的代码仍把成功文案写给用户。

**证据（S）**：
- 计数（l64_patterns.py / l64_result_receivers.py）：catch 块 289，其中空体 75；`catch (Exception ...)` 94；裸 `catch { }` 183。含空体的文件集中在 App.xaml.cs(13)、WorkbenchPage.xaml.cs(13)、ProductionOrderService.cs(9)、HomePaths.cs(8)、AppServices.cs 等。
- 错误例：`WorkbenchPage.xaml.cs:2536-2542`：
  `try { File.WriteAllText(Path.Combine(HomePaths.DataHome(), "workbench-provenance.json"), ...); } catch { }`
  然后 `AssembleStatus.Text += " · provenance " + string.Join("; ", labels);` —— 文件没写成，界面仍显示 provenance 已记录；文档 §15-P2 还把"不再只留状态栏"当作已修。
- 其它 swallowed write：`WorkbenchPage.xaml.cs:916` last-asset manifest；`:783-785` 搜索历史保存；`:139-143` 会话保存（注释自认失败不阻塞）；`MainWindow.xaml.cs:79,122` 启动 recovery/warmup 失败无痕。
- async void 43 个（15 文件），方法体内完全没有 try 的 31 个：`ImportPage.xaml.cs:25 OnDrop / :44 OnBrowse`、`IadePage.xaml.cs:52,200,297,312,335,352,364,376,393,410,422,434,446,524`、`WorkbenchPage.xaml.cs:541,634,1234,1911,2743`、`TaskCenterPage.xaml.cs:342`、`MainWindow.xaml.cs:53 OnRootGridLoaded` 等（全表 l64_static_async.out.txt）。其中 OnRootGridLoaded 末尾的 await startupTask 由 BeginStartupAsync 内部 catch 兜住；但 IadePage 的 15 个 handler 直接 await core 调用。
- 全局兜底：`App.xaml.cs:77-89` UnhandledException 写 crash log + ShowUnhandledAsync（对话框）；所以这属于 S2 的可诊断性/一致性问题，不是未处理崩溃。

**为什么重要**：用户看到"成功"但 sidecar/会话文件不在，后续重开/审计对不上；排障只能翻 crash log（且它自己也是 catch{}）；异步 void 里异常后前面已改的 UI/文件不会回滚。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_patterns.py`；`python .nf-logs\win-audit-2026-12-21\l64_static_async.py | Select-String 'without try' -Context 1,35`。（注：Lead F-10 的 empty catch=62 是正则只匹配单行 catch{} 的结果；花括号配对会得到 75，含 NumberPage.xaml.cs:90-92 这类多行空体。）

---

### CQ-07 [S2] 三档模式规则停在 V5：54/76 个按钮从不参与裁剪，46 个 x:Name 在 code-behind 零引用，OrdersNav 漏注册

**结论**：ApplyMode 只维护 advanced(10)+expertOnly(11)+Validate 三组共 22 个按钮；V6 新增的 45 个导航和其它 54 个按钮在任何模式下都显示。Quick 模式仍然显示几乎全部 V6 页面；同时 46 个 x:Name 是没有任何代码消费的"命名噪音"。

**证据（S）**（l64_applymode.py）：
- `MainWindow.xaml.cs:282-295`：advanced = PacksNav,BatchNav,RecipesNav,SearchNav,CommandsNav,BoardNav,PerfNav,StyleNav,ShareNav,BackupNav（:287）；expertOnly = CCOSNav,IADENav,AgentNav,MergeNav,IncrementalNav,AINav,TranslateNav,SecurityNav,PortableNav,MigrationNav,DeliveryNav（:288）；ValidateNav 另受 AppSettings.ShowAuditSurface（:292-293）。
- 76 个 Button − 10 − 11 − 1 = **54 个从不被 ApplyMode 触碰**：New Window、Library、Orders、Import、Editor、Reader、Outline、Blocks、Export、ComboNav…LengthNav 的 45 个 V6 按钮、WorkbenchNav、Settings。其中 `OrdersNav` 有 x:Name（MainWindow.xaml:33）却不在任何数组 → 它在 Quick 也可见，显然漏注册。
- 46 个 x:Name 从未在 MainWindow.xaml.cs 被引用（OrdersNav…WorkbenchNav 全部）→ 这些名字是死命名；要么该加进模式表，要么不该命名。

**为什么重要**：Quick 模式的承诺（"新手只看到 10 项"）已被 V6 打破——用户切到 Quick 仍然看到 76 按钮中的 54 个；这种"加页面只改 XAML 不改模式表"的流程缺陷会随每轮功能继续放大。与 Lead F-05 是同一发现，这里补了 54 的精确构成与 OrdersNav 漏注册。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_applymode.py`。

---

### CQ-08 [S2] 可访问性/主题：同一窗口 AccessKey 冲突 4 组共 10 个按钮、33/76 按钮无显式 Name、151 处 Foreground="Gray" 写死颜色

**结论**：V6 大量补 AutomationProperties.Name / LiveSetting 值得肯定（全 XAML 1,634 处 Name、230 处 LiveSetting），但主窗口的键盘访问键已经冲突，颜色全部写死不响应主题与高对比度。

**证据（S）**（l64_a11y.py / l64_a11y_perfile.py）：
- MainWindow.xaml 内 25 个 AccessKey 只有 19 个不同值；冲突组：**V×3**（:57 形态专用预览、:69 证据缺口提示、:80 产物 diff）、**Q×3**（:66 AI 运行史料、:72 保护锁、:79 样例回归集）、**I×2**（:59 输入→产物影响面、:64 AI 动作）、**K×2**（:62 槽位任务合同、:68 最小读集路由）。同页里 Alt+V/Q/I/K 按哪一个由框架决定，用户按了不可预期。全 app 的 AccessKey 跨页重复（B×33、L×27…）不是问题；**逐文件查只有 MainWindow.xaml 冲突**；TabIndex 无重复。
- MainWindow 76 个 Button 中 43 个带 AutomationProperties.Name（V6 那批，字符串经常是 200+ 字的规格描述），33 个旧按钮不带（有可见 Content，WinUI 可派生名称，所以这是提示不是硬缺陷）。全 app 84 个 XAML 里 29 个文件完全没有任何 AutomationProperties.Name（都是旧页）。无显式 Name 且无可见标签的控件：按我的扫描为 0（LabeledBy/Content/Header/Text 都算），所以不要报"大面积无名称"。
- 硬编码颜色：hex 字面量 18 处 / 2 文件（MainWindow.xaml:18,21 的 #111820；WorkbenchPage.xaml:25-42 的 16 处）；`Foreground="Gray"` **151 处 / 76 个 XAML**（几乎每个页面说明文字），Foreground="White" 2 处；C# Color.FromArgb/Colors.* 7 处。没有 ThemeResource 引用。
- 主题背景：MainWindow.xaml.cs:37-51 应用 MicaBackdrop（IsSupported 时）+ ExtendsContentIntoTitleBar；但侧栏/标题栏是写死 #111820 + White/Gray，L1 浅色主题下不会跟随；高对比度模式下 Gray 更不可保证。

**为什么重要**：重复 AccessKey 是 WCAG 2.1 SC 2.1.4 / WinUI 文档明确要避免的键盘冲突；灰字 151 处使对比度不可控，也说明"主题"只是窗口背景，不是设计系统；V6 的 AutomationProperties.Name 塞整段规格（见 CQ-12）是给读屏念 30 秒的实现说明，不是可用标签。

**复跑**：`python .nf-logs\win-audit-2026-12-21\l64_a11y.py`；`python .nf-logs\win-audit-2026-12-21\l64_a11y_perfile.py`；`Select-String -Path (Get-ChildItem app\windows\src\NFStudio.App -Recurse -Filter *.xaml).FullName -Pattern 'Foreground="Gray"' | Measure-Object`（151）。

---

## 2. 其余发现

### CQ-09 [S3] 无静态分析闸门；Lead 的 scratch 构建暴露 16 条 warning，含死字段/隐藏基类成员
**证据（S + A 转引）**：三个 csproj 都没有 `Analyzer`/`TreatWarningsAsErrors`/`EnforceCodeStyleInBuild`/`AnalysisLevel`；app/windows 下没有 .editorconfig / Directory.Build.props；根 .editorconfig 只有通用缩进规则。App.Core 构建 0 warning / 0 error（Lead A）。
Lead 的 `v6-cfix5-msbuild.log`（scratch 修到只剩 CS1061 时）：16 条 warning ——
- CS0108 ×3：`DiffPage.xaml.cs:97`、`RebuildPage.xaml.cs:55`、`ImpactPage.xaml.cs:50` 的 `Tag(string)` 隐藏继承的 `FrameworkElement.Tag`；
- CS0649 ×1：`RegressionPage.xaml.cs:25 _currentSuite` 从未赋值（:256 读了永远为 null，然后两条分支都会重新赋值 → 实际是死字段）；
- CS0219 ×1：`TaskCenterPage.xaml.cs:334 var marker = "[";` 赋值后从未使用（:335 直接 IndexOf("] ")）；
- CS8602 ×11：AppServices.cs:87,104；AssemblyViewPage.xaml.cs:63,66,73,103,116；PointPage.xaml.cs:286（`v["view"]["question"]` 未判空）；NumberPage.xaml.cs:544,570；ObjectModelerPage.xaml.cs:526。
**为什么重要**：warning 不 gate 会累积；CS8602 的 PointPage:286 是可能的 NullReferenceException（若 payload 无 view 字段）。更根本的是 App 层在 HEAD 根本编译不过（Lead F-01 + 追加段 106 条编译错，含 CoreResponse.StructuredContent / CoreError.Path 被 48–50 处使用），所以"编译器未报的错"远多于"编译器报的警告"。
**复跑**：`Select-String -Path (Get-ChildItem app\windows\src -Recurse -Filter *.csproj).FullName -Pattern 'Analyzer|TreatWarningsAsErrors|EnforceCodeStyle'`（0 命中）；`Select-String -Path .nf-logs\win-audit-2026-12-21\v6-cfix5-msbuild.log -Pattern 'warning CS'`（16 行）。

### CQ-10 [S3] 本地化零基础设施：没有一条资源路径
**证据（S）**（l64_theme_i18n.py）：全部 84 个 XAML 中 `x:Uid=` 0 处；App.xaml 无 `<x:String` 资源；app/windows 内无 .resw；C# 中 ResourceLoader / GetString( 0 处；85/87 个 App C# 文件与 82/84 个 XAML 含中文字符；C# 字符串字面量 18,717 个（去重 6,250）。主窗口导航是中文（"组合工作台"）与英文（"Library"）混排。
**为什么重要**：任何国际化/英文版都是全量 find-replace；固定字符串还直接进 UI 与异常消息，无法集中审校。当前规模下属于 S3，但应在 V6 后设闸。

### CQ-11 [S3] 裸字符串契约与魔法数字：431 个 op 名无常量、同一句中文错误 41 份、超时数字散落
**证据（S）**（l64_calls_probe.py / l64_lits.py / l64_dup_bodies.py）：
- `\bCall\(\s*"([a-z][a-z0-9-]*)"` 命中 **471 处 / 431 个不同 op 名 / 57 文件**（与 app/tests/test_windows_ops_registered.py 同一正则的去重结果 431 一致）。直接 `.Call("...")` 是 120 处 / 91 个去重名——文档说的 91 只是这个子集，不是"Windows 调用的核心 op"全量。没有 op 常量类/生成枚举，拼错只能靠那一个 pytest 兜。
- `"核心服务未就绪"` 41 次；`"core 未加载"` 36 次；`AppServices.Ensure()` 104 次——每页一份的 guard 模板。
- 超时/延迟字面量：`180000` ×2（ComboWorkbenchService.cs:87、DomainPackWizardService.cs:83 的 WaitForExit）；`15000` MainWindow.xaml.cs:76；`30000` App.xaml.cs:56（锁心跳）；500 App.xaml.cs:371、300 MainWindow.xaml.cs:169（去抖/重试）。ABI 串 `"nf-app-core/1"` 2 处（AppServices.cs:128）。
**为什么重要**：core 的 op 契约是 855 个名（nf-tools.json），C# 端却用 431 个裸字符串；改一个 op 名是全仓搜索 + 无编译期保护。时间常量和文案同理。

### CQ-12 [S3] XAML 单行巨型元素与"把规格书写进 AutomationProperties.Name"
**证据（S）**（l64_longlines.py）：XAML 共 4,547 行 / 615,885 字节，平均每行 135 字符；118 行 >300 字符。最长一行 929 字符（ContextPage.xaml），其次 ProviderPage.xaml 891、SlotTasksPage.xaml 772、ConstraintPage.xaml 755、EvidenceGapPage.xaml 719、AiLedgerPage.xaml 638、MainWindow.xaml 605。MainWindow.xaml:62-80 每个 V6 按钮的 AutomationProperties.Name 是一整段 200–400 字的功能规格（例如 :62 "槽位任务合同"、:74 "人工确认点（恒真）"）。C# 也有 19 行 >300 字符。
**为什么重要**：diff review 时一个属性改动显示一行 929 字符；属性里塞 < > & 等未转义字符就变成 F-01 那种构建失败（本日实际发生）；读屏会把整段规格念给用户。XAML 元素间保持换行/缩进 / 把规格放 ToolTip 或文档会好很多。

### CQ-13 [S3] 文档量化偏差的根因补证（对 Lead F-02/F-09 的补充，不另计一次）
**证据（S）**（l64_linecount_reconcile.py / l64_calls_probe.py）：
- 199 个 .cs 的 `text.splitlines()` 合计 **34,920**；`text.split('\n')` 合计 **35,118**；差 198 = 199 文件 − 1，且恰好 198 个文件以换行结尾 → 文档把每个 trailing newline 后的空元素也计成一行。
- 文档说的 91 = `.Call("op")` 去重 91（120 处）；按测试同款正则的全量 `Call("op")` 去重 431（471 处）。文档 §0-10 的"Windows 调用 op 91"其实只覆盖了直接 client 调用那半。
- WorkbenchPage 行数：文档 2,211 行 code-behind / 436 行 XAML；实测 2,764 / 462（文档多处引用旧值）。
**为什么重要**：一个被引用为"2026-12-21 重核"的数字却是计数口径 bug；审计报告引数时要用可复跑脚本而不是人工累加。

---

## 3. 量化附录（复跑入口与完整 Top 列表）

### 3.1 规模总表（l64_project_totals.py / l64_metrics.py）
| 工程 | .cs 文件 | 行（splitlines） |
|---|---:|---:|
| NFStudio.App/Pages | 82 | 23,339 |
| NFStudio.App.Core | 111 | 10,411 |
| NFStudio.App（顶层 5 文件） | 5 | 1,034 |
| NFStudio.CoreClient | 1 | 136 |
| **合计** | **199** | **34,920**（非空 31,961） |

XAML：84 个 / 4,547 行 / 615,885 字节（平均 135 字符/行）。块体方法：1,996 个（另表达式体粗匹配 565 个，未逐条人工核）。>500 行文件 8 个，>1000 行 2 个。≥60 行方法 24 个，≥100 行 4 个；粗估分支数 ≥15 的 216 个，≥25 的 94 个，≥40 的 19 个。

### 3.2 Top 15 文件（行数，l64_metrics.py）
| # | 行 | 非空 | 文件 |
|---:|---:|---:|---|
| 1 | 2,764 | 2,609 | NFStudio.App/Pages/WorkbenchPage.xaml.cs |
| 2 | 1,027 | 965 | NFStudio.App/Pages/DatasetPage.xaml.cs |
| 3 | 932 | 868 | NFStudio.App/Pages/ObjectModelerPage.xaml.cs |
| 4 | 870 | 795 | NFStudio.App/Pages/OrderDetailPage.xaml.cs |
| 5 | 762 | 718 | NFStudio.App.Core/ProductionOrderService.cs |
| 6 | 584 | 546 | NFStudio.App/Pages/NumberPage.xaml.cs |
| 7 | 567 | 523 | NFStudio.App/Pages/ComboWorkbenchPage.xaml.cs |
| 8 | 538 | 493 | NFStudio.App/Pages/IadePage.xaml.cs |
| 9 | 457 | 427 | NFStudio.App/Pages/LengthPage.xaml.cs |
| 10 | 442 | 402 | NFStudio.App/Pages/RecipePage.xaml.cs |
| 11 | 435 | 405 | NFStudio.App/Pages/ProviderPage.xaml.cs |
| 12 | 423 | 397 | NFStudio.App/Pages/DiffPage.xaml.cs |
| 13 | 408 | 376 | NFStudio.App/Pages/ConsistencyPage.xaml.cs |
| 14 | 404 | 374 | NFStudio.App/Pages/MappingPage.xaml.cs |
| 15 | 401 | 377 | NFStudio.App/App.xaml.cs |

### 3.3 Top 15 方法（块体，行数；l64_metrics.py）
| # | 行数 | 起止 | 粗估分支 | 文件 :: 方法 |
|---:|---:|---|---:|---|
| 1 | 166 | 101-266 | 9 | AppServices.cs :: EnsureCore |
| 2 | 143 | 2259-2401 | 47 | WorkbenchPage.xaml.cs :: OnAdeApply |
| 3 | 116 | 158-273 | 39 | FormPreviewPage.xaml.cs :: Display |
| 4 | 100 | 2446-2545 | 61 | WorkbenchPage.xaml.cs :: RunAssemble |
| 5 | 96 | 1416-1511 | 25 | WorkbenchPage.xaml.cs :: OnAgentPlan |
| 6 | 85 | 408-492 | 33 | ProductionOrderService.cs :: BuildAddressStore |
| 7 | 77 | 69-145 | 53 | FormTemplatePage.xaml.cs :: RefreshAll |
| 8 | 77 | 530-606 | 28 | ObjectModelerPage.xaml.cs :: BuildForm |
| 9 | 77 | 84-160 | 35 | OrderDetailPage.xaml.cs :: Load |
| 10 | 75 | 68-142 | 14 | MainWindow.xaml.cs :: BeginStartupAsync |
| 11 | 75 | 721-795 | 23 | DatasetPage.xaml.cs :: BuildBindingDraft |
| 12 | 75 | 118-192 | 23 | NumberPage.xaml.cs :: BuildFormula |
| 13 | 73 | 94-166 | 34 | ReflowService.cs :: Start |
| 14 | 70 | 1755-1824 | 48 | WorkbenchPage.xaml.cs :: FillAdeNodes |
| 15 | 65 | 235-299 | 30 | LengthPage.xaml.cs :: FillReport |

### 3.4 Top 15 粗估圈复杂度（l64_cx2.py；= if/for/foreach/while/case/catch 计数 + && || ?? + 三元 ?；不是 Roslyn/LCG）
| # | 粗估 | 嵌套 | 行 | 文件 :: 方法 |
|---:|---:|---:|---:|---|
| 1 | 64 | 2 | 40 | AiLedgerPage.xaml.cs :: OnTrace (190-229) |
| 2 | 61 | 4 | 100 | WorkbenchPage.xaml.cs :: RunAssemble (2446-2545) |
| 3 | 58 | 2 | 61 | CapabilityCatalog.cs :: Load (68-128) |
| 4 | 53 | 1 | 77 | FormTemplatePage.xaml.cs :: RefreshAll (69-145) |
| 5 | 53 | 3 | 61 | ReflowPage.xaml.cs :: BuildDecision (139-199) |
| 6 | 51 | 1 | 26 | HumanConfirmPage.xaml.cs :: OnList (237-262) |
| 7 | 49 | 1 | 62 | RecipePage.xaml.cs :: LoadCard (37-98) |
| 8 | 48 | 3 | 70 | WorkbenchPage.xaml.cs :: FillAdeNodes (1755-1824) |
| 9 | 48 | 1 | 24 | ReadingSetPage.xaml.cs :: OnGate (177-200) |
| 10 | 47 | 3 | 143 | WorkbenchPage.xaml.cs :: OnAdeApply (2259-2401) |
| 11 | 46 | 1 | 32 | HumanConfirmPage.xaml.cs :: OnGate (149-180) |
| 12 | 46 | 1 | 28 | WorkspaceBundlePage.xaml.cs :: OnShow (137-164) |
| 13 | 45 | 0 | 31 | ComboWorkbenchPage.xaml.cs :: RenderResult (268-298) |
| 14 | 44 | 1 | 31 | EvidenceGapPage.xaml.cs :: RenderReport (98-128) |
| 15 | 44 | 1 | 23 | ReadingSetPage.xaml.cs :: OnBuild (95-117) |

### 3.5 模式计数表（l64_patterns.py / l64_static_async.py / l64_result_receivers.py）
| 项 | 数 | 备注 |
|---|---:|---|
| async void 方法 | 43（15 文件） | 方法体内无 try 的 31 个 |
| catch 块 | 289 | 空体 75；catch(Exception) 94；裸 catch 183（另一正则口径，±1） |
| try 块 | 302 | |
| AppServices.Ensure() 调用 | 104 | |
| AppServices.X is null / X! | 237 / 205 | |
| .Result 命中 | 531 | 绝大多数是 CoreResponse.Result 数据属性（res 313/response 72/r 56…）；唯一 Task.Result 是 MainWindow.xaml.cs:107 ensureTask.Result（在 Task.WhenAny 返回已完成分支后，不阻塞） |
| .Wait() 命中 | 2 | **是 ManualResetEventSlim.Wait（BatchJobService.cs:19；调用点 :43），不是 Task.Wait** |
| GetAwaiter().GetResult() | 5 | App.xaml.cs:114（单实例重定向启动期）；ComboWorkbenchService.cs:92-93；DomainPackWizardService.cs:88-89（同步等 Python CLI，UI 线程，见 Lead F-07） |
| Thread.Sleep | 1 | AppServices.cs:88（NFSTUDIO_FAULT_SLOW_CORE_MS* 故障注入；持 Gate 锁） |
| Process.Start | 3 | SettingsPage.xaml.cs:41；ComboWorkbenchService.cs:83；DomainPackWizardService.cs:79 |
| DispatcherQueue.TryEnqueue | 3 | MainWindow.xaml.cs:96；WorkbenchPage.xaml.cs:974,1971 |
| static 可写字段/属性 | 过滤后主体为 AppServices 65 + App 4 | AppServices.cs；App.xaml.cs:15,19,21,26（MainWindow/Windows/StartupNotice 等） |
| TODO/FIXME/HACK/NotImplementedException | 0 / 0 | grep 全 src |
| 零引用 private 字段 | 0 | 启发式，不含 XAML 绑定字段 |

### 3.6 可访问性计数（l64_a11y.py / l64_a11y_perfile.py）
| 项 | 数 |
|---|---:|
| XAML AutomationProperties.Name 总出现 | 1,634 |
| AutomationProperties.LiveSetting | 230 |
| 含 AutomationProperties.Name 的 XAML 文件 | 55 / 84（29 个文件一处没有） |
| MainWindow Button | 76（全部有 Click） |
| MainWindow Button 带 AutomationProperties.Name | 43（不带 33，均有 Content） |
| MainWindow AccessKey | 25 个 / 19 个不同值；冲突 V×3、Q×3、I×2、K×2 |
| 逐文件重复 AccessKey | 仅 MainWindow.xaml |
| 逐文件重复 TabIndex | 0 |
| Foreground="Gray" | 151 处 / 76 文件 |
| XAML hex 颜色 | 18 处 / 2 文件（MainWindow #111820 ×2；WorkbenchPage 16 处） |
| x:Uid / .resw / ResourceLoader | 0 / 0 / 0 |

---

## 4. 未验证 / 限制
- **U**：没有跑 UIA/读屏器，所以 CQ-01 的"约 3/4 在可视区外"是静态几何估算（32 DIP 默认按钮高为 WinUI 3 默认样式；未实测），AccessKey 在真实键盘下的行为未实测。
- **U**：App 层在 HEAD 编译不过（Lead F-01 的 4 个 WMC9997 + 后续 106 条 CS1061 等），所以"完整 CS 警告清单"不可得；CQ-09 的 16 条 warning 来自 Lead 的 scratch 修正副本（cfix5 日志），不是 HEAD 真源的干净构建。App.Core 的"0 warning"是 Lead 实测，我未重跑。
- **S**：圈复杂度、嵌套、方法体识别基于花括号配对（含局部函数时可能被当成方法）；表达式体方法粗匹配 565 个未逐一核；"未使用 private 方法"只比对了同名文本，可能漏掉反射/委托调用（本仓未见）。没有用 Roslyn。
- **U**：未跑 dotnet format/IDE0005；usings 未逐条判定未使用。CS0219/CS0649 只在 Lead cfix5 日志里看到 2 条，其他 unused 变量未做人工确认。
- 未运行任何会改 app/ 的命令（Lead 的构建在其作用域内，我们的操作只在 .nf-logs/win-audit-2026-12-21/ 写文件）。

## 5. 复跑脚本索引（都在 .nf-logs/win-audit-2026-12-21/）
| 脚本 | 产出 | 用途 |
|---|---|---|
| l64_metrics.py | l64_metrics.json | 文件/方法规模、Top 列表 |
| l64_cx2.py | l64_cx2.out.txt / l64_methods_cx.json | 修正后的粗复杂度 |
| l64_coupling.py | l64_coupling.out.txt | AppServices 引用/耦合计数 |
| l64_appsvc_count.py | stdout | AppServices 65 属性/62 服务 |
| l64_helpers.py / l64_dup_bodies.py | stdout / l64_dup_bodies.out.txt | 重复 helper 及实现体数 |
| l64_deadcode.py / l64_unused_methods2.py | stdout / .out.txt | 零引用类型/服务/私有方法 |
| l64_patterns.py / l64_static_async.py | stdout / .out.txt | async void、catch、阻塞模式 |
| l64_result_receivers.py | .out.txt | .Result 接收者、catch 分类 |
| l64_a11y.py / l64_a11y_perfile.py | .out.txt | AccessKey/AutomationProperties/颜色 |
| l64_applymode.py | .out.txt | ApplyMode 与 76 按钮映射 |
| l64_longlines.py | .out.txt | XAML 行宽 |
| l64_theme_i18n.py | .out.txt | i18n/颜色/字符串 |
| l64_calls_probe.py | .txt | Call(op) 471/431、超时字面量 |
| l64_linecount_reconcile.py | .out.txt | 34,920 vs 35,118 根因 |
| l64_unused_private.py / l64_handlers_missing.py | .out.txt | 私有字段 / XAML→code-behind handler 对照 |
| l64_markers.py | .out.txt | TODO/占位词命中（中文受终端编码影响，但 grep 全 0 TODO） |
| l64_project_totals.py / l64_summary_stats.py | .out.txt | 分工程/分文件统计 |
| l64_lits.py | .out.txt | 中文错误模板频次 |

（l64_lits.py / l64_theme_i18n.py 等 stdout 含中文；在 PowerShell 里重定向可能看到 cp936 乱码，数字不受影响。需要干净输出时设 PYTHONUTF8=1。）
