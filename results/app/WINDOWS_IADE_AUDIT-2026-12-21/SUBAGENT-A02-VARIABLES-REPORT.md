# A-02 VariablesPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 VariablesPage.xaml.cs（原 19 个 JsonObject、top1 指标）+ 新增 App.Core/Domain/Variables + 新测试/静态门/本报告；不 commit。
- 结论：VariablesPage 的解析/显示/清单/usage/audit/回执路径已全部切到 typed view model；页面 JsonObject 19→0、JsonArray 8→0、JsonNode 1→0、System.Text.Json 1→0；JsonValue/GetValue< 原已为 0 且仍为 0。页面 304→185 行。XAML 未改，VariablesService 未改，七个服务调用仍原样留在页面。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Variables/`（5 个文件）：

- VariablesViews.cs：typed view（VariableUsedByView、VariableEntryView、VariableManifestView、VariableManifestDisplay、VariableSnapshotRow、VariableRunRow、VariableInvalidRow、VariableListView、VariableLocationView、VariableUsageView、VariableAuditSummaryView、VariableAuditMatchView、VariableAuditIssueView、VariableAuditView、VariableReceiptView）。
- VariablesJson.cs：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement/JsonValueKind，不用旧 JsonNode 节点类型）。保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本）、旧严格 Truth（仅 JSON true 或字符串 "true" 大小写不敏感为真）；OptionalText 区分「缺键/JSON null」与「真实空串」。
- VariablesParser.cs：VariablesViewParser（Manifest/Listing/Usage/Audit/Receipt）；result 非对象或不可解析返回 null，由页面沿用旧 Err；对象数组只取对象条目。
- VariablesText.cs（类名 VariablesPageText，避开页面同名控件/其它变量）：旧展示与状态文案逐字搬运（Manifest/Digest/ResolveStatus/ShowStatus/Listing/ListStatus/Usage/UsageStatus/Audit/AuditStatus/Receipt/UsedByText）。VariableManifestDisplay 同时给 ManifestText 全文与 VariablesList 行（不含头部与空 used_by 提示行，与旧 ShowManifest 一致）。
- VariablesPageViewModel.cs：typed 状态 Current；ClearCurrent 对应旧 ClearDisplay 置空 _current；AcceptManifest 对应旧 ShowManifest 赋值。VM 不发服务调用、不依赖 UI、不保留 JSON 节点。

修改：

- VariablesPage.xaml.cs：移除 using System.Text.Json.Nodes、_current、UsedByText 与全部节点读取/拼接；_vm 取代字段；ShowManifest 参数改为 VariableManifestView；ShowReceipt 参数改为 VariableReceiptView；OnResolve/OnShow/OnList/OnUsage/OnAudit/OnFreeze/OnRefresh 全部经 VariablesViewParser 解析 + VariablesPageText 文案 + _vm 状态；服务调用仍为 `_svc.Variables.Resolve/Show/List/Usage/Audit/Freeze/Refresh`（保留 v6_44 静态锚点，经 conftest 兼容替换为 AppServices.Variables.*）。保留全部 XAML 控件名/事件/旧文案/错误码/确认闸/关键路径，OnNavigatedTo、OnPageKeyDown、OnAtKeyDown、OnReasonKeyDown、ClearDisplay、ShowManifest、CheckWriteGate、ShowReceipt 等旧方法名保留。
- app/windows/tests/NFStudio.App.Core.Tests/VariablesViewTests.cs（新增）：typed view/parser/文案/ViewModel 单测（S/Truth 语义、seed/draw 存在性、used_by 非对象与空数组语义、清单头部原始数组计数、usage 三种状态、audit 汇总/匹配/issue/not_checked、回执嵌套 manifest 与 changed=false 后缀、VM 状态切换、非对象响应→null）。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅追加 `VariablesViewTests.Run(Check);` 接线（同文件其它 agent 的追加未触碰）。
- app/tests/test_windows_variables_typed_view.py（新增 7 个静态测试）：页面无 JSON 类型/解析边；所有路径走 typed parser/文案/VM 且七个服务调用仍在页面；Domain 无 UI 依赖、全部只用 JsonElement 不用旧节点；旧文案/旧方法/XAML 控件/事件/v6_44 静态锚点仍在；core 测试已接线。

### 关键语义保持

- 清单头部「变量 N 个」用 variables 原始数组长度（含非对象条目）；Variables 列表只收对象条目。
- used_by 只有是数组才逐条展示；空数组只给文本提示行（不进 VariablesList），非对象条目保留为空串 `    ↳ 用于 `，全空对象给「（无定位符）」。
- seed/draw 用 `string?` 区分缺键/JSON null（无 extra）与空串（输出 ` · seed=`）。
- usage 的 resolved 缺失或 JSON null → [UNVERIFIED] 未核验；JSON true 或字符串 true（大小写不敏感）→ [RESOLVED]；其余非空值 → [UNRESOLVED]。
- audit 的 summary 缺失/非对象按空字段展示（旧节点索引在非对象 summary 会抛，这里更容错）；verdict == "not_checked" 追加旧提示行。
- receipt.manifest 仅对象时解析并显示；status 后缀仅在 changed == "false" 时追加。
- OnList 仍只写 ManifestText（不清 Digest/列表），ClearDisplay 仍清 _current 与五个文本/列表，与旧流程一致。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，`PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 VariablesViewTests）。
- MSBuild Release x64（VS2022 Community MSBuild 17.14，`app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore`）→ exit 0；NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全部生成成功，`0 个警告 / 0 个错误`。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。当前快照：json_object 1211（baseline 1238，页面 19→0）、json_node 152（baseline 156）、get_value_generic 234（<=234）、max_member_block_lines 123、member_blocks_ge_60 15、member_blocks_ge_100 1、async_void 0、null_forgiving 0。
- `python -m pytest app/tests/test_windows_variables_typed_view.py -q` → 7 passed。
- `python -m pytest app/tests/test_v6_44_e2e.py -q` → 14 passed（含 Q13 studio static accessibility and wiring 锚点）。
- 相关门集合（新静态门 + v6_44 Q13 + test_windows_v6_page_behaviors + test_windows_v6_pages + test_windows_xaml_wellformed + test_windows_internal_quality_ratchet + test_windows_a05_cancellation + test_windows_ux_states + test_windows_ux_design_gates）→ 51 passed。
- `python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_gates_freshness.py app/tests/test_windows_ux_a11y.py -q` → 32 passed。
- 页面机检：`git show HEAD:.../VariablesPage.xaml.cs` 旧行 JsonObject 19 / JsonArray 8 / JsonNode 1 / System.Text.Json 1；新页面全部 0，无 GetValue<、Truth(、PageUi.S(、.ToJsonString(。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做编译 + 静态/单测验证；XAML 未改）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest/tests list；未 git reset。工作区中 GATES/SELF_AUDIT、MyActions、其它 SUBAGENT 文件改动不是本任务所做。
- A-02 其余页面不在本任务范围。
- 构建期间并发 agent 的 MyActions 新文件曾短暂编译失败；其修复后最终 `dotnet run` 与 MSBuild 均在完整工作区取证通过。

## 设计偏差

- 既有 VariablesService 的写/读调用不接收清单对象（只接收声明 JSON 文本与 id/at/reason），页面不需要把核心清单原样回传，所以 Domain/Variables 完全不使用 JsonObject/JsonNode（比 «只在 VM 薄边界保留» 更紧），VM 也无 RawJson 边界。
- 旧 `a["summary"]?["artifacts"]` 在 summary 为非对象非 null 时会抛 InvalidOperationException；新 parser 将非对象 summary 视作缺失（空字段），这是唯一有意放宽的形状容错，核心正常返回 summary 对象时输出逐字一致。
- 未把旧 `_current` 的「仅赋值不读取」保留为可变字段，改为 VM.Current 只读属性（语义仍由 ClearCurrent/AcceptManifest 维护）；页面没有读取点，行为不变。
