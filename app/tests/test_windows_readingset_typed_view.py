"""A-02：ReadingSetPage 接入 typed Domain/ReadingSet 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. ReadingSetPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 Arr(JsonNode?)/node 下标与 S/Truth 边已退场。
2. build/show/verify/list/gate/cites/save/attach 全部经 Domain/ReadingSet 的 typed view + parser +
   ReadingSetPageViewModel；页面保留全部 ReadingSetService 调用形态与 confirm/reason 入参。
3. Domain/ReadingSet 无 UI 依赖、无旧节点类型；文本助手只用 JsonElement，Compact 复刻旧 Arr 的 ToJsonString 语义。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_54 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段、数组原样遍历（含非对象项为空格）、token_estimate 非对象为 null、
   route_index 非对象为 null、invalid 原始 Count、ok/allowed 文本与 Truth 双语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ReadingSet"
PAGE = SRC / "NFStudio.App" / "Pages" / "ReadingSetPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ReadingSetPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "ReadingSetService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("ReadingSetText.cs", "ReadingSetViews.cs", "ReadingSetViewParser.cs", "ReadingSetPageViewModel.cs")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(page: str) -> str:
    """I-02-D1：页面经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = UX_REF.findall(page)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 ReadingSetPage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_readingset_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 ReadingSet typed 领域文件 {name}"
    assert (TESTS / "ReadingSetViewTests.cs").is_file(), "缺少 ReadingSetViewTests"
    assert not (DOMAIN / "ReadingSetPayloads.cs").exists(), "ReadingSet 服务只有字符串入参，不应新增 JSON 节点 payload 边界"


def test_readingset_page_has_no_json_types_or_legacy_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"ReadingSetPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth(", "private static string Arr(",
                 "AddItemLine(string label, JsonNode? node)", "as JsonObject", ".AsArray(", "?.AsArray()",
                 "token_estimate\"]?[", "SubjectDigests"):
        assert edge not in page, f"ReadingSetPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "ReadingSetPage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert "StructuredContent" not in page, "页面不应再取原始 StructuredContent"
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"
    assert "_vm" in page, "页面应接 ReadingSetPageViewModel"


