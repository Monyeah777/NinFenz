"""A-02：FormTemplatePage 接入 typed FormTemplatePageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁三件事：
1. FormTemplatePage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/操作路径全部经 Domain/FormTemplates 的 typed view model（注册表/详情/起手/打开/验证/导出）。
3. XAML 控件名/事件/旧文案锚点保持不变，core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "FormTemplates"
PAGE = SRC / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CORE_UX_REF = re.compile(r'CoreUxText\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*texts: str) -> str:
    """P1-4：经 UxText/CoreUxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys: list[str] = []
    for text in texts:
        keys += UX_REF.findall(text) + CORE_UX_REF.findall(text)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 FormTemplate 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_formtemplate_domain_files_exist() -> None:
    for name in (
        "FormTemplateViews.cs",
        "FormTemplateText.cs",
        "FormTemplateJson.cs",
        "FormTemplateParser.cs",
        "FormTemplatePageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 FormTemplate typed 领域文件 {name}"


def test_formtemplate_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"FormTemplatePage.xaml.cs 仍含 {forbidden}"
    # 旧的本地 JSON 解析/文本助手不应回潮。
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page


def test_formtemplate_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "FormTemplatePageViewModel",
        "FormTemplateCardView",
        "FormSampleCardView",
        "FormTemplateText.",
        "_vm",
        "Vm is not { } vm",
    ):
        assert needle in page, f"FormTemplatePage 未接 typed view model：{needle}"

    for call in (
        "vm.TemplateList(",
        "vm.TemplateShow(",
        "vm.TemplateStart(",
        "vm.SampleList(",
        "vm.SampleShow(",
        "vm.SampleOpen(",
        "vm.SampleVerify(",
        "vm.SampleExport(",
    ):
        assert call in page, f"FormTemplatePage 未走 typed view model 调用：{call}"

    for text in (
        "FormTemplateText.TemplateLine(",
        "FormTemplateText.SampleLine(",
        "FormTemplateText.TemplateDetail(",
        "FormTemplateText.SampleDetail(",
        "FormTemplateText.TemplateStartStatus(",
        "FormTemplateText.SampleOpenStatus(",
        "FormTemplateText.VerifyDetail(",
        "FormTemplateText.ExportDetail(",
        "FormTemplateText.SelectExportFormat(",
    ):
        assert text in page, f"FormTemplatePage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "FormTemplatePageViewModel.cs")
    assert "public FormTemplateCall<" in vm and "CoreResponse" in vm and "FormTemplateService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in (
        "TemplateList(", "TemplateShow(", "TemplateStart(", "SampleList(",
        "SampleShow(", "SampleOpen(", "SampleVerify(", "SampleExport(",
    ):
        assert "public FormTemplateCall<" in vm and method in vm, f"FormTemplatePageViewModel 缺方法 {method}"


