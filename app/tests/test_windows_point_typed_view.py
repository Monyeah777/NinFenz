"""A-02：PointPage 接入 typed PointPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. PointPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json）。
2. 列表/新建/详情/来源/usage/三形态预览/编辑/重渲染全部经 Domain/Point 的 typed view model 与 parser。
3. Domain/Point 无 UI 依赖，边界解析只在 App.Core 内做；source 文本解析在 VM 内。
4. XAML 控件名/事件/旧文案锚点保持不变（含 PointService 的旧服务调用面）。
5. core 测试接线存在。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Point"
PAGE = SRC / "NFStudio.App" / "Pages" / "PointPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "PointPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(lang: str) -> dict[str, str]:
    app = SRC / "NFStudio.App"
    tree = ET.parse(app / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _zh_point() -> str:
    return "\n".join(v for k, v in _resw("zh-CN").items() if k.startswith("UxCode_Point_"))


def test_point_domain_files_exist() -> None:
    for name in (
        "PointViews.cs",
        "PointText.cs",
        "PointViewParser.cs",
        "PointPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Point typed 领域文件 {name}"


def test_point_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<",
    ):
        assert forbidden not in page, f"PointPage.xaml.cs 仍含 {forbidden}"
    for old_edge in ("Truth(", ".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "Require().List(", "Require().Show("):
        assert old_edge not in page, f"PointPage.xaml.cs 仍含旧本地解析边 {old_edge}"


def test_point_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "PointPageViewModel",
        "_vm = new PointPageViewModel(",
        "PointPageViewModel.ParseSource(",
        "_vm.List(",
        "_vm.Create(",
        "_vm.Show(",
        "_vm.Usage(",
        "_vm.Views(",
        "_vm.ViewShow(",
        "_vm.ViewCreate(",
        "_vm.Edit(",
        "_vm.Render(",
        "PointText.ListLine(",
        "PointText.LibraryStatus(",
        "PointText.CreatedStatus(",
        "PointText.DetailText(",
        "PointText.IssuesError(",
        "PointText.SourceLine(",
        "PointText.SourceSummaryText(",
        "PointText.SourceJump(",
        "PointText.VersionsText(",
        "PointText.HistoryText(",
        "PointText.UsageSummaryText(",
        "PointText.UsageLine(",
        "PointText.UsageInvalidError(",
        "PointText.UsageJumpText(",
        "PointText.PreviewFromUsageText(",
        "PointText.Preview(",
        "PointText.EditAlreadyStatus(",
        "PointText.EditSavedStatus(",
        "PointText.RerenderStatus(",
    ):
        assert needle in page, f"PointPage 未接 typed view model：{needle}"

    # V6 行为门要求至少一个 Click handler 体内出现 _svc.：保留旧服务调用字面量，响应随后交给 typed VM 解析。
    assert "_svc.Points.Require().Render(" in page, "PointPage 未保留旧 Render 服务调用锚点"

    vm = _read(DOMAIN / "PointPageViewModel.cs")
    for method in ("List(", "Create(", "Show(", "Usage(", "Views(", "ViewShow(", "ViewCreate(", "Edit(", "Render(", "ParseSource("):
        assert "public " in vm and method in vm, f"PointPageViewModel 缺方法 {method}"
    assert "PointCall<PointRenderView> Render(CoreResponse response)" in vm
    for call in ("_service.List(", "_service.Create(", "_service.Show(", "_service.Usage(", "_service.Views(",
                 "_service.ViewShow(", "_service.ViewCreate(", "_service.Edit(", "_service.Render("):
        assert call in vm, f"PointPageViewModel 未保留服务调用 {call}"
    assert "CoreResponse" in vm and "PointService" in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_point_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Point 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
    views = texts["PointViews.cs"]
    for name in (
        "PointIssueView", "PointInvalidView", "PointByFormView", "PointUsageSummaryView",
        "PointListItemView", "PointListView", "PointSourceRefView", "PointSourceView",
        "PointUnitView", "PointVersionView", "PointShowView", "PointUsageRowView", "PointUsageView",
        "PointViewStateView", "PointViewRecordView", "PointViewsView", "PointRenderView",
        "PointOperationView", "PointPreviewView",
    ):
        assert name in views, f"PointViews 缺 typed view {name}"
    parser = texts["PointViewParser.cs"]
    for needle in (
        "PointViewParser", "JsonSerializer.Deserialize<T>", "BuildSources",
        "PointListView? List(", "PointShowView? Show(", "PointUsageView? Usage(",
        "PointViewsView? ListViews(", "PointViewStateView? ViewShow(",
        "PointOperationView? Operation(", "PointRenderView? Render(",
    ):
        assert needle in parser, f"PointViewParser 缺 {needle}"
    text = texts["PointText.cs"] + "\n" + _zh_point()
    for needle in (
        "ListLine(", "LibraryStatus(", "CreatedStatus(", "DetailText(", "IssueLine(", "IssuesError(",
        "SourceLine(", "SourceSummaryText(", "SourceJump(", "VersionsText(", "HistoryText(",
        "UsageSummaryText(", "UsageLine(", "UsageInvalidError(", "UsageJumpText(",
        "PreviewFromUsageText(", "Preview(", "EditAlreadyStatus(", "EditSavedStatus(", "RerenderStatus(",
        "来源/证据问题（要点仍可读，但不构成有效依据）", "旧版本仍可读：nf point show",
        "被谁引用：", "尚无 view（三个形态都只引用 point，不复制正文）。",
        "（未绑定 longform view：点「应用到三形态」）", "（未绑定 card view：点「应用到三形态」）",
        "（未绑定 qa view：点「应用到三形态」）", "无变更：仍是 v", "已保存 statement：v",
        "重渲染完成：changed=", "来源定位（选中来源后显示可跳 locator；claim 是证据层，不在本页修改）：",
    ):
        assert needle in text, f"PointText 缺 {needle}"
    vm = texts["PointPageViewModel.cs"] + "\n" + _zh_point()
    for needle in (
        "PointCall<T>", "PointPageViewModel", "PointSourceInput", "PointSourceParse",
        "source JSON 解析失败：", "source 必须是 JSON 对象：claim_refs 或 input_refs 至少一条（无来源要点不成立）。",
        "JsonNode.Parse(",
    ):
        assert needle in vm, f"PointPageViewModel 缺 {needle}"


def test_point_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    page_copy = page + "\n" + _zh_point()
    xaml = _read(XAML)
    for handler in (
        "OnBack", "OnSearch", "OnCreate", "OnPointSelected", "OnPointKeyDown", "OnSourceSelected",
        "OnSourceKeyDown", "OnUsageSelected", "OnUsageKeyDown", "OnEdit", "OnRerender", "OnApplyForms",
    ):
        assert handler in xaml, f"PointPage.xaml 缺事件 {handler}"
        assert handler in page, f"PointPage 缺处理器 {handler}"
    for anchor in (
        "要点库", "longform", "card", "qa", "usage", "stale", "AutomationProperties.Name", "LiveSetting",
        "KeyDown", "point_digest", "usage_digest", "render_digest", "if_match_digest",
        "要点库为空", "先在要点库中选择一个要点。", "新建要点是写入", "绑定三形态 view 是写入",
        "编辑要点是写入", "重渲染是写入", "已定位来源（只读）", "如实 0",
    ):
        assert anchor in page_copy or anchor in xaml, f"PointPage 缺旧文案/行为锚点 {anchor}"
    for page_only in ("要点库为空", "先在要点库中选择一个要点。", "新建要点是写入", "绑定三形态 view 是写入",
                      "编辑要点是写入", "重渲染是写入", "已定位来源（只读）", "如实 0"):
        assert page_only in page_copy, f"PointPage 页面缺旧文案锚点 {page_only}"
    all_text = page_copy + "\n" + xaml + "\n" + "\n".join(_read(p) for p in DOMAIN.glob("*.cs"))
    for anchor in ("✓ VALID", "⚠ INVALID", "✓ FRESH", "⚠ STALE", "evidence_sha256", "ledger_sha256",
                   "claim-ledgers/", "claim-evidence/", "point-view-history/", "—"):
        assert anchor in all_text, f"PointPage 缺旧文案锚点 {anchor}"
    for control in (
        "PointsList", "SourceList", "UsageList", "DetailText", "LibraryStatus", "SourceJumpText",
        "VersionsText", "UsageSummaryText", "UsageJumpText", "PreviewStateText", "PreviewDigestText",
        "LongformText", "CardText", "QaQuestionText", "QaText", "HistoryText", "EditStatementBox",
        "EditNoteBox", "ByBox", "ConfirmCheck", "SearchBox", "NewTitleBox", "NewStatementBox",
        "NewLabelsBox", "NewSourceBox", "StatusText", "ErrorText", "RootText",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"PointPage.xaml 缺控件 {control}"


def test_point_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "PointViewTests.Run(Check)" in program
    tests = _read(TESTS / "PointViewTests.cs")
    for needle in (
        "PointViewParser.List", "PointViewParser.Show", "PointViewParser.Usage", "PointViewParser.ListViews",
        "PointViewParser.ViewShow", "PointViewParser.Operation", "PointViewParser.Render",
        "PointPageViewModel.ParseSource", "PointText.ListLine", "PointText.DetailText",
        "PointText.Preview", "PointText.UsageSummaryText", "PointText.RerenderStatus",
        "PointText.SourceJump", "PointText.EditSavedStatus",
    ):
        assert needle in tests, f"PointViewTests 未覆盖 {needle}"
