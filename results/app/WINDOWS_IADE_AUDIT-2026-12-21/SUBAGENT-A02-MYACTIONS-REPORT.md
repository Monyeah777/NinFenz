# SUBAGENT-A02-MYACTIONS-REPORT — A-02「JsonObject 退场」：MyActionsPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/MyActionsPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/MyActions/**`（5 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/MyActionsViewTests.cs` + `Program.cs` 追加 3 行接线；新增 `app/tests/test_windows_myactions_typed_view.py`；本报告。未改 XAML、MyActionsService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 里另有并发 Variables 的 3 行接线，非本任务改动，未触碰。
- 结论：MyActionsPage 的 JSON 读面、写请求构造全部移到 typed domain；页面 JSON token 清零（JsonObject 18→0、JsonNode 5→0、JsonArray 8→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0、ToJsonString( 14→0、JsonElement 0→0、JsonDocument 0→0）；旧行为 / 旧文案 / XAML 控件与事件 / 服务调用保持。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/MyActions/`，新增 619 行）

- `MyActionsViews.cs`（163 行）：全部读面 typed view —— `MyActionsListView{MyActionListItemView, MyActionInvalidView}`、`MyActionsShowView`（`HasAction/ActionSpecJson/Params*Json/HasParams/ParamIssues/Steps`）、`MyActionShowStepView`（`WriteText/IsWrite/ArgsJson/EffectiveArgsJson/HasUnresolved/UnresolvedJson/Issues`）、`MyActionsOperationView`（`Record: MyActionRecordView?` / `HistoryJson`）、`MyActionsRunView`（`Error/Steps/CompletedStepsJson/PendingStepsJson/ApproveStepsJson`）、`MyActionIssueView/MyActionRecordStepView/MyActionRunErrorView/MyActionRunStepView/MyActionStepErrorView`。文本字段保持旧 `PageUi.S` 语义（缺失/null 为空串，字符串取原值，其余取紧凑 JSON）；`IsWrite` 复刻 `S(write).Equals("true", OrdinalIgnoreCase)`（JSON true 与字符串 true/TRUE 都算写）。
- `MyActionsText.cs`（95 行）：旧 `S` / `ToJsonString()` / `as JsonObject` 的 typed 等价物 —— `Root`（CoreResponse→JsonElement，只接受 object）、`Text`、`Raw`、`RawValue`、`RawOr`（旧 `x?.ToJsonString() ?? fallback`，缺失与 JSON null 都回退）、`RawOrNull`（SpecBox 回填字段缺失/null 写 JSON null）、`Property`、`Object`、`ObjectItems`（旧数组 + `if (it is object)` 跳杂项）、`HasNonEmptyArray`（旧 `arr.Count > 0`，含杂项的非空数组也算）。只用 `JsonElement`/`JsonSerializer`。
- `MyActionsViewParser.cs`（239 行）：核心响应→typed view 的唯一边界，4 个入口 `List / Show / Operation / Run`；覆盖 `actions[].{id,name,version,step_count,write_step_count,param_count,action_digest}`、`invalid[].{path,code,message}`、`params.{provided,effective,missing,unknown,issues[]}`、`steps[].{index,id,op,write,capability,valid,label,args,effective_args,effective_args_digest,unresolved,issues[]}`、`record.{name,description,by,created_at,updated_at,steps[].{id,op,args}}`、`error.{step_id,step_index,op,code,message,fix}`、`steps[].error.{code,message,fix}`、`completed_steps/pending_steps/approve_steps/history`。`BuildSpecJson` 复刻旧回填 SpecBox 的四字段对象文本（name,description,params,steps，缺失/null 为 null，忽略额外字段）。根非 object / 不可解析返回全默认 view（复刻旧空响应回退）；数组只取 object 项。
- `MyActionsPayloads.cs`（65 行）：唯一请求节点边界 —— `MyActionSpecPayload.Parse` / `MyActionParamsPayload.Parse` 复刻旧 `ParseSpec` / `ParseParams`（trim、空规格/非 object/解析失败文案与异常消息、空参数文本→`new JsonObject()`），并 `Value` 原样回传 `MyActionsService` 的既有 `JsonObject` 形参。payload 只解析/持有/回传，不读业务字段、不构造/改写业务 JSON。
- `MyActionsPageViewModel.cs`（57 行）：`MyActionsCall<T>{Value, Response}` + `MyActionsPageViewModel` 五个方法 `List() / Show(name,id,version,parameters) / Save(spec,confirm,reason) / Update(name,id,spec,expectedVersion,confirm,reason) / Run(name,id,version,parameters,approveSteps)`；逐字转发 `MyActionsService` 的 `_service.List()/_service.Show(...)/_service.Save(...)/_service.Update(...)/_service.Run(...)`，confirm/reason/approveSteps 原样传，不自动补 consent/confirm/reason；`Response` 保留 `CoreResponse` 供旧 `Err` 文案。

### 2) 页面接入（只改 `MyActionsPage.xaml.cs`；370 → 328 行）

- 删除 `using System.Text.Json.Nodes;` 与全部节点读取 / 旧 `ParseSpec/ParseParams` 的 JSON 逻辑；新增 `using NFStudio.App.Core.Domain.MyActions;`、`using System.Text;`；`private MyActionsPageViewModel ViewModel() => new(_svc.MyActions.Require());`。
- `OnList/OnShow/OnSave/OnUpdate/OnRun` 改为 `var call = ViewModel().List()/Show(...)/Save(...)/Update(...)/Run(...)`，`call.Response.Ok` 判失败并 `ShowError(call.Response)`，成功读 `call.Value`；`ReportSaveFailed(call.Response.Error?.Code ?? "")` 与 `ReportSaved(call.Value.Name)` 保持旧调用。`OnNavigatedTo` 仍直接读 `_svc.MyActions?.Root`。
- `RenderShow(MyActionsShowView)` / `RenderOperation(MyActionsOperationView)` / `RenderRun(MyActionsRunView)` 用 typed 字段拼旧文本；为控制成员块长度，把 PARAM ISSUE / ISSUE 合并为 `AppendIssues`、show 步骤循环拆为 `AppendShowSteps`（输出文本逐字不变）。
- 保留全部旧行为分支：`_svc.Ensure()`、空/坏 JSON 错误文案、version/expected_version ≥1 整数校验、确认勾选与 reason 原样传、show 回填 `_fillingSpec=true/finally false` 且 `ShellActivity.ResetSave()`、`ApprovedSteps` 只收选中写步骤、运行非 succeeded 的 ErrorText 兜底文案、全部 `AutomationProperties.SetName`。
- XAML 未改：10 个事件处理器（含继承 OnBack）与 26 个 `x:Name` 全部保留；`SpecBox.TextChanged += OnSpecTextChanged`、`_fillingSpec = true;` 等壳层保存状态钩子保留。旧页面全部 161 条唯一字符串字面量在新 page + Domain 中 **0 缺失**（脚本比对 `git show HEAD:...MyActionsPage.xaml.cs`）。

### 3) 测试与静态门

- 新增 `MyActionsViewTests.cs`（206 行，`Run(Check)`）：`MyActionsText` 语义（string/number/bool/null/missing/object/array/转义/ObjectsItems/HasNonEmptyArray/RawOr 回退，并与旧 `JsonNode` 路径对同一响应比对 `GetValue<string>()`/`ToJsonString()`，含中文与转义）；payload 边界（成功/空文本→`{}`/非 object/解析错误与旧文案全等）；List/Show/Operation/Run 全部嵌套字段、非 object 杂项跳过、null/缺失回退、`IsWrite` 的 JSON true 与字符串 TRUE、`ActionSpecJson` 四字段顺序与 null 占位；非 object/无 result 默认 view。
- 新增 `app/tests/test_windows_myactions_typed_view.py`（223 行，6 条静态门）：domain 文件存在；页面 0 JSON token/旧边；domain UI-free 且除 payload 边界外 0 节点类型；页面经 typed VM/parser/view 字段；XAML 控件/事件/旧文案与 V6-60 锚点（`approve_steps` / `ApprovedSteps` / `NF-MA-`）保留；Core 测试接线。
- Core 测试接线：`Program.cs` 追加 `NFStudio.App.Core.Tests.MyActionsViewTests.Run(Check);`（3 行，含注释）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 MyActionsViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 本轮新增后的成员块：最大 32 行（新文件 ge_60 = 0）

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_myactions_typed_view.py -q --tb=short -p no:cacheprovider
# 6 passed in 0.41s

# 相关 V6 gate（V6-60 MyActions e2e 14 条 + 页面/行为/UX undo）
python -X utf8 -m pytest app/tests/test_v6_60_e2e.py -q --tb=short -p no:cacheprovider
# 14 passed in 12.85s
python -X utf8 -m pytest app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_undo.py app/tests/test_windows_myactions_typed_view.py -q --tb=short -p no:cacheprovider
# 27 passed in 1.18s

# 其余 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 27 passed in 6.37s
python -X utf8 -m pytest app/tests/test_windows_q0_encoding.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_terms.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_ux_responsive.py app/tests/test_windows_i18n_resources.py -q --tb=short -p no:cacheprovider
# 46 passed in 84.48s
```

## 设计偏差 / 说明

- `MyActionsService.cs` 不在可改面（只负责页面）；其 `Save/Update/Show/Run` 既有签名要求 `JsonObject` 入参，因此新增的 `MyActionsPayloads.cs` 是唯一保留节点类型（`JsonObject`/`JsonNode.Parse`）的请求边界文件（仿 Mapping 的 `MappingPayloads.cs`）。页面与所有读面/parser/text/VM 均 0 节点 token；Domain 其余 4 文件经 `\bJsonObject\b...` 词边界检查为 0（`JsonValueKind`/`JsonValue` 属性名不算）。
- `MyActionsPage.xaml.cs` 里 `RenderShow` 的 59 行单块已拆小（现 25 行 + `AppendShowSteps` 18 行 + `AppendIssues` 5 行）；输出文本逐字等价，未改变旧行为。
- 旧 `S()` 对非字符串取 `JsonNode.ToJsonString()`；typed `MyActionsText.Text/Raw/RawOr` 用 `JsonSerializer.Serialize(JsonElement)` 取紧凑 JSON。单测用同一 `CoreResponse` 对照旧 `JsonNode` 的 `GetValue<string>()` / `ToJsonString()`（含中文、转义、对象/数组、number/bool）已验证相等。
- `RawOr` 用「缺失或 JSON null → fallback」复刻旧 `?.ToJsonString() ?? fallback`；旧 `new JsonObject{...}.ToJsonString()` 的 SpecBox 回填由 `BuildSpecJson` 固定四字段顺序与 null 占位复刻。
- 未跑 WinUI 交互式 UI smoke / 读屏器实机（本环境仅静态契约 + x64 构建 + Core 单测）；未改 XAML/resw。

## 剩余 / 遗留

- 本任务范围内无遗留。仓库既有 GATES/SELF_AUDIT 收口字段与并发其他页面（Variables 等）的改动不在本任务范围，未触碰。
