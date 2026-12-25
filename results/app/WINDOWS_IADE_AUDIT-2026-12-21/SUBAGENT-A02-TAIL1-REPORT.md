# SUBAGENT-A02-TAIL1-REPORT — A-02 最后两页：OfflineTaskPackagePage / IadePage typed 迁移

- Timeline：tree=tree-8e24d54d8f5d9ac3 · task=a-02
- 日期：2026-12-26
- 范围：修改 app/windows/src/NFStudio.App/Pages/OfflineTaskPackagePage.xaml.cs（274 行，行数不变）与 app/windows/src/NFStudio.App/Pages/IadePage.xaml.cs（599→586 行）；新增 app/windows/src/NFStudio.App.Core/Domain/OfflineTaskPackage/**（4 文件、624 行）与 Domain/Iade/**（5 文件、416 行）；新增 app/windows/tests/NFStudio.App.Core.Tests/OfflineTaskPackageViewTests.cs（546 行）与 IadeViewTests.cs（337 行），并在 Program.cs 末尾追加两条 Run(Check) 接线；新增 app/tests/test_windows_offlinetaskpackage_typed_view.py（372 行、6 条静态门）与 app/tests/test_windows_iade_typed_view.py（382 行、6 条静态门）；本报告。
- 结论：两页的 JsonObject / JsonNode / JsonArray / JsonValue / GetValue< / System.Text.Json 全部为 0；读面全部改走 typed view + parser + ViewModel。XAML 未改（控件名/事件/旧文案/键盘与读屏锚点原样），服务调用与入参次序原样保留。未改 baseline/threshold、GATES / SELF_AUDIT / conftest / .github 测试列表；未 git reset/stash/checkout；未 commit。不含页面可见文案外迁（沿用 TaskCenter 的接受形态，旧文案仍在页面）。

## 做了什么

### Domain/OfflineTaskPackage（4 文件、624 行）

- `OfflineTaskPackageViews.cs`（203 行）：16 个 typed record — Export / Summary / Entry / Inspect / Issue / Verify / Package / List / RunResult / HumanConfirm / ImportResult / Confirm / ResultShow / ResultVerify / ResultEntry / ResultList。文本字段一次读定为旧 S 语义（字符串原文；数字/布尔/对象/数组紧凑 JSON 文本；缺键/null 空串）；`Verify.Ok`/`ResultVerify.Ok` 保存展示文本 + `OkValue`（旧 Truth 分支）；`ImportResult.HumanConfirmed` 同为文本 + `HumanConfirmedValue`；`ResultShow.HumanConfirmJson` 复刻旧 `ToJsonString() ?? "null"`（缺失/null 默认 `"null"`）；`InvalidCount` 为原始数组长度。
- `OfflineTaskPackageText.cs`（100 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只用 JsonElement / JsonValueKind）。Root 只接对象；Text 复刻旧 S；Truth 复刻旧 Truth（bool true 或字符串 "true" 大小写不敏感）；Object 复刻 as 对象；CompactOr 复刻 `node?.ToJsonString() ?? fallback`；ArrayItems 保留全部元素；ObjectItems 复刻 `if (x is 对象)` 过滤（entries/packages/results/issues/invalid 行）；ArrayCount 取原始数组长度（含非对象项）。
- `OfflineTaskPackageViewParser.cs`（229 行）：10 个入口 — Export / Inspect / Verify / List / RunResult / ImportResult / Confirm / ResultShow / ResultVerify / ResultList。Result 非对象/Error envelope/不可序列化/parse 异常 → null（页面回退全空 view，等价旧 `S(c?["x"])` 的逐字段空串）。Summary 仅当是对象时存在（旧 `as JsonObject`）；human_confirm 同理。不调用服务、不做文件 IO、不改写 digest。
- `OfflineTaskPackagePageViewModel.cs`（92 行）：10 个 typed `Last*` 状态 + `Accept*`（对 null 抛 ArgumentNullException）+ `Clear()`。旧页这些结果本来只是局部变量；VM 只保存 typed view，不参与显示、不接触 JSON/XAML。

### Domain/Iade（5 文件、416 行）

- `IadeViews.cs`（119 行）：15 个 typed record — Document / DocumentList / Block / Annotation / Open / Hit / Search / Stats / Import / FolderImport / Repair / CcosImport / Sync / CatalogVerify / Path。与旧页 `GetValue<string>()`/`GetValue<int>()` 语义对齐：可空字符串/可空整数保留 null，页面沿用原 `?? fallback`；列表只含旧 `OfType<对象>()` 的对象项，计数用原始长度。
- `IadeText.cs`（71 行）：CoreResponse → JsonElement 边界；`StringOrNull`（字符串原文，缺失/null/非字符串 → null）、`IntOrNull`（TryGetInt32；缺失/null/非整数 → null）、`Object`、`ObjectItems`（跳过非对象）、`ArrayCount`（原始长度）、Root/Property。这是 GetValue 语义的 typed 等价物，不走 PageUi.S。
- `IadeViewParser.cs`（152 行）：11 个入口 — Documents / Open / Search / Stats / Import / FolderImport / Repair / CcosImport / SyncImport / CatalogVerify / Path。复刻旧 `response.Result?[...]` 的 null 回退：missing document id → ""、缺失/非整数 int → 0、非数组/非对象 → 空/0；不调用服务、不碰 UI。
- `IadePageViewModel.cs`（62 行）：取代旧 `List<JsonObject> _documents/_blocks/_annotations/_hits`；`Documents/Blocks/Annotations/Hits` 只读视图；`AcceptDocuments`（清空+重建）、`AcceptOpen`（同时替换 blocks/annotations）、`AcceptHits`/`ClearHits`、`FindDocument`/`FindDocumentIndex`/`FindBlockIndex`（保留旧 FirstOrDefault/FindIndex 语义）、`Clear()`；null 参数抛 ArgumentNullException。
- `IadeReceiptPayload.cs`（12 行）：唯一旧节点类型边界 — `public static JsonObject? Parse(string json) => JsonNode.Parse(json) as JsonObject;`。既有 `IadeWorkspaceService.VerifyReceipt(JsonObject receipt)` 签名不变；这里只把回执文件 JSON 文本原样解析成既有入参（非对象/JSON null → null；坏 JSON 照旧抛 JsonException），不读字段、不保留核心返回。其余 4 个 Domain 文件 0 旧节点类型。

### 两页改动

- OfflineTaskPackagePage：删除 `using System.Text.Json.Nodes` 与全部节点读取；新增 `using NFStudio.App.Core.Domain.OfflineTaskPackage;` 与 `_vm`。OnExport / OnInspect / OnVerify / OnList / OnRunResult / OnImportResult / OnConfirm / OnResultShow / OnResultVerify / OnResultList 各成功路径改为 `OfflineTaskPackageViewParser.X(r) ?? new 空View()` + `_vm.AcceptX(view)`，随后旧格式文案逐字拼装（`S(x)` → `view.X`，null 分支 → `?? ""`；旧 `Truth` → `*Value`）；10 个服务调用与传参、10 个「核心服务未就绪」分支、失败文案/ShowError/ClearErrors、AutomationProperties 与键盘事件全部原样。
- IadePage：删除 `using System.Text.Json.Nodes` 与四个节点列表；新增 `using NFStudio.App.Core.Domain.Iade;` 与 `_vm`。Refresh/OnDocSelected 经 Documents/Open parser + `AcceptDocuments`/`AcceptOpen`；LoadSearchPage 经 Search + `AcceptHits`/`ClearHits`；ImportFile/ImportText/ImportFolder/Repair/ImportCcosResult/VerifyCatalog/CreateCcosTask/CreateAsset/ImportSync 的字段读取改 typed view（null → 旧 `??` 默认值）；Review/Annotation/Block/Rename 读取改为 `_vm.Annotations`/`_vm.Blocks`/`_vm.FindDocument`；OnVerify 回执文本走 IadeReceiptPayload 后再 `VerifyReceipt(receipt)`。18 个 `_svc.Ensure()`、29 处 `_svc.IadeWorkspace.Require()`、旧状态栏/对话框文案、全部事件处理器与选择逻辑原样。

### 关键语义保持（测试逐项对照旧表达式）

- Offline：缺失/null → ""（数字/布尔/对象/数组取紧凑 JSON），Truth 兼容字符串 true（大小写不敏感）而数字 1 为假；verify 的展示文本与分支布尔分离；import 后 `human_confirmed` 的文本/Truth 分离；result-show 的 `human_confirm` 保留 `ToJsonString()` 语义（缺失/null 显示 "null"，对象/数组/字符串紧凑 JSON、字符串带引号）；invalid 计数取原始数组长度（含非对象项）而行显示只含对象项；issues 同样只含对象项；非对象 summary/human_confirm → null → 页面回退 ""；非对象 Result → 页面显示与旧 S(null) 等价的空字段文本。
- Iade：`GetValue<string>()` 返回 null 的字段仍可为 null（页面沿用 `?? "document"`/`?? "?"`/`?? ""`/`?? "candidate"`/`?? id`/`?? ""`）；`GetValue<int>() ?? fallback` 的 stats（documents 回退当前文档数、其余 0）与搜索 total（回退当前页 hit 数）保留；文档/块/标注/命中只收对象项、计数与旧 OfType 后 n 一致；search 先清空旧 hits 再判 Ok；sync 冲突数来自首次响应，覆盖成功后 imported/skipped/overwritten 取 overwrite 响应，状态栏冲突数仍用首次 conflictCount；回执非对象/JSON null 的「回执不是 JSON object」、坏 JSON 的「读取失败：…」分支保留。
- Core 测试中 `LegacyS`/`LegacyTruth`（Offline）与 `LegacyString`/`LegacyInt`（Iade）直接以旧 JsonNode 表达式作对照；新增 payload 边界断言确认 `IadeReceiptPayload` 只有 Parse 一行使用旧节点类型。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含新增 OfflineTaskPackageViewTests / IadeViewTests）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 最终快照（含并发页面迁移）：json_object 1052（baseline 1080）、json_node 136（<=142）、
# get_value_generic 56（<=99）、ensure_calls 102（=102）、async_void 0、null_forgiving 0、empty_catch 0、
# max_member_block_lines 123（=123）、member_blocks_ge_60 14（=14）、member_blocks_ge_100 1（=1）
# i18n lint：{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 2028, "baseline_cjk_code_literals": 2031}

# 新静态门 + 相关 v6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_offlinetaskpackage_typed_view.py app/tests/test_windows_iade_typed_view.py app/tests/test_v6_53_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 77 passed in 17.62s（含两条新静态门共 12 条；test_v6_53_e2e 通过）

# git diff --check（两页 + Program.cs）→ exit 0
```

- 页面 JSON token 自检：OfflineTaskPackagePage.xaml.cs JsonObject 10→0、JsonNode 0→0、JsonArray 9→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0、S( 111→0、Truth( 3→0；IadePage.xaml.cs JsonObject 9→0、JsonNode 1→0、JsonArray 9→0、JsonValue 0→0、GetValue< 42→0、System.Text.Json 1→0、S( 0→0、Truth( 0→0。两页 `using System.Text.Json` 均已删除。
- 旧字符串字面量自检：OfflineTaskPackagePage 旧版 139 条唯一字符串字面量在 page+Domain 中 139/139 可找到（58 条 JSON 字段名移入 Domain）；IadePage 旧版 134 条唯一字符串字面量中 120 条原样出现、其余 14 条是含表达式插值的格式模板（errors?.Count、stats Result 读取、conflicts.Count、blocks/annotations Count 等）改写为等价 typed 变量插值，输出文本相同；静态门逐条钉住中文文案锚点。
- 新 Core 测试覆盖（OfflineTaskPackageViewTests）：Text/Truth/CompactOr/ArrayItems/ObjectItems/ArrayCount/Root 旧语义逐值对照；16 个 typed view 全字段 + 空默认 + 非对象/非数组/混合数组；verify/result-verify 的 ok 文本与 Truth 分离、字符串 TRUE/数字 1；import 的 human_confirmed 文本/Truth；result-show 的 human-confirm null/missing/string/object/array；invalid 原始 Count 与对象过滤；10 个 parser 的 Error/null/非对象边界；10 个 Accept*/Clear/null 拒绝。
- 新 Core 测试覆盖（IadeViewTests）：StringOrNull/IntOrNull 与旧 GetValue 逐值对照（缺失/null/非字符串/非整数/数组等）；Root/Object/ObjectItems/ArrayCount；Documents/Open/Search/Stats 及 7 类操作结果全字段 + 默认 + 非对象/混合数组；VM 的接受/替换/查找/清空/null 拒绝；11 个 parser 的 Error/null/非对象边界。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未跑」注记仍在）。
- 未 commit；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset。两条新静态门未登记进 .github 显式 pytest 列表（按约束不动该列表，留给 lead 收口）。
- 工作区中的其他页面迁移（AssemblyView / CommandPalette / EvidenceGap / HumanConfirm / LocalModel / ReadingSet 等）、app/results/GATES.json / SELF_AUDIT.json 修改及根目录临时物是并发会话或既有状态，不属于本任务改动；本报告数字为并发改动回稳后的最终复跑结果。Core 测试首跑曾遇并发 LocalModel 断言失败，稍后复跑已全绿。
- Iade 真机交互（导入/打开/标注/审阅/搜索翻页/同步覆盖对话框/回执验签）仍依赖 lead 的端到端或实机阶段；本任务用 Core 单测覆盖 parser/VM 语义。

