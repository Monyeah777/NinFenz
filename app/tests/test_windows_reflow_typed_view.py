"""A-02：ReflowPage 接入 typed ReflowPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. ReflowPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json）。
2. 起步/决定/清除/校验/入库全部经 Domain/Reflow 的 typed view model、parser 与 decision builder。
3. Domain/Reflow 无 UI 依赖，边界解析只在 App.Core 内做。
4. XAML 控件名/事件/旧文案锚点保持不变（含共享状态 StateView 与旧 nf:// 来源地址文案）。
5. core 测试接线存在。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Reflow"
PAGES = SRC / "NFStudio.App" / "Pages"
PAGE = PAGES / "ReflowPage.xaml.cs"
XAML = PAGES / "ReflowPage.xaml"
STATES = PAGES / "ReflowPage.States.cs"
PAGE_BACK = PAGES / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_reflow_domain_files_exist() -> None:
    for name in (
        "ReflowViews.cs",
        "ReflowText.cs",
        "ReflowDecision.cs",
        "ReflowViewParser.cs",
        "ReflowPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Reflow typed 领域文件 {name}"


def test_reflow_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement", "GetValue<"):
        assert forbidden not in page, f"ReflowPage.xaml.cs 仍含 {forbidden}"
    for old_edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "JsonDocument", "new JsonObject"):
        assert old_edge not in page, f"ReflowPage.xaml.cs 仍含旧本地解析边 {old_edge}"


def test_reflow_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "ReflowPageViewModel",
        "_vm = new ReflowPageViewModel(",
        "_vm.Start(",
        "_vm.Decide(",
        "_vm.DecideRemoveBlock(",
        "_vm.Check(",
        "_vm.Apply(",
        "ReflowDecisionBuilder.Build",
        "ReflowDecisionForm",
        "ReflowText.StartStatus",
        "ReflowText.DigestLine",
        "ReflowText.BlockLine",
        "ReflowText.DecisionLine",
        "ReflowText.BlockDetail",
        "ReflowText.SourceAddress",
        "ReflowText.CheckStatus",
        "ReflowText.ReplayLine",
        "ReflowText.CoverageLine",
        "ReflowText.IssueLine",
        "ReflowText.ApplyStatus",
        "ReflowText.AppliedRecipeLine",
        "ReflowText.AppliedSpecLine",
        "ReflowText.AppliedTemplateLine",
        "ReflowText.AppliedAssetLine",
        "ReflowText.AppliedRuleLine",
        "ReflowText.NextCommandLine",
    ):
        assert needle in page, f"ReflowPage 未接 typed view model：{needle}"

    assert "_svc.Reflows" in page, "页面仍经 ServiceGraph 取 ReflowService"
    assert "PageStates.ReflowCoreNotReady" in page and "PageStates.ReflowCheckFailed" in page
    assert "PageStates.ReflowLoadFailed" in page

    vm = _read(DOMAIN / "ReflowPageViewModel.cs")
    for method in ("Start(", "Decide(", "DecideRemoveBlock(", "Check(", "Apply("):
        assert "public ReflowCall<" in vm and method in vm, f"ReflowPageViewModel 缺方法 {method}"
    assert "CoreResponse" in vm and "ReflowService" in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_reflow_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Reflow 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"

    views = texts["ReflowViews.cs"]
    for name in (
        "ReflowOrderRefView", "ReflowRunRefView", "ReflowAnchorView", "ReflowBlockView", "ReflowSourceView",
        "ReflowDecisionSlotView", "ReflowDecisionAssetView", "ReflowDecisionRuleView", "ReflowSelectorView",
        "ReflowDecisionView", "ReflowReplayView", "ReflowDraftView", "ReflowIssueView", "ReflowCoverageView",
        "ReflowCheckReportView", "ReflowCheckView", "ReflowAppliedRefView", "ReflowAppliedAssetView",
        "ReflowAppliedRuleView", "ReflowApplyView",
    ):
        assert "class " + name in views, f"ReflowViews 缺 typed view {name}"

    decision = texts["ReflowDecision.cs"]
    for needle in (
        "ReflowDecisionBuilder", "ReflowDecisionForm", "ReflowDecisionDraft", "ReflowDecisionBuildResult",
        "JsonNode.Parse", "范围选区需要同时给整数 start/end（UTF-16）", "constraints 不是合法 JSON：",
    ):
        assert needle in decision, f"ReflowDecision 缺 {needle}"

    parser = texts["ReflowViewParser.cs"]
    for needle in (
        "ReflowViewParser", "JsonSerializer.Deserialize<T>", "ReflowDraftView?", "ReflowCheckView?", "ReflowApplyView?",
    ):
        assert needle in parser, f"ReflowViewParser 缺 {needle}"

    text = texts["ReflowText.cs"]
    for needle in (
        "BlockLine(", "DecisionLine(", "DigestLine(", "BlockDetail(", "SourceAddress(", "StartStatus(",
        "CheckStatus(", "ReplayLine(", "CoverageLine(", "IssueLine(", "ApplyStatus(", "AppliedRecipeLine(",
        "AppliedSpecLine(", "AppliedTemplateLine(", "AppliedAssetLine(", "AppliedRuleLine(", "NextCommandLine(",
    ):
        assert needle in text, f"ReflowText 缺 {needle}"


def test_reflow_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE)
    code = page + "\n" + _read(STATES) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    for handler in ("OnBack", "OnStart", "OnBlockSelected", "OnDecide", "OnRemoveDecision", "OnCheck", "OnApply",
                    "OnErrorAction", "OnIssuesEmptyAction"):
        assert handler in xaml, f"ReflowPage.xaml 缺事件 {handler}"
        assert handler in code, f"ReflowPage 缺处理器 {handler}"
    for anchor in (
        "PageStates.ReflowCoreNotReady", "PageStates.ReflowCheckFailed", "PageStates.ReflowLoadFailed",
        "ShowNoIssues", "HideNoIssues", "AutomationProperties", "不只颜色",
    ):
        assert anchor in code or anchor in xaml, f"ReflowPage 缺旧文案/行为锚点 {anchor}"

    all_text = page + "\n" + _read(STATES) + "\n" + _read(XAML) + "\n" + "\n".join(
        _read(p) for p in DOMAIN.glob("*.cs")
    )
    for copy in (
        "已打开回槽草案", "逐块定角色，每块恰好一次决定", "先载入回槽草案", "先选一个源块",
        "先选一个源块（列表为空时先点①载入交付物）", "来源地址（V6-07）", "nf://order/", "nf://document/",
        "载入/起步失败：", "核心尚未就绪：", "decide 失败：", "清除失败：", "check 调用失败：",
        "check 未返回 report", "apply 被拒：", "请先勾选「我确认…」——未确认不会写入", "已清除该块决定",
        "verdict=", "reflow_digest=", "block_hash=", "text_digest=", "已入库新做法：", "already_applied=",
        "下一单：recipe start ", "replay.matched=", "missing=", "overlap=",
        "范围选区需要同时给整数 start/end（UTF-16）", "constraints 不是合法 JSON：", "未锚定",
    ):
        assert copy in all_text, f"ReflowPage 缺旧文案锚点 {copy}"

    for control in (
        "RootText", "OrderIdBox", "RunBox", "SdirBox", "SourceStatusText", "ReflowDigestText", "ErrorState",
        "BlocksList", "BlockDetailText", "SourceAddressText", "RangeStartBox", "RangeEndBox", "RoleBox",
        "SlotNameBox", "SlotIdBox", "SlotKindBox", "SlotRequiredCheck", "SlotExampleBox", "SlotConstraintsBox",
        "AssetKindBox", "AssetNameBox", "LicenseBox", "SourceLabelBox", "LandingBox", "AppliesToBox",
        "ConstraintOpBox", "ConstraintValueBox", "SeverityBox", "ReasonBox", "DecideButton", "RemoveDecisionButton",
        "DecideStatusText", "DecisionsList", "FromLibraryCheck", "CheckButton", "CheckStatusText", "ReplayText",
        "CoverageText", "IssuesList", "IssuesEmptyState", "ConfirmApplyCheck", "ApplyButton", "ApplyStatusText",
        "AppliedList",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"ReflowPage.xaml 缺控件 {control}"


def test_reflow_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ReflowViewTests.Run(Check)" in program
    tests = _read(TESTS / "ReflowViewTests.cs")
    for needle in (
        "ReflowViewParser.Draft", "ReflowViewParser.Check", "ReflowViewParser.Apply",
        "ReflowDecisionBuilder.Build", "ReflowDecisionForm",
        "ReflowText.BlockLine", "ReflowText.DecisionLine", "ReflowText.DigestLine", "ReflowText.SourceAddress",
        "ReflowText.CheckStatus", "ReflowText.ReplayLine", "ReflowText.CoverageLine", "ReflowText.ApplyStatus",
        "范围选区需要同时给整数 start/end（UTF-16）", "constraints 不是合法 JSON：",
    ):
        assert needle in tests, f"ReflowViewTests 未覆盖 {needle}"
