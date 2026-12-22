# V6 新增页面 / service 功能审计（v6-surface）

- 日期：2026-12-21（Asia/Shanghai）
- 仓库根：`D:\NinFenz`
- 归属：lead 的 Windows IADE 全量审计；本文件只覆盖 **V6 新增 49 页 / 51 service 的 L1 能力覆盖 + L3 正确性抽样**（并给出 L2/L4/L5/L6 的旁证）。
- 约束：只读。未修改 `app/` 或任何受版本控制文件。全部脚本、副本、日志只写在 `.nf-logs\win-audit-2026-12-21\`；`git status --short -- app/windows` 为 0 行。
- 取证口径：**实测** = 命令实际跑过并记录退出码/输出；**静态** = 读源码与 core 契约推得（未实跑 WinUI）；**未验证** = 只有代码阅读、缺少可执行证据。因为 HEAD 的 WinUI 壳当前无法编译（见 V6-01），所有页面都**没有**在 WinUI 中实际打开；下面页面行为结论全部是静态，不含 UIA 实测。

## 0. 规模口径与复核结果

- 49 个 V6 页名来自 `app/docs/WINDOWS_IADE_ARCHITECTURE.md:1132-1181`（§18.3）；51 个 V6 service 来自同文件 `:1183-1184`（§18.4）。`python counts.py`：Pages 82、App.Core 顶层 .cs 111、C# 199 文件 34,920 行（与 lead F-02 的 34,920 一致，文档 35,118 不对）。
- V6 页均有 `Navigate(typeof(...))` 引用，**唯一例外 AssemblyViewPage**（lead F-03 已确认，本文不重复计数）。
- 51 个 V6 service 全部被至少一个页面引用过（`v6_service_usage.py`：V6 services not referenced by pages = []）。但这只证明有引用，不证明功能可用。
- **op 登记（实测）**：`python -m pytest app/tests/test_windows_ops_registered.py -q` → `1 passed in 1.77s`。按同一正则扫描 `app/windows/src` 得 **431** 个唯一 op 名（文档仍写 91，已由 lead F-02 记录），431 个都在 `app/nf-tools.json` 的 855 个 name 里。
- **动态 op 名（静态）**：唯一的非字面量传给 `CoreClient.Call` 的路径是 `RecipeUpgradeService.Call(string op, JsonObject req)`（`RecipeUpgradeService.cs:110`），由 `MigrationWrite` 传入 `recipe-migration-migrate` / `recipe-migration-stay`（`:176,183`）；两者均在 nf-tools.json（实测 Python 集合检查为真）。ComboWorkbench / DomainPackWizard 走 Python CLI，不经过 core op 名，**不受该登记测试覆盖**（lead F-07 已记）。

## 1. Findings（按严重度）

### V6-01 [S0] 只修 4 个 XAML 转义后，WinUI 壳仍不能编译：还有 106 个 C# 编译错误（实测，scratch 副本）

- **一句话**：当前 HEAD 的问题不止 4 个 XAML 的 WMC9997；把 4 处转义后，C# 编译器又报出 2 个语法错 + 1 个缺 using + 106 个成员/明确赋值错误，V6 壳层整体从未被编译通过。
- **实测方法**：把 `app/windows/src` 复制到 `.nf-logs/win-audit-2026-12-21/cfix/src`（不动仓库），只在副本把 4 个 XAML 属性值里的 `<` 转义为 `&lt;`，再执行
  `& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' '.nf-logs\win-audit-2026-12-21\cfix\src\NFStudio.App\NFStudio.App.csproj' -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -restore`
- **证据（日志逐层）**：
  1. 修 4 XAML 后：`v6-cfix-msbuild.log` → `OrderDetailPage.xaml.cs(761,47): error CS1001` 等 12 条 → 根因是 `private void FillLockPackages(JsonObject? lock)` 把 C# 保留字 `lock` 当参数名（第 763/768 行也用 `lock?[...]`）；`SlotTasksPage.xaml.cs(309,32): CS1010 常量中有换行符` → 第 309 行字符串常量里是真实换行（309-310 行被截成两行），不是 `\n` 转义。
  2. 在副本里改 `lock`→`lockObj`、把真实换行改为 `\n` 后：`v6-cfix2-msbuild.log` → `RecipePage.xaml.cs(137,35): error CS0246: 未能找到类型或命名空间名“CoreResponse”`（该文件 `using` 列表缺 `NFStudio.CoreClient`）。
  3. 副本补上 using、4 个 XAML 正确只转义属性值后：`v6-cfix5-msbuild.log` → **106 条 `error CS`**，分布：
     - `CoreResponse` 没有 `StructuredContent` 属性：**50 处 / 7 页**（AiLedgerPage, EvidenceGapPage, HumanConfirmPage, LocalModelPage, OfflineTaskPackagePage, ReadingSetPage, WorkspaceBundlePage）。`CoreClient.cs:10` 的 record 只有 `Ok, Exit, Result, Error`，整个 `app/windows/src` 内没有 `StructuredContent` 定义（`grep StructuredContent`）。
     - `CoreError` 没有 `Path` 属性：**48 处 / 24 页** 的 `Err()` 都写了 `r.Error!.Path`。`CoreClient.cs:8` 的 record 只有 `Code, Message, Fix, Exit`。
     - `AppServices.cs:87,89,104,119,122`：`Environment.GetEnvironmentVariable(...)` / `SetEnvironmentVariable(...)` 被同名属性 `AppServices.Environment`（类型 `EnvironmentService`，`AppServices.cs:49` 声明）遮蔽 → CS1061（5 条）。
     - `CandidatesPage.xaml.cs:176`：`CS0165 使用了未赋值的局部变量“its”`（`its` 是上方 if 模式变量，失败路径未赋值却在 if 外使用）。
     - `PackageSourcePage.xaml.cs:235`：`CS0165 found` 未赋值。
     - `MappingPage.xaml.cs:382`：`CS0136` 局部变量 `e` 在外层已有同名（lambda 参数）。