## 设计偏差

- 与 TaskCenter / Context 同型：展示文案/行格式全部保留在页面（CJK i18n 计数由 2031 降到 2028，未反弹）；Domain 只做 JSON 读取语义与 typed 模型，不做文案拼装。
- Offline：旧页对 Result 非对象/缺失时通过 `c?[...]` 得到空串；新页 parser 返回 null，页面用空 view 继续拼装，最终文案与旧 S(null) 相同；若核心返回畸形（例如 summary 为数组）旧 `as 对象` 本就是 null，新实现一致；issues/invalid 非对象项旧页跳过、新 ObjectItems 同样跳过。仅对「旧页会因 GetValue<T> 抛异常的非类型化畸形响应」更宽容（读成 null/空 view），正常核心响应一致。
- Iade：旧页直接用 `GetValue<string>()`，可空；typed view 用 `string?` 保留 null（没有强行改成 S 的空串），页面保留原 `?? fallback`，因此可见文案与分支一致；IntOrNull 对非整数（如字符串数字/小数/布尔）返回 null 回退 0，旧 GetValue<int>() 可能抛异常——仅畸形响应容错偏差。
- Iade 的 `JsonObject`/`JsonNode` 只出现在新增 `Domain/Iade/IadeReceiptPayload.cs`（12 行）的薄 payload 边界：既有 `VerifyReceipt(JsonObject)` 签名接收节点对象，必须由某处把回执文本解析成该入参；页面只用 var 接收返回值、不含这些 token，核心返回读取仍全部经 IadeViewParser（JsonElement）。静态门对 payload 文件单独只放行 Parse 入口（禁止 GetValue/字段下标/foreach 等），其余 Domain 文件 0 旧节点类型。
- Offline 的 `OfflineTaskPackagePageViewModel` 额外保存「最近一次成功展示」的 10 个 typed view（旧页只用局部变量）。页面显示仍用局部变量，VM 状态仅供测试/后续扩展，不改变 UI 行为。
