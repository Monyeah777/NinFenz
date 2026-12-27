"""A-02：AiLedgerPage 接入 typed AiLedgerPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. AiLedgerPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue /
   GetValue< / JsonDocument / JsonElement / JsonSerializer / .ToJsonString() / .StructuredContent / PageUi.S( / [）。
2. append/history/trace/verify/export 五条路径全部经 Domain/AiLedger 的 typed view model/parser/text；页面只持有 typed view。
3. XAML 控件名/事件/旧文案锚点保持不变，AiLedgerService 契约未改，Core 测试接线存在。
4. Domain/AiLedger 不依赖 UI；五个文件只用 JsonElement/JsonSerializer（零旧 JSON 节点类型、零 GetValue<）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "AiLedger"
PAGE = SRC / "NFStudio.App" / "Pages" / "AiLedgerPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "AiLedgerPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "AiLedgerService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')

DOMAIN_FILES = (
    "AiLedgerViews.cs",
    "AiLedgerJson.cs",
    "AiLedgerParser.cs",
    "AiLedgerText.cs",
    "AiLedgerPageViewModel.cs",
)
LEGACY_NODE_TYPES = ("JsonObject", "JsonNode", "JsonArray", "JsonValue")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack / 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(*sources: str) -> str:
    """I-02：页面/Domain 经 UxText/CoreUxText 引用的 zh-CN 文案；旧中文锚点从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 AiLedger 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def _has_legacy_node_type(text: str) -> list[str]:
    return [name for name in LEGACY_NODE_TYPES if re.search(r"\b" + name + r"\b", text)]


def test_ailedger_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 AiLedger typed 领域文件 {name}"


def test_ailedger_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"AiLedgerPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page, "AiLedgerPage 仍调用旧 Truth"
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "JsonDocument" not in page
    assert "JsonElement" not in page
    assert "JsonSerializer" not in page
    assert "using System.Text.Json" not in page
    assert '["' not in page
    assert ".StructuredContent" not in page
    assert ".Payload" not in page
    assert "private static string RecordLine" not in page
    assert "_svc.AiLedger.Append(" not in page
    assert "_svc.AiLedger.History(" not in page
    assert "_svc.AiLedger.Trace(" not in page
    assert "_svc.AiLedger.Verify(" not in page
    assert "_svc.AiLedger.Export(" not in page