- **复跑**：从 HEAD 重新复制到 scratch 执行 `v6_make_cfix.py` → `v6_patch2.py` → `v6_patch3.py` → `v6_fix_xaml_patch.py`，再跑上面的 MSBuild；或直接看 scratch 的 `cfix/src` 与 `v6-cfix5-msbuild.log`。`grep` 命令：`Select-String -Path v6-cfix5-msbuild.log -Pattern 'error CS'`。
- **为什么重要**：lead F-01 只定位到 4 个 XAML；仅修那 4 处仍无法出包。`StructuredContent`/`CoreError.Path` 的 98 处失配说明 V6 页面是按另一版 CoreClient API 写的（或从未编译）；这直接推翻“V6 页面层可构建、只是 XAML 转义问题”的判断。
- **备注**：以上 6 类都是**实测**；是否全部修完后再无其它错误未验证。

### V6-02 [S1] ProtectionLockPage 的“留空 digest 由核心复算”与 core 契约矛盾，页面也没有任何算 digest 的入口 → 主写操作必然失败（静态 + 契约核对）

- **一句话**：XAML 明说 `digest（可省=当前摘要）`、`digest 可留空由核心复算当前摘要`，但 core 的 `protection-lock-create` 要求必须传入 64 位小写 hex sha256，空值直接 `NF-PL-004`；页面既没有调用 `ProtectionLockService.Digest`，也没有按钮做这件事。
- **证据**：
  - `ProtectionLockPage.xaml:27` 标题“digest 可留空由核心复算当前摘要”；`:38` PlaceholderText/AutomationProperties 同样写“可留空由核心按当前受保护内容复算”。
  - `ProtectionLockPage.xaml.cs:156-168` `OnCreate` 只把 `DigestBox.Text` 原样交给 `ProtectionLocks.Create(...)`，无本地计算、无 `Digest` 调用。
  - `ProtectionLockService.cs:57` `if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest.Trim();`（空则不发该字段）；`ProtectionLockService.cs:39` 有 `Digest(JsonObject target)` 方法但全 Pages 无引用（`v6_unused_methods.py` 输出 `ProtectionLockService.Digest`）。
  - core：`app/core/src/protection_lock.rs:607-610` `let digest = req.get("digest")...trim(); if !hex64(&digest) { return Err(err_at("NF-PL-004", "$.digest", "保护锁 create 必须给出 64 位小写 hex 的 digest（…用 protection-lock digest 复算）")) }`；`:614-617` 还要求 digest 与当前区域摘要相等。
- **为什么重要**：保护锁页面的主动作“创建保护锁”在 WinUI 中按页面自身指引操作会稳定失败；用户必须先用 CLI 另算 sha256 才能回到页面粘贴。L1 能力“可创建保护锁”在 UI 侧未闭环。
- **复跑**：读上述三文件行；或 `Get-ChildItem app/windows/src -Recurse -Filter *.cs | Select-String 'StructuredContent|Digest\('`；`v6_unused_methods.py` 重新输出未引用方法。
- **建议严重度理由**：页面可经 CLI 绕路，但主链写操作失败 → S1。

### V6-03 [S1] `S(bool)` 返回小写 `true`，但 4 个页面拿它跟 `"True"` 比 → 通过/完整/陈旧等判定被系统性反转（静态 + JSON 序列化实测）

