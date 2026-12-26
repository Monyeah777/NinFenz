"""A-02：LocalModelPage 接入 typed Domain/LocalModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. LocalModelPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 _providers/_runs 字段、Arr 助手与 S 边已退场。
2. save/list/show/check/run/list-runs/show-run/verify 全部经 Domain/LocalModel 的 typed view + parser +
   LocalModelPageViewModel；页面保留全部 LocalModelService 调用形态与 confirm/reason 入参。
3. Domain/LocalModel 无 UI 依赖、无旧节点类型；文本助手只用 JsonElement，S/Arr/as 对象/is JsonArray/Count/
   ToJsonString/strict bool 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_51 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段、非数组、混合数组（valid 对象过滤、invalid 原始 Count）、
   env_allowlist 文本、usage/network/output 缺省值、verify ok 文本/strict 双语义的读取语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "LocalModel"
PAGE = SRC / "NFStudio.App" / "Pages" / "LocalModelPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "LocalModelPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("LocalModelText.cs", "LocalModelViews.cs", "LocalModelViewParser.cs", "LocalModelPageViewModel.cs")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """I-02 G1：旧中文锚点改从 zh-CN resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 LocalModel 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_localmodel_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 LocalModel typed 领域文件 {name}"
    assert (TESTS / "LocalModelViewTests.cs").is_file(), "缺少 LocalModelViewTests"


def test_localmodel_page_has_no_json_types_or_legacy_helpers() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"LocalModelPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static string Arr(", "private static bool Truth("):
        assert edge not in page, f"LocalModelPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "LocalModelPage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert "_providers" not in page and "_runs" not in page, "旧 _providers/_runs JSON 状态字段应已迁入 LocalModelPageViewModel"
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Arr(" not in page, "页面不应再调用旧 Arr() 助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"
    assert "?[\"" not in page, "页面仍按 JSON 节点下标取值"


def test_localmodel_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.LocalModel;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly LocalModelPageViewModel _vm = new();",
        "LocalModelViewParser.Provider(r)", "LocalModelViewParser.Listing(r)",
        "LocalModelViewParser.Check(r)", "LocalModelViewParser.Run(r)",
        "LocalModelViewParser.RunRecord(r)", "LocalModelViewParser.RunListing(r)",
        "LocalModelViewParser.Verify(r)",
        "_vm.AcceptProvider(view)", "_vm.AcceptProviderList(listing)", "_vm.AcceptCheck(view)",
        "_vm.AcceptRun(view)", "_vm.AcceptRunList(listing)", "_vm.AcceptVerify(view)",
        "_vm.ProviderIds.Count", "_vm.ProviderIdAt(i)", "_vm.RunIds.Count", "_vm.RunIdAt(i)",
        "_vm.Clear()",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnCheck(sender, e); e.Handled = true; }",
        "if (e.Key == VirtualKey.Enter) { OnRunShow(sender, e); e.Handled = true; }",
        'AutomationProperties.SetName(CheckResultText, CheckResultText.Text)',
        'AutomationProperties.SetName(RunResultText, RunResultText.Text)',
        'AutomationProperties.SetName(VerifyText, VerifyText.Text)',
    ):
        assert needle in page, f"LocalModelPage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    assert page.count("LocalModelViewParser.Provider(r)") == 2, "save/show 成功路径应各解析 provider 一次"
    assert page.count("LocalModelViewParser.Listing(r)") == 1
    assert page.count("LocalModelViewParser.Check(r)") == 1
    assert page.count("LocalModelViewParser.Run(r)") == 1
    assert page.count("LocalModelViewParser.RunRecord(r)") == 1
    assert page.count("LocalModelViewParser.RunListing(r)") == 1
    assert page.count("LocalModelViewParser.Verify(r)") == 1
    assert page.count("_vm.AcceptProvider(view)") == 2, "save/show 成功路径应各接受 provider 一次"
    assert page.count("_vm.AcceptProviderList(") == 1 and page.count("_vm.AcceptRunList(") == 1
    assert page.count("_vm.AcceptCheck(") == 1 and page.count("_vm.AcceptVerify(") == 1
    assert page.count("_vm.AcceptRun(view)") == 2, "run/show-run 成功路径应各接受 run 一次"
    assert page.count("_vm.Clear()") == 1
    assert page.count('if (_svc.LocalModels is null) { ErrorText.Text = UxText.Get("UxCode_LocalModel_CoreServiceNotReady"); return; }') == 8, "8 个操作入口都应保留 LocalModelService 未就绪分支"
    for service_call in (
        'var r = _svc.LocalModels.SaveConfig(RawConfigBox.Text ?? "", confirm, reason);',
        "var r = _svc.LocalModels.List();",
        'var r = _svc.LocalModels.Show(ProviderIdBox.Text ?? "");',
        'var r = _svc.LocalModels.Check(ProviderIdBox.Text ?? "");',
        'var r = _svc.LocalModels.Run(ProviderIdBox.Text ?? "", TaskIdBox.Text ?? "", CallIdBox.Text ?? "", confirm, reason);',
        "var r = _svc.LocalModels.ListRuns();",
        'var r = _svc.LocalModels.ShowRun(RunIdBox.Text ?? "");',
        'var r = _svc.LocalModels.Verify(RunIdBox.Text ?? "");',
        'var reason = string.IsNullOrWhiteSpace(ReasonBox.Text) ? (ConfirmReasonBox.Text ?? "") : (ReasonBox.Text ?? "");',
        "var confirm = ConfirmCheck.IsChecked == true;",
    ):
        assert service_call in page, f"LocalModelPage 未保留同一 LocalModelService 调用：{service_call}"
    for gate in (
        "if (!r.Ok) { ShowError(r); return; }",
        'CheckResultText.Text = UxText.Format("UxCode_LocalModel_CheckFailedStatusFormat", Err(r));',
        'RunResultText.Text = UxText.Format("UxCode_LocalModel_RunFailedStatusFormat", Err(r));',
        'FailureReasonText.Text = view.OkStrict ? "" : VerifyText.Text;',
    ):
        assert gate in page, f"LocalModelPage 失败分支口径丢失：{gate}"