def test_ailedger_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.AiLedger;",
        "AiLedgerPageViewModel", "AiLedgerRecordView", "AiLedgerText.",
        "call.Value", "call.Response", "List<AiLedgerRecordView> _records",
        "private readonly List<AiLedgerRecordView> _records = new();",
        "new AiLedgerPageViewModel(ledger).Append(SourceKindBox.Text ?? \"\", SourceIdBox.Text ?? \"\", AppendConfirmCheck.IsChecked == true, AppendReasonBox.Text ?? \"\");",
        "new AiLedgerPageViewModel(ledger).History(ObjectBox.Text ?? \"\", KindBox.Text ?? \"\", IdBox.Text ?? \"\", PathBox.Text ?? \"\",",
        "new AiLedgerPageViewModel(ledger).Trace(RecordIdBox.Text ?? \"\", ObjectBox.Text ?? \"\", KindBox.Text ?? \"\", IdBox.Text ?? \"\",",
        "new AiLedgerPageViewModel(ledger).Verify();",
        "new AiLedgerPageViewModel(ledger).Export(FormatBox.Text ?? \"\", OutPathBox.Text ?? \"\", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? \"\",",
        "AiLedgerText.Append(call.Value)", "AiLedgerText.History(c)", "AiLedgerText.HistoryRow(o)",
        "AiLedgerText.RecordLine(_records[i])", "AiLedgerText.Trace(call.Value)",
        "AiLedgerText.Verify(call.Value)", "AiLedgerText.Export(call.Value)",
        "if (!call.Response.Ok)", "Err(call.Response)", "ShowError(call.Response)",
        "RecordIdBox.Text = _records[i].Id;",
        "ClearErrors();", "AutomationProperties.SetName(HistoryText, HistoryText.Text);",
        "AutomationProperties.SetName(TraceText, TraceText.Text);",
        "AutomationProperties.SetName(VerifyText, VerifyText.Text);",
        "AutomationProperties.SetName(ExportText, ExportText.Text);",
        "AutomationProperties.SetName(AppendResultText, AppendResultText.Text);",
    ):
        assert needle in page, f"AiLedgerPage 未接 typed view model：{needle}"
    assert page.count("_svc.AiLedger is not { } ledger") == 5, "五个服务 handler 都应经 _svc.AiLedger + VM"
    assert "_svc.AiLedger?.Root" in page, "OnNavigatedTo 仍显示原数据根"

    vm = _read(DOMAIN / "AiLedgerPageViewModel.cs")
    assert "public sealed class AiLedgerCall<T> where T : class" in vm
    assert "public T Value { get; }" in vm and "public CoreResponse Response { get; }" in vm
    assert "AiLedgerService" in vm and "Microsoft.UI.Xaml" not in vm
    assert "public string Root => _service.Root" in vm
    for service_call in (
        "_service.Append(sourceKind, sourceId, confirm, reason)",
        "_service.History(objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)",
        "_service.Trace(recordId, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)",
        "_service.Verify()",
        "_service.Export(format, outPath, confirm, reason, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)",
    ):
        assert service_call in vm, f"AiLedgerPageViewModel 未原样转发 AiLedgerService：{service_call}"
    for signature in (
        "public AiLedgerCall<AiLedgerAppendView> Append(string sourceKind, string sourceId, bool confirm, string reason)",
        "public AiLedgerCall<AiLedgerHistoryView> History(string objectRef, string kind, string id, string path, string pathPrefix,",
        "public AiLedgerCall<AiLedgerTraceView> Trace(string recordId, string objectRef, string kind, string id, string path,",
        "public AiLedgerCall<AiLedgerVerifyView> Verify()",
        "public AiLedgerCall<AiLedgerExportView> Export(string format, string outPath, bool confirm, string reason, string objectRef,",
        "AiLedgerParser.Append(response)", "AiLedgerParser.History(response)", "AiLedgerParser.Trace(response)",
        "AiLedgerParser.Verify(response)", "AiLedgerParser.Export(response)",
    ):
        assert signature in vm, f"AiLedgerPageViewModel 缺签名/解析：{signature}"
    for parser_ref in ("AiLedgerParser.Append(response)", "AiLedgerParser.History(response)", "AiLedgerParser.Trace(response)",
                       "AiLedgerParser.Verify(response)", "AiLedgerParser.Export(response)"):
        assert vm.count(parser_ref) == 1, f"AiLedgerPageViewModel 每个 parser 入口只接一次：{parser_ref}"