def test_readingset_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.ReadingSet;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly ReadingSetPageViewModel _vm = new();",
        "private void AddItemLine(string label, ReadingSetItemView node)",
        "ReadingSetViewParser.Set(r) ?? new ReadingSetView()",
        "ReadingSetViewParser.Verify(r) ?? new ReadingSetVerifyView()",
        "ReadingSetViewParser.Listing(r) ?? new ReadingSetListView()",
        "ReadingSetViewParser.Gate(r) ?? new ReadingSetGateView()",
        "ReadingSetViewParser.Cites(r) ?? new ReadingSetCitesView()",
        "ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView()",
        "_vm.AcceptSet(c);", "_vm.AcceptVerify(c);", "_vm.AcceptList(c);", "_vm.AcceptGate(c);",
        "_vm.AcceptCites(c);", "_vm.AcceptOperation(c);",
        "var te = c.TokenEstimate;",
        'UxText.Format("UxCode_ReadingSet_BuiltSummaryFormat"',
        'id, c.TaskId, c.ReadingSetDigest, te?.Required ?? "", te?.Optional ?? "", te?.Total ?? "",',
        'c.RouteIndex?.Id ?? "", c.MatchedRoutes, c.Items.Count, c.Optional.Count, c.Skipped.Count);',
        'UxText.Format("UxCode_ReadingSet_ShowSummaryFormat"',
        'c.Id, c.ReadingSetDigest, c.TaskId, c.TaskDigest, c.MatchedRoutes, c.TokenEstimate?.Total ?? "");',
        'c.Allowed, c.Status, c.Reason, c.Source, c.ReadingSetId, c.ReadingSetDigest,',
        'c.Counts?.Required ?? "", c.Counts?.RequiredOk ?? "", c.Counts?.RequiredBad ?? "",',
        'c.Counts?.Optional ?? "", c.Counts?.OptionalOk ?? "", c.Counts?.OptionalBad ?? "",',
        'c.GateDigest) + (allowed ? UxText.Get("UxCode_ReadingSet_GateAllowedSuffix") : UxText.Get("UxCode_ReadingSet_GateBlockedSuffix"));',
        "var allowed = c.AllowedValue;",
        'var isArr = raw.StartsWith("[");' ,
        "if (c.OkValue) ClearErrors(); else ShowError(r);",
        "if (allowed) ClearErrors(); else ShowError(r);",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnBuild(sender, e); e.Handled = true; }",
        'AutomationProperties.SetName(ReadSetItems, UxText.Format("UxCode_ReadingSet_ItemsListNameFormat", ReadSetItems.Items.Count))',
        'AutomationProperties.SetName(MissingText, UxText.Format("UxCode_ReadingSet_GateMissingNameFormat", MissingText.Text))',
    ):
        assert needle in page, f"ReadingSetPage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    assert page.count("ReadingSetViewParser.Set(r) ?? new ReadingSetView()") == 2, "build/show 应各解析读集一次"
    assert page.count("ReadingSetViewParser.Verify(r) ?? new ReadingSetVerifyView()") == 1
    assert page.count("ReadingSetViewParser.Listing(r) ?? new ReadingSetListView()") == 1
    assert page.count("ReadingSetViewParser.Gate(r) ?? new ReadingSetGateView()") == 1
    assert page.count("ReadingSetViewParser.Cites(r) ?? new ReadingSetCitesView()") == 1
    assert page.count("ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView()") == 2
    assert page.count("_vm.AcceptSet(c);") == 2 and page.count("_vm.AcceptOperation(c);") == 2
    assert page.count("_vm.AcceptVerify(c);") == 1 and page.count("_vm.AcceptList(c);") == 1
    assert page.count("_vm.AcceptGate(c);") == 1 and page.count("_vm.AcceptCites(c);") == 1
    unavailable = 'if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }'
    assert page.count(unavailable) == 8, "8 个操作入口都应保留 ReadingSet 服务未就绪分支"
    for service_call in (
        'var r = _svc.ReadingSet.Build(TaskIdBox.Text ?? "", NeedsBox.Text ?? "", IndexPathBox.Text ?? "");' ,
        'var r = _svc.ReadingSet.Show(SetIdInputBox.Text ?? "");' ,
        'var r = _svc.ReadingSet.Verify(SetIdInputBox.Text ?? "");' ,
        "var r = _svc.ReadingSet.List();",
        "var r = _svc.ReadingSet.Gate(task, set);",
        'var r = _svc.ReadingSet.Cites(SetIdInputBox.Text ?? "", isArr ? "" : raw, isArr ? raw : "");' ,
        'var r = _svc.ReadingSet.Save(SavePathBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");' ,
        'var r = _svc.ReadingSet.Attach(TaskIdBox.Text ?? "", SetIdInputBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");' ,
    ):
        assert service_call in page, f"ReadingSetPage 未保留同一 ReadingSetService 调用：{service_call}"
    for gate in (
        'if (!r.Ok) { BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_BuildFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_SetUnavailableFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_VerifyFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_ListFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { GateStatusText.Text = UxText.Format("UxCode_ReadingSet_GateFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { CitesResultText.Text = UxText.Format("UxCode_ReadingSet_CitesFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_SaveFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { GateStatusText.Text = UxText.Format("UxCode_ReadingSet_AttachFailedFormat", Err(r)); ShowError(r); return; }',
    ):
        assert gate in page, f"ReadingSetPage 旧分支口径丢失：{gate}"


