# Windows IADE 审计 · L4 安全/信任 + L5 可靠性/性能 发现集

日期：2026-12-21（本轮取证 20:53–21:1x，Asia/Shanghai）
审计员：security-reliability（子代理）
范围：`app/windows/**`（WinUI 3 壳 / NFStudio.App.Core / NFStudio.CoreClient）及与 FFI 直接相关的 `app/core` 契约面（`ffi.rs` / `ops/mod.rs` / `iade.rs` / `local_model.rs` / `zipsec.rs`）。
方式：只读审计。未修改 `app/` 或任何受版本控制文件；所有脚本、harness、临时数据只写 `D:\NinFenz\.nf-logs\win-audit-2026-12-21\`。
判据：`framework.md`（S0 数据损坏/安全失守/必然失败；S1 主链失效或证据/台账失真；S2 明显体验/可维护代价；S3 建议项）。

**证据类型**：实测 = 本轮在本机跑的脚本/harness 输出；静态 = 源码锚点推导；未验证 = 没有跑成的部分。
harness 说明：`harness-portable` 直接 Compile-Include 引用仓库里的 `PortableService.cs` / `BackupService.cs`；`harness-signing` 引用 `IadeSigningService.cs` / `IadeReceiptService.cs` / `CoreClient.cs` 原文，NuGet 用本地缓存的 BouncyCastle.Cryptography 2.4.0。没有引用预编译 DLL。

## 0. 结论摘要

- **S0 × 1**：Portable Export 把 Ed25519 私钥、整份数据根（日志/state/配置）一起打进 zip，并在数据根同级留下永不清理的明文临时目录（实测）。
- **S1 × 5**：Portable Merge 可静默覆盖本地私钥（实测）；`IadeSigningService.Ensure` 在公钥缺失/钥匙损坏时静默重生成并覆盖私钥，历史回执全部失效（实测）；桌面 FFI 路径没有任何 capability grant / consent 闸，只有各 op 自己的 `confirm` 布尔值（静态，且大量 service 把 confirm 硬编码为 true）；Workbench ADE 直写只有前缀判断、可越界到同前缀兄弟目录并直接覆盖 artifact（静态）；ComboWorkbench / DomainPack 两个页面在 OnNavigatedTo 和按钮点击里同步跑 Python CLI（`WaitForExit(180000)`），冻结 UI（静态，已确认不是构造器）。
- **S2 × 15 / S3 × 4**，详见下表与正文。
- 台账口径复核：`async void` 43 处，其中 **33 处整段无 try/catch**（实测扫描）；裸 `catch { }` **62 处**（61 处单行 + `WorkbenchPage.xaml.cs:141` 一处多行，实测计数）。
- 也记录了被**否定**的假设（避免下游写错）：PackInstaller 的 pack id **不能**构成路径穿越（核心 `nf-pack` schema 把 id 钉死为 `^[a-z][a-z0-9-]{1,63}$`）；Combo/DomainPack 的 Python 调用用的是 `ArgumentList`（无参数注入）；AI API Key 不落盘；核心本地模型 endpoint 校验严格 localhost；`iade-receipt-verify` 确实只读、不再生成密钥。

| ID | severity | 类型 | 一句话 |
|---|---|---|---|
| SR-01 | S0 | 实测 | Portable Export 把 Ed25519 私钥等整份数据根打进可分享 zip，并在同级留明文临时副本永不清理 |
| SR-02 | S1 | 实测 | Portable Merge 的 base 缺失分支无备份覆盖本地文件——可换掉本机回执签名私钥，报告仍称成功 |
| SR-03 | S2 | 静态 | C# Portable/Backup 的 zip 处理绕过核心 zipsec：无上限（bomb）、秒级可预测恢复目录、半解压无回滚 |
| SR-04 | S1 | 实测 | IadeSigningService 在公钥缺失或钥匙损坏时静默重生成并覆盖私钥，旧回执立刻验签失败 |
| SR-05 | S2 | 实测+静态 | 回执验签只认当前本机私钥派生公钥（无 key id/公钥内嵌）；回执文件非只读、C# 创建非原子 |
| SR-06 | S1 | 静态 | Studio 的 FFI 直调没有 capability/consent 层，只有 op 自身的 confirm；多处 service 把 confirm 写死为 true |
| SR-07 | S1 | 静态 | Workbench ADE 直写用不带分隔符的 `StartsWith(root)` 做包含性判断，可越到同前缀兄弟目录并覆盖文件；无确认、无原子写、回滚仅内存 |
| SR-08 | S2 | 静态 | 订单 id 未校验即拼路径：`ProductionOrderService.SetParams`、`MappingPage.ReadOrder/OnArchive` 可 `..` 穿越读写 .json |
| SR-09 | S2 | 静态 | AiProvider 的 BaseUrl 只判非空：允许 http:// 明文发送 Bearer API Key，无 host 白名单，错误正文原样回显 |
| SR-10 | S2 | 静态 | SecurityService 的 Allow/Redact/Scan 全是演示页本地函数：Allow 全仓无执行面调用，Redact 漏 JSON 引号密钥/Bearer/sk-，Scan 未接入任何入口 |
| SR-11 | S3 | 实测+静态 | 核心路径生成的 Ed25519 私钥在 Windows 只有继承 ACL（Unix 才 chmod 0600）；C# 的 Harden 仅 C# 路径调用、写后才收紧且吞异常 |
| SR-12 | S3 | 静态 | PackInstaller 校验源与复制源之间存在 TOCTOU（未重核 tree）；id 穿越假设不成立（核心已校验 id） |
| SR-13 | S3 | 静态 | 崩溃日志/错误日志无脱敏、部分无轮转；AI 错误正文（含响应体 240 字）可能进日志 |
| SR-14 | S2 | 实测计数 | 43 个 async void 里 33 个整段无 try/catch；异常只能落到全局 UnhandledException（Handled=true 继续跑） |
| SR-15 | S1 | 静态 | ComboWorkbenchPage / DomainPackWizardPage 在 OnNavigatedTo 与所有按钮里同步跑 Python CLI，`WaitForExit(180000)` 冻结 UI（非构造器） |
| SR-16 | S2 | 静态 | Python CLI 桥接：ComboWorkbenchService 忽略进程退出码，任意带 schema 的 stdout JSON 都当成功返回 exit 0 |
| SR-17 | S2 | 静态 | 大量 UI 线程同步重活：整根 Export/Backup zip、Restore 解压、Batch 重放、IadePage.Refresh 全量 List+Stats |
| SR-18 | S2 | 静态 | 单实例/数据根锁 fail-open 且非原子（check-then-write、catch→true）；PID 复用可让正常启动静默 exit 2；--new-instance 实际走不通 |
| SR-19 | S2 | 静态 | HomePaths.DataHome 受限时静默落到程序目录第二数据根；迁移复制全部旧根；维护清理清不到父目录 temp（与 SR-01 叠加成永久泄漏） |
| SR-20 | S2 | 静态 | 15s 启动超时不取消加载；超时后任何 `Ensure()` 调用同步等 lock 冻结 UI；重试可无限堆积等锁线程 |
| SR-21 | S2 | 静态 | 批处理取消被报成 done（break 后未处理项没结果）；坏 jobs.json → List 空 → Upsert 清空全部 job；manifest 构造抛异常丢整批结果 |
| SR-22 | S2 | 静态 | 多处非原子覆盖写：SetParams、MappingPage.OnArchive、IadeReceiptService.Create；固定 .tmp 名多窗冲突；读改写无版本比较 |
| SR-23 | S2 | 静态 | WorkbenchCodeOps.DiffLines 是 O(n·m) 内存的整表 LCS，在 UI 线程对任意大小文件调用（10k×10k 行 ≈ 400MB int） |
| SR-24 | S2 | 实测计数+静态 | 62 处裸 catch 吞真失败：坏订单/坏 run 从地址解析静默消失、坏 recipe 让参数 schema 校验静默跳过、快照写失败仍称可回滚、恢复模式检测失效 |
| SR-25 | S3 | 静态 | Dataset/ObjectModeler/OrderDetail：未发现可证的 O(n²) 循环；问题是 O(n) 全量同步 core/渲染（每按钮、每次选择；长表全塞 TextBox） |

---

## L4 安全 / 信任

### SR-01 · S0 · 实测 — Portable Export 把 Ed25519 私钥与整份数据根打进 zip，并在同级留下永不清理的明文副本

**结论**：`PortableService.Export` 只跳过 `backups/`，把 root 下一切（`iade/keys/ed25519-private.pk8`、`logs/`、`crashes/`、`state/`、`settings.json`、`workbench-session.json` 等）复制进临时目录再打 zip；`PortablePage` 的 RootBox 默认值就是 `HomePaths.DataHome()`。临时目录建在 **数据根的父目录**（`TempDir`），全程不删除。`BackupService.Create` 同样把私钥打进备份 zip。

**证据**：
- `app/windows/src/NFStudio.App.Core/PortableService.cs:17-32`（`EnumerateFiles(root, "*", AllDirectories)`；仅 `relative.StartsWith("backups/")` 被跳过，:23）；:91-97 `TempDir`（`parent = Path.GetDirectoryName(Path.GetFullPath(root))`，`prefix + Guid`，无清理）；:113 `WriteBase` 也是非原子直写。
- `app/windows/src/NFStudio.App/Pages/PortablePage.xaml:7` `{x:Bind DefaultRoot}`；`PortablePage.xaml.cs:8` `DefaultRoot = HomePaths.DataHome()`，:19 `Export(RootBox.Text.Trim(), ZipBox.Text.Trim())`。
- `app/windows/src/NFStudio.App/Pages/BackupPage.xaml.cs:36` `Create(HomePaths.DataHome())`；`BackupService.cs:31-35` 只跳过 `backups\`。
- `HomePaths.RunMaintenance`（`HomePaths.cs:179-206`）只清 `root/tmp`、`root/backups`、startup 日志、crashes —— 清不到 root 父目录的 `nf-portable-*`。
- 实测（harness-portable，编译仓库源码）实际输出：

```
EXPORT_ENTRIES=.nf-portable.json,notes.txt,iade/keys/ed25519-private.pk8,iade/keys/ed25519-public.x509
AFTER_EXPORT_PARENT_DIRS=nf-portable-40e1b9f81f4b4a7293e799af2a651035|NFStudio
EXPORT_TEMP_HAS_PRIVATE_KEY=True
EXPORT_TEMP_HAS_NOTES=True
BACKUP_CONTAINS_KEY=True
```

**为什么重要**：Private key 能签本机 `nf-iade-receipt/1`（`iade.rs:1730-1766, 1795-1829`）和本机资产/目录签名信任链的“本机公钥”身份；用户只要用 Portable Export 把 zip 发给同事/另一台机器（该功能的用途），就同时交出了签名私钥。就算 zip 用完删掉，`%LOCALAPPDATA%\nf-portable-<guid>\iade\keys\ed25519-private.pk8` 的明文副本仍留在数据根外，不进备份、不进维护清理、不进用户预期。另有磁盘代价：Export 先整份复制（可能 GB 级）再 zip，数据根被复制两份。

**复跑**：`dotnet run --project D:\NinFenz\.nf-logs\win-audit-2026-12-21\harness-portable\harness.csproj -v q`（输出见上；每次运行在 `harness-tmp\run-*` 新建 root）。

**修复方向（建议，未实施）**：Export 用白名单/黑名单排除 `iade/keys`、`iade/receipts`、`logs`、`crashes`、`state`、`*.lock`、`local-providers` 等；临时目录放到 `root/tmp/` 内并在 finally 删除；Backup 同样排除 keys 或对 zip 加密。

### SR-02 · S1 · 实测 — Portable Merge 的 base 缺失分支无备份覆盖本地文件：一份 zip 即可换掉本地签名私钥，报告仍说成功

**结论**：`PortableService.Merge` 对每个 manifest 条目：本地存在且 hash 不同、且 `baseMap` 里没有该条（`baseHash.Length == 0`）时，直接 `Copy(temp, relative, target)` 覆盖本地文件，**不备份、不计入 conflicts**。`baseMap` 只记录“上次 Import/Merge 写过的基线”，首次使用（或任何从未走 Portable 的文件，如 `iade/keys/…`）都不在基线里。`Import(overwrite:true)` 同样直接覆盖冲突文件。最终返回 `Ok=true`、conflicts=0。

**证据**：
- `PortableService.cs:56-89`；关键分支 :72-79 `if (baseHash == localHash || baseHash.Length == 0) { Copy(...); nextBase[...] = ...; continue; }`；只有 :80-85 的“有 base 且三方不同”分支才 `File.Copy(target, backup, true)`。
- `PortableService.cs:45-50`（Import：`!File.Exists(target)` 直接 Copy；冲突 + overwrite 时 Copy）。
- 实测输出（同一个 harness 的第二个用例：zip 里 manifest 只含 `iade/keys/ed25519-private.pk8` → "ATTACKER-KEY"）：

```
MERGE_REPORT=True|三向本地优先合并；冲突前已备份|conflicts=0
PRIVATE_KEY_AFTER_MERGE=ATTACKER-KEY
BACKUPS_DIR_EXISTS_AFTER_MERGE=False
AFTER_MERGE_PARENT_DIRS=nf-portable-40e1...|nf-portable-mg-532f3cc1...|NFStudio
```

**为什么重要**：Portable 的卖点是“本地优先的三向合并、冲突前已备份”（页面文案 `PortablePage.xaml:16` 也这么写）。实际结果是：任何一份 Portable zip（同事/下载/同步目录）只要在 manifest 里列出本机从未 portable 过的文件，就会无备份覆盖。可覆盖对象包括签名私钥、`settings.json`、`workbench-session.json`、`iade/modules/*.json` 等。覆盖后报告“成功、冲突 0”，用户不会知道备份分支没走到。

**复跑**：同 SR-01 的 harness-portable 命令（第二段输出即 Merge 用例）。
**修复方向**：不存在 base 且本地 hash 不同 → 必须走备份+冲突；manifest 路径/文件名与白名单校验；拒绝或排除 keys/receipts 等安全敏感路径；`IsInside` 需对 reparse point 解析后判断（当前 :133-137 只是词法）。

### SR-03 · S2 · 静态 — C# Portable/Backup 的 zip 处理绕过核心 zipsec：无上限、可预测恢复目录、半解压不回滚

**结论**：核心的 zip 入口有整套硬化（limits、重名、symlink、压缩比、嵌套，`app/core/src/zipsec.rs:74-212`），但 C# 的 PortableService/BackupService 直接用 `System.IO.Compression.ZipFile`，没有 entry 数/大小/压缩比/重名/嵌套/加密检查；`Import/Merge` 先 `ExtractToDirectory(zipPath, temp)` 把**全部** entry 解到数据根父目录的 temp，再按 manifest 选择性 Copy（bomb 时解压已发生）；`Restore` 的目标目录是 `restore-yyyyMMdd-HHmmss`（秒级可预测），`ExtractToFile(target, true)` 直接覆盖；失败（越界 entry 抛异常）时先前的 entry 已解出，不回滚也不清理。

**证据**：
- `PortableService.cs:37-39` `Directory.CreateDirectory(temp); ZipFile.ExtractToDirectory(zipPath, temp);`；:58-60 Merge 同；之后才 `ReadManifest` 逐条 `IsInside`（:46,:68）。.NET 的 ExtractToDirectory 自带对 `..`/绝对路径的基本拒绝（所以简单 zip slip 不成立），但不做大小/条数/压缩比限制，也不管 Windows reparse point。
- `BackupService.cs:8-23`：:10 `dest = ... "restore-" + DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss")`（可预测、同秒同目录）；:16-18 词法 StartsWith 检查；:20 `entry.ExtractToFile(target, true)`；无 try/finally 清理。
- `PortableService.cs:17`、:91-97 的 temp 命名 + `Directory.CreateDirectory`（GUID 可预测性不是问题，问题是位置在 root 父目录且从不删）。

**为什么重要**：一个恶意/损坏 zip 可把用户磁盘写满（bomb 在 manifest 校验前已发生），或在恢复目录里埋半解压状态让下次“恢复成功”其实混入旧文件；同秒两次 Restore 共用目录，旧 entry 残留。数据根父目录的明文 temp 是所有 Export/Import/Merge 的永久泄漏（SR-01/SR-19）。

**复跑**：静态读 `PortableService.cs:35-60`、`BackupService.cs:8-23`；对照 `zipsec.rs:74-212`。
**未验证**：没有真的投喂 bomb / 越界 zip 到 `Restore`（避免对真实数据目录写入）；也没有测 reparse point 重定向。

### SR-04 · S1 · 实测 — IadeSigningService.Ensure 在公钥缺失或钥匙损坏时静默重生成并覆盖私钥，旧回执立刻失效

**结论**：`Ensure()` 只有在“私钥与公钥文件都存在”时才加载；加载失败一律被 `catch { }` 吞掉，然后**落入生成新钥分支**并用 `File.WriteAllBytes` 覆盖 `ed25519-private.pk8`。注释写“坏钥匙不静默覆盖；交给调用方报错”（:80），实际行为相反。只删掉公钥文件也会触发（条件 :70 要求两个都在）→ 旧私钥被换。无锁，多线程并发 `Sign/Ensure` 还可能生成两套钥匙互相覆盖。

**证据**：
- `app/windows/src/NFStudio.App.Core/IadeSigningService.cs:66-92`（:70 `if (File.Exists(_privateFile) && File.Exists(_publicFile))`；:78-81 空 catch；:83-91 生成 + `File.WriteAllBytes` 覆盖）。
- 与核心共用 key 目录：`IadeSigningService.cs:23-25` vs `app/core/src/iade.rs:1731-1734`（都是 `<home>/iade/keys/ed25519-private.pk8` 与 `ed25519-public.x509`）。C# 版虽未被页面调用（架构文档 §11.1 也这么说；全仓 grep `IadeReceiptService` 只有 AppServices 构造与 smoke），但 `AppServices.cs:143` 在启动时就 new 了它（构造函数不触 Ensure），任何 smoke/未来接线/测试触发 `Sign/PublicKeyBase64` 都会踩到。
- 实测（harness-signing）：

```
VERIFY_OK=True
RECEIPT_CREATED=True
RECEIPT_VERIFY_BEFORE=True
PUBKEY_CHANGED_AFTER_PUBLIC_DELETED=True
PRIVATE_KEY_CHANGED_AFTER_PUBLIC_DELETED=True
RECEIPT_VERIFY_AFTER_REGEN=False err=签名不匹配
PUBKEY_CHANGED_AFTER_CORRUPT=True
PRIVATE_KEY_NO_LONGER_CORRUPT=True
```

**为什么重要**：Ed25519 私钥一旦被覆盖，之前所有 `nf-iade-receipt/1` 回执与依赖该公钥的签名都无法再验签（回执验签只认本机当前钥匙，见 SR-05），且不可恢复（无备份）。一次“公钥文件被清理/杀软隔离/部分写入”就够。C# 版与核心版共用目录，使这个风险从“未用代码”升级为“随时可能被下一个调用者触发”。

**复跑**：`dotnet run --project D:\NinFenz\.nf-logs\win-audit-2026-12-21\harness-signing\harness.csproj -v q`。
**修复方向**：任一钥匙文件存在但不可读/损坏 → 抛错，绝不生成；只在两者都不存在时生成；生成用 tmp+rename 并先收紧 ACL；对 `Ensure` 加锁。

### SR-05 · S2 · 实测+静态 — 回执验签只认当前本机私钥派生公钥；回执非只读；C# 创建非原子

**结论**：核心 `iade-receipt-verify` 的验签公钥是 `receipt_public_key(home)` —— 从**当前本机私钥**现算（`iade.rs:1769-1785, 1851`）；回执 JSON 里没有 public key / fingerprint / key id。后果：(a) 换机/换钥（如 SR-04）后旧回执全部“签名不匹配”；(b) 谁能改写 `iade/keys/ed25519-private.pk8`（SR-01/SR-02 已给两条路径），就能任意签出“验签通过”的回执，验签无法区分“原本就我签的”与“拿到钥匙后补签的”；(c) 回执文件本身没有只读属性，C# `IadeReceiptService.Create` 用非原子 `File.WriteAllText` 写；核心版用 `atomic_write`（`iade.rs:1827`）。
已验证正面项：`iade-receipt-verify` 现在确实不生成密钥、缺钥报 `NF-IADE-007`（`iade.rs:1768-1774`），与文档 §11.1 / 债项所述一致。

**证据**：`app/core/src/iade.rs:1769-1785`、:1851；`app/windows/src/NFStudio.App.Core/IadeReceiptService.cs:37-44`（:43 直写）、:71（用 `_signing.PublicKeyBase64()` 本地公钥）；全仓 grep `FileAttributes|IsReadOnly|set_readonly` 在 Core/核心 iade 均无命中。
**为什么重要**：这是“本机签名不是第三方身份”的已知边界，但“验签公钥永远取当前私钥、回执不自带 key 标识”让回执的长期可验证性与防伪性都依赖同一个可被替换的文件（SR-01/02/04 都能替换它）。
**复跑**：静态锚点；实测部分见 harness-signing 的 `RECEIPT_VERIFY_BEFORE=True → AFTER_REGEN=False`。
**未验证**：没有在真实 `%LOCALAPPDATA%\NFStudio` 上跑核心 `iade-receipt-create/verify`（本机没有该数据根；不往真实用户目录写）。
### SR-06 · S1 · 静态 — Studio 的 FFI 直调没有 capability/consent 层，只有 op 自身的 confirm；多处 service 把 confirm 写死为 true

**结论**：架构文档/C# service 注释反复写“写 op：fs_write + capability edit + consent 由核心校验”。实际链路是 `CoreClient.Call` → `nf_app_core_call` → `ops::dispatch(op, params)`，**没有 grant / _meta.consent 的入口**（`ffi.rs:39-54` 只取 `op` 与 `in` object；`ops/mod.rs:188` 直接 match op）。`capability.rs` 的 `cap_check` 是独立只读 op，不由 `dispatch` 自动调用。MCP 侧的 consent/grant 在 Python ingress（`scripts/nf.py:2263-2292` 的 `Ingress({"require_consent_for_effects": True}, ...)`），Studio 不经过它。所以桌面链路的硬闸**只有**各 op 自己看的 `confirm==true`（以及 reason）；而 capability 注册表里的 `iade-*` 写 op（edit/export/import，共 24 个）在 Rust 实现里并不查 confirm（如 `iade_import_file` / `iade_annotate` / `iade_delete_document`，见 `app/core/src/iade.rs:739, 1169, 2381` 对应的 C# 调用均无 confirm 字段）。

**证据**：
- `app/core/src/ffi.rs:39-54`（req 只读 `op`/`in`；`ops::dispatch(op, &params)`，无授权步骤）；`app/core/src/ops/mod.rs:188-190`（`pub fn dispatch(op: &str, req: &Value)` 直接 match）。
- `app/core/src/capability.rs:148-189`（cap_check 只有显式调用才生效）；`protocol/capabilities.json` 把 24 个 `iade-*` 写 op 标成 edit/export/import/ccos/evidence。
- C# 硬编码 confirm 的实锚：`IadeWorkspaceService.cs:137-138`（`Restore(...) => Call("iade-restore", new ... ["confirm"] = true)`）——只有 `IadePage.xaml.cs:312-333` 的对话框是闸；`IadeWorkspaceService.cs:149-150` `DeleteDocument` / :155-156 `DeleteAnnotation` / :58-64 `UpdateBlock` / :49-56 `Annotate` 等根本没有 confirm 参数（页面 `IadePage.xaml.cs:200-217` 删除只有对话框，其余写直接点按钮）。
- `ComboWorkbenchService.cs:130-136` New/Edit 结尾固定 `"--confirm"`；:174 `CompatSave` 固定 `"--confirm"`；:175-176 `CompatAck` 固定 `"--confirm"`；:145-151 `Materialize` 固定 `"--write","--confirm"`；:154-161 `CreateOrder` 固定 `"--confirm"`。对应页面：仅 Materialize/CreateOrder/Ack 有确勾选框（`ComboWorkbenchPage.xaml.cs:340,356,547`），而 `OnNew`（:166-177）、`OnSave`（:179-190）、`OnCompatSave`（:494-502）**没有任何确认控件或对话框**，点按钮即写。
- `DomainPackWizardService.cs:166` `Install` 固定 `"--confirm"`（页面 `DomainPackWizardPage.xaml.cs:307` 有 InstallConfirmCheck 闸，这条是好的）。
- 对照：V6 页面一般确实先查 `ConfirmCheck.IsChecked` 再传 `true`（抽样：`QaPage.xaml.cs:217-229`、`CandidatesPage.xaml.cs:276-278`、`ProtectionLockPage.xaml.cs:160,174`、`EnvironmentPage.xaml.cs:280-284`），这部分闸在 UI 上成立。

**为什么重要**：(1) 注释/文档声称的“三重闸”在本路径只有一重（confirm），批准链/capability 语义对 Studio 不生效——审计台账若照注释写“已有 consent 闸”就是失真的；(2) confirm 是调用方传的布尔值，service 把它写死为 true 时，任何绕过页面的调用者（脚本、测试、后续接线、页面新增按钮忘记检查）都会无确认写入；(3) iade-* 这类老 op 连 confirm 都没有。
**复跑**：静态读上述锚点；`Select-String -Path app/windows/src/**/*.cs -Pattern 'confirm'` 对照页面。
**未验证**：没有启动 UI 实际点 `OnNew` 证明其写盘（静态已足够：service 层已固定 --confirm）。

### SR-07 · S1 · 静态 — Workbench ADE 直写：前缀判断无目录边界，可写到同前缀兄弟目录；无确认、非原子、回滚仅内存

**结论**：`WorkbenchPage.OnAdeApply` 对 artifact/code/dataset 节点直接 `File.WriteAllText(path, ...)`：只做 `path.StartsWith(root, OrdinalIgnoreCase)`，`root = Path.GetFullPath(HomePaths.DataHome())` **不带结尾分隔符** → `C:\...\NFStudio-evil\...` 也通过 `C:\...\NFStudio` 前缀检查。`node.Ref`/`step.Ref` 来自 `_adeView/_adeTaskSteps`（图节点），文档/模型输出可控。写入没有确认对话框（点击即写）、没有原子 tmp+rename、失败不回滚；多步 apply 中途抛异常会留下已写文件。`_adeHistory` 是内存栈；`OnAdeRollback` 先 `Pop()` 再写文件，写失败则该项永久丢失；会话落盘 `SaveSession` 的 catch 静默，重启后回滚栈（最多 20 层）可能为空。

**证据**：
- `app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml.cs:2258-2335`（:2277-2280 `StartsWith(root)` + `File.WriteAllText(path, step.Text)`；:2322-2329 同样；:2310 只报 `applied/N`）。
- :2403-2412（`var item = _adeHistory.Pop();` → :2409 `File.WriteAllText(item.ArtifactPath, item.Before)`，无 try）；:127-145（SaveSession 的裸 catch，注释“落盘失败不阻塞编辑”）；:522-538（模块快照写失败 catch，却仍提示“可回滚模块运行”）。
- 回滚栈定义/入栈见 :2282、:2294、:2331 等。

**为什么重要**：这是 Workbench 里**绕过核心**的直写路径（不经 core 的 digest / 原子写 / 权限闸），路径边界还能被同前缀目录绕过；一份带 artifact 节点 Ref 的导入文档即可让 `BlockText.Text` 内容覆盖到数据根以外同前缀目录的任意已存在文件。失败/崩溃后回滚依赖内存 + 可能静默不落盘的会话文件。
**复跑**：静态 read `WorkbenchPage.xaml.cs:2258-2412`。
**未验证**：没有构造带恶意 Ref 的文档实际点 Apply。

### SR-08 · S2 · 静态 — 订单 id 未校验即拼路径：SetParams 与 MappingPage 可用 `..` 穿越读写 .json

**结论**：同文件已经有 `SafeOrderId`（`ProductionOrderService.cs:628-629`：必须 `po_` 开头且不含 `/\\.`），但只用于锁相关路径（:635）。`SetParams(orderId, …)` 从未校验 id 直接 `Path.Combine(_root, orderId + ".json")` 读→`order-edit`→写回；`MappingPage.ReadOrder/OnArchive` 从文本框取 id 拼 `Path.Combine(root, "orders", id + ".json")` 并 `File.WriteAllText` 回写，同样无校验。`ResolveCurrentLock` 还信任订单 JSON 里的 `lock_path`/`run_dir` 做 `Path.Combine(DataRoot, rel)`（:647-657），无包含性检查。

**证据**：`app/windows/src/NFStudio.App.Core/ProductionOrderService.cs:538-578`（:540 `var path = Path.Combine(_root, orderId + ".json");`；:577 写回）；`MappingPage.xaml.cs:326-342`、:344-364（:331、:354）；:632-660（lock_path/run_dir）。对比 :628-629、:635-637 的 SafeOrderId 用法。

**为什么重要**：`_paramOrderId` 来自 `OrderDetailPage.Load` 读到的 `doc["id"]`（`OrderDetailPage.xaml.cs:109, 566`），而订单文件可经 Portable/同步/他人材料进入数据根。恶意 `id` 形如 `..\..\somewhere\x` 时，SetParams 读目标 .json（须是顶层 object 且 `state=="draft"` → 调 `order-edit` 成功）然后写回；MappingPage 的 id 直接来自文本框。可读任意 .json（报错文本还会回显）；满足结构时写回。
**复跑**：静态锚点。**未验证**：没有构造穿越 id 实测（需真实 core 或手工构造 draft，写入会污染 scratch 外路径，未做）。

### SR-09 · S2 · 静态 — AiProvider BaseUrl 只判非空：允许 http:// 明文发 Bearer API Key，无 host 白名单

**结论**：`AiProviderConfig.IsConfigured` = `NetworkEnabled && BaseUrl.Length > 0 && Model.Length > 0`；`OpenAiCompatibleProvider` 直接 `BaseUrl.TrimEnd('/') + "/chat/completions"`，不校验 scheme/host；`request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _config.ApiKey)`。`SettingsPage` 让用户自由输入 BaseUrl，没有任何 https 提示/拒绝/allowlist。HttpClient 超时 30s（:39-40，OK）。错误分支把响应体前 240 字原样放进 `AiResult.Error` → 上 UI/可能进日志。正面结论：API Key **不落盘**（`AppServices.AiConfig` 是内存静态对象 `AppServices.cs:74`；`SettingsPage.xaml.cs:28-31` 从 PasswordBox 写入；全仓 grep `ApiKey` 仅 4 处，无序列化落盘；AI 页面也没有写 key 的日志）。

**证据**：`app/windows/src/NFStudio.App.Core/AiProvider.cs:9-16, 39-40, 47, 59-64, 70`；`app/windows/src/NFStudio.App/Pages/SettingsPage.xaml.cs:26-35`、:16（“API Key 不落盘”）。
**为什么重要**：用户把 BaseUrl 填成 `http://…`（自建网关常见）时密钥明文走网；任何一个被错配/被改的 BaseUrl 可收走 API key 与整段 prompt/正文（AiPage 会把正文前 6000 字发给 endpoint，`AiPage.xaml.cs:27-29`）。无 allowlist 意味着“默认离线”只靠 `NetworkEnabled` 与 UI 文案，不是技术边界。
**复跑**：静态。**未验证**：未发真实 HTTP 请求测（不需要，构造上必然 HttpRequestMessage 支持 http）。