def test_ailedger_domain_is_ui_free_and_typed_parse_only() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "Windows.System" not in text, f"{name} 不应依赖 Windows.System"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应回接页面命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应再引入节点命名空间"
        legacy = _has_legacy_node_type(text)
        assert not legacy, f"{name} 不应使用旧的 JSON 节点类型：{legacy}"

    views = texts["AiLedgerViews.cs"]
    for name in (
        "AiLedgerSubjectView", "AiLedgerProviderRefView", "AiLedgerUsageView", "AiLedgerAcceptanceView",
        "AiLedgerSourceView", "AiLedgerRecordView", "AiLedgerHistoryView", "AiLedgerAppendView",
        "AiLedgerLedgerView", "AiLedgerSubjectLiveView", "AiLedgerTaskView", "AiLedgerContextView",
        "AiLedgerProviderCardView", "AiLedgerTraceItemView", "AiLedgerTraceView", "AiLedgerIssueView",
        "AiLedgerVerifyView", "AiLedgerExportView",
    ):
        assert name in views, f"AiLedgerViews 缺 typed view {name}"
    for anchor in (
        "public sealed class AiLedgerRecordView", "List<AiLedgerRecordView> Records",
        "AiLedgerRecordView? Record", "bool AddedTruth", "bool AlreadyTruth",
        "string Selection", "string ActionIds", "string Filters", "string RecordDigests",
        "string RecomputedLedgerDigest", "string VerifyDigest", "string ExportDigest",
        "string FileSha256", "string ManifestFile", "string Proof", "string MatchesDigestAfter",
        "string CandidateRaw", "string ActionRaw", "string AcceptanceRaw", "List<AiLedgerTraceItemView> Items",
        "List<AiLedgerIssueView> Issues", "AiLedgerRecordView Record",
    ):
        assert anchor in views, f"AiLedgerViews 缺语义字段 {anchor}"

    helper = texts["AiLedgerJson.cs"]
    assert "using System.Text.Json;" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S/ ToJsonString 的紧凑 JSON 文本转换"
    assert "ValueKind == JsonValueKind.True" in helper and "ValueKind == JsonValueKind.String" in helper
    assert "StringComparison.OrdinalIgnoreCase" in helper, "旧 PageUi.Truth 字符串 true 大小写不敏感语义丢失"
    assert "EnumerateArray" in helper, "数组枚举丢失"
    assert "TryGetProperty" in helper, "属性读取边界丢失"
    assert "ValueKind is JsonValueKind.Null or JsonValueKind.Undefined" in helper, "JSON null 按缺失处理丢失"
    for helper_method in ("Root(", "NodeText(", "Property(", "Object(", "Read(", "Truth(", "ObjectItems(",
                          "CompactOr(", "ArrayText("):
        assert helper_method in helper, f"AiLedgerJson 缺 helper {helper_method}"

    parser = texts["AiLedgerParser.cs"]
    assert "using System.Text.Json;" in parser and "JsonElement" in parser
    for method in ("public static AiLedgerHistoryView History(CoreResponse response)",
                   "public static AiLedgerAppendView Append(CoreResponse response)",
                   "public static AiLedgerTraceView Trace(CoreResponse response)",
                   "public static AiLedgerVerifyView Verify(CoreResponse response)",
                   "public static AiLedgerExportView Export(CoreResponse response)",
                   "ParseRecord(", "ParseSubject(", "ParseProviderRef(", "ParseUsage(", "ParseAcceptance(",
                   "ParseSource(", "ParseTraceItem(", "ParseLedger(", "ParseSubjectLive(", "ParseTask(",
                   "ParseContext(", "ParseProviderCard("):
        assert method in parser, f"AiLedgerParser 缺 {method}"
    for anchor in (
        "AiLedgerJson.Root(response)", 'ObjectItems(c, "records")', 'ObjectItems(c, "items")',
        'ObjectItems(c, "issues")', 'Truth(c, "added")', 'Truth(c, "already")',
        'CompactOr(c, "selection", "{}")', 'CompactOr(c, "filters", "{}")',
        'CompactOr(c, "record_digests", "[]")', 'CompactOr(it, "candidate", "-")',
        'CompactOr(it, "action", "-")', 'CompactOr(it, "acceptance", "-")',
        'ArrayText(o, "action_ids")', 'Object(it, "record") is { } record',
        '"recomputed_ledger_digest"', '"recomputed_head_digest"', '"verify_digest"',
        '"manifest_file"', '"file_sha256"', '"export_digest"', '"manifest_digest"',
        '"ledger_seq"', '"prompt_version"', '"context_manifest_id"', '"digest_before"', '"digest_after"',
        '"card_id"', '"card_digest"', '"prompt_tokens"', '"completion_tokens"', '"total_tokens"',
        '"accepted_by"', '"accepted_at"', '"acceptance_digest"', '"record_id"', '"trace_digest"',
        '"subject_live"', '"matches_digest_after"', '"task_id"', '"task_digest"', '"actual_digest"',
        '"call_id"', '"context_digest"', '"digest_matches"', '"manifest_path"', '"proof"',
        '"provider_id"', '"record_digest"', '"ledger_digest"', '"head_digest"', '"list_digest"',
    ):
        assert anchor in parser, f"AiLedgerParser 缺语义锚点 {anchor}"

    text = texts["AiLedgerText.cs"]
    raw_text = text
    text = text + "\n" + _zh_copy(raw_text)
    for anchor in (
        "public static class AiLedgerText", "public static string RecordLine(AiLedgerRecordView? r)",
        "public static string HistoryRow(AiLedgerRecordView o)", "public static string History(AiLedgerHistoryView c)",
        "public static string Append(AiLedgerAppendView c)", "public static string Trace(AiLedgerTraceView c)",
        "public static string IssueLine(AiLedgerIssueView it)", "public static string Verify(AiLedgerVerifyView c)",
        "public static string Export(AiLedgerExportView c)",
        "#", " · at=", " · subject=", " → after=", " card=", " · model=", " · prompt_version=",
        " · context_manifest_id=", " context_digest=", " · tokens=", " cost=", " src=",
        " · output_digest=", " · task_id=", " task_digest=", " · candidate_id=", " action_ids=",
        " · accepted_by=", " accepted_at=", " acceptance_digest=", " · source=", " · record_digest=",
        "史料 ", " 条 · ledger_digest=", " · list_digest=", " · filters=",
        "同来源同内容已有史料（幂等 already=true）", "已追加史料记录", "史料回执",
        "：record_id=", " · seq=", " · count=", " · append_digest=",
        "追源 ", " · trace_digest=", "记录 ", " · ledger seq=", " verified=", " entry_digest=",
        "  subject_live: exists=", " matches_recorded_after=", "  task: status=", " actual=",
        "  context: status=", " manifest_id=", " call_id=", " digest_matches=", " manifest_path=",
        " manifest_digest=", " · proof=", "  provider: status=", " provider_id=",
        "  candidate: ", "  action: ", "  acceptance: ", "  record: ",
        "[ISSUE] ", " · fix: ", "账本复核 ok=", " · recomputed_ledger_digest=",
        " · recomputed_head_digest=", " · verify_digest=",
        "已导出史料 ", " · format=", " · file=", " · manifest=", " · file_sha256=",
        " · export_digest=", " · record_digests=",
    ):
        assert anchor in text, f"AiLedgerText 缺旧文案锚点 {anchor}"
    for route_anchor in (
        'CoreUxText.Format("UxCode_AiLedger_HistorySummaryFormat",',
        'CoreUxText.Get("UxCode_AiLedger_AppendAlready")',
        'CoreUxText.Get("UxCode_AiLedger_AppendAdded")',
        'CoreUxText.Get("UxCode_AiLedger_AppendReceipt")',
        'CoreUxText.Format("UxCode_AiLedger_AppendReceiptFormat",',
        'CoreUxText.Format("UxCode_AiLedger_TraceSummaryFormat",',
        'CoreUxText.Format("UxCode_AiLedger_TraceRecordLineFormat",',
        'CoreUxText.Format("UxCode_AiLedger_VerifySummaryFormat",',
        'CoreUxText.Format("UxCode_AiLedger_ExportSummaryFormat",',
    ):
        assert route_anchor in raw_text, f"AiLedgerText 缺 CoreUxText 资源路由 {route_anchor}"


