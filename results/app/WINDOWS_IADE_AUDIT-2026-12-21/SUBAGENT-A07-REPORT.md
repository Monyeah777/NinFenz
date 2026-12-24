# SUBAGENT-A07-REPORT — 蓝图 A-07「消 ! 356」：windows_internal_quality_ratchet null_forgiving 356 → 0

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `task=a-07`
- 日期: 2026-12-24
- 基线 HEAD（未 commit）: `80a433a376e70b2330d9646392c5f28372138fa8`
- 范围: `app/windows/src/**`（87 个 tracked 文件修改 + 新增 `NFStudio.App.Core/NullGuardExtensions.cs`）与 `app/windows/tests/`（本次不需要改测试）与本报报告。未改 baseline / threshold、未动 GATES / SELF_AUDIT、未改 tests 列表 / conftest、未 commit、未 stash / reset / checkout。

## 做了什么

### 1) 指标结果

- `null_forgiving`（`!\.` 正则，`app/windows/src`）：**356 → 0**（87 个命中文件 → 0）。
- `get_value_generic`：262 → 260（IadeReceiptService 回执 id 与 WorkbenchPage.Ade patch id 改用已生成的局部变量，少读 2 次 JSON）。
- `json_object` 2186 → 2186、`json_node` 187 → 187、其余棘轮指标均不涨；`python scripts/windows_internal_quality_ratchet.py --check` 通过。
- baseline 文件未改（仍记 356）；请 lead 在验收后 `--write` 把基线收紧到 0。

### 2) 替换方式（全部为真实空值语义，不是 suppress）

1. **已有 nullable 流分析，直接去掉多余的 `!`（108 处）**：`if (!string.IsNullOrWhiteSpace(x)) ... x!.Trim()` 等已被 .NET 8 `[NotNullWhen(false)]` 注解证明非空，去掉 `!` 后 Release 构建 0 warning。
2. **服务图运行时空值守卫（192 处）**：新增 `NFStudio.App.NullGuardExtensions.Require<T>(this T? value, [CallerArgumentExpression] ...)`，为空抛带表达式名的 `InvalidOperationException`；`_svc.IadeWorkspace!.X()` / `_svc.Workbench!.X` 等改为 `_svc.IadeWorkspace.Require().X()`。非空路径与原先完全一致（属性只读一次）。同一守卫也用于 `AssemblyViewPage` 的 3 处 `_view[...]/st[...]` JSON 数组链。
3. **nullable 合约设计**：
   - `AiProviderConfig.IsAllowedBaseUrl(string?, [NotNullWhen(true)] out Uri?)`（方法本体保证 true 时 `uri = u`）。
   - `IadeSigningService.Ensure()` / `EnsureLocked()` 加 `[MemberNotNull(nameof(_public), nameof(_private))]`（逻辑未改，原本两者非空或抛异常）。
   - `ProductionOrderService.ResolveCurrentLock` 的 tuple 改为 private record `CurrentLockState`，`Ok => Error is null` 上标 `[MemberNotNullWhen(true, nameof(Lock), nameof(Order))]` 与 `[MemberNotNullWhen(false, nameof(Error))]`；调用方从 `cur.Lock!`/`cur.Order!` 改为 `if (!cur.Ok) return cur.Error;` 后直接使用。已核对所有无错返回路径 Lock/Order 均非空。
   - 明确**未采用**不成立的合约：曾试 `CoreResponse.Ok` 上标 `MemberNotNullWhen(true, nameof(Result))`，但发现 `RecordingService.Replay` 可返回 Ok=true 且 Result=null（另有核心信封的实际情况），不是真实不变量，已撤回该注解；相关 19 处 `.Result!` 全部改为 `.Result.Require()` 显式运行时守卫。