def test_formtemplate_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/FormTemplates 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"

    views = texts["FormTemplateViews.cs"]
    for name in (
        "FormTemplateRegistryView", "FormTemplateCardView", "FormTemplateDetailView",
        "FormSampleRegistryView", "FormSampleCardView", "FormSampleDetailView",
        "FormTemplateStartView", "FormSampleOpenView", "FormSampleVerifyView",
        "FormSampleExportView", "FormVerifyIssueView", "FormVerifyFormatView",
        "FormSampleExportFileView",
    ):
        assert name in views, f"FormTemplateViews 缺 typed view {name}"

    parser = texts["FormTemplateParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in (
        "TemplateRegistry(", "SampleRegistry(", "TemplateShow(", "SampleShow(",
        "TemplateStart(", "SampleOpen(", "SampleVerify(", "SampleExport(",
    ):
        assert method in parser, f"FormTemplateParser 缺 {method}"
    helper = texts["FormTemplateJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"

    text = texts["FormTemplateText.cs"]
    copy = _zh_copy(text)
    for anchor in (
        "CONFLICT [", "INVALID ", "缺模板：形态 ", "缺样例：形态 ", "缺样例：模板 ",
        "已加载：templates=", "templates registry_digest=", "target_formats=",
        "form_check: passed=", "can_build: verdict=", "export: passed=",
        "markdown 字数=", "manifest_sha256=", "样例验证通过：", "样例验证不通过（issues=",
        "样例导出成功：文件+manifest 已落盘（expected_matches=",
        "样例订单已存在（already，幂等，未覆盖）：", "已打开样例订单：",
        "已以此形态开一单：", "模板只读未改（可点「打开订单列表」查看/继续）",
    ):
        assert anchor in text or anchor in copy, f"FormTemplateText 缺旧文案锚点 {anchor}"


def test_formtemplate_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    text = _read(DOMAIN / "FormTemplateText.cs")
    for handler in (
        "OnBack", "OnRefresh", "OnTemplateSelected", "OnTemplateKeyDown",
        "OnSampleSelected", "OnSampleKeyDown", "OnShowTemplate",
        "OnStartFromTemplate", "OnOpenOrders", "OnOpenSample", "OnVerifySample", "OnExportSample",
    ):
        assert handler in xaml, f"FormTemplatePage.xaml 缺事件 {handler}"
        assert handler in page, f"FormTemplatePage 缺处理器 {handler}"
    assert "OnShowSample" in page, "FormTemplatePage 缺处理器 OnShowSample"
    for control in (
        "TemplateList", "SampleList", "TemplateDetailText", "SampleDetailText",
        "StatusText", "DigestText", "ErrorText", "IssueList", "MissingText",
        "ConfirmCheck", "StartButton", "OpenSampleButton", "VerifyButton", "ExportButton",
        "RefreshButton", "TemplateShowButton", "OrdersButton",
    ):
        assert control in xaml, f"FormTemplatePage.xaml 缺控件 {control}"

    combined = page + "\n" + xaml + "\n" + text + "\n" + _zh_copy(page, text)
    for anchor in (
        "ConfirmCheck", "AutomationProperties", "LiveSetting", "读屏", "不只颜色",
        "NF-FT-015", "以此形态开一单", "AccessKey",
        "读取模板注册表失败（见错误与修复）", "读取样例注册表失败（见错误与修复）",
        "读取模板详情失败", "读取样例详情失败",
        "开单失败（见错误与修复；不会留下半成品订单）",
        "打开样例失败（不覆盖内容不同的旧单；不改样例）",
        "样例验证失败（见错误与修复）", "导出样例失败（不假报成功；见错误与修复）",
        "模板详情已加载：", "样例详情已加载：",
        "正在验证样例（只读：真实 order-check + can-build + 临时 export 比对 expected）…",
        "正在导出样例 ", "需确认：", "我确认写入",
        "请先选择一个模板（CONFLICT/INVALID/缺模板行不可起手）",
        "请先选择一个样例（CONFLICT/INVALID 行不可用）",
        "(未就绪)", "template_digest=", "registry_digest=", "sample_digest=",
        "form_check: passed=", "can_build: verdict=", "export: passed=",
        "manifest_sha256=", "source=", "CONFLICT [", "INVALID ",
        "缺模板：形态 ", "缺样例：形态 ", "缺样例：模板 ",
        "已以此形态开一单：", "样例订单已存在（already，幂等，未覆盖）：", "已打开样例订单：",
        "样例验证通过：", "样例导出成功：",
    ):
        assert anchor in combined, f"FormTemplatePage 缺旧文案/行为锚点 {anchor}"


def test_formtemplate_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "FormTemplateViewTests.Run(Check)" in program
    tests = _read(TESTS / "FormTemplateViewTests.cs")
    for needle in (
        "FormTemplateParser.TemplateRegistry", "FormTemplateParser.SampleRegistry",
        "FormTemplateParser.TemplateShow", "FormTemplateParser.SampleShow",
        "FormTemplateParser.TemplateStart", "FormTemplateParser.SampleOpen",
        "FormTemplateParser.SampleVerify", "FormTemplateParser.SampleExport",
        "FormTemplateText.TemplateLine", "FormTemplateText.SampleLine",
        "FormTemplateText.TemplateDetail", "FormTemplateText.SampleDetail",
        "FormTemplateText.VerifyDetail", "FormTemplateText.ExportDetail",
        "FormTemplateText.RegistryDigestLine", "FormTemplateText.SelectExportFormat",
    ):
        assert needle in tests, f"FormTemplateViewTests 未覆盖 {needle}"


def test_formtemplate_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    domain = _read(DOMAIN / "FormTemplateText.cs")
    page_keys = set(UX_REF.findall(page))
    core_keys = set(CORE_UX_REF.findall(domain))
    assert len(page_keys) >= 27, f"FormTemplatePage UxText key 数量异常: {len(page_keys)}"
    assert len(core_keys) >= 26, f"Domain/FormTemplates CoreUxText key 数量异常: {len(core_keys)}"
    for key in sorted(page_keys | core_keys):
        assert key in zh and key in en, f"FormTemplate 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"FormTemplate 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_FormTemplate_ServiceNotReadyFormat"' in page
    assert 'UxText.Get("UxCode_FormTemplate_RootSourceSuffix")' in page
    assert 'UxText.Format("UxCode_FormTemplate_ConfirmRequiredFormat"' in page
    assert 'UxText.Get("UxCode_FormTemplate_StartOrderWhat")' in page
    assert 'CoreUxText.Format("UxCode_FormTemplate_ConflictLineFormat"' in domain
    assert 'CoreUxText.Format("UxCode_FormTemplate_TemplateDetailHeaderFormat"' in domain
    assert 'CoreUxText.Get("UxCode_FormTemplate_VerifyPassedWord")' in domain
    assert "缺模板：形态 " not in domain and "样例导出成功：" not in domain
    assert "形态模板服务未就绪" not in page and "缺样例：形态 " not in domain
