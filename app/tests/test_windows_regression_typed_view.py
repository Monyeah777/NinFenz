"""A-02：RegressionPage 接入 typed RegressionPageViewModel / RegressionViewParser 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. RegressionPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. run/list suites/deliverable/show-suite/save-suite/report save/show/verify/list 全部经 Domain/Regression 的 typed view + parser，页面保留全部 RegressionService 调用。
3. Domain/Regression 无 UI 依赖；文本助手只读 JsonElement；边界解析只在 App.Core 内做；报告/套件保存原样回传原始文档。
4. XAML 控件名、事件处理器、旧文案、确认闸、键盘/读屏锚点保留。
5. parser 保留旧页对顶层非 object 的回退与 suite 文件读/解析错误 Message 回传。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Regression"
PAGE = SRC / "NFStudio.App" / "Pages" / "RegressionPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "RegressionPage.xaml"
STATES = SRC / "NFStudio.App" / "Pages" / "RegressionPage.States.cs"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*texts: str) -> str:
    """P1-4：经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys: list[str] = []
    for text in texts:
        keys += UX_REF.findall(text)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 Regression 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_regression_domain_files_exist() -> None:
    for name in (
        "RegressionViews.cs",
        "RegressionText.cs",
        "RegressionViewParser.cs",
        "RegressionJson.cs",
        "RegressionPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Domain/Regression typed 领域文件 {name}"
    assert (TESTS / "RegressionViewTests.cs").is_file(), "缺少 RegressionViewTests"


def test_regression_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<", "GetValue(",
    ):
        assert forbidden not in page, f"RegressionPage.xaml.cs 仍含 {forbidden}"
    for old_edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray", "File.ReadAllText("):
        assert old_edge not in page, f"RegressionPage.xaml.cs 仍含旧本地解析边 {old_edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "RegressionPage.xaml.cs 仍出现 JSON 类型名"


def test_regression_page_uses_typed_parser_and_keeps_service_calls() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Regression;",
        "RegressionPageViewModel",
        "RegressionViewParser.Report(res)",
        "RegressionViewParser.SuiteList(res)",
        "RegressionViewParser.Deliverable(res)",
        "RegressionViewParser.Suite(shown)",
        "RegressionViewParser.SuiteFile(target, out var fileError)",
        "RegressionViewParser.SuiteSave(res)",
        "RegressionViewParser.ReportSave(res)",
        "RegressionViewParser.ReportVerify(res)",
        "RegressionViewParser.ReportList(res)",
        "RegressionJson.SuiteObject(suite)",
        "RegressionJson.ReportObject(_vm.CurrentReport)",
        "_vm.CurrentReport",
        "_vm.ApplyReport(snapshot)",
        "_vm.Reset()",
        "RegressionReportSnapshot",
        "RegressionReportView",
        "RegressionReportVerifyView",
        "RegressionDeliverableView",
        "RegressionReportSaveView",
        "RegressionSuiteListView",
        "RegressionSuiteSnapshot",
        "RegressionSuiteSaveView",
        "RegressionReportListView",
        "RegressionText.NodeText(",
        "RegressionText.Long(",
        "RegressionText.Truth(",
        "RegressionText.Present(",
        "Err(res)",
        "Err(shown)",
        "_svc.Regression.Run(null, null, target, (ChangedBox.Text ?? \"\").Trim(), false, false, \"\")",
        "_svc.Regression.Run(target, null, null, (ChangedBox.Text ?? \"\").Trim(), false, false, \"\")",
        "_svc.Regression.ListSuites()",
        "_svc.Regression.Deliverable((PackIdBox.Text ?? \"\").Trim(), (PackVersionBox.Text ?? \"\").Trim(),",
        "_svc.Regression.ShowSuite(target)",
        "_svc.Regression.SaveSuite(RegressionJson.SuiteObject(suite), true, (SaveReasonBox.Text ?? \"\").Trim())",
        "_svc.Regression.SaveReport(RegressionJson.ReportObject(_vm.CurrentReport), true, (SaveReasonBox.Text ?? \"\").Trim())",
        "_svc.Regression.ShowReport(id)",
        "_svc.Regression.VerifyReport(id)",
        "_svc.Regression.ListReports()",
    ):
        assert needle in page, f"RegressionPage 未接 typed parser 或丢了服务调用：{needle}"
    for gate in ("NF-REG-005", "NF-REG-006", "NF-REG-008", "NF-REG-009"):
        assert gate in page, f"RegressionPage 确认闸错误码缺失 {gate}"
    assert "SaveConfirmCheck.IsChecked != true" in page, "RegressionPage 写确认闸被回退（未勾选零写入）"
    assert "CheckSaveGate(\"NF-REG-005\", \"NF-REG-006\")" in page and "CheckSaveGate(\"NF-REG-008\", \"NF-REG-009\")" in page, "RegressionPage 两类保存确认闸被改"
    assert "private ServiceGraph _svc = ServiceGraph.Current;" in page and "_svc.Regression is null" in page, "RegressionPage 服务未就绪判断被回退"


def test_regression_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Regression 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
    text_helper = texts["RegressionText.cs"]
    assert "JsonObject" not in text_helper and "JsonNode" not in text_helper, "RegressionText 应只读 JsonElement"
    for needle in (
        "RegressionText", "NodeText(JsonElement? element)", "Truth(JsonElement? element)",
        "JsonSerializer.Serialize(value)", "value.ValueKind",
        "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)",
        "Long(long? value)", "Present(JsonElement? element)", "CultureInfo.InvariantCulture",
    ):
        assert needle in text_helper, f"RegressionText 缺 {needle}"

    views = texts["RegressionViews.cs"]
    for name in (
        "RegressionAssertionView", "RegressionDiffView", "RegressionFirstDiffView", "RegressionIssueView",
        "RegressionWarningView", "RegressionActualView", "RegressionCaseView", "RegressionSummaryView",
        "RegressionSelectionView", "RegressionReportView", "RegressionReportSnapshot",
        "RegressionInvalidFileView", "RegressionSuiteItemView", "RegressionSuiteListView", "RegressionSuiteSnapshot",
        "RegressionSuiteSaveView", "RegressionReportSaveView", "RegressionReportVerifyView",
        "RegressionDeliverableView", "RegressionReportItemView", "RegressionReportListView",
    ):
        assert name in views, f"RegressionViews 缺 typed view {name}"
    for needle in (
        "internal RegressionReportSnapshot(RegressionReportView view, JsonObject document)",
        "internal JsonObject Document { get; }",
        "public RegressionReportView View { get; }",
        "internal RegressionSuiteSnapshot(JsonObject document)",
        "return snapshot.Document;",
    ):
        assert needle in views or needle in texts["RegressionJson.cs"], f"RegressionViews/Json 缺 {needle}"

    parser = texts["RegressionViewParser.cs"]
    for needle in (
        "RegressionViewParser",
        "RegressionReportSnapshot? Report(CoreResponse response)",
        "RegressionSuiteListView? SuiteList(CoreResponse response)",
        "RegressionDeliverableView? Deliverable(CoreResponse response)",
        "RegressionSuiteSnapshot? Suite(CoreResponse response)",
        "RegressionSuiteSaveView? SuiteSave(CoreResponse response)",
        "RegressionReportSaveView? ReportSave(CoreResponse response)",
        "RegressionReportVerifyView? ReportVerify(CoreResponse response)",
        "RegressionReportListView? ReportList(CoreResponse response)",
        "SuiteFile(string path, out string? error)",
        "if (response.Result is not JsonObject root) return null;",
        "response.Result is JsonObject root ? new RegressionSuiteSnapshot(root) : null",
        "JsonNode.Parse(File.ReadAllText(path)) is JsonObject root",
        "catch (Exception ex)",
        "JsonSerializer.Deserialize<T>(node.ToJsonString(), Options)",
        "PropertyNameCaseInsensitive = false",
        "NumberHandling = JsonNumberHandling.AllowReadingFromString",
        "catch (JsonException)",
        "catch (NotSupportedException)",
    ):
        assert needle in parser, f"RegressionViewParser 缺 {needle}"
    assert "Microsoft.UI.Xaml" not in parser

    json = texts["RegressionJson.cs"]
    for needle in (
        "public static JsonObject SuiteObject(RegressionSuiteSnapshot snapshot)",
        "public static JsonObject ReportObject(RegressionReportSnapshot snapshot)",
        "return snapshot.Document;",
    ):
        assert needle in json, f"RegressionJson 缺 {needle}"
    vm = texts["RegressionPageViewModel.cs"]
    for needle in ("RegressionPageViewModel", "CurrentReport", "ApplyReport(RegressionReportSnapshot report)", "Reset()"):
        assert needle in vm, f"RegressionPageViewModel 缺 {needle}"
    assert "System.Text.Json" not in vm and "Microsoft.UI.Xaml" not in vm, "RegressionPageViewModel 不应接触 JSON 或 XAML"


def test_regression_page_keeps_handlers_xaml_controls_old_copy_and_confirm_gate() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    states = _read(STATES)
    back = _read(PAGE_BACK)
    copy = _zh_copy(page, states)
    for handler in (
        "OnPageKeyDown", "OnSuiteKeyDown", "OnRun", "OnListSuites", "OnDeliverable", "OnSaveSuite",
        "OnSaveReport", "OnShowReport", "OnVerifyReport", "OnListReports",
    ):
        assert handler in xaml, f"RegressionPage.xaml 缺事件接线 {handler}"
        assert handler in page, f"RegressionPage 缺处理器 {handler}"
    for handler in ("OnBack", "OnCasesEmptyAction", "OnErrorAction"):
        assert handler in xaml, f"RegressionPage.xaml 缺事件接线 {handler}"
        assert handler in page or handler in states or handler in back, f"RegressionPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "SuiteBox", "ChangedBox", "RunButton", "ListSuitesButton", "SummaryText",
        "SelectionText", "CasesList", "CasesEmptyState", "FailureText", "DigestText", "PackIdBox",
        "PackVersionBox", "RecipeIdBox", "DeliverableButton", "DeliverableText", "SaveConfirmCheck",
        "SaveReasonBox", "SaveSuiteButton", "SaveReportButton", "ReportIdBox", "ShowReportButton",
        "VerifyReportButton", "ListReportsButton", "StatusText", "ErrorText", "ErrorState",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"RegressionPage.xaml 缺控件 {control}"
    for anchor in (
        "数据根：", "regression run 只读不写数据根（输入文件须在 base_dir 内；临时导出在系统临时目录并清理）；只有保存 suite/报告才写 regression-suites/ 与 regression-reports/",
        "[NF-REG-001] 需要 suite_id（rs_...）或 suite.json 路径；先 nf regression suite list 查看",
        "运行失败（见错误码与修复）", "已运行：verdict=", "未运行：缺 suite",
        "（失败时看 [FAIL] 行与「失败定位」的 path/expected/actual/first_diff；未选样例显式 skipped）",
        "suite 清单：共 ", " 个 · invalid ", "已列出样例回归 suite",
        "交付门检查失败（见错误码与修复）", "已检查交付门：deliverable=", "（version_source=",
        "保存被拒绝：缺少显式确认（勾选确认框）；修复：先看结果，再勾选确认并填非空原因", "未保存：缺确认",
        "保存被拒绝：原因不能为空；修复：填写非空保存原因", "未保存：空原因",
        "[NF-REG-001] 需要 suite_id 或 suite.json 路径才能保存 suite",
        "[NF-REG-002] 读不到/解析不了 suite 文件：", "保存 suite 失败：先显示/校验 suite",
        "[NF-REG-002] 没有可保存的 suite 对象",
        "保存回归套件失败：校验未通过、同编号内容不同或保存失败", "已保存 suite：",
        "[NF-REG-001] 没有可保存的回归报告：先运行一次", "保存报告失败：报告被改动或自检不一致，未写入，旧报告保持不变",
        "已保存报告：", "[NF-REG-001] 需要报告 id（rr_...）；先运行并保存或 nf regression report list",
        "显示报告失败：不存在/被改/不自洽", "已显示回归报告：报告自检通过",
        "[NF-REG-001] 需要报告 id（rr_...）才能复核", "复核失败：报告不存在/坏 JSON",
        "报告完整性通过但 suite 已变更/缺失 → stale=true：旧报告是当时证据，不得冒充当前 suite 结果",
        "已复核回归报告：valid=", "报告清单：共 ", " 份 · invalid ", "已列出回归报告",
        "（无失败：没有 [FAIL] 的样例）", "[FAIL] case=", "[FAIL-CHECK] kind=", "[ISSUE] path=", "[WARN] ",
        "[REASON] ", "[INVALID] ", "[SUITE] ", "[REPORT] ",
    ):
        assert anchor in page or anchor in copy, f"RegressionPage 缺旧文案锚点 {anchor}"
    for needle in (
        "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties.LiveSetting",
        "KeyDown=", "AccessKey=", "不只颜色", "未跑", "屏幕阅读器", "受影响", "不静默跳过",
    ):
        assert needle in xaml or needle in page, f"RegressionPage 缺键盘/读屏/旧说明锚点 {needle}"
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex=", "Foreground"):
        assert needle in xaml, f"RegressionPage.xaml 缺读屏锚点 {needle}"

    # 确认闸：未勾选/空原因在调用写 op 之前返回（旧页顺序）。
    assert page.index("SaveConfirmCheck.IsChecked != true") < page.index("_svc.Regression.SaveSuite(")
    assert page.index("SaveConfirmCheck.IsChecked != true") < page.index("_svc.Regression.SaveReport(")
    assert page.index("_vm.CurrentReport is null") < page.index("_svc.Regression.SaveReport(")
    assert "ShowRegressionFailure" in page or "ShowRegressionFailure" in states
    assert "ShowRegressionServiceUnavailable" in states and "ShowCasesEmpty" in states and "HideCasesEmpty" in states


def test_regression_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "RegressionViewTests.Run(Check)" in program, "Program.cs 未接 RegressionViewTests"
    tests = _read(TESTS / "RegressionViewTests.cs")
    for needle in (
        "RegressionViewTests",
        "RegressionText.NodeText", "RegressionText.Truth", "RegressionText.Long", "RegressionText.Present",
        "RegressionViewParser.Report", "RegressionViewParser.SuiteList", "RegressionViewParser.Deliverable",
        "RegressionViewParser.Suite(", "RegressionViewParser.SuiteFile", "RegressionViewParser.SuiteSave",
        "RegressionViewParser.ReportSave", "RegressionViewParser.ReportVerify", "RegressionViewParser.ReportList",
        "RegressionJson.ReportObject", "RegressionJson.SuiteObject",
        "regression text string raw", "regression text object compact json",
        "regression truth string case-insensitive", "regression long missing empty",
        "regression present missing/json null false", "regression report parsed",
        "regression report summary counts", "regression report selection changed array text",
        "regression case fail actual exit/digest", "regression assertion expected/actual text",
        "regression first_diff char_offset", "regression first_diff actual_context null omitted",
        "regression warning without case_id tolerates missing",
        "regression report snapshot keeps raw report document", "regression report list item valid false text",
        "regression suite list item valid/issues/cases text",
        "regression suite snapshot keeps raw suite document",
        "regression suite file bad json returns exception message", "regression suite file missing returns exception message",
        "regression deliverable false text/truth", "regression verify issues",
        "regression verify truth accepts string booleans", "regression suite save already false text",
        "regression report save receipt fields", "regression report non-object null: ",
        "regression report malformed nested case returns null", "regression vm reset clears report",
    ):
        assert needle in tests, f"RegressionViewTests 未覆盖 {needle}"


def test_regression_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    states = _read(STATES)
    keys = set(UX_REF.findall(page + "\n" + states))
    assert len(keys) >= 37, f"RegressionPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Regression 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Regression 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Regression_RootTextFormat"' in page
    assert 'UxText.Format("UxCode_Regression_SuiteFileUnreadableFormat"' in page
    assert 'UxText.Get("UxCode_Regression_ReportStaleWarning")' in page
    assert 'UxText.Format("UxCode_Regression_ServiceNotReadyFormat"' in states
    assert "数据根：" not in page and "已列出回归报告" not in page
    assert "样例回归服务未就绪" not in states

