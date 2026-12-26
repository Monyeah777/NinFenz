"""A-02：CommandPalettePage 接入 typed Domain/CommandPalette 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. CommandPalettePage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / JsonElement / JsonDocument / JsonSerializer / ToJsonString）。
2. 能力目录/我的动作/计划校验/组合计划全部走 typed view model / parser / payload 边界；
   页面保留 CapabilityCatalog.LoadDefault()/Describe()/RegistryDigest 与既有服务调用。
3. XAML 控件名/事件/旧文案/路由/a11y/能力目录静态锚点不变。
4. Domain/CommandPalette 不依赖 UI；旧 JSON 节点类型只允许出现在 CommandPalettePayload.cs。
5. Core 测试已接线并覆盖 parser / trim·raw 文本语义 / plan payload / view model。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "CommandPalette"
PAGE = SRC / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml"
CATALOG = SRC / "NFStudio.App.Core" / "CapabilityCatalog.cs"
PLAN_COMPILER = SRC / "NFStudio.App.Core" / "CommandPlanCompiler.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')

DOMAIN_FILES = (
    "CommandPaletteViews.cs",
    "CommandPaletteText.cs",
    "CommandPaletteViewParser.cs",
    "CommandPalettePageViewModel.cs",
    "CommandPalettePayload.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "CommandPalettePayload.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(*sources: str) -> str:
    """I-02：页面经 UxText 引用的 zh-CN 文案；旧中文锚点从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 CommandPalette 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_commandpalette_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 CommandPalette typed 领域文件 {name}"


def test_commandpalette_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer", "JsonNodeOptions"):
        assert forbidden not in page, f"CommandPalettePage.xaml.cs 仍含 {forbidden}"
    assert "using System.Text.Json" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "PageUi.Truth(" not in page
    assert not re.search(r"(?<![A-Za-z0-9_])S\(", page), "CommandPalettePage 仍调用旧 S()"
    assert not re.search(r"(?<![A-Za-z0-9_])Truth\(", page), "CommandPalettePage 仍调用旧 Truth()"


def test_commandpalette_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.CommandPalette;",
        "CommandPalettePageViewModel",
        "_vm.AcceptCatalog(catalog)",
        "_vm.ClearCatalog();",
        "var catalog = _vm.Catalog;",
        "_vm.ShownCapabilities",
        "_vm.FillingCapabilities",
        "_vm.BeginCapabilities();",
        "_vm.EndCapabilities();",
        "_vm.SearchCapabilities(query);",
        "_vm.CapabilityAt(index).Describe();",
        "CommandPaletteViewParser.MyActions(r) ?? new CommandPaletteMyActionsView();",
        "CommandPalettePlanJson.Parse(PlanBox.Text)",
        "CommandPalettePlanJson.PlanObject(plan)",
        "CommandPalettePlanJson.PlanText(CommandPlanCompiler.Compile(routes))",
        "CapabilityCatalog.LoadDefault()",
        "RegistryDigest",
        "Describe()",
    ):
        assert needle in page, f"CommandPalettePage 未接 typed view model：{needle}"

    # 既有服务调用与参数形态保留。
    for call in (
        "_svc.Ensure()",
        "_svc.Agent.Require().CheckPlanObject(CommandPalettePlanJson.PlanObject(plan))",
        "_svc.MyActions.Require().List()",
        'CommandPlanCompiler.Compile(routes)',
        "_workspace.Commands(\"\")",
        "_workspace.Commands(args.QueryText)",
        "CommandHistory.Recent()",
        "CommandHistory.Record(route.Id)",
        "CommandNl.Resolve(args.QueryText)",
        "Frame.Navigate(typeof(MyActionsPage), ServiceGraph.Current)",
    ):
        assert call in page, f"CommandPalettePage 未保留既有调用：{call}"
    assert page.count("_svc.Ensure()") == 2

    vm = _read(DOMAIN / "CommandPalettePageViewModel.cs")
    assert "public sealed class CommandPalettePageViewModel" in vm
    for member in ("Catalog", "ShownCapabilities", "FillingCapabilities", "AcceptCatalog(",
                   "ClearCatalog(", "BeginCapabilities(", "EndCapabilities(", "SearchCapabilities(",
                   "CapabilityAt("):
        assert member in vm, f"CommandPalettePageViewModel 缺 {member}"
    assert "Microsoft.UI.Xaml" not in vm
    assert "System.Text.Json" not in vm
    assert "MyActionsService" not in vm


