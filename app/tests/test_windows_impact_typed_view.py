"""A-02：ImpactPage 接入 typed ImpactPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. ImpactPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / ToJsonString / JsonElement）。
2. 读/展示/写入路径全部经 Domain/Impact 的 typed view model/parser/text。
3. Domain/Impact 不依赖 UI；唯一 JSON 节点持有/传递边界是 ImpactReportPayload.cs（既有
   ImpactService.Save/Apply 需要 JsonObject 报告参数），其余文件只用 JsonElement/JsonSerializer。
4. XAML 控件名/事件/旧文案锚点保持不变，V6-40 静态锚点仍在，core 测试接线存在。
5. 六个 ImpactService 调用仍由 VM 原样转发（Analyze/Show/Apply/Save/Verify/List）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Impact"
PAGE = SRC / "NFStudio.App" / "Pages" / "ImpactPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ImpactPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "ImpactService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

DOMAIN_FILES = (
    "ImpactViews.cs",
    "ImpactJson.cs",
    "ImpactParser.cs",
    "ImpactText.cs",
    "ImpactPageViewModel.cs",
    "ImpactReportPayload.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_impact_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Impact typed 领域文件 {name}"


def test_impact_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"ImpactPage.xaml.cs 仍含 {forbidden}"
    assert "JsonDocument" not in page and "JsonElement" not in page
    assert "Newtonsoft" not in page
    assert "Truth(" not in page
    assert "PageUi.S(" not in page and "PageUi.Truth(" not in page
    assert ".ToJsonString(" not in page
    assert ".Payload" not in page
    assert '["' not in page
    assert "using System.Text.Json" not in page


def test_impact_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Impact;",
        "ImpactPageViewModel", "ImpactReportDocument", "ImpactAffectedView", "ImpactText.",
        "_vm", "call.Value", "call.Response",
        "ImpactText.Summary(", "ImpactText.RebuildPlan(", "ImpactText.Warnings(",
        "ImpactText.AffectedListItem(", "ImpactText.Detail(", "ImpactText.SourceDetail(",
        "ImpactText.SourceStatus(", "ImpactText.ApplyResult(", "ImpactText.ApplyStatus(",
        "ImpactText.Verify(", "ImpactText.VerifyStatus(", "ImpactText.ReportList(",
        "ImpactText.ListStatus(", "ImpactText.SaveResult(", "ImpactText.SaveStatus(",
        "ImpactText.ShownStatus(", "ImpactText.PreviewStatus(", "ImpactText.NoAffected",
    ):
        assert needle in page, f"ImpactPage 未接 typed view model：{needle}"

    for call in (
        "_vm.Analyze(", "_vm.Show(", "_vm.Apply(_report, true, reason)",
        "_vm.Save(_report, true, reason)", "_vm.Verify(", "_vm.List()",
    ):
        assert call in page, f"ImpactPage 未走 typed view model 调用：{call}"

    vm = _read(DOMAIN / "ImpactPageViewModel.cs")
    assert "public ImpactCall<" in vm and "CoreResponse" in vm and "ImpactService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    assert "System.Text.Json" not in vm and "JsonObject" not in vm and "JsonArray" not in vm
    for method in ("Analyze(", "Show(", "Apply(", "Save(", "Verify(", "List("):
        assert "public ImpactCall<" in vm and method in vm, f"ImpactPageViewModel 缺方法 {method}"
    for service_call in (
        "_service.Analyze(kind, target, oldDigest, newDigest)",
        "_service.Show(reportId)",
        "_service.Apply(report.Payload.Value, confirm, reason)",
        "_service.Save(report.Payload.Value, confirm, reason)",
        "_service.Verify(reportId)",
        "_service.List()",
    ):
        assert service_call in vm, f"ImpactPageViewModel 未原样转发 ImpactService：{service_call}"
    for parser_call in (
        "ImpactParser.Document(response)", "ImpactParser.Apply(response)", "ImpactParser.Save(response)",
        "ImpactParser.Verify(response)", "ImpactParser.List(response)",
    ):
        assert parser_call in vm, f"ImpactPageViewModel 未经 parser：{parser_call}"
    assert "Root => _service.Root" in vm


def test_impact_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        if name == "ImpactReportPayload.cs":
            # 唯一写请求边界：ImpactService.Save/Apply 既有签名要求 JsonObject 报告参数，服务不在 A-02 可改面。
            assert "System.Text.Json.Nodes" in text, name
            assert "JsonObject" in text and "Capture(" in text and "ImpactReportDocument" in text, name
            assert "JsonArray" not in text and "JsonNode" not in text and "JsonValue" not in text, name
            assert "new JsonObject" not in text, "边界只原样持有报告对象，不构造/改写业务 JSON"
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 仍含旧 JSON 节点类型 {forbidden}"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"

    views = texts["ImpactViews.cs"]
    for name in (
        "ImpactReportView", "ImpactSummaryView", "ImpactArtifactView", "ImpactAffectedView",
        "ImpactRebuildPlanItemView", "ImpactWarningView", "ImpactApplyView", "ImpactApplyOpView",
        "ImpactReanalysisView", "ImpactVerifyView", "ImpactListView", "ImpactReportRowView",
        "ImpactSaveView",
    ):
        assert name in views, f"ImpactViews 缺 typed view {name}"
    for anchor in ("DisplayForm", "none", "HasNotExecutedArray", "StaleTruth", "InvalidCountText"):
        assert anchor in views, f"ImpactViews 缺语义锚点 {anchor}"

    parser = texts["ImpactParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in (
        "public static ImpactReportView? Report(", "public static ImpactReportDocument? Document(",
        "public static ImpactApplyView? Apply(", "public static ImpactVerifyView? Verify(",
        "public static ImpactListView? List(", "public static ImpactSaveView? Save(",
        "private static ImpactReportView? ParseReport(", "private static ImpactAffectedView ParseAffected(",
        "private static ImpactRebuildPlanItemView ParseRebuildPlanItem(",
        "private static ImpactWarningView ParseWarning(", "private static ImpactApplyOpView ParseApplyOp(",
        "private static ImpactReportRowView ParseReportRow(", "private static ImpactArtifactView ParseArtifact(",
    ):
        assert method in parser, f"ImpactParser 缺 {method}"
    for anchor in (
        "nf-change-impact/1", "ImpactJson.Root", "ImpactJson.ObjectItems", "ImpactJson.Compact",
        "ImpactJson.Truth", "ImpactJson.IsArray", "ImpactJson.ArrayCount", "ImpactJson.Read",
        "ImpactReportPayload.Capture(response)",
    ):
        assert anchor in parser, f"ImpactParser 缺语义锚点 {anchor}"

    helper = texts["ImpactJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"
    assert "ValueKind == JsonValueKind.Array" in helper and "EnumerateArray" in helper, "数组语义丢失"
    assert "Compact(" in helper and "IsArray(" in helper and "ArrayCount(" in helper, "旧 ToJsonString/数组语义缺失"

    text = texts["ImpactText.cs"]
    for anchor in (
        "影响面报告 ", " · mode=", " · report_digest=", " · complete=", " · affected=", " evaluated=",
        " leaf_affected=", " unaffected=", " · by_kind=", " · by_form=",
        " form=", " kind=", " path=", " id=", " source=", " old=", " → new=", " reason=", " op=", " artifact=",
        r"rebuild_plan（只受影响项）：\n", "rebuild_plan：（空：无受影响可重建项）",
        " auto=", " affected_ids=", " expected=", "! [", " · fix: ",
        "已预演：", " 条 affected（只读未写任何字节）；确认后再 apply",
        "选中项：form=", " unit_id=", " old_digest=", " → new_digest=", " rebuild_op=", " digest=", " locator=",
        "来源位置（source 跳转）：", " · artifact=", " · digest=",
        " · 对应 projection/card/qa 页面可按该 id 打开来源制品；本页只读展示真实路径，不伪造来源", "已定位来源：",
        "已显示报告 ", "（只读）",
        "apply 结果 ", " · applied=", " · report=", " · result_digest=", "changed_artifacts: ",
        " · untouched_count=", "op ", " already=", " changed=", " ids=", " untouched=", " before=", " after=",
        "not_executed（手工/不落盘项，apply 不自动执行）：", "reanalysis（同 changes 重析）：affected=",
        " by_kind=", " report_digest=", "已重建：applied=", " · 重析 affected=",
        "（手工项未自动执行，见 not_executed）",
        "报告复核 ", " · ok=", " valid=", " stale=", " · digest_match=", " id_match=", " schema_ok=",
        " · snapshot_checked=", " snapshot_matches=", " · current_snapshot_digest=", " · verify_digest=",
        " · issues=", " · 证据快照已变 stale：报告是当时证据，不是当前状态 → 重新 analyze",
        "已复核：valid=", "影响报告列表 count=", " invalid=", " digest=", " 份已保存报告（invalid=",
        "保存回执 ", " · saved=", " already=", "已保存：",
        "[SLOT]", "[SEGMENT]", "[CARD]", "[QA]", "[PREVIEW]", "[CONSISTENCY]", "[OUTPUT]", "[SOURCE]",
        "[POINT]", "[COMPUTED]", "[DATASET]", "[ORDER]", "ToUpperInvariant", "unknown",
        "（affected 为空：explicit none——只代表已扫描并对上的引用为空，不代表未来新增引用也安全；见 warnings）",
    ):
        assert anchor in text, f"ImpactText 缺旧文案锚点 {anchor}"


def test_impact_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    for handler in (
        "OnPageKeyDown", "OnTargetKeyDown", "OnAffectedClick", "OnSourceClick", "OnAnalyze",
        "OnApply", "OnShow", "OnVerify", "OnList", "OnSave",
    ):
        assert handler in xaml, f"ImpactPage.xaml 缺事件 {handler}"
        assert handler in page, f"ImpactPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "KindBox", "TargetBox", "OldDigestBox", "NewDigestBox",
        "AnalyzeButton", "SummaryText", "AffectedList", "DetailText", "SourceButton", "PlanText",
        "WarningsText", "ApplyConfirmCheck", "ApplyReasonBox", "ApplyButton", "ApplyText",
        "ReportIdBox", "ShowButton", "VerifyButton", "ListButton", "ReportVerifyText",
        "SaveConfirmCheck", "SaveReasonBox", "SaveButton", "StatusText", "ErrorText",
    ):
        assert control in xaml, f"ImpactPage.xaml 缺控件 {control}"
    for anchor in (
        "数据根：", "影响面服务未就绪：", "未预演：输入不完整", "未预演：核心返回错误",
        "先点击一条 affected 清单项，再查看来源位置", "未定位来源：未选清单项",
        "先 analyze/show 得到影响面报告，再 apply", "缺显式确认", "未重建：未确认",
        "缺原因", "未重建：缺原因", "未重建：apply 被拒（报告过期/非法/回滚信息见错误）",
        "报告 id 为空", "未显示：缺报告 id", "未显示：报告缺失/被改/不自洽",
        "未复核：缺报告 id", "未复核：核心返回错误", "未列出：核心返回错误",
        "未保存：缺报告", "未保存：未确认", "未保存：缺原因", "未保存：核心拒绝",
        "VirtualKey.Escape", "VirtualKey.Enter", "Frame.GoBack",
        "NF-CI-001", "NF-CI-015", "NF-CI-016", "NF-CI-019", "NF-CI-020",
        "ImpactText.Summary(o)", "ImpactText.RebuildPlan(o)", "ImpactText.Warnings(o)",
        "ImpactText.PreviewStatus(o.Affected.Count)", "ImpactText.ShownStatus(report.View.Id)",
        "OrderBy(x => x.DisplayForm).ThenBy(x => x.Kind).ThenBy(x => x.Path)",
        "AffectedList.Items.IndexOf(line)", "ShowDetail(_rows[idx])",
        "AutomationProperties", "LiveSetting", "读屏", "未跑",
        "form=", "kind=", "path=", "rebuild_plan", "rebuild_op", "not_executed", "stale",
        "source 跳转", "impact-reports", "[SLOT]", "[SEGMENT]", "[CARD]", "[QA]", "[PREVIEW]", "[OUTPUT]",
    ):
        assert anchor in page, f"ImpactPage 缺旧文案/行为锚点 {anchor}"

    assert xaml.count("AutomationProperties.Name=") >= 20
    assert xaml.count("AutomationProperties.LiveSetting=") >= 5
    assert "KeyDown=\"OnPageKeyDown\"" in xaml and "KeyDown=\"OnTargetKeyDown\"" in xaml
    for click in ("OnAffectedClick", "OnSourceClick", "OnAnalyze", "OnApply", "OnShow", "OnVerify", "OnList", "OnSave"):
        assert f'Click="{click}"' in xaml, f"ImpactPage.xaml 缺 Click={click}"


def test_impact_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "Analyze(", "Show(", "Verify(", "List(", "Save(", "Apply(", "ImpactService",
        "impact-analyze", "impact-report-show", "impact-report-verify", "impact-report-list",
        "impact-report-save", "impact-apply", "public string Root => _home;",
        "public CoreResponse Save(JsonObject report, bool confirm, string reason)",
        "public CoreResponse Apply(JsonObject report, bool confirm, string reason)",
    ):
        assert needle in svc, f"ImpactService 契约不应被本任务改动：{needle}"


def test_impact_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ImpactViewTests.Run(Check)" in program
    tests = _read(TESTS / "ImpactViewTests.cs")
    for needle in (
        "using NFStudio.App.Core.Domain.Impact;",
        "ImpactParser.Report(Resp(ReportJson))", "ImpactParser.Document(",
        "ImpactParser.Apply(Resp(ApplyJson))", "ImpactParser.Verify(Resp(VerifyJson))",
        "ImpactParser.List(Resp(ListJson))", "ImpactParser.Save(Resp(SaveJson))",
        "ImpactText.Summary(", "ImpactText.AffectedLine(", "ImpactText.AffectedListItem(",
        "ImpactText.RebuildPlan(", "ImpactText.Warnings(", "ImpactText.PreviewStatus(",
        "ImpactText.Detail(", "ImpactText.SourceDetail(", "ImpactText.SourceStatus(",
        "ImpactText.ApplyResult(", "ImpactText.ApplyStatus(", "ImpactText.Verify(",
        "ImpactText.VerifyStatus(", "ImpactText.ReportList(", "ImpactText.ListStatus(",
        "ImpactText.SaveResult(", "ImpactText.SaveStatus(", "ImpactText.ShownStatus(",
        "ImpactText.ShortDigest(", "ImpactText.StateTag(", "ImpactText.NoAffected",
        "ImpactPageViewModel", "ImpactJson.Truth(", "JsonElement",
        "non-object report result -> null", "DisplayForm", "StaleTruth", "HasNotExecutedArray",
    ):
        assert needle in tests, f"ImpactViewTests 未覆盖 {needle}"
