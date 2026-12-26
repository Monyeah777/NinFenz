"""A-02：ReferenceImpactPage 接入 typed ReferenceImpactPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. ReferenceImpactPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/写入路径全部经 Domain/ReferenceImpact 的 typed view model/parser/text。
3. XAML 控件名/事件/旧文案锚点保持不变，V6-19 静态锚点仍在，core 测试接线存在。
4. Domain/ReferenceImpact 不依赖 UI；边界只用 JsonElement，无旧 JSON 节点类型。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ReferenceImpact"
PAGE = SRC / "NFStudio.App" / "Pages" / "ReferenceImpactPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ReferenceImpactPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "ReferenceImpactService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "ReferenceImpactViews.cs",
    "ReferenceImpactJson.cs",
    "ReferenceImpactParser.cs",
    "ReferenceImpactText.cs",
    "ReferenceImpactPageViewModel.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回；resw 实际换行还原为旧 C# 字面量的 \\n 转义形式。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 ReferenceImpact 引用的 key: {missing}"
    return "\n".join(resw[key].replace("\n", "\\n") for key in keys)


def test_referenceimpact_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 ReferenceImpact typed 领域文件 {name}"


def test_referenceimpact_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"ReferenceImpactPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert '["' not in page
    assert "shortDigest" not in page and "ShortDigest" not in page


def test_referenceimpact_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "ReferenceImpactPageViewModel",
        "ReferenceImpactReportView",
        "ReferenceImpactAffectedView",
        "ReferenceImpactLocationView",
        "ReferenceImpactText.",
        "_vm",
        "call.Value",
        "call.Response",
        "v.Current",
        "v.StaleTruth",
        "a.HasTransitiveLocation",
        "lr.FirstIssue",
    ):
        assert needle in page, f"ReferenceImpactPage 未接 typed view model：{needle}"

    for call in ("_vm.WhoUses(", "_vm.Locate(", "_vm.Save(", "_vm.Verify("):
        assert call in page, f"ReferenceImpactPage 未走 typed view model 调用：{call}"

    for text in (
        "ReferenceImpactText.LookupStatus(", "ReferenceImpactText.Summary(", "ReferenceImpactText.Digest(",
        "ReferenceImpactText.Coverage(", "ReferenceImpactText.Unresolved(", "ReferenceImpactText.Affected(",
        "ReferenceImpactText.AffectedCount(", "ReferenceImpactText.AffectedDetail(", "ReferenceImpactText.Location(",
        "ReferenceImpactText.LocationDetail(", "ReferenceImpactText.LocateSucceeded(",
        "ReferenceImpactText.LocateDocumentSuffix(", "ReferenceImpactText.LocateSourceMissingSuffix(",
        "ReferenceImpactText.LocateOrderStatus(", "ReferenceImpactText.LocateFailed(",
        "ReferenceImpactText.LocatePathFallbackSuffix", "ReferenceImpactText.SaveResult(",
        "ReferenceImpactText.SaveStatus", "ReferenceImpactText.Verify(", "ReferenceImpactText.VerifyCurrentSuffix(",
        "ReferenceImpactText.StaleRefreshedStatus",
    ):
        assert text in page, f"ReferenceImpactPage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "ReferenceImpactPageViewModel.cs")
    assert "public ReferenceImpactCall<" in vm and "CoreResponse" in vm and "ReferenceImpactService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in ("WhoUses(", "Locate(", "Save(", "Verify("):
        assert "public ReferenceImpactCall<" in vm and method in vm, f"ReferenceImpactPageViewModel 缺方法 {method}"
    for service_call in ("_service.WhoUses(", "_service.Locate(", "_service.Save(", "_service.Verify("):
        assert service_call in vm, f"ReferenceImpactPageViewModel 未调用同一 ReferenceImpactService：{service_call}"
    assert "Root => _service.Root" in vm


def test_referenceimpact_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应使用旧 JSON 节点类型：{forbidden}"

    views = texts["ReferenceImpactViews.cs"]
    for name in (
        "ReferenceImpactReportView", "ReferenceImpactSummaryView", "ReferenceImpactIndexView",
        "ReferenceImpactCoverageView", "ReferenceImpactUnresolvedView", "ReferenceImpactAffectedView",
        "ReferenceImpactLocationView", "ReferenceImpactThroughView", "ReferenceImpactLocateView",
        "ReferenceImpactIssueView", "ReferenceImpactSaveView", "ReferenceImpactSavedView",
        "ReferenceImpactVerifyView",
    ):
        assert name in views, f"ReferenceImpactViews 缺 typed view {name}"

    parser = texts["ReferenceImpactParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Report(", "ReportFromElement(", "Locate(", "Save(", "Verify(", "ParseReport("):
        assert method in parser, f"ReferenceImpactParser 缺 {method}"
    for anchor in (
        "nf-reference-impact/1", "HasRevision", "HasTransitiveLocation", "FirstIssue", "StaleTruth",
        "ValueKind == JsonValueKind.Object", "ObjectItems", "TextEntries", "ArrayCount",
    ):
        assert anchor in parser, f"ReferenceImpactParser 缺语义锚点 {anchor}"

    helper = texts["ReferenceImpactJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"
    assert "EnumerateObject" in helper, "by_kind/scanned_by_kind 保序枚举丢失"

    text = texts["ReferenceImpactText.cs"]
    text += "\n" + _zh_copy(text)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "受影响对象 ", " · 位置 ", " · unresolved ", " · possible_missing ", " · 按类型：", "（无）",
        "report_digest=", " · index_digest=", " · files=", " objects=", " edges=",
        "scope=", " · complete=", " · 已扫：", " · 未扫：", " · failures=", " · unsupported_shapes=", " · warnings=",
        "? ", " path=", " reason=", " possible_missing=", " raw=", " · fix=",
        " · state=", " 处 · ", "含转导(transitive)", "直接(direct)",
        "显示 ", " / 总 ", " 个受影响对象",
        "已选受影响对象 ", "；位置 ", " 处。选一个位置后点「跳转到受影响对象 / 字段」。",
        " · via=", " · relation=", " · through=", " · pointer=", " · locator=",
        "path=", " · value=", " · source_digest=", " · evidence_digest=", "；可点「跳转」或「复制 locator」。",
        "已定位 ", " · value_digest=", " · address=", "(path_fallback)", " · value=",
        " · 文档块/字段已按 locator 校验；V6-07 地址 ", "(无，path_fallback)", " 可在 IADE 文档页打开。",
        " · 源文件不在盘：", "打开受影响生产单（字段位置见上方 pointer）：",
        " · 该源 kind 无 V6-07 顶层地址，用 path_fallback 文件+JSON Pointer 定位（上方已校验）。",
        "定位失败（", "）：", " · 修复：",
        "已保存 ", " → ", " bytes · sha256=", " · already_saved=", " · report_digest=",
        "verdict=", " · ok=", " · digest_match=", " · stale=", "report_digest=", " · computed=",
        "index_digest saved=", " · current=", "! ", ": ", r"\n当前重算：affected_objects=",
        "保存完成；可点「复核报告」确认报告是否仍然有效。",
        "旧报告 stale：已用当前重算结果刷新列表（旧报告仍保留在盘，不再当作当前结论）。",
    ):
        assert anchor in text, f"ReferenceImpactText 缺旧文案锚点 {anchor}"


def test_referenceimpact_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_src = _read(PAGE) + "\n" + (_read(PAGE_BACK) if PAGE_BACK.is_file() else "")
    page = page_src + "\n" + _zh_copy(_read(PAGE))  # P1-4：旧中文锚点改从 zh-CN resw 读回
    xaml = _read(XAML)
    for handler in (
        "OnLookup", "OnFilterTextChanged", "OnFilterChanged", "OnAffectedSelected", "OnAffectedKeyDown",
        "OnLocationSelected", "OnLocationKeyDown", "OnJump", "OnCopyLocator", "OnSave", "OnVerify",
    ):
        assert handler in xaml, f"ReferenceImpactPage.xaml 缺事件 {handler}"
        assert handler in page, f"ReferenceImpactPage 缺处理器 {handler}"
    assert "OnBack" in page and "OnBack" in xaml, "ReferenceImpactPage 缺返回处理器/绑定"
    for control in (
        "RootText", "TargetKindBox", "TargetIdBox", "VersionBox", "DigestBox", "ScopeBox", "LookupButton",
        "StatusText", "ErrorText", "SummaryText", "DigestText", "KindFilterBox", "TransitiveOnlyCheck",
        "FilterCountText", "AffectedList", "LocationsList", "JumpDetailText", "JumpButton", "CopyLocatorButton",
        "LocatorBox", "CoverageText", "UnresolvedList", "SaveConfirmCheck", "OutPathBox", "SaveButton",
        "SaveResultText", "ReportIdBox", "VerifyButton", "VerifyResultText", "LinksText",
    ):
        assert control in xaml, f"ReferenceImpactPage.xaml 缺控件 {control}"
    for anchor in (
        "VirtualKey.Enter", "Focus(FocusState.Programmatic)", "OrderDetailPage", "Clipboard.SetContent",
        "数据根：", "交叉入口：", "scope=data_root", "unresolved 不是无影响", "填目标后点「谁在用」",
        "引用影响面服务未就绪", "查询失败：", "定位失败：", "先选一个引用位置（LocationsList）再跳转。",
        "没有可复制的 locator：先选位置。", "已复制 locator：", "复制失败（可手动选中 LocatorBox 文本复制）：",
        "NF-REF-006 · 保存报告需先勾选确认（写盘 op；不修改任何源对象）。", "未保存：缺显式确认，零写盘。",
        "保存失败：", "先填已保存的 report_id（ref_<16hex>，保存后自动填入）。", "复核失败：",
        "读屏", "不只颜色", "文字+数字", "AutomationProperties", "LiveSetting",
        # V6-19 contract 静态锚点（旧文案在 ReferenceImpactText，页面保留契约锚点）
        "relation=", "transitive", "possible_missing", "not_scanned_kinds", "unsupported_shapes",
        "verdict=", "stale=",
    ):
        assert anchor in page, f"ReferenceImpactPage 缺旧文案/行为锚点 {anchor}"

    combined = (page + "\n" + xaml + "\n" + _read(DOMAIN / "ReferenceImpactText.cs") + "\n" +
                _zh_copy(_read(DOMAIN / "ReferenceImpactText.cs")))
    for anchor in (
        "AutomationProperties", "LiveSetting", "读屏", "不只颜色", "文字+数字",
        "report_digest", "possible_missing", "not_scanned_kinds", "unsupported_shapes",
        "source_digest", "evidence_digest", "verdict=", "stale=", "OrderDetailPage", "V6-07",
        "not_scanned_kinds", "unsupported_shapes", "warnings=", "complete=",
    ):
        assert anchor in combined, f"ReferenceImpactPage 缺旧契约锚点 {anchor}"

    xaml_forbidden = ("Click=\"OnLookup\"",)
    assert xaml_forbidden[0] in xaml
    # 旧 XAML 未改：事件属性与控件名保持。
    assert xaml.count("AutomationProperties.Name=") >= 25


def test_referenceimpact_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "WhoUses(", "Save(", "Verify(", "Locate(", "reference-impact", "reference-impact-verify",
        "reference-impact-locate", "reference-impact-save", "public string Root => _home;",
    ):
        assert needle in svc, f"ReferenceImpactService 契约不应被本任务改动：{needle}"


def test_referenceimpact_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ReferenceImpactViewTests.Run(Check)" in program
    tests = _read(TESTS / "ReferenceImpactViewTests.cs")
    for needle in (
        "ReferenceImpactParser.Report(Resp(ReportJson))", "ReferenceImpactParser.Locate(Resp(LocateOkJson))",
        "ReferenceImpactParser.Locate(Resp(LocateFailJson))", "ReferenceImpactParser.Save(Resp(SaveJson))",
        "ReferenceImpactParser.Verify(Resp(VerifyFreshJson))", "ReferenceImpactParser.Verify(Resp(VerifyStaleJson))",
        "ReferenceImpactText.Summary(", "ReferenceImpactText.Digest(", "ReferenceImpactText.Coverage(",
        "ReferenceImpactText.Unresolved(", "ReferenceImpactText.Affected(", "ReferenceImpactText.AffectedCount(",
        "ReferenceImpactText.AffectedDetail(", "ReferenceImpactText.Location(", "ReferenceImpactText.LocationDetail(",
        "ReferenceImpactText.LocateSucceeded(", "ReferenceImpactText.LocateFailed(",
        "ReferenceImpactText.LocateDocumentSuffix(", "ReferenceImpactText.LocateSourceMissingSuffix(",
        "ReferenceImpactText.LocateOrderStatus(", "ReferenceImpactText.LocatePathFallbackSuffix",
        "ReferenceImpactText.SaveResult(", "ReferenceImpactText.Verify(", "ReferenceImpactText.VerifyCurrentSuffix(",
        "ReferenceImpactText.ShortDigest(", "ReferenceImpactText.SaveStatus",
        "ReferenceImpactText.StaleRefreshedStatus", "ReferenceImpactPageViewModel",
        "ReferenceImpactJson.Truth(", "HasRevision", "HasTransitiveLocation", "FirstIssue", "StaleTruth",
        "ReferenceImpactParser.ReportFromElement(", "non-object report result -> null",
    ):
        assert needle in tests, f"ReferenceImpactViewTests 未覆盖 {needle}"


def test_referenceimpact_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "ReferenceImpactText.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text))
    assert len(keys) >= 39, f"ReferenceImpact UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"ReferenceImpact 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"ReferenceImpact 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_ReferenceImpact_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_ReferenceImpact_LookupHint")' in page
    assert 'UxText.Format("UxCode_ReferenceImpact_LocatorCopiedFormat"' in page
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_SaveStatus")' in text
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_StaleRefreshedStatus")' in text
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_LocatePathFallbackSuffix")' in text
    assert 'CoreUxText.Format("UxCode_ReferenceImpact_SummaryFormat"' in text
    for src in (page, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    for p in sorted(DOMAIN.glob("*.cs")):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    assert "引用影响面服务未就绪：" not in page
    assert "旧报告 stale：" not in text and "保存完成；可点「复核报告」" not in text