def test_localmodel_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "LocalModelService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["LocalModelPageViewModel.cs"].count("Microsoft.UI") == 0

    helper = texts["LocalModelText.cs"]
    for needle in (
        "public static class LocalModelText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)",
        "ArrayText(JsonElement parent, string name)",
        "JsonOr(JsonElement parent, string name, string fallback)",
        "ArrayItems(JsonElement parent, string name)", "ObjectItems(JsonElement parent, string name)",
        "ArrayCountOrNull(JsonElement parent, string name)", "StrictTrue(JsonElement parent, string name)",
        "item.Clone()", "EnumerateArray()",
        'return "[" + string.Join(", ", parts) + "]";',
        'if (item.ValueKind == JsonValueKind.Object) items.Add(item);',
        "JsonValueKind.String", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object", "JsonValueKind.True",
    ):
        assert needle in helper, f"LocalModelText 缺 {needle}"

    views = texts["LocalModelViews.cs"]
    for name in (
        "LocalModelProviderView", "LocalModelProviderInvalidView", "LocalModelListView", "LocalModelCheckView",
        "LocalModelRunView", "LocalModelRunSummaryView", "LocalModelRunInvalidView", "LocalModelRunListView",
        "LocalModelIssueView", "LocalModelVerifyView",
    ):
        assert f"public sealed record {name}" in views, f"LocalModelViews 缺 typed record {name}"
    for needle in (
        'public string EnvAllowlist { get; init; } = "[]";',
        "public int? InvalidCount { get; init; }",
        "public IReadOnlyList<LocalModelProviderView> Providers { get; init; } = Array.Empty<LocalModelProviderView>();",
        "public IReadOnlyList<LocalModelProviderInvalidView> Invalid { get; init; } = Array.Empty<LocalModelProviderInvalidView>();",
        'public string Usage { get; init; } = "{}";',
        'public string Network { get; init; } = "{}";',
        'public string Output { get; init; } = "null";',
        "public IReadOnlyList<LocalModelRunSummaryView> Runs { get; init; } = Array.Empty<LocalModelRunSummaryView>();",
        "public IReadOnlyList<LocalModelRunInvalidView> Invalid { get; init; } = Array.Empty<LocalModelRunInvalidView>();",
        "public bool OkStrict { get; init; }",
        "public IReadOnlyList<LocalModelIssueView> Issues { get; init; } = Array.Empty<LocalModelIssueView>();",
    ):
        assert needle in views, f"LocalModelViews 缺 {needle}"

    parser = texts["LocalModelViewParser.cs"]
    for needle in (
        "public static class LocalModelViewParser",
        "public static LocalModelProviderView? Provider(CoreResponse response) => Read(response, ParseProvider);",
        "public static LocalModelListView? Listing(CoreResponse response) => Read(response, ParseListing);",
        "public static LocalModelCheckView? Check(CoreResponse response) => Read(response, ParseCheck);",
        "public static LocalModelRunView? Run(CoreResponse response) => Read(response, ParseRun);",
        "public static LocalModelRunView? RunRecord(CoreResponse response) => Read(response, ParseRunRecord);",
        "public static LocalModelRunListView? RunListing(CoreResponse response) => Read(response, ParseRunListing);",
        "public static LocalModelVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);",
        "LocalModelText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'EnvAllowlist = LocalModelText.ArrayText(p, "env_allowlist")',
        'InvalidCount = LocalModelText.ArrayCountOrNull(r, "invalid")',
        'Providers = LocalModelText.ObjectItems(r, "providers").Select(ParseProvider).ToList()',
        'Invalid = LocalModelText.ObjectItems(r, "invalid").Select(ParseProviderInvalid).ToList()',
        'Usage = LocalModelText.JsonOr(r, "usage", "{}")',
        'Network = LocalModelText.JsonOr(r, "network", "{}")',
        'Output = LocalModelText.JsonOr(r, "output", "null")',
        'Runs = LocalModelText.ObjectItems(r, "runs").Select(ParseRunSummary).ToList()',
        'Invalid = LocalModelText.ObjectItems(r, "invalid").Select(ParseRunInvalid).ToList()',
        'Ok = LocalModelText.Text(r, "ok")',
        'OkStrict = LocalModelText.StrictTrue(r, "ok")',
        'Issues = LocalModelText.ObjectItems(r, "issues").Select(ParseIssue).ToList()',
        "private static LocalModelRunView ParseRun(JsonElement r)",
        "private static LocalModelRunView ParseRunRecord(JsonElement r)",
    ):
        assert needle in parser, f"LocalModelViewParser 缺 {needle}"
    assert parser.count('Output = LocalModelText.JsonOr(r, "output", "null")') == 2, "run 与 run 记录都应保留 output 缺省 null"

    vm = texts["LocalModelPageViewModel.cs"]
    for needle in (
        "public sealed class LocalModelPageViewModel",
        "public IReadOnlyList<string> ProviderIds => _providerIds;",
        "public IReadOnlyList<string> RunIds => _runIds;",
        "public LocalModelListView? Listing { get; private set; }",
        "public LocalModelRunListView? RunListing { get; private set; }",
        "public LocalModelProviderView? CurrentProvider { get; private set; }",
        "public LocalModelCheckView? CurrentCheck { get; private set; }",
        "public LocalModelRunView? CurrentRun { get; private set; }",
        "public LocalModelVerifyView? CurrentVerify { get; private set; }",
        "public void AcceptProviderList(LocalModelListView? view)",
        "public void AcceptRunList(LocalModelRunListView? view)",
        "if (view is not null) foreach (var provider in view.Providers) _providerIds.Add(provider.Id);",
        "if (view is not null) foreach (var run in view.Runs) _runIds.Add(run.RunId);",
        'public string ProviderIdAt(int index) => index >= 0 && index < _providerIds.Count ? _providerIds[index] : "";',
        'public string RunIdAt(int index) => index >= 0 && index < _runIds.Count ? _runIds[index] : "";',
        "public void AcceptProvider(LocalModelProviderView? provider) => CurrentProvider = provider;",
        "public void AcceptCheck(LocalModelCheckView? check) => CurrentCheck = check;",
        "public void AcceptRun(LocalModelRunView? run) => CurrentRun = run;",
        "public void AcceptVerify(LocalModelVerifyView? verify) => CurrentVerify = verify;",
        "public void Clear()",
        "_providerIds.Clear();", "_runIds.Clear();",
    ):
        assert needle in vm, f"LocalModelPageViewModel 缺 {needle}"
    assert "Json" not in vm, "ViewModel 不应接触 JSON 类型"