def test_readingset_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "ReadingSetService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["ReadingSetPageViewModel.cs"].count("Microsoft.UI") == 0
    assert "Json" not in texts["ReadingSetPageViewModel.cs"], "ViewModel 不应接触 JSON 类型"

    helper = texts["ReadingSetText.cs"]
    for needle in (
        "public static class ReadingSetText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        'string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase)',
        "Object(JsonElement parent, string name)", "ArrayItems(JsonElement parent, string name)",
        "ArrayCount(JsonElement parent, string name)",
        "Compact(JsonElement? node)", "Compact(JsonElement parent, string name)",
        'if (node is null) return "[]";', 'if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "[]";',
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in helper, f"ReadingSetText 缺 {needle}"

    views = texts["ReadingSetViews.cs"]
    for name in (
        "ReadingSetItemView", "ReadingSetSkippedView", "ReadingSetTokenEstimateView", "ReadingSetRouteIndexView",
        "ReadingSetView", "ReadingSetIssueView", "ReadingSetVerifyView", "ReadingSetSetSummaryView",
        "ReadingSetInvalidView", "ReadingSetListView", "ReadingSetGateCountsView", "ReadingSetGateMissingView",
        "ReadingSetGateView", "ReadingSetCitationView", "ReadingSetCitesView", "ReadingSetOperationView",
    ):
        assert f"public sealed record {name}" in views, f"ReadingSetViews 缺 typed record {name}"
    for needle in (
        "public ReadingSetRouteIndexView? RouteIndex { get; init; }",
        "public ReadingSetTokenEstimateView? TokenEstimate { get; init; }",
        'public string MatchedRoutes { get; init; } = "[]";',
        "public IReadOnlyList<ReadingSetItemView> Items { get; init; } = Array.Empty<ReadingSetItemView>();",
        "public IReadOnlyList<ReadingSetItemView> Optional { get; init; } = Array.Empty<ReadingSetItemView>();",
        "public IReadOnlyList<ReadingSetSkippedView> Skipped { get; init; } = Array.Empty<ReadingSetSkippedView>();",
        "public IReadOnlyList<ReadingSetIssueView> Issues { get; init; } = Array.Empty<ReadingSetIssueView>();",
        "public bool OkValue { get; init; }", "public bool AllowedValue { get; init; }",
        "public int InvalidCount { get; init; }",
        "public ReadingSetGateCountsView? Counts { get; init; }",
        "public IReadOnlyList<ReadingSetGateMissingView> Missing { get; init; } = Array.Empty<ReadingSetGateMissingView>();",
        'public string Cited { get; init; } = "[]";', 'public string Unused { get; init; } = "[]";',
        'public string Counts { get; init; } = "[]";',
        "public IReadOnlyList<ReadingSetCitationView> Citations { get; init; } = Array.Empty<ReadingSetCitationView>();",
        "public IReadOnlyList<ReadingSetSetSummaryView> Sets { get; init; } = Array.Empty<ReadingSetSetSummaryView>();",
        "public IReadOnlyList<ReadingSetInvalidView> Invalid { get; init; } = Array.Empty<ReadingSetInvalidView>();",
        'public string AttachmentPath { get; init; } = "";', 'public string PreviousReadingSetId { get; init; } = "";',
        'public string RequiredOk { get; init; } = "";', 'public string OptionalBad { get; init; } = "";',
        'public string RecomputedDigest { get; init; } = "";', 'public string VerifyDigest { get; init; } = "";',
    ):
        assert needle in views, f"ReadingSetViews 缺 {needle}"

    parser = texts["ReadingSetViewParser.cs"]
    for needle in (
        "public static class ReadingSetViewParser",
        "public static ReadingSetView? Set(CoreResponse response)",
        "public static ReadingSetVerifyView? Verify(CoreResponse response)",
        "public static ReadingSetListView? Listing(CoreResponse response)",
        "public static ReadingSetGateView? Gate(CoreResponse response)",
        "public static ReadingSetCitesView? Cites(CoreResponse response)",
        "public static ReadingSetOperationView? Operation(CoreResponse response)",
        "ReadingSetText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'RouteIndex = ReadingSetText.Object(m, "route_index") is { } r ? ParseRouteIndex(r) : null',
        'MatchedRoutes = ReadingSetText.Compact(m, "matched_routes")',
        'TokenEstimate = ReadingSetText.Object(m, "token_estimate") is { } te ? ParseTokenEstimate(te) : null',
        'Items = ReadingSetText.ArrayItems(m, "items").Select(ParseItem).ToList()',
        'Skipped = ReadingSetText.ArrayItems(m, "skipped").Select(ParseSkipped).ToList()',
        'InvalidCount = ReadingSetText.ArrayCount(m, "invalid")',
        'AllowedValue = ReadingSetText.Truth(m, "allowed")',
        'Counts = ReadingSetText.Object(m, "counts") is { } c ? ParseGateCounts(c) : null',
        'Missing = ReadingSetText.ArrayItems(m, "missing").Select(ParseGateMissing).ToList()',
        'Cited = ReadingSetText.Compact(m, "cited")',
        'Unused = ReadingSetText.Compact(m, "unused")',
        'Counts = ReadingSetText.Compact(m, "counts")',
        'OkValue = ReadingSetText.Truth(m, "ok")',
        'Citations = ReadingSetText.ArrayItems(m, "citations").Select(ParseCitation).ToList()',
        "private static ReadingSetIssueView ParseIssue(JsonElement m)",
        "private static ReadingSetGateCountsView ParseGateCounts(JsonElement m)",
        "private static ReadingSetGateMissingView ParseGateMissing(JsonElement m)",
        'AttachmentPath = ReadingSetText.Text(m, "attachment_path")',
        'PreviousReadingSetId = ReadingSetText.Text(m, "previous_reading_set_id")',
        ".Select(ParseItem).ToList()", ".Select(ParseSkipped).ToList()", ".Select(ParseIssue).ToList()",
        ".Select(ParseSetSummary).ToList()", ".Select(ParseInvalid).ToList()",
        ".Select(ParseGateMissing).ToList()", ".Select(ParseCitation).ToList()",
    ):
        assert needle in parser, f"ReadingSetViewParser 缺 {needle}"

    vm = texts["ReadingSetPageViewModel.cs"]
    for needle in (
        "public sealed class ReadingSetPageViewModel",
        "public ReadingSetView? LastSet { get; private set; }",
        "public ReadingSetVerifyView? LastVerify { get; private set; }",
        "public ReadingSetListView? LastList { get; private set; }",
        "public ReadingSetGateView? LastGate { get; private set; }",
        "public ReadingSetCitesView? LastCites { get; private set; }",
        "public ReadingSetOperationView? LastOperation { get; private set; }",
        "public void AcceptSet(ReadingSetView view)", "public void AcceptVerify(ReadingSetVerifyView view)",
        "public void AcceptList(ReadingSetListView view)", "public void AcceptGate(ReadingSetGateView view)",
        "public void AcceptCites(ReadingSetCitesView view)", "public void AcceptOperation(ReadingSetOperationView view)",
        "public void Clear()", "ArgumentNullException.ThrowIfNull(view)",
    ):
        assert needle in vm, f"ReadingSetPageViewModel 缺 {needle}"


def test_readingset_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnAttach", "OnBack", "OnBuild", "OnCites", "OnGate", "OnHelp", "OnList", "OnPageKeyDown", "OnSave",
        "OnShow", "OnTaskKeyDown", "OnVerify",
    }), f"ReadingSetPage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code, f"ReadingSetPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "TaskIdBox", "NeedsBox", "IndexPathBox", "BuildButton", "BuildSummaryText",
        "ReadSetItems", "SavePathBox", "ReasonBox", "ConfirmCheck", "SaveButton", "SetIdBox", "SetIdInputBox",
        "ShowButton", "VerifyButton", "ListButton", "HelpButton", "VerifyText", "SetList", "GateButton",
        "AttachButton", "GateStatusText", "MissingText", "CitesBox", "CitesButton", "CitesResultText",
        "ErrorText", "FailureReasonText", "HelpText",
    ):
        assert f'x:Name="{control}"' in xaml, f"ReadingSetPage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "OnTaskKeyDown", "OnBuild", "OnCites", "OnAttach", "OnSave"):
        assert token in xaml or token in page, f"ReadingSetPage 缺 v6_54 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.SetName" in page
    for anchor in (
        "V6-54 最小读集路由 Studio 页（静态面）：经 ReadingSetService 调同一核心 op：",
        "reading-set-build / reading-set-show / reading-set-verify / reading-set-list /",
        "reading-set-gate / reading-set-cites / reading-set-save / reading-set-attach。",
        "数据根：",
        " · build/show/verify/list/gate/cites 只读零写；save/attach 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）",
        " · gate 缺挂接读集 / 缺文件 / digest stale → allowed=false blocked + missing/fix（不放行，CLI exit 1）；cites 只可引用读集 items/optional item id",
        "核心服务未就绪",
        "帮助已切换；最小读集不是全仓；why 逐项；缺读集或 stale 不放行；cites 只引用读集项；WinUI 构建/UI smoke/读屏器未跑",
        "生成读集失败（零写）：", "已生成最小读集（只读，不落盘）：id=",
        " · required_tokens=", " · optional_tokens=", " · total=", " · route_index=", " · matched_routes=",
        " · items=", " · optional=", " · skipped=", "skipped ", " id=", " kind=", " path=", " reason=",
        " · tokens=", " · digest=", " · role=", " · source=", " · why=",
        "读集不可用（被改/缺/改名）：", "读集 ", " · reading_set_digest=", " · task_id=", " · task_digest=", " · tokens=",
        "复核失败：", "读集复核 ok=", " · id=", " · recomputed_digest=", " · verify_digest=",
        "[ISSUE] ", " @ ", ": ", " · fix: ",
        "列表失败：", " · task=", " · digest=", " · optional=", " · tokens=", " · path=",
        "[INVALID] ", " · fix: ", "已存读集 ", " 份 · invalid=", " · list_digest=",
        "已存读集列表（", " 行）：含摘要、items/optional 数、tokens 与 invalid 修复",
        "门禁执行失败：", "门禁 allowed=", " · status=", " · reason=", " · source=", " · reading_set_id=",
        " · required=", " ok=", " bad=", " · optional=", " · gate_digest=", " · 放行", " · 不放行（blocked）",
        "无 missing · required 项全部存在/可读/digest 匹配/路径安全", "门禁缺失与修复：",
        "[MISSING] id=", " path=", " reason=",
        "引用校验失败：", "引用校验 ok=", " · cited=", " · unused=", " · counts=", " · cites_digest=",
        "citation ", ": ", " path=", " kind=", " required=",
        "保存失败（零写或拒绝覆盖）：", "已保存读集 ", " → ", " · already=", " · changed=", " · receipt_digest=",
        "读集保存结果：",
        "挂接失败（零写）：", "已挂接读集 ", " → 任务 ", " · attachment_path=", " · attachment_digest=",
        " · previous_reading_set_id=", " · 下一步点 gate 判定", "读集挂接结果：",
        "（本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）",
    ):
        assert anchor in page or anchor in copy, f"ReadingSetPage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnTaskKeyDown", "OnHelp", "ShowError", "ClearErrors", "OnBuild", "AddItemLine",
                   "OnShow", "OnVerify", "OnList", "OnGate", "OnCites", "OnSave", "OnAttach"):
        assert method in page, f"ReadingSetPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Escape", "VirtualKey.Enter", "Frame.CanGoBack", "ErrorText.Text", "VerifyText.Text",
                   "BuildSummaryText.Text", "GateStatusText.Text", "MissingText.Text", "CitesResultText.Text",
                   "ReadSetItems.Items", "SetList.Items", "ConfirmCheck.IsChecked == true",
                   "HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;",
                   'var lines = new System.Collections.Generic.List<string>();', r'string.Join("\n", lines)',
                   "ConfirmCheck.IsChecked == true", 'SavePathBox.Text ?? ""', 'ReasonBox.Text ?? ""'):
        assert anchor in page, f"ReadingSetPage 缺旧行为锚点 {anchor}"
    # v6_54 服务契约静态锚点仍在 ReadingSetService（未改服务）。
    svc = _read(SERVICE)
    for token in ("reading-set-build", "reading-set-show", "reading-set-verify", "reading-set-list",
                  "reading-set-gate", "reading-set-cites", "reading-set-save", "reading-set-attach", "Build(", "Show(", "Verify(",
                  "List(", "Gate(", "Cites(", "Save(", "Attach("):
        assert token in svc, f"ReadingSetService 缺 v6_54 op 锚点 {token}"


