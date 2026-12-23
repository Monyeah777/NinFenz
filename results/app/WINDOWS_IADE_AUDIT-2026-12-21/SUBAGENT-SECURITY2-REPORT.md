# Windows IADE 安全整改续 2 · 子代理报告（2026-12-23）

任务：在 `app/windows/src/**`、`app/core/src/**` 内最大化关闭 accepted 项 SR-05/06/10/17/20/22/24。
约束：未改 baseline/阈值、未改 `REMEDIATION-2026-12-21.md`、未动 `app/tests/test_v6_kernel_e2e.py`/`app/tests/conftest.py`/`scripts/windows_*.py`/`.github/**`/`app/tests/test_windows_*.py`。未用 git reset/stash/checkout。

## 状态总览

| ID | 本轮后状态 | 一句话 |
|---|---|---|
| SR-05 | fixed | 核心与 C# 回执都内嵌 `public_key`+`key_fingerprint`；换钥后旧回执仍可验签；验签不生成钥匙 |
| SR-06 | accepted（未关） | FFI 仍无强制 capability/consent 层；其余 iade-* 写 op 仍未逐个加确认 |
| SR-10 | accepted（部分推进） | Scan 已接到 AI 外发/返回/应用三个真实执行点并 fail-closed；Allow 仍是演示性白名单 |
| SR-17 | accepted（部分推进） | SettingsPage 等核心等待改异步；BoardPage 列表读盘移后台；IadePage/OrderDetail/Dataset 等仍同步 |
| SR-20 | accepted（部分推进） | 启动 15s 超时会取消在飞 Ensure（阶段边界检查、迟到结果不发布），重试换新任务；同步 Ensure 仍可能等 Gate |
| SR-22 | fixed（带残余说明） | SetParams / MappingPage.OnArchive 读改写改为内容 CAS（磁盘已变则零写报冲突）；此前唯一 tmp/原子写保留 |
| SR-24 | accepted（部分推进） | 坏订单/revision/run/recipe/锁文件不再静默消失；Workbench 快照/manifest 等仍仅写 crash 后继续 |

## 逐条证据

### SR-05 · fixed
- 核心 `iade_receipt_create` 增加自描述签名钥匙：`public_key`（Ed25519 SPKI DER base64）与 `key_fingerprint`（raw 32 字节公钥 sha256 小写 hex），不参与 7 字段 signing text（`app/core/src/iade.rs:1853-1855`）。
- 核心 `iade_receipt_verify` 改为 `receipt_verify_public_key`：优先用回执自带公钥验签，校验 SPKI 头、指纹一致；旧回执无 `public_key` 时回退本机公钥并核对指纹；支持调用方以 `key_fingerprint` 钉住签名钥匙（`iade.rs:1797-1830,1884-1893`）。
- C# `IadeReceiptService.Create` 同步写 `public_key`（与核心相同 SPKI DER base64）与 `key_fingerprint`（`IadeReceiptService.cs:36-38`）；`Verify` 用回执公钥、校验指纹，旧回执才读本机公钥且不触发生成（`IadeSigningService.ReadPublicKeyBase64/FingerprintOf`）。
- 回归：`cargo test --test iade receipt -- --nocapture` → 3 passed（新增 `receipt_embeds_signing_key_and_survives_key_rotation`：删 keys 后旧回执验签通过且不生成钥匙；改公钥/指纹拒绝）。C# `SecurityRegressions.ReceiptAndSigning` 新增：在无 keys 的新 home 用内嵌公钥验签成功且不生成 keys；删 keys/换钥后旧回执通过；篡改 `key_fingerprint` 拒绝。
- 残余边界：回执仍是本机自签名，不是第三方身份；内嵌公钥解决换钥/换机后的长期可验证与指纹一致性，不提供外部信任锚（调用方可使用 `key_fingerprint` pin）。

### SR-06 · accepted（未关，理由）
- 仍未在 `ffi.rs`/`ops::dispatch` 加强制 grant/`_meta.consent` 准入；`iade-*` 其余写 op（import/annotate/repair/delete/rename/claim/update/receipt 等）核心侧仍不查 confirm。
- 前序已做的 Combo/DomainPack/Restore 显式 confirmed 与 UI 确认仍保留，未回退。
- 未做的具体理由：如强制所有写 op 走 FFI grant+consent，C# 侧需为 24 个 iade-* 写 op 及全部其他写 op 逐调用传入用户确认并改造 UI；任何遗漏都会直接让现有桌面写路径 fail-closed 中断。本轮时间/改动面不足以安全完成，保留 accepted 并登记风险：绕过页面的 FFI 直调仍可无确认写。

### SR-10 · accepted（部分推进）
- `SecurityService.RedactText` 此前补全并已接入 SafeLog/错误/崩溃日志，本轮未回退。
- Scan 接到真实执行面：`AiPage.OnGenerate` 发送前扫描正文+指令，命中提示注入/外联命令则不发送；模型返回也扫描，命中则不展示、不保留；`OnApply` 应用前再扫描，命中则阻止写入正文（`app/windows/src/NFStudio.App/Pages/AiPage.xaml.cs:33,37,54`）。
- 未做：`Allow(op, networkRequested)` 仍只被 SecurityPage 展示调用，不构成执行面授权；扫描只覆盖 AI 入口，IADE 导入/导入同步等入口未逐个加 Scan。故保留 accepted。

