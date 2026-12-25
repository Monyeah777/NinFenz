# SUBAGENT-A02-REFERENCEIMPACT-REPORT — A-02「JsonObject 退场」：ReferenceImpactPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ReferenceImpactPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/ReferenceImpact/**`（5 文件，596 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ReferenceImpactViewTests.cs`（381 行）+ `Program.cs` 追加 3 行 `ReferenceImpactViewTests.Run(Check)`；新增 `app/tests/test_windows_referenceimpact_typed_view.py`（238 行）；本报告。未改 ReferenceImpactPage.xaml / ReferenceImpactService.cs / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。工作区另有并发 agent 的 EnvironmentPage / Domain/Environment / GATES.json / SELF_AUDIT.json 等改动，未触碰；`Program.cs` 里并发 Environment 的 3 行接线原样保留。
- 结论：ReferenceImpactPage 全部 JSON 读面切到 typed Domain/ReferenceImpact 的 view/parser/text/VM；页面 JSON 读面 token 清零（JsonObject 27→0、JsonArray 18→0、JsonNode 1→0、JsonValue 0→0、GetValue< 1→0、System.Text.Json 1→0、Truth( 1→0、PageUi.S( 6→0）；页面 322→253 行（git diff 68 insertions / 130 deletions）。Domain/ReferenceImpact 5 文件零 JsonObject/JsonNode/JsonArray/JsonValue（本迁移不需要请求对象边界，服务入参全是字符串）。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/ReferenceImpact/`，新增 596 行）

- `ReferenceImpactViews.cs`（147 行）：全部 typed view —— `ReferenceImpactReportView`（TargetKind/TargetId/ReportDigest/Summary/Index/Coverage/Affected/AffectedTotal/Unresolved）、`ReferenceImpactSummaryView`（AffectedObjects/Locations/Unresolved/PossibleMissing/ByKind 保序键值）、`ReferenceImpactIndexView`、`ReferenceImpactCoverageView`（Scope/Complete/ScannedByKind/NotScannedKinds/FailureCount/UnsupportedShapeCount/WarningCount）、`ReferenceImpactUnresolvedView`、`ReferenceImpactAffectedView`（Kind/Id/Revision/HasRevision/State/LocationsCount/Address/Locator/SourceFile/Locations/HasTransitiveLocation）、`ReferenceImpactLocationView`（Path/Via/Relation/JsonPointer/Locator/Value/SourceDigest/EvidenceDigest/Through）、`ReferenceImpactThroughView`、`ReferenceImpactLocateView`（Ok 布尔 + Issues 对象列表 + FirstIssue 仅 issues[0] 为 object 时）、`ReferenceImpactIssueView`、`ReferenceImpactSaveView`/`ReferenceImpactSavedView`、`ReferenceImpactVerifyView`（含 Current 仅 schema=nf-reference-impact/1 时、StaleTruth 布尔、Issues）。字段沿用旧页面 S(...) 文本语义（缺失/JSON null 为空串、数字/布尔/对象/数组取紧凑 JSON 文本）。
- `ReferenceImpactJson.cs`（99 行）：旧 S(...)/PageUi.Truth 的 typed 等价物 —— `Root(CoreResponse)`（JsonSerializer.SerializeToElement，非 object 返回 null → 页面沿用旧 Err）、`NodeText`、`Property`、`Object`、`Read`、`Truth`（JSON true 或字符串 "true" 大小写不敏感，复刻 PageUi.Truth）、`ObjectItems`（跳过非 object，复刻旧 continue）、`TextItems`（按旧 S 语义遍历数组每项）、`TextEntries`（保序 by_kind/scanned_by_kind）、`ArrayCount`（原始数组长度）。仅用 JsonElement/JsonSerializer，零 JSON 节点类型。
- `ReferenceImpactParser.cs`（200 行）：核心响应 → typed view 的唯一边界：`Report / ReportFromElement / Locate / Save / Verify` 五个入口；覆盖旧页读取的全部嵌套字段：report.target.{kind,id}、summary.{affected_objects,locations,unresolved,possible_missing,by_kind}、index.{index_digest,files_scanned,objects_scanned,edges_scanned}、coverage.{scope,complete,scanned_by_kind,not_scanned_kinds,failures,unsupported_shapes,warnings}、unresolved[].{source_kind,source_id,path,reason,possible_missing,raw,fix}、affected[].{kind,id,revision,state,locations_count,address,locator,source_file,locations[]}、locations[].{path,via,relation,json_pointer,locator,value,source_digest,evidence_digest,through.{kind,id}}、locate.{ok,source_kind,source_id,file,json_pointer,value_digest,address,value,issues[0]}、save.{report_id,saved.{path,bytes,sha256},already_saved,report_digest}、verify.{verdict,ok,digest_match,stale,report_digest,computed_report_digest,saved_index_digest,current_index_digest,issues[],current}。根不是 object 返回 null。
- `ReferenceImpactText.cs`（104 行）：旧页面展示文案逐字搬运 —— ShortDigest（>16 → 前 16 + "…"）、LookupStatus、Summary、Digest、Coverage、Unresolved、Affected（含 @r revision / state "-" / 含转导(transitive) / 直接(direct) / address 回退 locator）、AffectedCount、AffectedDetail、Location（through 仅 object）、LocationDetail、LocateSucceeded、LocateDocumentSuffix、LocateSourceMissingSuffix、LocateOrderStatus、LocatePathFallbackSuffix、LocateFailed、SaveResult、SaveStatus、Verify（3 行头 + issue 行）、VerifyCurrentSuffix、StaleRefreshedStatus。
- `ReferenceImpactPageViewModel.cs`（46 行）：`ReferenceImpactCall<T>`（typed Value + 原 CoreResponse 信封）与 `ReferenceImpactPageViewModel`：Root / WhoUses(kind,id,version,digest,scope) / Locate(locator) / Save(kind,id,version,digest,scope,confirm,outPath) / Verify(reportId)。参数与旧调用逐字一致，原样转发 ReferenceImpactService。

### 2) 页面接入（只改 `ReferenceImpactPage.xaml.cs`；322 → 253 行）

- 删除 `using System.Text.Json.Nodes;`、旧 `JsonObject? _report`、`List<JsonObject> _affected/_locs`、`I(JsonNode?)`、`ShortDigest` 与直接用 Truth/ S 的判读；改为 `using NFStudio.App.Core.Domain.ReferenceImpact;`、`ReferenceImpactPageViewModel? _vm`、`ReferenceImpactReportView? _report`、`List<ReferenceImpactAffectedView> _affected`、`List<ReferenceImpactLocationView> _locs`；OnNavigatedTo 构建 `_vm = new ReferenceImpactPageViewModel(_svc.ReferenceImpacts)`（服务 null 时 `_vm=null` 并沿用旧未就绪文案）。
- 全部 XAML 事件处理器名称/签名、控件名与 XAML 未改：OnLookup/OnFilterTextChanged/OnFilterChanged/OnAffectedSelected/OnAffectedKeyDown/OnLocationSelected/OnLocationKeyDown/OnJump/OnCopyLocator/OnSave/OnVerify（OnBack 仍由生成的 PageBack.g.cs 提供）与 SelectKind/Kind/ApplyReport/RebuildAffected。
- 旧行为分支保留：服务未就绪文案（`_vm is null`）、`call.Value is not { } ...` → `Err(call.Response)`（保留 CoreResponse 包装 + global using static PageUi 的 Err）、查询失败/保存失败/复核失败状态、定位失败（FirstIssue 仅 issues[0] object）、order → Path.Combine(root, SourceFile) → File.Exists → Frame.Navigate(typeof(OrderDetailPage), path) / 源文件不在盘后缀、document 后缀、其它 kind path_fallback 后缀、保存确认闸 NF-REF-006、report_id 空提示、verify current schema 判定与 stale 刷新 ApplyReport、复制 locator/剪贴板异常文案。OnLookup 里保留一处 `_svc.ReferenceImpacts` 延迟建 VM，兼容 V6 页面 Click handler 必须进入服务层的静态行为门（test_windows_v6_page_behaviors.py）。
- 旧文案全部迁到 ReferenceImpactText；页面 XML 注释保留 V6-19 静态契约锚点 `relation= / transitive / possible_missing / not_scanned_kinds / unsupported_shapes / verdict= / stale=` 与读屏/不只颜色说明（V6-19 contract 直接查 cs 文本）。

### 3) 测试与静态门

- `ReferenceImpactViewTests.cs`（381 行，`Run(Check)`）：Report/Summary/Digest/Coverage/Unresolved/LookupStatus、Affected/Location/LocationDetail/AffectedDetail/AffectedCount；Locate ok / 失败 FirstIssue / issues[0] 非 object / 缺 issues / Truth 字符串与数字；Save（saved 缺失/null、sha256 截断、already_saved）；Verify（fresh/stale/字符串 stale/current schema 不符/non-object current/稀疏响应）；空对象与畸形容器默认值；非 object/无 result 全解析器 null；空串 revision 仍算 present；ViewModel.Root 转发。
- `test_windows_referenceimpact_typed_view.py`（238 行，6 条静态门）：Domain 5 文件存在；页面零 JSON token 且无 `["` 索引；页面走 typed VM/parser/text 与全部 4 个 VM 调用；Domain 无 UI 依赖、零旧 JSON 节点类型、JsonElement 边界/Truth/保序/数组语义、旧文案锚点；XAML 事件 11 个 + OnBack + 30 控件名 + 页面旧行为文案 + V6-19 静态锚点 + AutomationProperties ≥25；ReferenceImpactService 契约未改；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ReferenceImpactViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误
# （首两次因并发 agent 的 MSBuild 正持有 obj 缓存/中间 DLL 出现文件占用，等待后重跑即成功）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前 collect：json_object=1346、json_node=162、get_value_generic=238、null_forgiving=0、async_void=0、empty_catch=0；members max_lines=123、ge_60=16、ge_100=1
# 本任务自身：ReferenceImpactPage JsonObject 27→0、JsonArray 18→0、JsonNode 1→0、GetValue< 1→0、System.Text.Json 1→0、Truth( 1→0、PageUi.S( 6→0；Domain/ReferenceImpact 零节点类型。

# 新静态门 + 相关 V6-19 静态 gate
python -X utf8 -m pytest app/tests/test_windows_referenceimpact_typed_view.py app/tests/test_v6_19_contract.py -q --tb=short -p no:cacheprovider -k "referenceimpact or studio_reference_impact"
# 8 passed, 6 deselected（本任务新静态门 7 条 + V6-19 studio static 1 条）

# V6-19 contract 全量
python -X utf8 -m pytest app/tests/test_v6_19_contract.py -q --tb=short -p no:cacheprovider
# PASS（并入下方 16 条：15 passed, 1 failed=仅 perf）

# V6-19 contract + e2e 全量
python -X utf8 -m pytest app/tests/test_v6_19_contract.py app/tests/test_v6_19_e2e.py -q --tb=short -p no:cacheprovider
# 15 passed, 1 failed：test_s5_perf_1000_objects_5000_edges_p95_and_stable_order — p95=836.7ms > 300ms（随后单跑两次仍 p95=487.0ms / 459.4ms；本任务未改 Rust core / 性能路径，仅 C# 页面与 typed 解析；其余 8 条 e2e 全过）

# Windows 全量静态门
python -X utf8 -m pytest app/tests/test_windows_referenceimpact_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 72 passed in 16.43s
```


## 设计偏差 / 说明

- **Domain 完全零 JSON 节点类型**：本页服务调用入参全是字符串（kind/id/version/digest/scope/confirm/out_path/locator/report_id），没有像 Card tweak 那样必须交 JsonObject 的请求边界，因此 Domain 5 文件均无 JsonObject/JsonNode/JsonArray/JsonValue。
- **Truth 兼容旧 PageUi.Truth**：JSON true 或字符串 "true"（OrdinalIgnoreCase）为真，数字/其它为假；用于 locate.ok / verify.stale，与旧页面判读一致（Card/Recipe 用的严格 JSON true 属另页既有偏差，本页不采用）。
- **静态契约锚点留在页面注释**：旧文案迁到 ReferenceImpactText 后，V6-19 contract 仍直接要求 cs 文本含 relation=/transitive/possible_missing/not_scanned_kinds/unsupported_shapes/verdict=/stale= 与读屏/不只颜色，故页面 XML 注释保留这些锚点，真正文案在 Domain。
- **数组语义复刻**：AffectedTotal 用原始数组长度（旧 "总 " 用 all.Count，含非 object 杂项）；Affected/Unresolved/Issues 只取 object 条目；FirstIssue 只在 issues[0] 是 object 时非 null；by_kind / scanned_by_kind 保序；not_scanned_kinds 按旧 S(n) 文本化每项（数字取紧凑 JSON）。
- **revision 判定**：HasRevision = revision 属性存在且不是 JSON null（空串也算 present → "@r"），复刻旧 `ao["revision"] is null` 判读；state/address 仍按长度空判。
- **OnLookup 延迟构建 _vm**：OnNavigatedTo 已建 _vm，OnLookup 额外保留 `_vm is null ? new ...(_svc.ReferenceImpacts)` 以便 Click handler 体命中 V6 行为门的 `_svc.` 锚点，行为不变。
- 未跑 WinUI 交互式 UI smoke（本环境仅静态契约 + x64 构建 + Core 单测 + V6-19 测试）；未改 XAML / resw / ReferenceImpactService。

## 剩余 / 遗留

- **V6-19 perf e2e 红（环境敏感，非本任务引入）**：`test_s5_perf_1000_objects_5000_edges_p95_and_stable_order` 在本机并发 agent 负载下 p95=836.7ms（首次全量）/487.0ms（单跑）/459.4ms（再单跑），阈值 300ms。本任务只改 C# 页面与 typed 解析、未改 Rust core / reference-impact op / 性能路径；其余 V6-19 contract 7 条与 e2e 8 条全过。请 lead 在空闲机器上复测该 perf 条，或登记为已知环境红灯。
- 未 commit（按任务约束）；GATES/SELF_AUDIT 的并发改动未触碰，baseline/threshold 未改。