def test_localmodel_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)  # I-02 G1：旧中文锚点改从 zh-CN resw 读回
    xaml = _read(XAML)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnBack", "OnCheck", "OnClear", "OnConfig", "OnHelp", "OnList", "OnListRuns", "OnPageKeyDown",
        "OnProviderIdKeyDown", "OnProviderSelected", "OnRun", "OnRunIdKeyDown", "OnRunSelected",
        "OnRunShow", "OnShow", "OnVerify",
    }), f"LocalModelPage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code or f"private async void {handler}(" in page, f"LocalModelPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "CallIdBox", "CheckButton", "CheckResultText", "ClearButton", "ConfigButton",
        "ConfigResultText", "ConfirmCheck", "ConfirmReasonBox", "ErrorText", "FailureReasonText", "HelpButton",
        "HelpText", "ListButton", "ListRunsButton", "ProviderIdBox", "ProviderList", "ProviderListText",
        "RawConfigBox", "ReasonBox", "RootText", "RunButton", "RunIdBox", "RunList", "RunListText",
        "RunResultText", "RunShowButton", "ShowButton", "TaskIdBox", "VerifyButton", "VerifyText",
    ):
        assert f'x:Name="{control}"' in xaml, f"LocalModelPage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "V6-51", "OnConfig", "OnCheck", "OnRun", "OnShow", "OnList", "OnRunShow", "OnVerify",
                  "local-provider-save", "local-model-check", "local-model-run"):
        assert token in xaml or token in page, f"LocalModelPage 缺 v6_51 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.LiveSetting" in xaml
    for anchor in (
        "V6-51 本地模型接入 Studio 页（静态面）：经 LocalModelService 调同一核心 op：",
        "local-provider-list/show/save、local-model-check/run/show/list/verify。",
        "数据根：",
        " · local-provider-list/show、local-model-check/show/list/verify 只读不写；local-provider-save / local-model-run 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）；失败 fail-closed 零写、未写 acceptance、不入稿；不联网外部、不存密钥、不回退云服务",
        "核心服务未就绪", "失败原因与修复：",
        "帮助已切换；本地模型接入只走本地命令或 localhost Ollama；拒绝远端 URL 与密钥字段；失败零写不入稿；无外发",
        "失败原因与修复：已清空；未删除配置或运行记录，未修改数据根",
        "已保存本地 provider 配置：id=", "本地 provider 配置：id=", " · name=", " · mode=", " · model=",
        " · timeout_ms=", " · env_allowlist=", " · network_policy=", " · provider_card_id=", " · config_digest=",
        "本地 provider 配置数=", " · invalid=", " · list_digest=",
        "[INVALID] ", ": ", " · fix: ",
        "连通检查失败（fail-closed）：", "连通检查：ok=", " · status=", " · provider_id=",
        " · transport=", " · version=", " · detail=", " · latency_ms=", " · checked_at=",
        " · provider_card_digest=", " · check_digest=",
        "本地运行失败（fail-closed 零写、未写 acceptance、不入稿）：", "本地运行：run_id=",
        " · task_id=", " · task_digest=", " · context_call_id=", " · context_digest=",
        " · context_chars=", " · output_digest=", " · duration_ms=", " · run_digest=",
        " · usage=", " · network=", " · output=",
        "本地运行记录数=", " · status=", " · run_digest=",
        "运行记录：run_id=", " · at=", " · by=", " · reason=",
        "复核：ok=", " · source=", " · recomputed_run_digest=", " · verify_digest=",
        "  [ISSUE] ", " @ ", " · fix: ",
        "未跑",
    ):
        assert anchor in page, f"LocalModelPage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnProviderIdKeyDown", "OnRunIdKeyDown", "ClearOutputs", "OnClear",
                   "OnHelp", "ShowError", "OnConfig", "OnList", "OnShow", "OnProviderSelected", "OnCheck",
                   "OnRun", "OnListRuns", "OnRunSelected", "OnRunShow", "OnVerify"):
        assert method in page, f"LocalModelPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "Frame.CanGoBack", "VirtualKey.Enter",
        "ErrorText.Text", "ConfigResultText.Text", "ProviderListText.Text", "CheckResultText.Text",
        "RunResultText.Text", "RunListText.Text", "VerifyText.Text", "ProviderList.Items", "RunList.Items",
        "ConfirmCheck.IsChecked == true", 'RawConfigBox.Text ?? ""', 'ConfirmReasonBox.Text ?? ""',
        'ProviderIdBox.Text ?? ""', 'RunIdBox.Text ?? ""', 'TaskIdBox.Text ?? ""', 'CallIdBox.Text ?? ""',
        'ReasonBox.Text ?? ""', 'string.Join("\\n", lines)',
    ):
        assert anchor in page, f"LocalModelPage 缺旧行为锚点 {anchor}"


