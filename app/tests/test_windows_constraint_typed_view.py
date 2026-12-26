"""A-02：ConstraintPage 接入 typed Constraint domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. ConstraintPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. list/pack/report/attach 全部经 Domain/Constraint 的 typed view + parser + ConstraintPageViewModel，页面保留全部 ConstraintService 调用与写 op 的 confirm/reason 口径。
3. Domain/Constraint 无 UI 依赖、无节点类型；文本助手只用 JsonElement，S/Truth/ToJsonString/as 对象/is 数组/Count 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留。
5. parser 保留旧页对缺失/非对象字段、对象数组过滤、数组 Count（含非对象项）、offset null 的回退语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Constraint"
PAGE = SRC / "NFStudio.App" / "Pages" / "ConstraintPage.xaml.cs"
STATES = SRC / "NFStudio.App" / "Pages" / "ConstraintPage.States.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ConstraintPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("ConstraintViews.cs", "ConstraintText.cs", "ConstraintViewParser.cs", "ConstraintPageViewModel.cs")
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
    assert not missing, f"zh-CN resw 缺少 Constraint 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_constraint_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Constraint typed 领域文件 {name}"
    assert (TESTS / "ConstraintViewTests.cs").is_file(), "缺少 ConstraintViewTests"


def test_constraint_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"ConstraintPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth("):
        assert edge not in page, f"ConstraintPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "ConstraintPage.xaml.cs 仍出现 JSON 类型名"
    for old_field in ("private readonly List<JsonObject> _packs", "private readonly List<JsonObject> _rules"):
        assert old_field not in page, f"ConstraintPage 仍保留旧 JSON 状态字段：{old_field}"


def test_constraint_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Constraint;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly ConstraintPageViewModel _vm = new();",
        "ConstraintViewParser.List(res)", "ConstraintViewParser.Pack(res)",
        "ConstraintViewParser.Report(res)", "ConstraintViewParser.Attach(res)",
        "_vm.ApplyList(view)", "_vm.ApplyPack(p)",
        "_vm.PackAt(PackList.SelectedIndex)", "_vm.RuleAt(RuleList.SelectedIndex)",
        "_vm.ApplyPack",
        "res.Error is not null || view is null", "res.Error is not null || p is null",
        "res.Error is not null || r is null", "res.Error is not null || view is null",
        "Err(res)", "ShowConstraintFailure", "ShowConstraintServiceUnavailable",
        "if (_svc.Constraints is null)", "RenderPack(p)", "RenderReport(r)",
        "_svc.Constraints?.Root",
        "var res = _svc.Constraints.List();",
        "var res = _svc.Constraints.Show(PackIdBox.Text, VersionBox.Text);",
        "_svc.Constraints.Require().Eval(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text)",
        "_svc.Constraints.Require().EvalOutput(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text)",
        "var res = _svc.Constraints.Attach(PackIdBox.Text, VersionBox.Text, TaskIdBox.Text, DisabledRulesBox.Text,",
        "ConfirmCheck.IsChecked == true, ReasonBox.Text);",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }",
    ):
        assert needle in page, f"ConstraintPage 未接 typed parser/VM 或丢了服务调用：{needle}"
    assert page.count("ConstraintViewParser.") == 4, "ConstraintPage 应保留 4 个 parser 解析点（List/Pack/Report/Attach 各一次）"
    for gate in (
        "if (PackIdBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get(\"UxCode_Constraint_PackIdRequiredError\"); return; }",
        "if (PackIdBox.Text.Trim().Length == 0 || TaskIdBox.Text.Trim().Length == 0)",
        "ConfirmCheck.IsChecked == true, ReasonBox.Text);",
    ):
        assert gate in page, f"ConstraintPage 写/检测前的输入或确认口径丢失：{gate}"


def test_constraint_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"

    text_helper = texts["ConstraintText.cs"]
    for needle in (
        "public static class ConstraintText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)",
        "RawOr(JsonElement parent, string name, string fallback)",
        "Object(JsonElement parent, string name)", "ObjectItems(JsonElement parent, string name)",
        "ArrayText(JsonElement parent, string name)", "ArrayCount(JsonElement parent, string name)",
        "HasValue(JsonElement parent, string name)", "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in text_helper, f"ConstraintText 缺 {needle}"

    views = texts["ConstraintViews.cs"]
    for name in (
        "ConstraintPackSummaryView", "ConstraintInvalidView", "ConstraintListView", "ConstraintRuleView",
        "ConstraintPackView", "ConstraintReportCountsView", "ConstraintReportPackView",
        "ConstraintReportRuleView", "ConstraintReportTargetView", "ConstraintViolationView",
        "ConstraintReportView", "ConstraintAttachmentView", "ConstraintAttachView",
    ):
        assert name in views, f"ConstraintViews 缺 typed view {name}"
    for needle in (
        "public sealed record ConstraintPackSummaryView",
        "public sealed record ConstraintRuleView",
        "public sealed record ConstraintPackView",
        "public sealed record ConstraintReportView",
        "public sealed record ConstraintViolationView",
        "public sealed record ConstraintAttachView",
        "public bool Enabled { get; init; }",
        "public string ParamsJson { get; init; } = \"{}\";",
        "public bool HasOffset { get; init; }",
        "public int InvalidCount { get; init; }",
        "public int RuleCount { get; init; }",
        "public int RawViolationCount { get; init; }",
        "public bool Passed { get; init; }",
        "public IReadOnlyList<ConstraintViolationView> Violations { get; init; } = Array.Empty<ConstraintViolationView>();",
        "public ConstraintReportCountsView? Counts { get; init; }",
        "public ConstraintAttachmentView? Attachment { get; init; }",
        "public IReadOnlyList<ConstraintRuleView> Rules { get; init; } = Array.Empty<ConstraintRuleView>();",
    ):
        assert needle in views, f"ConstraintViews 缺 {needle}"

    parser = texts["ConstraintViewParser.cs"]
    for needle in (
        "public static class ConstraintViewParser",
        "public static ConstraintListView? List(CoreResponse response)",
        "public static ConstraintPackView? Pack(CoreResponse response)",
        "public static ConstraintReportView? Report(CoreResponse response)",
        "public static ConstraintAttachView? Attach(CoreResponse response)",
        "ConstraintText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        "InvalidCount = ConstraintText.ArrayCount(r, \"invalid\")",
        "RuleCount = ConstraintText.ArrayCount(r, \"rules\")",
        "RawViolationCount = ConstraintText.ArrayCount(r, \"violations\")",
        "HasOffset = ConstraintText.HasValue(v, \"offset\")",
        "Enabled = ConstraintText.Truth(r, \"enabled\")",
        "Passed = ConstraintText.Truth(r, \"passed\")",
        "ParamsJson = ConstraintText.RawOr(r, \"params\", \"{}\")",
        "DisabledRules = ConstraintText.ArrayText(r, \"disabled_rules\")",
        "DisabledRules = ConstraintText.ArrayText(a, \"disabled_rules\")",
        "ConstraintText.ObjectItems(r, \"violations\")",
        "ConstraintText.ObjectItems(r, \"packs\")",
        "ConstraintText.ObjectItems(r, \"rules\")",
        "ConstraintText.Object(r, \"counts\")",
        "ConstraintText.Object(r, \"target\")",
        "ConstraintText.Object(r, \"attachment\")",
        ".Select(ParseViolation).ToList()",
    ):
        assert needle in parser, f"ConstraintViewParser 缺 {needle}"
    assert "JsonDocument" not in parser and "JsonObject" not in parser and "JsonNode" not in parser

    vm = texts["ConstraintPageViewModel.cs"]
    for needle in (
        "public sealed class ConstraintPageViewModel",
        "public IReadOnlyList<ConstraintPackSummaryView> Packs { get; private set; } = Array.Empty<ConstraintPackSummaryView>();",
        "public IReadOnlyList<ConstraintRuleView> Rules { get; private set; } = Array.Empty<ConstraintRuleView>();",
        "public void ApplyList(ConstraintListView view)",
        "public void ApplyPack(ConstraintPackView view)",
        "Packs = view.Packs;", "Rules = view.Rules;",
        "ArgumentNullException.ThrowIfNull(view)",
        "public ConstraintPackSummaryView? PackAt(int index)",
        "public ConstraintRuleView? RuleAt(int index)",
    ):
        assert needle in vm, f"ConstraintPageViewModel 缺 {needle}"
    assert "System.Text.Json" not in vm and "Microsoft.UI.Xaml" not in vm, "ConstraintPageViewModel 不应接触 JSON 或 XAML"


def test_constraint_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    states = _read(STATES)
    xaml = _read(XAML)
    combined = page + "\n" + _zh_copy(page) + "\n" + states  # P1-4：旧中文锚点从 zh-CN resw 读回
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({"OnPageKeyDown", "OnBack", "OnList", "OnPackIdKeyDown", "OnShow",
                              "OnPackSelected", "OnRuleSelected", "OnEvalText", "OnEvalOutput",
                              "OnViolationsEmptyAction", "OnToggleRule", "OnAttach", "OnErrorAction",
                              "OnClear", "OnHelp"}), f"ConstraintPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        if handler in ("OnBack",):
            continue
        assert f"private void {handler}(" in combined, f"ConstraintPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "ListButton", "PackIdBox", "VersionBox", "ShowButton", "PackList",
        "PackSummaryText", "RuleList", "OutputBox", "DisabledRulesBox", "EvalTextButton", "EvalOutputButton",
        "VerdictText", "ReportSummaryText", "ViolationList", "ViolationsEmptyState", "DetailText",
        "ToggleRuleButton", "ToggleStateText", "TaskIdBox", "ReasonBox", "ConfirmCheck", "AttachButton",
        "AttachSummaryText", "ErrorText", "ErrorState", "ClearButton", "HelpButton", "HelpText",
    ):
        assert f'x:Name="{control}"' in xaml, f"ConstraintPage XAML 缺控件 {control}"
    for control in (
        "RootText", "PackIdBox", "VersionBox", "PackList", "PackSummaryText", "RuleList", "OutputBox",
        "DisabledRulesBox", "VerdictText", "ReportSummaryText", "ViolationList", "DetailText",
        "ToggleStateText", "TaskIdBox", "ReasonBox", "ConfirmCheck", "AttachSummaryText", "ErrorText",
        "ErrorState", "HelpText",
    ):
        assert control in page, f"ConstraintPage 代码未使用控件 {control}"
    for token in ("V6-49", "ConstraintPage", "RuleList", "ViolationList", "ToggleRuleButton",
                  "DisabledRulesBox", "AttachButton", "AutomationProperties.Name=", "AutomationProperties.LiveSetting=",
                  "AccessKey=", "TabIndex="):
        assert token in xaml or token in page, f"ConstraintPage 缺 V6-49 契约锚点 {token}"
    for anchor in (
        "V6-49 约束包 Studio 页（静态面）：经 ConstraintService 调同一核心 op",
        "constraint-pack-list / constraint-pack-show / constraint-eval / constraint-attach（validate 亦在 service）",
        "数据根：", " · constraint-pack-list/show/validate/eval 只读不写；constraint-attach 是写 op（fs_write + capability edit + consent），把 pinned {id,version,digest,disabled_rules?} 挂到 task 生成新 task 版本（旧任务文件不变）",
        "所选规则 ", "当前禁用（重挂将写入 disabled_rules）", "当前启用", " · 禁用列表=[", "（空=全部启用）",
        "请先在规则清单里选中一条规则，再点启用/禁用",
        "约束包 ", "\n  pack_digest=", " · rules=", "enabled", "DISABLED(pack)",
        "rule ", " · message=", " · fix=", " · params=",
        "PASS 通过", "FAIL 不通过", " · violations=", " · errors=", " · warnings=", " · rules_checked=",
        " · rules_disabled=", " · truncated=", " · report_digest=", " · digest=", " enabled=",
        "  rule ", " · disabled_by=", "target kind=", " digest=", " · disabled_rules=[",
        "无位置（缺失/结构类）", "offset=", " line=", " column=", " match=", " context=",
        " · rule=", " · pack=", " · path=", " · expected=", " found=", " · fix: ",
        " 个 · invalid=", " · list_digest=", "  [INVALID] ",
        "包列表（只读）：坏/被改/改名/非归一化的包进 invalid，不静默跳过；选中一行可查看规则",
        "查看失败（包不存在或被改）", "已载入约束包 ", "规则级 enabled 假=包内关闭；挂接处可再 disabled_rules",
        "请先填包 id（cp_…）或刷新包列表选一行", "检测失败（包不存在/被改/请求非法）",
        "需要包 id（先刷新包列表或查看规则）与 task_id（st_…）", "挂接被拒绝（零写）",
        "约束包已挂接：", " · already=", " · changed=", "\n  attachment=", " disabled_rules=[",
        "\n  target_path=", " target_digest=", " receipt_digest=",
        "\n  新任务版本：", "（旧任务 ", " 不变，旧引用仍钉住旧包版本/摘要）",
        "\n  同版本（已存在同一挂接，already=true）",
        "挂接成功：后续 candidate submit 用新 task_id=",
        "口径：offset=0-based Unicode 标量偏移；line=1-based（按换行）；column=1-based 字符列；length 的 chars 同 V6-25（CRLF/CR→LF 后数标量）；citation 默认 [id] 语法；passed=violations 为空（should=warning 仍阻断，要放行显式禁用）；pack_digest 不含自身；report_digest=sha256(canonical(报告去掉 report_digest))",
    ):
        assert anchor in combined, f"ConstraintPage 缺旧文案锚点 {anchor}"
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex=", "Foreground"):
        assert needle in xaml, f"ConstraintPage.xaml 缺读屏锚点 {needle}"
    for needle in ("VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties"):
        assert needle in page, f"ConstraintPage 缺键盘/读屏锚点 {needle}"
    for token in ("ShowConstraintFailure", "ShowConstraintServiceUnavailable", "ShowNoViolations", "HideNoViolations"):
        assert token in combined, f"ConstraintPage 缺状态接线 {token}"
    assert "无违规" not in page, "ConstraintPage 不应回写旧内联空态文案"


def test_constraint_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.ConstraintViewTests.Run(Check);" in program, "Program.cs 未接 ConstraintViewTests"
    tests = _read(TESTS / "ConstraintViewTests.cs")
    for needle in (
        "ConstraintViewTests", "LegacyS", "LegacyTruth",
        "ConstraintText.Text", "ConstraintText.Truth", "ConstraintText.RawOr", "ConstraintText.HasValue",
        "ConstraintText.ArrayText", "ConstraintText.ArrayCount", "ConstraintText.ObjectItems", "ConstraintText.Object",
        "ConstraintViewParser.List", "ConstraintViewParser.Pack", "ConstraintViewParser.Report", "ConstraintViewParser.Attach",
        "ConstraintPageViewModel", "ApplyList", "ApplyPack", "PackAt", "RuleAt",
        "constraint text matches legacy S", "constraint text json null empty", "constraint truth matches legacy",
        "constraint raw or matches legacy", "constraint has-value matches legacy",
        "constraint array text maps every item", "constraint object items skips non-objects",
        "constraint list parsed", "constraint list invalid count includes non-object entries",
        "constraint list invalid skips non-object entries", "constraint pack parsed",
        "constraint pack rule count includes non-object entries", "constraint pack rules skips non-object entries",
        "constraint rule params compact json matches legacy",
        "constraint rule string-true enabled and null params fallback",
        "constraint report parsed", "constraint report raw violation count includes non-object entries",
        "constraint report disabled_rules maps every item via S",
        "constraint violation offset zero counts as located", "constraint report non-object result null",
        "constraint attach parsed", "constraint attachment disabled_rules maps every item via S",
        "constraint attach non-object attachment null", "constraint vm starts empty",
        "constraint vm apply list replaces packs only", "constraint vm apply pack replaces rules incl empty",
        "constraint list error envelope null", "constraint root object element",
    ):
        assert needle in tests, f"ConstraintViewTests 未覆盖 {needle}"


def test_constraint_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    page_keys = set(UX_REF.findall(page))
    assert len(page_keys) >= 24, f"ConstraintPage UxText key 数量异常: {len(page_keys)}"
    for key in sorted(page_keys):
        assert key in zh and key in en, f"Constraint 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Constraint 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Constraint_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Constraint_RootTextSuffix")' in page
    assert 'UxText.Format("UxCode_Constraint_AttachSummaryFormat"' in page
    assert 'UxText.Get("UxCode_Constraint_HelpText")' in page
    left = [m.group(0) for m in LITERAL.finditer(page) if CJK.search(m.group(0))]
    assert not left, f"ConstraintPage.xaml.cs 仍含 CJK 字符串字面量：{left[:5]}"
    assert "约束包已挂接" not in page and "口径：offset=" not in page
