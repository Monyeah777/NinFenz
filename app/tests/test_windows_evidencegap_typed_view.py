"""A-02：EvidenceGapPage 接入 typed Domain/EvidenceGap 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. EvidenceGapPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 _lastReport 字段、Arr 助手与 S 边已退场。
2. audit/show/list/link 全部经 Domain/EvidenceGap 的 typed view + parser + EvidenceGapPageViewModel；
   页面保留全部 EvidenceGapService 调用形态与候选/提交/内联入参。
3. Domain/EvidenceGap 无 UI 依赖、无旧节点类型；文本助手只用 JsonElement，S/as 对象/is 数组/Count/
   ToJsonString 语义保留；citations 的 Arr 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_55 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段、非数组、混合数组（非对象为空字段）、fix_target 子对象、
   link.claim_ref / link.report、list.invalid 原始 Count 的读取语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "EvidenceGap"
PAGE = SRC / "NFStudio.App" / "Pages" / "EvidenceGapPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "EvidenceGapPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("EvidenceGapText.cs", "EvidenceGapViews.cs", "EvidenceGapViewParser.cs", "EvidenceGapPageViewModel.cs")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CORE_UX_REF = re.compile(r'CoreUxText\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*texts: str) -> str:
    """P1-4：经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys: list[str] = []
    for text in texts:
        keys += UX_REF.findall(text)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 EvidenceGap 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_evidencegap_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 EvidenceGap typed 领域文件 {name}"
    assert (TESTS / "EvidenceGapViewTests.cs").is_file(), "缺少 EvidenceGapViewTests"


def test_evidencegap_page_has_no_json_types_or_legacy_helpers() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"EvidenceGapPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static string Arr(", "private static bool Truth("):
        assert edge not in page, f"EvidenceGapPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "EvidenceGapPage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert "_lastReport" not in page, "旧 _lastReport JSON 状态字段应已迁入 EvidenceGapPageViewModel"
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Arr(" not in page, "页面不应再调用旧 Arr() 助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"
    assert "?[\"" not in page, "页面仍按 JSON 节点下标取值"


def test_evidencegap_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.EvidenceGap;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly EvidenceGapPageViewModel _vm = new();",
        "EvidenceGapViewParser.Report(r)", "EvidenceGapViewParser.Link(r)",
        "EvidenceGapViewParser.Listing(r)",
        "_vm.AcceptReport(c)", "_vm.AcceptLink(c)", "_vm.AcceptListing(listing)",
        "var g = _vm.GapAt(idx);",
        "private void RenderReport(EvidenceGapReportView? c)",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnAudit(sender, e); e.Handled = true; }",
        'AutomationProperties.SetName(JumpText, UxText.Format("UxCode_EvidenceGap_JumpTargetNameFormat",',
        'UxText.Format("UxCode_EvidenceGap_JumpTextFormat", t?.Line, t?.Span, t?.TextPath,',
    ):
        assert needle in page, f"EvidenceGapPage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    assert page.count("EvidenceGapViewParser.Report(r)") == 2, "audit/show 成功路径应各解析 report 一次"
    assert page.count("EvidenceGapViewParser.Link(r)") == 1
    assert page.count("EvidenceGapViewParser.Listing(r)") == 1
    assert page.count("_vm.AcceptReport(") == 1 and page.count("_vm.AcceptLink(") == 1 and page.count("_vm.AcceptListing(") == 1
    assert page.count("_vm.GapAt(") == 1
    assert page.count('if (_svc.EvidenceGap is null) { ErrorText.Text = UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady"); return; }') == 4, "4 个操作入口都应保留 EvidenceGapService 未就绪分支"
    for service_call in (
        "if (cid.Length > 0) r = _svc.EvidenceGap.AuditCandidate(cid);",
        "else if (sid.Length > 0) r = _svc.EvidenceGap.AuditSubmission(sid);",
        "else r = _svc.EvidenceGap.AuditText(txt);",
        'var r = _svc.EvidenceGap.LinkCandidate(CandidateIdBox.Text ?? "", GapIdBox.Text ?? "", ClaimIdBox.Text ?? "", LedgerIdBox.Text ?? "",',
        'ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");',
        'var r = _svc.EvidenceGap.Show(ReportIdBox.Text ?? "");',
        'var r = _svc.EvidenceGap.List(CandidateIdBox.Text ?? "");',
    ):
        assert service_call in page, f"EvidenceGapPage 未保留同一 EvidenceGapService 调用：{service_call}"
    for gate in (
        'if (!r.Ok) { AuditSummaryText.Text = UxText.Get("UxCode_EvidenceGap_AuditFailedPrefix") + Err(r); ShowError(r); return; }',
        'if (!r.Ok) { LinkResultText.Text = UxText.Get("UxCode_EvidenceGap_LinkRejectedPrefix") + Err(r); ShowError(r); return; }',
        'if (!r.Ok) { ReportDetailText.Text = UxText.Get("UxCode_EvidenceGap_ReportUnavailablePrefix") + Err(r); ShowError(r); return; }',
        'if (!r.Ok) { ReportDetailText.Text = UxText.Get("UxCode_EvidenceGap_ListFailedPrefix") + Err(r); ShowError(r); return; }',
    ):
        assert gate in page, f"EvidenceGapPage 失败分支口径丢失：{gate}"


