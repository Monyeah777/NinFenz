# SUBAGENT-JSONNODE-CAS-REPORT（jsonnode-reuse + cas-write-audit）

- 日期：2026-12-27
- Timeline：`tree=tree-b7203ba04c2ddfe4` / tasks=`jsonnode-reuse`,`cas-write-audit` / 父 `lead`
- 起点 HEAD：`f18eda133`
- 未 commit；未改 GATES / SELF_AUDIT / conftest。工作区另有并行子任务改动（perf、risk ledger、coverage 子任务新测试文件等），不在本报告范围。

## 1. 做了什么 · JsonNode 复用缺陷（修 10 处 / 3 个服务）

根因：`System.Text.Json.Nodes` 的节点只能有一个 Parent。服务里 `new JsonObject { ["action"] = action }` 直接挂入调用方持有的 JsonNode/JsonArray；第一次调用后调用方节点 Parent 变成内部 req，第二次再传同一个 JsonObject 就抛 `InvalidOperationException: The node already has a parent.`（第一次也已悄悄改变调用者输入）。

修法：所有挂入点改为 `.DeepClone()`，并用 `?.DeepClone()` 保留原来「null 透传为 JSON null 让核心拒绝」的语义（不新建行为分支）。调用者节点 Parent 始终为空、内容不变。

| 服务 | 方法 | 参数 | 修复行 |
|---|---|---|---|
| MyActionsService | Save | action | `["action"] = action?.DeepClone()` |
| MyActionsService | Update | action | `["action"] = action?.DeepClone()` |
| MyActionsService | Show | parameters | `req["params"] = parameters.DeepClone()` |
| MyActionsService | Run | parameters | `req["params"] = parameters.DeepClone()` |
| ProtectionLockService | Digest | target | `["target"] = target?.DeepClone()` |
| ProtectionLockService | CheckChange | changes | `["changes"] = changes?.DeepClone()` |
| HumanConfirmationService（同类扫描发现） | Batch | subjects / subjectDigests | `subjects?.DeepClone()` / `subjectDigests?.DeepClone()` |
| HumanConfirmationService | Gate | subjects | `subjects?.DeepClone()` |
| HumanConfirmationService | GateApply | subjects | `subjects?.DeepClone()` |

合计 10 个挂参点：任务点名的 6 处（MyActions 4 + ProtectionLock 2）+ 同类源码扫描新发现的 4 处（HumanConfirmationService）。

### 同类源码扫描（残余 = 无已知）

- 对 `app/windows/src` 下 605 个 .cs 文件做了两轮启发式扫描：① 方法参数类型为 JsonNode/JsonObject/JsonArray 的方法体内，`new JsonObject { [key] = expr }`/`req[key] = expr` 的 RHS 引用该参数且没有 `.DeepClone(`；② 同方法体内该 JSON 参数的每一处使用（人工复核 `.Add(`、`new JsonArray(...)`、传参链等）。
- ① 得 11 个原始命中 = 上面 10 个真实缺陷 + 1 个假阳性：`ProductionOrderService.ParamsView(doc)` 的 `Str(doc["state"])` 返回 string 标量，不是挂载节点。
- ② 人工复核：`NumberService.PutDoc` 已 `doc.DeepClone()`；`LengthService.SpecReq` 已 `spec.DeepClone()`；`RecipeUpgradeService.MigrationWrite` 已 `newRecipe.DeepClone()`；`ProductionService.BuildV2`、`InductionService.Decide`、`IadeWorkspaceService.WorkbenchGraph` 已克隆/迭代后新建；`IadeWorkspaceService.Call(op, args)` 是私有方法且 args 总是方法内新建（非调用者持有）；其余为 `.ToJsonString()/GetValue<string>()` 读标量或构造函数存字段（不挂入 Json 树）。
- 结论：未发现其它仍直接挂入调用方 JSON 节点的生产源码。扫描是启发式（非形式证明），未覆盖 `app/windows/tests` 与其它目录的 C# 代码。

### 回归测试（新增，未放宽既有断言）

