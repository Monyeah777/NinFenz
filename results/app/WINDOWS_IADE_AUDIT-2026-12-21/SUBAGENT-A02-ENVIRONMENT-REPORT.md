# A-02 EnvironmentPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 EnvironmentPage.xaml.cs（原 25 个 JsonObject、top2 指标）+ 新增 App.Core/Domain/Environment + 新测试/静态门/本报告；不 commit。
- 结论：EnvironmentPage 的采集/显示/对比/清单/重跑归类/保存路径已全部切到 typed view model；页面 JsonObject 25→0、JsonArray 8→0、System.Text.Json 1→0，JsonNode/JsonValue/GetValue< 保持 0；页面 278→161 行。XAML 未改，EnvironmentService 未改，六个服务调用仍原样留在页面。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Environment/`（5 个文件）：

- EnvironmentViews.cs：typed view（EnvironmentFontEntry、EnvironmentFingerprintView、EnvironmentDiffField/DiffSummary/DiffView、EnvironmentSnapshotRow/RunRow/InvalidRow/ListView、EnvironmentSaveView、EnvironmentRebuildDiff/RebuildEnvironment、EnvironmentBlockerView/RebuildView）。EnvironmentFingerprintView 的 internal RawJson 保留核心返回原文，供 diff/save 回传。
- EnvironmentJson.cs：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement/JsonValueKind，不用旧 JsonNode 节点类型）。保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本）、旧严格 Truth（仅 JSON true 或字符串 "true" 大小写不敏感为真）、对象/数组形状容错与非对象数组条目跳过。
- EnvironmentParser.cs：EnvironmentService 的 CoreResponse → typed view 边界解析：Fingerprint / Diff / Listing / Rebuild / Save；result 非对象或不可解析返回 null，由页面沿用旧 Err；fields/snapshots/runs/invalid/blockers 只取对象条目；fonts 数组只把对象条目计入 i（旧 60 上限逻辑）；rebuild 的 environment.baseline/rebuild 仅对象时解析（空对象 {} 仍是「存在」），environment.diff 只在 fields 是数组时产生 diff 视图（空数组也产生，非数组则回退旧「无环境差异字段」）。
- EnvironmentText.cs（类名 EnvironmentPageText，避开页面生成的同名 EnvironmentText 控件字段）：旧展示/状态文案逐字搬运：TagDiff、Fingerprint、Digest、FontLines（前 60 + 溢出行 + 空清单文案）、Diff、DiffStatus、Listing、Baseline、RebuildDiff、Blockers、RebuildStatus、CaptureStatus、Saved、ShowStatus、ListStatus。
- EnvironmentPageViewModel.cs：typed 状态 Current/Previous；CurrentRaw/PreviousRaw 为回传 environment-diff / environment-save 的 JsonObject 薄边界（由 view.RawJson 用 JsonNode.Parse 原样还原，未展示字段也保留）。ClearCurrent 只清 current（保留旧 ClearDisplay 不清 _previous 的语义）；AcceptCapture 在已有 current 时把原 current 挪为 previous 再放新指纹；AcceptShown 只换 current 不动 previous。

修改：

- EnvironmentPage.xaml.cs：移除 using System.Text.Json.Nodes、_current/_previous、全部节点读取/拼接；_vm 取代字段；ShowFingerprint 参数改为 EnvironmentFingerprintView；OnCapture/OnDiff/OnList/OnRebuild/OnShow/OnSave 全部经 EnvironmentViewParser 解析 + EnvironmentPageText 文案 + _vm 状态；服务调用仍为 `_svc.Environments.Capture/Diff/List/Rebuild/Show/Save`（保留 v6_41 静态锚点 AppServices.Environments.* 经 conftest 兼容替换）。保留全部 XAML 控件名/事件/旧文案/错误码/确认闸/关键路径，OnNavigatedTo、OnPageKeyDown、OnOrderIdKeyDown、ClearDisplay、ShowFingerprint 等旧方法名保留。
- app/windows/tests/NFStudio.App.Core.Tests/EnvironmentViewTests.cs（新增）：typed view/parser/文案/ViewModel 单测（S/Truth 语义、字体对象过滤与 60 上限/空清单、diff 字段与字体增删改、清单快照/运行/坏文件、rebuild baseline/rebuild/null 文案、diff 回退、blockers、保存回执、VM 捕获/显示/清屏状态切换、raw 保留未展示字段、非对象响应→null）。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅追加 `EnvironmentViewTests.Run(Check);` 接线（同文件里 ReferenceImpact 等并发 agent 的改动未触碰）。
- app/tests/test_windows_environment_typed_view.py（新增 7 个静态测试）：页面无 JSON 类型/解析边；所有路径走 typed parser/文案/VM 且六个服务调用仍在页面；Domain 无 UI 依赖、除 VM 薄边界外无旧节点类型、parser/helper 用 JsonElement 并保留 S/Truth 语义；旧文案/旧方法/XAML 控件/事件/v6_41 静态锚点仍在；core 测试已接线。

### 文案归属

归类（classification）标签的整段拼接仍留在页面 OnRebuild，因为 v6_41 静态门直接断言页面含 "environment_difference"/"content_difference" 等字面量；其余行文案/状态文案在 EnvironmentPageText。字符串逐字保持旧输出（含空值时的空格/全角标点）。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 EnvironmentViewTests）。
- MSBuild Release x64（VS2022 Community MSBuild 17.14，`app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore`）→ exit 0；NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全部生成成功，`0 个警告 / 0 个错误`。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。当前快照：json_object 1346（baseline 1390）、json_node 162（= baseline 162）、get_value_generic 238（<=239）、max_member_block_lines 123、member_blocks_ge_60 16、member_blocks_ge_100 1、async_void 0、null_forgiving 0。页面 JsonObject 25→0、JsonArray 8→0、System.Text.Json 1→0；JsonNode/JsonValue/GetValue< 0→0。
- `python -m pytest app/tests/test_windows_environment_typed_view.py -q` → 7 passed。
- 相关门集合（新静态门 + test_v6_41_e2e::test_q10_three_surfaces_same_digest_and_studio_static + test_windows_v6_page_behaviors + test_windows_v6_pages + test_windows_xaml_wellformed + test_windows_internal_quality_ratchet + test_windows_a05_cancellation + test_windows_ux_states + test_windows_ux_design_gates）→ 51 passed。
- `python -m pytest app/tests/test_v6_41_e2e.py -q` → 11 passed（完整 v6_41 环境指纹 e2e）。
- `python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_gates_freshness.py app/tests/test_windows_ux_a11y.py -q` → 32 passed。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做编译 + 静态/单测验证；XAML 未改）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest/tests list；未 git reset。工作区中 GATES/SELF_AUDIT、ReferenceImpact、其他 SUBAGENT 文件改动不是本任务所做。
- A-02 其余页面不在本任务范围。
- EnvironmentService 公开签名仍接收 JsonObject（按约束未改它），故 JsonObject/JsonNode 只在 EnvironmentPageViewModel 的薄边界出现；页面与 parser/views/text/Json 均为 0。

## 设计偏差

- 既有 EnvironmentService 的 Diff/Save 契约接收 JsonObject，故 VM 暴露 CurrentRaw/PreviousRaw 供页面把它传给同一服务调用；页面源码不含 JsonObject 类型名（用 `is not { } raw` 模式取非空值）。
- VM 回传的原始对象由 typed view 的 RawJson（核心返回原文）经 JsonNode.Parse 原样还原，而非持有 CoreResponse.Result 的节点引用；字段与值不变（测试断言 extra 等未展示字段与 fonts 非对象条目都在），核心侧按 JSON 对象语义重新校验/摘要无差异。
- ClearCurrent 仅清 current 不清 previous，是刻意复刻旧 ClearDisplay（旧代码只置 _current=null）；因此 OnShow 失败/成功后 previous 仍为上一次采集，diff 行为与旧页面一致。
- 旧页面 OnCapture 在 `res.Result is not JsonObject` 时才走错误；现在 parser 以 JSON 根对象判定等价。空对象 {} / 缺字段的对象仍解析为全空字符串的 view（旧页面同样会显示空字段），只有非对象/null/错误响应返回 null。
- 页面保留 classification 标签拼接（v6_41 静态字面量约束），未把它下沉到 EnvironmentPageText；这与其它页面把全部文案下沉的写法略有出入，但保证了既有 v6_41 门不改。
