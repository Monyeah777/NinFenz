"""A-02：StartPage 接入 typed StartPageViewModel / StartViewParser 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. StartPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. options/new/choose/start/back/show 全部经 Domain/Start 的 typed view + parser，页面保留全部 StartService 调用与确认闸。
3. Domain/Start 无 UI 依赖；文本助手只读 JsonElement；严格布尔 B() 语义（只认 JSON true）与 S()/Short() 文本语义保留。
4. XAML 控件名、事件处理器、旧文案、三步进度、键盘/读屏锚点保留。
5. parser 保留旧页对顶层非 object 的回退（options 要求数组、new 要求 state 对象、其余 Result 对象交给 ApplyState）。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Start"
PAGE = SRC / "NFStudio.App" / "Pages" / "StartPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "StartPage.xaml"
STATES = SRC / "NFStudio.App" / "Pages" / "StartPage.States.cs"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(page: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = UX_REF.findall(page)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 StartPage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_start_domain_files_exist() -> None:
    for name in (
        "StartViews.cs",
        "StartText.cs",
        "StartViewParser.cs",
        "StartPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Domain/Start typed 领域文件 {name}"
    assert (TESTS / "StartViewTests.cs").is_file(), "缺少 StartViewTests"


def test_start_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument",
    ):
        assert forbidden not in page, f"StartPage.xaml.cs 仍含 {forbidden}"
    for old_edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray", "File.ReadAllText("):
        assert old_edge not in page, f"StartPage.xaml.cs 仍含旧本地解析边 {old_edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "StartPage.xaml.cs 仍出现 JSON 类型名"


def test_start_page_uses_typed_parser_and_keeps_service_calls() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Start;",
        "private readonly StartPageViewModel _vm = new();",
        "StartViewParser.Options(res)",
        "StartViewParser.New(nr)",
        "StartViewParser.Transition(cr)",
        "StartViewParser.Transition(res)",
        "_vm.ApplyOptions(view)",
        "_vm.ApplyChoices(choices)",
        "_vm.ApplyState(res)",
        "_vm.SetStateId(nv.State.Id)",
        "_vm.Options", "_vm.Templates", "_vm.Samples", "_vm.StateId", "_vm.Digest",
        "StartPageViewModel",
        "StartTransitionView", "StartStateView", "StartChoicesView",
        "StartText.Text(", "StartText.Long(", "StartText.NodeText(", "StartText.StrictTrue(", "StartText.Short(",
        "Err(res)", "Err(nr)", "Err(cr)",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "_svc.Starts is null",
        "_svc.Starts?.Root",
        "_svc.Starts.Options()",
        "_svc.Starts.StartNew(true)",
        "_svc.Starts.StartChoose(_vm.StateId, fid, true)",
        "_svc.Starts.StartStart(_vm.StateId, \"template\", true, templateId: StartText.Text(_vm.Templates[i].Id))",
        "_svc.Starts.StartStart(_vm.StateId, \"sample\", true, sampleId: StartText.Text(_vm.Samples[i].Id))",
        "_svc.Starts.StartStart(_vm.StateId, \"blank\", true, title: title)",
        "_svc.Starts.StartBack(_vm.StateId, true)",
        "_svc.Starts.StartShow(sid)",
        "StartText.StrictTrue(cv.Already)",
        "StartText.StrictTrue(cb?.Evaluated)",
        "StartText.StrictTrue(cb?.Passed)",
        "StartText.StrictTrue(cb?.WitnessPresent)",
    ):
        assert needle in page, f"StartPage 未接 typed parser/VM 或丢了服务调用：{needle}"
    assert page.count("StartViewParser.Transition(") == 6, "StartPage 应保留 6 个 Transition 解析点（choose 之后的 start/back/show）"
    assert "_options" not in page and "_templates" not in page and "_samples" not in page, "StartPage 不应再保留旧 JSON 数组字段"
    assert "private static bool B(" not in page and "private static string Short(" not in page, "StartPage 旧 JSON 助手应迁入 Domain/Start"


def test_start_confirm_gate_and_ordering_are_kept() -> None:
    page = _read(PAGE)
    copy = _zh_copy(page)
    assert "if (ConfirmCheck.IsChecked == true) return true;" in page, "StartPage 确认闸被回退"
    assert page.count("if (!RequireConfirm()) return;") >= 4, "选形态/模板/样例/空白/重选都应在写 op 前过确认闸"
    assert "private bool RequireConfirm()" in page and 'StatusText.Text = UxText.Get("UxCode_Start_ConfirmRequired");' in page, "StartPage 未勾选提示被改"
    assert "需勾选确认：写操作未发送（零写）。请先勾选「我确认写入」。" in copy, "StartPage 未勾选提示文案缺失"
    assert page.index("if (!RequireConfirm()) return;") < page.index("_svc.Starts.StartNew(true)"), "确认闸必须在 StartNew 之前"
    assert page.index("if (!RequireConfirm()) return;") < page.index("_svc.Starts.StartStart(_vm.StateId, \"template\""), "确认闸必须在模板起手之前"
    assert page.index("if (!RequireConfirm()) return;") < page.index("_svc.Starts.StartStart(_vm.StateId, \"sample\""), "确认闸必须在样例起手之前"
    assert page.index("if (!RequireConfirm()) return;") < page.index("_svc.Starts.StartStart(_vm.StateId, \"blank\""), "确认闸必须在空白开单之前"
    assert page.index("if (!RequireConfirm()) return;") < page.index("_svc.Starts.StartBack(_vm.StateId, true)"), "确认闸必须在返回重选之前"
    assert "var sid = (StateIdBox.Text ?? \"\").Trim();" in page, "恢复仍需从 StateIdBox 取 state id"
    assert "var title = (BlankTitleBox.Text ?? \"\").Trim();" in page, "空白开单仍需取标题并校验非空"


def test_start_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Start 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
    text_helper = texts["StartText.cs"]
    for needle in (
        "StartText", "Text(string? value)", "Long(long? value)", "NodeText(JsonElement? element)",
        "StrictTrue(JsonElement? element)", "Short(string? value)",
        "JsonSerializer.Serialize(value)", "value.ValueKind",
        "element.Value.ValueKind == JsonValueKind.True",
        "CultureInfo.InvariantCulture", "s.Substring(0, 16) + \"…\"",
    ):
        assert needle in text_helper, f"StartText 缺 {needle}"
    assert "JsonObject" not in text_helper and "JsonNode" not in text_helper, "StartText 应只读 JsonElement"
    assert "JsonValueKind.String => value.GetString() ?? \"\"" in text_helper, "StartText.NodeText 应对字符串取原文"
    assert "string.Equals" not in text_helper, "StartText.StrictTrue 不应兼容字符串 true（旧 B() 只认 JSON bool true）"

    views = texts["StartViews.cs"]
    for name in (
        "StartFormSourceView", "StartFormOptionView", "StartCountsView", "StartOptionsView",
        "StartTemplateView", "StartSampleView", "StartMissingView", "StartChoicesView",
        "StartChosenFormView", "StartBlockerView", "StartCanBuildView", "StartStateView",
        "StartTransitionView",
    ):
        assert name in views, f"StartViews 缺 typed view {name}"
    for needle in (
        "[JsonPropertyName(\"options\")] public List<StartFormOptionView?>? Options",
        "[JsonPropertyName(\"templates\")] public List<StartTemplateView?>? Templates",
        "[JsonPropertyName(\"samples\")] public List<StartSampleView?>? Samples",
        "[JsonPropertyName(\"missing\")] public List<StartMissingView?>? Missing",
        "[JsonPropertyName(\"target_formats\")] public List<JsonElement?>? TargetFormats",
        "[JsonPropertyName(\"export_formats\")] public List<JsonElement?>? ExportFormats",
        "[JsonPropertyName(\"evaluated\")] public JsonElement? Evaluated",
        "[JsonPropertyName(\"passed\")] public JsonElement? Passed",
        "[JsonPropertyName(\"witness_present\")] public JsonElement? WitnessPresent",
        "[JsonPropertyName(\"already\")] public JsonElement? Already",
        "[JsonPropertyName(\"state\")] public StartStateView? State",
        "[JsonPropertyName(\"blockers\")] public List<StartBlockerView?>? Blockers",
    ):
        assert needle in views, f"StartViews 缺 {needle}"

    parser = texts["StartViewParser.cs"]
    for needle in (
        "StartViewParser",
        "StartOptionsView? Options(CoreResponse response)",
        "StartTransitionView? New(CoreResponse response)",
        "StartTransitionView? Transition(CoreResponse response)",
        "if (response.Result is not JsonObject root) return null;",
        "return view?.Options is null ? null : view;",
        "return view?.State is null ? null : view;",
        "response.Result is JsonObject root ? ReadObject<StartTransitionView>(root) : null;",
        "JsonSerializer.Deserialize<T>(node.ToJsonString(), SerializerOptions)",
        "PropertyNameCaseInsensitive = false",
        "NumberHandling = JsonNumberHandling.AllowReadingFromString",
        "catch (JsonException)",
        "catch (NotSupportedException)",
    ):
        assert needle in parser, f"StartViewParser 缺 {needle}"
    assert "Microsoft.UI.Xaml" not in parser

    vm = texts["StartPageViewModel.cs"]
    for needle in (
        "StartPageViewModel", "Options", "Templates", "Samples", "StateId", "FormId", "Digest",
        "SetStateId(string? id)", "ApplyOptions(StartOptionsView view)",
        "ApplyChoices(StartChoicesView? choices)",
        "StartStateView? ApplyState(StartTransitionView transition)",
        "StateId = state.Id ?? \"\";",
        "Digest = transition.StateDigest ?? \"\";",
        "if (state.ChosenForm is not null) FormId = state.ChosenForm.FormId ?? \"\";",
        "if (state is null) return null;",
    ):
        assert needle in vm, f"StartPageViewModel 缺 {needle}"
    assert "System.Text.Json" not in vm and "Microsoft.UI.Xaml" not in vm, "StartPageViewModel 不应接触 JSON 或 XAML"


def test_start_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    copy = _zh_copy(page)
    xaml = _read(XAML)
    states = _read(STATES)
    back = _read(PAGE_BACK)
    for handler in (
        "OnRefresh", "OnFormSelectionChanged", "OnListKeyDown", "OnChoose", "OnResume",
        "OnTemplateStart", "OnSampleStart", "OnBlankStart", "OnRechoose", "OnOpenOrders",
        "OnTemplateSelectionChanged", "OnSampleSelectionChanged",
    ):
        assert handler in xaml, f"StartPage.xaml 缺事件接线 {handler}"
        assert handler in page, f"StartPage 缺处理器 {handler}"
    for handler in ("OnBack", "OnTemplateEmptyAction", "OnSampleEmptyAction", "OnErrorAction"):
        assert handler in xaml, f"StartPage.xaml 缺事件接线 {handler}"
        assert handler in page or handler in states or handler in back, f"StartPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "StepText", "DigestText", "FormList", "RefreshButton", "ConfirmCheck",
        "ChooseButton", "StateIdBox", "ResumeButton", "ChoicePanel", "ChoiceText", "MissingText",
        "TemplateList", "TemplateEmptyState", "TemplateStartButton", "SampleList", "SampleEmptyState",
        "SampleStartButton", "BlankTitleBox", "BlankStartButton", "RechooseButton", "ResultText",
        "StatusText", "BlockerList", "OrdersButton", "ErrorText", "ErrorState",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"StartPage.xaml 缺控件 {control}"
    for anchor in (
        "按形态起步", "数据根：", "state 存 <root>/start-states/<id>.json；订单写 <root>/orders/；形态/模板/样例来自同一核心注册表（含已装域包）",
        "步骤 1/3 · 这次要产出什么形态？（选项来自 V6-29 registry，含域包自定义 forms）",
        "步骤 2/3 · 选起点：模板 / 完整样例 / 空白开单（该形态当前可用项如下；可返回 1/3 重选）",
        "步骤 3/3 · 创建/打开真实 nf-production-order（显示 can_build 结论与证据）",
        "需勾选确认：写操作未发送（零写）。请先勾选「我确认写入」。",
        "按形态起步服务未就绪：", "读取形态选项失败（见错误与修复；首问仍是形态，不退回模板列表）",
        "options_digest=", " · registry_digest=", " · templates_registry_digest=", " · samples_registry_digest=",
        " · templates=", " samples=", " · [", "] · form_digest=", "已读取 ", " 个交付形态（来自 registry；forms=",
        "）。首问：这次要产出什么形态？", "已选形态 ", "；点「选这个形态 →」进入 2/3 查看模板/样例/空白。",
        "已选模板 ", "；点「用所选模板起手」创建真实 draft 订单。",
        "已选样例 ", "；点「用所选样例起手」打开真实订单并跑真实 order-can-build。",
        "请先在上面的形态列表选一个（首问=形态，选项来自 registry）。",
        "新建按形态起步 state 失败（零写或未进入 2/3；见错误与修复）",
        "已建 state 但选形态失败（可重试或恢复）：", "（重复选择 already，state_digest 不变）",
        "第二步 2/3 · 选起点：该形态有 templates=", " options；blank 始终可用（只需标题）。",
        " · units=", " · formats=", " · template_digest=", " · order_id=", " · sample_digest=",
        "该形态模板/样例齐全（无 missing）。", "核心返回缺 state（见错误与修复）",
        "state_digest=", " · chosen_form.form_digest=", " · start_kind=", "step 1/3：state ",
        " 等待选择交付形态。", "3/3 结果 · 订单 ", " · 路径 ", " · order_digest=",
        " · can_build: evaluated=", " verdict=", " passed=", " · can_build_digest=", " · witness_present=",
        " → fix: ",
        "已创建真实 draft 订单（delivery_form 已归档）：can_build 未评估（缺 plan/inventory），不宣称可装配；见 blockers 与 fix。",
        "已创建生产单，预检通过：可以开始装配；重复同一请求会复用同一张单。",
        "已创建真实订单，但 can-build verdict=",
        "请先选择一个模板（或在 1/3 返回重选形态；缺模板时用空白开单）。",
        "模板起手失败（见错误与修复；未创建订单/state 未改）",
        "请先选择一个完整样例（缺样例时用模板或空白开单）。",
        "样例起手失败（见错误与修复；不创建/不覆盖不匹配订单）",
        "空白开单需先填标题（不静默默认标题）：请在「空白开单标题」输入框填写。",
        "空白开单失败（见错误与修复；未写订单）",
        "返回重选被拒绝（已创建订单不可静默改/换形态；可新建 state 或打开订单列表）",
        "已回到 1/3（原选择 replaced 已记入 history，可重选形态；未创建前不丢原记录）",
        "恢复需要 state id（start_...）：从上次结果或 StateIdBox 取，或先 new 一个。",
        "恢复失败（state 不存在/坏/摘要不符时零写，不静默信任）", "已恢复 state ",
        " 到当前步骤（只读 show，不写盘；next 指引见 CLI 输出）",
        "缺 ", " → ",
    ):
        assert anchor in page or anchor in copy, f"StartPage 缺旧文案锚点 {anchor}"
    assert "显式缺模板" not in page and "显式缺样例" not in page, "StartPage 不应重新引入旧内联占位"
    assert "V6-36 按形态起步 Studio 页" in page and "V6-29 registry" in page, "StartPage 旧说明丢失"
    for needle in (
        "VirtualKey.Enter", "AutomationProperties.LiveSetting", "PageStates.StartServiceUnavailable",
        "PageStates.StartLoadFailed", "ShowTemplateEmpty", "ShowSampleEmpty", "HideTemplateEmpty", "HideSampleEmpty",
        "1/3", "2/3", "3/3", "返回", "恢复", "已创建", "确认",
    ):
        assert needle in page or needle in states or needle in xaml, f"StartPage 缺键盘/读屏/旧说明锚点 {needle}"
    assert "ShowTemplateEmpty" in page or "ShowTemplateEmpty" in states, "模板空态接线丢失"
    assert "ShowSampleEmpty" in page or "ShowSampleEmpty" in states, "样例空态接线丢失"
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex=", "Foreground"):
        assert needle in xaml, f"StartPage.xaml 缺读屏锚点 {needle}"


def test_start_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "StartViewTests.Run(Check)" in program, "Program.cs 未接 StartViewTests"
    tests = _read(TESTS / "StartViewTests.cs")
    for needle in (
        "StartViewTests",
        "StartText.Text", "StartText.Long", "StartText.NodeText", "StartText.StrictTrue", "StartText.Short",
        "StartViewParser.Options", "StartViewParser.New", "StartViewParser.Transition",
        "StartPageViewModel", "ApplyOptions", "ApplyChoices", "ApplyState", "SetStateId",
        "start text null/raw", "start long number text", "start long missing empty",
        "start node text missing/json null empty", "start node text string raw", "start node text number",
        "start node text object compact json", "start node text array compact json",
        "start strict true bool true", "start strict true string true false",
        "start short truncates 16 plus ellipsis",
        "start options parsed", "start options digest fields", "start options registry digest short text",
        "start options counts", "start options counts text", "start options first form fields",
        "start options builtin source", "start options pack source", "start options source absent null",
        "start options string number read", "start options list keeps json null slot",
        "start choose parsed", "start choose already true", "start choose state identity",
        "start choose chosen form", "start template fields", "start template target formats text",
        "start sample fields", "start sample export formats text", "start missing fields",
        "start created parsed", "start created state fields", "start created order fields",
        "start created can_build truth", "start created can_build verdict/digest", "start created blockers empty",
        "start draft can_build false", "start draft can_build verdict", "start draft blocker fields",
        "start options failed response null", "start options non-object result null",
        "start options missing options null", "start options non-array null",
        "start options malformed element null", "start options malformed nested count null",
        "start options empty array parsed", "start options null element parsed",
        "start new failed response null", "start new non-object result null", "start new missing state null",
        "start new malformed state null", "start new created state parsed",
        "start transition failed response null", "start transition non-object result null",
        "start transition missing state tolerated", "start transition malformed state null",
        "start transition malformed nested chosen_form null", "start already string true stays false",
        "start can_build string true stays false", "start status non-string malformed null",
        "start vm starts empty", "start vm apply options filters null", "start vm apply state identity",
        "start vm apply choices filters null", "start vm missing state keeps identity",
        "start vm back keeps prior form id", "start vm choices null empties lists",
        "start vm set state id", "start vm apply created state", "start vm direct null options empty",
    ):
        assert needle in tests, f"StartViewTests 未覆盖 {needle}"
