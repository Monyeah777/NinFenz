"""A-02：MappingPage 接入 typed MappingPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. MappingPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / ToJsonString / JsonElement / JsonDocument）。
2. 读/展示/写入路径全部经 Domain/Mapping 的 typed view model/parser/text。
3. Domain/Mapping 不依赖 UI；唯一 JSON 节点持有/传递边界是 MappingPayloads.cs（既有
   MappingService.Validate/Save/Archive/OrderView 需要 JsonObject 入参），其余文件只用
   JsonElement/JsonSerializer。
4. XAML 控件名/事件/旧文案锚点保持不变，V6-28 静态锚点仍在，core 测试接线存在。
5. MappingService 的 9 个调用仍由 VM 原样转发（List/Show/Validate/Save/Preview/Apply/Archive/OrderView）。
6. 旧页局部 Truth 是严格 JSON true（不同于 PageUi.Truth 接受字符串 "true"），由中文文案案例锁定。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Mapping"
PAGE = SRC / "NFStudio.App" / "Pages" / "MappingPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "MappingPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "MappingService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')

DOMAIN_FILES = (
    "MappingViews.cs",
    "MappingJson.cs",
    "MappingParser.cs",
    "MappingText.cs",
    "MappingPageViewModel.cs",
    "MappingPayloads.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack / 展开 CoreOps；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()

def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """I-02 H2：旧中文锚点改从 zh-CN resw 读回（格式模板的转义花括号还原为字面花括号）。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Mapping 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_mapping_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Mapping typed 领域文件 {name}"


def test_mapping_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"MappingPage.xaml.cs 仍含 {forbidden}"
    assert "JsonDocument" not in page and "JsonElement" not in page
    assert "Newtonsoft" not in page
    assert "Truth(" not in page
    assert "PageUi.S(" not in page and "PageUi.Truth(" not in page
    assert ".ToJsonString(" not in page
    assert ".Payload" not in page
    assert '["' not in page
    assert "using System.Text.Json" not in page


def test_mapping_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Mapping;",
        "MappingPageViewModel", "MappingIssueView", "MappingDraftPayload", "MappingOrderPayload",
        "MappingCall<MappingPreviewView>", "MappingText.", "_vm", "call.Value", "call.Response",
        "call.Issues", "call.HasResult",
        "MappingText.ListRow(", "MappingText.ListStatus(", "MappingText.IssueLine(",
        "MappingText.ShowDetail(", "MappingText.ShowDigest(", "MappingText.NotFound(",
        "MappingText.ValidateDigest(", "MappingText.ValidateStatus(", "MappingText.SaveDigest(",
        "MappingText.PreviewDigest(", "MappingText.PreviewOutput(", "MappingText.PreviewStatus(",
        "MappingText.ArchiveDigest(", "MappingText.ArchiveOrderText(",
        "MappingText.OrderViewOutput(", "MappingText.OrderViewStatus(",
    ):
        assert needle in page, f"MappingPage 未接 typed view model：{needle}"

    for call in (
        "_vm.List()",
        "_vm.Show(id, IntOf(MappingVersionBox.Text))",
        "_vm.Validate(draft)",
        "_vm.Save(draft, ConfirmCheck.IsChecked == true)",
        "_vm.Preview(DataTextBox.Text, Comp(FormatBox), SourceName(), SelectedMappingId(),",
        "_vm.Apply(DataTextBox.Text, Comp(FormatBox), SourceName(), SlotBox.Text.Trim(),",
        "_vm.Archive(order, SelectedMappingId(), IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(),",
        "_vm.OrderView(order)",
    ):
        assert call in page, f"MappingPage 未走 typed view model 调用：{call}"

    vm = _read(DOMAIN / "MappingPageViewModel.cs")
    assert "public MappingCall<" in vm and "CoreResponse" in vm and "MappingService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    assert "System.Text.Json" not in vm and "JsonObject" not in vm and "JsonArray" not in vm
    assert "IReadOnlyList<MappingIssueView> Issues" in vm and "HasResult" in vm
    for method in (
        "public MappingCall<MappingListView> List()",
        "public MappingCall<MappingShowView> Show(string id, int? version)",
        "public MappingCall<MappingValidateView> Validate(MappingDraftPayload draft)",
        "public MappingCall<MappingSaveView> Save(MappingDraftPayload draft, bool confirm)",
        "public MappingCall<MappingPreviewView> Preview(",
        "public MappingCall<MappingPreviewView> Apply(",
        "public MappingCall<MappingArchiveView> Archive(MappingOrderPayload order,",
        "public MappingCall<MappingOrderView> OrderView(MappingOrderPayload order)",
    ):
        assert method in vm, f"MappingPageViewModel 缺方法 {method}"
    for service_call in (
        "_service.List()",
        "_service.Show(id, version)",
        "_service.Validate(draft.Value)",
        "_service.Save(draft.Value, confirm)",
        "_service.Preview(text, format, sourceName, mappingId, mappingVersion, slot, null, null, defaultMappingId, defaultMappingVersion)",
        "_service.Apply(text, format, sourceName, slot, mappingId, mappingVersion, null, null, defaultMappingId, defaultMappingVersion, confirm)",
        "_service.Archive(order.Value, mappingId, mappingVersion, slot, datasetId, null, confirm, null, null)",
        "_service.OrderView(order.Value)",
    ):
        assert service_call in vm, f"MappingPageViewModel 未原样转发 MappingService：{service_call}"
    for parser_call in (
        "MappingParser.List(response)", "MappingParser.Show(response)", "MappingParser.Validate(response)",
        "MappingParser.Save(response)", "MappingParser.Preview(response)", "MappingParser.Archive(response)",
        "MappingParser.OrderView(response)",
    ):
        assert parser_call in vm, f"MappingPageViewModel 未经 parser：{parser_call}"
    assert "MappingParser.Issues(response)" in vm
    assert "Root => _service.Root" in vm


