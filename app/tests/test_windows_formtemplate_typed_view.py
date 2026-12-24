"""A-02：FormTemplatePage 接入 typed FormTemplatePageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁三件事：
1. FormTemplatePage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/操作路径全部经 Domain/FormTemplates 的 typed view model（注册表/详情/起手/打开/验证/导出）。
3. XAML 控件名/事件/旧文案锚点保持不变，core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "FormTemplates"
PAGE = SRC / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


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
    for anchor in (
        "CONFLICT [", "INVALID ", "缺模板：形态 ", "缺样例：形态 ", "缺样例：模板 ",
        "已加载：templates=", "templates registry_digest=", "target_formats=",
        "form_check: passed=", "can_build: verdict=", "export: passed=",
        "markdown 字数=", "manifest_sha256=", "样例验证通过：", "样例验证不通过（issues=",
        "样例导出成功：文件+manifest 已落盘（expected_matches=",
        "样例订单已存在（already，幂等，未覆盖）：", "已打开样例订单：",
        "已以此形态开一单：", "模板只读未改（可点「打开订单列表」查看/继续）",
    ):
        assert anchor in text, f"FormTemplateText 缺旧文案锚点 {anchor}"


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

    combined = page + "\n" + xaml + "\n" + text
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