- **一句话**：多个 V6 页面的私有 `S()` 在 catch 分支 `return n.ToJsonString()`；`System.Text.Json.Nodes` 的布尔 `ToJsonString()` 是 **小写 `true`/`false`**，而这些页面只比较 `== "True"` / `!= "True"` → 乐观判定永不成立，页面永远显示“未通过/不完整/被改”。
- **实测（序列化口径）**：`$v=[System.Text.Json.Nodes.JsonValue]::Create($true); $v.ToJsonString()` → `true`；`$v.GetValue[string]()` 抛异常。
- **受影响（静态逐行）**：
  - `ConsistencyPage.xaml.cs:233` `S(sm?["passed"]) == "True"`：core `consistency.rs:838-842` 的 `passed` 是 JSON bool；结果是 `RenderReport` 对**真正通过**的报告也显示“一致性检查未通过”。同类还有 `:146`（valid）、`:313`（already）、`:350` 与 `:370`（stale）、`:369`（valid 永远显示“报告被改/不合法”）、`:404`（already）。
  - `RebuildPage.xaml.cs:249` `if (S(v["ok"]) == "True")`：core `rebuild.rs` 的 `verify_report_value` 输出 `"ok": valid`（bool，`:1552` 附近字段）；结果 `OnVerifyReport` 对**合法**报告总是进入 else，写 `[NF-RB-025] 报告被改/不自洽或基线证据已变`。
  - `WorkspaceBundlePage.xaml.cs:127` `S(c?["complete"]) == "True"`：core `workspace_bundle.rs:1061` complete 是 bool；完整包也走“包不完整（missing=0）”。`:186` `if (S(c?["ok"]) != "True")`：core `workspace_bundle.rs:1066-1067` `ok` 是 bool；`ok=true` 也报“复核 ok=false”。
  - `RegressionPage.xaml.cs:319` `if (S(o["valid"]) == "True" && S(o["stale"]) == "True")`：stale 提示永不显示（stale 是 bool）。
- **为什么重要**：这些是“门/复核/完整性”类页面的最终裁决文案；把成功显示成失败会误导审计结论、导致用户反复重做或误判证据被篡改。核心结论本身正确，但 UI 台账失真 → S1。
- **复跑**：`Select-String -Path app\windows\src\NFStudio.App\Pages\*.xaml.cs -Pattern '"True"'`；对照上面 `S()` 定义（如 `ConsistencyPage.xaml.cs:32-36`）；PowerShell 布尔序列化命令见上；core 字段见 `consistency.rs:838-842`、`workspace_bundle.rs:1066-1067`。

### V6-04 [S2] HumanConfirmPage 无法表达 `ai_origin=false`（也无法给 `path`）→ 非 AI 内容在页面上永远被 fail-closed 当 AI-origin，恒真门永远 blocked（静态+core契约）

- **一句话**：core 规定缺省/未知 subject 都按 `ai_origin=true` fail-closed，只有显式 `ai_origin=false` 才免确认；但页面的 subject 只构造 `{kind,id,digest}` 三个字段，没有 checkbox/输入给 `ai_origin` 或 `path`，因此“非 AI 给理由免确认”的宣称在 UI 上不可达。
- **证据**：
  - `HumanConfirmPage.xaml.cs:75-82` `SingleSubject()` 只 `return new JsonObject { kind, id, digest }`；`:91-94` `OnConfirm` 和 `:154-156` `OnGate` 都只用它，`Confirm(...)` 的 `path` 参数未传（默认 null），也没有 ai_origin 参数。
  - core `app/core/src/human_confirmation.rs:534-541`：`ai_flag=None` 时 `known_ai ? true : (true, "origin_unknown_fail_closed")`；`:558-568` 只有 `!ai_origin` 才返回 `non_ai`，否则无记录就是 `missing`。`gate_subject` 在 digest 为空时只对 `kind==task-result` 或带 `path` 的 subject 才能推导摘要（`:525-532`）。
  - `MainWindow.xaml:74` 的导航按钮 AutomationProperties.Name 明写：“非AI 显式 ai_origin=false 免确认给理由”。页面 `HumanConfirmPage.xaml` 搜索无 ai_origin / 非AI 输入控件。
  - 附带：`OnGateApply` 把 `by` 硬编码为 `"studio"`（`HumanConfirmPage.xaml.cs:190`）；core `human_confirmation.rs:637` 接受任意非空 `by`，写入的 gate-action 记录 actor 是 studio 而非具名人类（同页其他断言强调“具名人类”，台账可追性偏弱）。
- **为什么重要**：使用恒真门的用户若拿非 AI 内容（或未知 kind）来做 gate 检查，页面永远 `blocked` 且无输入可纠正，只能切 CLI；这是 L1 宣称的免确认分支完全不可达。
- **复跑**：读上述行；`Select-String -Path app/windows/src/NFStudio.App/Pages/HumanConfirmPage.xaml* -Pattern 'ai_origin'` → 无命中。

### V6-05 [S2] TaskCenterPage 在 UI 线程同步执行 task-center-run（可带 pacing，最长 60s/步），运行期间“取消”按钮不可点，“取消立即生效”在 Studio 内不可用（静态，core 循环已核）

