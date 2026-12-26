"""A-02：OfflineTaskPackagePage 接入 typed Domain/OfflineTaskPackage 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. OfflineTaskPackagePage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 S/Truth 边已退场。
2. export/inspect/verify/list/run-result/import-result/confirm/result-show/result-verify/result-list
   全部经 Domain/OfflineTaskPackage 的 typed view + parser + ViewModel；页面保留全部 OfflineTaskPackageService
   调用形态与 confirm/reason 入参。
3. Domain/OfflineTaskPackage 无 UI 依赖、无旧节点类型；文本助手只用 JsonElement，S/Truth/as 对象/is 数组/
   Count/ToJsonString 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_53 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段的默认值、invalid 原始 Count、issues 仅对象项、verify ok 的文本/Truth 双语义、
   result-show 的 human_confirm ToJsonString() ?? "null" 语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "OfflineTaskPackage"
PAGE = SRC / "NFStudio.App" / "Pages" / "OfflineTaskPackagePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "OfflineTaskPackagePage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "OfflineTaskPackageService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("OfflineTaskPackageText.cs", "OfflineTaskPackageViews.cs", "OfflineTaskPackageViewParser.cs",
                "OfflineTaskPackagePageViewModel.cs")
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
    assert not missing, f"zh-CN resw 缺少 OfflineTaskPackagePage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_offline_taskpackage_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 OfflineTaskPackage typed 领域文件 {name}"
    assert (TESTS / "OfflineTaskPackageViewTests.cs").is_file(), "缺少 OfflineTaskPackageViewTests"


def test_offline_taskpackage_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"OfflineTaskPackagePage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth("):
        assert edge not in page, f"OfflineTaskPackagePage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "OfflineTaskPackagePage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"


def test_offline_taskpackage_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.OfflineTaskPackage;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly OfflineTaskPackagePageViewModel _vm = new();",
        "OfflineTaskPackageViewParser.Export(r)", "OfflineTaskPackageViewParser.Inspect(r)",
        "OfflineTaskPackageViewParser.Verify(r)", "OfflineTaskPackageViewParser.List(r)",
        "OfflineTaskPackageViewParser.RunResult(r)", "OfflineTaskPackageViewParser.ImportResult(r)",
        "OfflineTaskPackageViewParser.Confirm(r)", "OfflineTaskPackageViewParser.ResultShow(r)",
        "OfflineTaskPackageViewParser.ResultVerify(r)", "OfflineTaskPackageViewParser.ResultList(r)",
        "_vm.AcceptExport(exp)", "_vm.AcceptInspect(ins)", "_vm.AcceptVerify(ver)",
        "_vm.AcceptList(list)", "_vm.AcceptRunResult(rr)", "_vm.AcceptImportResult(imp)",
        "_vm.AcceptConfirm(cf)", "_vm.AcceptResultShow(show)", "_vm.AcceptResultVerify(rv)",
        "_vm.AcceptResultList(rl)",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnInspect(sender, e); e.Handled = true; }",
        'var text = UxText.Format("UxCode_OfflineTaskPackage_FailureReasonFormat", msg);',
        'AutomationProperties.SetName(FailureReasonText, text)',
        "AutomationProperties.SetName(ExportResultText, ExportResultText.Text)",
        "AutomationProperties.SetName(VerifyResultText, VerifyResultText.Text)",
        "AutomationProperties.SetName(HumanConfirmText, HumanConfirmText.Text)",
        "AutomationProperties.SetName(ResultVerifyText, ResultVerifyText.Text)",
        "AutomationProperties.SetName(ImportResultText, ImportResultText.Text)",
        "AutomationProperties.SetName(ImportStatusText, ImportStatusText.Text)",
    ):
        assert needle in page, f"OfflineTaskPackagePage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    for parser_call in ("OfflineTaskPackageViewParser.Export(r)", "OfflineTaskPackageViewParser.Inspect(r)",
                        "OfflineTaskPackageViewParser.Verify(r)", "OfflineTaskPackageViewParser.List(r)",
                        "OfflineTaskPackageViewParser.RunResult(r)", "OfflineTaskPackageViewParser.ImportResult(r)",
                        "OfflineTaskPackageViewParser.Confirm(r)", "OfflineTaskPackageViewParser.ResultShow(r)",
                        "OfflineTaskPackageViewParser.ResultVerify(r)", "OfflineTaskPackageViewParser.ResultList(r)"):
        assert page.count(parser_call) == 1, f"每个成功路径应恰解析一次：{parser_call}"
    for accept_call in ("_vm.AcceptExport(exp)", "_vm.AcceptInspect(ins)", "_vm.AcceptVerify(ver)",
                        "_vm.AcceptList(list)", "_vm.AcceptRunResult(rr)", "_vm.AcceptImportResult(imp)",
                        "_vm.AcceptConfirm(cf)", "_vm.AcceptResultShow(show)", "_vm.AcceptResultVerify(rv)",
                        "_vm.AcceptResultList(rl)"):
        assert page.count(accept_call) == 1, f"每个成功路径应恰接受一次 typed view：{accept_call}"
    unavailable = 'if (_svc.OfflineTaskPackage is null) { ErrorText.Text = UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady"); return; }'
    assert page.count(unavailable) == 10, "10 个操作入口都应保留 OfflineTaskPackageService 未就绪分支"
    for service_call in (
        'var r = _svc.OfflineTaskPackage.Export(TaskIdBox.Text ?? "", CallIdBox.Text ?? "", ExportOutBox.Text ?? "",',
        'ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");',
        'var r = _svc.OfflineTaskPackage.Inspect(ZipPathBox.Text ?? "");',
        'var r = _svc.OfflineTaskPackage.Verify(ZipPathBox.Text ?? "");',
        "var r = _svc.OfflineTaskPackage.List();",
        'var r = _svc.OfflineTaskPackage.RunResult(ZipPathBox.Text ?? "", RunIdBox.Text ?? "");',
        'var r = _svc.OfflineTaskPackage.ImportResult(ZipPathBox.Text ?? "", ResultPathBox.Text ?? "",',
        'ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");',
        'var r = _svc.OfflineTaskPackage.Confirm(ResultIdBox.Text ?? "", ConfirmByBox.Text ?? "", ReasonBox.Text ?? "",',
        "ConfirmCheck.IsChecked == true);",
        'var r = _svc.OfflineTaskPackage.ResultShow(ResultIdBox.Text ?? "");',
        'var r = _svc.OfflineTaskPackage.ResultVerify(ResultIdBox.Text ?? "");',
        "var r = _svc.OfflineTaskPackage.ResultList();",
    ):
        assert service_call in page, f"OfflineTaskPackagePage 未保留同一 OfflineTaskPackageService 调用：{service_call}"
    for gate in (
        'if (!r.Ok) { ExportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ExportFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_InspectFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_VerifyCallFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ListFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_RunResultFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_OfflineTaskPackage_ImportRejectedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { HumanConfirmText.Text = UxText.Format("UxCode_OfflineTaskPackage_ConfirmRejectedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ReadResultFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultVerifyCallFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ResultVerifyText.Text = UxText.Format("UxCode_OfflineTaskPackage_ResultListFailedFormat", Err(r)); ShowError(r); return; }',
    ):
        assert gate in page, f"OfflineTaskPackagePage 失败分支口径丢失：{gate}"


def test_offline_taskpackage_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "OfflineTaskPackageService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["OfflineTaskPackagePageViewModel.cs"].count("Microsoft.UI") == 0
    assert "Json" not in texts["OfflineTaskPackagePageViewModel.cs"], "ViewModel 不应接触 JSON 类型"

    helper = texts["OfflineTaskPackageText.cs"]
    for needle in (
        "public static class OfflineTaskPackageText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        'string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase)',
        "Object(JsonElement parent, string name)",
        "CompactOr(JsonElement parent, string name, string fallback)",
        "ArrayItems(JsonElement parent, string name)", "ObjectItems(JsonElement parent, string name)",
        "ArrayCount(JsonElement parent, string name)",
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in helper, f"OfflineTaskPackageText 缺 {needle}"

    views = texts["OfflineTaskPackageViews.cs"]
    for name in (
        "OfflineTaskPackageExportView", "OfflineTaskPackageSummaryView", "OfflineTaskPackageEntryView",
        "OfflineTaskPackageInspectView", "OfflineTaskPackageIssueView", "OfflineTaskPackageVerifyView",
        "OfflineTaskPackagePackageView", "OfflineTaskPackageListView", "OfflineTaskPackageRunResultView",
        "OfflineTaskPackageHumanConfirmView", "OfflineTaskPackageImportResultView", "OfflineTaskPackageConfirmView",
        "OfflineTaskPackageResultShowView", "OfflineTaskPackageResultVerifyView", "OfflineTaskPackageResultEntryView",
        "OfflineTaskPackageResultListView",
    ):
        assert f"public sealed record {name}" in views, f"OfflineTaskPackageViews 缺 typed record {name}"
    for needle in (
        "public OfflineTaskPackageSummaryView? Summary { get; init; }",
        "public OfflineTaskPackageHumanConfirmView? HumanConfirm { get; init; }",
        'public string HumanConfirmJson { get; init; } = "null";',
        "public bool OkValue { get; init; }",
        "public int InvalidCount { get; init; }",
        "public bool HumanConfirmedValue { get; init; }",
        "public IReadOnlyList<OfflineTaskPackageEntryView> Entries { get; init; } = Array.Empty<OfflineTaskPackageEntryView>();",
        "public IReadOnlyList<OfflineTaskPackageIssueView> Issues { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();",
        "public IReadOnlyList<OfflineTaskPackagePackageView> Packages { get; init; } = Array.Empty<OfflineTaskPackagePackageView>();",
        "public IReadOnlyList<OfflineTaskPackageIssueView> Invalid { get; init; } = Array.Empty<OfflineTaskPackageIssueView>();",
        "public IReadOnlyList<OfflineTaskPackageResultEntryView> Results { get; init; } = Array.Empty<OfflineTaskPackageResultEntryView>();",
        'public string RecomputedPackageDigest { get; init; } = "";',
        'public string HumanConfirmed { get; init; } = "";',
        'public string FilesChecked { get; init; } = "";',
    ):
        assert needle in views, f"OfflineTaskPackageViews 缺 {needle}"

    parser = texts["OfflineTaskPackageViewParser.cs"]
    for needle in (
        "public static class OfflineTaskPackageViewParser",
        "public static OfflineTaskPackageExportView? Export(CoreResponse response)",
        "public static OfflineTaskPackageInspectView? Inspect(CoreResponse response)",
        "public static OfflineTaskPackageVerifyView? Verify(CoreResponse response)",
        "public static OfflineTaskPackageListView? List(CoreResponse response)",
        "public static OfflineTaskPackageRunResultView? RunResult(CoreResponse response)",
        "public static OfflineTaskPackageImportResultView? ImportResult(CoreResponse response)",
        "public static OfflineTaskPackageConfirmView? Confirm(CoreResponse response)",
        "public static OfflineTaskPackageResultShowView? ResultShow(CoreResponse response)",
        "public static OfflineTaskPackageResultVerifyView? ResultVerify(CoreResponse response)",
        "public static OfflineTaskPackageResultListView? ResultList(CoreResponse response)",
        "OfflineTaskPackageText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'Summary = OfflineTaskPackageText.Object(r, "summary") is { } s ? ParseSummary(s) : null',
        'Entries = OfflineTaskPackageText.ObjectItems(r, "entries").Select(ParseEntry).ToList()',
        'Ok = OfflineTaskPackageText.Text(r, "ok")',
        'OkValue = OfflineTaskPackageText.Truth(r, "ok")',
        'InvalidCount = OfflineTaskPackageText.ArrayCount(r, "invalid")',
        'Packages = OfflineTaskPackageText.ObjectItems(r, "packages").Select(ParsePackage).ToList()',
        'Invalid = OfflineTaskPackageText.ObjectItems(r, "invalid").Select(ParseIssue).ToList()',
        'HumanConfirmed = OfflineTaskPackageText.Text(r, "human_confirmed")',
        'HumanConfirmedValue = OfflineTaskPackageText.Truth(r, "human_confirmed")',
        'HumanConfirm = OfflineTaskPackageText.Object(r, "human_confirm") is { } hc ? ParseHumanConfirm(hc) : null',
        'HumanConfirmJson = OfflineTaskPackageText.CompactOr(r, "human_confirm", "null")',
        'Results = OfflineTaskPackageText.ObjectItems(r, "results").Select(ParseResultEntry).ToList()',
        ".Select(ParseIssue).ToList()", ".Select(ParseResultEntry).ToList()",
        ".Select(ParseEntry).ToList()", ".Select(ParsePackage).ToList()",
    ):
        assert needle in parser, f"OfflineTaskPackageViewParser 缺 {needle}"

    vm = texts["OfflineTaskPackagePageViewModel.cs"]
    for needle in (
        "public sealed class OfflineTaskPackagePageViewModel",
        "public OfflineTaskPackageExportView? LastExport { get; private set; }",
        "public OfflineTaskPackageInspectView? LastInspect { get; private set; }",
        "public OfflineTaskPackageVerifyView? LastVerify { get; private set; }",
        "public OfflineTaskPackageListView? LastList { get; private set; }",
        "public OfflineTaskPackageRunResultView? LastRunResult { get; private set; }",
        "public OfflineTaskPackageImportResultView? LastImportResult { get; private set; }",
        "public OfflineTaskPackageConfirmView? LastConfirm { get; private set; }",
        "public OfflineTaskPackageResultShowView? LastResultShow { get; private set; }",
        "public OfflineTaskPackageResultVerifyView? LastResultVerify { get; private set; }",
        "public OfflineTaskPackageResultListView? LastResultList { get; private set; }",
        "public void AcceptExport(OfflineTaskPackageExportView view)",
        "public void AcceptInspect(OfflineTaskPackageInspectView view)",
        "public void AcceptVerify(OfflineTaskPackageVerifyView view)",
        "public void AcceptList(OfflineTaskPackageListView view)",
        "public void AcceptRunResult(OfflineTaskPackageRunResultView view)",
        "public void AcceptImportResult(OfflineTaskPackageImportResultView view)",
        "public void AcceptConfirm(OfflineTaskPackageConfirmView view)",
        "public void AcceptResultShow(OfflineTaskPackageResultShowView view)",
        "public void AcceptResultVerify(OfflineTaskPackageResultVerifyView view)",
        "public void AcceptResultList(OfflineTaskPackageResultListView view)",
        "ArgumentNullException.ThrowIfNull(view)",
        "public void Clear()",
    ):
        assert needle in vm, f"OfflineTaskPackagePageViewModel 缺 {needle}"


def test_offline_taskpackage_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnBack", "OnConfirm", "OnExport", "OnHelp", "OnImportResult", "OnInspect", "OnList",
        "OnPageKeyDown", "OnResultList", "OnResultShow", "OnResultVerify", "OnRunResult", "OnVerify", "OnZipKeyDown",
    }), f"OfflineTaskPackagePage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code or f"private async void {handler}(" in page, f"OfflineTaskPackagePage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "TaskIdBox", "CallIdBox", "ExportOutBox", "ExportReasonBox", "ExportConfirmCheck",
        "ExportButton", "ExportResultText", "ZipPathBox", "RunIdBox", "InspectButton", "VerifyButton", "ListButton",
        "RunResultButton", "VerifyResultText", "PackageList", "ResultPathBox", "ImportReasonBox", "ImportConfirmCheck",
        "ImportButton", "ImportResultText", "ImportStatusText", "ResultIdBox", "ConfirmByBox", "ReasonBox",
        "ConfirmCheck", "ConfirmButton", "HumanConfirmText", "ResultShowButton", "ResultVerifyButton",
        "ResultListButton", "HelpButton", "ResultVerifyText", "ResultList", "ErrorText", "FailureReasonText", "HelpText",
    ):
        assert f'x:Name="{control}"' in xaml, f"OfflineTaskPackagePage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "V6-53", "PackageList", "ResultList", "OnRunResult", "OnResultVerify", "OnResultList"):
        assert token in xaml or token in page, f"OfflineTaskPackagePage 缺 v6_53 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.LiveSetting" in xaml
    for anchor in (
        "V6-53 CCOS 离线任务包 Studio 页（静态面）",
        "task-package-export / task-package-inspect / task-package-verify / task-package-list /",
        "task-package-run-result / task-package-import-result / task-package-confirm /",
        "task-package-result-show / task-package-result-verify / task-package-result-list。",
        " · inspect/verify/list/run-result/result-* 只读零写；export/import-result/confirm 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）",
        " · import 后 status=pending_confirmation（不是 confirmed）；confirm 必须由人显式给 by（机器/模型/自动身份被拒 NF-OTP-052）；确认永久保留（改签 NF-OTP-047）",
        "数据根：", "失败原因与修复：",
        "帮助已切换；离线任务包 zip 往返；错包与摘要不符拒收零写；机器结果不能自确认；确认永久保留",
        "核心服务未就绪",
        "导出失败（零写或拒绝覆盖）：", "已导出离线任务包：",
        " · package_digest=", " · task_digest=", " · context_digest=", " · profile_digest=",
        " · zip_path=", " · zip_sha256=", " · zip_bytes=", " · files=", " · inputs=", " · already=", " · export_digest=",
        "检查失败（坏 zip/路径穿越/重名/超限 拒）：", "检查 ok=true：",
        " · file_count=", " · input_count=", " · inspect_digest=",
        "复核调用失败：", "复核 ok=", " recomputed=", " · files_checked=", " · inputs_checked=", " · verify_digest=",
        "复核未通过（ok=false）：包被改/缺件/摘要不符；拒收", "[ISSUE] ", " @ ", " · fix=",
        "列出离线任务包失败：", "已存离线任务包 ", " 个 · invalid=", " · list_digest=",
        " · digest=", " · task=", " · zip=", " · bytes=", "[INVALID] ",
        "run-result 失败（机器结果不产/不写）：", "机器结果（未写盘、未确认）：id=",
        "这是机器结果：status=completed、human_confirm=null；只有显式 confirm 才能变成 confirmed。",
        " · result_digest=", " · output_digest=", " · provider=", " · model=",
        "导回被拒（零写；错包/错摘要/无效输出/机器自确认均拒收）：", "已导回离线任务结果：",
        " · accepted=", " · status=", " · human_confirmed=", " · result_path=", " · import_digest=",
        "status=confirmed：已有人工确认记录（confirmed_by=", "）；重复 import 不降级。",
        "status=pending_confirmation：accepted=true 只表示摘要/输出校验通过并保存，尚未人工确认，不能当作 confirmed；请由人显式确认。",
        "人工确认被拒（零写）：", "人工确认 status=", " · confirmed_by=", " · at=", " · reason=", " · confirm_digest=",
        " · confirmation_path=", " · receipt_digest=",
        "读取结果失败（缺/被改/确认不一致）：", " · human_confirm=",
        "结果复核调用失败：", "结果复核 ok=", " · confirm_digest=",
        "列出结果失败：", "已导入任务结果 ", " 条 · invalid=", " · confirmed_by=", " · package=", " · path=",
        "未跑",
    ):
        assert anchor in page or anchor in copy, f"OfflineTaskPackagePage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnZipKeyDown", "OnHelp", "ShowError", "ClearErrors", "OnExport",
                   "OnInspect", "OnVerify", "OnList", "OnRunResult", "OnImportResult", "OnConfirm",
                   "OnResultShow", "OnResultVerify", "OnResultList"):
        assert method in page, f"OfflineTaskPackagePage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "Frame.CanGoBack", "VirtualKey.Enter", "ErrorText.Text", "FailureReasonText.Text",
        "PackageList.Items", "ResultList.Items", "ExportConfirmCheck.IsChecked == true",
        "ImportConfirmCheck.IsChecked == true", "ConfirmCheck.IsChecked == true",
        "AutomationProperties.SetName(ErrorText, ErrorText.Text)",
        "AutomationProperties.SetName(ImportStatusText, ImportStatusText.Text)",
    ):
        assert anchor in page, f"OfflineTaskPackagePage 缺旧行为锚点 {anchor}"


def test_offline_taskpackage_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.OfflineTaskPackageViewTests.Run(Check);" in program, "Program.cs 未接 OfflineTaskPackageViewTests"
    tests = _read(TESTS / "OfflineTaskPackageViewTests.cs")
    for needle in (
        "OfflineTaskPackageViewTests", "LegacyS", "LegacyTruth",
        "OfflineTaskPackageText.Text", "OfflineTaskPackageText.Truth", "OfflineTaskPackageText.Object",
        "OfflineTaskPackageText.CompactOr", "OfflineTaskPackageText.ArrayItems",
        "OfflineTaskPackageText.ObjectItems", "OfflineTaskPackageText.ArrayCount", "OfflineTaskPackageText.Root",
        "OfflineTaskPackageViewParser.Export", "OfflineTaskPackageViewParser.Inspect",
        "OfflineTaskPackageViewParser.Verify", "OfflineTaskPackageViewParser.List",
        "OfflineTaskPackageViewParser.RunResult", "OfflineTaskPackageViewParser.ImportResult",
        "OfflineTaskPackageViewParser.Confirm", "OfflineTaskPackageViewParser.ResultShow",
        "OfflineTaskPackageViewParser.ResultVerify", "OfflineTaskPackageViewParser.ResultList",
        "OfflineTaskPackagePageViewModel", "AcceptExport", "AcceptInspect", "AcceptVerify", "AcceptList",
        "AcceptRunResult", "AcceptImportResult", "AcceptConfirm", "AcceptResultShow",
        "AcceptResultVerify", "AcceptResultList", "AcceptExport(null!)", "AcceptResultList(null!)", "Clear()",
        "offline text matches legacy S", "offline text json null empty",
        "offline truth matches legacy", "offline object helper",
        "offline compact matches legacy ToJsonString", "offline compact missing fallback",
        "offline array items keeps all elements", "offline array items scalar reads empty",
        "offline object items skips non-object", "offline array count raw",
        "offline root object element", "offline root array null", "offline root error envelope null",
        "offline export parsed", "offline export defaults empty",
        "offline inspect parsed", "offline inspect summary parsed", "offline inspect entries skip non-object",
        "offline inspect non-object summary entries",
        "offline verify parsed", "offline verify ok text truth", "offline verify string truth true",
        "offline verify number ok text not truth", "offline verify issues skip non-object",
        "offline list parsed", "offline list invalid count raw", "offline list invalid skips non-object",
        "offline list packages skip non-object",
        "offline runresult parsed", "offline runresult null human_confirm text empty",
        "offline importresult parsed", "offline importresult confirmed text truth",
        "offline importresult pending not confirmed", "offline importresult number truth false",
        "offline importresult non-object human_confirm null",
        "offline confirm parsed", "offline confirm non-object human_confirm null",
        "offline resultshow parsed", "offline resultshow human_confirm compact json",
        "offline resultshow null human_confirm display null", "offline resultshow string human_confirm json quoted",
        "offline resultverify parsed", "offline resultverify ok text truth",
        "offline resultverify number ok text not truth", "offline resultverify issues skip non-object",
        "offline resultlist parsed", "offline resultlist invalid count raw objects only",
        "offline resultlist results skip non-object",
        "offline vm starts empty", "offline vm accepts export", "offline vm accepts inspect",
        "offline vm accepts verify", "offline vm accepts list", "offline vm accepts run result",
        "offline vm accepts import result", "offline vm accepts confirm", "offline vm accepts result show",
        "offline vm accepts result verify", "offline vm accepts result list",
        "offline vm rejects null export", "offline vm rejects null list", "offline vm clear resets state",
        "offline parser export error envelope null", "offline parser resultlist error envelope null",
        "offline parser export null result null", "offline parser resultlist null result null",
        "offline parser export non-object result null", "offline parser resultlist non-object result null",
    ):
        assert needle in tests, f"OfflineTaskPackageViewTests 未覆盖 {needle}"


def test_offline_taskpackage_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    en = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_EN).getroot().findall("data")}
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 31, f"OfflineTaskPackagePage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"OfflineTaskPackage 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"OfflineTaskPackage 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not re.search(r"[\u4e00-\u9fff]", en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_OfflineTaskPackage_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady")' in page
    assert 'UxText.Format("UxCode_OfflineTaskPackage_ExportResultFormat"' in page
    assert 'UxText.Format("UxCode_OfflineTaskPackage_IssueLineFormat"' in page
    assert 'UxText.Format("UxCode_OfflineTaskPackage_InvalidLineFormat"' in page
    # Domain/OfflineTaskPackage 只有中文注释，没有 UI 字符串字面量需要 CoreUxText 路由。
    literal = re.compile(r'"(?:[^"\\]|\\.)*"')
    for name in DOMAIN_FILES:
        leftovers = [m.group(0) for m in literal.finditer(_read(DOMAIN / name)) if re.search(r"[\u4e00-\u9fff]", m.group(0))]
        assert not leftovers, f"Domain/OfflineTaskPackage/{name} 仍有 CJK UI 字面量: {leftovers[:3]}"