def test_evidencegap_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "EvidenceGapService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["EvidenceGapPageViewModel.cs"].count("Microsoft.UI") == 0

    helper = texts["EvidenceGapText.cs"]
    for needle in (
        "public static class EvidenceGapText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)",
        "Object(JsonElement parent, string name)",
        "ArrayItems(JsonElement parent, string name)", "ArrayCount(JsonElement parent, string name)",
        "JsonLiteral(JsonElement parent, string name, string fallback)",
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in helper, f"EvidenceGapText 缺 {needle}"

    views = texts["EvidenceGapViews.cs"]
    for name in (
        "EvidenceGapSubjectView", "EvidenceGapSummaryView", "EvidenceGapSpanView", "EvidenceGapAssertionView",
        "EvidenceGapFixTargetView", "EvidenceGapGapView", "EvidenceGapReportView", "EvidenceGapClaimRefView",
        "EvidenceGapLinkResultView", "EvidenceGapReportListItemView", "EvidenceGapLinkListItemView",
        "EvidenceGapInvalidView", "EvidenceGapListView",
    ):
        assert f"public sealed record {name}" in views, f"EvidenceGapViews 缺 typed record {name}"
    for needle in (
        "public EvidenceGapSpanView? Span { get; init; }",
        'public string Citations { get; init; } = "[]";',
        "public EvidenceGapFixTargetView? FixTarget { get; init; }",
        "public EvidenceGapSubjectView? Subject { get; init; }",
        "public EvidenceGapSummaryView? Summary { get; init; }",
        "public IReadOnlyList<EvidenceGapAssertionView> Assertions { get; init; } = Array.Empty<EvidenceGapAssertionView>();",
        "public IReadOnlyList<EvidenceGapGapView> Gaps { get; init; } = Array.Empty<EvidenceGapGapView>();",
        "public EvidenceGapClaimRefView? ClaimRef { get; init; }",
        "public EvidenceGapReportView? Report { get; init; }",
        "public int InvalidCount { get; init; }",
        "public IReadOnlyList<EvidenceGapReportListItemView> Reports { get; init; } = Array.Empty<EvidenceGapReportListItemView>();",
        "public IReadOnlyList<EvidenceGapLinkListItemView> Links { get; init; } = Array.Empty<EvidenceGapLinkListItemView>();",
        "public IReadOnlyList<EvidenceGapInvalidView> Invalid { get; init; } = Array.Empty<EvidenceGapInvalidView>();",
    ):
        assert needle in views, f"EvidenceGapViews 缺 {needle}"

    parser = texts["EvidenceGapViewParser.cs"]
    for needle in (
        "public static class EvidenceGapViewParser",
        "public static EvidenceGapReportView? Report(CoreResponse response)",
        "public static EvidenceGapLinkResultView? Link(CoreResponse response)",
        "public static EvidenceGapListView? Listing(CoreResponse response)",
        "EvidenceGapText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'Span = EvidenceGapText.Object(a, "span") is { } sp ? ParseSpan(sp) : null',
        'Citations = EvidenceGapText.JsonLiteral(a, "citations", "[]")',
        'FixTarget = EvidenceGapText.Object(g, "fix_target") is { } t ? ParseFixTarget(t) : null',
        'Subject = EvidenceGapText.Object(r, "subject") is { } subject ? ParseSubject(subject) : null',
        'Summary = EvidenceGapText.Object(r, "summary") is { } summary ? ParseSummary(summary) : null',
        'Assertions = EvidenceGapText.ArrayItems(r, "assertions").Select(ParseAssertion).ToList()',
        'Gaps = EvidenceGapText.ArrayItems(r, "gaps").Select(ParseGap).ToList()',
        'ClaimRef = EvidenceGapText.Object(r, "claim_ref") is { } claimRef ? ParseClaimRef(claimRef) : null',
        'Report = EvidenceGapText.Object(r, "report") is { } report ? ParseReport(report) : null',
        'InvalidCount = EvidenceGapText.ArrayCount(r, "invalid")',
        'Reports = EvidenceGapText.ArrayItems(r, "reports").Select(ParseReportListItem).ToList()',
        'Links = EvidenceGapText.ArrayItems(r, "links").Select(ParseLinkListItem).ToList()',
        'Invalid = EvidenceGapText.ArrayItems(r, "invalid").Select(ParseInvalid).ToList()',
        ".Select(ParseAssertion).ToList()", ".Select(ParseGap).ToList()", ".Select(ParseReportListItem).ToList()",
        ".Select(ParseLinkListItem).ToList()", ".Select(ParseInvalid).ToList()",
    ):
        assert needle in parser, f"EvidenceGapViewParser 缺 {needle}"

    vm = texts["EvidenceGapPageViewModel.cs"]
    for needle in (
        "public sealed class EvidenceGapPageViewModel",
        "public EvidenceGapReportView? CurrentReport { get; private set; }",
        "public EvidenceGapListView? Listing { get; private set; }",
        "public EvidenceGapLinkResultView? LinkResult { get; private set; }",
        "public void AcceptReport(EvidenceGapReportView? report) => CurrentReport = report;",
        "public void AcceptListing(EvidenceGapListView? listing) => Listing = listing;",
        "public void AcceptLink(EvidenceGapLinkResultView? link) => LinkResult = link;",
        "public EvidenceGapGapView? GapAt(int index)",
        "var gaps = CurrentReport?.Gaps;",
        "if (gaps is null || index < 0 || index >= gaps.Count) return null;",
        "return gaps[index];",
        "public void Clear()",
    ):
        assert needle in vm, f"EvidenceGapPageViewModel 缺 {needle}"
    assert "Json" not in vm, "ViewModel 不应接触 JSON 类型"


def test_evidencegap_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnAudit", "OnBack", "OnCandidateKeyDown", "OnGapSelected", "OnHelp", "OnLink", "OnList",
        "OnPageKeyDown", "OnShow",
    }), f"EvidenceGapPage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code or f"private async void {handler}(" in page, f"EvidenceGapPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "AssertionsList", "AuditButton", "AuditSummaryText", "BackButton", "CandidateIdBox", "ClaimIdBox",
        "ConfirmCheck", "ErrorText", "FailureReasonText", "GapIdBox", "GapStateText", "GapsList",
        "HelpButton", "HelpText", "JumpText", "LedgerIdBox", "LinkButton", "LinkResultText", "ListButton",
        "ReasonBox", "ReportDetailText", "ReportIdBox", "ReportsList", "RootText", "ShowButton",
        "SubmissionIdBox", "TextInputBox",
    ):
        assert f'x:Name="{control}"' in xaml, f"EvidenceGapPage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "V6-55", "OnGapSelected", "OnAudit", "OnLink", "OnShow", "OnList", "OnHelp",
                  "needs_evidence", "supported", "confirmed", "待证", "一键跳转"):
        assert token in xaml or token in page, f"EvidenceGapPage 缺 v6_55 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.LiveSetting" in xaml
    for anchor in (
        "V6-55 证据缺口提示 Studio 页（静态面）：经 EvidenceGapService 调同一核心 op：",
        "evidence-gap-audit / evidence-gap-show / evidence-gap-list / evidence-gap-link。",
        "gaps 列表（reason/line/span/text/fix）与一键跳转目标（fix_target：record_path/target_path/link_cmd/recheck_cmd）；",
        "数据根：",
        " · audit/show/list 只读零写；link 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）",
        " · 无引用=needs_evidence 待证（不当事实）；接受门有 gaps→needs_evidence、target 不变、不入已确认；全部 supported 才可 accept/confirmed；link 只可绑定真实 verified claim + claim-evidence",
        "核心服务未就绪", "失败原因与修复：",
        "帮助已切换；无来源只列缺口不当事实；有 gaps 不能 accepted；link 只能绑真实 verified claim；WinUI 构建/UI smoke/读屏器未跑",
        "审计结果：report_id=", " · status=", " · ok=", " · report_digest=", " · subject=", " · total=",
        " · supported=", " · needs_evidence=", " · invalid_evidence=", " · gaps=",
        " · line=", " · span=", " · citations=", " · ",
        "[GAP] ", " · offset=", "..", " · fix=", " · jump=", " / ",
        "全部 supported（已证实）：可 candidate accept；accept 成功后才 confirmed",
        "存在 ", " 处证据缺口：needs_evidence 待证，不得 accepted/confirmed；选中缺口查看一键跳转并补真实来源",
        "逐句审计列表（", " 条）：state、kind、line、span、citations、正文",
        "证据缺口列表（", " 条）：gap id、reason、line、span、句文本、fix；选中跳转",
        "审计失败（零写）：",
        "一键跳转补来源：line=", " · path=", " · 候选记录 =", " · 待改文件=", " · claim ledgers 目录=",
        " · evidence 目录=", " · link_cmd: ", " · recheck_cmd: ", " · fix: ",
        "一键跳转目标：line ", " span ", " 候选记录 ", " 待改文件 ", "；只定位不改写正文",
        "补源被拒绝（零写）：", "已补源：link_id=", " · link_digest=", " · gap=", " · assertion=",
        " · already=", " · changed=", " · claim=", "@", " · evidence=", " · 重检 status=", " · gap_count=",
        " · report_id=", " · receipt_digest=",
        "报告不可用（被改/缺/改名）：", "已存报告复核通过：", "列清单失败：",
        '[REPORT] ', '[LINK] ', '[INVALID] ', " · links=", " · gaps=", " · subject=", ":",
        "证据缺口报告/链接 ", " 条 · invalid=", " · list_digest=",
        "未跑",
    ):
        assert anchor in page or anchor in copy, f"EvidenceGapPage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnCandidateKeyDown", "ShowError", "ClearErrors", "OnHelp", "RenderReport",
                   "OnAudit", "OnGapSelected", "OnLink", "OnShow", "OnList"):
        assert method in page, f"EvidenceGapPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "Frame.CanGoBack", "VirtualKey.Enter",
        "ErrorText.Text", "AuditSummaryText.Text", "GapStateText.Text", "JumpText.Text", "LinkResultText.Text",
        "ReportDetailText.Text", "AssertionsList.Items", "GapsList.Items", "ReportsList.Items",
        "ConfirmCheck.IsChecked == true", 'CandidateIdBox.Text ?? ""', 'ReportIdBox.Text ?? ""',
        '(CandidateIdBox.Text ?? "").Trim()', '(SubmissionIdBox.Text ?? "").Trim()',
    ):
        assert anchor in page, f"EvidenceGapPage 缺旧行为锚点 {anchor}"
    assert "fix_target" in page and "link_cmd" in copy and "recheck_cmd" in copy