def test_mapping_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        if name == "MappingPayloads.cs":
            # 唯一写请求边界：MappingService.Validate/Save/Archive/OrderView 既有签名要求 JsonObject 入参，服务不在 A-02 可改面。
            assert "System.Text.Json.Nodes" in text, name
            assert "JsonObject" in text and "JsonNode" in text and "MappingDraftPayload" in text and "MappingOrderPayload" in text, name
            assert "new JsonObject" not in text, "边界只原样持有请求对象，不构造/改写业务 JSON"
            assert "JsonArray" not in text and "JsonValue" not in text, name
            assert "JsonNode.Parse" in text and "out string error" in text, name
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 仍含旧 JSON 节点类型 {forbidden}"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"

    views = texts["MappingViews.cs"]
    for name in (
        "MappingIssueView", "MappingColumnView", "MappingVersionView", "MappingListRowView",
        "MappingListView", "MappingShowView", "MappingValidateView", "MappingSaveView",
        "MappingPreviewView", "MappingArchiveView", "MappingOrderView", "MappingOrderEntryView",
    ):
        assert name in views, f"MappingViews 缺 typed view {name}"
    for anchor in ("Found", "MappingJson", "AvailableIds", "HasExtrasIgnoredArray", "UpdatedOrderJson",
                   "HasColumnsArray", "HasSlotsWithoutMapping", "SlotsWithoutMapping", "VersionCount"):
        assert anchor in views, f"MappingViews 缺语义锚点 {anchor}"

    parser = texts["MappingParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in (
        "public static MappingListView? List(CoreResponse response)",
        "public static MappingShowView? Show(CoreResponse response)",
        "public static MappingValidateView? Validate(CoreResponse response)",
        "public static MappingSaveView? Save(CoreResponse response)",
        "public static MappingPreviewView? Preview(CoreResponse response)",
        "public static MappingArchiveView? Archive(CoreResponse response)",
        "public static MappingOrderView? OrderView(CoreResponse response)",
        "public static List<MappingIssueView> Issues(CoreResponse response)",
        "private static List<MappingIssueView> ParseIssues(",
        "private static MappingListRowView ParseListRow(",
        "private static MappingColumnView ParseColumn(",
        "private static MappingVersionView ParseVersion(",
    ):
        assert method in parser, f"MappingParser 缺 {method}"
    for anchor in (
        "MappingJson.Root", "MappingJson.ObjectItems", "MappingJson.Compact", "MappingJson.Serialized",
        "MappingJson.Pretty", "MappingJson.Truth", "MappingJson.IsArray", "MappingJson.ArrayCount",
        "mapping_columns", "source_column", "target_column", "suggestion", "available_ids",
        "extras_ignored", "slots_without_mapping", "legacy_without_mapping", "default_mapping",
        "if (!response.Ok) return null",
    ):
        assert anchor in parser, f"MappingParser 缺语义锚点 {anchor}"

    helper = texts["MappingJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S/ToJsonString 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.True" in helper, "旧局部 Truth 的严格 JSON true 语义丢失"
    assert "JsonValueKind.String" in helper and "GetString" in helper, "字符串原文语义丢失"
    assert "ValueKind == JsonValueKind.Array" in helper and "EnumerateArray" in helper, "数组语义丢失"
    assert "WriteIndented = true" in helper and "Pretty(" in helper, "归档回写 WriteIndented 语义缺失"
    assert "Clone(" in helper, "ObjectItems 需 Clone 子元素"

    text = texts["MappingText.cs"] + "\n" + _zh_copy(texts["MappingText.cs"])
    for anchor in (
        "ShortDigest(" , "…",
        " · contract=", " · format=", " · extra=", " · columns=", " · digest=", " · versions=",
        "映射预设列表：count=", "（只读）",
        " [source=", " → target=", " : ", " → 修复：", " · 建议：", ", required",
        "预设 ", " · digest_ok=", "contract=", " · contract_digest=", "format=",
        " · extra_columns=", " · path=", "source→target 表：", "versions: ",
        "未找到预设 ", "；已有=",
        "valid=", "校验映射：", "通过（target 属于契约/required 全映射/唯一）", "未通过，见问题列表",
        "saved=", " · already=", " · mapping_digest=",
        " · mapping_source=", " · overridden=", " · source_header_digest=", " · dataset_digest=", " · rows_digest=",
        "action=", " · ok=", " · mapping=", " · default=", " · rows=", " · dataset_id=", "extras_ignored=",
        "映射结果有效（V6-22 校验通过）", "映射结果无效/错列，见问题列表（不落盘）",
        "archived ", "archive: slot=",
        "order=", " · revision=", " · state=", " · count=", " · legacy_without_mapping=", " · digest_ok=",
        "slots_without_mapping=", "订单档案映射快照复核通过（旧单旧 digest 可复算）", "订单档案复核失败，见问题列表",
    ):
        assert anchor in text, f"MappingText 缺旧文案锚点 {anchor}"
    assert "string.Join(\"\\n\", lines)" in text, "旧多行文案换行语义缺失"
    assert "ToUpperInvariant" not in text and "sha256" not in text.lower(), "文案层不另造 schema/digest 规则"

    payloads = texts["MappingPayloads.cs"] + "\n" + _zh_copy(texts["MappingPayloads.cs"])
    for anchor in (
        "mapping 草稿必须是 JSON object", "mapping JSON 解析失败：",
        "MappingDraftPayload? Parse(string? text, out string error)",
        "MappingOrderPayload? Parse(string raw)",
        "JsonNode.Parse(text ?? \"\")", "JsonNode.Parse(raw) as JsonObject",
    ):
        assert anchor in payloads, f"MappingPayloads 缺旧 ParseDraft/ReadOrder 语义 {anchor}"


def test_mapping_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE)
    page_copy = page + "\n" + _zh_copy(page)
    xaml = _read(XAML)
    for handler in (
        "OnMappingSelected", "OnMappingKeyDown", "OnRefresh", "OnShow", "OnValidate",
        "OnSave", "OnPreview", "OnApply", "OnArchive", "OnOrderView",
    ):
        assert handler in xaml, f"MappingPage.xaml 缺事件 {handler}"
        assert handler in page, f"MappingPage 缺处理器 {handler}"
    for control in (
        "RootText", "StatusText", "ErrorText", "MappingList", "RefreshButton", "ShowButton",
        "MappingIdBox", "MappingVersionBox", "MappingDetailText", "DigestText",
        "MappingJsonBox", "ValidateButton", "SaveButton", "ConfirmCheck",
        "SlotBox", "FormatBox", "SourceNameBox", "DefaultMappingIdBox", "DefaultMappingVersionBox",
        "DataTextBox", "PreviewButton", "ApplyButton", "IssueList", "OutputText",
        "OrderIdBox", "DatasetIdBox", "ArchiveButton", "OrderViewButton", "OrderText",
    ):
        assert control in xaml, f"MappingPage.xaml 缺控件 {control}"
    for anchor in (
        "数据根：", "输入映射服务未就绪：",
        "就绪：刷新列表 → 选预设「查看详情」→ 贴入源数据「预览」看映射表/digest/错列提示 → 勾确认「应用并导入」→ 订单档案归档/复核。",
        "请先选预设或填 mapping id", "已加载预设详情（只读）", "未找到预设",
        "已保存映射预设（旧版本保留可查；改映射要升版本）",
        "保存被拒（缺确认/版本冲突/契约不符等），零副作用",
        "已应用映射并导入数据集；映射快照/digest 已归档到 dataset.input_mapping（改映射不改旧 dataset）",
        "应用失败：未产生成功 dataset（错列/类型错/缺确认等），见问题列表",
        "请先填生产单 id（po_...）",
        "生产单 id 不合法（必须 po_ 开头，不能含 / \\ .）",
        "生产单不存在：", "读取生产单失败：",
        "生产单已被其他窗口或进程修改；归档未写回，请重新加载",
        "归档写回冲突：未覆盖他人的更新",
        "已归档映射快照到生产单 input_mappings（仅 draft；旧单不变）",
        "VirtualKey.Enter", "SR-08", "id.IndexOfAny",
        "source_column", "target_column", "suggestion", "fix",
        "AtomicFile.WriteAllTextIfUnchanged", "Require()", "MappingJsonBox.Text = ",
        "SelectedMappingId", "SourceName", "IntOf", "Comp(FormatBox)",
        "AutomationProperties", "LiveSetting", "读屏", "未跑",
    ):
        assert anchor in page_copy, f"MappingPage 缺旧文案/行为锚点 {anchor}"

    assert xaml.count("AutomationProperties.Name=") >= 12
    assert 'LiveSetting="Polite"' in xaml and 'LiveSetting="Assertive"' in xaml
    assert 'KeyDown="OnMappingKeyDown"' in xaml and 'SelectionChanged="OnMappingSelected"' in xaml
    for click in ("OnRefresh", "OnShow", "OnValidate", "OnSave", "OnPreview", "OnApply", "OnArchive", "OnOrderView"):
        assert f'Click="{click}"' in xaml, f"MappingPage.xaml 缺 Click={click}"

    # V6-28 既有静态契约（test_v6_28_contract.py）仍要求的页面锚点。
    for token in ("MappingList", "MappingJsonBox", "DataTextBox", "IssueList", "OrderText", "ConfirmCheck", "DefaultMappingIdBox"):
        assert token in xaml and token in page, token
    assert "VirtualKey.Enter" in page
    for token in ("source_column", "target_column", "suggestion", "fix"):
        assert token in page, token
    for forbidden in ("sha256", "Sha256", "NF-MAP-", "InputMappingDigest"):
        assert forbidden not in page, f"MappingPage 不应另造 schema/digest 规则：{forbidden}"
    assert "_svc.Mappings" in page and "ServiceGraph.Current" in page
    assert "_svc = e.Parameter as ServiceGraph ?? _svc;" in page