### SR-10 · S2 · 静态 — SecurityService 的 Allow/Redact/Scan 是演示性本地函数，不构成控制

**结论**：`SecurityService.Allow` 的白名单只被 `SecurityPage` 的按钮文案引用（全仓 grep 只有 SecurityPage:9 的实例与 :26-29 的演示），任何真正的 op 调用面都不检查它；`Redact` 只有 SecurityPage 手动按钮（:22），不用于日志、崩溃、AI 错误、导出；`Scan` 同样只在 SecurityPage 手动。Redact 正则漏掉 JSON 引号形式（`"api_key": "sk-…"` 因为 key 后有引号不会匹配）、`Bearer …`、独立 `sk-…`、`password`、连接串。

**证据**：`app/windows/src/NFStudio.App.Core/SecurityService.cs:10-34`；`SecurityPage.xaml.cs:9,22,26-29`；grep `SecurityService`/`\.Redact\(` 仅命中 SecurityPage 与定义。`AiPage.xaml.cs:28` 把正文 + 指令直接拼 prompt，无 Scan；`App.xaml.cs:82-84` 的 crash log 无 Redact。
**为什么重要**：这是“看起来有安全面”的假保证。文档 §Security 把它们列为能力；实际不接任何执行面，读审计的人容易误以为注入扫描/脱敏在生效。
**复跑**：`Select-String -Path app/windows/src -Include *.cs -Pattern 'SecurityService|\.Redact\(' -Recurse`。

