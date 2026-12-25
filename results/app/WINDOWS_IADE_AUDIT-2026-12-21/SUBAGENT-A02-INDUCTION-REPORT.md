# SUBAGENT-A02-INDUCTION-REPORT — A-02「JsonObject 退场」：InductionPage typed view / parser / VM / proposal 编辑边界

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/InductionPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Induction/**`（6 文件，559 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/InductionViewTests.cs`（353 行）+ `Program.cs` 追加 6 行 `InductionViewTests.Run(Check)` 接线；新增 `app/tests/test_windows_induction_typed_view.py`（245 行）；本报告。未改 InductionPage.xaml / InductionPage.States.cs / InductionService.cs / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。工作区另有并发 agent 的 ImpactPage / Domain/Impact / GATES.json / SELF_AUDIT.json 等改动，未触碰；`Program.cs` 里并发 Impact 的接线原样保留。
- 结论：InductionPage 全部 JSON 读面/编辑面切到 typed Domain/Induction 的 view/parser/text/proposal/VM；页面 JSON token 清零（JsonObject 24→0、JsonNode 2→0、JsonArray 8→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0、ToJsonString 6→0、Truth( 1→0）；页面 222→199 行（git diff 80 insertions / 103 deletions）。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Induction/`，新增 559 行）

- `InductionViews.cs`（103 行）：全部 typed view —— `InductionDraftView`（Id/State/InductionDigest/Candidates）、`InductionCandidateView`（Kind/Cid/Status/Support/Coverage/Evidence/HasOriginalProposal/OriginalProposalIsObject/OriginalProposalText/ProposalIsObject/Proposal/DiffIsNonEmptyArray/DiffText）、`InductionEvidenceView`（Sid/Path/Quote）、`InductionIssueView`（Code/Path/Message/Fix）、`InductionInstanceCheckView`（Sid/SameShape）、`InductionShapeCheckView`（SameShape/SameText/SkeletonMarkdown/InstanceChecks）、`InductionCheckReportView`（Verdict/Ok/State/InductionDigest/ShapeCheck/Issues）、`InductionCheckView`（Draft/Report）、`InductionRefView`（Id/Path）、`InductionApplyView`（Recipe/Spec/Template/Graph/InductionDigest/AlreadyApplied/Draft）。字符串字段沿用旧 S(...) 语义（缺失/JSON null 为空串；数字/布尔/对象/数组取紧凑 JSON 文本）。
- `InductionJson.cs`（76 行）：旧 S/Truth 的 typed 等价物，只用 `JsonElement` 读面 —— `Root(CoreResponse)`（`JsonSerializer.SerializeToElement`，非 object → null）、`NodeText`、`Property`、`Object`、`Read`、`Truth`（JSON true 或字符串 "true" 大小写不敏感，复刻旧 PageUi.Truth）、`IsNull`（缺失或 JSON null；空串/0/false 不算缺失）、`ObjectItems`（跳过非 object 条目，复刻旧 continue）、`Compact`（旧 ToJsonString 紧凑文本）。
- `InductionParser.cs`（146 行）：核心响应 → typed view 的唯一边界：`Draft / ParseDraft / ParseCandidate / Check / ParseReport / ParseShapeCheck / Apply`，覆盖旧页读取的全部嵌套字段：draft.{id,state,induction_digest,candidates[]}、candidate.{kind,cid,status,support,coverage,evidence[].{sid,path,quote},proposal,original_proposal,diff}、check.{draft,report.{verdict,ok,state,induction_digest,shape_check.{same_shape,same_text,skeleton_markdown,instance_checks[].{sid,same_shape}},issues[].{code,path,message,fix}}}、apply.{recipe,spec,template,graph}.{id,path}、induction_digest、already_applied、draft。根不是 object → null，沿用旧 Err / 「check 未返回 report」/ SetDraft(no-op) 分支。
- `InductionProposal.cs`（105 行）：候选 proposal 的 typed 编辑器，同时是 **Domain/Induction 里唯一允许出现 JSON 节点类型的文件**。读：`CompactText`（旧 ToJsonString）、`Text(name)`（旧 S(node) 文本语义，经 SerializeToElement + InductionJson 实现，无 GetValue<）、`Flag(name)`（旧 `p[name] is not null && Truth(p[name])`）、`ExamplesText`（examples 是数组才返回紧凑 JSON）。写：`SetName/SetKind/SetRequired/SetLabel/SetLevel`（沿用旧 JsonObject 索引器「原位替换 / 新键追加」顺序）、`TrySetExamples`（必须 JSON 数组，文案逐字保留「examples 必须是 JSON 字符串数组」/「examples 不是合法 JSON：」）。解析：`TryParse(text, out proposal, out error)` 用 `JsonDocument.Parse` + `RootElement.Clone()` + `JsonObject.Create`（3 种结局 Ok / InvalidJson（error=异常 Message）/ NotObject，等价旧 `JsonNode.Parse(...) as JsonObject` 的 catch 与 null 分支）。`ToRequest()` 返回 `JsonObject` 供 `InductionService.Edit`（唯一节点边界出口）。
- `InductionText.cs`（76 行）：旧页面展示文案逐字搬运 —— StartStatus、DigestLine、CandidateLine（evidence sid Distinct+OrderBy、original_proposal 非 null → " (edited)"、proposal 紧凑文本 >70 → 前 70 + "…"）、CandidateDetail、EvidenceLine（sid @ path + 引文：quote + 非空 diff + 对象原提案）、DecideStatus、EditStatus（diff 缺失/JSON null → "[]"）、CheckStatus、ShapePreview（骨架 + 逐实例 sid:same_shape）、IssueLine、ApplyStatus、AppliedText（新对象四路径 + 下一单 recipe start / 做法卡 recipe card）。
- `InductionPageViewModel.cs`（53 行）：`InductionCall<T>`（typed Value + 原 CoreResponse 信封）与 `InductionPageViewModel`：Root / Start / Accept / Reject / Edit / Check / Apply / Show。参数与旧页面调用逐字一致，原样转发 InductionService；Edit 把 `InductionProposal` 经 `proposal.ToRequest()` 交给 `_service.Edit(...)`；VM 无 UI 依赖、无 JSON 节点类型。

### 2) 页面接入（只改 `InductionPage.xaml.cs`；222 → 199 行）

- 删除 `using System.Text.Json.Nodes;`、旧 `JsonObject? _draft` / `List<JsonObject> _cands` / 内联 `S(...)`/`Truth(...)`；改为 `using NFStudio.App.Core.Domain.Induction;`、`InductionPageViewModel? _vm`、`InductionDraftView? _draft`、`List<InductionCandidateView> _cands`；OnNavigatedTo 构建 `_vm = _svc.Inductions is { } ind ? new InductionPageViewModel(ind) : null`（服务 null 时保持 null 并沿用旧未就绪文案）。
- 全部 XAML 事件处理器名称/签名不变：OnStart / OnCandidateSelected / OnAccept / OnReject / OnEdit / OnCheck / OnApply（OnBack 由生成的 PageBack.g.cs 提供），SelectKind 使用 KindBox 初始化不变；控件名全部未动；XAML 未改。
- 旧行为分支保留：服务未就绪文案与 `PageStates.InductionCoreNotReady/StartFailed/CheckFailed`、`ShowNoIssues/HideNoIssues`；OnStart 空路径提示与 Split/Trim 规则；OnEdit proposal 非法 JSON / 非 object 两条提示与 examples 解析失败提示接入原 DecideStatusText；slot 的 name/kind/required/examples 与 structure+Header 的 label/level 编辑条件；`KindBox.SelectedItem as string ?? p.Text("kind")`；`RequiredCheck.IsChecked == true`；`FromLibraryCheck.IsChecked == true`；apply 确认闸「请先勾选「我确认…」——未确认不会写入」、`_lastDigest.Length > 0 ? _lastDigest : null`、`confirm: true`；所有 Err(call.Response) 文案与状态文本更新路径保留。
- 顶层点击处理器经 `var svc = _svc.Inductions;` + `Vm(svc)` 惰性建 VM，保留 `_svc.` 于 Click handler 体内（V6 页面行为静态门要求）；`_vm` 在 OnNavigatedTo 重置并按当前 ServiceGraph 新建。
- 页面不再拼 JSON：详情文案/列表行/证据行/校验摘要/问题行/入库文本全部走 InductionText；proposal 文本走 `p.CompactText`；字段读取走 `p.Text(name)` / `p.Flag(name)` / `p.ExamplesText`。

### 3) 测试与静态门

- `InductionViewTests.cs`（353 行，`Run(Check)`）：Draft 解析（字段/类型文本化/evidence 只取 object/original_proposal 的 null 与空串/`error=json` 判定/diff 空数组与 JSON null）、CandidateLine/CandidateDetail/EvidenceLine/DecideStatus/EditStatus/CheckStatus/ShapePreview/IssueLine/ApplyStatus/AppliedText 精确文案、proposal 截断 70；Proposal 编辑（顺序保持、原位替换、新键追加、examples 数组规范化、3 类失败不改原对象、4 种非 object、空/坏 JSON）；Flag 真值（json true / "true" / "TRUE" / "false" / 数字 / null / 缺失 / 对象 / 数组）；Check 解析（draft+report、shape_check 缺失、issues 只取 object、稀疏字段与空文案）；Apply 解析（四个 ref、非 object ref、already_applied true、draft 缺失/非 object）；边界 null（`[]`/`"x"`/`null`/`5`/`true`、无 result）；InductionJson.NodeText/Truth/IsNull；ViewModel Root 与 7 个方法存在。
- `test_windows_induction_typed_view.py`（245 行，7 条静态门）：Domain 6 文件存在；页面零 JSON token（含 JsonDocument、`["` 索引、Truth(、ToJsonString、PageUi.S(）；页面走 typed VM/view/text 与 6 个 VM 调用、12 个 Text 调用；VM 转发 7 个同名 InductionService 调用 + `proposal.ToRequest()`；Domain 无 UI、无 GetValue<、无旧页面 JSON 助手；除 InductionProposal.cs 外零 JSON 节点类型（边界文件需有 JsonObject/JsonArray/JsonDocument.Parse/Clone/ToRequest）；Views/Parser/Json/Proposal/Text 的语义与旧文案锚点；XAML 7 事件 + OnBack + 30 控件名 + 页面旧文案/行为分支 + AutomationProperties ≥20；InductionService 契约未改；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 InductionViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App；0 个警告，0 个错误
# 首次运行遇并发 agent 的 MSBuild 占用 obj intermediatexaml NFStudio.App.dll（CS2012 文件锁，非代码错误）；等待锁释放后原命令重跑成功。

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# collect：json_object=1315、json_node=159、get_value_generic=238、null_forgiving=0、empty_catch=0、member max_lines=123、ge_60=15、ge_100=1
# baseline：json_object=1346、json_node=162、get_value_generic=238、max_lines=123、ge_60=16、ge_100=1
# 本任务自身改前/改后：InductionPage.xaml.cs JsonObject 24→0、JsonNode 2→0、JsonArray 8→0、System.Text.Json 1→0、ToJsonString 6→0、Truth( 1→0；Domain/Induction 仅 InductionProposal.cs 使用 JsonObject/JsonArray（新增 JsonObject 计数 < 页面删除量，全局指标仍 ≤ baseline）。

# 新静态门 + Windows 相关门（v6 pages / v6 page behaviors / ux states / ux design gates / internal ratchet / quality ratchet / csharp coverage / xaml wellformed / i18n lint / a05 cancellation / recipe typed view）
python -X utf8 -m pytest app/tests/test_windows_induction_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_a05_cancellation.py app/tests/test_windows_recipe_typed_view.py -q --tb=short -p no:cacheprovider
# 78 passed in 26.74s

# 新静态门单跑 + V6-12 induction contract
python -X utf8 -m pytest app/tests/test_v6_induction_contract.py app/tests/test_windows_induction_typed_view.py -q --tb=short -p no:cacheprovider
# 14 passed in 0.59s（V6-12 contract 7 + 新静态门 7）
```

## 设计偏差 / 说明

- **Domain 里保留一个 JSON 节点边界文件**：`InductionProposal.cs` 是 Domain/Induction 唯一出现 `JsonObject`/`JsonArray` 的文件，因为 `InductionService.Edit(string, string, JsonObject)` 的既有签名不在本任务可改面（继承 Card `CardRequestJson` 先例）。响应读面全部是 `JsonElement`（InductionJson/InductionParser/InductionViews），页面零 JSON token；全局 JsonObject 指标仍低于 baseline。
- **proposal 解析用 JsonDocument 而不是 JsonNode**：等价旧 `JsonNode.Parse(text) as JsonObject`（JsonDocument.Parse 与 JsonNode.Parse 抛出的 JsonException 消息一致；异常 Message 原样带回页面拼「proposal 不是合法 JSON：」）。`JsonObject.Create`/`JsonArray.Create` 会保留对 JsonElement 的引用，所以先 `RootElement.Clone()` 再 Create，避免 JsonDocument Dispose 后访问（首轮单测抓到并已修）。
- **非 object 嵌套值的健壮性**：旧页 `r?["recipe"]?["id"]` 在 recipe 是非 object（非 null）时会抛 InvalidOperationException；typed parser 对非 object 的 recipe/spec/template/graph 视为缺失 → 空串，不抛（core 正常总返回对象，正常路径文案与旧一致）。
- **diff JSON null 语义**：旧 `c2?["diff"]?.ToJsonString() ?? "[]"` 对 JSON null 得 "[]"；typed `DiffText` 在缺失或 JSON null 时为 null，EditStatus 用 `?? "[]"` 还原；详情仅在非空数组时拼 diff，与旧一致。原 proposal / original_proposal 的 `is null` 用 `IsNull`（缺失或 JSON null）判定，空串算 present（仍带 " (edited)"）。
- **Check 的 draft 刷新顺序**：沿用旧页先 `SetDraft(draft)` 再判 report 缺失（「check 未返回 report」）；apply 根为 null 时用 `new InductionApplyView()` 使字段为空串，等价旧 `r?` 全空读面。
- **类型名注释**：为避免 Domain 出现旧 JSON 节点类型名，几个注释写成「旧页结果是对象」等描述性措辞（无行为影响）。
- **未做交互式 UI smoke**：本环境仅静态门 + Core 单测 + x64 构建；未运行 WinUI 点击 smoke。

## 剩余 / 遗留

- 本任务验收项全部完成（Core 单测 PASS、MSBuild Release x64 0 warning 0 error、ratchet --check ok、新静态门 7 passed、相关 v6/Windows 静态门 78 passed、V6-12 contract 7 passed）。
- 未 commit（按约束）；未改 GATES/SELF_AUDIT、baseline/threshold、conftest、XAML、InductionService、InductionPage.States.cs。
- 工作区存在并发 agent 的 ImpactPage/Domain/Impact、GATES.json、SELF_AUDIT.json 等改动，不属于本任务；ratchet 当前总计（json_object=1315 等）包含并发任务的减少量，本任务自身增减见上。
- 未发现需 lead 决策的阻塞。
