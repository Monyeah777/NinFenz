# SUBAGENT-A02-PACKAGESOURCE-REPORT — A-02「JsonObject 退场」：PackageSourcePage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/PackageSourcePage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/PackageSource/**`（4 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/PackageSourceViewTests.cs` + `Program.cs` 追加 `PackageSourceViewTests.Run(Check)` 3 行；新增 `app/tests/test_windows_packagesource_typed_view.py`；本报告。未改 XAML、PackageSourceService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 commit；未 git reset/stash/checkout。
- 结论：PackageSourcePage 全部 JSON 读面切到 typed view / parser / view model；页面 JSON token 清零（JsonObject 37→0、JsonNode 0→0、JsonArray 24→0、JsonValue 3→0、GetValue< 2→0、System.Text.Json 1→0、ToJsonString 1→0）。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/PackageSource/`，4 个新文件，0 个 JSON 节点类型）

- `PackageSourceViews.cs`：`PackageSourceSignature / Ref / InvalidEntry / PackageItem / ListView / InstalledItem / UpgradeItem / InstalledListView / Manifest / File / Issue / Record / DetailView / VerifyChecks / VerifyView / LockAdvisory / OperationRecord / Removed / PackageRef / AuditEvent / OperationView / AuditListView`。展示字段沿用旧 `PageUi.S` 的字符串形态（缺键/null 为空串、字符串原文、bool 小写文本、数字紧凑文本、对象/数组紧凑 JSON）；计数保留旧 `as JsonArray` 的原始数组长度（含非对象杂项）；列表只保留对象条目（旧循环跳过非对象）。
- `PackageSourceText.cs`：旧 `PageUi.S` / `as JsonObject` / `as JsonArray` / `TryGetValue` 的边界语义——`NodeText / Str / Obj / ObjectItems / ArrayCount / StrictBool / StringValue / RawOr`（只读 `JsonElement`）。`StrictBool` 只认 JSON true/false（`found` 用）；`StringValue` 只认 JSON 字符串（`local_repo` 用）；`RawOr` 复刻 `node?.ToJsonString() ?? fallback`（`installed_versions` 用）。
- `PackageSourceViewParser.cs`：`CoreResponse → typed view` 唯一边界，7 个入口：`SourceList / InstalledList / SourceShow / Show / Verify / Operation / Audit`。`Result` 为空/不是 JSON 对象/不可解析返回 null（页面按旧逻辑回退 `Err(res)`）；字段级缺失/类型不符按旧语义降级。`ParseDetail` 已拆出 `ParseManifest / ParseFiles / ParseIssues / ParseRecord`，成员块均 < 60 行。
- `PackageSourcePageViewModel.cs`：`PackageSourceCall<T>`（typed `Value` + 原 `CoreResponse` 信封）+ `PackageSourcePageViewModel`，薄包装 `PackageSourceService` 的 9 个方法：`SourceList / Installed / SourceShow / Show / Verify / Install / Upgrade / Uninstall / Audit`，参数与旧页面调用逐字一致。

### 2) 页面接入（只改 `PackageSourcePage.xaml.cs`；391 → 360 行；XAML 未改）

- 删除 `using System.Text.Json.Nodes;` 与全部 `res.Result is JsonObject` / `view["x"]` / `is JsonArray` / `JsonValue.TryGetValue` / `S(...)` / `ToJsonString()` 读取；改为 `PackageSourcePageViewModel` + typed 字段。`Err(res)` 仍收原 `CoreResponse`。
- 保留全部 XAML 控件名、事件处理器与签名、确认闸逻辑（`ConfirmOk` / `NF-PKG-010`）、错误与状态文案、`ApplyOperation` / `SourceArg` / `FillIdVersion` / `ShortDigest` / `Sig` 行为。旧页全部 194 个字符串字面量在新 page + Domain 中可找到（缺失 0；仅 16 个 JSON 属性键移到 Domain）。
- 服务调用：页面每个 click handler 仍取 `_svc.PackageSources!` / `vm = new PackageSourcePageViewModel(svc)`，经 VM 转发原服务调用（V6 页级「Click handler 内有 `_svc.`」静态锚点保留）；参数、confirm=true、ackDependents 与旧一致。
- 移除旧私有 no-op 兼容入口 `InsertInstalled(JsonObject, JsonObject)`（旧实现只做 DeepClone 并丢弃，无副作用，不影响显示）。

### 3) 测试与静态门

- `PackageSourceViewTests.cs`（`Run(Check)`）：覆盖 `PackageSourceText` 的 S/对象/数组/布尔/字符串/Raw 语义；`SourceList`（source/ref、raw count 含杂项、跳过非对象、signature 有/无/null 字段）；`InstalledList`（installed/upgrades 原始计数与 typed 字段、bool/数字文本、null 字段）；`Detail`（found strict bool、package/source/files/issues/record/installed_versions JSON 文本）；`Verify`（checks 布尔文本、null record 空串、issues、signature）；`Operation`（install/upgrade/uninstall、lock_advisory、record/removed、local_repo 仅字符串、warnings、dependents（含非对象）、audit）；`Audit`（count 数字文本、events、null package/signature）；7 个入口的 null/非对象/空对象边界；`PackageSourceCall<T>` 与 VM 方法存在性。
- `app/tests/test_windows_packagesource_typed_view.py`（6 条静态门）：Domain 文件/类型/入口/文本 helper/无 XAML 依赖/无节点类型；页面零 JSON token（含 JsonSerializer/JsonDocument/JsonElement）；页面经 typed VM/parser 全部路径；`_svc.PackageSources` 锚点；XAML 事件/控件/旧文案；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含新增 PackageSourceViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · exit 0（00:00:31.77）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前 metrics：json_object=1634（baseline 1707）、json_node=165（168）、get_value_generic=246（248）、
# null_forgiving=0、empty_catch=0、async_void=0；members: max_lines=123、ge_60=20、ge_100=1（与 baseline 同值）。
# 注：总计数是共享工作区当前值，含并发其他 A-02 页面的下降。

# 新静态门 + v6_20 + Windows V6 静态门
python -X utf8 -m pytest app/tests/test_windows_packagesource_typed_view.py app/tests/test_v6_20_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py -q --tb=short -p no:cacheprovider
# 24 passed in 2.90s

# 扩展 Windows 静态面
python -X utf8 -m pytest app/tests/test_windows_packagesource_typed_view.py app/tests/test_v6_20_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 51 passed in 10.01s
```