- `app/windows/tests/NFStudio.App.Core.Tests/PlanningControlPlaneContractsTests.cs` MyActions：同一个 `reuseAction` 连续 `Save` ×2 → `Update`；同一个 `reuseParams` `Show` ×2 → `Run` ×2；断言每次 Ok、请求 payload 正确、调用结束后 `Parent is null` 且内容保留。修复前第二次调用会抛异常并被外层 catch 记为 `crashed`。
- `ProtectionSlotContractsTests.cs` ProtectionLock：同一个 `reusedTarget` `Digest` ×2 + `Create`；同一个 `reusedChanges` `CheckChange` ×2；同样断言 payload 与 Parent。
- `HumanConfirmationServiceTests.cs`（真实核心）：一个 `gateSubjects` 连续用于 Gate blocked/blank/allow；一个 `exportGateSubjects` 连续用于 GateApply 写回执 + already 幂等；`batchSubjects`+`batchDigests` 连续 Batch 两次（第二次 already=true）；断言三个服务方法不再 reparent，调用者数组 Parent is null。

## 2. 做了什么 · 订单写入口审计（锁 + 内容 CAS）

判定口径：订单文件 `orders/<id>.json` 的写入口。**统一锁** = `app/cli/nf_app/commands/order_cmd.py::_locked` 的 `orders/<id>.lock`（`file_lock.FileLock` / `nf-file-lock/1`，owner `lock_id` + pid/host/lease + 死 PID 回收）；C# 侧 = `ProductionOrderService.OrderFileLock`（同路径同 format 协议）。**内容 CAS** = 写前对当前订单内容的摘要比对（CLI `--if-match-digest` 对 `order-check.canonical_digest` → NF-ORD-004 exit 3 零写；C# `expectedDigest`；Rust migration `expected_preview_digest` + 锁内 canonical 复核）。

### 2.1 CLI 会写订单文档的入口