def test_ailedger_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)
    page += "\n" + (_read(PAGE_BACK) if PAGE_BACK.is_file() else "")
    xaml = _read(XAML)
    for handler in ("OnPageKeyDown", "OnBack", "OnAppend", "OnHistory", "OnObjectKeyDown", "OnTrace",
                    "OnRecordKeyDown", "OnVerify", "OnExport", "OnHistorySelected", "OnClear", "OnHelp"):
        assert handler in xaml, f"AiLedgerPage.xaml 缺事件 {handler}"
        assert handler in page, f"AiLedgerPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "SourceKindBox", "SourceIdBox", "AppendReasonBox", "AppendConfirmCheck",
        "AppendButton", "AppendResultText", "ObjectBox", "KindBox", "IdBox", "PathBox", "PathPrefixBox",
        "DigestBox", "TaskIdBox", "CandidateIdBox", "ActionIdBox", "HistoryButton", "TraceButton",
        "VerifyButton", "ClearButton", "HelpButton", "HistoryList", "HistoryText", "RecordIdBox",
        "TraceText", "VerifyText", "FormatBox", "OutPathBox", "ExportReasonBox", "ExportConfirmCheck",
        "ExportButton", "ExportText", "FailureReasonText", "ErrorText", "HelpText",
    ):
        assert control in xaml, f"AiLedgerPage.xaml 缺控件 {control}"
    for anchor in (
        "_svc.AiLedger is not { } ledger", "AppendConfirmCheck.IsChecked == true", "ExportConfirmCheck.IsChecked == true",
        "SourceKindBox.Text ?? \"\"", "SourceIdBox.Text", "AppendReasonBox.Text", "ObjectBox.Text", "KindBox.Text",
        "IdBox.Text", "PathBox.Text", "PathPrefixBox.Text", "DigestBox.Text", "TaskIdBox.Text", "CandidateIdBox.Text",
        "ActionIdBox.Text", "RecordIdBox.Text", "FormatBox.Text", "OutPathBox.Text", "ExportReasonBox.Text",
        "HistoryList.Items.Add(AiLedgerText.HistoryRow(o));", "HistoryList.Items.Clear();", "_records.Add(o);",
        "_records.Clear();", "Err(call.Response)", "Err(r)", "ShowError(call.Response)", "ClearErrors();",
        "核心服务未就绪", "追加史料失败（fail-closed 零写）：", "查询史料失败：", "追源失败：",
        "账本复核失败：", "导出史料失败（零写）：", "失败原因与修复：", "数据根：",
        "ai-ledger-history/trace/verify 只读不写；ai-ledger-append / ai-ledger-export 是写 op",
        "失败原因与修复：已清空；未删除账本，未修改数据根或原对象", "帮助已切换；AI 运行史料 append-only 账本",
        "AutomationProperties.SetName(AppendResultText, AppendResultText.Text);",
        "AutomationProperties.SetName(HistoryText, HistoryText.Text);",
        "AutomationProperties.SetName(TraceText, TraceText.Text);",
        "AutomationProperties.SetName(VerifyText, VerifyText.Text);",
        "AutomationProperties.SetName(ExportText, ExportText.Text);",
        "var prefix = UxText.Get(\"UxCode_AiLedger_FailureReasonPrefix\");",
        "FailureReasonText.Text = prefix + msg;",
        "AutomationProperties.SetName(FailureReasonText, prefix + msg);",
        "VirtualKey.Escape", "VirtualKey.Enter", "Frame.CanGoBack", "Frame.GoBack()",
        "V6-52 AI 运行史料 Studio 页", "A-02：JSON 读面全部经 Domain/AiLedger 的 typed view model/parser/text",
    ):
        assert anchor in page, f"AiLedgerPage 缺旧文案/行为锚点 {anchor}"
    for route_anchor in (
        'UxText.Format("UxCode_AiLedger_RootTextFormat",',
        'UxText.Get("UxCode_AiLedger_RootNotReady")',
        'UxText.Get("UxCode_AiLedger_ServiceNotReady")',
        'UxText.Get("UxCode_AiLedger_FailureReasonPrefix")',
        'UxText.Get("UxCode_AiLedger_ClearedFailureNote")',
        'UxText.Get("UxCode_AiLedger_HelpToggledNote")',
        'UxText.Get("UxCode_AiLedger_AppendFailedPrefix")',
        'UxText.Get("UxCode_AiLedger_HistoryFailedPrefix")',
        'UxText.Get("UxCode_AiLedger_TraceFailedPrefix")',
        'UxText.Get("UxCode_AiLedger_VerifyFailedPrefix")',
        'UxText.Get("UxCode_AiLedger_ExportFailedPrefix")',
    ):
        assert route_anchor in page_src, f"AiLedgerPage 缺 UxText 资源路由 {route_anchor}"
    for gone in ("using System.Text.Json.Nodes;", "using System.Linq;", "private static string RecordLine",
                 "private static string S(", "private static bool Truth"):
        assert gone not in _read(PAGE), f"AiLedgerPage 仍含旧 JSON 助手/字段：{gone}"

    for anchor in (
        'x:Class="NFStudio.App.Pages.AiLedgerPage"', "AccessKey=", "AutomationProperties.Name=",
        "AutomationProperties.LiveSetting=", "accepted_by", "context_digest", "失败原因与修复",
        "导出", "追源", "复核", "数据根与读写说明", "帮助文本",
        '<controls:EvidenceDrawer x:Name="FieldGuide"', 'GuideKey="UxCode_Studio_AiLedgerGuide"',
    ):
        assert anchor in xaml, f"AiLedgerPage.xaml 缺旧文案锚点 {anchor}"
    assert xaml.count("AutomationProperties.Name=") >= 30, "XAML 可访问性名被删"
    assert xaml.count("AutomationProperties.LiveSetting=") >= 6, "XAML 读屏 LiveSetting 被删"
    assert "Timeline" not in xaml


