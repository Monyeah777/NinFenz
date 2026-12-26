"""A-02：ConsistencyPage 接入 typed ConsistencyPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. ConsistencyPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. 策略列表/看策略/报告列表/check/报告 show/verify/save/既有修复 op 全部经 Domain/Consistency 的 typed view model 与 parser。
3. Domain/Consistency 无 UI 依赖，边界解析只在 App.Core 内做；页面保留 XAML 控件名/事件/旧文案/确认闸/既有修复六条路径。
4. 旧的 [CONSISTENT]/[MISMATCH]/[MISSING]/[UNKNOWN] 文字标签、requires_confirm 文案、键盘/读屏锚点保留。
5. parser 保留旧页对顶层非 object 的回退，以及 report-show 需内嵌 report 为 object 的形状门。
6. core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Consistency"
PAGE = SRC / "NFStudio.App" / "Pages" / "ConsistencyPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ConsistencyPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(page: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = UX_REF.findall(page)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 ConsistencyPage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_consistency_domain_files_exist() -> None:
    for name in (
        "ConsistencyViews.cs",
        "ConsistencyText.cs",
        "ConsistencyViewParser.cs",
        "ConsistencyPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Domain/Consistency typed 领域文件 {name}"
    assert (TESTS / "ConsistencyViewTests.cs").is_file(), "缺少 ConsistencyViewTests"


def test_consistency_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<", "GetValue(",
    ):
        assert forbidden not in page, f"ConsistencyPage.xaml.cs 仍含 {forbidden}"
    for old_edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray"):
        assert old_edge not in page, f"ConsistencyPage.xaml.cs 仍含旧本地解析边 {old_edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "ConsistencyPage.xaml.cs 仍出现 JSON 类型名"


def test_consistency_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    copy = _zh_copy(page)
    for needle in (
        "using NFStudio.App.Core.Domain.Consistency;",
        "ConsistencyPageViewModel",
        "new ConsistencyPageViewModel(_svc.Consistency)",
        "_vm = null;",
        "vm.PolicyList()",
        "vm.PolicyShow(id)",
        "vm.ReportList()",
        "vm.Check(id, DeckIdBox.Text, QaSetIdBox.Text)",
        "vm.ReportShow(id)",
        "vm.ReportVerify(id)",
        "vm.ReportSave(_lastReport, true)",
        "ConsistencyViewParser.Operation(res)",
        "ConsistencyPolicyListView",
        "ConsistencyPolicyShowView",
        "ConsistencyReportListView",
        "ConsistencyReportSnapshot",
        "ConsistencyReportVerifyView",
        "ConsistencyReportSaveView",
        "ConsistencyRepairOperationView",
        "ConsistencyReportUnitView",
        "ConsistencyMismatchView",
        "call.Response",
        "Err(call.Response)",
        "Err(res)",
        "ConsistencyText.NodeText(",
        "ConsistencyText.Truth(",
        "ConsistencyText.Short(",
        "ConsistencyText.Short12(",
        "ConsistencyText.Long(",
        "ConsistencyText.StateTag(",
        "ConsistencyText.PayloadAnswer(",
    ):
        assert needle in page, f"ConsistencyPage 未接 typed view model：{needle}"
    assert "Err(" in page and "PageUi" not in page, "ConsistencyPage 旧 Err 文案锚点缺失"
    assert "EnsureVm()" in page and "EnsureWritable()" in page, "ConsistencyPage 缺服务/确认闸判空入口"
    assert "ConfirmBox.IsChecked != true" in page, "ConsistencyPage 写确认闸被回退（未勾选零写入）"
    for call in (
        "_svc.Cards.Require().Reset(artifact, occ, true)",
        "_svc.Cards.Require().Reproject(artifact, true)",
        "_svc.Projections.Require().Reset(artifact, occ, true)",
        "_svc.Projections.Require().Reproject(artifact, true)",
        "_svc.Qa.Require().Edit(artifact, occ, null, answer.Length > 0 ? answer : null, true)",
        "_svc.Qa.Require().Reproject(artifact, true)",
    ):
        assert call in page, f"ConsistencyPage 既有修复路径被改：{call}"
    assert "OnRun(sender, e);" in page and ("自动重跑只读 check 复核" in page or "自动重跑只读 check 复核" in copy), \
        "修复后自动重跑只读 check 被回退"
    assert "_lastReport = snapshot;" in page, "ConsistencyPage 未保留 snapshot 供 report-save"

    vm = _read(DOMAIN / "ConsistencyPageViewModel.cs")
    for needle in (
        "ConsistencyCall<T>", "ConsistencyPageViewModel", "ConsistencyService", "CoreResponse",
        "ConsistencyCall<ConsistencyPolicyListView> PolicyList()",
        "ConsistencyCall<ConsistencyPolicyShowView> PolicyShow(string id)",
        "ConsistencyCall<ConsistencyReportListView> ReportList()",
        "ConsistencyCall<ConsistencyReportSnapshot> Check(string policyId, string? deckId = null, string? qaSetId = null)",
        "ConsistencyCall<ConsistencyReportShowView> ReportShow(string id)",
        "ConsistencyCall<ConsistencyReportVerifyView> ReportVerify(string id)",
        "ConsistencyCall<ConsistencyReportSaveView> ReportSave(ConsistencyReportSnapshot report, bool confirm)",
    ):
        assert needle in vm, f"ConsistencyPageViewModel 缺 {needle}"
    for call in (
        "_service.PolicyList()", "_service.PolicyShow(id)", "_service.ReportList()",
        "_service.Check(policyId, deckId, qaSetId)", "_service.ReportShow(id)",
        "_service.ReportVerify(id)", "_service.ReportSave(report.Document, confirm)",
    ):
        assert call in vm, f"ConsistencyPageViewModel 未保留服务调用 {call}"
    for parser_call in (
        "ConsistencyViewParser.PolicyList(response)", "ConsistencyViewParser.PolicyShow(response)",
        "ConsistencyViewParser.ReportList(response)", "ConsistencyViewParser.Check(response)",
        "ConsistencyViewParser.ReportShow(response)", "ConsistencyViewParser.ReportVerify(response)",
        "ConsistencyViewParser.ReportSave(response)",
    ):
        assert parser_call in vm, f"ConsistencyPageViewModel 未走 parser：{parser_call}"
    assert "Microsoft.UI.Xaml" not in vm, "ConsistencyPageViewModel 不应依赖 XAML"


def test_consistency_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Consistency 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
    # 文本助手只读 JsonElement；JsonObject/JsonNode 仅允许出现在边界 parser/snapshot 原始文档保留处。
    text_helper = texts["ConsistencyText.cs"]
    text_helper_code = "\n".join(ln for ln in text_helper.splitlines() if not ln.strip().startswith("//"))
    assert "JsonObject" not in text_helper_code and "JsonNode" not in text_helper_code, "ConsistencyText 应只读 JsonElement"
    for needle in (
        "ConsistencyText", "NodeText(JsonElement? element)", "Truth(JsonElement? element)",
        "JsonSerializer.Serialize(value)", "value.ValueKind",
        "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)",
        "Short(string? value)", "Short12(string? value)", "Long(long? value)",
        "StateTag(string? state)", "PayloadAnswer(JsonElement? payload)",
        "value.TryGetProperty(\"answer\", out var answer)",
        "\"[CONSISTENT]\"", "\"[MISMATCH]\"", "\"[MISSING]\"", "\"[UNKNOWN]\"",
    ):
        assert needle in text_helper, f"ConsistencyText 缺 {needle}"

    views = texts["ConsistencyViews.cs"]
    for name in (
        "ConsistencyIssueView", "ConsistencySourceGraphView", "ConsistencyPolicyUnitView", "ConsistencyPolicyView",
        "ConsistencyPolicyShowView", "ConsistencyPolicyListItemView", "ConsistencyPolicyListView",
        "ConsistencySummaryView", "ConsistencyReportListItemView", "ConsistencyReportListView",
        "ConsistencyObservationView", "ConsistencyRepairView", "ConsistencyMismatchView", "ConsistencyReportUnitView",
        "ConsistencyReportInputView", "ConsistencyReportView", "ConsistencyReportSnapshot",
        "ConsistencyReportShowView", "ConsistencyReportVerifyView", "ConsistencyReportSaveView",
        "ConsistencyRepairOperationView",
    ):
        assert name in views, f"ConsistencyViews 缺 typed view {name}"
    for needle in (
        "internal ConsistencyReportSnapshot(ConsistencyReportView view, JsonObject document)",
        "internal JsonObject Document { get; }",
        "public ConsistencyReportView View { get; }",
        "[JsonIgnore] public ConsistencyReportSnapshot? Report { get; internal set; }",
    ):
        assert needle in views, f"ConsistencyViews 缺 {needle}"

    parser = texts["ConsistencyViewParser.cs"]
    for needle in (
        "ConsistencyViewParser",
        "ConsistencyPolicyListView? PolicyList(CoreResponse response)",
        "ConsistencyPolicyShowView? PolicyShow(CoreResponse response)",
        "ConsistencyReportListView? ReportList(CoreResponse response)",
        "ConsistencyReportSnapshot? Check(CoreResponse response)",
        "ConsistencyReportShowView? ReportShow(CoreResponse response)",
        "ConsistencyReportVerifyView? ReportVerify(CoreResponse response)",
        "ConsistencyReportSaveView? ReportSave(CoreResponse response)",
        "ConsistencyRepairOperationView? Operation(CoreResponse response)",
        "if (response.Result is not JsonObject root) return null;",
        "root[\"report\"] is not JsonObject reportNode",
        "new ConsistencyReportSnapshot(view, root)",
        "new ConsistencyReportSnapshot(report, reportNode)",
        "JsonSerializer.Deserialize<T>(response.Result.ToJsonString(), Options)",
        "PropertyNameCaseInsensitive = false",
        "NumberHandling = JsonNumberHandling.AllowReadingFromString",
        "catch (JsonException)",
    ):
        assert needle in parser, f"ConsistencyViewParser 缺 {needle}"
    assert "Microsoft.UI.Xaml" not in parser


def test_consistency_page_keeps_handlers_xaml_controls_old_copy_and_confirm_gate() -> None:
    page = _read(PAGE)
    copy = _zh_copy(page)
    xaml = _read(XAML)
    back = _read(PAGE_BACK)
    for handler in (
        "OnBack", "OnRefresh", "OnPolicyShow", "OnRun", "OnSave", "OnVerify", "OnRepair", "OnShowSaved",
        "OnPolicySelected", "OnPolicyKeyDown", "OnUnitSelected", "OnUnitKeyDown",
        "OnMismatchSelected", "OnMismatchKeyDown", "OnReportSelected", "OnReportKeyDown",
    ):
        assert handler in xaml or handler in back, f"ConsistencyPage XAML/分部事件接线缺失 {handler}"
        assert handler in page or handler in back, f"ConsistencyPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "PolicyIdBox", "DeckIdBox", "QaSetIdBox", "RefreshButton",
        "PolicyShowButton", "RunButton", "SaveButton", "VerifyButton", "PolicyList", "PolicyText",
        "SummaryText", "UnitList", "UnitDetailText", "MismatchList", "RepairDetailText", "RepairButton",
        "ShowSavedButton", "ConfirmBox", "ReportList", "StatusText", "ErrorText",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"ConsistencyPage.xaml 缺控件 {control}"
    for anchor in (
        "数据根：", "一致性策略数：", "读取一致性策略列表失败", "请选择或输入 policy id", "读取策略失败",
        "报告历史数：", "运行一致性检查失败（未改任何文件；按错误 path/fix 修正）", "check 完成（只读）",
        "一致性检查通过：所有声明单元三形态一致（passed=true）；仍不自动改任何内容",
        "一致性检查未通过：mismatch=",
        "条（全部 requires_confirm=true，走既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject）",
        "读取已保存报告失败", "复核报告失败", "报告复核：", "摘要与被改检测有效",
        "报告被改/不合法（旧报告仍可追但不可信）", "旧报告不冒充当前，请重跑 check 生成新报告",
        "写操作需先勾选「确认写入」（零副作用）", "请先运行只读 check 得到报告再保存",
        "保存报告失败（未写入；旧报告不变）", "报告已保存：", "already（幂等，未覆盖旧报告）", "saved",
        "请先在报告历史里选一份（或先保存报告）", "请先在报告历史里选一份（或看当前报告 id 后输入）",
        "请先在 mismatch 列表选一条（修复建议 requires_confirm=true）", "该条没有修复建议",
        "未知修复 action：", "应用修复失败（", "按核心错误零写入）；旧内容未变",
        "已按既有 op 应用修复 ", "--confirm 由勾选确认给出；", "already 幂等", "已写入",
        "）→ 自动重跑只读 check 复核",
    ):
        assert anchor in page or anchor in copy, f"ConsistencyPage 缺旧文案锚点 {anchor}"
    for anchor in (
        "ConsistencyText.StateTag(u.State)",
        "[MISMATCH] ", "requires_confirm=", "· FIX=",
        "_units.Add(u)", "_mismatches.Add(m)", "_lastReport = snapshot;",
        "InputId(_lastReport, \"longform\")", "InputId(_lastReport, \"cards\")", "InputId(_lastReport, \"qa\")",
        "ConsistencyText.Truth(sh.Stale)", "ConsistencyText.Truth(v.Valid)", "ConsistencyText.Truth(v.Stale)",
        "ConsistencyText.Truth(sm?.Passed)", "ConsistencyText.Truth(saved.Already)", "ConsistencyText.Truth(op.Already)",
    ):
        assert anchor in page, f"ConsistencyPage 缺行为锚点 {anchor}"
    # XAML 键盘/读屏锚点不因 typed 化回退（不只颜色、文字标签、AccessKey、LiveSetting）。
    for needle in (
        "AutomationProperties.Name", "AccessKey=\"", "AutomationProperties.LiveSetting",
        "SelectionChanged=\"", "KeyDown=\"", "不只颜色",
        "card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject",
        "requires_confirm=true",
    ):
        assert needle in xaml, f"ConsistencyPage.xaml 缺键盘/读屏锚点 {needle}"
    # 修复仅调既有 service：所有 action 分支都在；未知 action 拒绝。
    for action in ("card-reset", "card-reproject", "projection-reset", "projection-reproject", "qa-edit", "qa-reproject"):
        assert '"' + action + '"' in page, f"ConsistencyPage 缺修复 action 分支 {action}"
    assert "ConsistencyViewParser.Operation(res)" in page and "ConsistencyText.PayloadAnswer(payload)" in page
    # P1-4：旧中文文案迁到 zh-CN resw（经 UxText 读取），代码保留资源路由。
    assert 'UxText.Format("UxCode_Consistency_PolicyCountFormat"' in page
    assert 'UxText.Get("UxCode_Consistency_ConfirmWriteRequired")' in page
    assert 'UxText.Format("UxCode_Consistency_RepairAppliedFormat"' in page


def test_consistency_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ConsistencyViewTests.Run(Check)" in program, "Program.cs 未接 ConsistencyViewTests"
    tests = _read(TESTS / "ConsistencyViewTests.cs")
    for needle in (
        "ConsistencyViewTests",
        "ConsistencyText.NodeText", "ConsistencyText.Truth", "ConsistencyText.Short", "ConsistencyText.Short12",
        "ConsistencyText.Long", "ConsistencyText.StateTag", "ConsistencyText.PayloadAnswer",
        "ConsistencyViewParser.PolicyList", "ConsistencyViewParser.PolicyShow",
        "ConsistencyViewParser.ReportList", "ConsistencyViewParser.Check",
        "ConsistencyViewParser.ReportShow", "ConsistencyViewParser.ReportVerify",
        "ConsistencyViewParser.ReportSave", "ConsistencyViewParser.Operation",
        "consistency text string raw", "consistency truth string case-insensitive",
        "consistency state tag unknown fallback", "consistency payload answer string",
        "consistency policy list parsed count", "consistency policy show parsed",
        "consistency report list parsed count", "consistency check parsed",
        "consistency report show parsed", "consistency verify ok truth", "consistency save parsed already true",
        "consistency repair operation already true",
        "consistency check snapshot keeps raw report document for save",
        "consistency report show snapshot raw document is report node not envelope",
        "consistency check non-object null", "consistency report show non-object null",
    ):
        assert needle in tests, f"ConsistencyViewTests 未覆盖 {needle}"
