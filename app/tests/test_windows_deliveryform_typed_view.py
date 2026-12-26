"""A-02：DeliveryFormPage 接入 typed Domain/DeliveryForm 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. DeliveryFormPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / JsonElement / JsonDocument / GetValue< / ToJsonString / Parse）。
2. 注册表/详情/校验路径全部经 Domain/DeliveryForm 的 typed view / parser / 文案 / ViewModel；
   三个 DeliveryFormService 调用仍在页面，入参形态与旧页一致。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_29 静态锚点仍在。
4. Domain/DeliveryForm 不依赖 UI；旧节点类型只允许出现在 DeliveryFormPayload.cs 请求载体边界。
5. Core 测试已接线，typed view/parser/draft/payload/text/VM 均有单测。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "DeliveryForm"
PAGE = SRC / "NFStudio.App" / "Pages" / "DeliveryFormPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "DeliveryFormPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "DeliveryFormService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

DOMAIN_FILES = (
    "DeliveryFormViews.cs",
    "DeliveryFormJson.cs",
    "DeliveryFormViewParser.cs",
    "DeliveryFormText.cs",
    "DeliveryFormDraft.cs",
    "DeliveryFormPayload.cs",
    "DeliveryFormPageViewModel.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "DeliveryFormPayload.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(lang: str) -> dict[str, str]:
    app = SRC / "NFStudio.App"
    tree = ET.parse(app / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _zh_deliveryform() -> str:
    return "\n".join(v for k, v in _resw("zh-CN").items() if k.startswith("UxCode_DeliveryForm_"))


def test_deliveryform_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 DeliveryForm typed 领域文件 {name}"


def test_deliveryform_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer"):
        assert forbidden not in page, f"DeliveryFormPage.xaml.cs 仍含 {forbidden}"
    for forbidden in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray",
                      "new JsonObject", "new JsonArray", "PageUi.S(", "PageUi.Truth(", "_forms"):
        assert forbidden not in page, f"DeliveryFormPage.xaml.cs 仍含旧边 {forbidden}"
    assert "using System.Text.Json" not in page
    assert "private static Json" not in page
    assert "private JsonObject? FormById" not in page, "旧 JSON 形态查找已迁到 typed ViewModel"
    assert "private static JsonArray SplitCsv" not in page, "旧 SplitCsv 已迁到 typed 草稿"
    assert "private static string Short" not in page, "旧展示短摘要已迁到 typed 文案边界"
    # 旧页的服务未就绪/空态分支保留。
    assert page.count("_svc.DeliveryForms is null") == 3
    assert "_svc.DeliveryForms?.Root" in page
    assert page.count("_loading = true;") == 1 and page.count("_loading = false;") == 2


def test_deliveryform_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.DeliveryForm;",
        "DeliveryFormPageViewModel",
        "DeliveryFormViewParser.",
        "DeliveryFormPageText.",
        "DeliveryFormPayload.",
        "DeliveryFormCheckDraft.",
        "_vm",
        "_vm.AcceptRegistry(registry)",
        "_vm.FindForm(id)",
    ):
        assert needle in page, f"DeliveryFormPage 未接 typed view model：{needle}"

    for call in (
        "DeliveryFormViewParser.Registry(res)",
        "DeliveryFormViewParser.Form(res)",
        "DeliveryFormViewParser.Check(res)",
        "DeliveryFormPageText.FormLabel(form)",
        "DeliveryFormPageText.RegistryDigest(registry)",
        "DeliveryFormPageText.ConflictLine(conflict)",
        "DeliveryFormPageText.InvalidLine(invalid)",
        "DeliveryFormPageText.Loaded(registry.FormsCount)",
        "DeliveryFormPageText.Detail(form)",
        "DeliveryFormPageText.Selected(id, o)",
        "DeliveryFormPageText.IssueLine(issue)",
        "DeliveryFormPageText.CheckStatus(rep, id)",
        "DeliveryFormPageText.CheckDigest(rep)",
        "DeliveryFormPageText.CheckIssuesSummary(rep.IssueCount)",
        "DeliveryFormCheckDraft.FromInputs(id, UnitsBox.Text, FormatsBox.Text, VersionBox.Text)",
    ):
        assert call in page, f"DeliveryFormPage 未走 typed 解析/文案边界：{call}"

    # 同一 DeliveryFormService 的三个调用仍在页面（v6_29 经 DeliveryFormService 走同一核心 op）。
    for service_call in (
        "_svc.DeliveryForms.List()",
        "_svc.DeliveryForms.Show(id)",
        "_svc.DeliveryForms.Check(draft.Id,",
        "DeliveryFormPayload.Array(draft.Units),",
        "DeliveryFormPayload.OptionalArray(draft.Formats),",
        "draft.Version);",
    ):
        assert service_call in page, f"DeliveryFormPage 未保留同一 DeliveryFormService 调用：{service_call}"
    assert "id.Split(' ')[0].Split('@')[0]" in page, "旧列表标签取 id 语义丢失"
    assert "line.StartsWith(\"CONFLICT\") || line.StartsWith(\"INVALID\")" in page, "冲突/非法行不当作形态 id"
    assert "rep.IssueCount > 0 && ErrorText.Text.Length == 0" in page, "旧 issues 摘要 gating 语义丢失"
    assert "registry.Forms" in page and "registry.Conflicts" in page and "registry.Invalids" in page
    assert "registry.FormsCount" in page, "状态行必须用旧 forms 原始数组长度"

    vm = _read(DOMAIN / "DeliveryFormPageViewModel.cs")
    assert "public sealed class DeliveryFormPageViewModel" in vm
    assert "public IReadOnlyList<DeliveryFormEntryView> Forms" in vm
    assert "public int FormsCount" in vm
    for method in ("AcceptRegistry(", "FindForm("):
        assert method in vm, f"DeliveryFormPageViewModel 缺方法 {method}"
    for forbidden in ("DeliveryFormService", "Microsoft.UI.Xaml", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "System.Text.Json"):
        assert forbidden not in vm, f"DeliveryFormPageViewModel 不应依赖 {forbidden}"
    assert "private DeliveryFormRegistryView _registry = new();" in vm, "VM 初态应为空注册表（旧 _forms = new）"


def test_deliveryform_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "Microsoft.UI" not in text, f"{name} 应是 UI-free 的 Core domain"
        assert "_svc" not in text and ".DeliveryForms" not in text, f"{name} 不应发服务调用（服务调用留在页面）"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "System.Text.Json.Nodes" not in texts[name], f"{name} 不应引用旧节点命名空间"

    payload = texts["DeliveryFormPayload.cs"]
    assert "using System.Text.Json.Nodes;" in payload
    assert "public static JsonArray Array(IReadOnlyList<string> values)" in payload
    assert "public static JsonArray? OptionalArray(IReadOnlyList<string>? values)" in payload
    assert "new JsonArray()" in payload and "array.Add(value)" in payload, "边界缺少 typed 列表到节点数组的装载"
    assert "CoreResponse" not in payload, "边界只管请求载体，不读核心响应"
    assert "Where(" not in payload and "Remove(" not in payload and ".DeepClone(" not in payload, "边界不得改写输入/核心返回对象"

    views = texts["DeliveryFormViews.cs"]
    for name in (
        "DeliveryFormEntryView", "DeliveryFormConflictView", "DeliveryFormInvalidView", "DeliveryFormRegistryView",
        "DeliveryFormCheckIssueView", "DeliveryFormCheckView",
    ):
        assert name in views, f"DeliveryFormViews 缺 typed view {name}"
    for field in ("public int FormsCount", "public int IssueCount", "public int RequiredUnitCount",
                  "public string TargetFormatsPretty", "public bool Passed"):
        assert field in views, f"DeliveryFormViews 缺旧计数/严格布尔字段 {field}"

    helper = texts["DeliveryFormJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "ValueKind == JsonValueKind.True" in helper, "旧页 passed 严格布尔（仅 JSON true）语义丢失"
    assert "WriteIndented = true" in helper, "旧页 formats 的 ToString() 缩进数组文本语义丢失"
    assert "ObjectItems" in helper, "forms/conflicts/invalid/issues 的旧 is JsonObject 过滤丢失"
    assert "ArrayCount" in helper, "旧 (as JsonArray)?.Count / arr.Count 原始计数语义丢失"
    assert "PrettyArray" in helper and "JsonValueKind.Array" in helper, "旧 target_formats is JsonArray ? ToString() : null 语义丢失"

    parser = texts["DeliveryFormViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Registry(", "Form(", "Check(", "ParseEntry(", "ParseIssue("):
        assert method in parser, f"DeliveryFormViewParser 缺 {method}"
    assert "class DeliveryFormViewParser" in parser
    for key in ("registry_digest", "counts", "forms", "conflicts", "invalid", "form", "passed", "issues",
                "check_digest", "form_digest", "form_id", "form_version", "target_formats", "required_units",
                "source", "pack_id", "path", "unit_id", "message", "fix"):
        assert "\"" + key + "\"" in parser, f"DeliveryFormViewParser 缺旧字段名 {key}"
    assert "class DeliveryFormPageText" in texts["DeliveryFormText.cs"]

    draft = texts["DeliveryFormDraft.cs"]
    assert "public sealed record DeliveryFormCheckDraft" in draft
    assert "public static DeliveryFormCheckDraft FromInputs(" in draft
    assert "public static List<string> SplitCsv(string s)" in draft
    assert "s.Replace('\\n', ',').Replace('，', ',').Split(',')" in draft, "旧 SplitCsv 分隔符/全角逗号语义丢失"
    assert "part.Trim()" in draft and "t.Length > 0" in draft, "旧 SplitCsv Trim/丢空段语义丢失"
    assert "version.Length == 0 ? null : version" in draft, "旧 version 空串转 null 语义丢失"
    assert "formatsText.Trim().Length == 0 ? null : SplitCsv(formatsText)" in draft, "旧 formats 空串转 null 语义丢失"


def test_deliveryform_text_copy_anchors() -> None:
    text = _read(DOMAIN / "DeliveryFormText.cs") + "\n" + _zh_deliveryform()
    for anchor in (
        " · 来源=", " · digest=", " · required=", " · formats=", "CONFLICT [", "INVALID ",
        " → 修复：", "registry_digest=", " · forms=", " · conflicts=", " · invalid=",
        "注册表已加载：forms=", "（只读；选择 delivery_form 后填写交付单元再点「校验交付」）",
        "形态 ", "\\nsource=", " · path=", "\\nform_digest=", "\\nrequired_units=", " · order=",
        "\\ntarget_formats=", " · checks=", "已选 delivery_form=", " · 必备单元=",
        " · 顺序=", " · 允许格式=", "（建单时归档 id/version/form_digest/source/snapshot，之后改形态不静默改旧单）",
        "\"] path=", " · unit=", "通过：交付单元满足形态 ", "不通过：issues=",
        "（按 issues 的 unit/path/fix 修后重新校验）", "check_digest=", " · form_digest=", " · form=",
        "交付形态校验 issues=", "（NF-DF-008 对应；逐条见列表）", "Substring(0, 16)", "…",
    ):
        assert anchor in text, f"DeliveryFormText 缺旧文案锚点 {anchor!r}"

    page = _read(PAGE)
    page_copy = page + "\n" + _zh_deliveryform()
    for anchor in (
        "V6-29", "交付形态注册表", "数据根：", "(未就绪)", "<root>/domain_packs/installed/<pack>/forms/*.json",
        "交付形态服务未就绪：", "请稍后重试", "读取交付形态注册表失败", "服务未就绪",
        "CONFLICT", "INVALID", "尚未选择交付形态：新建生产单前请先选一种",
        "尚未选择交付形态：新建生产单必选 delivery_form",
        "不通过：未选择交付形态（delivery_form 必选，缺选不静默通过）", "校验失败（未通过；见错误与修复）",
        "NF-DF", "未实跑", "A-02：", "Domain/DeliveryForm",
    ):
        assert anchor in page_copy, f"DeliveryFormPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text + "\n" + _read(SERVICE)
    for anchor in (
        "AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "Foreground",
        "form-list", "delivery_form", "issues", "NF-DF-", "target_formats", "required_units", "form_digest",
        "registry_digest", "check_digest", "CONFLICT", "INVALID", "未跑",
    ):
        assert anchor in combined, f"DeliveryFormPage 缺旧契约锚点 {anchor}"


def test_deliveryform_page_keeps_handlers_controls_and_v6_29_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    for handler in ("OnFormSelected", "OnFormKeyDown", "OnRefresh", "OnShow", "OnOrderFormChanged", "OnCheck"):
        assert handler in xaml, f"DeliveryFormPage.xaml 缺事件 {handler}"
        assert handler in page, f"DeliveryFormPage 缺处理器 {handler}"
    for control in (
        "RootText", "FormList", "RegistryDigestText", "FormDetailText", "OrderFormBox", "VersionBox",
        "SelectedFormText", "UnitsBox", "FormatsBox", "StatusText", "ErrorText", "IssueList", "CheckDigestText",
    ):
        assert control in xaml, f"DeliveryFormPage.xaml 缺控件 {control}"
        assert control in page, f"DeliveryFormPage 缺控件使用 {control}"
    for method in ("OnNavigatedTo", "RefreshList", "OnRefresh", "SelectedId", "ShowSelected",
                   "OnFormSelected", "OnFormKeyDown", "OnShow", "OnOrderFormChanged", "OnCheck"):
        assert method in page, f"DeliveryFormPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Enter", "FormDetailText.Text", "CheckDigestText.Text", "IssueList.Items.Add(",
                   "FormList.Items.Add(", "OrderFormBox.Items.Add(", "StatusText.Text", "ErrorText.Text",
                   "ShowSelected(SelectedId())", "if (_loading) return;", "ShowSelected(id);"):
        assert anchor in page, f"DeliveryFormPage 缺旧行为锚点 {anchor}"
    for anchor in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "AutomationProperties.HeadingLevel"):
        assert anchor in xaml, f"DeliveryFormPage.xaml 缺无障碍锚点 {anchor}"

    # v6_29 Q14 静态面：所有 *DeliveryForm* 文件（含 XAML/服务/新 Domain）仍带住旧锚点。
    candidates = [p for p in SRC.rglob("*DeliveryForm*")
                  if p.is_file() and not any(part in ("bin", "obj") for part in p.parts)]
    text = ""
    for p in candidates:
        with p.open("r", encoding="utf-8", errors="replace") as handle:
            text += handle.read()
    for needle in ("form-list", "delivery_form", "AccessKey", "AutomationProperties"):
        assert needle in text, f"v6_29 静态锚点丢失：{needle}"
    assert "NF-DF-" in text or "issues" in text
    v6_29 = ROOT / "app" / "tests" / "test_v6_29_e2e.py"
    assert "def test_q14_studio_delivery_form_surface_static" in _read(v6_29), "相关 v6_29 静态门丢失"


def test_deliveryform_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.DeliveryFormViewTests.Run(Check);" in program
    tests = _read(TESTS / "DeliveryFormViewTests.cs")
    for needle in (
        "DeliveryFormViewParser.Registry", "DeliveryFormViewParser.Form", "DeliveryFormViewParser.Check",
        "DeliveryFormPageText.FormLabel", "DeliveryFormPageText.RegistryDigest", "DeliveryFormPageText.ConflictLine",
        "DeliveryFormPageText.InvalidLine", "DeliveryFormPageText.Loaded", "DeliveryFormPageText.Detail",
        "DeliveryFormPageText.Selected", "DeliveryFormPageText.IssueLine", "DeliveryFormPageText.CheckStatus",
        "DeliveryFormPageText.CheckDigest", "DeliveryFormPageText.CheckIssuesSummary",
        "DeliveryFormCheckDraft.FromInputs", "DeliveryFormCheckDraft.SplitCsv",
        "DeliveryFormPayload.Array", "DeliveryFormPayload.OptionalArray",
        "DeliveryFormPageViewModel", "AcceptRegistry", "FindForm",
        "LegacyFormLabel", "LegacyDetail", "LegacySelected", "LegacyIssueLine", "LegacySplitCsv",
        "strict bool only JSON true", "pretty target formats matches legacy ToString",
        "deliveryform FormsCount raw array length incl non-object entries",
        "deliveryform vm first matching id wins", "deliveryform payload matches legacy SplitCsv array",
        "deliveryform passed status text", "deliveryform failed status text",
        "deliveryform form pretty target formats", "deliveryform registry missing collections tolerated",
        "deliveryform vm AcceptRegistry rejects null",
    ):
        assert needle in tests, f"DeliveryFormViewTests 未覆盖 {needle}"
