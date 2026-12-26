"""A-02：HumanConfirmPage 接入 typed Domain/HumanConfirm 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. HumanConfirmPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 SingleSubject JSON 节点与 S/Truth 边已退场。
2. confirm/batch/gate/gate-apply/show/verify/list 全部经 Domain/HumanConfirm 的 typed view + parser +
   HumanConfirmPageViewModel；页面保留全部 HumanConfirmationService 调用形态与 confirm/reason 入参。
3. Domain/HumanConfirm 无 UI 依赖；Text/Views/Parser/VM 只用 JsonElement，旧节点类型只在 payload 边界。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_56 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段、数组原样遍历（含非对象项为空格）、confirmation_ids[0] 文本、
   gate.reasons 的 S 文本、summary 非对象为 null、list/verify ok 文本与 Truth 双语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "HumanConfirm"
PAGE = SRC / "NFStudio.App" / "Pages" / "HumanConfirmPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "HumanConfirmPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "HumanConfirmationService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("HumanConfirmText.cs", "HumanConfirmViews.cs", "HumanConfirmViewParser.cs",
                "HumanConfirmPageViewModel.cs", "HumanConfirmPayloads.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


_RES_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _zh_copy(page_text: str) -> str:
    """HumanConfirmPage 引用的 zh-CN 资源文案（旧中文锚点改从 resw 读；不放松断言）。"""
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}
    keys = sorted(set(_RES_REF.findall(page_text)))
    missing = [k for k in keys if k not in zh]
    assert not missing, f"HumanConfirmPage 引用的 resw key 在 zh-CN 缺失：{missing}"
    assert keys, "HumanConfirmPage 未接入 UxText/resw"
    return "\n".join(zh[k] for k in keys)


def test_humanconfirm_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 HumanConfirm typed 领域文件 {name}"
    assert (TESTS / "HumanConfirmViewTests.cs").is_file(), "缺少 HumanConfirmViewTests"


def test_humanconfirm_page_has_no_json_types_or_legacy_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"HumanConfirmPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth(",
                 "private JsonObject? SingleSubject()", "JsonArray? subjects", "new JsonArray", "new JsonObject"):
        assert edge not in page, f"HumanConfirmPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "HumanConfirmPage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert "StructuredContent" not in page, "页面不应再取原始 StructuredContent"
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"
    assert "_vm" in page, "页面应接 HumanConfirmPageViewModel"


def test_humanconfirm_page_uses_typed_parser_payload_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.HumanConfirm;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly HumanConfirmPageViewModel _vm = new();",
        "private HumanConfirmSubjectDraft? SingleSubject()",
        "return HumanConfirmPayloads.Subject(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text);",
        "var subjects = HumanConfirmPayloads.ParseSubjects(BatchSubjectsBox.Text);",
        "if (subjects is null || subjects.Count == 0)",
        "var digests = HumanConfirmPayloads.Digests(BatchDigestsBox.Text);",
        "HumanConfirmPayloads.Subjects(sub)",
        "HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView()",
        "HumanConfirmViewParser.Gate(r) ?? new HumanConfirmGateView()",
        "HumanConfirmViewParser.GateApply(r) ?? new HumanConfirmGateApplyView()",
        "HumanConfirmViewParser.Confirmation(r) ?? new HumanConfirmConfirmationView()",
        "HumanConfirmViewParser.Verify(r) ?? new HumanConfirmVerifyView()",
        "HumanConfirmViewParser.Listing(r) ?? new HumanConfirmListView()",
        "_vm.AcceptOperation(c);", "_vm.AcceptGate(c);", "_vm.AcceptGateApply(c);",
        "_vm.AcceptConfirmation(c);", "_vm.AcceptVerify(c);", "_vm.AcceptList(c);",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "else if (e.Key == VirtualKey.Enter) { OnGate(sender, new RoutedEventArgs()); e.Handled = true; }",
        'AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_ConfirmWrittenNamePrefix") + GateDecisionText.Text)',
        'AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_GateDecisionNamePrefix") + GateDecisionText.Text)',
        'AutomationProperties.SetName(GateDecisionText, UxText.Get("UxCode_HumanConfirm_GateApplyNamePrefix") + GateDecisionText.Text)',
    ):
        assert needle in page, f"HumanConfirmPage 未接 typed parser/payload/VM 或丢了旧行为锚点：{needle}"
    assert page.count("HumanConfirmPayloads.Subjects(sub)") == 2, "gate/gate-apply 应各包装 subject 一次"
    assert page.count("HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView()") == 2
    assert page.count("HumanConfirmViewParser.Gate(r) ?? new HumanConfirmGateView()") == 1
    assert page.count("HumanConfirmViewParser.GateApply(r) ?? new HumanConfirmGateApplyView()") == 1
    assert page.count("HumanConfirmViewParser.Confirmation(r) ?? new HumanConfirmConfirmationView()") == 1
    assert page.count("HumanConfirmViewParser.Verify(r) ?? new HumanConfirmVerifyView()") == 1
    assert page.count("HumanConfirmViewParser.Listing(r) ?? new HumanConfirmListView()") == 1
    assert page.count("_vm.AcceptOperation(c);") == 2
    assert page.count("_vm.AcceptGate(c);") == 1 and page.count("_vm.AcceptGateApply(c);") == 1
    assert page.count("_vm.AcceptConfirmation(c);") == 1 and page.count("_vm.AcceptVerify(c);") == 1
    assert page.count("_vm.AcceptList(c);") == 1
    unavailable = 'if (svc is null) { ErrorText.Text = UxText.Get("UxCode_HumanConfirm_ServiceNotReady"); return; }'
    assert page.count(unavailable) == 7, "7 个操作入口都应保留 HumanConfirm 服务未就绪分支"
    for service_call in (
        "var r = svc.Confirm(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text,",
        "            PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text, ReasonBox.Text, ConfirmCheck.IsChecked == true);",
        "var r = svc.Batch(subjects, digests, PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text,",
        "            ReasonBox.Text, ConfirmCheck.IsChecked == true);",
        "var r = svc.Gate(action, HumanConfirmPayloads.Subjects(sub));",
        "var r = svc.GateApply(action, HumanConfirmPayloads.Subjects(sub), ReasonBox.Text, ConfirmCheck.IsChecked == true, \"studio\");",
        "var r = svc.Show(ConfirmationIdBox.Text);",
        "var r = svc.Verify(ConfirmationIdBox.Text);",
        "var r = svc.List();",
    ):
        assert service_call in page, f"HumanConfirmPage 未保留同一 HumanConfirmationService 调用：{service_call}"
    for gate in (
        'if (sub is null) { FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_SubjectRequiredReason"); return; }',
        'if (sub is null) { FailureReasonText.Text = UxText.Get("UxCode_HumanConfirm_GateSubjectRequiredReason"); return; }',
        "if (!r.Ok) { ShowError(r); return; }",
        "var state = s.State;",
        'state == "confirmed" ? UxText.Get("UxCode_HumanConfirm_StateConfirmed") : state == "non_ai" ? UxText.Get("UxCode_HumanConfirm_StateNonAi")',
        ': state == "invalid_confirmation" ? UxText.Get("UxCode_HumanConfirm_StateTampered") : UxText.Get("UxCode_HumanConfirm_StateMissing");',
        'var ok = c.Ok;',
        '(ok == "true" ? UxText.Get("UxCode_HumanConfirm_ConfirmedBracket") : UxText.Get("UxCode_HumanConfirm_TamperedInvalidBracket"))',
        "if (!c.OkValue)",
        "if (decision == \"blocked\")",
    ):
        assert gate in page, f"HumanConfirmPage 旧分支口径丢失：{gate}"


def test_humanconfirm_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        if name == "HumanConfirmPayloads.cs":
            continue
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "HumanConfirmationService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
    assert texts["HumanConfirmPageViewModel.cs"].count("Microsoft.UI") == 0
    assert "Json" not in texts["HumanConfirmPageViewModel.cs"], "ViewModel 不应接触 JSON 类型"

    # 唯一 JSON 节点边界：既有 HumanConfirmationService 签名要 JsonObject/JsonArray 的请求参数。
    payload = texts["HumanConfirmPayloads.cs"]
    assert "using System.Text.Json.Nodes;" in payload
    for needle in ("public sealed record HumanConfirmSubjectDraft", "public static HumanConfirmSubjectDraft? Subject(",
                   "public static JsonObject ToJson(HumanConfirmSubjectDraft subject)",
                   "public static JsonArray Subjects(HumanConfirmSubjectDraft subject)",
                   "public static JsonArray? ParseSubjects(string? text)",
                   "public static JsonArray Digests(string? raw)",
                   "JsonNode.Parse(text ?? \"\") as JsonArray",
                   "new JsonObject { [\"kind\"] = subject.Kind, [\"id\"] = subject.Id, [\"digest\"] = subject.Digest }",
                   "new[] { '\\n', '\\r', ',', ' ' }", "StringSplitOptions.RemoveEmptyEntries",
                   "ArgumentNullException.ThrowIfNull(subject)", "var d = line.Trim();"):
        assert needle in payload, f"HumanConfirmPayloads 缺 {needle}"
    for forbidden in ("Microsoft.UI.Xaml", "HumanConfirmationService", "_client", "File.", "Directory."):
        assert forbidden not in payload, f"HumanConfirmPayloads 不应 {forbidden}"

    helper = texts["HumanConfirmText.cs"]
    for needle in (
        "public static class HumanConfirmText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        'string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase)',
        "Object(JsonElement parent, string name)", "ArrayItems(JsonElement parent, string name)",
        "ArrayCount(JsonElement parent, string name)", "FirstText(JsonElement parent, string name)",
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in helper, f"HumanConfirmText 缺 {needle}"

    views = texts["HumanConfirmViews.cs"]
    for name in (
        "HumanConfirmPrincipalView", "HumanConfirmSubjectView", "HumanConfirmOperationView",
        "HumanConfirmConfirmationView", "HumanConfirmBatchView", "HumanConfirmInvalidView",
        "HumanConfirmVerifyIssueView", "HumanConfirmVerifyView", "HumanConfirmListView",
        "HumanConfirmGateConfirmationView", "HumanConfirmGateSubjectView", "HumanConfirmGateSummaryView",
        "HumanConfirmGateView", "HumanConfirmGateApplyView",
    ):
        assert f"public sealed record {name}" in views, f"HumanConfirmViews 缺 typed record {name}"
    for needle in (
        "public HumanConfirmPrincipalView Principal { get; init; } = new();",
        "public HumanConfirmSubjectView Subject { get; init; } = new();",
        "public IReadOnlyList<string> ConfirmationIds { get; init; } = Array.Empty<string>();",
        "public IReadOnlyList<HumanConfirmSubjectView> Subjects { get; init; } = Array.Empty<HumanConfirmSubjectView>();",
        'public string FirstConfirmationId { get; init; } = "";',
        "public IReadOnlyList<HumanConfirmVerifyIssueView> Issues { get; init; } = Array.Empty<HumanConfirmVerifyIssueView>();",
        "public bool OkValue { get; init; }",
        "public IReadOnlyList<HumanConfirmConfirmationView> Confirmations { get; init; } = Array.Empty<HumanConfirmConfirmationView>();",
        "public IReadOnlyList<HumanConfirmBatchView> Batches { get; init; } = Array.Empty<HumanConfirmBatchView>();",
        "public IReadOnlyList<HumanConfirmInvalidView> Invalid { get; init; } = Array.Empty<HumanConfirmInvalidView>();",
        "public HumanConfirmGateSummaryView? Summary { get; init; }",
        "public bool AllowedValue { get; init; }",
        'public string Reasons { get; init; } = "";',
        "public IReadOnlyList<HumanConfirmGateSubjectView> Subjects { get; init; } = Array.Empty<HumanConfirmGateSubjectView>();",
        "public IReadOnlyList<HumanConfirmGateConfirmationView> Confirmations { get; init; } = Array.Empty<HumanConfirmGateConfirmationView>();",
        'public string ReceiptDigest { get; init; } = "";', 'public string ActionDigest { get; init; } = "";',
    ):
        assert needle in views, f"HumanConfirmViews 缺 {needle}"

    parser = texts["HumanConfirmViewParser.cs"]
    for needle in (
        "public static class HumanConfirmViewParser",
        "public static HumanConfirmOperationView? Operation(CoreResponse response)",
        "public static HumanConfirmConfirmationView? Confirmation(CoreResponse response)",
        "public static HumanConfirmVerifyView? Verify(CoreResponse response)",
        "public static HumanConfirmListView? Listing(CoreResponse response)",
        "public static HumanConfirmGateView? Gate(CoreResponse response)",
        "public static HumanConfirmGateApplyView? GateApply(CoreResponse response)",
        "HumanConfirmText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'FirstConfirmationId = HumanConfirmText.FirstText(m, "confirmation_ids")',
        'ConfirmationIds = HumanConfirmText.ArrayItems(m, "confirmation_ids").Select(x => HumanConfirmText.Text(x)).ToList()',
        "private static HumanConfirmSubjectView ParseWrappedSubject(JsonElement s)",
        's.TryGetProperty("subject", out var wrapped)',
        "wrapped.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined)",
        'Subjects = HumanConfirmText.ArrayItems(m, "subjects").Select(ParseWrappedSubject).ToList()',
        'Principal = HumanConfirmText.Object(m, "principal") is { } p ? ParsePrincipal(p) : new HumanConfirmPrincipalView()',
        'Summary = HumanConfirmText.Object(m, "summary") is { } s ? ParseGateSummary(s) : null',
        'Reasons = HumanConfirmText.Text(m, "reasons")',
        'OkValue = HumanConfirmText.Truth(m, "ok")', 'AllowedValue = HumanConfirmText.Truth(m, "allowed")',
        'Confirmations = HumanConfirmText.ArrayItems(m, "confirmations").Select(ParseGateConfirmation).ToList()',
        'Invalid = HumanConfirmText.ArrayItems(m, "invalid").Select(ParseInvalid).ToList()',
        ".Select(ParseConfirmation).ToList()", ".Select(ParseBatch).ToList()", ".Select(ParseGateSubject).ToList()",
    ):
        assert needle in parser, f"HumanConfirmViewParser 缺 {needle}"

    vm = texts["HumanConfirmPageViewModel.cs"]
    for needle in (
        "public sealed class HumanConfirmPageViewModel",
        "public HumanConfirmOperationView? LastOperation { get; private set; }",
        "public HumanConfirmConfirmationView? LastConfirmation { get; private set; }",
        "public HumanConfirmVerifyView? LastVerify { get; private set; }",
        "public HumanConfirmListView? LastList { get; private set; }",
        "public HumanConfirmGateView? LastGate { get; private set; }",
        "public HumanConfirmGateApplyView? LastGateApply { get; private set; }",
        "public void AcceptOperation(HumanConfirmOperationView view)",
        "public void AcceptConfirmation(HumanConfirmConfirmationView view)",
        "public void AcceptVerify(HumanConfirmVerifyView view)",
        "public void AcceptList(HumanConfirmListView view)",
        "public void AcceptGate(HumanConfirmGateView view)",
        "public void AcceptGateApply(HumanConfirmGateApplyView view)",
        "public void Clear()", "ArgumentNullException.ThrowIfNull(view)",
    ):
        assert needle in vm, f"HumanConfirmPageViewModel 缺 {needle}"


def test_humanconfirm_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnBack", "OnBatch", "OnConfirm", "OnGate", "OnGateApply", "OnHelp", "OnList", "OnPageKeyDown",
        "OnShow", "OnVerify",
    }), f"HumanConfirmPage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code, f"HumanConfirmPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "SingleSubjectKindBox", "SingleSubjectIdBox", "SingleDigestBox",
        "PrincipalIdBox", "PrincipalNameBox", "PrincipalRoleBox", "ReasonBox", "ConfirmCheck",
        "ConfirmButton", "BatchSubjectsBox", "BatchDigestsBox", "BatchButton", "BatchStatusList",
        "GateActionBox", "GateButton", "GateApplyButton", "HelpButton", "GateDecisionText",
        "ConfirmationIdBox", "ShowButton", "VerifyButton", "ListButton", "ConfirmationsList",
        "ErrorText", "FailureReasonText",
    ):
        assert f'x:Name="{control}"' in xaml, f"HumanConfirmPage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "AutomationProperties.LiveSetting=\"Assertive\"", "OnBatch", "OnGateApply", "OnVerify"):
        assert token in xaml or token in page, f"HumanConfirmPage 缺 v6_56 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.SetName" in page
    for anchor in (
        "V6-56 人工确认点（恒真）Studio 页（静态面）：经 HumanConfirmationService 调用同一 Rust 核心 op——",
        "human-confirm / human-confirm-batch / human-gate / human-gate-apply / human-confirm-show / verify / list。",
        "数据根：",
        " · show/list/verify/gate 只读零写；confirm/batch/gate-apply 是写 op（fs_write + capability edit + consent），还需 confirm=true + 非空 reason",
        " · 具名人类 principal{id,kind:human,name,role?}；机器/模型身份、空 reason、无 digest 拒；批量必须逐项列全 subject digest（缺项整批拒绝）；确认只增不改不删",
        "服务未就绪",
        "失败原因与修复：subject kind/id 必填；无 digest 拒 NF-HC-004",
        "失败原因与修复：批量必须显式给 subjects JSON 数组（每项 kind/id/digest）；不能只给数量或默认全选（NF-HC-020/021）",
        "阻断 blocked：批量确认被拒绝（缺项 missing digest 或仅计数/一键全选），整批零写；请逐项列全每个 subject digest 后重试",
        "批量确认被拒绝：缺项 missing digest 整批零写，阻断 blocked",
        " · receipt_digest=", " · 确认人=", " · ai_origin=", "     确认人 ",
        "失败原因与修复：gate 需要 subject kind/id/digest（无 digest 拒）",
        "人工确认门（", "）：decision=", " · allowed=", " · blocked=",
        " · 待确认 missing=", " · 已确认 confirmed=", " · 非AI non_ai=", " · reasons=", " · gate_digest=",
        "已确认 confirmed", "非AI non_ai（免确认）", "被改 tampered / 无效确认", "待确认 missing",
        "阻断 blocked：无匹配 subject digest 的具名人类确认，不可 export/deliver/mark-reviewed；accepted=true 不能绕过；请由具名人类执行 confirm 或 batch 逐项确认",
        "门放行 ", "：id=", " · action_digest=", " · 写入 human-gate-actions 回执（仅 allow 放行；blocked 零写 NF-HC-030）",
        "失败原因与修复：gate-apply 需要 subject kind/id/digest",
        "[已确认 confirmed] ", " · kind=", " · at=", " · reason=", " · method=", " · batch_id=", " · subject=",
        " · confirmation_digest=", " 复核通过（可追到人：", "verify ok=", "[被改 tampered / 无效]",
        " · confirmation_id=", " · digest=", " · recomputed=", " · issues=", "   [ISSUE] ",
        "复核通过：确认记录未被改", "复核失败：tamper fail（被改记录不会被视为有效确认）",
        " 条 · 批次 ", " · invalid ", " · ok=", " · list_digest=", "[BATCH] ", "> · items=",
        "[被改 tampered / INVALID] ",
        "存在被改/损坏的确认记录（invalid）：tamper fail；请恢复原记录，不要手改 human-confirmations/",
        "人工确认列表：", " 条（含已确认 confirmed / 批次 / tampered invalid）",
        "帮助：Tab 移动焦点；AccessKey：C=confirm T=batch G=gate X=gate-apply S=show Y=verify L=list H=help B=返回；",
        "无确认的 AI-origin 内容显示阻断 blocked（待确认 missing），不可导出/交付/标已审；accepted=true 不能绕过。",
    ):
        assert anchor in page or anchor in copy, f"HumanConfirmPage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnHelp", "ShowError", "ClearErrors", "SingleSubject", "OnConfirm", "OnBatch",
                   "OnGate", "OnGateApply", "OnShow", "OnVerify", "OnList"):
        assert method in page, f"HumanConfirmPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Escape", "VirtualKey.Enter", "Frame.CanGoBack", "ErrorText.Text", "GateDecisionText.Text",
                   "BatchStatusList.Items", "ConfirmationsList.Items", "ConfirmCheck.IsChecked == true",
                   "GateActionBox.Text.Trim()", "BatchStatusList.Items.Count", "ConfirmationsList.Items.Count"):
        assert anchor in page, f"HumanConfirmPage 缺旧行为锚点 {anchor}"
    # v6_56 服务契约静态锚点仍在 HumanConfirmationService（未改服务）。
    svc = _read(SERVICE)
    for token in ("human-confirm", "human-confirm-batch", "human-confirm-show", "human-confirm-list",
                  "human-confirm-verify", "human-gate", "human-gate-apply", "Confirm(", "Batch(", "Gate(", "GateApply(", "List("):
        assert token in svc, f"HumanConfirmationService 缺 v6_56 op 锚点 {token}"


def test_humanconfirm_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.HumanConfirmViewTests.Run(Check);" in program, "Program.cs 未接 HumanConfirmViewTests"
    tests = _read(TESTS / "HumanConfirmViewTests.cs")
    for needle in (
        "HumanConfirmViewTests", "LegacyS", "LegacyTruth",
        "HumanConfirmText.Text", "HumanConfirmText.Truth", "HumanConfirmText.Object",
        "HumanConfirmText.ArrayItems", "HumanConfirmText.ArrayCount", "HumanConfirmText.FirstText", "HumanConfirmText.Root",
        "HumanConfirmViewParser.Operation", "HumanConfirmViewParser.Confirmation", "HumanConfirmViewParser.Verify",
        "HumanConfirmViewParser.Listing", "HumanConfirmViewParser.Gate", "HumanConfirmViewParser.GateApply",
        "HumanConfirmPageViewModel", "AcceptOperation", "AcceptConfirmation", "AcceptVerify", "AcceptList",
        "AcceptGate", "AcceptGateApply", "AcceptOperation(null!)", "Clear()",
        "HumanConfirmPayloads.Subject", "HumanConfirmPayloads.ToJson", "HumanConfirmPayloads.Subjects",
        "HumanConfirmPayloads.ParseSubjects", "HumanConfirmPayloads.Digests",
        "humanconfirm text matches legacy S", "humanconfirm text json null empty",
        "humanconfirm truth matches legacy", "humanconfirm object helper",
        "humanconfirm array count raw", "humanconfirm array items keeps all elements",
        "humanconfirm array items scalar reads empty", "humanconfirm array items non-array empty",
        "humanconfirm first text first item", "humanconfirm first text empty array",
        "humanconfirm root object element", "humanconfirm root array null", "humanconfirm root error envelope null",
        "humanconfirm operation parsed", "humanconfirm operation principal fields",
        "humanconfirm operation first confirmation id", "humanconfirm operation batch wrapped subject",
        "humanconfirm operation defaults parsed", "humanconfirm operation missing principal empty",
        "humanconfirm operation null subject falls back to self", "humanconfirm operation non-array lists empty",
        "humanconfirm confirmation parsed", "humanconfirm confirmation principal",
        "humanconfirm confirmation missing subject empty", "humanconfirm confirmation non-object nested empty",
        "humanconfirm verify parsed", "humanconfirm verify ok text truth",
        "humanconfirm verify issues keep non-object entries", "humanconfirm verify string truth case insensitive",
        "humanconfirm verify number ok text not truth", "humanconfirm verify non-object result null",
        "humanconfirm list parsed", "humanconfirm list summary fields", "humanconfirm list confirmation fields",
        "humanconfirm list batch subject digests", "humanconfirm list invalid fields",
        "humanconfirm list confirmations keep non-object entries", "humanconfirm list batches keep non-object entries",
        "humanconfirm gate parsed", "humanconfirm gate summary fields", "humanconfirm gate summary parsed",
        "humanconfirm gate reasons array text", "humanconfirm gate subject state fields",
        "humanconfirm gate confirmation principal", "humanconfirm gate non-object summary null",
        "humanconfirm gate subjects keep null entries", "humanconfirm gate string allowed truth",
        "humanconfirm gateapply parsed", "humanconfirm gateapply defaults empty",
        "humanconfirm vm starts empty", "humanconfirm vm accepts operation confirmation",
        "humanconfirm vm accepts verify list", "humanconfirm vm accepts gate gateapply",
        "humanconfirm vm rejects null operation", "humanconfirm vm rejects null gateapply",
        "humanconfirm vm clear resets state",
        "humanconfirm payload subject trims fields", "humanconfirm payload subject empty kind null",
        "humanconfirm payload subject empty digest kept for core rejection",
        "humanconfirm payload subject json shape", "humanconfirm payload subjects array wraps subject",
        "humanconfirm payload parse subjects array", "humanconfirm payload parse subjects non-array null",
        "humanconfirm payload parse subjects malformed null", "humanconfirm payload parse subjects empty null",
        "humanconfirm payload digests split trim", "humanconfirm payload digests whitespace empty",
        "humanconfirm payload digests null empty", "humanconfirm payload digests tab trim",
        "humanconfirm parser error envelope null", "humanconfirm parser null result null",
        "humanconfirm operation non-object result null", "humanconfirm gateapply null result null",
    ):
        assert needle in tests, f"HumanConfirmViewTests 未覆盖 {needle}"