- **一句话**：`OnRun` 是同步 handler，直接调用 `TaskCenterService.Run` → `_client.Call("task-center-run")` 在 UI 线程阻塞到整个任务跑完；core 的 pacing 循环每次 `thread::sleep(20ms)` 直到 `pace_ms`（上限 60000ms，不是 60s 总上限而是**每步之间**）；页面 `PaceMs()` 允许用户填到 60000。同线程的“取消”按钮在 run 返回前不可能被点击。
- **证据**：`TaskCenterPage.xaml.cs:87-90`（PaceMs 上限 60000）、`:221-232`（OnRun 同步 void handler，无 async/Task.Run）、`:234-244`（OnCancel 也是另一个事件 handler）；`TaskCenterService.cs:51-63` 同步 `_client.Call`；`app/core/src/task_center.rs:1213-1220` 循环 `thread::sleep(Duration::from_millis(chunk))` 直到 `waited < pace_ms`；`:42` `MAX_PACE_MS = 60_000`。
- **为什么重要**：V6-58 统一任务中心的核心卖点是“进度/取消/重启恢复”；但一次运行期间窗口不重绘、不能点取消，这使取消只能在另一个进程（CLI）里发生。L5 可靠性与 L1 能力覆盖双重缺口。
- **复跑**：读 `OnRun` 签名与 `task-center-run` 实现；全 V6 页面 grep `await|async void|Task.Run|TryEnqueue` 只在 `TaskCenterPage.xaml.cs:342` 的 `OnOpenArtifact` 有一处 `Launcher.LaunchUriAsync`；其余 core 调用全是同步。

### V6-06 [S2] AiActionsPage / CandidatesPage：用户在文本框输入非法 JSON 会抛未捕获 JsonException（全局 crash 对话框），而不是页面错误提示（静态）

- **一句话**：`AiActionsService.Preview` 和 `CandidatesService.Submit/Revise` 直接 `JsonNode.Parse(...)`，既不 catch，也不验证；页面 handler 无 try/catch → 异常冒到 `App.UnhandledException`（记录后弹错误框）。
- **证据**：`AiActionsService.cs:29-33` `ParseJson` 无 try；`:85` `["args"] = ParseJson(argsJson) ?? new JsonObject()`；`AiActionsPage.xaml.cs:167-171` `OnPreview` 无 try/catch。`CandidatesService.cs:28-32` 同样的 `ParseJson`；`:84-88` `Submit`、`:122-124` `Revise`；`CandidatesPage.xaml.cs:154-158` `OnSubmit` 无 try/catch（`v6_nocatch.py` 清单）。`App.xaml.cs:77-89` 的全局 handler 会 `args.Handled = true` 并 `ShowUnhandledAsync`。
- **为什么重要**：这两处是用户最容易手填的 AI/候选 JSON；一个多余逗号就得到 crash 对话框并可能清空当前结果区，而相邻的 MyActionsPage（`:77-109`）已用 try/catch 给出 `[NF-MA-001]` 提示——同批 V6 页容错标准不一致。
- **复跑**：在 `ArgsBox` / `OutputsBox` 输入单字符 `{` 点 preview/submit → `JsonNode.Parse` 抛 `JsonException`（无 catch）。静态即可复现路径；未跑 UI（构建失败）。

### V6-07 [S2] TaskCenterPage.RenderTask 只在 logs 非空时清空旧日志 → 新任务的日志区会显示上一个任务的日志（静态）

- **一句话**：`RenderTask` 只在 `node["logs"] is JsonArray logs && logs.Count > 0` 内 `LogsList.Items.Clear()`；core 每个 task 记录初始就有 `"logs": []`（task_center.rs:594/830），因此 `Show`/`Run` 到无日志任务时 `LogsList` 与 `LogsSummaryText` 保留上一个任务的条目。
- **证据**：`TaskCenterPage.xaml.cs:143` 无条件清 `ArtifactsList`，但 `:152-160` 的 `LogsList.Items.Clear()` 在 `logs.Count > 0` 分支内；`LogsSummaryText` 在全方法没有别处清空。core `task_center.rs:594` `"logs": []`、`:830` `"logs": []`。
- **为什么重要**：日志是证据面；跨任务残留让人把 A 的日志归到 B，属数据完整性/审计误导。
- **复跑**：选一个有 logs 的任务 `Show`，再 `Show` 新建的空日志任务（或 `Run` 一个失败但无日志的任务）；只看 `RenderTask` 条件即可确认 `LogsList` 未清。

### V6-08 [S2] “保护锁”只在 3 类写路径（6 个调用点）生效；其余主要写路径不受保护，页面却写成通用保护（静态，核心 grep）

- **一句话**：core 的 `check_change_guard` 仅在 candidate accept / ai-action apply·undo·redo / projection tweak·reset·reproject 被调用；order-edit、reflow-apply、induction-apply、task-center-run 等写路径没有 guard。`ProtectionLockPage` 文案用“等”让人以为普遍拦截。
- **证据**：`app/core/src/protection_lock.rs:7` 自述 guard 调用点仅此几类；`Get-ChildItem app/core/src -Recurse -Filter *.rs | Select-String 'check_change_guard'` 的代码命中只有：`ai_action.rs:1453,1524,1591`、`candidate.rs:1106`、`projection_graph.rs:967,1042,1114`（另有 `protection_lock.rs:588` 定义与 `:7` 注释）。`ProtectionLockPage.xaml.cs:47` “candidate accept / ai-action apply / projection reproject 等写入前由公共 guard 拦截”；`ProtectionLockPage.xaml:9` 标题“写入前公共 guard 阻塞零写”。
- **为什么重要**：用户可对 `orders/<id>.json`、`recipes/*.json`、`reflow` 草案等建锁，但最常用的装配/生产单写操作不会检查它。安全门边界未在 UI/文档明示；按现状“保护锁”是部分写路径的约束，不是库存级写保护。
- **复跑**：上述 grep；读 `order_edit` / `reflow-apply` / `induction-apply` 的 Rust 实现无 `check_change_guard` 调用。