def test_readingset_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.ReadingSetViewTests.Run(Check);" in program, "Program.cs 未接 ReadingSetViewTests"
    tests = _read(TESTS / "ReadingSetViewTests.cs")
    for needle in (
        "ReadingSetViewTests", "LegacyS", "LegacyTruth", "LegacyArr",
        "ReadingSetText.Text", "ReadingSetText.Truth", "ReadingSetText.Object", "ReadingSetText.Compact",
        "ReadingSetText.ArrayItems", "ReadingSetText.ArrayCount", "ReadingSetText.Root",
        "ReadingSetViewParser.Set", "ReadingSetViewParser.Verify", "ReadingSetViewParser.Listing",
        "ReadingSetViewParser.Gate", "ReadingSetViewParser.Cites", "ReadingSetViewParser.Operation",
        "ReadingSetPageViewModel", "AcceptSet", "AcceptVerify", "AcceptList", "AcceptGate", "AcceptCites",
        "AcceptOperation", "AcceptSet(null!)", "AcceptOperation(null!)", "Clear()",
        "readingset text matches legacy S", "readingset compact matches legacy Arr",
        "readingset text json null empty", "readingset compact json null returns []",
        "readingset text object compact json", "readingset compact object preserves order",
        "readingset truth matches legacy", "readingset object helper",
        "readingset array count raw", "readingset array items keeps all elements",
        "readingset array items scalar reads empty", "readingset array items non-array empty",
        "readingset root object element", "readingset root array null", "readingset root error envelope null",
        "readingset set parsed", "readingset set matched_routes text", "readingset set route index",
        "readingset set token estimate numbers", "readingset set item identity fields",
        "readingset set item display fields", "readingset set optional item", "readingset set skipped fields",
        "readingset set defaults parsed", "readingset set missing objects null",
        "readingset set non-object nested null", "readingset set items keep non-object entries",
        "readingset set skipped keep null entries",
        "readingset verify parsed", "readingset verify ok text truth", "readingset verify issue fields",
        "readingset verify issues keep non-object entries", "readingset verify string truth case insensitive",
        "readingset verify number ok text not truth", "readingset verify defaults empty",
        "readingset list parsed", "readingset list invalid count", "readingset list set counts path",
        "readingset list invalid fields", "readingset list invalid count includes non-object entries",
        "readingset list sets keep non-object entries", "readingset list invalid keeps non-object entries",
        "readingset gate parsed", "readingset gate allowed status", "readingset gate counts fields",
        "readingset gate missing fields", "readingset gate missing digests", "readingset gate issues fields",
        "readingset gate string allowed truth", "readingset gate missing keep non-object entries",
        "readingset cites parsed", "readingset cites cited text", "readingset cites unused text",
        "readingset cites counts text", "readingset cites citation fields", "readingset cites issue fields",
        "readingset cites empty reports", "readingset cites defaults empty",
        "readingset cites mixed citations and string truth",
        "readingset operation save parsed", "readingset operation save receipt fields",
        "readingset operation attach fields", "readingset operation attach target fields",
        "readingset operation defaults parsed", "readingset operation text semantics",
        "readingset vm starts empty", "readingset vm accepts set verify", "readingset vm accepts list gate",
        "readingset vm accepts cites operation", "readingset vm rejects null set", "readingset vm rejects null cites",
        "readingset vm clear resets state",
        "readingset parser error envelope null", "readingset parser null result null",
        "readingset set non-object result null", "readingset cites non-object result null",
        "readingset operation null result null",
    ):
        assert needle in tests, f"ReadingSetViewTests 未覆盖 {needle}"


def test_readingset_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    en = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_EN).getroot().findall("data")}
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 29, f"ReadingSetPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"ReadingSet 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"ReadingSet 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not re.search(r"[\u4e00-\u9fff]", en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_ReadingSet_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_ReadingSet_ServiceNotReady")' in page
    assert 'UxText.Format("UxCode_ReadingSet_AttachSuccessFormat"' in page
    # Domain/ReadingSet 只有中文注释，没有 UI 字符串字面量需要 CoreUxText 路由。
    literal = re.compile(r'"(?:[^"\\]|\\.)*"')
    for name in DOMAIN_FILES:
        leftovers = [m.group(0) for m in literal.finditer(_read(DOMAIN / name)) if re.search(r"[\u4e00-\u9fff]", m.group(0))]
        assert not leftovers, f"Domain/ReadingSet/{name} 仍有 CJK UI 字面量: {leftovers[:3]}"
