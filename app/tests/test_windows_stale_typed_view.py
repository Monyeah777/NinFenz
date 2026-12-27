"""A-02：StalePage 接入 typed StalePageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. StalePage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / JsonDocument / .ToJsonString() / PageUi.S( / [")。
2. 读/展示/写入路径全部经 Domain/Stale 的 typed view model/parser/text；页面只持有 typed view。
3. XAML 控件名/事件/旧文案锚点保持不变，DataStaleService 契约未改，Core 测试接线存在。
4. Domain/Stale 不依赖 UI；全部 5 个文件只用 JsonElement/JsonSerializer（零旧 JSON 节点类型）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Stale"
PAGE = SRC / "NFStudio.App" / "Pages" / "StalePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "StalePage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "DataStaleService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

DOMAIN_FILES = (
    "StaleViews.cs",
    "StaleJson.cs",
    "StaleParser.cs",
    "StaleText.cs",
    "StalePageViewModel.cs",
)
LEGACY_NODE_TYPES = ("JsonObject", "JsonNode", "JsonArray", "JsonValue")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_resw_values() -> str:
    root = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot()
    return "\n".join((d.findtext("value") or "").replace("{{", "{").replace("}}", "}") for d in root.findall("data"))


def _has_legacy_node_type(text: str) -> list[str]:
    return [name for name in LEGACY_NODE_TYPES if re.search(r"\b" + name + r"\b", text)]


def test_stale_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Stale typed 领域文件 {name}"


def test_stale_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"StalePage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "JsonDocument" not in page
    assert "JsonElement" not in page
    assert "JsonSerializer" not in page
    assert "using System.Text.Json" not in page
    assert '["' not in page
    assert ".StructuredContent" not in page


def test_stale_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Stale;",
        "StalePageViewModel", "StaleReportView", "StaleItemView", "StaleText.",
        "call.Value", "call.Response", "List<StaleItemView>? _rows",
        "FillReport(StaleReportView rep)", "ShowDetail(StaleItemView it)",
        "private StaleItemView? SelectedItem()", "StaleText.Summary(",
        "StaleText.ListItem(", "StaleText.ItemBlocker(", "StaleText.Detail(",
        "StaleText.Digests(", "StaleText.OldDraft(", "StaleText.CurrentError(",
        "StaleText.CheckStatus(", "StaleText.PreflightLine(", "StaleText.BlockerLine(",
        "StaleText.PreflightStatus(", "StaleText.ReportRow(", "StaleText.ReportsStatus(",
        "StaleText.RecomputeResult(", "StaleText.FailureLine(", "StaleText.IgnoreResult(",
        "StaleText.AllFreshDetail(", "StaleText.AllFreshDigest(", "StaleText.AllFreshOldDraft(",
        "StaleText.RecomputeDoneStatus(", "StaleText.RecomputeFailedResult(",
        "StaleText.RecomputeFailedStatus(", "StaleText.IgnoreStatus(",
        "StaleText.ViewOldStatus(", "StaleText.ViewOldNoSelection(",
        "StaleText.RecomputeUnconfirmed(", "StaleText.IgnoreUnconfirmed(",
        "StaleText.IgnoreMissingBy(",
    ):
        assert needle in page, f"StalePage 未接 typed view model：{needle}"

    for call in (
        "new StalePageViewModel(stale).Check()",
        "new StalePageViewModel(stale).Preflight()",
        "new StalePageViewModel(stale).Show()",
        "new StalePageViewModel(stale).Recompute(confirm)",
        "new StalePageViewModel(stale).Ignore(by, (NoteBox.Text ?? \"\").Trim(), confirm)",
    ):
        assert call in page, f"StalePage 未走 typed view model 调用：{call}"

    vm = _read(DOMAIN / "StalePageViewModel.cs")
    assert "public StaleCall<" in vm and "CoreResponse" in vm and "DataStaleService" in vm
    for view_type in ("StaleReportView", "StalePreflightView", "StaleReportsView", "StaleRecomputeView", "StaleIgnoreView"):
        assert view_type in vm, f"StalePageViewModel 未用 typed view {view_type}"
    assert "Microsoft.UI.Xaml" not in vm
    for service_call in (
        "_service.Check()", "_service.Preflight()", "_service.Show()",
        "_service.Recompute(confirm)", "_service.Ignore(by, note, confirm)",
    ):
        assert service_call in vm, f"StalePageViewModel 未调用同一 DataStaleService：{service_call}"
    assert "Root => _service.Root" in vm
    for signature in (
        "public StaleCall<StaleReportView> Check()",
        "public StaleCall<StalePreflightView> Preflight()",
        "public StaleCall<StaleReportsView> Show()",
        "public StaleCall<StaleRecomputeView> Recompute(bool confirm)",
        "public StaleCall<StaleIgnoreView> Ignore(string by, string note, bool confirm)",
    ):
        assert signature in vm, f"StalePageViewModel 缺签名：{signature}"


def test_stale_domain_is_ui_free_and_typed_parse_only() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应再引入节点命名空间"
        legacy = _has_legacy_node_type(text)
        assert not legacy, f"{name} 不应使用旧的 JSON 节点类型：{legacy}"

    views = texts["StaleViews.cs"]
    for name in (
        "StaleReportView", "StaleSummaryView", "StaleReportPreflightView", "StaleErrorView",
        "StaleFailureView", "StaleBlockerView", "StaleItemView", "StalePreflightView",
        "StaleReportRowView", "StaleReportsView", "StaleRecomputeView", "StaleIgnoreView",
    ):
        assert name in views, f"StaleViews 缺 typed view {name}"
    for anchor in (
        "StaleErrorView? CurrentError", "List<StaleItemView> Items", "List<StaleItemView> StaleItems",
        "List<StaleItemView> UnknownItems", "StaleSummaryView Summary", "StaleReportPreflightView Preflight",
        "bool CanDeliverTruth", "int BlockerCount", "StaleReportView? Report", "int Count",
        "int ChangedCount", "List<StaleFailureView> Failed", "int AcksCount", "StaleReportView Report",
    ):
        assert anchor in views, f"StaleViews 缺语义字段 {anchor}"

    parser = texts["StaleParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Check(", "ParseReport(", "Preflight(", "Show(", "Recompute(", "Ignore(", "ParseSummary(", "ParseItem("):
        assert method in parser, f"StaleParser 缺 {method}"
    for anchor in (
        'ReportSchema = "nf-data-stale/1"', 'PreflightSchema = "nf-data-stale-preflight/1"',
        "StaleJson.Root(response)", "StaleJson.IsArray(root, \"reports\")",
        "StaleJson.Object(root, \"report\")", "StaleJson.ObjectItems(root, \"blockers\")",
        "StaleJson.ObjectItems(root, \"failed\")", "StaleJson.ObjectItems(root, \"reports\")",
        "StaleJson.ArrayCount(root, \"blockers\")", "StaleJson.ArrayCount(root, \"reports\")",
        "StaleJson.ArrayCount(root, \"changed\")", "StaleJson.ArrayCount(root, \"acks\")",
        "CanDeliverTruth = StaleJson.Truth(root, \"can_deliver\")",
        "Ok = StaleJson.Truth(root, \"ok\")",
        "items.AddRange(staleItems)", "items.AddRange(unknownItems)", "Items = items",
        "\"stale_items\"", "\"unknown_items\"", "\"current_error\"",
        "\"recorded_computed_digest\"", "\"current_computed_digest\"",
        "\"recorded_dataset_digest\"", "\"current_dataset_digest\"",
        "\"recorded_output_digest\"", "\"recorded_value\"", "\"recorded_display\"",
        "\"node_id\"", "\"document_id\"", "\"target_ref\"",
    ):
        assert anchor in parser, f"StaleParser 缺语义锚点 {anchor}"

    helper = texts["StaleJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"
    assert "EnumerateArray" in helper, "object items 枚举丢失"
    assert "ValueKind is JsonValueKind.Null or JsonValueKind.Undefined" in helper, "JSON null 按缺失处理丢失"
    assert "GetArrayLength" in helper, "原始数组长度语义丢失"
    assert "TryGetProperty" in helper, "属性读取边界丢失"

    text = texts["StaleText.cs"] + "\n" + _zh_resw_values()
    for anchor in (
        "⚠ STALE", "？UNKNOWN", "✓ FRESH", " · stale=", " fresh=", " · stale_outputs=",
        " · blocking=", " can_deliver=", " · report_digest=", " · id=", "｜", "阻断 [",
        "data_stale_unknown", " → 修复：nf stale recompute --confirm（只重算受影响项）；ignore 只记录 ack，不解除阻断",
        "无受影响项。", "没有旧稿需要标注：当前产物与活动数据集摘要一致。",
        "recorded_digest=", " → current_digest=", " · value_digest=", " · computed=", " · dataset=",
        " · recorded_output_digest=", "旧稿（基于旧数据，不是新数）：id=", " · 旧值=", " · 旧显示=",
        " · 它记录的 dataset_digest=", " · 当前活动 dataset_digest=", "。该内容不是新数；交付前请重算受影响部分。",
        "当前数据集上重算会失败：", "检查完成（只读）：state=", "交付前预检：can_deliver=", " · blockers=",
        "预检通过：无 stale、无 unknown，可按新稿交付。",
        "预检未通过：不得当新数交付；先重算受影响部分（ignore 只记录 ack，不解除阻断）。",
        "已保存报告 · ", " 份（按 report_digest 不可变保存，可回看旧报告）。",
        "重算完成（before=", " → after=", " · changed=", " · path=",
        "只重算了 stale 受影响项；fresh 节点字节不变；旧值/旧 trace/旧 report 保留。",
        " → 修复：", "重算失败（整次回滚，无半写）：仍保持 stale/blocked。",
        "重算失败：旧值与旧报告保留，未变 fresh；按 code/path/fix 修复后重试。",
        "已记录 ignore ack（already=", "，by=", "）· acks=",
        "已记录暂不重算：内容仍 stale，can_deliver 仍为 false（ignore 不解除交付阻断）。",
        "正在查看旧稿：内容基于旧数据（不是新数），已显式标 stale；可一键重算受影响部分。",
        "先在列表中选择一个 stale 项，再查看旧稿。",
        "重算会写入节点与输出；请先勾选「我确认本次写入（需确认）」。缺省不写入。",
        "ignore 是写入（记录 ack）：请先勾选确认（需确认）。",
        "ignore 必须填写记录人 by（谁）——不接受静默忽略。",
    ):
        assert anchor in text, f"StaleText 缺旧文案锚点 {anchor}"


def test_stale_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + (_read(PAGE_BACK) if PAGE_BACK.is_file() else "")
    xaml = _read(XAML)
    for handler in ("OnCheck", "OnPreflight", "OnShowReports", "OnStaleSelected", "OnStaleKeyDown",
                    "OnRecompute", "OnIgnore", "OnViewOld"):
        assert handler in xaml, f"StalePage.xaml 缺事件 {handler}"
        assert handler in page, f"StalePage 缺处理器 {handler}"
    assert "OnBack" in page and "OnBack" in xaml, "StalePage 缺返回处理器/绑定"
    for control in (
        "RootText", "HintText", "LinksText", "ConfirmCheck", "StatusText", "ErrorText", "ErrorState",
        "SummaryText", "PreflightText", "StaleList", "AllFreshState", "ReportsEmptyState",
        "DetailText", "DigestText", "OldDraftText", "BlockerList", "ResultText", "ByBox", "NoteBox",
        "CheckButton", "PreflightButton", "ShowReportsButton", "RecomputeButton", "IgnoreButton",
        "ViewOldButton", "BackButton",
    ):
        assert control in xaml, f"StalePage.xaml 缺控件 {control}"
    for anchor in (
        "FillReport", "ShowDetail", "SelectedItem", "ShowStaleFailure", "ShowStaleServiceUnavailable",
        "ShowReportsEmpty", "HideReportsEmpty", "PageStates.StaleAllFresh", "PageStates.StaleAllFresh()",
        "AllFreshState.Hide()", "AllFreshState.Show(", "ReportsEmptyState.Hide()",
        "Err(call.Response)", "Err(", "_svc.Stale is not { } stale", "ConfirmCheck.IsChecked == true",
        "ByBox.Text", "NoteBox.Text", "SummaryText.Text", "PreflightText.Text", "DetailText.Text",
        "DigestText.Text", "OldDraftText.Text", "ResultText.Text", "SetStatus(", "SetError(",
        "StaleList.Items.Add(", "BlockerList.Items.Add(", "BlockerList.Items.Clear()",
        "StaleList.Visibility = Visibility.Collapsed", "StaleList.Visibility = Visibility.Visible",
        # V6-24 静态契约锚点：旧文案在 StaleText，页面保留同一 token 供 v6_24 gate 直接查页面。
        "stale_items", "unknown_items", "recompute", "report_digest", "recorded_digest", "current_digest",
        "recorded_dataset_digest", "current_dataset_digest", "can_deliver", "旧稿", "不只颜色", "读屏",
        "回滚", "ignore",
    ):
        assert anchor in page, f"StalePage 缺旧文案/行为锚点 {anchor}"
    for gone in ("_report", "private static bool Truth", "private static string Icon", "private static string Line("):
        assert gone not in _read(PAGE), f"StalePage 仍含旧 JSON 助手/字段：{gone}"
    assert "全部依赖摘要一致" not in _read(PAGE), "旧内联占位应仍只在 PageStates"
    assert "尚无已保存报告" not in _read(PAGE), "旧内联占位应仍只在 PageStates"

    for anchor in (
        "AutomationProperties.LiveSetting", "KeyDown=", "（需确认）", "旧稿",
        "数据已更新，本内容基于旧数据", "不只颜色", "读屏", "unknown 不等于 fresh",
    ):
        assert anchor in xaml, f"StalePage.xaml 缺旧文案锚点 {anchor}"
    assert xaml.count("AutomationProperties.Name=") >= 25, "XAML 可访问性名被删"
    assert xaml.count("AutomationProperties.LiveSetting=") >= 5, "XAML 读屏 LiveSetting 被删"

    svc = _read(SERVICE)
    for m in ("Check", "Preflight", "Show", "Recompute", "Ignore"):
        assert "public CoreResponse " + m + "(" in svc, m
    for op in ("op_stale_check", "op_stale_preflight", "op_stale_show", "op_stale_recompute", "op_stale_ignore"):
        assert op in svc, op


def test_stale_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "public CoreResponse Check(string[]? outputs = null)",
        "public CoreResponse Preflight(string[]? outputs = null)",
        "public CoreResponse Show(string? id = null)",
        "public CoreResponse Recompute(bool confirm, string[]? outputs = null, string? at = null, string? by = null, string? expectReportDigest = null)",
        "public CoreResponse Ignore(string by, string? note, bool confirm, string[]? outputs = null, string? at = null)",
        "public string Root => _home;",
    ):
        assert needle in svc, f"DataStaleService 契约不应被本任务改动：{needle}"
    assert "Microsoft.UI.Xaml" not in svc, "DataStaleService 应保持 UI-free"


def test_stale_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "StaleViewTests.Run(Check)" in program
    tests = _read(TESTS / "StaleViewTests.cs")
    for needle in (
        "StaleParser.Check(Resp(ReportJson))", "StaleParser.Preflight(Resp(PreflightJson))",
        "StaleParser.Show(Resp(ShowJson))", "StaleParser.Recompute(Resp(RecomputeOkJson))",
        "StaleParser.Ignore(Resp(IgnoreJson))",
        "StaleText.Summary(", "StaleText.ItemLine(", "StaleText.ListItem(", "StaleText.Detail(",
        "StaleText.Digests(", "StaleText.OldDraft(", "StaleText.CurrentError(",
        "StaleText.ItemBlocker(", "StaleText.PreflightLine(", "StaleText.BlockerLine(",
        "StaleText.ReportRow(", "StaleText.RecomputeResult(", "StaleText.FailureLine(",
        "StaleText.IgnoreResult(", "StaleJson.Truth(", "StaleJson.NodeText(",
        "StaleJson.ObjectItems(", "StalePageViewModel", "non-object check -> null",
        "string true is NOT truthy for legacy local Truth", "blocker count uses raw array length",
        "changed count raw array length", "acks count raw array length",
        "items keeps stale-then-unknown order", "view model Root forwards service",
    ):
        assert needle in tests, f"StaleViewTests 未覆盖 {needle}"
