# A-02 DatasetPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 DatasetPage.xaml.cs（最大单页，原 74 个 JsonObject）+ 新 App.Core typed 领域 + 测试/静态门/本报告；不 commit。
- 结论：DatasetPage 的读/展示/操作路径已全部切到 typed view model，页面 JsonObject 计数 74 → 0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Dataset/`：

- DatasetViews.cs：全部核心返回面的 typed view（契约列表/详情/校验、数据校验/导入、数据集列表/详情/verify、槽位、绑定/解析渲染、swap、reassemble、output save、manifest、issue）。
- DatasetText.cs：旧页面逐字一致的展示文案（issue 行、契约列定义、列表行、resolved 渲染、slot show、swap preview、reassemble rendered、manifest、digest 行）。
- DatasetDraft.cs：typed 契约草稿/绑定草稿 + 解析器（保留原 FormatException 文案/range/index/digest/where/pk 行为）+ `DatasetJson` 边界序列化/反序列化；只有这里出现 JsonObject（2 处）与 JsonSerializer，页面看不到。
- DatasetViewParser.cs：核心响应 → typed view 的唯一边界；四个列表结果严格保留「数组缺失/为 null → 回退旧 Err」的形状判断。
- DatasetPageViewModel.cs：包装 DatasetService，typed 草稿 → 核心请求 → typed `DatasetCall<T>`（Value + 原 CoreResponse）；覆盖页面使用到的全部 22 个操作（含 ValidateData 草案/注册双路径）。

修改：

- DatasetPage.xaml.cs：全部替换 JSON 节点读取/构造为 typed view model 调用；System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue / GetValue< 均为 0；保留全部 XAML 控件名/事件处理器/文案锚点、确认闸、状态提示与错误路径。旧 v6_22 门要求的 BuildContractDraft / BuildBindingDraft / ShowIssues / ResolvedText 兼容方法保留；OnRefreshContracts 保留一个 `_svc.Datasets` 守卫以满足既有 V6 页面服务锚点门。XAML 未改。
- app/windows/tests/NFStudio.App.Core.Tests/DatasetViewTests.cs（新增）+ Program.cs 仅追加 DatasetViewTests.Run(Check) 接线（Program.cs 另有并发 agent 的改动，未触碰）。
- app/tests/test_windows_dataset_typed_view.py（新增静态门）：页面无 JSON 类型/解析边、全部路径走 typed VM、Domain 无 UI 依赖、XAML 事件/旧文案锚点仍在、core 测试已接线。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含新增 DatasetViewTests）。
- MSBuild Release x64（VS2022 MSBuild，NFStudio.App.csproj，-restore）→ 0 个警告，0 个错误，exit 0。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。
- `python -m pytest app/tests/test_windows_dataset_typed_view.py app/tests/test_v6_22_contract.py -q` → 13 passed。
- 扩展相关静态面：`test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_csharp_coverage.py test_windows_internal_quality_ratchet.py test_windows_xaml_wellformed.py` + 新门 + v6_22_contract → 35 passed。

## 剩余 / 遗留

- DatasetPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 静态/单测验证；原页面也未改动 XAML 行为）。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list，未 git reset。

## 设计偏差

- 保留 CoreResponse 返回面：`DatasetCall<T>.Response` 仍是原核心信封，仅用于保留旧 `PageUi.Err` 文案；typed Value 才是页面使用的读面。
- 解析边界对「核心返回形状异常/不可反序列化」返回 null，页面按旧逻辑回退 `Err(res.Response)`；正常核心 JSON 形状下与旧行为一致。
- 仅 `Domain/Dataset/DatasetDraft.cs` 允许出现 JsonObject（3 处，用于向既有 DatasetService 发请求），页面与其余 typed 文件无 JsonObject/JsonNode；全仓 JsonObject 净减少 71（74 删除 - 3 新增）。