def test_localmodel_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.LocalModelViewTests.Run(Check);" in program, "Program.cs 未接 LocalModelViewTests"
    tests = _read(TESTS / "LocalModelViewTests.cs")
    for needle in (
        "LocalModelViewTests", "LegacyS", "LegacyArr",
        "LocalModelText.Text", "LocalModelText.ArrayText", "LocalModelText.JsonOr", "LocalModelText.ArrayItems",
        "LocalModelText.ObjectItems", "LocalModelText.ArrayCountOrNull", "LocalModelText.StrictTrue",
        "LocalModelText.Root",
        "LocalModelViewParser.Provider", "LocalModelViewParser.Listing", "LocalModelViewParser.Check",
        "LocalModelViewParser.Run", "LocalModelViewParser.RunRecord", "LocalModelViewParser.RunListing",
        "LocalModelViewParser.Verify",
        "LocalModelPageViewModel", "AcceptProviderList", "AcceptRunList", "AcceptProvider", "AcceptCheck",
        "AcceptRun", "AcceptVerify", "ProviderIdAt", "RunIdAt", "Clear()",
        "localmodel text matches legacy S", "localmodel text json null empty",
        "localmodel array text matches legacy Arr", "localmodel array text null element empty",
        "localmodel array text strings unquoted", "localmodel array text non-array empty",
        "localmodel json or matches ToJsonString", "localmodel json or missing fallback",
        "localmodel json or null fallback", "localmodel array items keeps all elements",
        "localmodel object items skips non-objects", "localmodel array count raw",
        "localmodel array count non-array null", "localmodel array count empty zero",
        "localmodel strict true bool true", "localmodel strict true string false",
        "localmodel strict true number false", "localmodel strict true missing false",
        "localmodel root object element", "localmodel root array null", "localmodel root error envelope null",
        "localmodel provider parsed", "localmodel provider id name", "localmodel provider mode model",
        "localmodel provider timeout text", "localmodel provider env allowlist formatted",
        "localmodel provider policy card digest", "localmodel provider defaults empty",
        "localmodel provider missing env allowlist empty", "localmodel provider non-array env allowlist empty",
        "localmodel provider null number fields text", "localmodel provider env allowlist mixed elements",
        "localmodel listing parsed", "localmodel listing count digest",
        "localmodel listing invalid count raw includes non-objects",
        "localmodel listing providers skips non-objects", "localmodel listing provider fields",
        "localmodel listing provider second", "localmodel listing provider second defaults",
        "localmodel listing invalid skips non-objects", "localmodel listing invalid fields",
        "localmodel listing defaults empty", "localmodel listing missing arrays empty",
        "localmodel listing empty invalid array zero", "localmodel listing non-array invalid null",
        "localmodel listing number provider id text",
        "localmodel listing invalid count raw while objects filtered",
        "localmodel check parsed", "localmodel check ok status provider",
        "localmodel check mode model transport", "localmodel check version detail latency",
        "localmodel check timestamps digests", "localmodel check failed fields text",
        "localmodel check defaults empty",
        "localmodel run parsed", "localmodel run id status provider", "localmodel run mode model task",
        "localmodel run context fields", "localmodel run digest duration",
        "localmodel run usage compact json", "localmodel run network compact json",
        "localmodel run output compact json", "localmodel run defaults empty",
        "localmodel run missing payload defaults", "localmodel run null payload defaults",
        "localmodel run string usage json", "localmodel run array network compact",
        "localmodel run string output json",
        "localmodel run record parsed", "localmodel run record id status provider",
        "localmodel run record model task", "localmodel run record context digests",
        "localmodel run record audit fields", "localmodel run record output json",
        "localmodel run record defaults empty", "localmodel run record null output default",
        "localmodel run listing parsed", "localmodel run listing count digest invalid count raw",
        "localmodel run listing runs skip non-objects", "localmodel run listing summary fields",
        "localmodel run listing summary status digest", "localmodel run listing invalid fields",
        "localmodel run listing defaults empty", "localmodel run listing missing arrays empty",
        "localmodel run listing empty invalid zero", "localmodel run listing non-array invalid null",
        "localmodel run listing number run id text",
        "localmodel verify parsed", "localmodel verify ok false text and strict",
        "localmodel verify source run id", "localmodel verify digests",
        "localmodel verify issues skip non-objects", "localmodel verify issue code path",
        "localmodel verify issue message fix", "localmodel verify bool true",
        "localmodel verify string truth not strict", "localmodel verify number ok text not strict",
        "localmodel verify defaults empty", "localmodel verify non-array issues empty",
        "localmodel vm starts empty ids", "localmodel vm starts empty views",
        "localmodel vm starts empty dash views", "localmodel vm id at without list empty",
        "localmodel vm accepts provider list", "localmodel vm provider ids count",
        "localmodel vm provider id at", "localmodel vm provider id invalid index empty",
        "localmodel vm accept list resets ids", "localmodel vm accepts null provider list clears",
        "localmodel vm accepts run list", "localmodel vm run id at",
        "localmodel vm accepts null run list clears", "localmodel vm accepts provider",
        "localmodel vm accepts check", "localmodel vm accepts run", "localmodel vm accepts verify",
        "localmodel vm clear resets ids", "localmodel vm clear resets views",
        "localmodel vm clear resets dash views", "localmodel vm accepts null views",
        "localmodel parser provider error envelope null", "localmodel parser listing error envelope null",
        "localmodel parser check error envelope null", "localmodel parser run error envelope null",
        "localmodel parser run record error envelope null", "localmodel parser run listing error envelope null",
        "localmodel parser verify error envelope null", "localmodel parser provider null result null",
        "localmodel parser run record null result null", "localmodel provider non-object result null",
        "localmodel listing non-object result null", "localmodel check non-object result null",
        "localmodel run non-object result null", "localmodel run record non-object result null",
        "localmodel run listing non-object result null", "localmodel verify non-object result null",
    ):
        assert needle in tests, f"LocalModelViewTests 未覆盖 {needle}"



def test_localmodel_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) == 16, f"LocalModel UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"LocalModel 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"LocalModel 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
        assert set(re.findall(r"\{(\d+)\}", zh[key])) == set(re.findall(r"\{(\d+)\}", en[key])), key
    assert 'UxText.Format("UxCode_LocalModel_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_LocalModel_CoreServiceNotReady")' in page
    assert 'UxText.Format("UxCode_LocalModel_FailureReasonFormat"' in page
    assert 'UxText.Format("UxCode_LocalModel_CheckSummaryFormat"' in page
    assert 'UxText.Format("UxCode_LocalModel_RunSummaryFormat"' in page
    assert 'UxText.Format("UxCode_LocalModel_RunRecordSummaryFormat"' in page
    assert 'UxText.Format("UxCode_LocalModel_VerifySummaryFormat"' in page
    assert not [m.group(0) for m in LITERAL.finditer(page) if CJK.search(m.group(0))]
    assert "核心服务未就绪" not in page and "数据根：" not in page and "失败原因与修复：" not in page