### SR-17 · accepted（部分推进）
- 既有 Portable/Backup/Batch.replay 后台化保留。
- 新增：`SettingsPage.RefreshCore` → `RefreshCoreAsync` 用 `await _svc.EnsureAsync()`，不在 UI 线程同步等核心加载（`SettingsPage.xaml.cs:19,22,58`）；`BoardPage.Refresh` → 后台 `BackgroundWork.Run` 读 ProjectStore/PackStore/JobStore 列表，UI 线程只填控件（`BoardPage.xaml.cs:22-38`）。
- 未做：`IadePage.Refresh`（仍是 sync List+Stats，且被大量写回调同步调用）、`OrderDetailPage.Load/DryRun/CanBuild/Explain`、`DatasetPage` 各 handler、`MappingPage.OnArchive`/`MergePage.OnMerge`/`SharePage` 同步文件读写等仍可能占 UI 线程。逐页异步化需同时处理回调顺序/状态栏覆盖，改动面大，保留 accepted。

### SR-20 · accepted（部分推进）
- `AppServices.EnsureAsync` 现在持有 `_ensureCts`；`MainWindow.BeginStartupAsync` 15s 超时调用 `_svc.CancelEnsure()`（`MainWindow.xaml.cs:106` 附近），取消在飞加载并把共享任务置空，重试不会复用已取消任务。
- `EnsureCore` 在 native Load 前后、BuildServiceCatalog 后检查 token；已取消则 `AbandonCancelled` 释放 client、不发布迟到结果（`AppServices.cs:262-321`）；故障注入慢 core 的 `Thread.Sleep` 改为 token 可中断等待。
- 未做：`CoreClient.Load` 是 native 同步调用，无法在调用中途强行打断，只在返回后丢弃；各页面既有同步 `_svc.Ensure()` 调用（基线 ensure_calls=104）未全面替换为 `EnsureAsync`，仍可能在 UI 线程等 Gate。故保留 accepted。

### SR-22 · fixed（乐观 CAS；残余说明）
- 新增 `AtomicFile.WriteAllTextIfUnchanged(path, expectedContents, contents)`：只有磁盘当前文本与读取时文本 Ordinal 相等才原子覆盖并返回 true，否则零写返回 false（`app/windows/src/NFStudio.App.Core/AtomicFile.cs:44-57`）。
- `ProductionOrderService.SetParams` 保留读取原文，写回前走 CAS；冲突返回 `NF-ORD-008`、不覆盖（`ProductionOrderService.cs`）；`MappingPage.OnArchive` 的 `ReadOrder` 带原文，归档写回走 CAS，冲突显示错误且不写回。
- 唯一临时文件名/原子 rename（上一轮）保留；此前 SetParams/MappingPage/Receipt 非原子写均已消除。
- 回归：C# `SecurityRegressions.ContentCas`（stale writer 拒绝且零写、仍一致时写入成功、无 .tmp 残留）。
- 残余：这是“比较后原子 rename”的乐观 CAS，不是文件系统级 compare-and-swap；比较与 rename 之间仍有极小 TOCTOU 窗口（多进程同时改同一文件时最坏仍丢一次更新，但不会再静默覆盖已变更版本）。

### SR-24 · accepted（部分推进）
- `BuildAddressStore` 收集损坏订单/revision/run/address-store/aliases 的异常到 `load_errors`；`AddressResolve` 成功时把 `load_errors` 附到结果中（不再静默消失）。
- `FindRecipeDoc` 增加 out error；坏 recipe 在 `ParamsView` 返回 `NF-ORD-009`，在 `SetParams` 拒绝跳过参数 schema 校验并返回 `NF-ORD-009`。
- `ReadJsonObject` 区分“不存在”与“存在但解析失败/顶层非对象”；`ResolveCurrentLock` 对坏生产单/损坏 head.json/坏 lock.json 返回 `NF-ORD-007`/`NF-LOCK-026`，不再回退旧 run 锁；`LockChangeToLock` 目标损坏报错。
- 未做：Workbench 模块快照/manifest 写失败、部分其它 `WriteCrash("swallowed")` 仍记录后继续；这些不都改成可见部分失败结果。故保留 accepted（重点数据损坏路径已从静默改为可见）。

### SR-25
- 未触碰（S3 体验/性能，非本轮 accepted 列表要求）。

## 验证证据（最终）

- `cargo test --test iade receipt -- --nocapture`（workdir `app/core`）→ `3 passed; 0 failed`。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` → `PASS: ...` exit 0（含 SecurityRegressions）。
- `& 'C:\\Program Files\\Microsoft Visual Studio\\2022\\Community\\MSBuild\\Current\\Bin\\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal` → exit 0（NFStudio.CoreClient/App.Core/App 均产出）。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。
- `python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py -q` → `14 passed`。

## 本轮改动文件
- Core：`app/core/src/iade.rs`；Core 测试：`app/core/tests/iade.rs`。
- Windows：`IadeReceiptService.cs`、`IadeSigningService.cs`、`AtomicFile.cs`、`ProductionOrderService.cs`、`AppServices.cs`、`ServiceGraph.cs`、`MainWindow.xaml.cs`、`Pages/AiPage.xaml.cs`、`Pages/SettingsPage.xaml.cs`、`Pages/BoardPage.xaml.cs`、`Pages/MappingPage.xaml.cs`；测试：`app/windows/tests/NFStudio.App.Core.Tests/SecurityRegressions.cs`。

## 设计偏差
- 无新增依赖/无结构重写；SR-05 用回执自带公钥而非外部信任库（保持“本机签名不是第三方身份”的现有契约）。
- SR-22 采用内容 CAS 而非引入版本 schema 字段，避免改动订单 schema 与已有数据。
