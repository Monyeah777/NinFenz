# Windows IADE 审计 · L2 架构与契约 / L3 正确性（架构侧）findings

- 日期：2026-12-21（Asia/Shanghai）
- 审计者：arch-contract（只读子任务；仅写 `.nf-logs/win-audit-2026-12-21/`）
- 对象：`app/windows/src/**`（WinUI 3 壳 + `NFStudio.App.Core` + `NFStudio.CoreClient`）、`app/core/**` 相关契约、`app/docs/WINDOWS_IADE_ARCHITECTURE.md`（工作区 1189 行重核版）、`app/nf-tools.json`
- 本件所有源码结论均为 **静态（B）**，除非明确标注“实测（A）”；未构建 WinUI、未启动 App、未跑 UIA，V6 功能一律未端到端验证（C）。
- 已修改的仓库文件：无（`git status --short -- app/windows app/core ...` 在审计前后都只有审计开始前已有的 `M app/docs/WINDOWS_IADE_ARCHITECTURE.md`）。

## 可复跑的临时脚本（均在 `.nf-logs/win-audit-2026-12-21/`）

- `arch_verify.py` → `_arch_verify_output.txt`：§0 指标、AppServices 服务数量/构造顺序、op 调用面、硬编码路径、测试引用、V6 数据目录。
- `arch_reqfields.py` → `_arch_reqfields_output.txt` / `_arch_reqfields.json`：C# `Call("op", req)` 的 request 顶层字段 ↔ `nf-tools.json` `request_fields` 静态比对（按成员作用域做轻量数据流）。
- 旧脚本 `calls.py`/`counts.py`/`recount.py` 是其他会话留下的，本报告未依赖其结论。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python .nf-logs\win-audit-2026-12-21\arch_verify.py
python .nf-logs\win-audit-2026-12-21\arch_reqfields.py
```

## 摘要

V6 把 AppServices 从 12 个服务扩成 **62 个服务属性 / 63 个构造表达式（62 个不同类型）**，并把 C# 直接调用的核心 op 扩成 **431 个唯一 op、471 个调用点**；文档 §0/§18 仍写“91 个唯一 op”，§3.1/§16.1 仍写“12 个服务”。**所有 431 个 op 名都在 nf-tools 登记（未登记=0），没有发现动态拼 op 名绕过登记**；但 nf-tools 有 **2 个被 Windows 调用的 op 的 request_fields 缺字段**（其中 4 个字段实际被 Rust 读取）。V6 的“统一语义通道”有 3 个明确例外：2 个服务直接 `Process.Start("python")` 调仓库 `scripts/nf.py`（发布目录不带 Python/脚本；UI 同步阻塞最长 180s），1 个静态目录加载器；另有 5 个 V6 服务 + `MappingPage` 直接 `File.WriteAllText` 写 core 管理的数据（多数非原子、无 tmp+rename）。AppServices 的“全成功再一次性发布”在代码上不成立：`Workbench` 在 200 行先发布，245–246 行还在构造服务；catch 只 dispose client 不清已发布静态属性。文档关于“双数据根仍存在”的 P1 结论已过期：当前源码只剩 HomePaths 旧根迁移引用，旧 Store 都已改 HomePaths.DataHome。

---

## Findings（按严重度排序）

### F-ARCH-01 [S2][静态] AppServices 服务数不是 12：62 个服务属性 / 63 个构造表达式，两个新服务甚至在“发布段”里构造

**结论**：`WINDOWS_IADE_ARCHITECTURE.md:116` 的“所有 12 个服务在局部变量构造，全部成功后一次性发布”和 `:935`“12 个服务装配”严重过期；§0/§18 的“V6 新增 51 个 service”也不等于 AppServices 装配数。

**证据**：
- `app/windows/src/NFStudio.App/AppServices.cs:12-74`：共 **62** 个服务/工作台静态属性（12 个旧属性 + 50 个 V6 新属性；不含 `AiConfig`、`Error`、`ErrorStage`）。`AppServices.cs:74` 的 `AiConfig` 不是服务实例。
- `AppServices.cs:138-198`：局部 `new` 61 个构造表达式；`:200-253` 发布段内还有 `AssemblyViews = new AssemblyViewService(...)`（:245）和 `var humanConfirm = new HumanConfirmationService(...)`（:246）。共 **63 个构造表达式、62 个不同服务类型**（`ProductionService` 被 `DeliveryService(new ProductionService(client))` 再建一次，:149）。
- `arch_verify.py` 实测输出：`service/static workbench props=62 baseline12+new=50`；`new before publish=61, in publish section=['AssemblyViewService', 'HumanConfirmationService'], total=63 distinct types=62`。
- 文档 `:11` 写“V6 新增 51 个 service”，§18.4 的 51 个名字含 `CapabilityCatalog`，但它是静态加载器，**不在 AppServices**；由 `CommandPalettePage.xaml.cs:27` 直接 `CapabilityCatalog.LoadDefault()`（`:10,19`）。因此注入的服务是 50 个，不是 51 个。

**为什么重要**：服务数量/装配方式是文档 §3.1 启动事务与失败影响面的核心数字。按过期数字会低估 AppServices.Ensure 的失败半径、漏看 V6 服务依赖 graph/root 的初始化，也会把 51 个 .cs 误当成 51 个已注入服务。

**复跑**：
```powershell
python .nf-logs\win-audit-2026-12-21\arch_verify.py   # 看 == M1 AppServices == / v6 parsed from doc = 51
```
并对照 `AppServices.cs:12-74,138-253` 与文档 `:116,935`。

### F-ARCH-02 [S2][实测+静态] “C# 唯一调用 op = 91”实测应为 431 个 op / 471 个调用点（少算 340 个）

**结论**：§0 表（`:21`）、§0 第 10 条（`:38`）、§18.1（`:1115`）的 91 是漏计了 V6 服务里的本类 `Call("op", req)` 便捷方法，只统计了 `_client.Call("...")`；当前实际调用面是 **431 个唯一 op、471 个调用点**。

**证据（实测）**：
- `arch_verify.py` 输出：`literal call sites=471 unique ops=431 unregistered=[]`；按测试自身的 `_calls()` 复核同样得到 `test._calls() size: 431`。全部 471 个调用点都在 `NFStudio.App.Core`（Pages 0 个直接 `Call("op")`）。
- `app/tests/test_windows_ops_registered.py:18` 的正则 `\bCall\(\s*"([a-z][a-z0-9-]*)"` 能匹配两类：`.Call("...")` 与 V6 服务的 `Call("op", req)`（依赖 `\b` 在 `.` 与 `C` 间成立）。文件 `:31-36` 只断言名字在 `nf-tools` 中存在。
- 本次实跑：`python -m pytest app/tests/test_windows_ops_registered.py -q -p no:cacheprovider` → `1 passed in 0.95s`。
- 直接调用 `_client.Call("...")` 的旧口径正是 91；新增的 340 个来自 `EnvironmentService.cs:34`、`IadeWorkspaceService.cs:174` 等 39 个 V6 服务自带的 `private CoreResponse Call(string op, JsonObject req) => _client.Call(op, req);` 包装器（`arch_verify` 的非字面量统计显示这些 `Call(op,...)` 均是纯透传，没有拼接）。

**为什么重要**：91 把 Windows↔核心的真实契约面低估 4.7 倍，直接影响 L2.1 分层/依赖评估和契约回归面。测试全绿只证明“op 名已登记”，不证明 request 字段正确（见 F-ARCH-10）。

**复跑**：
```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python -m pytest app/tests/test_windows_ops_registered.py -q -p no:cacheprovider
python .nf-logs\win-audit-2026-12-21\arch_verify.py   # == M2 op calls / registry ==
```

### F-ARCH-03 [S2][静态] AppServices “全成功后才一次性发布”不成立：Workbench 先于两个服务构造发布，失败后重试会返回半套/已 dispose 的客户端

**结论**：`AppServices.EnsureCore` 不是其注释宣称的原子事务；发布从 `:200` 开始，`:245-246` 仍在 `new` 两个服务；catch（`:258-264`）只 dispose client，**不清空已发布的静态属性**。一旦发布段或其后的未来代码抛异常，再次 `Ensure()` 会因 `Workbench is not null` 直接返回 true，但服务图一半为 null、client 已被释放。

**证据**：
- `AppServices.cs:82-85`：`if (Workbench is not null) return true;` 在 `lock` 外（快速路径，不拿锁）；`:199` 注释称“一次性发布”，`:200` 第一句就是 `Production = production; Workbench = workbench; ...`。
- `AppServices.cs:245-246`：`AssemblyViews = new AssemblyViewService(client, home); var humanConfirm = new HumanConfirmationService(client, home);` 在发布段中。
- `AppServices.cs:258-264`：catch 里 `client?.Dispose()` 后 `return false`，没有把 `Production/Workbench/...` 复位为 null。
- 当前 V6 服务构造函数本身是纯赋值（见附 1），所以正常重试路径通常不会触发；这是结构性缺陷/窄窗口竞态，不是已动态复现的故障。

**为什么重要**：`Ensure` 的注释把线程安全 gate + 事务式作为启动可靠性的卖点。若异常发生在发布之后（或并发线程在 200–253 的赋值窗口读到 Workbench），用户会得到“Ensure=true 但 AppServices.X 为 null / CoreClient.ObjectDisposedException”的确定性错误，重试按钮也无法自愈，只能重启进程。

**复跑**：读 `AppServices.cs:80-97,199-264`；`arch_verify.py` 的 M1 段会打印 publish-section 的两个 `new`。

### F-ARCH-04 [S2][静态] 两个 V6 服务绕过 C ABI，直接 `Process.Start("python") scripts/nf.py`；发布目录不带 Python/脚本，发布形态必然 NF-E-005

**结论**：`ComboWorkbenchService` 与 `DomainPackWizardService` 不是 nf_app_core 的服务包装，而是仓库脚本的进程桥；它们依赖运行目录能从 `AppContext.BaseDirectory`/`CurrentDirectory` 向上找到 `scripts/nf.py` 且 PATH 有 Python。`publish.ps1` 只拷核心 DLL/xbf/可选 OCR，不安装 Python 也不带脚本；离开仓库的发布包上，组合工作台与域包向导必然报 `NF-E-005`。

**证据**：
- `ComboWorkbenchService.cs:9-12` 自述薄桥接 `scripts/nf.py combine workbench`；`:27-41` `FindRepoRoot()` 向上找 `scripts/nf.py`；`:43-47` Python 来自 `NF_PYTHON` 或 PATH 的 `python`；`:60-115` 以 `ProcessStartInfo("python")` 执行 `scripts/nf.py ... --json`；找不到时 `:64-66` 返回 `NF-E-005`。
- `DomainPackWizardService.cs:27-41,55-111` 同构，`:72-76` 执行 `scripts/nf.py domain-pack ...`。
- `app/windows/publish.ps1:67-89`：发布脚本只 `Copy-Item` `nf_app_core.dll`、`*.xbf`（Pages 子目录）与可选 `ocr/`；无 Python 运行时、无 `scripts/nf.py`。
- `arch_verify.py`（针对现有 dist 快照）：`dist files=82 bytes=80892311 has scripts/nf.py=False has capability-registry.json=False`（dist 是 12-14 旧快照，V6 本就要重发；但重发同样不会由 publish.ps1 安装 Python）。
- 实测导入 `scripts/nf_tools_build.parse_dispatch(Path("D:\\NinFenz"))`：Rust dispatch 只有 568 个名字；`nf-tools.json` 855 个中多出的包括 `combo-workbench-*` / `domain-pack-*`（Python 面）。C# 这两组页面因此不在 nf_app_core 的 dispatch 合同内。
- 与文档 `:96` 的关系：文档已把“组合/域包向导里的 Process.Start”列为“语义通道例外”，所以这不是隐瞒，而是该例外带来的发布不可用缺口；文档 §18 仍把两组列为 V6 能力，没有标出发布阻断。

**为什么重要**：V6 的“全部经同一 Rust 核心”的边界面实际存在两条独立外部通道。安装后的 Studio（无 Python、无 repo checkout）会失去这两组入口；任何“统一 op 计数器/统一审计/统一 consent”都不覆盖它们。

**复跑**：读上述锚点；`arch_verify.py` M0 段的 dist 检查；`Get-Content app/windows/publish.ps1` 看只拷贝哪些文件。

### F-ARCH-05 [S2][静态] Python 桥页面在 UI 线程同步调用，进入页面/点按钮可阻塞最长 180 秒

**结论**：`ComboWorkbenchPage.OnNavigatedTo` 同步执行 `Catalog()`/`RefreshList()`，`DomainPackWizardPage.OnNavigatedTo` 同步执行 `List()`；两个页面的按钮 handler 也都是同步 void。服务内部用 `proc.WaitForExit(180000)` + `GetAwaiter().GetResult()`，没有 `Task.Run`/`await`/取消 token。首帧导航到这两个页面时，UI 线程会被 Python 进程占用至多 180s，期间窗口无响应。

**证据**：
- `ComboWorkbenchPage.xaml.cs:55-62`（`OnNavigatedTo` → `LoadCatalog(); RefreshList();`），`:69-79`（`LoadCatalog` → `svc.Catalog()`），`:147-157`（`OnSolve` 同步），`:166-176`（`OnNew` 同步）。整个文件检索无 `async`/`await`/`Task.Run`。
- `DomainPackWizardPage.xaml.cs:43-52`（`OnNavigatedTo` → `LoadDrafts()`），`:61-65`（`svc.List()`）。
- `ComboWorkbenchService.cs:83-93`：`Process.Start` 后 `proc.WaitForExit(180000)`，再 `so.GetAwaiter().GetResult()` / `se.GetAwaiter().GetResult()`；超时 `:87-91`。
- `DomainPackWizardService.cs:79-89`：同样 `WaitForExit(180000)` + `.GetAwaiter().GetResult()`。

**为什么重要**：即使本机有 Python、CLI 合法，这两页也把一次本地求解/列表变成 UI 线程同步外部进程。只要 Python 启动慢或脚本卡住，整个 WinUI 窗口冻结，用户无法取消；这与文档 §3.1“重活放 Task.Run、首帧可交互”的原则冲突。

**复跑**：读页面 `OnNavigatedTo`/handler 锚点；在源码中检索两文件无 `async|Task.Run|await`。

### F-ARCH-06 [S2][静态] Python 桥把 `--confirm` 写死在服务里，且部分 UI 写操作不检查确认框：CLI 的确认闸在这条通道上是空闸

**结论**：`ComboWorkbenchService.New/Edit/Materialize/CreateOrder/CompatSave/CompatAck` 与 `DomainPackWizardService.Install` 都无条件追加 `--confirm`；页面 `OnNew`、`OnSave`、`OnCompatSave` 直接调用，不检查任何 CheckBox（只有物化、建单、ack、安装检查）。`OnCompatSave` 的状态文案还声称“soft 需勾选确认后保存并 ack”，但保存路径没有勾选判断。因此 CLI 的显式确认门不是服务层不变量，只是部分页面按钮的软约束。

**证据**：
- `ComboWorkbenchService.cs:130-136`（`New`/`Edit` 固定带 `--confirm`）、`:145-152`（Materialize）、`:154-162`（CreateOrder）、`:174-176`（CompatSave/CompatAck）。`DomainPackWizardService.cs:166`（Install 固定 `--confirm`）。
- `ComboWorkbenchPage.xaml.cs:166-177`（`OnNew` → `svc.New(...)`，无 CheckBox 判断）；`:179-190`（`OnSave` → `svc.Edit(...)`，无判断）；`:494-502`（`OnCompatSave` → `svc.CompatSave(...)`，无判断），`:491` 的文案要求勾选；只有 `:340`（物化）、`:356`（建单）、`:547`（ack）有判断。
- `DomainPackWizardPage.xaml.cs:307` 在 Install 前检查 `InstallConfirmCheck.IsChecked`；这是相对好的路径，但服务本身仍无法拒绝被误调的写。

**为什么重要**：服务自述把 `--confirm` 与 CLI `--confirm`/MCP consent 等同。把 `--confirm` 硬编码进服务等于让每个调用者默认已获确认；UI 漏一个 CheckBox（实际已漏 New/Edit/CompatSave）就会写盘，与 F-ARCH-08 的非原子写叠加会造成无确认的状态修改。

**复跑**：读 `ComboWorkbenchService.cs` 中 `Run(...)` 调用与 `ComboWorkbenchPage.xaml.cs` 的对应 handler。

### F-ARCH-07 [S2][静态] MappingPage「归档」直接覆写生产单文件：非原子、非 canonical、不查 expected_revision、orderId 路径未做包含性校验

**结论**：`MappingPage.OnArchive` 在 `core mapping-archive` 返回成功（只是把更新后的 `order` 对象交回调用者）后，自己用 `File.WriteAllText(path, updated.ToJsonString(new JsonSerializerOptions { WriteIndented = true }))` 覆写 `<home>/orders/<id>.json`。这不是 core 的写 op，没有 tmp+rename，输出是缩进 JSON 而非 core 的 canonical 文本，且 `path` 由页面文本框 `OrderIdBox` 的字符串直接 `Path.Combine(root,"orders", id+".json")` 拼出。

**证据**：
- `MappingPage.xaml.cs:326-342`：`ReadOrder()` 读 `OrderIdBox.Text`，`path = Path.Combine(root, "orders", id + ".json")`，直接 `File.ReadAllText`。
- `MappingPage.xaml.cs:344-358`：`OnArchive` 调 `AppServices.Mappings.Archive(order, ...)`，成功后 `Directory.CreateDirectory(...)` 然后 `File.WriteAllText(path, updated.ToJsonString(new JsonSerializerOptions { WriteIndented = true }))`（`:353-354`）。
- Rust 侧 `app/core/src/input_mapping.rs:1108-1211` 的 `mapping_archive_op` 只计算并 `Ok((0, out))`，没有写文件；它返回 `out["order"]`。`nf-tools.json` 把 `mapping-archive` 的 `side_effect` 标成 `fs_write`，但 core 实现本身不写，落盘动作只在 C# 页面；元数据与实现语义不一致。
- `MappingPage.xaml.cs:351` `res.Ok` 为真就写；`already=true` 时 core 返回原 `order`，页面仍会重写整个文件。没有检查 `res.Result["already"]`，也没有任何 expected_revision/并发检查。
- `id` 未做 `orders/` 目录包含性判断；若 id 含 `..` 或分隔符，`Path.Combine` 会指向 orders 目录之外（需已存在且内容是 draft 的订单文件，才能通过 core 校验）。

**为什么重要**：生产单是 V6 状态机的根数据（revision/history/digests/release）。从 UI 直接缩进写回绕过 core 的统一写路径与原子性：崩溃/断电可能留下截断 JSON（后续 `order-check` 全部失败）；两个窗口/CLI 同时编辑会静默丢更新；格式化改变使基于文件字节的审计/备份摘要与 core 写出的 canonical 文件不一致。路径来自用户输入却未走路径守卫，属于 L3.1/L4.1 交叉风险。

**复跑**：读 `MappingPage.xaml.cs:326-358` 与 `app/core/src/input_mapping.rs:1108-1211`；`python -c` 读 `nf-tools.json` 的 `mapping-archive.side_effect` 为 `fs_write`。

### F-ARCH-08 [S2][静态] V6 服务把 core 纯计算结果用裸 `File.WriteAllText` 写回共享数据根，多个入口非原子（崩溃可截断 JSON）

**结论**：除已选临时文件的 `ProductionOrderService.CreateDraft/GoalProposalCreate` 外，V6 直接持久化 core 状态普遍没有 tmp+rename；其中 Recording/Induction/Reflow 的 `WriteCanonical` 都在覆写已有状态文件，`ProductionOrderService.SetParams` 覆写已存在生产单，`RecipeCardService.StartDraft` 直接写新订单。

**证据**（V6 服务里的 `File.WriteAllText` 位置）：
- `InductionService.cs:48-56` 的 `WriteCanonical` → `:54-55` 裸写；由 `:108-110`（Start）、`:124`、`:169` 调用，路径 `<home>/inductions/<id>.json`。
- `RecordingService.cs:36-44` 的 `WriteCanonical` → `:42-43` 裸写；`:155`（Replay）写回 `<home>/recordings/<id>.json`。
- `ReflowService.cs:52-60` 的 `WriteCanonical` → `:58-59` 裸写；`:164,185,195,258` 调用，路径 `<home>/reflows/<id>.json`；`:64-74` 的 `SaveDocument` 写 `<home>/documents/<id>.json` 也走此函数。
- `ProductionOrderService.cs:538-578` 的 `SetParams`：`:577` 直接 `File.WriteAllText(path, text, ...)` 覆写已有订单；对照同类 `CreateDraft` `:154-157` 用 `.tmp` + `File.Move(temp,path,true)`。
- `RecipeCardService.cs:120-151` 的 `StartDraft`：先检查文件不存在，`:148` 直接 `File.WriteAllText(path, text, ...)` 写 `<home>/orders/<id>.json`，无 tmp 也无 try/catch 包住 IO 异常（异常可穿透到页面事件）。

**为什么重要**：这些目录是 core 读回复算的状态源（如 `recording-show`/`induction-show`/`reflow-show`、`order-check` 都从同一 `<home>` 读）。Windows 上杀软/句柄占用/掉电期间裸覆写会截断文件，后续列表/校验报损坏，可能丢失手工录制/生产单修改；同时这些写没有经过 core 的 confirm/reason 写门。与 `ProductionOrderService` 自己部分方法使用 tmp+move 的不一致，说明是遗漏而非统一设计。

**复跑**：
```powershell
Select-String -Path app\windows\src\NFStudio.App.Core\*Service.cs -Pattern 'File\.WriteAllText' | ForEach-Object { "$($_.Filename):$($_.LineNumber): $($_.Line.Trim())" }
```
再对照 `MappingPage.xaml.cs:353-354`（F-ARCH-07）。

### F-ARCH-09 [S2][静态] 只读分类的 `recording-replay` 在 C# 侧静默改写录制文件；注册表 side_effect=none 与真实落盘不一致

**结论**：`RecordingService.Replay` 先调用核心只读 op `recording-replay`，随后把返回的 `draft` 用 `WriteCanonical` **覆写** `<home>/recordings/<id>.json`。没有 confirm/reason 参数，注册表把 `recording-replay` 标成 `side_effect=none`。仅调用/重放“回放”就会改状态源。

**证据**：
- `RecordingService.cs:147-158`：注释写“只读 core recording-replay … 把 updated draft 写回 <home>/recordings/<id>.json”；`:150` 调 `recording-replay`，`:153-156` 取 `result["draft"]` 后 `WriteCanonical(DraftPath(recordingId), updated)`。`WriteCanonical` `:36-44` 裸写。
- `nf-tools.json` 实测：`recording-replay` 的 `side_effect` = `none`（`documented=true`）。
- 同类模式：`InductionService` 的 `induction-decide`/`induction-start` 为 `none`，C# 在 `:110,124,169` 写；`ReflowService` 的 `reflow-decide`/`start` 也是 `none`，C# 在 `:164,185,195,258` 写；即多个“纯计算 op → C# 自行写”的通道。

**为什么重要**：以 `nf-tools.json` 的 side_effect/READ_OPS 为治理判据的 MCP/审计/只读面会认为 replay 无副作用；C# 却把它变成写操作。结合 F-ARCH-06 的无条件 confirm，用户点“回放”可能改变后续 `recording-save` 的输入基线，使台账/回放不可复算。

**复跑**：
```powershell
python -c "import json; j=json.load(open(r'D:\NinFenz\app\nf-tools.json',encoding='utf-8')); print({o['name']:o['side_effect'] for o in j['ops']}['recording-replay'])"
```
并读 `RecordingService.cs:147-158`。

### F-ARCH-10 [S2][静态] nf-tools request_fields 与 Windows 真实请求漂移：至少 2 个 op 缺 4 个实际字段，Rust 核心确实读这些字段

**结论**：对 471 个调用点做静态字段比对，发现 2 个明确不一致（其余 26 个调用点因 helper/变量需人工解析，结论是下界）：`iade-workbench-graph` 注册字段只有 `created_at,home,include_evidence`，C# 还发 `granularity,modules,artifacts`；`workbench-assemble-v2` 注册字段只有 `draft,inputs,module`，C# 还发 `claims`。这些字段在 Rust 实现里都被读取。

**证据（实测脚本输出）**：
```text
sites analyzed 471 findings 471
kinds Counter({'inline': 227, 'var': 219, 'unresolved': 22, 'helper': 3})
candidate field mismatches: 2
NFStudio.App.Core\IadeWorkspaceService.cs:200 op=iade-workbench-graph extra=['granularity', 'modules', 'artifacts'] registered=['created_at', 'home', 'include_evidence']
NFStudio.App.Core\ProductionService.cs:106 op=workbench-assemble-v2 extra=['claims'] registered=['draft', 'inputs', 'module']
```
- C#：`IadeWorkspaceService.cs:185-200`（构造 `args["granularity"]/["modules"]/["artifacts"]` 后 `Call("iade-workbench-graph", args)`）；`ProductionService.cs:99-106`（`args["claims"] = new JsonArray(rows)` 后 `Call("workbench-assemble-v2", args)`）。
- Rust：`app/core/src/iade.rs:912` 读取 `artifacts`、`:929` 读取 `modules`、`:989` 读取 `granularity`；`app/core/src/ops/quick.rs:297-302` 读取 `claims` 并调用 `apply_claim_citations`。
- nf-tools 状态：两个 op 都是 `documented=false`（`undocumented` 列表含它们）；`arch_verify.py` 统计 431 个被 Windows 调用的 op 中 **84 个 undocumented**，其中 `action-kinds` 的 `request_fields=[]`。
- 现有 `test_windows_ops_registered.py` 只查名字，不查字段（`:31-36`），所以漂移在测试中为绿。

**为什么重要**：`nf-tools.json` 被文档称为 plan/2 白名单和 op 注册面；任何由它生成 MCP tool schema、参数校验或文档的消费者会看不到这 4 个字段，或把它们丢弃/判非法。V6 工作台图粒度/模块/资产与 claim 注脚组合因此只在“绕过校验直接调 C ABI”时可用。字段漂移是契约层缺陷，不是纯文档问题。

**复跑**：
```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python .nf-logs\win-audit-2026-12-21\arch_reqfields.py
```
（完整机器可读结果在 `_arch_reqfields.json`；`arch_reqfields.py` 是启发式静态分析，不等同于运行时 ABI 测试。）

### F-ARCH-11 [S2][静态] 15s 超时后的迟到失败永远不会显示：ContinueWith 只处理成功；超时后点重试还会与仍在跑的 Ensure 并发全套 orchestrator

**结论**：`MainWindow.BeginStartupAsync` 在 `Task.WhenAny(ensureTask, timeout)` 超时后只登记 `ContinueWith` 成功分支。若原来的 Ensure 在 15s 之后返回 false（如慢盘/损坏 DLL 的迟到失败），`ContinueWith` 的 `if (t.Status != RanToCompletion || !t.Result) return;` 直接退出，横幅永远停留在 `核心加载超时（15s）… 仍在后台等待；可点「重试」`，不会显示真正的 `AppServices.Error`。

**证据**：
- `MainWindow.xaml.cs:76-77` `Task.Delay(15000)` / `Task.Run(() => AppServices.Ensure())`；`:88-92` 超时进入 `ShowCoreFailure("核心加载超时（15s）", "仍在后台等待；可点「重试」。")`。
- `MainWindow.xaml.cs:93-105` `ContinueWith` 仅当 `RanToCompletion && Result` 才 `TryEnqueue` 清横幅/标 ready；失败/异常无 UI 处理。
- `MainWindow.xaml.cs:152-163` 重试按钮把 `_startupStarted=false` 后 `await BeginStartupAsync()`；若首次 `ensureTask` 仍在 `Ensure()` 里持 `Gate` 等待，将再起一个 `Task.Delay(15000)` 的 orchestrator；迟到的第一次成功会经 `ContinueWith` 标 `ready`/`CompleteBoot`，重试 orchestrator 随后也会再次走 `ready`/`CompleteBoot`（`:132-134`），产生重复的 ready 记账/横幅写入（预热 `IadeWorkspace.Stats()` 只在重试 orchestrator 执行一次）。
- V6 的 git 改动说明：`git diff --stat af341b914..e8472a6ea` 对 `AppServices.cs` +149 行、`MainWindow.xaml.cs` +46 行；这 46 行是新增页面导航 handler（当前 `MainWindow.xaml.cs:212-...`），15s 超时/重试/Recovery 逻辑本身未被 V6 改写。问题在旧链里已存在，但 V6 更多服务使 Ensure 变慢的概率上升。

**为什么重要**：超时分支的设计目的就是处置“比 15s 慢或失败”的启动；现在它能处理迟到成功，却遮蔽迟到失败，用户看到的是虚假的“仍在等待”。重试竞态违反 `_startupStarted` 防重入的意图，可能产生重复的 `ready`/`CompleteBoot` 记账与重复横幅/状态写入（`FlushPendingActivation` 由重试 orchestrator 执行；首次超时分支不执行它）。

**复跑**：读 `MainWindow.xaml.cs:67-142,145-181`；`git -C D:\NinFenz diff --stat af341b914..e8472a6ea -- app/windows/src/NFStudio.App/MainWindow.xaml.cs`。未动态注入慢 core 失败（无构建/运行）。

### F-ARCH-12 [S2][静态+实测扫描] 文档仍在报告已修复的“双数据根 / ABI 不校验”P1；V6 服务全部遵守 HomePaths 唯一根

**结论**：当前 `app/windows/src` 中除 `HomePaths` 自身的旧根迁移和 `App.xaml.cs:61` 的临时崩溃诊断目录外，没有任何服务/页面硬编码 `%USERPROFILE%\NFStudio` 或直接读 `NFSTUDIO_HOME`；旧 `ProjectStore/PackStore/RecipeStore/ExportHistory/Backup/...` 已全部走 `HomePaths.DataHome()`。文档 `:130/:662/:882` 仍称“大量服务直接硬编码 … 后果是双根”，是过期结论。同理 §15 P1 #4（`:884`“ABI 只展示不校验”）也已过期：`AppServices.cs:126-135` 现在校验 `nf-app-core/1` 并 fail-closed。

**证据**：
- `arch_verify.py` M4 段扫描输出：仅 9 处匹配 `LegacyDataHome|USERPROFILE|GetFolderPath|"NFStudio"`，全部在 `HomePaths.cs`（:23-24,51-54,70,78,81）与 `App.xaml.cs:61`（`StartupDiag.Init(Path.GetTempPath()/NFStudio)` 失败后诊断）。
- `ProjectStore.cs:14` `_root = root ?? Path.Combine(HomePaths.DataHome(), "projects")`；`PackStore.cs:14`、`RecipeStore.cs:14` 同构；`ExportPage.xaml.cs:30` `new(HomePaths.DataHome())`；`BackupPage.xaml.cs:36` `new BackupService().Create(HomePaths.DataHome())`。
- `HomePaths.cs:19` 是唯一 `NFSTUDIO_HOME` 读取点；`App.xaml.cs:43-45` 迁移后 `StartupDiag.Init(resolved.Root)`。
- `AppServices.cs:126-135`：`abi` 校验不匹配时 `client.Dispose(); client = null; Error=...; ErrorStage="abi_mismatch"; return false;`。
- 仍有**过时注释**（非行为）：`ProjectStore.cs:7`、`RecipeStore.cs:7`、`BackupService.cs:5` 仍写 `~/NFStudio`。

**为什么重要**：§15 P1 是评审/修复计划的输入；按它继续做双根迁移是白工。反过来，文档对已修复项的失真会掩盖真正仍在的文档数据面缺口（§10 没列 V6 新目录，见 F-ARCH-14）和实际新风险（F-ARCH-07/08）。

**复跑**：
```powershell
python .nf-logs\win-audit-2026-12-21\arch_verify.py   # == M4 data-root / legacy path scan ==
Select-String -Path app\windows\src\**\*.cs -Pattern 'NFSTUDIO_HOME'
```

### F-ARCH-13 [S3][静态+实测] §9.2 的 op 快照仍写 164/167 与旧 digest，和 §0 的 855 自相矛盾；§15 P3 的“字段未登记”也已过期

**结论**：§9.2 标题（`:581`）仍为“op 面（164 名）”，`:600` 称 `nf_tools --check` 报 op 167 / digest `4a77cbf60ae8…`；本次实测输出是 `== nf-tools --check == 一致（op 855 · digest bb41883597dc…）`。同文 §0 `:22` 已写 855，文档内部两口径。§15 P3 `:921` 仍说 `iade-search` 的 `field/sort`、`agent-plan-execute` 的 `grant` 未登记；当前 `nf-tools.json` 的 `iade-search.request_fields` 已含 `field,sort`，`agent-plan-execute.request_fields` 已含 `grant`。

**证据**：
- 实跑 `python scripts/nf_tools.py --check` → `一致（op 855 · digest bb41883597dc…）`，退出码 0。
- `arch_verify.py` M2：`nf-tools count=855 len(ops)=855 digest=bb41883597dcebe3 registry_digest=e5ca0c680a96c664`。
- `iade-search` 字段实测含 `field`/`sort`；`agent-plan-execute` 字段实测含 `grant`。

**为什么重要**：§9 是契约入口章节，评审会按 164/167 的旧快照判断 V6 增量；与 §0 冲突也会让人无法判断哪个是当前真源。

**复跑**：`$env:PYTHONDONTWRITEBYTECODE='1'; python scripts/nf_tools.py --check`；读 `WINDOWS_IADE_ARCHITECTURE.md:581,600,921` 与 `_arch_verify_output.txt`。

### F-ARCH-14 [S3][静态] §10 数据面布局未收录 V6 新目录；§3.2 的 Recovery 文件名与代码不一致

**结论**：§10 的 `<home>/` 树（`:633-660`）仍是 12-13 的 IADE/布局/ADE 清单，未包含 V6 的 `orders/`、`recordings/`、`inductions/`、`reflows/`、`documents/` 等状态目录；§3.2 `:128` 写 Recovery 记账文件为 `state/startup-boots.json`，代码用的是 `state/boot-marks.json`（同文 §3.1 `:112` 倒是对的）。

**证据**：
- `arch_verify.py` M5 段（`Path.Combine(_home, "...")` 静态抽取）输出：`documents <- ReflowService`、`graphs <- RecipeCardService`、`inductions <- InductionService`、`orders <- RecipeCardService,RecordingService,ReflowService`、`recipe-examples <- RecipeCardService`、`recipes <- RecipeCardService,RecipeUpgradeService,ReflowService`、`recordings <- RecordingService`、`reflows <- ReflowService`、`specs <- RecipeCardService`、`templates <- InductionService,ReflowService`。其中至少 `orders/inductions/reflows/recordings/documents` 是 V6 新状态目录，不在这份 §10 树内。
- `StartupDiag.cs:74,84,96-100` 读写 `state/boot-marks.json`；`WINDOWS_IADE_ARCHITECTURE.md:128` 写 `state/startup-boots.json`。

**为什么重要**：§10 的数据面清单是备份/便携/迁移/审计范围的输入；漏掉 V6 状态目录会把这些数据排除在备份或清理决策之外，也会误导 crash recovery 排障。

**复跑**：`python .nf-logs\win-audit-2026-12-21\arch_verify.py` 看 M5；对照文档 `:633-660,128` 与 `StartupDiag.cs:74,84`。

### F-ARCH-15 [S3][静态] V6 的 51 个新 .cs 在 8 个 Windows 测试工程里只有 2 个被引用；V6 服务层是“未验证”区

**结论**：`arch_verify.py` 在 `app/windows/tests` 的 C# 源码中检索 §18.4 的 51 个服务名：只有 `ProductionOrderService`（`Core.Smoke`，1 处）与 `CapabilityCatalog`（`Core.Tests`，3 处）被引用，其余 **49 个 0 引用**。全部 8 个测试工程只含 2 个源码/csproj 文件级别的小项目；`UiSmoke/Program.cs` 453 行未覆盖 V6 49 页（文档 §18.5 也已自认未跑 UIA）。

**证据**：
```text
V6 names=51 referenced=2 zero=49
  CapabilityCatalog ['NFStudio.App.Core.Tests']
  ProductionOrderService ['NFStudio.App.Core.Smoke']
```
- 文档 `:1187` 写“没有逐页 UIA 跑 V6 的 49 页”；`§18` 全部是 commit subject 归纳，不是运行判据。
- 本次没有构建或运行任何 C# 测试（只读审计 + 工作区限制）；因此 F-ARCH-03/07/08/09/10/11 的结论均为静态。

**为什么重要**：V6 页面在 UI 上能访问（49 页 XAML 全存在、逐页有 `AppServices.*` 引用）只证明“有接线”，不证明契约字段/原子写/确认闸正确。49/51 服务没有 C# 测试引用意味着本次发现的字段漂移、非原子写、同步阻塞不会在现有门禁内暴露。

**复跑**：`python .nf-logs\win-audit-2026-12-21\arch_verify.py` 看 `== M6 tests refs for V6 services ==`。

### F-ARCH-16 [S3][静态] §0/§18 的“35,118 行”是 split-LF 口径，含 199 个额外空尾行；常规 splitlines 为 34,920

**结论**：`arch_verify.py` 对 199 个 src `.cs` 统计：`splitlines` 合计 **34,920** 行、`\n` 字节数 34,919；`nl + 199 = 35,118`，正好等于文档数字。文档很可能按每文件文本 `split('\n')` 计数，把每个文件末尾换行后的空串算成一行。文档的“199 个 .cs”本身正确；“35,118 行”比常规行数多 199（0.57%）。

**证据**：`arch_verify.py` M0 输出 `src .cs=199 lines(splitlines)=34920 newlines=34919 split-LF-count=35118`。

**为什么重要**：属低影响统计口径问题，但本报告的其他数字（82 页、76 按钮、75 目标、111/172 .rs/8 工程等）都对；作为“复核版”的规模指标应注明口径，否则不同脚本对不上。

**复跑**：`python .nf-logs\win-audit-2026-12-21\arch_verify.py` 看 `== M0 scale / doc numbers ==`。

---

## 附 1：本次核验为真/未构成缺陷的关键断言

| 断言/核验 | 结果 | 证据 |
|---|---|---|
| 页面数 82 | 真 | `arch_verify.py`：`pages xaml=82`；§18.3 列 49 个 V6 标题，82 页全部被覆盖 |
| 主窗导航 76 按钮 / 75 个不同 Navigate 目标 | 真 | `buttons=76 Navigate calls=77 distinct targets=75`（77 次调用，2 次重复目标；文档说 75 个目标成立） |
| App.Core 顶层 .cs = 111、Rust .rs = 172、测试工程 = 8 | 真 | `arch_verify.py` M0；测试目录 8 个 |
| V6 页 49 个全部存在且都有 `AppServices.*` 引用 | 真（代码存在/接线引用层面） | 49/49 `.xaml.cs` 存在；V6 页无直接 `new XxxService` 构造（仅旧页直接构造旧 Store/Service） |
| 431 个唯一 op 全部在 nf-tools 登记 | 真（实测脚本+测试） | `unregistered=[]`；`test_windows_ops_registered.py` 1 passed in 0.95s |
| 没有动态拼 op 名绕过登记 | 真（静态） | `arch_verify.py`：所有非字面量 `Call(` 都是 `Call(string op, JsonObject req)` 的透传定义或 `_client.Call(op, req)` 调用；没有拼接/插值/数组遍历后 Call。非字面量调用只来自服务内受控的 `Call("literal", req)` 及其包装 |
| `nf-tools --check` 自洽 | 真（实测） | `python scripts/nf_tools.py --check` → 一致（op 855 · digest bb41883597dc…） |
| V6 51 个类的构造函数不做直接 IO | 真（静态，带条件的回退除外） | `arch_verify.py` M1：对这些类构造函数体扫描 `File.|Directory.|HttpClient|Process.` 命中 0；只有字段赋值与 `Path.Combine(home ?? HomePaths.DataHome(),...)`。若调用方不传 `home`，该回退会触发 `HomePaths.DataHome()` 的建目录/写 `layout.json` IO；AppServices 对所有 V6 构造都传入同一 `home`（`:142,151-198,245-246`），实际启动路径不触发。`EnsureCore` 在 `:142` 本身会调用 `HomePaths.DataHome()`（同步建 8 个目录并写 layout），所以 Ensure 整体不是“无 IO”。 |
| `HomePaths.DataHome()` 是唯一数据根解析 | 真（静态） | `arch_verify.py` M4：全 src 无 USERPROFILE/GetFolderPath 的硬编码数据根；只剩 HomePaths 的旧根迁移与 App.xaml.cs 的临时诊断 fallback |
| 62 个服务属性中哪些被页面用 | 61/62 有 `AppServices.<Name>` 引用；仅 `Iade`（`IadeReceiptService`）在 Pages 中 0 引用 | 与文档 §8.2 的“死代码”一致，不是 V6 回归；`AppServices.Iade` 只在 tests/smoke 中使用 |
| V6 51 个类中实际调核心 op 的数量 | **48 个**至少有一个字面量 core op 调用；`CapabilityCatalog` 0 op（静态 CLI 目录读取）；`ComboWorkbenchService`、`DomainPackWizardService` 0 op（Python CLI） | `_arch_ops_by_file.json` / 各服务源码；详见 F-ARCH-04 |
| 硬编码文件格式/行数 | `dist/win-x64` 现有 82 文件 / 80,892,311 bytes（77.1 MiB），缺 V6 文件；与文档“待重发”一致 | `arch_verify.py` M0 |

## 附 2：未验证（C）与边界

- 未构建 `NFStudio.App`/`NFStudio.App.Core`（未运行 dotnet build，避免在只读审计中写 `app/windows/**/bin|obj`）；所有“C# 能编译/绑定/运行”均为文档或源码静态推断。
- 未启动 WinUI，未点验任何 V6 页面；49 页 UIA 覆盖为 0。所有字段漂移、确认闸、同步阻塞、原子写风险均为静态代码路径，不是已重现运行故障。
- 未在无 Python/无 repo checkout 的机器上启动 `ComboWorkbenchPage`/`DomainPackWizardPage`；F-ARCH-04 的“必然 NF-E-005”由 `FindRepoRoot` 与 `publish.ps1` 的静态内容推出，未实机验证。
- `arch_reqfields.py` 是启发式静态字段提取：471 调用点中 26 个未解析出字段，其余 445 个解析出顶层字段（其中 2 个 mismatch）；未解析的是 helper/空对象/复杂变量（输出已列名）。所以“只有 2 处字段漂移”是下界，不能证明其余完全一致；但 4 个缺字段有 Rust `req.get` 对应读取作为强证据。
- 未验证 `nf-tools.json` 每个 op 的 `request_fields` 是否还有“登记了但 core 不读/类型不符”的反向漂移；未全量解析 Rust handler。
- 未动态验证 `MappingPage.OnArchive` 的路径穿越可利用性（需要构造恶意订单文件+点击）；仅指出缺少 `orders/` 包含性判断。
- `git diff af341b914..e8472a6ea` 用于判断 V6 是否改启动链；未审阅 V6 前更早提交对 15s/重试逻辑的引入历史。