### SR-11 · S3 · 实测+静态 — Ed25519 私钥 Windows ACL：核心路径默认继承；C# Harden 只在 C# 路径生效、写后才收紧、异常吞

**结论**：Rust 核心（页面真正用的 `iade-receipt-create`）写私钥只用 `fs::write`，`#[cfg(unix)] chmod 0600` 在 Windows 不生效，没有 ACL 收紧代码（`iade.rs:1730-1755`，:1749-1754）。C# `HardenPrivateKey` 只在 C# `Ensure` 里被调：先 `File.WriteAllBytes` 写明文（继承父目录 ACL）再 `SetAccessControl`（TOCTOU 窗口）；`catch { }` 吞掉失败；它也不会在核心生成钥匙后运行。实测：C# Harden 生效后的 key ACL 正确（`AreAccessRulesProtected=True`，仅当前用户 FullControl）；未在真实数据根上实测核心路径的 ACL（本机没有 `%LOCALAPPDATA%\NFStudio`）。

**证据**：`app/core/src/iade.rs:1730-1766`；`IadeSigningService.cs:66-92, 94-114`（:110-113 空 catch）；harness 目录实测 ACL：
```
Owner : 流念\Monyeah777
AreAccessRulesProtected : True
AccessToString : 流念\Monyeah777 Allow FullControl
```
**为什么重要**：准确说，`%LOCALAPPDATA%\NFStudio\iade\keys` 继承的是用户配置目录的默认 ACL（通常只有当前用户、SYSTEM、Administrators），**不是 Everyone 可读**；所以标准威胁是管理员/SYSTEM/备份/同用户其他进程可读——风险显著低于 SR-01 的“随 zip 出厂”，因此定 S3。但两套路径的 ACL 策略不一致，C# 的 Harden 也不覆盖目录本身。
**复跑**：静态锚点；实测 ACL 命令：`Get-Acl <key> | fl Owner,AreAccessRulesProtected,AccessToString`（harness-tmp\sign-* 目录）。

