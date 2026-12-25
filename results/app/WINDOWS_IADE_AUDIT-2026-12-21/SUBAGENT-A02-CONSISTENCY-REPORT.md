# A-02 ConsistencyPage typed view 收尾验证报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 ConsistencyPage.xaml.cs + Domain/Consistency（前序 a02-consistency 已留下）+ 补 ConsistencyViewTests.cs + Program.cs 追加接线 + 新静态门 test_windows_consistency_typed_view.py + 本报告；不 commit/reset。
- 结论：前序留下的 Domain/Consistency 四文件与 ConsistencyPage typed 化可编译、可测；页面 JSON 类型全部为 0（旧页 JsonObject 33→0、JsonArray 26→0、System.Text.Json 1→0）。本次未改动页面/领域实现（仅验证），新增 133 条 check 的单测与 6 条静态门，全部相关验证通过。

## 做了什么

新增/修改：

- app/windows/tests/NFStudio.App.Core.Tests/ConsistencyViewTests.cs（新增，约 380 行，133 条 check）：
  - 文本语义：NodeText（string/number/bool/null/object/array/空串）、Truth（bool 与大小写不敏感字符串 true；number/null/object 为 false）、Short(16)/Short12(12) 截断、Long、StateTag（consistent/mismatch/missing/unknown 与未知回退）、PayloadAnswer（answer 的 string/number/bool/null/object/array、缺 key、非 object payload）。
  - policy 解析：PolicyList（count/policies、valid 真/字符串 false、缺省/null policies 保持 null）、PolicyShow（source_graph、artifacts 紧凑 JSON、units forms 紧凑 JSON、可选 match/normalize 缺省、missing/null policy 按旧页容忍为空、issues 字段）。
  - report-list：行字段、summary 全计数、passed=false、null summary/reports。
  - consistency-check：完整 report JSON 的 root/source_graph/inputs/units/observations/mismatches/repair/repairs/issues/warnings/summary；observation 的 null found/digest/reason、unknown expected null、空 observations；并验证 snapshot 保留原始 report 文档（含 schema/id/report_digest）供 report-save 原样回传。
  - report-show：valid/current/stale、空/非空 stale_reasons、内嵌 report typed 解析；验证 snapshot 的原始文档是 report 节点而非外层 envelope（不含 report/stale_reasons 键）；report 缺失/null/非 object 返回 null。
  - report-verify / report-save / repair-operation：valid/current/stale truth（含字符串）、digest null 与 Short 截断、issues、already 真/false/字符串、空对象 {} 视为对象、非 object 返回 null。
  - 回退：所有 parser 在 failed envelope（Result=null）或顶层 []/null/string/number/bool 时返回 null；{} 解析为字段缺省视图（与旧页 Result is JsonObject 一致）。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅追加 3 行（注释 + `ConsistencyViewTests.Run(Check)`），保留前序 DomainPackWizardViewTests 接线。
- app/tests/test_windows_consistency_typed_view.py（新增静态门，6 条）：Domain 四文件与测试文件存在；页面 JSON 类型/旧解析边 0（含 `\bJson[A-Z]` 正则与 GetValue）；全部路径经 typed VM/parser 且保留六条既有修复路径与确认闸；Domain 无 UI 依赖、Text 只读 JsonElement（注释外）、parser 顶层形状门与 snapshot 原始文档保留；XAML 控件/16 个事件（OnBack 在 PageBack.g.cs）/旧文案锚点/键盘读屏/六 action 保留；Core 测试接线。
- 未改：ConsistencyPage.xaml.cs、Domain/Consistency/*、ConsistencyPage.xaml、ConsistencyService.cs、baseline/threshold、GATES/SELF_AUDIT、conftest、tests list。未 commit/reset。

## 验证证据

- 页面 token 实测（git HEAD → 工作区，脚本逐字计数）：
  - JsonObject 33→0、JsonNode 0→0、JsonArray 26→0、JsonValue 0→0、GetValue< 0→0、GetValue( 0→0、System.Text.Json 1→0、JsonElement 0→0、JsonException 0→0、正则 \bJson[A-Z] 59→0。
  - 页面行数 399→481（前序 typed 化：EnsureVm/typed helpers 等；本次未再改）。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0；输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；无 FAIL（ConsistencyViewTests 已由 Program.cs 执行）。
- `& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary` → exit 0，0 个警告 / 0 个错误（5.80s）。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0；baseline/threshold 未改。
- `python -m pytest app/tests/test_windows_consistency_typed_view.py -q` → 6 passed。
- `python -m pytest app/tests/test_v6_33_e2e.py -q` → 9 passed in 14.35s（V6-33 真实 core E2E + Studio 静态面）。
- 相关 Windows 静态/V6 门扩展：新门 + test_windows_domainpack_wizard_typed_view + test_v6_17_contract + test_windows_a05_cancellation + test_windows_ux_states + test_windows_v6_page_behaviors + test_windows_v6_pages + test_windows_internal_quality_ratchet + test_windows_xaml_wellformed + test_windows_csharp_coverage + test_windows_i18n_lint + test_windows_i18n_resources + test_windows_ux_terms + test_windows_ux_design_gates + test_windows_q0_encoding → 86 passed in 182.45s，exit 0。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 读屏实跑（本环境仅编译 + 单测 + 静态门；XAML 未改，WinUI Release x64 构建 0 warning/0 error）。
- 工作区其它并发会话改动（GATES.json、SELF_AUDIT.json、DomainPackWizard 等）未触碰。
- 本任务范围内无剩余阻塞项。

## 设计偏差 / 已知差异

- 前序实现选择 `JsonSerializer.Deserialize<T>` 做 typed 边界：对 schema 合规的 core 输出与旧页一致；但若响应内层字段类型损坏（例如 units 数组里混入非 object、数值字段为字符串以外的错型），反序列化会抛 JsonException → 整个视图 null → 页面走通用 Err；旧页对数组内非 object 元素是跳过。该差异仅影响畸形响应，不影响 core 实际输出；本次未重写已验证的 parser，仅如实登记。
- Domain 允许保留 JsonObject：ConsistencyReportSnapshot 持有原始 report 文档（保存时原样交回 ConsistencyService.ReportSave，保 report_digest），这是设计需要；页面层 0 JSON 类型。
- 单测通过反射读取 internal 的 `ConsistencyReportSnapshot.Document` 验证原始文档保留，未为了测试扩大公共 API。
- 旧页 report-show 要求 envelope.report 为 object，缺失时整页报错；新 parser 保持该形状门，policy-show 的 policy 缺失仍按旧页容忍为空。