### V6-09 [S2] 参数表/“做法卡”按 recipe **id** 取第一个文件，忽略 order 锁定的 version/digest → 多版本同 id 时用错 schema（静态）

- **一句话**：`ProductionOrderService.FindRecipeDoc(recipeId)` 扫描 `<home>/recipes/*.json`，只比 `id`，按文件名顺序返回**第一个**匹配；`ParamsView` 与 `SetParams` 用它取 `parameter_schema`，而 order 的 `recipe` 里同时有 version/digest。`RecipeCardService.LoadRecipe` 同样只按 id 取第一个，`CardForRecipe` / `StartDraft` 都用它。
- **证据**：`ProductionOrderService.cs:497-513`（for 循环、`if (... Str(n["id"]) == recipeId) return n;`）；调用点 `:518`、`:550`；`RecipeCardService.cs:42-56`（同模式 LoadRecipe），调用点 `:61`、`:92`；对照 `RecipeUpgradeService.cs:45-50` 明确 `<home>/recipes/*.json` 可含同一 id 的多份 canonical digest 快照（`RecipeByDigest` 按 id+digest 精确找）。
- **为什么重要**：order 的 recipe 被 pin 到 version/digest，但 V6-09 参数校验/写回与 V6-08 做法卡可拿到另一版本的 schema，导致：UI 显示错字段、未发现必填值缺失或把值按错 schema 校验，甚至 `StartDraft` 用错 recipe 的标题/refs。与核心的 digest-pinned 语义不一致。
- **复跑**：两个 `LoadRecipe/FindRecipeDoc` 函数；用手工/现有数据在 `<home>/recipes` 放两份同 id 不同 version 的 JSON 后按 `Directory.EnumerateFiles(...).OrderBy(x => x)` 第一个将胜出（返回文件名序最小者，与 order.recipe.version 无关）。

### V6-10 [S2] V6 的若干核心写入被本地 `File.WriteAllText` 取代：绕过 core 的 fs_write/consent/guard 审计，且不是原子写（静态）

- **一句话**：“薄控制面只调 core”的 V6 叙事在 Induction / Reflow / Recording / RecipeCard / OrderDetail 参数保存这些地方不成立：服务自己把对象写到 `<home>/inductions`、`<home>/reflows`、`<home>/documents`、`<home>/orders`，无临时文件+rename，也没有 capability/confirm/reason 闸。
- **证据（行号）**：
  - `InductionService.cs:48-56` `WriteCanonical` → `Directory.CreateDirectory` + `File.WriteAllText(path, text, ...)`；本地 `Sha256Hex` 在 `:28,40,81,142`（自己算 source_digest/canonical digest），`Start`/`Decide`/`Check` 直接写草案（`:110,124,169`）。
  - `ReflowService.cs:52-60` 同类 `WriteCanonical`；`:164,185,195,258` 写 `<home>/reflows/*.json`；`SaveDocument` 直接写 `<home>/documents/<docId>.json`（`:64-75`）。
  - `RecordingService.cs:42-43` `File.WriteAllText`；`RecipeCardService.cs:120-148`：`order-new` 后自己 `File.WriteAllText(path, text)` 写 `<home>/orders/<id>.json`，还自己 `SHA256` 算 `recipeDigest`（`:98-101`）；对比 `ProductionOrderService.CreateDraft` 用了 temp+`File.Move(..., true)`（`:153-157`）。
  - `ProductionOrderService.cs:565-577` `SetParams`：`order-edit` 返回后直接 `File.WriteAllText(path, text)` 覆盖订单（非原子）。
- **为什么重要**：`fs_write + capability edit + consent`、公共 guard、写审计都在这几条路径上失效；并发/崩溃时半写文件可能损坏（崩溃恢复仅 `AppServices` 有 try）。这与架构文档 §2 对“V6 例外只有本地模型/provider 与 Process.Start”的说法不一致，属于未登记的语义旁路。
- **复跑**：读上述行；`Select-String -Path app/windows/src/NFStudio.App.Core/*.cs -Pattern 'File\.WriteAllText'` 对本批服务逐个核对；`v6_services_shape.py` 的 fsIO 计数（Induction 10、Reflow 13、RecipeCard 12、Recording 3、ProductionOrder 69）。

### V6-11 [S2] “我的动作”的写步骤在普通 Studio 启动下不可用：需要进程级 `NF_CAPABILITY_GRANT` 环境变量，而壳内无任何设置/说明；Run 也只传 approve_steps，不传页面上的 confirm/reason（静态+核心 grep）