| 入口 | 写 | 锁 | 内容 CAS | 判定 / 证据 |
|---|---|---|---|---|
| `nf order new` | 新 `orders/<id>.json` | `_locked` + 锁内 exists | 不适用（create-only；id 已存在 NF-ORD-009；锁内复核） | OK |
| `nf order import` | 新建订单文件 | `_locked` + 锁内 exists | 不适用（create-only；已存在 NF-ORD-009） | OK |
| `nf order from-proposal` | 新建订单文件 | `_locked` + exists | 不适用（create-only） | OK |
| `nf order edit` | 改订单 | `_mutate` → `_locked`，锁内重读 | `--if-match-digest` / `--if-match-revision`（NF-ORD-004 零写） | OK（既有 test_order_transaction_boundary） |
| `nf order release` / `revise` / `close` / `archive` | 改订单（revise 另写旧 revision 快照） | `_mutate` → `_locked` | 同上两旗标 | OK |
| `nf order run` | 登记 run / 失败记录改订单 | `_locked`，锁内重读 + guard | `--if-match-digest` / `--if-match-revision` | OK |
| `nf order resume` | 改订单 | `_locked` + guard | 同上 | OK |
| `nf order recover-runs` | 补登记 run 改订单 | `_locked` + guard | 同上 | OK |
| `nf order params set` | 改 order.parameters | `_mutate` → `_locked`；prepare 在锁内基于最新 doc 读/校验/拼补丁 | `--if-match-digest` / `--if-match-revision` | OK（既有，setparams 工作） |
| `nf mapping archive` | 把映射快照写进 order.input_mappings | 原本只 `_locked` 无 CAS | **本轮补齐**：可选 `--if-match-digest`，锁内重读后 `_guard_expected_digest(order_cmd._check_order(doc))`，不符 NF-ORD-004 exit 3 零写；不传时行为/默认兼容 | 修复 + 新测试 `test_mapping_archive_optional_digest_cas` |
| `nf recipe start` | 按 recipe 新建 draft 订单 | `_locked` + exists | 不适用（create-only） | OK |
| `nf recipe-upgrade ... migrate-apply/stay/rollback`（core `recipe-migration-migrate/-stay/-rollback`） | 改订单（+revision 快照 + migration 记录） | Rust `acquire_order_lock`：`orders/<id>.lock` 的 O_EXCL legacy 锁 `{"pid":N,"kind":"recipe-migration"}`，与 `_locked` legacy 分支按 pid 双向互斥 | 有：必填 `expected_preview_digest` 等于当前重算 migration_digest。migrate 另在锁内复核 head `canonical_digest == preview.order_ref.canonical_digest`（NF-MIG-013） | 内容 CAS OK；锁非统一 nf-file-lock/1（残余 R1） |
| `nf form-template-start` / `nf form-sample-open`（core） | 新 `orders/<id>.json` | Rust `atomic_write_locked`：同路径 O_EXCL legacy `{"pid","at"}` + 锁内 exists 复核；sample 内容相同幂等、不同 NF-FT-014 | 不适用（create-only） | OK；锁残余 R1 |
| `nf start start`（core start-state） | 新建 `orders/<id>.json` | Rust `write_order_new`：同路径 O_EXCL legacy `{"pid","at"}` + 锁内 exists 复核 | 不适用（create-only） | OK；锁残余 R1 |
| `nf production-template instantiate` | 新 draft 订单 | **本轮改**：原 legacy O_EXCL → `order_cmd._locked`（nf-file-lock/1）+ exists | 不适用（create-only） | 修复；`test_v7_01_e2e` 通过 |
| `nf production-series next` | 新 draft 订单 | **本轮改**：`orders/<oid>.lock` 原 `_write_lock` legacy → `order_cmd._locked` + exists | 不适用（create-only） | 修复；`test_v7_02_e2e` 通过 |
| `nf order-branch create` | 新分支 draft 订单 | **本轮改**：在 branch `.write.lock` 外再套 `order_cmd._locked(root/"orders", oid)` + 锁内 exists（NF-OBR-007） | 不适用（create-only） | 修复；`test_v7_04_e2e` 通过 |
| `nf order-merge apply` | 新 merged draft 订单 | **本轮改**：在 merges `.write.lock` 内再套 `order_cmd._locked` + 锁内 exists（NF-OMG-008） | 不适用（create-only） | 修复；`test_v7_06_e2e` 通过 |
| `nf watch scan`（action=auto_rerun） | 新建 child draft 订单 | **本轮改**：每个 child 写入套 `order_cmd._locked(root/"orders", cid)` + 锁内 exists（不存在才写，否则 NF-WCH-004） | 不适用（create-only） | 修复；`test_v7_05_e2e` 通过 |
| `nf order-batch run/retry` | 逐行新建独立 draft 订单 | 走 `production_template.instantiate_template` → **继承本轮统一 `_locked`** | 不适用（create-only） | OK；`test_v7_03_e2e` 通过 |
| `nf repro-import`（core `repro/import.rs::materialize`） | 往 root 写 order 快照等 | 无订单锁 | 无摘要旗标；`install_file` 对已存在文件：字节相同 no-op、不同拒绝（NF-REPRO-008），设计目标是全新/空 root | 残余 R2（restore/import 路径，非正常改单入口） |
| `nf workspace-bundle-import`（core） | 往 root 写包内文件（可含 orders） | 无订单锁 | 无 CAS 旗标；写入前预检 existing 不同 → NF-WSB-021 零写（相同字节 already），随后 `fs::write` 无锁无二次比对 | 残余 R2（restore/import 路径 + TOCTOU） |
| `nf repro-rebuild` / `nf rebuild verify` | 只写 `--out` 独立目录，不写 live orders | 不涉及 | 不适用 | 读取/不适用 |
| `nf order export` | 写外部 `--out` 文件，不写 store | 不涉及 | 不适用 | 读取/不适用 |
| `nf order show/check/list/dry-run/can-build/from-goal/proposal-edit/stale/explain` | 只读（from-goal/proposal-edit 只返回/写外部 out） | 不涉及 | 不适用 | 读取/不适用 |
| `nf delivery-receipt deliver/redeliver/show/verify/status/list` | 只写 `delivery-receipts/`，源码/协议明示 `order_written=false`；deliver/redeliver 用自己 `order_dir/.write.lock` | 不涉及订单文件 | 不适用 | 不是订单写 |
| `nf order-freeze freeze/unfreeze` | 只写 `order-freezes/` 记录（`order_dir/.write.lock` 保护），订单文件不改 | 不涉及订单文件 | 不适用（freeze 记录自身 digest 链；订单写入口另受 guard） | 不是订单写 |
| `nf order-branch adopt/discard`、`nf order-merge plan`、`nf watch add/edit/delete/pause/resume`、`nf order-handoff generate/show/verify/export`、`nf order-timeline show/verify`、`nf mapping apply`、`nf dataset ...`、`nf reflow-*`、`nf impact-*` | 只写各自记录/报表/导出（branch ledger、merge receipt/plan、watch 文件、handoff export、dataset、reflow/impact report），不改 orders/<id>.json | 各自锁或只读 | 不适用 | 不是订单写（未列为本轮缺口） |

