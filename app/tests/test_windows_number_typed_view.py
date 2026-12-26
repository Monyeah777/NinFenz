"""A-02：NumberPage 接入 typed NumberPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. NumberPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json）。
2. 公式 builder → 校验/求值/保存/回溯/重算/渲染/quantity 全部经 Domain/Number 的 typed view model 与 parser。
3. Domain/Number 无 UI 依赖，边界解析只在 App.Core 内做。
4. XAML 控件名/事件/旧文案锚点保持不变（含 V6-27 legacy 服务调用锚点）。
5. core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Number"
PAGE = SRC / "NFStudio.App" / "Pages" / "NumberPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "NumberPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CORE_UX_REF = re.compile(r'CoreUxText\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(page: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = UX_REF.findall(page)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 NumberPage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_number_domain_files_exist() -> None:
    for name in (
        "NumberViews.cs",
        "NumberText.cs",
        "NumberFormula.cs",
        "NumberViewParser.cs",
        "NumberPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Number typed 领域文件 {name}"


def test_number_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement", "GetValue<"):
        assert forbidden not in page, f"NumberPage.xaml.cs 仍含 {forbidden}"
    for old_edge in ("Truth(", "ParseWhere(", "IntOf(", ".ToJsonString(", ".DeepClone("):
        assert old_edge not in page, f"NumberPage.xaml.cs 仍含旧本地解析边 {old_edge}"


def test_number_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "NumberPageViewModel",
        "_vm = new NumberPageViewModel(",
        "NumberFormulaBuilder.Build",
        "NumberFormulaForm",
        "NumberPrecisionForm",
        "NumberIssueView",
        "_vm.List(",
        "_vm.Show(",
        "_vm.Validate(",
        "_vm.Eval(",
        "_vm.EvalNode(",
        "_vm.Trace(",
        "_vm.Save(",
        "_vm.Render(",
        "_vm.QuantityValidate(",
        "_vm.QuantityParse(",
        "NumberText.ListLine",
        "NumberText.IssueLine",
        "NumberText.DigestLine",
        "NumberText.ResultLine",
        "NumberText.TraceText",
        "NumberText.RecomputeText",
        "NumberText.SaveDigestText",
        "NumberText.SaveResultText",
        "NumberText.RenderText",
        "NumberText.ValidateDigestText",
        "NumberText.ValidateErrorText",
        "NumberText.NodeSummary",
        "NumberText.NodeText",
        "NumberText.Bool",
        "NumberText.CapitalBool",
    ):
        assert needle in page, f"NumberPage 未接 typed view model：{needle}"

    # V6-27 legacy 门要求页面保留这两个服务调用字面量；响应随后交给 typed VM 解析。
    for call in ("_svc.Numbers.QuantityValidate(", "_svc.Numbers.QuantityParse("):
        assert call in page, f"NumberPage 未保留服务调用 {call}"

    vm = _read(DOMAIN / "NumberPageViewModel.cs")
    for method in ("List(", "Show(", "Validate(", "Eval(", "EvalNode(", "Trace(", "Save(", "Render(", "QuantityValidate(", "QuantityParse("):
        assert "public NumberCall<" in vm and method in vm, f"NumberPageViewModel 缺方法 {method}"
    assert "CoreResponse" in vm and "NumberService" in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_number_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Number 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
    views = texts["NumberViews.cs"]
    for name in (
        "NumberIssueView", "NumberResultView", "NumberListItemView", "NumberListView",
        "NumberShowView", "NumberNodeView", "NumberFormulaView", "NumberDependenciesView",
        "NumberValidateView", "NumberEvalView", "NumberTraceDatasetView", "NumberTraceColumnView",
        "NumberTraceAggregateView", "NumberTraceView", "NumberSaveView", "NumberRenderFileView",
        "NumberRenderedNumberView", "NumberRenderView", "NumberQuantityView",
        "NumberQuantityValidateView", "NumberQuantityRoundtripView", "NumberQuantityParseView",
    ):
        assert name in views, f"NumberViews 缺 typed view {name}"
    formula = texts["NumberFormula.cs"]
    for needle in ("NumberFormulaBuilder", "NumberFormulaForm", "NumberPrecisionForm", "JsonSerializer.SerializeToNode", "FormatException"):
        assert needle in formula, f"NumberFormula 缺 {needle}"
    parser = texts["NumberViewParser.cs"]
    for needle in ("NumberViewParser", "JsonSerializer.Deserialize<T>", "AttachNode", "NumberListView?", "NumberShowView?", "NumberEvalView?"):
        assert needle in parser, f"NumberViewParser 缺 {needle}"
    text = texts["NumberText.cs"]
    for needle in (
        "ListLine(", "IssueLine(", "DigestLine(", "ResultLine(", "NodeSummary(", "ValidateDigestText(",
        "ValidateErrorText(", "TraceText(", "RecomputeText(", "SaveDigestText(", "SaveResultText(",
        "RenderText(", "QuantityResultText(", "QuantityDigestText(", "QuantityParseText(",
    ):
        assert needle in text, f"NumberText 缺 {needle}"
    assert "读屏" not in parser and "Microsoft" not in text


def test_number_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    copy = _zh_copy(_read(PAGE))
    for handler in (
        "OnBack", "OnRefreshNumbers", "OnNumberSelected", "OnNumberKeyDown", "OnValidate",
        "OnEval", "OnSave", "OnTrace", "OnRecompute", "OnRender", "OnQuantityPreview", "OnQuantityParse",
    ):
        assert handler in xaml, f"NumberPage.xaml 缺事件 {handler}"
        assert handler in page, f"NumberPage 缺处理器 {handler}"
    for anchor in (
        "BuildFormula", "BuildPrecision", "ShowIssues", "ShowNodeResult", "ConfirmCheck",
        "AutomationProperties", "LiveSetting", "读屏", "不只颜色", "不执行",
        "value_digest", "display_digest", "computed_digest", "trace_digest", "formula_digest",
        "recomputable", "stale", "(未就绪)", "三格式", "NF-CALC-001", "NF-CALC-014",
    ):
        assert anchor in page or anchor in xaml or anchor in copy, f"NumberPage 缺旧文案/行为锚点 {anchor}"
    for page_only in ("value_digest", "display_digest", "BuildFormula", "BuildPrecision", "ShowIssues", "ShowNodeResult"):
        assert page_only in page, f"NumberPage 页面缺 V6 legacy 锚点 {page_only}"
    for control in (
        "NumberList", "IssueList", "NumberResultText", "NumberDigestText", "TraceText", "RenderResultText",
        "QuantityValueBox", "QuantityUnitBox", "QuantityDecimalsBox", "QuantityRoundingBox",
        "QuantityScaleBox", "QuantityLocaleBox", "QuantityPreviewButton", "QuantityParseButton",
        "QuantityResultText", "QuantityDigestText", "QuantityDisplayBox", "QuantityParseText",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"NumberPage.xaml 缺控件 {control}"


def test_number_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NumberViewTests.Run(Check)" in program
    tests = _read(TESTS / "NumberViewTests.cs")
    for needle in (
        "NumberFormulaBuilder.Build", "NumberViewParser.List", "NumberViewParser.Show", "NumberViewParser.Eval",
        "NumberText.ListLine", "NumberText.IssueLine", "NumberText.TraceText", "NumberText.RenderText",
        "NumberText.SaveDigestText", "NumberText.QuantityParseText", "NumberFormulaForm",
    ):
        assert needle in tests, f"NumberViewTests 未覆盖 {needle}"


def test_number_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    en = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_EN).getroot().findall("data")}
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 34, f"NumberPage UxText key 数量异常: {len(keys)}"
    core_refs: set[str] = set()
    for p in DOMAIN.glob("*.cs"):
        core_refs.update(CORE_UX_REF.findall(_read(p)))
    assert len(core_refs) >= 15, f"Domain/Number CoreUxText key 数量异常: {len(core_refs)}"
    for key in sorted(keys | core_refs):
        assert key in zh and key in en, f"Number 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Number 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not re.search(r"[\u4e00-\u9fff]", en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Number_RootTextFormat"' in page
    assert 'CoreUxText.Get("UxCode_Number_RenderTitle")' in _read(DOMAIN / "NumberPageViewModel.cs")