- **一句话**：core `my-action-run` 的写步骤要 `grant_check(cap)`，它读进程环境变量 `NF_CAPABILITY_GRANT` 指向的 grant JSON（`my_action.rs:1852-1866`），缺了即 `NF-MA-031`；`app/windows/src` 全源码搜 `NF_CAPABILITY_GRANT` 无命中。另 core 的 `confirm_check` 要求**该步 args** 里已有 `confirm:true`/非空 `reason`（`:1895-1925`），页面 `OnRun` 不把 `ConfirmCheck`/`ReasonBox` 传给 Run，只能预先把 consent 烘焙进保存的 action JSON。
- **证据**：`MyActionsService.cs:76-94` `Run(name,id,version,parameters,approveSteps,by)` 请求体没有 confirm/reason；`MyActionsPage.xaml.cs:316-328` `OnRun` 只 `ApprovedSteps()`；页面的 ReasonBox/ConfirmCheck（`MyActionsPage.xaml:31-32`）只被 `OnSave`/`OnUpdate` 使用（`:269,287`）；`app/core/src/my_action.rs:1852-1868` env grant、`:1895-1925` step 内 confirm/reason；`Select-String -Path app/windows/src -Recurse -Pattern NF_CAPABILITY_GRANT` 无输出。
- **为什么重要**：“我的动作”写步骤是 V6-60 的卖点之一；当前通过 WinUI 正常启动的用户只能成功运行只读步骤，写步骤必然 `blocked`，除非从带 env 的终端启动——而页面/帮助文本没告诉用户这一点。
- **复跑**：上面 grep；读 Run 与 `my_action_run_op`。

### V6-12 [S2] 典型全量读盘 + N+1 core 调用：生产单列表每刷一次读全部 orders 并逐个 order-check；参数表每建一次重扫 recipes；AddressResolve 每次递归扫全部 runs 并逐 run 调 canonical（静态，规模未实测）