def test_mapping_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "public CoreResponse List(string? contractId = null)",
        "public CoreResponse Show(string id, int? version = null)",
        "public CoreResponse Validate(JsonObject draft, string? contractId = null, string? contractVersion = null)",
        "public CoreResponse Save(JsonObject draft, bool confirm, string? at = null, string? by = null)",
        "public CoreResponse Preview(string text, string format, string sourceName, string? mappingId = null, int? mappingVersion = null,",
        "public CoreResponse Apply(string text, string format, string sourceName, string slot, string? mappingId = null, int? mappingVersion = null,",
        "public CoreResponse Archive(JsonObject order, string mappingId, int? mappingVersion = null, string? slot = null,",
        "public CoreResponse OrderView(JsonObject order) =>",
        "public string Root => _home;",
        "CoreOps.op_mapping_validate", "CoreOps.op_mapping_list", "CoreOps.op_mapping_show",
        "CoreOps.op_mapping_preview", "CoreOps.op_mapping_order_view",
        "CoreOps.op_mapping_save", "CoreOps.op_mapping_apply", "CoreOps.op_mapping_archive",
    ):
        assert needle in svc, f"MappingService 契约不应被本任务改动：{needle}"


def test_mapping_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "MappingViewTests.Run(Check)" in program
    tests = _read(TESTS / "MappingViewTests.cs")
    for needle in (
        "using NFStudio.App.Core.Domain.Mapping;",
        "MappingParser.List(Resp(ListJson))", "MappingParser.Show(Resp(ShowJson))",
        "MappingParser.Validate(Resp(ValidateJson))", "MappingParser.Save(Resp(SaveJson))",
        "MappingParser.Preview(Resp(PreviewJson))", "MappingParser.Archive(Resp(ArchiveJson))",
        "MappingParser.OrderView(Resp(OrderViewJson))", "MappingParser.Issues(",
        "MappingText.ListRow(", "MappingText.ListStatus(", "MappingText.IssueLine(",
        "MappingText.ShowDetail(", "MappingText.ShowDigest(", "MappingText.NotFound(",
        "MappingText.ValidateDigest(", "MappingText.ValidateStatus(", "MappingText.SaveDigest(",
        "MappingText.PreviewDigest(", "MappingText.PreviewOutput(", "MappingText.PreviewStatus(",
        "MappingText.ArchiveDigest(", "MappingText.ArchiveOrderText(",
        "MappingText.OrderViewOutput(", "MappingText.OrderViewStatus(", "MappingText.ShortDigest(",
        "MappingDraftPayload.Parse(", "MappingOrderPayload.Parse(",
        "MappingJson.Truth(El(\"\\\"true\\\"\"))", "MappingJson.Pretty(parent)",
        "MappingPageViewModel", "MappingCall<MappingListView>", "HasResult",
        "strict local Truth", "WriteIndented",
    ):
        assert needle in tests, f"MappingViewTests 未覆盖 {needle}"