### SR-12 · S3 · 静态 — PackInstaller：verify 与复制源之间的 TOCTOU；id 穿越假设不成立（已否定）

**结论**：`PackInstaller.Install` 先 `_client.Call("pack-verify", {root: full(source)})`，成功后才 `CopyDirectory(source, tmp)` + `Directory.Move(tmp, target)`；两次读源之间没有重核 tree/digest，源目录或 `nf-pack.json` 可在验证后被换掉（TOCTOU）；`CopyDirectory` 用 `EnumerateFiles(AllDirectories)` 不排除 reparse point（可把源里 junction 指向的外部内容复制进安装目录）；tmp 目录在 root 内，崩溃残留。**被否定**：`id` 直接拼 `Path.Combine(root, id)`（:34）看起来像穿越，但核心 `pack_verify` 会按 `nf-pack.schema.json` 校验 id（`^[a-z][a-z0-9-]{1,63}$`，`app/schema/nf-pack.schema.json:22-25`），verify 失败即返回（:38-39）→ 合法 id 不可能含路径分隔符。所以这条**不是**路径穿越漏洞。

**证据**：`app/windows/src/NFStudio.App.Core/PackInstaller.cs:34-53, 56-66`；`app/core/src/ops/pack.rs:244-284`；`app/schema/nf-pack.schema.json:22-25`。
**为什么重要**：TOCTOU 让“验证的是 A、装的是 B”；但前提是攻击者能在 verify 与 copy 之间改源目录（本地用户目录）。定 S3。
**复跑**：静态。**未验证**：未实测竞态。