### 2.2 Core（Rust）写订单文件的入口

| core 模块/op | 写什么 | 锁 | 内容 CAS | 判定 |
|---|---|---|---|---|
| `recipe_upgrade.rs` recipe-migration-migrate / -stay / -rollback | 订单 head（migrate 还写旧 revision 快照、migration 记录） | `acquire_order_lock` O_EXCL legacy `orders/<id>.lock` + Drop 删文件 | migrate：`expected_preview_digest` + 锁内 canonical_digest 复核；rollback 同样在锁内复核（既有） | 内容 CAS OK；锁格式残余 R1 |
| `form_templates.rs` form-template-start / form-sample-open | 新订单文件 | `atomic_write_locked` O_EXCL legacy + 锁内 exists；写后不行就清锁 | 不适用（create-only；sample open 相同内容 no-op） | OK；残余 R1 |
| `start_state.rs` start-start | 新订单文件（`write_order_new`） | O_EXCL legacy `{"pid","at"}` + 锁内 exists；原子 rename | 不适用（create-only） | OK；残余 R1 |
| `repro/import.rs` repro-import | 往 root 安装 order/recipe/... 快照 | 无锁；`install_file` 拒绝覆盖不同内容 | 无 CAS 旗标，按字节相同幂等 | 残余 R2 |
| `workspace_bundle.rs` workspace-bundle-import | 安装包内全部 root 文件（可含 orders） | 无订单锁；预检冲突 → 零写；随后 `fs::write` | 无 CAS 旗标；按 manifest digest 校验字节 | 残余 R2 |
| `ops/order.rs` order-new/edit/release/revise/close/archive/check/list/record-run/... | 纯变换/只读（`order.rs` 只 `fs::read`/`read_dir` 读 `order-list` 目录参数） | 不涉及 | 不涉及 | 不是写入口（store 写由 CLI `_mutate` 完成） |
| `run_lock.rs` run-lock-change | 只写 `locks/` 与 change 记录；只读订单 + 检查订单锁是否存在（存在即 NF-LOCK-026，不区分死活） | 自有 locks guard | `expected_lock_digest`（针对旧 run lock，不是订单内容） | 不是订单写 |
| `rebuild.rs` / `repro/rebuild.rs` | rebuild verify 只读；repro-rebuild 只写 `--out` 根 | 不涉及 | 不适用 | 不是 live 订单写 |

### 2.3 C# / 桥接（Studio）写订单文件的入口

| 入口 | 写 | 锁 | 内容 CAS | 判定 |
|---|---|---|---|---|
| `ProductionOrderService.CreateDraft` / `CreateOrderDraft` | 新建 `orders/<id>.json`（core order-new + canonical + 临时文件 + `File.Move`） | **本轮改**：`OrderFileLock.TryAcquire(_root, id, …)`（失败 NF-ORD-008）+ 锁内 `File.Exists` 复核（NF-ORD-009）+ `File.Move(temp,path,false)` 绝不覆盖 | 不适用（create-only） | 修复 |
| `ProductionOrderService.GoalProposalCreate` | 新建订单文件 | **本轮改**：同上（NF-ORD-008 / NF-ORD-009 / overwrite:false） | 不适用（create-only） | 修复 |
| `ProductionOrderService.SetParams` / `SaveOrderParams` | 改 order.parameters | 既有的 `OrderFileLock.TryAcquire`（nf-file-lock/1，与 Python `_locked` 同协议）+ 锁内重读 + `AtomicFile.WriteAllTextIfUnchanged` 第二道 | 既有 `expectedRevision` + `expectedDigest`（order-check canonical_digest）→ NF-ORD-004；`OrderDetailViewModel` 传读时 version/digest | OK（既有工作，测试 SetParamsCasTests 等） |
| `ProductionOrderService.LockChangeLatest` / `LockChangeToLock` | 只改 `locks/`（core run-lock-change） | core 自有 guard + 检查订单锁 | `expectedDigest` 是旧 lock digest | 不是订单文件写 |
| `ProductionOrderService.ExportReproBundle` / `VerifyReproBundle` / `RebuildReproBundle` | 只读 / 写 out dir（新 root） | 不涉及 live 订单 | 不适用 | 读取/不适用 |
| `CoreClient.Call` | 不写文件；发送前 `payload.DeepClone()` | 不涉及 | 不涉及 | 不是订单写 |
| 其它 C# 源码检索 `orders/` writer | 仅 `ProductionOrderService` 写 `orders/*.json`；`OrderDetailPanelsViewModel` 旧 `SaveOrderParams` 路径继承 `SetParams`（不传版本时可选，CLI 同样可选） | — | — | 无其它写入口 |