- **一句话**：`ProductionOrderService.List()` 对 `Directory.EnumerateFiles(_root, "*.json")` 全量 `File.ReadAllText`+`JsonNode.Parse` 并对**每个文件**调一次 core `order-check`；无分页/无条数上限。`OrdersPage.Refresh()` 每次导航/刷新都会调用它。`ParamsView` 每次 `Load()` 走 `FindRecipeDoc` 全扫 recipes；`AddressResolve` 每次调用 `BuildAddressStore` 全扫 orders/revisions 并递归 `runs/**/run.json`、每个 run 一次 `canonical`，全部在 UI 线程同步。
- **证据**：`ProductionOrderService.cs:52-92`（List，`:63` `_client.Call("order-check", ...)`）；`:497-513`（FindRecipeDoc）；`:383-387` + `:407-491`（AddressResolve/BuildAddressStore，`:444` 递归、`:452` 每 run 一次 canonical）；`OrdersPage.xaml.cs:20`/`:66-77`（Refresh 调 `svc.List()`）；`RecipeCardService.cs:42-56`（每次 LoadRecipe 全扫）。
- **为什么重要**：数据根几十/上百订单时，首屏/刷新成本是 O(N 文件读 + N 次跨 P/Invoke)；runs 递归扫描是 O(全部运行记录)，在 UI 线程会直接表现为长冻结（参见 V6-05）。L5.4 性能/资源缺口。
- **复跑**：读上述函数；可构造 N=100 的 orders/*.json 在 scratch 数据根调用 `List()` 计时（未跑；当前构建失败，无法从 UI 实测）。

### V6-13 [S3] op 登记测试“通过”不等于契约齐全：C# 实际调用的 431 个 op 中有 84 个在 nf-tools.json 标 `documented:false`（request/result 为空）；测试盲区还包含 Python 桥接与动态名（静态+实测正则）

- **一句话**：`test_windows_ops_registered.py` 只断言“literal `Call("op")` ⊂ 855 个 name”，结果 1 passed；但 84/431 个被调 op 的 `documented=false`（`request:''`、`result:''`），且 Combo/DomainPack 的 CLI 子命令、`RecipeUpgradeService.MigrationWrite` 的动态 op 名不在测试的正则面内。
- **证据**：`v6_stats.py` 输出：`called 431 undocumented called 84`、`all undocumented 369`；未文档清单包括 `dataset-*`（binding/contract/import/list/manifest/…23 个）、`mapping-*`（8）、`number-*`（7）、`point-*`（8）、`length-*`（5）、`stale-*`（4）、`object-*`（13）、`form-*`（14 子集）等；`app/tests/test_windows_ops_registered.py:18` 的 regex 只认 `\bCall\(\s*"…"`；`:33` 只 `assert len(calls) >= 50`。动态名实测见本文件 §0。
- **为什么重要**：登记测试绿只说明“名字在册”，不说明 request/result 契约、错误码、exit 语义对得上；V6 的 Windows 面大量新增 op 未写契约，是下一轮联调/审计的盲区。
- **复跑**：`cd .nf-logs/win-audit-2026-12-21; python v6_stats.py`；`python -m pytest app/tests/test_windows_ops_registered.py -q`。

### V6-14 [S3] 容错基线：V6 49 页共 640 个 sender 事件 handler，333 个触达 service，其中 309 个没有 try/catch；`CoreResponse.Parse` 遇到非 JSON object/坏字段会抛异常（静态+计数）

- **一句话**：V6 页面的通用模式是同步 handler 里直接 `svc.Xxx(...)` 后 `if (!r.Ok)`；但 `CoreClient.Call → CoreResponse.Parse` 对坏 JSON/字段类型会 `JsonNode.Parse`/`GetValue` 抛异常（`CoreClient.cs:12-26`、`:100-125`），且不少页面直接 `node?["x"]?.GetValue<bool>()`（缺键类型异常）。`App.xaml.cs:77-89` 的全局 handler 只是记 crash、`Handled=true`、弹错误对话框；页面本身没有错误文案。
- **证据**：`python v6_nocatch.py`（本次扫描）输出：`total sender handlers 640 service-touching handlers 333 without try/catch 309`；例：`AiActionsPage.OnPreview/OnApply/OnVerify`、`CandidatesPage.OnAccept/OnVerify`、`HumanConfirmPage.OnConfirm/OnGate`、`TaskCenterPage.OnVerify`、`DatasetPage.OnVerifyDataset` 等；只有 DatasetPage(18 try)、MappingPage(6)、MyActionsPage(6)、ObjectModelerPage(13) 等少数页面系统性 try/catch。
- **为什么重要**：这是横切 49 页的异常传播缺口；与 V6-06 的精确触发路径合成后，错误可能表现为 crash 对话框而不是可修复的错误。
- **复跑**：上述脚本（按 `app/docs/WINDOWS_IADE_ARCHITECTURE.md` §18.3 页名列表解析）；`CoreClient.cs:12-26`。

### V6-15 [S3] OrderDetailPage “对象地址” 漏掉 `@<rev>`：复制的是“最新”，不是本页显示的 revision（静态）

- **一句话**：`AddressText.Text = "对象地址: nf://order/" + Str(doc["id"])` 没有 `@revision`；同一批 V6 的 ComboWorkbench（`:317`）与 Reflow（`ReflowPage.xaml.cs:134`）都明确用 `nf://order/<id>@<rev>`；core `address.rs:881-883,947` 两种都接受（bare 地址按最新解析）。`OnCopyAddress`（`:54-66`）复制的就是这段不含 rev 的字符串。
- **为什么重要**：V6-07 的“稳定对象地址”卖点是可指到同一冻结 revision；从 OrderDetail 复制会得到一个随时间漂移的地址，分享/审计时可能打开到之后的状态。
- **复跑**：读这三处行与 `address.rs` 输出。

### V6-16 [S3] ComboWorkbenchService 只看 stdout 有没有 `schema` 就判 `Ok=true`，忽略进程退出码（静态风险；未实际构造出失败样本）

- **一句话**：`ComboWorkbenchService.cs:96-97` `if (node is JsonObject okObj && okObj["schema"] is not null) return new CoreResponse(true, 0, okObj, null);` 不管 `proc.ExitCode`；同批的 `DomainPackWizardService.cs:92-93` 则用 `proc.ExitCode == 0` 作为 Ok。若 CLI 在退出码非 0 时仍输出带 `schema` 的错误/部分结果，页面会当成功。
- **证据**：上述两行；实测一个失败 CLI（`python -X utf8 scripts/nf.py combine workbench show cwb_missing --root .nf-logs/.../tmpcombo --json`）→ `exit=1`、JSON 键为 `['error','exit','ok']`（`ok=false`，无 `schema`），这条样本会被 `badObj` 分支正确拒绝——因此**当前这一失败形态不会假绿**，风险仅限“带 schema 且 exit≠0”的未知输出形态。
- **为什么重要**：同一批桥接服务的成功判据不一致，且该服务没有像 DomainPack 那样校验退出码；是低成本可修的健壮性缺口。标注：**未验证**（没有找到实际触发样本）。

## 2. 交叉引用（不计入本文件 finding 编号，避免重复）

- lead F-01：4 个 XAML WMC9997（本文件 V6-01 证明只修它还远不够）。
- lead F-03：AssemblyViewPage 无 Navigate 引用、不可达（已确认：`python navreach.py` → `pages never Navigate(typeof): ['AssemblyViewPage']`）。补充静态观察：可编译后它仍有一个无效调用——`AssemblyViewPage.xaml.cs:109` `_ = AppServices.AssemblyViews.Actions(_order, id);` 丢弃了 `assembly-view-actions` 的返回值，面板动作实际来自 `_selection["detail"]["actions"]`（`:100-108`），该调用纯属浪费且会误导“动作已刷新”。
- lead F-07：ComboWorkbenchService / DomainPackWizardService 同步 `Process.Start python`（180s WaitForExit）且发布形态无 scripts/nf.py。补充：`ComboWorkbenchService.cs:31-39,62-66` 的 `FindRepoRoot` 在缺 repo 时 fail-closed；两页写操作多数有 confirm checkbox（Combo `ConfirmWriteCheck/ConfirmOrderCheck/CompatAckCheck` 在 page 检查），但 `New/Edit/CompatSave` 由 service 无条件追加 `--confirm`（`ComboWorkbenchService.cs:131,136,174`），与 V6 其他页的“confirm+reason”口径不一致——值得 lead 在 F-07 备注。
- lead F-08：UiSmoke 未覆盖 V6 页面；本文件的所有静态判断无法用现有 UI smoke 复核。
- lead F-02/F-09：文档规模与旧基线；本文件 §0 的 431 op / 34,920 行独立复算与 lead 一致。

## 3. 已核验通过（不应误报为问题）

- op 名字登记：`test_windows_ops_registered.py` 1 passed；431 unique literal op 全注册；两个动态 recipe-migration op 已在 registry。
- V6 页面确实“真调 core op”的主体：抽样的 TaskCenter / ProtectionLock / HumanConfirm / AiActions / Candidates / Rebuild / InputLock / Dataset / OrderDetail / ComboWorkbench / MyActions 均通过各自 service 直接调用 Rust core（`_client.Call`，字面量 op）；仅 ComboWorkbench/DomainPack 走 Python CLI（lead F-07）和 V6-10 列出的本地写文件例外。
- `HumanConfirmPage` 的“恒真”不是假实现：单条/批量确认与 gate 都是 core `human-confirm*` / `human-gate*`，且 core 对空 reason、无 digest、缺项批量、非 human principal 都会拒绝（`human_confirmation.rs:240-246,316-329,600-618`）。其问题只是 V6-04 的 UI 字段缺失/枚举受限。
- `OfflineTaskPackagePage` 明写“未接通真实外部 CCOS（本地 stub 模拟）”（XAML HelpText），是如实声明的缺口，不是把未实现包装成通过；其编译错误已归 V6-01。
- 49 个 V6 页都能在 Pages XAML 找到，除 AssemblyViewPage 外都有 Navigate 引用；51 个 V6 service 均被页面引用过（`v6_service_usage.py`）。

## 4. 方法、脚本与复跑索引（全部在 `.nf-logs\win-audit-2026-12-21\`）

| 脚本/日志 | 用途 | 关键输出 |
|---|---|---|
| `v6_stats.py` | C# literal Call 正则、nf-tools documented 覆盖率 | 431 calls / 84 undocumented / 369 all-undocumented |
| `v6_unused_methods.py` | V6 service public 方法名在 Pages 中零引用 | 含 `ProtectionLockService.Digest`、`CardService.Rule*`、`ConsistencyService.PolicySave` 等 25 个 |
| `v6_service_usage.py` | 51 个 V6 service 是否被页面引用 | 无未被页面引用的 V6 service |
| `v6_nocatch.py` | 49 页 sender handler 的 try/catch 统计 | 640 / 333 / 309 |
| `v6_services_shape.py` | 51 service 行数、fsIO、op 数 | Reflow 274行/13 IO、Induction 186/10、RecipeCard 153/12、ProductionOrder 762/69 |
| `v6_make_cfix.py`, `v6_patch2.py`, `v6_patch3.py`, `v6_fix_xaml_patch.py` | 复制 src 到 `cfix/src` 并做最小转义/语法补丁（只改副本） | 之后用上面的 MSBuild 命令 |
| `v6-cfix-msbuild.log` | 修好 4 XAML 后的首批 C# 错误 | OrderDetailPage:761 `lock` 保留字；SlotTasksPage:309 换行 |
| `v6-cfix2-msbuild.log` | 再修两处 C# 语法错后 | RecipePage.xaml.cs:137 CS0246 CoreResponse |
| `v6-cfix5-msbuild.log` | 补 using 后（最终基线） | 106 errors：50 StructuredContent / 48 CoreError.Path / 5 Environment / 3 其余 |
| `combo-err.out` / `combo-err.err` | Python CLI 失败样本 | exit=1，JSON keys error/exit/ok（no schema） |

复跑顺序（只读、只写 scratch）：
```powershell
cd D:\NinFenz\.nf-logs\win-audit-2026-12-21
python v6_stats.py
python v6_unused_methods.py
python v6_nocatch.py
python -m pytest D:\NinFenz\app\tests\test_windows_ops_registered.py -q
# 构建探针（cfix/src 已含副本补丁；从 HEAD 重现则按 4 个脚本顺序执行）
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' 'D:\NinFenz\.nf-logs\win-audit-2026-12-21\cfix\src\NFStudio.App\NFStudio.App.csproj' -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -restore
```

## 5. 未验证 / 遗留

- 未跑任何 WinUI UI（构建失败，V6-01）；所有页面级结论均为静态推演，未做 UIA/读屏/实际点击。
- 未跑 Rust core 的 UI 端到端；core 字段类型/契约来自 Rust 源码（`consistency.rs`、`workspace_bundle.rs`、`rebuild.rs` 等）。若要动态证实 V6-03，可在可构建环境打开 ConsistencyPage 跑一次 passed 的 check 看是否仍显示“未通过”。
- 未验证修复后是否还有更多编译错误；V6-01 的 106 条是“停止于点”而非全量穷尽。
- 未做数据规模实测（V6-12），未做 `.Result/.Wait`/锁竞争等深挖；未覆盖 49 页逐页全部 handler，仅按任务要求的 10+ 代表页深入 + 全量统计扫描。