def test_ailedger_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "public AiLedgerService(CoreNative client, string? home = null)",
        "public string Root => _home;",
        "public CoreResponse History(string objectRef = \"\", string kind = \"\", string id = \"\", string path = \"\", string pathPrefix = \"\",",
        "public CoreResponse Trace(string recordId = \"\", string objectRef = \"\", string kind = \"\", string id = \"\", string path = \"\",",
        "public CoreResponse Verify() => _client.CallOp(CoreOps.op_ai_ledger_verify, new JsonObject { [\"root\"] = _home });",
        "public CoreResponse Append(string sourceKind, string sourceId, bool confirm, string reason)",
        "public CoreResponse Export(string format, string outPath, bool confirm, string reason, string objectRef = \"\", string kind = \"\",",
        "string digest = \"\", string taskId = \"\", string candidateId = \"\", string actionId = \"\")",
    ):
        assert needle in svc, f"AiLedgerService 契约不应被本任务改动：{needle}"
    for op in ("op_ai_ledger_history", "op_ai_ledger_trace", "op_ai_ledger_verify", "op_ai_ledger_append", "op_ai_ledger_export"):
        assert op in svc, op
    assert "Microsoft.UI.Xaml" not in svc, "AiLedgerService 应保持 UI-free"


def test_ailedger_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "AiLedgerViewTests.Run(Check)" in program
    tests = _read(TESTS / "AiLedgerViewTests.cs")
    for needle in (
        "AiLedgerParser.History(Resp(HistoryJson))", "AiLedgerParser.Append(Resp(AppendJson))",
        "AiLedgerParser.Trace(Resp(TraceJson))", "AiLedgerParser.Verify(Resp(VerifyJson))",
        "AiLedgerParser.Export(Resp(ExportJson))",
        "AiLedgerText.RecordLine(", "AiLedgerText.HistoryRow(", "AiLedgerText.History(",
        "AiLedgerText.Append(", "AiLedgerText.Trace(", "AiLedgerText.Verify(", "AiLedgerText.Export(",
        "AiLedgerJson.Truth(", "AiLedgerJson.NodeText(", "AiLedgerJson.CompactOr(", "AiLedgerJson.ArrayText(",
        "AiLedgerJson.ObjectItems(", "AiLedgerPageViewModel",
        "RecordLine full old copy", "HistoryRow full old copy", "History summary full old copy",
        "Append text full old copy", "Trace text full old copy + missing record omitted",
        "Verify text ok full old copy", "Verify text tampered issues full old copy",
        "Export text full old copy",
        "history records skip non-object entries", "trace items skip non-object entries",
        "append truth reads added/ already", "append receipt ids",
        "non-object history -> default view", "non-object append -> default view",
        "non-object trace -> default view", "non-object verify -> default view",
        "non-object export -> default view", "missing result -> default views",
        "Truth string TRUE case-insensitive", "Truth string true",
        "CompactOr string keeps JSON quotes", "CompactOr JSON null fallback",
        "ArrayText null element empty, object compact, string raw",
        "view model Root forwards service", "History forwards 9 string filters",
        "Trace forwards recordId + 9 string filters", "Verify forwards no parameters",
        "Export forwards format/outPath/confirm/reason + 9 filters",
        "AiLedgerCall keeps typed view + CoreResponse envelope",
    ):
        assert needle in tests, f"AiLedgerViewTests 未覆盖 {needle}"