说明：首次静态门把 `JsonValueKind` 误判为 `JsonValue`、并把注释里的旧节点类型名当成代码使用；已把 Domain 注释改为不写节点类型名，静态门对 Domain 改用词边界匹配。`ParseDetail` 首次恰好 60 行导致 ratchet `member_blocks_ge_60` 20→21（并发 A-02 Recording 也提示）；已拆出 4 个 helper，重跑 ratchet ok。

## 剩余 / 遗留

1. 未做真实 WinUI/UIA 运行时 smoke / 手工点击验证：已做 Release x64 编译 + Core typed parser/VM 单测 + 新静态门 + v6_20 + Windows V6 静态门 + 扩展 Windows 静态面。XAML 未改，交互流程与旧文案按源码保留，建议 lead 的 UI smoke 再确认。
2. 未跑 `test_windows_gates_freshness.py`（GATES/SELF_AUDIT 在本任务开始前已被并发改动；本任务按约束未触碰）。
3. 并发 agent 在共享 `Program.cs` 同时追加了 `RecordingViewTests` 接线（非本任务改动，未触碰）；`GATES.json` / `SELF_AUDIT.json` 的既有改动也非本任务。
4. A-02 其余页面不在本任务范围，由 lead 汇总；未 commit。

## 设计偏差/取舍

- 展示字段为 string、计数为 int（而非全部 typed 数值/bool）：旧页面把几乎所有字段直接 `PageUi.S` 拼字符串，缺键时为空串而非 false/0；保留旧文本才能让畸形/缺失输入与旧展示逐字一致。控制流只保留 `Found` 为 strict bool（复刻旧 `TryGetValue<bool>` 语义）。
- VM 是薄包装：页面仍取 `_svc.PackageSources` 并在每个 click handler 内 `new PackageSourcePageViewModel(svc)`；服务调用实际在 VM 内转发，保留原参数/确认标志/CoreResponse 信封。沿用 Dataset/Recipe 的 `PackageSourceCall<T>` 包装，`Err` 收原 `CoreResponse`。
- 保留旧私有 no-op `InsertInstalled` 删除：typed 后无意义且旧行为无副作用；其余旧文案/事件/控件未动。
- 未改 `PackageSourceService.cs`；未改 baseline/threshold / GATES / SELF_AUDIT / conftest / 测试列表；未 commit。