### SR-13 · S3 · 静态 — 崩溃/错误日志无脱敏，部分无轮转

**结论**：`StartupDiag.WriteCrash` 把 `ex.Message` 与完整 `ex.ToString()`（含堆栈）写入 `crashes/crash-*.json`；`App.xaml.cs:82-84` 把整个异常 append 到 `workbench-crash.log`（无轮转）；`WorkbenchPage.xaml.cs:985` 写 `workbench-error.log`（无轮转）；`StartupDiag.Mark` 的 extra（activation args 只取文件名、data_source、abi）本身较克制，但无脱敏。AI 失败时 `AiProvider.cs:70` 的错误含响应体前 240 字，若上抛进崩溃日志就会落盘。

**证据**：`app/windows/src/NFStudio.App.Core/StartupDiag.cs:47-64`；`app/windows/src/NFStudio.App/App.xaml.cs:77-89`、:29-33（BootDebug 写 NFSTUDIO_HOME 到 %TEMP%，仅环境变量=1）；`WorkbenchPage.xaml.cs:981-987`。
**为什么重要**：正文、prompt、响应片段、账号路径可能进日志，而日志会随 `RunMaintenance` 之外的路径保存/发给他人（crashes 文件夹本身也被 SR-01 打进 Portable/Backup）。定 S3。
**复跑**：静态。
---

## L5 可靠性 / 性能

### SR-14 · S2 · 实测计数 — 43 个 async void 里 33 个整段无 try/catch

**结论**：用脚本按花括号配对扫全量 C# 源（`bin/obj` 除外），`async void` 43 个，其中 33 个整段无 `try`；有 try 的 10 个里 1 个（`AiPage.OnGenerate`）只有 try/finally 无 catch。异常只能走 `Application.UnhandledException`（`App.xaml.cs:77-89`：写 crash、弹 ContentDialog（async void 的 ShowUnhandledAsync，自己 catch）、`args.Handled = true` **继续运行**）。没有局部恢复：已改的内存/UI 状态不回滚、按钮禁用不一定恢复（只有 AiPage 有 finally），用户只看到“发生未处理错误”。重灾区：`IadePage` 15 个 async void 中只 1 个（OnVerify, :494）有 try；`WorkbenchPage` 10 个中 5 个无 try；`ImportPage.OnDrop/OnBrowse`、`TranslatePage` 3 个、`ValidationPage.OnAiReview`、`StylePage.OnTransfer`、`BatchPage.OnRun`、`BoardPage.OnQueue/OnRetry/OnReplay`、`CcosPage.OnImport`、`MainWindow.OnRootGridLoaded` 都是。

**证据**：脚本 `.nf-logs\win-audit-2026-12-21\asyncvoid-scan.ps1` 实际输出 `TOTAL=43 / NO_TRY=33`（逐条清单在脚本输出里，如 `Pages\IadePage.xaml.cs:52,200,297,312,335,352,364,376,393,410,422,434,446,524`；`Pages\WorkbenchPage.xaml.cs:541,634,1234,1911,2548,2743`；`Pages\BatchPage.xaml.cs:28` …）。`AiPage.xaml.cs:17-37`（try/finally 无 catch）。
**为什么重要**：UI 事件里 await 之后的任何 I/O / core / 反序列化异常都变成全局弹窗，且状态未必可恢复（例如 picker 返回后的响应、`JsonNode.Parse` 的 InvalidOperationException 等在 33 个函数里没有兜底）。`Handled=true` 让进程继续以可能不一致的状态跑。
**复跑**：`pwsh -File D:\NinFenz\.nf-logs\win-audit-2026-12-21\asyncvoid-scan.ps1`。

### SR-15 · S1 · 静态（已确认） — ComboWorkbench / DomainPack 页面在 OnNavigatedTo 与按钮点击同步跑 Python CLI，WaitForExit(180000) 冻结 UI

**结论**：**不是构造器**（两页 ctor 只 `InitializeComponent`：`ComboWorkbenchPage.xaml.cs:36-39`、`DomainPackWizardPage.xaml.cs:24-27`），但同步阻塞在**导航和每一次操作**：
- `ComboWorkbenchPage.OnNavigatedTo`（:55-62）→ `LoadCatalog`（:69-79）→ `svc.Catalog()`；接着 `RefreshList`（:194-217）→ `svc.List()`；连本次导航就是两个同步 python 进程。
- 每个按钮都是 sync void → `svc.Solve/New/Edit/Materialize/…`（:147-577 全是）。
- `DomainPackWizardPage.OnNavigatedTo`（:43-52）→ `LoadDrafts`（:61-66）→ `svc.List()`；`Show/Check/New/Copy/Edit/Validate/Install/Repo/Templates` 皆同。
- `ComboWorkbenchService.Run`（:60-116）与 `DomainPackWizardService.Run`（:55-112）最终 `proc.WaitForExit(180000)`（:87 / :83）；调用线程就是 WinUI UI 线程，无 `Task.Run`、无进度、无取消。超时后 `proc.Kill(true)` —— 最长冻结 180 秒。子进程输出已先用 `ReadToEndAsync` 起读再 Wait（:85-86 / :81-82），没有经典重定向死锁；`ArgumentList` 逐参（:76-80 / :71-76）正确，**无参数拆分/注入**。
- 另：`FindRepoRoot` 会向上遍历 `AppContext.BaseDirectory` 与 `Environment.CurrentDirectory` 找 `scripts/nf.py`，并信任环境变量 `NF_REPO_ROOT`/`NF_PYTHON`（:27-47）；若程序放在用户可写目录，祖先/CurrentDirectory 的 nf.py 可被替换执行。

**为什么重要**：只要本机有 Python 但 CLI 慢/卡（大 selection、磁盘慢、CLI bug），点开这两页就整窗“未响应”最多 3 分钟，用户无法取消，任务管理器才能结束；而且每次选择/刷新都重复起进程。这是可复现的主链体验失效。
**复跑**：静态锚点（上述行号）。**未验证**：未实机打开页面计时（本机没有构建好的完整 WinUI 运行环境；纯静态可证）。
**修复方向**：页面改 async，服务用 `Task.Run` + CancellationToken + 异步 WaitForExitAsync，进度与取消按钮。

### SR-16 · S2 · 静态 — Python CLI 桥接：ComboWorkbenchService 忽略进程退出码，任意带 schema 的 stdout JSON 都被当成功

**结论**：`ComboWorkbenchService.Run` 在解析出 `node is JsonObject okObj && okObj["schema"] is not null` 时直接 `return new CoreResponse(true, 0, okObj, null)`（:96-97）——从不检查 `proc.ExitCode`，也不看 `okObj["ok"]` 或 verdict；而 `DomainPackWizardService.Run` 用的是 `new CoreResponse(proc.ExitCode == 0, proc.ExitCode, okObj, null)`（:92-93）。若 CLI 以非零退出但 stdout 仍是带 `schema` 的报告对象（校验失败报告/错误 envelope 带 schema 的情形），Combo 页面会显示成功。另外两条桥都只取 max 400 字 stdout+stderr 作错误消息；不检查 stderr 是否含敏感路径。

**证据**：`app/windows/src/NFStudio.App.Core/ComboWorkbenchService.cs:81-116`（:96-97）；`DomainPackWizardService.cs:77-112`（:92-93）；注意 `ComboWorkbenchService.cs:98` 只把 `ok===false` 的 JSON 当失败。
**为什么重要**：写操作的“成功/失败”判定错位：退出码非零但还输出 schema 报告时（或 CLI 被替换/版本漂移时）Studio 会把失败当成功，页面状态“已保存/已建单”与磁盘事实可能不一致。
**复跑**：静态。**未验证**：未用真实 CLI 构造“非零退出+schema JSON”响应实测。

### SR-17 · S2 · 静态 — 其它 UI 线程同步重活：整根 zip/解压、Batch 重放、全量 List/Stats

