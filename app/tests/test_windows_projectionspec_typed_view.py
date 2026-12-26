"""A-02：ProjectionSpecPage 接入 typed Domain/ProjectionSpec 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. ProjectionSpecPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / JsonElement / JsonDocument / JsonSerializer / ToJsonString）。
2. 读/展示/请求输入路径全部经 Domain/ProjectionSpec 的 typed view / parser / text / view model / 输入请求边界；
   页面仍保留原 ProjectionSpecService 调用（List/Show/Validate/Preview/Apply）。
3. XAML 控件名/事件/旧文案/错误文案/v6_35 静态锚点不变。
4. Domain/ProjectionSpec 不依赖 UI；JSON 节点类型只允许出现在输入请求边界文件（ProjectionSpecRequestJson.cs）。
5. Core 测试已接线并覆盖 parser / text / 输入解析与请求 / ViewModel。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ProjectionSpec"
PAGE = SRC / "NFStudio.App" / "Pages" / "ProjectionSpecPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ProjectionSpecPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "ProjectionSpecService.cs"
APP = SRC / "NFStudio.App"
MAIN_XAML = APP / "MainWindow.xaml"
MAIN_CS = APP / "MainWindow.xaml.cs"
APP_SERVICES = APP / "AppServices.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

DOMAIN_FILES = (
    "ProjectionSpecViews.cs",
    "ProjectionSpecJson.cs",
    "ProjectionSpecViewParser.cs",
    "ProjectionSpecText.cs",
    "ProjectionSpecPageViewModel.cs",
    "ProjectionSpecRequestJson.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "ProjectionSpecRequestJson.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(lang: str) -> dict[str, str]:
    app = SRC / "NFStudio.App"
    tree = ET.parse(app / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _zh_projectionspec() -> str:
    return "\n".join(v for k, v in _resw("zh-CN").items() if k.startswith("UxCode_ProjectionSpec_"))


def test_projectionspec_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 ProjectionSpec typed 领域文件 {name}"


def test_projectionspec_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer", "JsonNodeOptions"):
        assert forbidden not in page, f"ProjectionSpecPage.xaml.cs 仍含 {forbidden}"
    assert "using System.Text.Json" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "PageUi.Truth(" not in page
    assert "_svc.Ensure()" not in page


def test_projectionspec_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.ProjectionSpec;",
        "ProjectionSpecPageViewModel",
        "_vm.BeginRefresh()",
        "_vm.EndRefresh()",
        "_vm.Loading",
        "_vm.Count",
        "_vm.AddId(",
        "_vm.IdAt(",
        "ProjectionSpecDraft?",
        "ProjectionSpecSourcesDraft?",
        "private ProjectionSpecDraft? ReadSpec()",
        "private ProjectionSpecSourcesDraft? ReadSources()",
        "ProjectionSpecRequestJson.TryReadSpec(",
        "ProjectionSpecRequestJson.TryReadSources(",
        "ProjectionSpecRequestJson.Spec(spec)",
        "ProjectionSpecRequestJson.Sources(sources)",
    ):
        assert needle in page, f"ProjectionSpecPage 未接 typed view model：{needle}"

    for call in (
        "ProjectionSpecViewParser.Listing(",
        "ProjectionSpecViewParser.Detail(",
        "ProjectionSpecViewParser.Validation(",
        "ProjectionSpecViewParser.Preview(",
        "ProjectionSpecViewParser.Apply(",
        "ProjectionSpecPageText.SpecLine(",
        "ProjectionSpecPageText.InvalidLine(",
        "ProjectionSpecPageText.IssueLine(",
        "ProjectionSpecPageText.PlacementLine(",
        "ProjectionSpecPageText.ListStatus(",
        "ProjectionSpecPageText.DetailDigest(",
        "ProjectionSpecPageText.LoadedStatus(",
        "ProjectionSpecPageText.ValidationDigest(",
        "ProjectionSpecPageText.ValidationStatus(",
        "ProjectionSpecPageText.PreviewDigest(",
        "ProjectionSpecPageText.PreviewStatus(",
        "ProjectionSpecPageText.ApplyDigest(",
        "ProjectionSpecPageText.ApplyStatus(",
    ):
        assert call in page, f"ProjectionSpecPage 未走 typed 解析/文案：{call}"

    # 同一 ProjectionSpecService 的读/写调用仍在页面（v6_35 经 ProjectionSpecService 走同一核心 op）。
    for service_call in (
        "_svc.ProjectionSpecs.SpecList()",
        "_svc.ProjectionSpecs.SpecShow(id)",
        "_svc.ProjectionSpecs.SpecValidate(ProjectionSpecRequestJson.Spec(spec))",
        "_svc.ProjectionSpecs.SpecPreview(ProjectionSpecRequestJson.Spec(spec), ProjectionSpecRequestJson.Sources(sources), SourceGraph())",
        "_svc.ProjectionSpecs.SpecApply(ProjectionSpecRequestJson.Spec(spec), true, ProjectionSpecRequestJson.Sources(sources), SourceGraph())",
    ):
        assert service_call in page, f"ProjectionSpecPage 未保留同一 ProjectionSpecService 调用：{service_call}"
    assert "_svc.ProjectionSpecs is null" in page
    assert "_svc.ProjectionSpecs?.Root" in page

    vm = _read(DOMAIN / "ProjectionSpecPageViewModel.cs")
    assert "public sealed class ProjectionSpecPageViewModel" in vm
    for member in ("Ids", "Count", "Loading", "BeginRefresh(", "AddId(", "EndRefresh(", "IdAt("):
        assert member in vm, f"ProjectionSpecPageViewModel 缺 {member}"
    assert "ProjectionSpecService" not in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_projectionspec_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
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

    request = texts["ProjectionSpecRequestJson.cs"]
    request_copy = request + "\n" + _zh_projectionspec()
    assert "System.Text.Json.Nodes" in request
    assert "class ProjectionSpecDraft" in request and "class ProjectionSpecSourcesDraft" in request
    assert "public static bool TryReadSpec(string? text, out ProjectionSpecDraft? draft, out string error)" in request
    assert "public static bool TryReadSources(string? text, out ProjectionSpecSourcesDraft? sources, out string error)" in request
    assert "public static JsonObject Spec(ProjectionSpecDraft draft)" in request
    assert "public static JsonArray? Sources(ProjectionSpecSourcesDraft? sources) => sources?.Node;" in request
    for anchor in (
        'JsonNode.Parse(text ?? "") is JsonObject o',
        'if (o["sources"] is JsonArray inner)',
        'if (o["kind"] is not null && o["ref"] is not null)',
        "new JsonArray(o.DeepClone())",
        "var trimmed = (text ?? \"\").Trim();",
        "if (trimmed.Length == 0) return true;",
        "NF-E-002",
        "NF-E-003",
        "声明不是 JSON 对象",
        "声明 JSON 解析失败：",
        "sources 需是数组或 {sources:[...]} 或 {kind,ref}",
        "sources JSON 解析失败：",
        "检查 JSON 语法（UTF-8、无尾逗号）",
        "按 CLI.md V6-35 的 sources 形状给",
        "catch (JsonException ex)",
        "ArgumentNullException.ThrowIfNull(draft)",
    ):
        assert anchor in request_copy, f"ProjectionSpecRequestJson 缺输入边界锚点 {anchor!r}"
    for anchor in (
        'CoreUxText.Get("UxCode_ProjectionSpec_SpecNotJsonObjectError")',
        'CoreUxText.Format("UxCode_ProjectionSpec_SpecJsonParseFailedFormat", ex.Message)',
        'CoreUxText.Get("UxCode_ProjectionSpec_SourcesShapeError")',
        'CoreUxText.Format("UxCode_ProjectionSpec_SourcesJsonParseFailedFormat", ex.Message)',
    ):
        assert anchor in request, f"ProjectionSpecRequestJson 缺资源路由 {anchor!r}"
    assert "_svc." not in request

    views = texts["ProjectionSpecViews.cs"]
    for name in (
        "ProjectionSpecIssueView", "ProjectionSpecSourceView", "ProjectionSpecItemView",
        "ProjectionSpecInvalidView", "ProjectionSpecListView", "ProjectionSpecPlacementView",
        "ProjectionSpecDetailView", "ProjectionSpecValidationView", "ProjectionSpecPreviewView",
        "ProjectionSpecApplyView",
    ):
        assert name in views, f"ProjectionSpecViews 缺 typed view {name}"
    for member in ("SpecText", "DeclaredSpecDigest", "RulesCount", "IndexBase", "ErrorCount",
                   "PlacementCount", "Writes", "Placements", "Already", "Valid", "Source"):
        assert member in views, f"ProjectionSpecViews 缺字段 {member}"

    parser = texts["ProjectionSpecViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    assert "class ProjectionSpecViewParser" in parser
    for method in ("Listing(CoreResponse", "Detail(CoreResponse", "Validation(CoreResponse",
                   "Preview(CoreResponse", "Apply(CoreResponse"):
        assert method in parser, f"ProjectionSpecViewParser 缺 {method}"
    for anchor in (
        'ObjectItems(r, "specs")',
        'ObjectItems(r, "invalid")',
        'ObjectItems(root, "issues")',
        'ObjectItems(root, "placements")',
        'Object(r, "spec") is not { } spec',
        'Compact(spec)',
        'Object(r, "graph") is { } graph',
        'IsTrue(p, "valid")',
        'IsTrue(r, "valid")',
        'IsTrue(r, "already")',
        'Object(p, "source") is { } src',
    ):
        assert anchor in parser, f"ProjectionSpecViewParser 缺读面锚点 {anchor!r}"

    helper = texts["ProjectionSpecJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "ValueKind == JsonValueKind.True" in helper, "旧 GetValue<bool>() 严格布尔语义丢失"
    assert "ObjectItems(JsonElement parent, string name)" in helper
    assert 'value.Value.ValueKind != JsonValueKind.Array' in helper

    text = texts["ProjectionSpecText.cs"] + "\n" + _zh_projectionspec()
    assert "class ProjectionSpecPageText" in text
    for anchor in (
        "Short", "…", " · path=", " → 修：", "INVALID ", "@", "valid=", "rules=", "digest=",
        "source=", "投影声明列表已刷新：specs=", " · invalid=", "（只读，未写盘）",
        "spec_id=", " · spec_version=", " · spec_digest=", " · declared=", "已加载声明 ",
        "（valid=", "；只读）", " · index_base=", "声明合法（未写盘）", "声明不合法：issues=",
        "（未写盘，见问题列表）", "graph_id=", "projection_digest=", "graph_digest=",
        "preview_digest=", "placements=", "writes=", "预览通过：将生成 ", " 个放置（只读零写盘；确认后点应用）",
        "预览不通过：issues=", "（只读零写盘；见问题列表）", " · path=", " → ",
        "render_digest=", " · rule=", " · template=", "已存在同内容 graph（幂等，未重写）：",
        "已应用：生成 graph ", "（旧 graph 不重写）",
    ):
        assert anchor in text, f"ProjectionSpecText 缺旧文案锚点 {anchor!r}"


def test_projectionspec_page_keeps_handlers_controls_and_old_copy() -> None:
    page = _read(PAGE)
    page_copy = page + "\n" + _zh_projectionspec()
    xaml = _read(XAML)
    back = _read(PAGE_BACK)
    for handler in ("OnSpecSelected", "OnSpecKeyDown", "OnRefresh", "OnShow", "OnValidate", "OnPreview", "OnApply"):
        assert handler in xaml, f"ProjectionSpecPage.xaml 缺事件 {handler}"
        assert handler in page, f"ProjectionSpecPage 缺处理器 {handler}"
    assert "OnBack" in xaml and "OnBack" in back, "ProjectionSpecPage 返回处理器/绑定丢失"
    for control in (
        "BackButton", "RootText", "SpecList", "RefreshButton", "ShowButton", "SpecEditor",
        "SourcesEditor", "SourceGraphBox", "ValidateButton", "PreviewButton", "ConfirmCheck",
        "ApplyButton", "StatusText", "DigestText", "ErrorText", "IssueList", "PlacementList",
    ):
        assert re.search(r'x:Name="' + control + r'"', xaml), f"ProjectionSpecPage.xaml 缺 x:Name 控件 {control}"
    for method in ("ClearErrors", "ShowIssues", "ShowPlacements", "RefreshAll", "OnSpecKeyDown",
                   "OnSpecSelected", "LoadSpec", "OnRefresh", "OnShow", "ReadSpec", "ReadSources",
                   "SourceGraph", "OnValidate", "OnPreview", "OnApply"):
        assert re.search(r"\b" + method + r"\b", page), f"ProjectionSpecPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Enter", "数据根：", "(未就绪)",
        " · 来源：builtin spec_core_three / spec_longform_compact + <root>/projection-specs/*.json（source/path/digest 可追）",
        "投影声明服务未就绪：", "请稍后重试", "读取投影声明列表失败（见错误与修复）",
        "加载声明 ", " 失败（见错误与修复）",
        "先在列表选一个声明（或在声明编辑器直接编辑后点校验）",
        "校验调用失败（见错误与修复）", "预览调用失败（见错误与修复）",
        "需先勾选「我确认应用声明」再点应用：未确认零写入",
        "应用失败（零写入；见错误与修复）",
        "if (ErrorText.Text.Length > 0) return;", "if (spec is null) return;",
        "if (_svc.ProjectionSpecs is null) return;", "if (ConfirmCheck.IsChecked != true)",
        "ShowIssues(null);",
    ):
        assert anchor in page_copy, f"ProjectionSpecPage 缺旧文案/行为锚点 {anchor}"

    combined = "\n".join(p.read_text(encoding="utf-8") for p in (PAGE, XAML, SERVICE, APP_SERVICES, MAIN_XAML, MAIN_CS))
    for anchor in (
        "projection-spec-list", "projection-spec-show", "projection-spec-validate",
        "projection-spec-preview", "projection-spec-apply", "ProjectionSpecService",
        "ProjectionSpecPage", "OnProjectionSpec", "AccessKey", "AutomationProperties",
        "LiveSetting", "NF-PSPEC", "template", "ConfirmCheck", "SpecEditor", "SourcesEditor",
        "未实跑",
    ):
        assert anchor in combined, f"ProjectionSpec 静态面缺旧契约锚点 {anchor}"
    for anchor in ("AutomationProperties.Name", "AccessKey", "LiveSetting"):
        assert anchor in xaml, f"ProjectionSpecPage.xaml 缺读屏/键盘锚点 {anchor}"
    assert "读取投影声明列表失败（见错误与修复）" in page_copy


def test_projectionspec_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ProjectionSpecViewTests.Run(Check)" in program
    tests = _read(TESTS / "ProjectionSpecViewTests.cs")
    for needle in (
        "ProjectionSpecViewParser.Listing", "ProjectionSpecViewParser.Detail",
        "ProjectionSpecViewParser.Validation", "ProjectionSpecViewParser.Preview",
        "ProjectionSpecViewParser.Apply",
        "ProjectionSpecPageText.SpecLine", "ProjectionSpecPageText.InvalidLine",
        "ProjectionSpecPageText.IssueLine", "ProjectionSpecPageText.PlacementLine",
        "ProjectionSpecPageText.ListStatus", "ProjectionSpecPageText.DetailDigest",
        "ProjectionSpecPageText.LoadedStatus", "ProjectionSpecPageText.ValidationDigest",
        "ProjectionSpecPageText.ValidationStatus", "ProjectionSpecPageText.PreviewDigest",
        "ProjectionSpecPageText.PreviewStatus", "ProjectionSpecPageText.ApplyDigest",
        "ProjectionSpecPageText.ApplyStatus", "ProjectionSpecPageText.Short",
        "ProjectionSpecRequestJson.TryReadSpec", "ProjectionSpecRequestJson.TryReadSources",
        "ProjectionSpecRequestJson.Spec", "ProjectionSpecRequestJson.Sources",
        "ProjectionSpecPageViewModel", "BeginRefresh", "EndRefresh", "Loading", "IdAt",
        "JsonNode.DeepEquals", "ToJsonString", "LegacyParseMessage",
        "NF-E-002", "NF-E-003", "string true", "already only JSON true",
        "detail spec text equals legacy compact JSON text",
        "spec request matches legacy JsonNode.Parse",
        "sources wrong-shape legacy error text",
        "sources single object wrapped as one-element array",
        "已存在同内容 graph（幂等，未重写）：g1", "预览不通过：issues=3（只读零写盘；见问题列表）",
        " → 修：", "NF-PSPEC-001", "NF-PSPEC-004", "spec_core_three", "index_base=",
        " · template=", "valid=true", "valid=false", "已加载声明 ",
    ):
        assert needle in tests, f"ProjectionSpecViewTests 未覆盖 {needle}"