def test_evidencegap_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.EvidenceGapViewTests.Run(Check);" in program, "Program.cs 未接 EvidenceGapViewTests"
    tests = _read(TESTS / "EvidenceGapViewTests.cs")
    for needle in (
        "EvidenceGapViewTests", "LegacyS", "LegacyArr",
        "EvidenceGapText.Text", "EvidenceGapText.Object", "EvidenceGapText.ArrayItems",
        "EvidenceGapText.ArrayCount", "EvidenceGapText.JsonLiteral", "EvidenceGapText.Root",
        "EvidenceGapViewParser.Report", "EvidenceGapViewParser.Link", "EvidenceGapViewParser.Listing",
        "EvidenceGapPageViewModel", "AcceptReport", "AcceptListing", "AcceptLink", "AcceptReport(null)", "GapAt", "Clear()",
        "evidencegap text matches legacy S", "evidencegap text json null empty",
        "evidencegap object helper", "evidencegap array items keeps all elements",
        "evidencegap array items scalar reads empty", "evidencegap array items non-array empty",
        "evidencegap array count raw", "evidencegap json literal matches legacy Arr",
        "evidencegap root object element", "evidencegap root array null", "evidencegap root error envelope null",
        "evidencegap report parsed", "evidencegap report subject parsed", "evidencegap report summary needs invalid gaps",
        "evidencegap assertion fields", "evidencegap assertion span start end",
        "evidencegap assertion citations compact", "evidencegap assertion missing span null citations empty",
        "evidencegap gap id reason line", "evidencegap gap offsets text fix",
        "evidencegap fix_target line span text_path", "evidencegap fix_target record target path",
        "evidencegap fix_target ledgers evidence dirs", "evidencegap fix_target link recheck cmds",
        "evidencegap report defaults empty", "evidencegap report missing subject summary null",
        "evidencegap report non-object subject summary null", "evidencegap report non-array lists empty",
        "evidencegap report assertions keep non-object entries", "evidencegap assertion non-object span null",
        "evidencegap assertion string citations json", "evidencegap report gaps keep non-object entries",
        "evidencegap assertion null citations empty literal", "evidencegap assertion number citations literal",
        "evidencegap link parsed", "evidencegap link claim_ref ids", "evidencegap link nested report",
        "evidencegap link defaults empty", "evidencegap link non-object claim_ref report null",
        "evidencegap listing parsed", "evidencegap listing count digest invalid count raw", "evidencegap listing report subject",
        "evidencegap listing link fields", "evidencegap listing invalid keeps all entries",
        "evidencegap listing invalid non-object reads empty", "evidencegap listing defaults empty",
        "evidencegap listing non-array invalid count zero", "evidencegap listing non-object subject null",
        "evidencegap vm starts empty", "evidencegap vm accepts report", "evidencegap vm gap at index",
        "evidencegap vm gap at out of range null", "evidencegap vm accepts listing", "evidencegap vm accepts link",
        "evidencegap vm accept link keeps current report", "evidencegap vm accepts null report",
        "evidencegap vm clear resets state", "evidencegap vm clear gaps null",
        "evidencegap parser report error envelope null", "evidencegap parser link error envelope null",
        "evidencegap parser listing error envelope null", "evidencegap parser report null result null",
        "evidencegap report non-object result null", "evidencegap link non-object result null",
        "evidencegap listing non-object result null",
    ):
        assert needle in tests, f"EvidenceGapViewTests 未覆盖 {needle}"


def test_evidencegap_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 19, f"EvidenceGapPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"EvidenceGap 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"EvidenceGap 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_EvidenceGap_RootTextFormat"' in page
    assert 'UxText.Format("UxCode_EvidenceGap_AuditSummaryFormat"' in page
    assert 'UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady")' in page
    assert 'UxText.Format("UxCode_EvidenceGap_JumpTextFormat"' in page
    assert 'UxText.Format("UxCode_EvidenceGap_LinkedFormat"' in page
    assert "数据根：" not in page and "核心服务未就绪" not in page and "一键跳转补来源" not in page
    assert "审计结果：report_id" not in page