**结论**：除 SR-15 外，以下都在 UI 线程同步执行（都是 sync `void` 事件处理器，或 `OnNavigatedTo`）：
- `PortablePage.OnExport/OnImport/OnMerge`（`PortablePage.xaml.cs:15-43`）→ 整份数据根复制+zip；`BackupPage.OnCreate`（:32-43）→ 整根 zip；`OnRestore`（:14-30）→ 解压+写。
- `BatchPage.OnReplay`（:20-26）→ `BatchJobService.Replay` 整批 import/assemble/export（`OnRun` 用 Task.Run 是对的，:41）。
- `IadePage.Refresh`（:94-122）→ `List()` + `Stats()` 同步；`OrderDetailPage` 的 DryRun/CanBuild/Explain/Load 都是 sync `_client.Call`；`DatasetPage` 的每个按钮都是 sync core 调用。
- `MappingPage.OnArchive`/`MergePage.OnMerge`/`SharePage` 直接同步 File.ReadAllText/WriteAllText（`MappingPage.xaml.cs:344-364`、`MergePage.xaml.cs:13-27`）。
- `BoardPage` 构造器调用 `Refresh`（:14-28 → ProjectStore.List + PackStore.List + JobStore.List 同步读盘）。
- `SettingsPage.RefreshCore` 调 `AppServices.Ensure()`（:56-65）——首次加载期间会在 UI 线程等 `Gate`（见 SR-20）。

**为什么重要**：数据根一旦有较多文件/较大导出（数据根含导出产物、文档、备份），这些操作会把整个窗口冻住几十秒到数分钟；没有进度、取消、后台线程。
**复跑**：静态 read 上述锚点。**未验证**：没有真实数据量下的耗时测量。

### SR-18 · S2 · 静态 — 单实例/数据根锁 fail-open 且非原子；PID 复用可让正常启动静默 exit 2；--new-instance 走不通

**结论**：
1. `App.TrySingleInstance` 的 `catch (Exception ex) { Mark(...); return true; }`（`App.xaml.cs:129-133`）——AppInstance 不可用时**放行**，唯一防线落到数据根文件锁。
2. App 构造器 `catch (Exception ex)`（:58-63）记录 crash 后**继续** `InitializeComponent` 与 OnLaunched，跳过 AcquireLock（锁在 :48-53 inside try）→ 无锁也要启动。
3. `HomePaths.AcquireLock`（:113-143）是 `File.Exists → ReadAllText → Process.GetProcessById(pid).HasExited → WriteAllText(tmp) → File.Move(tmp, path, true)` 的 TOCTOU：两个同时启动都读到无锁/死 pid → 都写入自己的 pid → 都返回 true；没有 `FileMode.CreateNew`/Named Mutex/文件锁。最后 `catch { return true; }`（:142）——任何 I/O 错误都放行。
4. 只判 `pid` 是否存活：Windows PID 重用后，旧锁里的 pid 命中无关进程 → `AcquireLock` 返回 false → App 构造器 `Environment.Exit(2)`（:48-53），**无任何提示**；反过来，任何同用户进程写入一个含存活 pid 的 `.instance.lock` 都能阻止启动（本地 DoS）。
5. `HeartbeatLock`（:145-163）每 30s 用 `File.WriteAllText(path, ...)` 非原子覆写锁文件 → 另一实例启动时可能读到截断 JSON → `catch { }` → 视为无锁并抢锁成功。
6. `--new-instance` 会在 `TrySingleInstance` 被跳过（:101-105），但随后仍走 `AcquireLock`；主实例存活时直接 `Environment.Exit(2)` —— 该参数实际无效。

**证据**：上述行号；`App.xaml.cs:47-56`、:98-134；`HomePaths.cs:113-176`；`App.xaml.cs:113-116`（redirect 的 `GetAwaiter().GetResult()` 在 UI 线程，可接受）。
**为什么重要**：两个实例同时写一个数据根 = core 的写文件（无跨进程锁）+ 非原子 C# 写入并发；轻则丢更新、重则文件损坏。PID 复用让“杀进程后下次启动”可能永远 exit 2（只能删锁文件，用户不知道）。
**复跑**：静态。**未验证**：未实测双开（会改真实数据目录，且 UI 需完整环境）。

### SR-19 · S2 · 静态 — HomePaths.DataHome 静默第二数据根；迁移/维护边界

**结论**：
- `DataHome()` 在 localappdata/portable/appdir 根创建失败时，静默改用 `AppContext.BaseDirectory/NFStudioData`（:37-48），返回值不告诉调用方 source 变了；App 的 StartupNotice 只显示迁移提示，不显示 root 来源（`App.xaml.cs:43-44` + StartupNotice 仅 migrate 结果）。同一用户可能上午用 `%LOCALAPPDATA%\NFStudio`、下午用程序目录下的一份 —— 两份数据根分裂。
- 若程序装在 Program Files，`AppContext.BaseDirectory` 通常不可写 → fallback 里 `Directory.CreateDirectory(fallback)` 直接抛（:43）→ 构造器 catch → 继续 → 后续到处 DataHome 再抛 → 每次操作崩。
- `MigrateLegacyIfNeeded`（:79-110）复制旧根除 logs/cache 以外**所有**文件（含 keys、backups、tmp、.instance.lock），使用 `File.Copy` 非原子；中途抛异常后 marker 不写 → 下次再跑；只跳过 `logs/`、`cache/` 的字符串前缀（:93）——任何错误都会丢部分迁移（返回消息给 StartupNotice，但 UI 只在启动横幅显示一次）。
- `RunMaintenance`（:179-206）的清理：`tmp` 7d、`backups` 30d、`logs/startup-*` 30d、crashes 留 20。**清不到** PortableService 的父目录 temp（SR-01/SR-03）和 BackupService.Restore 的 `restore-*` 目录（在 zip 旁边）→ 这些永久留存；`backups` 30d 清理会把用户唯一备份静默删掉（无 UI 提示）。

**证据**：`HomePaths.cs:28-49, 79-110, 179-206`；`PortableService.cs:91-97`；`BackupService.cs:10`。
**为什么重要**：数据根唯一性是 v1 契约（`LayoutSchema` 注释）；静默 fallback 让用户“数据丢了”的投诉找不到根因。清理覆盖面与临时目录位置不匹配，泄漏无上限。
**复跑**：静态。

### SR-20 · S2 · 静态 — 15s 启动超时不取消加载；超时后同步 Ensure 冻结 UI；重试可堆积等锁线程

**结论**：`MainWindow.BeginStartupAsync` 用 `var timeout = Task.Delay(15000)` + `Task.WhenAny(ensureTask, timeout)`（:76-88）：超时只是不再等，**不取消** `ensureTask`（`Task.Run(() => AppServices.Ensure())`），会继续占 `AppServices.Gate`。之后：
- `AppServices.Ensure()`（:80-97）在 `lock (Gate)` 里做整段 core 加载；**任何页面/按钮同步调 `Ensure()`（如 `SettingsPage.RefreshCore`、`IadePage.Refresh`、许多页面构造器）在 UI 线程直接等 `Gate`** → 首次加载慢时 UI 线程被钉住，15s 超时形同虚设。
- “重试”按钮（`MainWindow.xaml.cs:155-162`）把 `_startupStarted=false` 后再 `BeginStartupAsync` → 又 `Task.Run(() => Ensure())`，多个线程池线程同时等 `Gate`；`AppServices.Ensure` 内还有测试用 `NFSTUDIO_FAULT_SLOW_CORE_MS` 的 `Thread.Sleep(slowMs)`（:87-88，在 lock 内）——可被环境变量放大成无限等锁。
- 超时后 `ContinueWith`（:93-104）在 ensure 完成时在 Dispatcher 更新 UI 并设 `StartupBanner.IsOpen=false`，但没有重置某些状态（`_startupStarted` 保持 true）。
- `AppServices.EnsureCore` 的失败路径是事务式（局部构造→一次性发布→catch dispose，:137-265）——这点是好的；`Ensure()` 无锁快路径 `if (Workbench is not null) return true`（可见性：无 volatile/fence，理论重排风险，实践上引用发布够用）。

**证据**：`MainWindow.xaml.cs:67-142`、:93-104、:155-162；`AppServices.cs:80-97`（:87-88、:82 快路径）、:100-265。
**为什么重要**：加载慢/挂起（缺 DLL 的 SMB 路径、杀软扫描、15s+）时，用户点任何按钮都可能把本来可响应的窗口卡死；无取消、线程堆积。定 S2。
**复跑**：静态。**未验证**：没实测慢核注入。

### SR-21 · S2 · 静态 — 批处理取消被报成 done；坏 jobs.json 静默清空全部 job；manifest 构造异常丢整批结果

**结论**：
- `BatchJobService.Run` 循环 `if (!controller.Wait()) break;`（:43）→ 被 Cancel（或暂停期间取消）时直接跳出，剩余项**没有 result**。`BoardJobService.Run` 随后：`job.Status = result.Results.Count(r => !r.Ok) == 0 ? "done" : "partial";`（`JobStore.cs:83`）→ 取消的 job 全显示 `done`；`_cancelled` 从未写进 job 状态。`BatchPage` 也只看 `Results.Count(ok)/Results.Count`。
- `JobStore.List`：`catch { return Array.Empty<JobRecord>(); }`（`JobStore.cs:40-41`）；`Upsert` 先 `List()` 再写（:52-58）→ jobs.json 只要一次损坏（非原子 WriteAllText 造成：:47、:57），下一个 Upsert 就把它覆盖成只含当前 job 的列表，旧历史全部丢失且无提示。
- `BatchJobService.Run` 末尾组 manifest 时对每项 `Sha(r.Path)`（:78）：任一项源文件不可读/被锁 → 抛异常，此时前面所有结果只在内存、manifest 不写；`BatchPage.OnRun` 是 async void 无 try（SR-14）→ 全局弹窗，`StatusText` 也不更新。manifest 用 `File.WriteAllText` 非原子（:81）。
- `BatchController.Wait` 是 `ManualResetEventSlim.Wait()`：暂停时占住正在跑批的 `Task.Run` 线程池线程（无超时）——用户不 Resume 就一直占；多个 BoardPage 操作可叠加。

