"""A-02：ContextPage 接入 typed Context domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. ContextPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. assemble/show/list/verify 全部经 Domain/Context 的 typed view + parser + ContextPageViewModel，页面保留全部 ContextService 调用与预算/输入口径。
3. Domain/Context 无 UI 依赖、无节点类型；文本助手只用 JsonElement，S/Truth/as 对象/is 数组/Count 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留。
5. parser 保留旧页对缺失/非对象字段、对象数组过滤、数组 Count（含非对象项）、token_estimate 非对象、string-true 布尔的回退语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Context"
PAGE = SRC / "NFStudio.App" / "Pages" / "ContextPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ContextPage.xaml"
BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("ContextViews.cs", "ContextText.cs", "ContextViewParser.cs", "ContextPageViewModel.cs")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 资源值；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 ContextPage 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_context_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Context typed 领域文件 {name}"
    assert (TESTS / "ContextViewTests.cs").is_file(), "缺少 ContextViewTests"


def test_context_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"ContextPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth("):
        assert edge not in page, f"ContextPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "ContextPage.xaml.cs 仍出现 JSON 类型名"
    for old_field in ("private readonly List<JsonObject>", "JsonObject? m", "JsonArray arr"):
        assert old_field not in page, f"ContextPage 仍保留旧 JSON 状态：{old_field}"


def test_context_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Context;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly ContextPageViewModel _vm = new();",
        "ContextViewParser.Manifest(res)", "ContextViewParser.Listing(res)", "ContextViewParser.Verify(res)",
        "_vm.AcceptManifest(m)", "_vm.AcceptList(r)", "_vm.AcceptVerify(r)", "_vm.Clear()", "_vm.Issues",
        "res.Error is not null || ContextViewParser.Manifest(res) is not { } m",
        "res.Error is not null || ContextViewParser.Listing(res) is not { } r",
        "res.Error is not null || ContextViewParser.Verify(res) is not { } r",
        "Err(res)", "RenderManifest(m)", "RenderVerify(r)", "ShowIssues()",
        "if (_svc.Contexts is null)", "_svc.Contexts?.Root",
        "var res = _svc.Contexts.Assemble(CallIdBox.Text, TaskIdBox.Text, TaskJsonBox.Text, budget, RefsJsonBox.Text, AtBox.Text, ByBox.Text);",
        "var res = _svc.Contexts.Show(LookupCallIdBox.Text);",
        "var res = _svc.Contexts.List();",
        "var res = _svc.Contexts.Verify(LookupCallIdBox.Text);",
        "var res = _svc.Contexts.Verify(null);",
        "_svc.Contexts.Assemble(", "_svc.Contexts.Show(", "_svc.Contexts.List()", "_svc.Contexts.Verify(",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }",
        "if (!long.TryParse((BudgetBox.Text ?? \"\").Trim(), out var budget) || budget < 0)",
    ):
        assert needle in page, f"ContextPage 未接 typed parser/VM 或丢了服务调用：{needle}"
    assert page.count("ContextViewParser.Manifest(") == 2, "ContextPage 应保留 2 个 manifest 解析点（assemble/show）"
    assert page.count("ContextViewParser.Listing(") == 1, "ContextPage 应保留 1 个 list 解析点"
    assert page.count("ContextViewParser.Verify(") == 2, "ContextPage 应保留 2 个 verify 解析点（单条/全部）"
    assert page.count("_vm.AcceptManifest(") == 1 and page.count("_vm.AcceptList(") == 1 and page.count("_vm.AcceptVerify(") == 1
    assert page.count("if (_svc.Contexts is null)") == 5, "ContextPage 5 个操作入口都应保留服务未就绪分支"
    for gate in (
        'ErrorText.Text = UxText.Get("UxCode_Context_BudgetInvalidError");',
        'VerdictText.Text = UxText.Get("UxCode_Context_AssembleRejectedBudgetStatus");',
        "if (cid.Length > 0 && LookupCallIdBox.Text.Trim().Length == 0) LookupCallIdBox.Text = cid;",
    ):
        assert gate in page, f"ContextPage 预算/回填口径丢失：{gate}"


def test_context_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"

    text_helper = texts["ContextText.cs"]
    for needle in (
        "public static class ContextText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)",
        "Object(JsonElement parent, string name)", "ObjectItems(JsonElement parent, string name)",
        "ArrayCount(JsonElement parent, string name)", "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in text_helper, f"ContextText 缺 {needle}"

    views = texts["ContextViews.cs"]
    for name in (
        "ContextTokenEstimateView", "ContextItemView", "ContextDecisionView", "ContextSkippedView",
        "ContextManifestView", "ContextIssueView", "ContextInvalidView", "ContextListEntryView",
        "ContextListView", "ContextVerifyManifestView", "ContextVerifyView",
    ):
        assert f"public sealed record {name}" in views, f"ContextViews 缺 typed record {name}"
    for needle in (
        "public bool Included { get; init; }",
        "public bool Truncated { get; init; }",
        "public ContextTokenEstimateView? TokenEstimate { get; init; }",
        "public int ItemCount { get; init; }",
        "public int SkippedCount { get; init; }",
        "public int InvalidCount { get; init; }",
        "public bool Ok { get; init; }",
        "public IReadOnlyList<ContextItemView> Items { get; init; } = Array.Empty<ContextItemView>();",
        "public IReadOnlyList<ContextDecisionView> Decisions { get; init; } = Array.Empty<ContextDecisionView>();",
        "public IReadOnlyList<ContextSkippedView> Skipped { get; init; } = Array.Empty<ContextSkippedView>();",
        "public IReadOnlyList<ContextListEntryView> Manifests { get; init; } = Array.Empty<ContextListEntryView>();",
        "public IReadOnlyList<ContextInvalidView> Invalid { get; init; } = Array.Empty<ContextInvalidView>();",
        "public IReadOnlyList<ContextIssueView> Issues { get; init; } = Array.Empty<ContextIssueView>();",
        "public IReadOnlyList<ContextVerifyManifestView> Manifests { get; init; } = Array.Empty<ContextVerifyManifestView>();",
    ):
        assert needle in views, f"ContextViews 缺 {needle}"

    parser = texts["ContextViewParser.cs"]
    for needle in (
        "public static class ContextViewParser",
        "public static ContextManifestView? Manifest(CoreResponse response)",
        "public static ContextListView? Listing(CoreResponse response)",
        "public static ContextVerifyView? Verify(CoreResponse response)",
        "ContextText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        "ItemCount = ContextText.ArrayCount(m, \"items\")",
        "SkippedCount = ContextText.ArrayCount(m, \"skipped\")",
        "InvalidCount = ContextText.ArrayCount(r, \"invalid\")",
        "Included = ContextText.Truth(it, \"included\")",
        "Truncated = ContextText.Truth(it, \"truncated\")",
        "Ok = ContextText.Truth(m, \"ok\")",
        "ParseTokenEstimate(m)",
        "ContextText.Object(m, \"token_estimate\")",
        "ContextText.ObjectItems(m, \"items\")",
        "ContextText.ObjectItems(m, \"decisions\")",
        "ContextText.ObjectItems(m, \"skipped\")",
        "ContextText.ObjectItems(r, \"manifests\")",
        "ContextText.ObjectItems(r, \"invalid\")",
        "ContextText.ObjectItems(r, \"issues\")",
        ".Select(ParseItem).ToList()", ".Select(ParseDecision).ToList()", ".Select(ParseSkipped).ToList()",
        ".Select(ParseListEntry).ToList()", ".Select(ParseVerifyManifest).ToList()", ".Select(ParseIssue).ToList()",
    ):
        assert needle in parser, f"ContextViewParser 缺 {needle}"
    assert "JsonDocument" not in parser and "JsonObject" not in parser and "JsonNode" not in parser

    vm = texts["ContextPageViewModel.cs"]
    for needle in (
        "public sealed class ContextPageViewModel",
        "public ContextManifestView? Manifest { get; private set; }",
        "public ContextListView? Listing { get; private set; }",
        "public ContextVerifyView? Verification { get; private set; }",
        "public IReadOnlyList<ContextIssueView> Issues { get; private set; } = Array.Empty<ContextIssueView>();",
        "public void AcceptManifest(ContextManifestView view)",
        "public void AcceptList(ContextListView view)",
        "public void AcceptVerify(ContextVerifyView view)",
        "public void Clear()",
        "ArgumentNullException.ThrowIfNull(view)",
        "Manifest = view;", "Listing = view;", "Verification = view;",
        "Issues = view.Issues;",
        "Manifest = null;", "Listing = null;", "Verification = null;",
    ):
        assert needle in vm, f"ContextPageViewModel 缺 {needle}"
    assert vm.count("Issues = Array.Empty<ContextIssueView>();") == 3, "ViewModel 应在 AcceptManifest / AcceptList / Clear 中清空 issues"
    assert vm.count("Issues = view.Issues;") == 1, "ViewModel 应在 AcceptVerify 中采用 verify issues"
    assert "Microsoft.UI.Xaml" not in vm, "ContextPageViewModel 不应接触 XAML"


def test_context_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    states = _read(PAGE.with_name("ContextPage.States.cs"))  # P0-5 收口：StateView 状态接线在 partial 文件
    handler_code = page + "\n" + states
    page = page + "\n" + _zh_copy(page)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({"OnPageKeyDown", "OnBack", "OnAssemble", "OnClear", "OnCallIdKeyDown",
                              "OnShow", "OnList", "OnVerify", "OnVerifyAll", "OnSelectContext",
                              "OnToggleWrap", "OnHelp", "OnFocusAssemble", "OnFocusLookup",
                              "OnErrorStateAction", "OnIssuesEmptyAction", "OnInvalidEmptyAction"}), f"ContextPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in handler_code, f"ContextPage 缺 XAML 事件处理器 {handler}"
    assert "partial class ContextPage" in _read(BACK) and "private void OnBack(" in _read(BACK), "PageBack.g.cs 缺 ContextPage.OnBack"
    for control in (
        "BackButton", "RootText", "CallIdBox", "TaskIdBox", "BudgetBox", "AtBox", "ByBox",
        "AssembleButton", "ClearButton", "TaskJsonBox", "RefsJsonBox", "LookupCallIdBox",
        "ShowButton", "ListButton", "VerifyButton", "VerifyAllButton", "SelectContextButton",
        "ToggleWrapButton", "HelpButton", "FocusAssembleButton", "FocusLookupButton",
        "VerdictText", "SummaryText", "DigestText", "ItemsList", "DecisionsText", "SkippedText",
        "ContextTextBox", "IssuesList", "ErrorText", "HelpText",
    ):
        assert f'x:Name="{control}"' in xaml, f"ContextPage XAML 缺控件 {control}"
    for control in (
        "RootText", "CallIdBox", "TaskIdBox", "BudgetBox", "AtBox", "ByBox", "TaskJsonBox", "RefsJsonBox",
        "LookupCallIdBox", "VerdictText", "SummaryText", "DigestText", "ItemsList", "DecisionsText",
        "SkippedText", "ContextTextBox", "IssuesList", "ErrorText", "HelpText",
    ):
        assert control in page, f"ContextPage 代码未使用控件 {control}"
    for token in ("V6-48", "ContextPage", "ItemsList", "DecisionsText", "SkippedText", "ContextTextBox",
                  "IssuesList", "VerifyButton", "VerifyAllButton", "AutomationProperties.Name=",
                  "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="):
        assert token in xaml or token in page, f"ContextPage 缺 V6-48 契约锚点 {token}"
    for anchor in (
        "V6-48 上下文装配单 Studio 页（静态面）：经 ContextService 调同一核心 op",
        "context-assemble / context-show / context-list / context-verify。",
        "数据根：", " · context-show/list/verify 只读不写；context-assemble 是唯一写 op（fs_write + capability edit + consent），保存 <root>/context-manifests/<call_id>.json；同 call_id 同 context_digest 幂等，不同内容 NF-CTX-005 冲突零写",
        "上下文清单 id=", " · call_id=", " · task_id=", "\n  token_budget=", " · tokens_used=", " · strategy=",
        " · token_estimate=", " · at=", " · by=", " · items=", " · skipped=",
        "context_digest=", " · task_digest=", " · id=",
        "context_digest=", "（无 decisions）", "（无 skipped）",
        " · tokens=", " · reason=", " · source=", " · path=", " · digest=", " · text_digest=",
        "before_tokens=", " → after_tokens=", " · reason=",
        " · kind=", " · id=",
        "装配被拒绝（缺/坏预算，零写）", "装配被拒绝（零写）",
        "已保存上下文清单：context-assemble call_id=", " → context-manifests/", ".json · tokens_used=",
        "查看失败（该 call_id 无清单或被改）",
        "AI 当时看到什么（call_id=", "）：items / decisions / skipped / context_text 均来自保存的清单快照；被改清单会以 NF-CTX-040/041/042 拒绝",
        " 份 · invalid=", " · list_digest=", "  [INVALID] ", "（无 invalid）",
        "清单列表（只读）：坏/被改/文件名与 call_id 不符的清单进 invalid，不静默跳过",
        "verify ok=", " · checked=", " · verify_digest=", "（无 issue）",
        "核验通过：schema、context_digest/id 复算、tokens_used==estimate(context_text)<=token_budget、items/decisions 对齐全部一致",
        "核验不过：", " 条 issue（NF-CTX-040 被改 / 041 结构 / 042 JSON 坏 / 043 不自洽 / 004 缺失）",
        "已全选 context_text（AI 当时看到的文本）；可复制审阅",
        "上下文文本换行已切换：", "自动换行", "不换行（横向滚动）",
        "口径：token_estimate=nf-char-ceil-div4 v1（ceil(Unicode 字符数/4)，空串=0）；tokens_used=ceil(context_text 字符数/4) <= token_budget；strategy=priority-v1（constraint → evidence → block → document，同 kind 收集顺序）；context_digest 不含 call_id/at/by/id；id=ctx_<digest[:16]>",
        "上下文服务未就绪：", "（无 issue）",
    ):
        assert anchor in page, f"ContextPage 缺旧文案锚点 {anchor}"
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex="):
        assert needle in xaml, f"ContextPage.xaml 缺读屏锚点 {needle}"
    for needle in ("VirtualKey.Escape", "VirtualKey.Enter", "VirtualKey.Enter"):
        assert needle in page, f"ContextPage 缺键盘锚点 {needle}"


def test_context_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.ContextViewTests.Run(Check);" in program, "Program.cs 未接 ContextViewTests"
    tests = _read(TESTS / "ContextViewTests.cs")
    for needle in (
        "ContextViewTests", "LegacyS", "LegacyTruth",
        "ContextText.Text", "ContextText.Truth", "ContextText.Object", "ContextText.ObjectItems", "ContextText.ArrayCount",
        "ContextText.Root",
        "ContextViewParser.Manifest", "ContextViewParser.Listing", "ContextViewParser.Verify",
        "ContextPageViewModel", "AcceptManifest", "AcceptList", "AcceptVerify", "Clear()",
        "context text matches legacy S", "context text json null empty", "context truth matches legacy",
        "context object helper", "context array count raw", "context object items skips non-objects",
        "context root object element", "context root array null", "context root error envelope null",
        "context manifest parsed", "context manifest token estimate parsed",
        "context manifest item count includes non-object entries", "context manifest items skip non-object entries",
        "context manifest item fields", "context manifest string-true included", "context manifest truncated flag",
        "context manifest decisions skip non-object entries", "context manifest decision fields",
        "context manifest skipped count includes non-object entries", "context manifest skipped skip non-object entries",
        "context manifest skipped fields", "context manifest context text",
        "context manifest missing token estimate null", "context manifest non-object token estimate null",
        "context manifest non-array items count zero",
        "context list parsed", "context list invalid count includes non-object entries",
        "context list skips non-object entries", "context list entry fields", "context list invalid fields",
        "context list defaults empty", "context list non-array invalid zero",
        "context verify parsed", "context verify counts and digest",
        "context verify manifests skip non-object entries", "context verify manifest fields",
        "context verify string-true manifest ok", "context verify string-false manifest ok false",
        "context verify issues skip non-object entries", "context verify issue fields",
        "context verify defaults empty", "context verify bool ok text and case sensitive fields",
        "context vm starts empty", "context vm accepts manifest", "context vm accepts verify and issues",
        "context vm accepts list", "context vm accept manifest clears issues", "context vm accept list clears issues",
        "context vm clear resets all", "context vm rejects null manifest",
        "context manifest non-object result null", "context list non-object result null",
        "context verify non-object result null", "context parser error envelope null", "context parser null result null",
    ):
        assert needle in tests, f"ContextViewTests 未覆盖 {needle}"



def test_context_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 24, f"ContextPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Context 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Context 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Context_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Context_NoIssues")' in page
    assert 'UxText.Format("UxCode_Context_VerifyFailedFormat"' in page
    assert "数据根：" not in page and "上下文服务未就绪" not in page
    # Domain/Context 没有 UI 字符串字面量（中文只在注释）；随页面迁移一并锁零。
    for p in DOMAIN.glob("*.cs"):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