def test_commandpalette_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "_svc." not in text, f"{name} 不应直接持有服务"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), \
                f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "System.Text.Json.Nodes" not in texts[name], f"{name} 不应引用旧节点命名空间"

    payload = texts["CommandPalettePayload.cs"]
    assert "System.Text.Json.Nodes" in payload
    assert "class CommandPalettePlanDraft" in payload
    for anchor in (
        'JsonNode.Parse(text ?? "") is JsonObject node',
        "public static CommandPalettePlanDraft? Parse(string? text)",
        "public static JsonObject PlanObject(CommandPalettePlanDraft draft)",
        "public static string PlanText(JsonObject plan)",
        "return plan.ToJsonString();",
        "ArgumentNullException.ThrowIfNull(draft)",
        "ArgumentNullException.ThrowIfNull(plan)",
    ):
        assert anchor in payload, f"CommandPalettePayload 缺边界锚点 {anchor!r}"

    helper = texts["CommandPaletteText.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 ToJsonString 语义的紧凑 JSON 文本转换"
    for method in ("Root(CoreResponse", "Property(JsonElement", "Trimmed(JsonElement",
                   "RawOr(JsonElement", "ArrayItems(JsonElement"):
        assert method in helper, f"CommandPaletteText 缺 {method}"
    for anchor in (".Trim('\"')", 'kind is JsonValueKind.Null or JsonValueKind.Undefined', "EnumerateArray()"):
        assert anchor in helper, f"CommandPaletteText 缺读面锚点 {anchor!r}"

    views = texts["CommandPaletteViews.cs"]
    for name in ("CommandPaletteMyActionView", "CommandPaletteMyActionsView"):
        assert name in views, f"CommandPaletteViews 缺 typed view {name}"
    for member in ("Id", "Name", "Version", "StepCount", "WriteStepCount", "ActionDigest",
                   "Actions", "Shown", "Total", "InvalidCount", "ListDigest"):
        assert member in views, f"CommandPaletteViews 缺字段 {member}"

    parser = texts["CommandPaletteViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonValueKind.Object" in parser
    assert "class CommandPaletteViewParser" in parser
    for anchor in (
        "public static CommandPaletteMyActionsView? MyActions(CoreResponse response)",
        'CommandPaletteText.ArrayItems(r, "actions")',
        "item.ValueKind != JsonValueKind.Object",
        'CommandPaletteText.Trimmed(item, "id")',
        'CommandPaletteText.Trimmed(item, "name")',
        'CommandPaletteText.RawOr(item, "version", "?")',
        'CommandPaletteText.RawOr(item, "step_count", "0")',
        'CommandPaletteText.RawOr(item, "write_step_count", "0")',
        'CommandPaletteText.Trimmed(item, "action_digest")',
        "Shown = actions.Count",
        'CommandPaletteText.RawOr(r, "total", "0")',
        'CommandPaletteText.RawOr(r, "invalid_count", "0")',
        'CommandPaletteText.Trimmed(r, "list_digest")',
    ):
        assert anchor in parser, f"CommandPaletteViewParser 缺读面锚点 {anchor!r}"


def test_commandpalette_page_keeps_handlers_controls_old_copy_and_routes() -> None:
    page = _read(PAGE)
    copy = page + "\n" + _zh_copy(page)
    xaml = _read(XAML)
    for handler in ("OnQuery", "OnCompose", "OnValidatePlan", "OnOpen", "OnCapabilityQueryChanged",
                    "OnCapabilitySelectionChanged", "OnMyActionsRefresh", "OnMyActionsOpen", "OnMyActionOpen"):
        assert handler in xaml, f"CommandPalettePage.xaml 缺事件 {handler}"
        assert handler in page, f"CommandPalettePage 缺处理器 {handler}"
    for control in ("QueryBox", "RecentText", "PlanRoutesBox", "PlanBox", "CommandList", "StatusText",
                    "CapabilityQueryBox", "CapabilityMetaText", "CapabilityList", "CapabilityDetailBox",
                    "MyActionsRefreshButton", "MyActionsOpenButton", "MyActionsMetaText", "MyActionsList"):
        assert re.search(r'x:Name="' + control + r'"', xaml), f"CommandPalettePage.xaml 缺 x:Name 控件 {control}"

    for method in ("LoadCapabilityCatalog", "OnCapabilityQueryChanged", "ShowCapabilities",
                   "OnCapabilitySelectionChanged", "OnQuery", "OnCompose", "OnValidatePlan",
                   "LoadMyActions", "OnMyActionsRefresh", "OnMyActionsOpen", "OnMyActionOpen",
                   "Show", "OnOpen", "Navigate"):
        assert re.search(r"\b" + method + r"\b", page), f"CommandPalettePage 缺旧方法锚点 {method}"

    for anchor in (
        "最近：", " · ", " 个能力 · ", " · digest ", "…",
        "能力目录不可用（digest/文件校验失败）：", "未加载任何能力；不会展示可能过期的菜单。",
        "只读/无桶", " [deprecated→", " 个能力匹配 · ",
        "先生成计划", "已生成计划；未执行", "计划通过校验", "计划解析失败：",
        "我的动作不可用：", "我的动作 ", " · invalid=", " · list_digest=",
        " · 点击条目进入我的动作页查看步骤与运行（写步骤必须逐个显式选中批准；不自动补 consent/confirm）",
        " · v", " · 步骤 ", " · 写步骤 ",
        " 尚未接页面", " 个命令",
    ):
        assert anchor in copy, f"CommandPalettePage 缺旧文案锚点 {anchor}"

    for anchor in (
        'route.Title + "  ·  " + route.Id',
        "if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }",
        'if (PlanBox.Text.Length == 0) { StatusText.Text = UxText.Get("UxCode_CommandPalette_PlanNotGenerated"); return; }',
        'catch (Exception ex) { StatusText.Text = UxText.Get("UxCode_CommandPalette_PlanParseFailedPrefix") + ex.Message; }',
    ):
        assert anchor in page, f"CommandPalettePage 缺行为锚点 {anchor}"
    for route_anchor in (
        'UxText.Format("UxCode_CommandPalette_RouteNotWiredFormat", id)',
        'UxText.Format("UxCode_CommandPalette_CatalogMetaFormat",',
        'UxText.Format("UxCode_CommandPalette_MyActionRowFormat",',
        'UxText.Format("UxCode_CommandPalette_MyActionsMetaFormat",',
        'UxText.Get("UxCode_CommandPalette_CatalogNotLoaded")',
    ):
        assert route_anchor in page, f"CommandPalettePage 缺旧文案的 UxText 资源路由 {route_anchor}"

    for route in (
        '"library.home"', '"library.search"', '"capture.import"', '"author.editor"',
        '"author.reader"', '"author.flow"', '"assemble.export"', '"packs.center"',
        '"automate.batch"', '"automate.ccos"', '"review.review"', '"review.validation"',
        '"share"', '"system.settings"', '"assemble.delivery"', '"system.security"',
        '"system.migration"', '"sync.portable"', '"my-actions"', "_ => null",
    ):
        assert route in page, f"CommandPalettePage 路由表缺 {route}"
    assert "private bool Navigate(string id)" in page
    assert "Frame.Navigate(page);" in page
    assert "return true;" in page

    for anchor in ("AutomationProperties.Name", "AccessKey", "AutomationProperties.HeadingLevel"):
        assert anchor in xaml, f"CommandPalettePage.xaml 缺读屏/键盘锚点 {anchor}"
    assert "MyActionsList" in xaml and "LoadMyActions" in page and "MyActionsPage" in page
    assert "CapabilityCatalog.LoadDefault()" in page
    assert "Describe()" in page
    assert "RegistryDigest" in page


def test_commandpalette_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "CommandPaletteViewTests.Run(Check)" in program
    tests = _read(TESTS / "CommandPaletteViewTests.cs")
    for needle in (
        "CommandPaletteViewParser.MyActions", "CommandPaletteText.Trimmed", "CommandPaletteText.RawOr",
        "CommandPaletteText.ArrayItems", "CommandPalettePlanJson.Parse", "CommandPalettePlanJson.PlanObject",
        "CommandPalettePlanJson.PlanText", "CommandPalettePageViewModel", "AcceptCatalog", "ClearCatalog",
        "SearchCapabilities", "CapabilityAt", "BeginCapabilities", "EndCapabilities",
        "JsonNode.DeepEquals", "ToJsonString", "LegacyTrim", "LegacyRaw", "LegacyRow", "LegacyMeta",
        "JsonException", "ArgumentNullException", "CapabilityCatalog.LoadDefault()",
        '"my actions meta equals legacy expression"',
        '"my action row equals legacy expression "',
        '"my action null/string/number fallback semantics"',
        '"my actions non-array actions yields empty"',
        '"Trimmed equals legacy Trim(ToJsonString) for "',
        '"RawOr equals legacy ToJsonString fallback for "',
        '"plan payload equals legacy JsonNode.Parse object"',
        '"plan malformed JSON throws JsonException"',
        '"plan text equals legacy Compile(routes).ToJsonString()"',
        '"view model search matches catalog Search count"',
        '"view model ClearCatalog clears catalog and shown"',
    ):
        assert needle in tests, f"CommandPaletteViewTests 未覆盖 {needle}"