**证据**：`BatchJobService.cs:8-21, 35-83`；`JobStore.cs:35-60, 75-94`；`BatchPage.xaml.cs:20-45`；`BoardPage.xaml.cs:37-50`。
**为什么重要**：批处理台账是“任务中心/看板”的事实来源；取消被写成 done 会让用户以为剩余文件已处理；坏 JSON 清空历史是真实数据丢失路径。
**复跑**：静态。**未验证**：未实跑取消/坏文件用例。

### SR-22 · S2 · 静态 — 非原子覆盖写 / 固定 .tmp 名 / 读改写无版本比较

**结论**：
- `ProductionOrderService.SetParams` :577 `File.WriteAllText(path, text, ...)` 直接覆盖订单文件（同文件其它路径如 CreateDraft :153-157 用 GUID tmp + Move）；崩溃/磁盘满留半截 JSON；而且先读后写无 CAS/版本比较 → 并发 lost update。
- `MappingPage.OnArchive` :354 `File.WriteAllText(path, updated.ToJsonString(WriteIndented=true))` 直接覆盖 orders/<id>.json，绕开 core 的 canonical 顺序 + 原子写。
- `IadeReceiptService.Create` :43 非原子（核心版是 `atomic_write`，`iade.rs:1827`）。
- `WorkbenchSessionStore.Save` :57 固定 `_path + ".tmp"`；`WorkbenchLayoutStore.SaveAt` :114-116 固定 `path + ".tmp"`；`AppSettings.Save` :57 `FilePath + ".tmp"`；`HomePaths.EnsureLayout` :73 `layout + ".tmp"` —— 固定 tmp 名，两个窗口/两个实例同时写会撞名（WinUI 支持 `App.OpenWindow` 多窗，同一进程虽然共享 UI 线程，但 async 片段/后台 Timer 可交错）。
- `WorkbenchPage.OnAdeApply` 全部直接 WriteAllText（SR-07）。
**证据**：上述行号。**为什么重要**：写入失败=半截文件是 S0 级数据损坏的种子；订单/回执/会话是用户不可重建的资产。
**复跑**：静态。

### SR-23 · S2 · 静态 — WorkbenchCodeOps.DiffLines：O(n·m) 内存的整表 LCS，在 UI 线程对任意大小文件调用

**结论**：`DiffLines` 分配 `int[a.Length+1, b.Length+1]` 并双层循环（`WorkbenchCodeOps.cs:9-28`）。10,000 行 × 10,000 行 → 10^8 个 int ≈ 400 MB，时间同量级；几十个文件/整本书（几万行）直接 OOM 或 UI 数分钟无响应。调用点都在 `WorkbenchPage` 的 UI 线程同步路径（Apply artifact/claim/annotation/block：:2281-2307、:2330、:2346、:2362-2363、:2396；rollback 同样），差异文本还会全量塞进 `AdeDiffText.Text` / 写入 session（`SaveSession` 把 `Diff` 持久化：`WorkbenchSessionStore.cs:57-59`）。
**证据**：`app/windows/src/NFStudio.App.Core/WorkbenchCodeOps.cs:9-28`；`WorkbenchPage.xaml.cs:2281, 2293, 2330, 2345, 2362-2363, 2396`。
**为什么重要**：只有几 KB 的代码没事，但 Workbench 的 artifact 是任意文本文件（书稿/长文档），无行数上限；一个几万行的文件就可能卡死/OOM。
**复跑**：静态。**未验证**：未实测大文件。

### SR-24 · S2 · 实测计数+静态 — 62 处裸 catch 吞真失败（重点：ProductionOrderService / Workbench / HomePaths / StartupDiag）

**结论**：全量扫描 `catch { }` 单行 61 处 + `WorkbenchPage.xaml.cs:141` 多行 1 处 = 62。按目录：`App.xaml.cs` 13、`WorkbenchPage.xaml.cs` 12、`ProductionOrderService.cs` 9、`HomePaths.cs` 8、`StartupDiag.cs` 4、`MainWindow.xaml.cs` 4、`RecipeCardService.cs` 3 等。会吞掉真实失败的具体点：
- `ProductionOrderService.BuildAddressStore` :428/:440/:465 `catch { }`：单个坏订单、坏 revision、坏 run.json 被**静默跳过** → 地址解析输出“找不到对象”，而不是“数据损坏”。且整个方法每次都全量枚举 orders//revisions//runs/*/run.json 并读全文，对每个 run 再调一次 core `canonical`（:452）——O(N) 全量读盘 + O(N) 跨语言调用。
- `FindRecipeDoc` :510 吞掉坏 recipe → `ParamsView` 找不到 schema 返回 `has_schema=false`（:520-521），`SetParams` 的 `if (schema is not null)` 校验块被整体跳过（:553-564）→ 参数校验静默失效。
- `ReadJsonObject` :624-625 任何异常→null：`ResolveCurrentLock` 把“head.json 损坏”当“不存在”，回退到旧 run 锁（:644-660），不告警。
- `WorkbenchPage.xaml.cs:534-538` 模块快照写失败被吞，仍写 StatusText“可回滚模块运行”；:916-920 manifest 写失败被吞但后续用内存 `_lastAssetManifest`；:744/765 搜索历史；:1718 agent run 保存；:2541 provenance 写失败。
- `StartupDiag.BeginBoot` :88 `catch { return false; }` → 崩溃恢复检测静默失效（永不进入 Recovery）；`CompleteBoot` :102；`Mark` :44 日志写失败全静默。
- `HomePaths.RunMaintenance` :189/:202 删除失败吞掉还 `n++`（计数虚高）；`AcquireLock` :142 fail-open（见 SR-18）。
- `App.xaml.cs` 的 13 处多为 UI 杂项（可接受），但 :82-84 crash log append 失败连“已写入 crash 文件”的对话框承诺也不成立（Prompt 仍说“已写入 crashes/ 与 workbench-crash.log”，`App.xaml.cs:211`）。

**证据**：脚本 `.nf-logs\win-audit-2026-12-21\sec-counts.ps1`（`== catch { } same line : 61`）+ `WorkbenchPage.xaml.cs:141-144`；逐点行号如上。
**复跑**：`& D:\NinFenz\.nf-logs\win-audit-2026-12-21\sec-counts.ps1`。
**为什么重要**：这些 swallow 正好落在“数据损坏是否被发现”的判据上——一个损坏的订单/recipe 不报错，只是从列表或校验里消失；用户按“没有数据/没有 schema”继续操作。

### SR-25 · S3 · 静态（未实测）— Dataset / ObjectModeler / OrderDetail 的性能核查：未发现可证的 O(n²)，问题是 O(n) 全量同步

**结论**（对“O(n²)/全量读盘”假设的核实）：
- **没有确认到 O(n²) 循环**。DatasetPage 四个列表刷新都设 `_loading=true` 防 SelectionChanged 重入（`DatasetPage.xaml.cs:139-171, 448-482, 525-558, 614-648`），逐项字符串拼接是 O(n)。ObjectModelerPage 的 `_controls/_errorSlots` 字典查找 O(1)（`ObjectModelerPage.xaml.cs:29-31, 645-689`）。OrderDetailPage 的 `ShowExplainCardForIndex`/`ShowCanBuildBlockerDetail` 只在选中项上做线性扫描（:493-537, :419-445）。
- 真实代价是：**每个按钮/每次选择变化都同步调用 core**（DatasetPage：ContractList/ContractShow/DatasetList/DatasetShow/DatasetVerify/SlotList/SlotShow/BindingList/BindingShow/Reassemble/… 全是 `_client.Call`，无缓存无 async，见上文各 handler）；大结果在 UI 线程用 `StringBuilder` 全量渲染进单个 TextBox：`ResolvedText`（`DatasetPage.xaml.cs:797-823`，display_rows 全表逐行）与 `OnReassemble`（:958-971，display_rows 全表）；`ObjectModelerPage` 每次 `BuildForm` 重建所有控件、`RefreshInstances/OnRevalidate` 全量；`OrderDetailPage.Load`（:83-161）每次刷新重建参数表控件，`BuildParamForm` :561-623 读 recipe 并建控件。数据量（显示行数上限）由 core 决定，**未验证** core 是否对 display_rows 设上限（未查）→ 标“未验证”。
- `WorkbenchCodeOps.DiffLines` 是唯一可证的 O(n²) 算法（SR-23）。
**证据**：上述行号；`DatasetPage.xaml.cs:101-130`（OnNavigatedTo 连续四刷）。
**为什么重要（有限）**：没有夸张的 O(n²) 证据；但“每个动作一个同步跨语言调用 + 全表 TextBox”在成百上千行数据时会线性放大卡顿。定 S3，证据为静态、未实测耗时。
**复跑**：静态 read 上述锚点。
---