### 2.4 本轮相对起点（HEAD f18eda133）新增的安全补齐（共 8 个入口）

1. `nf mapping archive`：可选 `--if-match-digest` + 锁内 canonical_digest CAS（NF-ORD-004 exit 3 零写）；不传兼容。
2. `nf production-template instantiate` 订单锁：legacy `_lock_order_file` → `order_cmd._locked`（nf-file-lock/1）。
3. `nf production-series next` 订单锁：legacy `_write_lock(orders/<oid>.lock)` → `order_cmd._locked`。
4. `nf order-branch create` 新建订单：补统一 `order_cmd._locked` + 锁内 exists 复核（原来只有 branch `.write.lock`）。
5. `nf order-merge apply` 新建订单：补统一 `order_cmd._locked` + 锁内 exists 复核（原来只有 merges `.write.lock`）。
6. `nf watch scan auto_rerun` 新建子单：补每个 child 的统一 `order_cmd._locked` + 锁内 exists 复核（原来只有 watches `.write.lock`）。
7. C# `ProductionOrderService.CreateDraft`/`CreateOrderDraft`：补 `OrderFileLock` + 锁内 exists + 不覆盖 Move。
8. C# `ProductionOrderService.GoalProposalCreate`：补 `OrderFileLock` + 锁内 exists + 不覆盖 Move。

未改公开协议默认值：新增的 `--if-match-digest` 是可选旗标，不传时所有既有命令/默认语义不变（order edit 等的 CAS 旗标是前序工作已落地）；create-only 入口没有可比较目标摘要，不新增 CAS 旗标。

## 3. 验证（本轮实测）

