"""A-02：AssemblyViewPage 接入 typed Domain/AssemblyView 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. AssemblyViewPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / JsonElement / JsonDocument / JsonSerializer / ToJsonString）。
2. 读/展示/写动作结果全部经 Domain/AssemblyView 的 typed view / parser / text / view model；
   页面仍保留原 AssemblyViewService 的 6 个调用与入参次序。
3. XAML 控件名/事件/旧文案/a11y/v6_62 静态锚点不变。
4. Domain/AssemblyView 全文件 UI-free、0 旧 JSON 节点类型、0 服务调用。
5. Core 测试已接线并覆盖 parser / text / truth / view model。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "AssemblyView"
PAGE = SRC / "NFStudio.App" / "Pages" / "AssemblyViewPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "AssemblyViewPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "AssemblyViewService.cs"
APP = SRC / "NFStudio.App"
MAIN_XAML = APP / "MainWindow.xaml"
MAIN_CS = APP / "MainWindow.xaml.cs"
APP_SERVICES = APP / "AppServices.cs"
SERVICE_GRAPH_BUILDER = APP / "ServiceGraphBuilder.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = APP / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = APP / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "AssemblyViewViews.cs",
    "AssemblyViewText.cs",
    "AssemblyViewViewParser.cs",
    "AssemblyViewPageViewModel.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 资源值；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 AssemblyViewPage 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_assemblyview_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 AssemblyView typed 领域文件 {name}"


def test_assemblyview_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer", "JsonNodeOptions"):
        assert forbidden not in page, f"AssemblyViewPage.xaml.cs 仍含 {forbidden}"
    assert "using System.Text.Json" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "PageUi.Truth(" not in page
    assert not re.search(r"(?<![A-Za-z0-9_])S\(", page), "AssemblyViewPage 仍调用旧 S()"
    assert not re.search(r"(?<![A-Za-z0-9_])Truth\(", page), "AssemblyViewPage 仍调用旧 Truth()"
    assert "_svc.Ensure()" not in page


def test_assemblyview_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.AssemblyView;",
        "AssemblyViewPageViewModel",
        "_vm.SetOrder(",
        "_vm.Order",
        "_vm.ViewDigest",
        "_vm.SelectedId",
        "_vm.Loading",
        "_vm.BeginLoading()",
        "_vm.EndLoading()",
        "_vm.AcceptView(view)",
        "_vm.AcceptSelection(",
        "_vm.DropSelection()",
        "_vm.IsCurrentSelection(id)",
        "_vm.Action(action)",
        "AssemblyViewViewParser.Show(r)",
        "AssemblyViewViewParser.Select(r)",
        "AssemblyViewViewParser.SubmitTask(r)",
        "AssemblyViewViewParser.Execute(r)",
        "private void ShowDiff(AssemblyViewDiffView? diff)",
        "private AssemblyViewActionView? ActionNode(string action)",
    ):
        assert needle in page, f"AssemblyViewPage 未接 typed view model：{needle}"

    # 同一 AssemblyViewService 的读/写调用与入参次序仍在页面。
    for service_call in (
        "_svc.AssemblyViews.Show(_vm.Order)",
        '_svc.AssemblyViews.Select(_vm.Order, id, "", _vm.ViewDigest)',
        "_svc.AssemblyViews.Actions(_vm.Order, id)",
        "_svc.AssemblyViews.Select(_vm.Order, _vm.SelectedId, against, _vm.ViewDigest)",
        '_svc.AssemblyViews.SubmitTask(_vm.Order, _vm.SelectedId, (TaskKindBox.Text ?? "").Trim(), "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "")',
        '_svc.AssemblyViews.Execute(_vm.Order, _vm.SelectedId, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "")',
    ):
        assert service_call in page, f"AssemblyViewPage 未保留同一 AssemblyViewService 调用：{service_call}"
    assert page.count("_svc.AssemblyViews is null") >= 4
    assert "_svc.AssemblyViews?.Root" in page

    vm = _read(DOMAIN / "AssemblyViewPageViewModel.cs")
    assert "public sealed class AssemblyViewPageViewModel" in vm
    for member in ("Order", "ViewDigest", "SelectedId", "View", "Selection", "Loading", "SetOrder(",
                   "BeginLoading(", "EndLoading(", "AcceptView(", "DropSelection(", "IsCurrentSelection(",
                   "AcceptSelection(", "Action(", "ClearView("):
        assert member in vm, f"AssemblyViewPageViewModel 缺 {member}"
    assert "AssemblyViewService" not in vm
    assert "Microsoft.UI.Xaml" not in vm
    assert "System.Text.Json" not in vm


def test_assemblyview_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "_svc." not in text, f"{name} 不应直接持有服务"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用旧节点命名空间"

    helper = texts["AssemblyViewText.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S / compact 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "value.ValueKind == JsonValueKind.True" in helper, "旧 Truth 严格布尔语义丢失"
    assert "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)" in helper
    for method in ("Root(CoreResponse", "Property(JsonElement", "Text(JsonElement", "Compact(JsonElement",
                   "Truth(JsonElement", "Object(JsonElement", "ArrayItems(JsonElement", "ObjectItems(JsonElement"):
        assert method in helper, f"AssemblyViewText 缺 {method}"

    views = texts["AssemblyViewViews.cs"]
    for name in ("AssemblyViewNodeView", "AssemblyViewStageView", "AssemblyViewMissingView", "AssemblyViewView",
                 "AssemblyViewActionView", "AssemblyViewDiffLineView", "AssemblyViewDiffView",
                 "AssemblyViewDetailView", "AssemblyViewSelectionView", "AssemblyViewSubmitTaskView",
                 "AssemblyViewExecuteView"):
        assert name in views, f"AssemblyViewViews 缺 typed view {name}"
    for member in ("SummaryText", "SummaryAvailable", "SummaryMissing", "FirstNode", "AvailableTruth",
                   "InputTemplate", "DetailDigest", "DiffDigest", "PreviewContent", "TaskId", "TaskDigest",
                   "LinkPath", "Already", "GateAction", "RecordId", "Lines", "Actions"):
        assert member in views, f"AssemblyViewViews 缺字段 {member}"

    parser = texts["AssemblyViewViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    assert "class AssemblyViewViewParser" in parser
    for method in ("Show(CoreResponse", "Select(CoreResponse", "Diff(JsonElement", "SubmitTask(CoreResponse",
                   "Execute(CoreResponse"):
        assert method in parser, f"AssemblyViewViewParser 缺 {method}"
    for anchor in (
        'ObjectItems(r, "stages")',
        'ObjectItems(st, "nodes")',
        'ArrayItems(r, "missing")',
        'Property(r, "summary")',
        'Object(r, "detail") is { } d',
        'Compact(detailValue)',
        'ObjectItems(d, "actions")',
        'Truth(a, "available")',
        'Compact(a, "input_template")',
        'Object(r, "selection")',
        'Object(r, "diff")',
        'ArrayItems(diff, "lines")',
        'Text(r, "task_id")',
        'Text(r, "gate_action")',
    ):
        assert anchor in parser, f"AssemblyViewViewParser 缺读面锚点 {anchor!r}"


def test_assemblyview_page_keeps_handlers_controls_and_old_copy() -> None:
    page_src = _read(PAGE)
    xaml = _read(XAML)
    page = page_src + "\n" + _zh_copy(page_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for handler in ("OnPageKeyDown", "OnBack", "OnOrderKeyDown", "OnShow", "OnNodeSelected", "OnAgainstKeyDown",
                    "OnDiff", "OnSelect", "OnSubmitTask", "OnExecute", "OnRollbackHint"):
        assert handler in xaml, f"AssemblyViewPage.xaml 缺事件 {handler}"
        if handler != "OnBack":
            assert re.search(r"\b" + handler + r"\b", page), f"AssemblyViewPage 缺处理器 {handler}"
    for control in ("BackButton", "OrderIdBox", "ShowButton", "RefreshButton", "RootText", "ViewDigestText",
                    "ErrorText", "InputList", "RecipeList", "RunList", "ArtifactList", "DeliveryList", "MissingText",
                    "SelectedNodeText", "DetailBox", "PreviewBox", "AgainstBox", "DiffButton", "DiffBox",
                    "ActionsList", "ActionTemplateText", "ViewActionButton", "DiffActionButton", "TaskKindBox",
                    "TaskTitleBox", "SubmitTaskButton", "ExecuteButton", "RollbackButton", "ReasonBox",
                    "ConfirmCheck", "ActionResultText"):
        assert re.search(r'x:Name="' + control + r'"', xaml), f"AssemblyViewPage.xaml 缺 x:Name 控件 {control}"
    for method in ("BoxFor", "OnShow", "OnNodeSelected", "SelectNode", "ShowDiff", "OnDiff", "ActionNode",
                   "UpdateActionHints", "OnRollbackHint", "OnSubmitTask", "OnExecute"):
        assert re.search(r"\b" + method + r"\b", page), f"AssemblyViewPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "VirtualKey.Enter", "核心服务未就绪", "先选一个节点",
        "数据根：", "(未就绪)",
        " · show/select/actions 只读零写 · submit-task/execute 是写 op（fs_write + edit + consent + confirm + 非空 reason）· execute 经 V6-56 human gate · rollback 只指既有 V6-47 undo",
        '"view=" + view.Id + " · order=" + _vm.Order + " · view_digest=" + _vm.ViewDigest + " · summary=" + view.SummaryText',
        "节点 {0}，状态 {1}，digest {2}，回车查看详情预览差异动作",
        "无缺段", "缺段/缺件（not_available，不伪造）：", "产物 ", " 可用 / ", " 缺",
        "该生产单五段链为空（缺段原因见左列）",
        " · available=", " · why=", "（详情/预览/diff 同 digest=", "（diff digest=",
        " · kind=", "reason=", " · already=", " · link=", "gate_action=", " · gate_record=", "task_id=",
        " · digest=", "eligible", "disabled", "回滚资格：", "执行节点闸门动作，available=", "回滚动作：",
        "无回滚描述", "（由既有 V6-47 action-undo 重验后执行；此按钮不发写请求）",
        "被拒（零写，尊重 V6-56 gate）：",
        "private void ShowDiff(AssemblyViewDiffView? diff)",
        "if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }",
    ):
        assert anchor in page, f"AssemblyViewPage 缺旧文案/行为锚点 {anchor}"

    for routed in (
        'UxText.Format("UxCode_AssemblyView_RootTextFormat"',
        'UxText.Get("UxCode_AssemblyView_RootNotReady")',
        'UxText.Get("UxCode_AssemblyView_CoreServiceNotReady")',
        'UxText.Format("UxCode_AssemblyView_NodeAutomationNameFormat", id, state, digest)',
        'UxText.Format("UxCode_AssemblyView_MissingNoneFormat"',
        'UxText.Format("UxCode_AssemblyView_MissingListFormat"',
        'UxText.Get("UxCode_AssemblyView_FiveStageChainEmpty")',
        'UxText.Format("UxCode_AssemblyView_SelectionSummaryFormat"',
        'UxText.Format("UxCode_AssemblyView_ActionAutomationNameFormat"',
        'UxText.Get("UxCode_AssemblyView_SelectNodeFirstError")',
        'UxText.Format("UxCode_AssemblyView_DiffSelectionSummaryFormat"',
        'UxText.Format("UxCode_AssemblyView_ExecuteAutomationNameFormat"',
        'UxText.Format("UxCode_AssemblyView_RollbackEligibilityFormat"',
        'UxText.Format("UxCode_AssemblyView_RollbackAutomationNameFormat"',
        'UxText.Get("UxCode_AssemblyView_NoRollbackDescription")',
        'UxText.Format("UxCode_AssemblyView_RollbackDescriptionFormat"',
        'UxText.Format("UxCode_AssemblyView_ExecuteRejectedFormat"',
    ):
        assert routed in page_src, f"AssemblyViewPage 缺 UxText 路由 {routed}"

    for anchor in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "KeyDown", "TabIndex"):
        assert anchor in xaml, f"AssemblyViewPage.xaml 缺读屏/键盘锚点 {anchor}"
    assert "AutomationProperties.SetName(" in page

    combined = "\n".join(p.read_text(encoding="utf-8") for p in (PAGE, XAML, SERVICE, APP_SERVICES, SERVICE_GRAPH_BUILDER, MAIN_XAML, MAIN_CS))
    for anchor in (
        "assembly-view-show", "assembly-view-select", "assembly-view-actions",
        "assembly-view-submit-task", "assembly-view-execute", "AssemblyViewService",
        "AssemblyViews = new AssemblyViewService", "AssemblyViewPage", "OnAssemblyView",
        "AssemblyViewNav", "AutomationProperties", "TabIndex", "NF-AV-010", "V6-56", "V6-47",
    ):
        assert anchor in combined, f"AssemblyView 静态面缺旧契约锚点 {anchor}"


def test_assemblyview_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "AssemblyViewViewTests.Run(Check)" in program
    tests = _read(TESTS / "AssemblyViewViewTests.cs")
    for needle in (
        "AssemblyViewViewParser.Show", "AssemblyViewViewParser.Select", "AssemblyViewViewParser.Diff",
        "AssemblyViewViewParser.SubmitTask", "AssemblyViewViewParser.Execute",
        "AssemblyViewText.Text", "AssemblyViewText.Truth", "AssemblyViewText.Compact",
        "AssemblyViewText.ObjectItems", "AssemblyViewPageViewModel", "AcceptView", "AcceptSelection",
        "DropSelection", "IsCurrentSelection", "BeginLoading", "EndLoading", "SetOrder", "ClearView",
        "JsonNode.Parse", "ToJsonString", "LegacyS", "LegacyTruth", "TryGetValue<bool>",
        '"show summary text equals legacy compact JSON text"',
        '"select detail text equals legacy compact JSON text"',
        '"action input_template equals legacy ToJsonString "',
        '"Text equals legacy S for "', '"Compact equals legacy ToJsonString for "',
        '"Truth equals legacy Truth for "',
        '"show first stage kind/label and object-only nodes"',
        '"show missing skips JSON null entries"',
        '"select actions keep only object entries"',
        '"action numeric available truth false / object why / null template empty"',
        '"submit-task fields with S text already"', '"execute fields with S text already"',
        '"view model AcceptView sets view and resets selection"',
        '"view model current selection requires same id and digest"',
        '"view model ClearView resets view and selection"',
        "NFStudio.CoreClient",
    ):
        assert needle in tests, f"AssemblyViewViewTests 未覆盖 {needle}"


def test_assemblyview_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 17, f"AssemblyViewPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"AssemblyView 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"AssemblyView 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    for forbidden in ("数据根：", "核心服务未就绪", "先选一个节点", "该生产单五段链为空"):
        assert forbidden not in page, f"AssemblyViewPage 仍含硬编码文案: {forbidden}"
    for path in DOMAIN.glob("*.cs"):
        src = _read(path)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{path.name} 出现 CJK 字面量"