## 附录 A · 被核实为“没问题/已否定”的点（避免下游重复报告）

1. **Python 参数注入**：`ComboWorkbenchService.cs:76-80`、`DomainPackWizardService.cs:71-76` 都用 `psi.ArgumentList.Add(...)` 逐参，不拼字符串、`UseShellExecute=false` → 无 shell 拆分注入；用户输入（name/packageName/filePath 等）作为独立 argv 传 CLI。
2. **PackInstaller id 路径穿越**：不成立——核心 `pack_verify` 校验 nf-pack schema，id 正则 `^[a-z][a-z0-9-]{1,63}$`（见 SR-12）。
3. **API Key 落盘**：没有。只有 `AppServices.AiConfig.ApiKey` 内存静态字段（`AppServices.cs:74`；`SettingsPage.xaml.cs:26-35`）；全仓 `ApiKey` 仅 4 处；无日志/设置文件中写入。
4. **本地模型 endpoint/命令白名单**：核心 `local_model.rs` 做得严——endpoint 仅 `http://localhost|127.0.0.1|[::1]:<port>`、拒绝凭据/路径/查询（:176-215）；command 拒绝 URL 前缀（:331-355）；`env_allowlist` 拒绝密钥类变量名（:295-316）；schema 拒绝 key/secret 字段（:247-253）；Ollama 只用本地 TCP。C# `LocalModelService` 只是透传（:38-82），未发现绕过。
5. **`iade-receipt-verify` 只读**：Rust `receipt_public_key` 只读私钥推导公钥、缺钥报 NF-IADE-007 不落盘（`iade.rs:1768-1785`）——与文档“已修”一致；未发现 verify 写盘。
6. **核心 zip 解包**：`zipsec.rs:74-212` 有 entry 数/单文件/总大小/压缩比/重名/symlink/嵌套/加密限制——问题只在 C# 两个服务绕过了它（SR-03）。
7. **人类确认（V6-56）**：`HumanConfirmationService` 不自算 digest，全部交给 core；`human_confirmation.rs:242` 查 `confirm` 布尔；抽样页面（QaPage/CandidatesPage/ProtectionLockPage/EnvironmentPage/HumanConfirmPage 等）确实把勾选框和 reason 传入。问题只在“它是不是唯一闸”（SR-06）。
8. **AppServices.Ensure 的事务式发布**：局部构造全部服务→一次性赋静态属性→catch dispose（`AppServices.cs:137-265`），失败不留半套服务——这点做得好（但 `Ensure` 的锁/同步等待见 SR-20）。
9. **AiProvider 超时**：HttpClient `Timeout = 30s`（`AiProvider.cs:39-40`）；取消 token 传入 SendAsync/ReadAsStringAsync（:67-68）。

## 附录 B · 未验证 / 边界（如实登记）

- 没有构建完整 WinUI 解决方案、没有启动 UI 点按钮（只读任务；本机无完整 WinUI 运行环境）；所有 UI 行为结论为静态源码推导（SR-14 计数、SR-01/02/04/11 的 harness 除外）。
- 没有把任何 zip/文档/订单投喂给真实数据根；harness 全部在 `.nf-logs\win-audit-2026-12-21\harness-tmp` 下自建目录。
- 没有实测核心 `nf_app_core.dll`（未加载 C ABI）；FFI 无 consent 的结论来自 `ffi.rs/ops/mod.rs` 静态阅读 + 文档/服务注释对照。
- 未实测 reparse point/junction 逃逸、zip bomb、TOCTOU、PID 复用、取消/坏 jobs.json、大文件 DiffLines 内存；分别标注为“未验证”。
- 未查 core 对 Dataset display_rows 是否设上限（SR-25 的未验证部分）。
- 本轮没有跑 `dotnet test` 或 `verify.sh`（只读审计，避免写仓库 bin/obj 与扰动工作区）。仓库 `git status --porcelain` 在本轮开始/结束均为 55 行未提交改动（与审计前一致；未新增/修改受控文件；仓库 bin/obj 时间戳曾被其它进程更新，非本代理所为——本代理的 dotnet 输出全部在 scratch 项目目录）。

## 附录 C · 复跑脚本与产物（scratch）

| 文件 | 用途 |
|---|---|
| `sec-counts.ps1` | 统计 async void / 裸 catch / Thread.Sleep / WaitForExit / FS 写等模式的计数与分布（本轮输出：async void 43；catch { } same line 61；WaitForExit 2；Thread.Sleep 1） |
| `asyncvoid-scan.ps1` | 对 43 个 async void 做花括号配对并判定 try/catch（本轮输出：TOTAL=43，NO_TRY=33） |
| `harness-portable/harness.csproj, Program.cs` | 编译仓库 `PortableService.cs`、`BackupService.cs` 原文；实测 Export zip 含私钥、父目录 temp 残留、Merge 覆盖私钥、Backup zip 含私钥 |
| `harness-signing/harness.csproj, Program.cs` | 编译仓库 `IadeSigningService.cs`、`IadeReceiptService.cs`、`CoreClient.cs` 原文；实测删公钥/坏钥匙后私钥被重生成、旧回执验签失败 |
| `harness-tmp/run-*/…`、`harness-tmp/sign-*/…` | 上述 harness 的运行数据（含自造的假私钥文本，非真实密钥） |

复跑命令（PowerShell）：

```powershell
& 'D:\NinFenz\.nf-logs\win-audit-2026-12-21\sec-counts.ps1'
& 'D:\NinFenz\.nf-logs\win-audit-2026-12-21\asyncvoid-scan.ps1'
dotnet run --project 'D:\NinFenz\.nf-logs\win-audit-2026-12-21\harness-portable\harness.csproj' -v q
dotnet run --project 'D:\NinFenz\.nf-logs\win-audit-2026-12-21\harness-signing\harness.csproj' -v q
```

## 附录 D · 行号速查（本轮引用）

- 安全：`PortableService.cs:17-32, 35-54, 56-89, 91-97, 113, 133-137`；`BackupService.cs:8-38`；`PortablePage.xaml:7`；`PortablePage.xaml.cs:8, 19, 29, 39`；`IadeSigningService.cs:23-25, 66-92, 94-114`；`IadeReceiptService.cs:37-44, 71`；`IadeWorkspaceService.cs:137-138, 149-156`；`IadePage.xaml.cs:200-217, 312-333, 494-520`；`AiProvider.cs:9-16, 39-40, 47, 59-64, 70`；`SettingsPage.xaml.cs:16, 26-35`；`SecurityService.cs:10-34`；`SecurityPage.xaml.cs:9, 22, 26-29`；`PackInstaller.cs:34-53, 56-66`；`ComboWorkbenchService.cs:60-116, 130-136, 145-161, 174-176`；`DomainPackWizardService.cs:55-112, 166`；`ComboWorkbenchPage.xaml.cs:36-39, 55-62, 69-79, 166-190, 194-217, 494-502, 547`；`DomainPackWizardPage.xaml.cs:24-27, 43-52, 61-66, 307`；`WorkbenchPage.xaml.cs:127-145, 495-539, 2258-2335, 2403-2412`；`ProductionOrderService.cs:538-578, 628-660`；`MappingPage.xaml.cs:326-364`；`App.xaml.cs:29-33, 43-56, 58-64, 77-89, 98-134, 201-219`。
- 核心：`app/core/src/ffi.rs:39-54`；`ops/mod.rs:188-190`；`capability.rs:148-189`；`iade.rs:739, 1169, 1730-1785, 1827, 1831-1855, 2381`；`zipsec.rs:74-212`；`local_model.rs:176-215, 247-253, 295-316, 331-355`；`ops/pack.rs:244-284`；`app/schema/nf-pack.schema.json:22-25`；`scripts/nf.py:2263-2292`。
- 可靠：`AppServices.cs:74, 80-97, 100-265`；`MainWindow.xaml.cs:53-64, 67-142, 155-162`；`HomePaths.cs:13-49, 79-110, 113-176, 179-206`；`StartupDiag.cs:23-45, 47-64, 69-103`；`BatchJobService.cs:8-21, 35-83`；`JobStore.cs:35-60, 75-94`；`BatchPage.xaml.cs:20-45`；`BoardPage.xaml.cs:37-50`；`WorkbenchCodeOps.cs:9-28`；`WorkbenchSessionStore.cs:51-60`；`WorkbenchLayoutStore.cs:110-117`；`AppSettings.cs:52-66`；`DatasetPage.xaml.cs:101-130, 139-171, 448-482, 797-823, 958-971`；`ObjectModelerPage.xaml.cs:29-31, 645-689`；`OrderDetailPage.xaml.cs:83-161, 493-537, 561-623`；`RecipeCardService.cs`（空 catch 3 处）。