| 命令 | 结果 |
|---|---|
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --nologo -v q` | **0 error**（184 个既有 nullable warning） |
| `$env:NF_CORE_DLL=<repo>/app/core/target/release/nf_app_core.dll; dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --no-build` | **最终重跑 exit 0，PASS**（含本轮 myactions/protectionlock/human-confirm 复用回归，及并行子任务落定后的新 contract/boundary tests）。中途一次重跑曾因并行子任务尚未完成的新测试（ProductionOrderServiceContractTests/DatasetTextBoundaryTests）报 FAIL；其完成后重跑转绿，与本任务改动无关。 |
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**（生成 CoreClient / App.Core / App） |
| `python -m pytest app/tests/test_v6_28_e2e.py::test_mapping_archive_optional_digest_cas -q -x` | **1 passed** |
| `python -m pytest app/tests/test_v6_28_e2e.py -q -k archive` | **2 passed** |
| `python -m pytest app/tests/test_v7_01_e2e.py ... test_v7_06_e2e.py -q -x` | **84 passed in 48.64s**（01 模板/02 系列/03 batch/04 branch/05 watch/06 merge；含各套 `*.lock` 清理断言） |
| `python -m pytest app/tests/test_order_write_entry_audit.py -q -x` | **5 passed**（新审计静态回归 + `_lock_order_file` 活锁 NF-ORD-008/清理 runtime） |
| `python -m pytest app/tests/test_v6_28_contract.py -q` | **6 passed** |
| `python -m pytest app/tests/test_order_transaction_boundary.py -q` | **7 passed** |
| `python -m ruff check <changed py>` | All checks passed |
| `python -m pytest app/tests/test_windows_myactions_typed_view.py test_windows_protectionlock_typed_view.py test_windows_quality_ratchet.py test_windows_csharp_coverage.py test_windows_internal_quality_ratchet.py test_windows_docs_stats.py test_windows_setparams_session_conflict.py -q` | **49 passed in 7.63s** |

## 4. 残余 / 边界（诚实清单）

- **R1 — Rust 写入口的锁仍是 legacy O_EXCL，不是统一 nf-file-lock/1**：`recipe_upgrade.rs::acquire_order_lock`、`form_templates.rs::atomic_write_locked`、`start_state.rs::write_order_new` 写的是同路径 `orders/<id>.lock`，与 `order_cmd._locked` 的 legacy 分支按 pid 双向互斥（活 pid 拒绝，死 pid 可被 `_locked` 回收）；但这些 core 写者自身不回收死 pid、无 lease/owner token；`recipe_upgrade` 的 Drop 无条件删锁（无 owner 校验，但只有在持有者仍活着时才会 Drop，`_locked` 不会回收活锁，所以正常路径安全）。没有改为 nf-file-lock/1（跨语言协议改动 + 风险较大，未在时限内做）。测试：`test_order_write_entry_audit.py::test_rust_core_order_mutators_keep_lock_and_content_guard` 锁住现状。
- **R2 — import/restore 类 core 写入口无订单锁/无 CAS 旗标**：`repro-import`（`repro/import.rs::materialize`）与 `workspace-bundle-import`（`workspace_bundle.rs`）目标是全新/空 root（或字节相同幂等）；已有不同内容会拒绝零写（NF-REPRO-008 / NF-WSB-021）。`workspace-bundle-import` 的「预检冲突 → 之后 `fs::write` 新文件」之间仍有 TOCTOU 窄窗、无 orders/<id>.lock。归类为 restore/import 路径而非正常改单入口，本轮未补锁；新 `--out`/新 root 的 `repro-rebuild`/`rebuild verify` 只是读取/写独立输出根，不适用。
- **R3 — `run-lock-change` 检查订单锁只按存在性（存在即 NF-LOCK-026）**，不区分死活锁；stale 订单锁会拦住换锁直到清理。不是订单文件写，未改。
- **R4 — C# 旧 `OrderParamPanelViewModel.Save` 走无版本参数的 `SaveOrderParams`**（生产详情页已走 `OrderDetailViewModel` 携带读时 revision/digest）；`expectedRevision/expectedDigest` 可选（与 CLI `--if-match-digest` 可选同义），直接调用方可选择不传。既有残余，本轮未改。
- **R5 — 新 `--if-match-digest` 只加在 CLI `mapping archive`**：未改 MCP/capability registry 的 schema 字段（mapping-archive 原契约测试仍通过）；若需 MCP 面也 expose 该旗标，需另行改 capability registry/schema fixtures。
- **R6 — C# CreateDraft/GoalProposalCreate 仅消除「无锁 + overwrite:true」**：创建仍是 core `order-new`/`order-from-proposal` 先算、后拿锁写；不提供内容 CAS（create-only 无旧内容）；`OrderFileLock` 拿不到时沿用现有资源 key `UxCode_ProdOrder_LockBusyMessage/Fix` 报 NF-ORD-008；锁内发现已存在报 NF-ORD-009（用既有 `UxCode_ProdOrder_018/019` 文案拼接，未新增 i18n key 以不触碰资源/gate 基线）。
- **R7 — 并行子任务注意**：并行子任务也改 `ProductionOrderService.cs`（List fallback/SetParams 契约修复等）与 `ProductionOrderServiceTests.cs`（新增 contract/boundary 测试文件），本任务在 `ProductionOrderService.cs` 的 diff 仅 CreateDraft/GoalProposalCreate 的 OrderFileLock 改动（16 行）；最终重跑 Core 套件 exit 0。后续如重写该文件请保留 CreateDraft/GoalProposalCreate 的 OrderFileLock/no-overwrite 改动。中途出现的 `order.contract ...`/`dataset.text ...` FAIL 是并行子任务测试落盘中间态，其完成后已转绿。
- 未 commit / 未改 GATES / SELF_AUDIT / conftest；未跑全量 verify.sh / 全量 check12；未跑真实 WinUI UI 冒烟（只做 MSBuild + Core 测试 + 静态门）。

## 5. 本任务改动文件

- `app/windows/src/NFStudio.App.Core/MyActionsService.cs`、`ProtectionLockService.cs`、`HumanConfirmationService.cs`、`ProductionOrderService.cs`
- `app/windows/tests/NFStudio.App.Core.Tests/PlanningControlPlaneContractsTests.cs`、`ProtectionSlotContractsTests.cs`、`HumanConfirmationServiceTests.cs`
- `app/cli/nf_app/cli.py`、`app/cli/nf_app/commands/mapping_cmd.py`、`app/cli/nf_app/production_template.py`、`production_series.py`、`order_branch.py`、`order_merge.py`、`watch.py`
- `app/tests/test_v6_28_e2e.py`（新增 mapping archive CAS 测试）、`app/tests/test_order_write_entry_audit.py`（新）
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-JSONNODE-CAS-REPORT.md`（本报告）