4. **局部变量 / 模式匹配**：
   - 同一方法里多次访问同一服务抽局部变量：AiPage、DeliveryPage、EditorPage、ExportPage、ImportPage、ReaderPage、ValidationPage、ObjectModelerPage、WorkbenchPage 等（`var workbench = _svc.Workbench.Require();`）。
   - JSON 布尔/字段判读改局部：ProjectionSpecPage（5 处 `valid`/`already`）、DatasetPage、PageUi.Err 的 `path`、InductionPage 的 `label`、EditorPage 的 `selectedItem?.ToString() is not { } selected`、ComboWorkbenchService / DomainPackWizardService 的 `badObj["ok"] is { } okNode`。
   - `IadeReceiptService.Create` 的 id 先生成到局部再同时用于 payload 与文件名；`ProductionOrderService.ParamsView` 用 `recipe is null || recipe["parameter_schema"] is not JsonObject schema` 合并判空；`WorkbenchPage.Ade` 提前取出 `taskId`/`patchId` 并保留失败提示；`WorkbenchPage.RefreshFormalModule` 的示例模块解析改 `.Require().AsObject()`。
   - 其它：`InductionService.Start` 对 `SampleFromFile` 的 out 样张补充 null guard；`PageUi.Err` 抽出 `path` 局部；`AiProvider`、`IadeSigningService` 见上。

### 3) 验证（本机实跑，2026-12-24）

```
& 'C:/Program Files/Microsoft Visual Studio/2022/Community/MSBuild/Current/Bin/MSBuild.exe' \
  app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
# exit 0；NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 均生成；Nullable enable + TreatWarningsAsErrors=true 下 0 warning / 0 error

dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library
dotnet run --project app/windows/tests/NFStudio.CoreClient.Tests/NFStudio.CoreClient.Tests.csproj -c Release --nologo
# exit 0

python scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
python scripts/windows_internal_quality_ratchet.py --self-test
# WINDOWS QUALITY RATCHET: self-test ok (3 regressions detected, decrease allowed)

# 全量 Windows 静态门（app/tests/test_windows_*.py 除 e2e_journeys）：78 passed, 1 failed
# 唯一失败：test_windows_gates_freshness.py::test_gates_freshness_green_blocking
# 原因：GATES/SELF_AUDIT.head=b8d1e8e != 当前 git HEAD 80a433a（开工前既有的陈旧，按限制未动 GATES/SELF_AUDIT，非本次改动引入）

git diff --check -- app/windows/src   # exit 0（无空白错误）
```

指标实测（脚本 collect 对比 baseline）：

- `null_forgiving` 356 → **0**；`get_value_generic` 262 → 260；`json_object` 2186（不变）；`json_node` 187（不变）
- `members.total` 2541 → 2543（新增 `CurrentLockState` record 与其 Ok 属性；非棘轮比较项），`max_lines` 123、`ge_60` 23、`ge_100` 1 均不变
- `cancellation_token` 10（不变），`async_void` 0、`empty_catch` 0、`todo_markers` 0、`thread_sleep` 1、`get_awaiter_result` 2、`task_run` 8、`ensure_calls` 102、`new_core_error` 93 均不变

## 遗留 / 残留风险

- 原先 `!.` 在空值时会抛 `NullReferenceException`；现在 `Require()` 在同样的空值/畸形数据下抛带表达式名的 `InvalidOperationException`（失败更明确，但仍会抛，绝不静默）。正常非空路径行为、CPU 次数与文案不变；UI 的 async 兜底 `catch (Exception)` 仍能接住。
- `CurrentLockState.Ok` 的 nullable 合约依赖 `ResolveCurrentLock` 所有 `Error == null` 的返回都带非空 `Lock`/`Order`（已逐条核对）；后续若新增无错但空锁的返回路径，编译器不会阻止（与原先 `!` 同等运行时假设），需要维护该不变量。
- `IadeSigningService.Ensure/EnsureLocked` 的 `MemberNotNull` 依赖其既有“非空或抛异常”逻辑；本次未改逻辑。
- 未做真实 UI 点击/启动冒烟（任务要求的 MSBuild Release x64、Core.Tests、棘轮与静态门已实跑）；无 XAML/页面事件签名改动。
- 未改 baseline：当前 `--check` 因指标下降而通过；请 lead 按计划 `--write`。

## 设计偏差（如有）

- 无。新文件仅 `app/windows/src/NFStudio.App.Core/NullGuardExtensions.cs`（命名空间 `NFStudio.App`，对 App 与 App.Core 均可见）。未新增/修改 tests 列表，未改 GATES/SELF_AUDIT，未 commit。
