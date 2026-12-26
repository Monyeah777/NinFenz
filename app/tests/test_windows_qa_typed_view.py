"""A-02：QaPage 接入 typed QaPageViewModel / QaViewParser 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. QaPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 全 0）。
2. list/rule/show/source-map/写回执 全部经 Domain/Qa 的 typed view + parser，页面保留全部 QaService 调用与确认闸。
3. Domain/Qa 无 UI 依赖；文本助手只读 JsonElement；严格 bool true 语义（historical/already）与 S()/Short() 文本语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留。
5. parser 保留旧页对缺失/非对象字段、对象数组过滤、数组 Count（含非对象项）的回退语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Qa"
PAGE = SRC / "NFStudio.App" / "Pages" / "QaPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "QaPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CORE_UX_REF = re.compile(r'CoreUxText\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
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
    assert not missing, f"zh-CN resw 缺少 Qa 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_qa_domain_files_exist() -> None:
    for name in (
        "QaViews.cs",
        "QaText.cs",
        "QaViewParser.cs",
        "QaPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Domain/Qa typed 领域文件 {name}"
    assert (TESTS / "QaViewTests.cs").is_file(), "缺少 QaViewTests"


def test_qa_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument",
    ):
        assert forbidden not in page, f"QaPage.xaml.cs 仍含 {forbidden}"
    for old_edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray", "File.ReadAllText("):
        assert old_edge not in page, f"QaPage.xaml.cs 仍含旧本地解析边 {old_edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "QaPage.xaml.cs 仍出现 JSON 类型名"
    for old_helper in ("private static string Short(", "private static string S("):
        assert old_helper not in page, f"QaPage.xaml.cs 旧 JSON 助手应迁入 Domain/Qa：{old_helper}"


def test_qa_page_uses_typed_parser_and_keeps_service_calls() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Qa;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly QaPageViewModel _vm = new();",
        "QaViewParser.List(res)",
        "QaViewParser.Rule(res)",
        "QaViewParser.Show(res)",
        "QaViewParser.SourceMap(res)",
        "QaViewParser.Write(res)",
        "_vm.ApplySet(id, sh)",
        "_vm.ApplyWrite(op)",
        "_vm.SelectItem(o)",
        "QaPageViewModel",
        "_vm.SetId", "_vm.SelectedItem", "_vm.CurrentDigest", "_vm.Items",
        "QaText.Short(",
        "Err(res)",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "_svc.Qa is null",
        "_svc.Qa?.Root",
        "_svc.Qa.List()",
        "_svc.Qa.RuleShow(\"qa_one_per_point\")",
        "_svc.Qa.Show(id)",
        "_svc.Qa.Require().Confirm(_vm.SetId, _vm.SelectedItem, true, NoteBox.Text, _vm.CurrentDigest)",
        "_svc.Qa.Require().Edit(_vm.SetId, _vm.SelectedItem, string.IsNullOrWhiteSpace(q) ? null : q, string.IsNullOrWhiteSpace(a) ? null : a, true, NoteBox.Text, _vm.CurrentDigest)",
        "_svc.Qa.Require().Delete(_vm.SetId, _vm.SelectedItem, true, NoteBox.Text, _vm.CurrentDigest)",
        "_svc.Qa.Require().Reproject(_vm.SetId, true, _vm.CurrentDigest)",
        "_svc.Qa.SourceMap(_vm.SetId)",
    ):
        assert needle in page, f"QaPage 未接 typed parser/VM 或丢了服务调用：{needle}"
    assert page.count("QaViewParser.") == 5, "QaPage 应保留 5 个 parser 解析点（List/Rule/Show/SourceMap/Write 各一次）"
    for old_field in ("private string _setId", "private string _currentDigest", "private string _previousDigest",
                      "private readonly List<string> _itemIds", "private readonly List<JsonObject> _items",
                      "private string _selectedItem", "private JsonObject? _lastDiff"):
        assert old_field not in page, f"QaPage 仍保留旧 JSON/字符串状态字段：{old_field}"
    assert "private bool EnsureWritable()" in page, "QaPage 确认闸 EnsureWritable 丢失"


def test_qa_confirm_gate_and_write_calls_kept() -> None:
    page = _read(PAGE)
    assert "if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get(\"UxCode_Qa_ConfirmWriteRequired\"); return false; }" in page, "QaPage 确认闸提示被改"
    assert page.count("if (!EnsureWritable()) return;") == 4, "确认/改写/删除/重投影 都应在写 op 前过确认闸"
    for call in (".Confirm(", ".Edit(", ".Delete(", ".Reproject("):
        i = page.index(call)
        assert page.rfind("if (!EnsureWritable()) return;", 0, i) != -1, f"{call} 前缺少 EnsureWritable 闸"
    assert "if (_vm.SetId.Length == 0) { StatusText.Text = UxText.Get(\"UxCode_Qa_LoadSetFirst\"); return false; }" in page, "未加载问答集闸丢失"
    assert "if (_vm.SelectedItem.Length == 0) { StatusText.Text = UxText.Get(\"UxCode_Qa_SelectItemFirst\"); return; }" in page, "未选 item 闸丢失"
    assert page.count("if (_vm.SelectedItem.Length == 0) { StatusText.Text = UxText.Get(\"UxCode_Qa_SelectItemFirst\"); return; }") == 3, "确认/改写/删除需检查已选 item"
    assert "var q = QuestionBox.Text;" in page and "var a = AnswerBox.Text;" in page, "改写需从 QuestionBox/AnswerBox 取文本"
    assert "if (string.IsNullOrWhiteSpace(q) && string.IsNullOrWhiteSpace(a))" in page, "改写空文本校验丢失"
    assert "string.IsNullOrWhiteSpace(q) ? null : q" in page and "string.IsNullOrWhiteSpace(a) ? null : a" in page, "改写空项应按旧语义传 null"


def test_qa_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Qa 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"

    text_helper = texts["QaText.cs"]
    for needle in (
        "QaText", "NodeText(JsonElement? node)", "Str(JsonElement obj, string name)",
        "StrictTrue(JsonElement? node)", "StrictTrue(JsonElement obj, string name)",
        "Short(string? value)", "JsonSerializer.Serialize(value)",
        "value.ValueKind == JsonValueKind.String",
        "node.Value.ValueKind == JsonValueKind.True",
        "s.Substring(0, 16) + \"…\"",
        "class QaRead", "TryGetProperty", "EnumerateArray", "GetArrayLength", "ArrayCount",
    ):
        assert needle in text_helper, f"QaText 缺 {needle}"
    assert "JsonObject" not in text_helper and "JsonNode" not in text_helper, "QaText 应只读 JsonElement"
    assert "string.Equals" not in text_helper, "QaText.StrictTrue 不应兼容字符串 true（旧 GetValue<bool> 只认 JSON bool true）"

    views = texts["QaViews.cs"]
    for name in (
        "QaStatusCounts", "QaPending", "QaSetSummary", "QaSetListView", "QaRuleBody", "QaRuleView",
        "QaSourceRef", "QaItemView", "QaIssue", "QaSetView", "QaMapItem", "QaSourceEntry",
        "QaMissingSource", "QaSourceMapView", "QaWriteView",
    ):
        assert name in views, f"QaViews 缺 typed view {name}"
    for needle in (
        "public sealed record QaItemView",
        "public string QaId { get; init; } = \"\";",
        "public string EffectiveStatus { get; init; } = \"\";",
        "public IReadOnlyList<QaSourceRef> SourceRefs { get; init; } = Array.Empty<QaSourceRef>();",
        "public string SourceGraphId { get; init; } = \"\";",
        "public bool Historical { get; init; }",
        "public QaPending? PendingSummary { get; init; }",
        "public int MissingCount { get; init; }",
        "public int ChangedCount { get; init; }",
        "public int AddedCount { get; init; }",
        "public int RemovedCount { get; init; }",
        "public bool Already { get; init; }",
        "public IReadOnlyList<QaSetSummary> Sets { get; init; } = Array.Empty<QaSetSummary>();",
    ):
        assert needle in views, f"QaViews 缺 {needle}"

    parser = texts["QaViewParser.cs"]
    for needle in (
        "public static class QaViewParser",
        "public static QaSetListView? List(CoreResponse response)",
        "public static QaRuleView? Rule(CoreResponse response)",
        "public static QaSetView? Show(CoreResponse response)",
        "public static QaSourceMapView? SourceMap(CoreResponse response)",
        "public static QaWriteView? Write(CoreResponse response)",
        "private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class",
        "response.Result?.ToJsonString()",
        "JsonDocument.Parse(raw)",
        "doc.RootElement.ValueKind != JsonValueKind.Object",
        "catch (JsonException)",
        "catch (NotSupportedException)",
        "QaRead.Object(r, \"set\")",
        "QaRead.Object(set, \"source_graph\")",
        "SourceGraphId = sourceGraphId",
        "MissingCount = QaRead.ArrayCount(r, \"missing\")",
        "ChangedCount = QaRead.ArrayCount(r, \"changed\")",
        "AddedCount = QaRead.ArrayCount(r, \"added\")",
        "RemovedCount = QaRead.ArrayCount(r, \"removed\")",
        "Historical = QaText.StrictTrue(r, \"historical\")",
        "Already = QaText.StrictTrue(r, \"already\")",
        "if (it.ValueKind != JsonValueKind.Object) continue;",
    ):
        assert needle in parser, f"QaViewParser 缺 {needle}"
    assert "Microsoft.UI.Xaml" not in parser
    assert "string.Equals" not in parser and "GetValue<" not in parser, "QaViewParser 不应回到 GetValue/字符串布尔兼容"

    vm = texts["QaPageViewModel.cs"]
    for needle in (
        "public sealed class QaPageViewModel",
        "public string SetId { get; private set; } = \"\";",
        "public string CurrentDigest { get; private set; } = \"\";",
        "public string PreviousDigest { get; private set; } = \"\";",
        "public string SelectedItem { get; private set; } = \"\";",
        "public IReadOnlyList<QaItemView> Items { get; private set; } = Array.Empty<QaItemView>();",
        "ApplySet(string id, QaSetView view)",
        "SelectItem(QaItemView item)",
        "ApplyWrite(QaWriteView view)",
        "SetId = id ?? \"\";",
        "CurrentDigest = view.SetDigest;",
        "Items = view.Items;",
        "SelectedItem = item.QaId;",
        "if (view.PreviousSetDigest.Length > 0) PreviousDigest = view.PreviousSetDigest;",
        "ArgumentNullException.ThrowIfNull(view)",
    ):
        assert needle in vm, f"QaPageViewModel 缺 {needle}"
    assert "System.Text.Json" not in vm and "Microsoft.UI.Xaml" not in vm, "QaPageViewModel 不应接触 JSON 或 XAML"


def test_qa_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    for handler in (
        "OnRefresh", "OnLoad", "OnRule", "OnSetSelected", "OnSetKeyDown", "OnItemSelected", "OnItemKeyDown",
        "OnConfirm", "OnDelete", "OnReproject", "OnSourceMap", "OnEdit",
    ):
        assert handler in xaml, f"QaPage.xaml 缺事件接线 {handler}"
        assert handler in page, f"QaPage 缺处理器 {handler}"
    assert 'Click="OnBack"' in xaml and "OnBack" in (SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs").read_text(encoding="utf-8")
    for control in (
        "BackButton", "RootText", "SetIdBox", "RefreshButton", "LoadButton", "RuleButton", "SetList",
        "SetDigestText", "ItemList", "ItemDetailText", "SourceMapButton", "ConfirmButton", "DeleteButton",
        "ReprojectButton", "ConfirmBox", "QuestionBox", "AnswerBox", "NoteBox", "EditButton", "MapList",
        "StatusText", "ErrorText",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"QaPage.xaml 缺控件 {control}"
    for anchor in (
        "V6-32 长文→问答 Studio 页", "数据根：", "来源：<root>/projections（V6-30 只读）+ <root>/point-units（V6-26 只读）；规则：<root>/qa-rules；问答集：<root>/qa-sets；旧版：<root>/qa-set-history",
        "问答服务未就绪：", "请稍后重试", "读取问答集列表失败",
        "（只读列表；选择后点「加载问答集」或回车）",
        "）：question=", " · answer=", " · source_kind=", " · one_per_source=", " · status=", " · max_items=", " · rule_digest=", " · valid=",
        "[CONFIRMED→降级 ", "，不得显示已确认]",
        'UxText.Format("UxCode_Qa_StatusEffectiveFormat", status, effective)',
        "请选择或输入 set id（qaset_...）", "加载问答集失败",
        "[OUTDATED]", "[INVALID]", "[REMOVED]", "[DELETED]", "[fresh]",
        " · state=", " · ready=", " · rule=", " v", " digest=", " · rule_changed=", " · source_graph=", " · effective_status_counts=", " · historical snapshot",
        " → 修复：", "已加载问答集 ", " 条", "；pending changed=", "，点「重投影」应用", "；状态行有文字标记）",
        " · 语义校验未通过（看错误区）；坏来源/无来源的 confirmed 显示为有效状态降级",
        "qa item ", " · ordinal=", " · effective_status=", "Q: ", "A: ", "item_digest=", " · edits_count=", " · history_count=", "edits=", " · history=",
        "source_ref（可跳回原块）: source_id=", " kind=", " ref=", " locator=", "quote: ",
        "请先加载问答集", "写操作需先勾选「确认写入」（零副作用）",
        "请先在候选问答列表里选一条", "已确认 ", "（门槛：来源有效且非 outdated；无来源/坏来源不会 confirmed）",
        "qa-edit 至少填 question 或 answer 之一（非空）", "已改写 ", "（source_refs 保留；status→needs_review；追加 edits/history）",
        "已删除 ", "（deleted tombstone 不消失；来源/历史保留；其它 item 不动）",
        "已重投影（保留 edits；只更新 changed/added/removed；confirmed 遇源改版降 needs_review；旧 set 快照保留）",
        "读取来源地图失败", "[SOURCE VALID]", "[SOURCE OUTDATED]", "[SOURCE INVALID]", "[ZERO]", "[EXCLUDED KIND]",
        " item(s) · ref=", " · recorded=", " current=", "   → ", "[MISSING SOURCE] ", " · reason=",
        "qa-source-map state=", " · items=", " · sources=", " · links=", " · missing=", " · map_digest=",
        "写操作失败（未写入/按核心错误零写入）", " · changed=", " · added=", " · removed=", " · untouched=", " · set_digest=",
        " · already（幂等，未写盘）", "本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记",
    ):
        assert anchor in page or anchor in copy, f"QaPage 缺旧文案锚点 {anchor}"
    for needle in (
        "VirtualKey.Enter", "AutomationProperties.LiveSetting", "AutomationProperties.Name",
    ):
        assert needle in page or needle in xaml, f"QaPage 缺键盘/读屏锚点 {needle}"
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "Foreground"):
        assert needle in xaml, f"QaPage.xaml 缺读屏锚点 {needle}"


def test_qa_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "QaViewTests.Run(Check)" in program, "Program.cs 未接 QaViewTests"
    tests = _read(TESTS / "QaViewTests.cs")
    for needle in (
        "QaViewTests",
        "QaText.NodeText", "QaText.Str", "QaText.StrictTrue", "QaText.Short",
        "QaViewParser.List", "QaViewParser.Rule", "QaViewParser.Show", "QaViewParser.SourceMap", "QaViewParser.Write",
        "QaPageViewModel", "ApplySet", "ApplyWrite", "SelectItem",
        "qa node text null empty", "qa node text json null empty", "qa node text string raw", "qa node text number",
        "qa node text bool", "qa node text object compact json", "qa node text array compact json",
        "qa str string raw", "qa str number text", "qa str missing empty", "qa str non-object empty",
        "qa strict true bool true", "qa strict true string true false", "qa strict true number false",
        "qa short truncates 16 plus ellipsis", "qa short keeps 16",
        "qa list parsed", "qa list count text", "qa list skips non-object entries",
        "qa set summary fields", "qa set summary status counts", "qa set summary pending",
        "qa set summary non-string scalars raw text", "qa list non-array sets empty",
        "qa rule parsed", "qa rule envelope fields", "qa rule body text fields", "qa rule missing body null",
        "qa rule non-object body null", "qa rule property names case sensitive",
        "qa show parsed", "qa show header fields", "qa show rule fields",
        "qa show counts/historical/source graph nested in set", "qa show pending summary",
        "qa show issues skip non-objects", "qa show items skip non-objects", "qa item text fields",
        "qa item status/ordinal fields", "qa item digest/count/raw json text", "qa item source refs skip non-objects",
        "qa source ref identity fields", "qa source ref path/locator/quote",
        "qa show historical bool true", "qa show historical string true false",
        "qa show root source_graph ignored (old reads set.source_graph)", "qa show source_graph under set",
        "qa source map parsed", "qa source map header", "qa source map skips non-object sources",
        "qa source entry identity", "qa source entry digests/path", "qa source map items", "qa source map second item",
        "qa source map missing count includes non-object entries (old array Count)",
        "qa source map missing skips non-object entries", "qa missing source fields", "qa missing source items",
        "qa source map junk missing count kept",
        "qa write parsed", "qa write header fields", "qa write array counts legacy semantics",
        "qa write already bool true", "qa write already string true false", "qa write empty object",
        "qa vm starts empty", "qa vm apply set", "qa vm select item", "qa vm apply write previous digest",
        "qa vm empty previous digest keeps prior", "qa vm apply set replaces items and digest, keeps old selection",
        "qa list non-object result null", "qa list error envelope null", "qa show error envelope null",
    ):
        assert needle in tests, f"QaViewTests 未覆盖 {needle}"


def test_qa_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 27, f"QaPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Qa 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Qa 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Qa_RootTextFormat"' in page
    assert 'UxText.Format("UxCode_Qa_RuleStatusFormat"' in page
    assert 'UxText.Get("UxCode_Qa_ConfirmWriteRequired")' in page
    assert 'UxText.Format("UxCode_Qa_LoadedSetFormat"' in page
    assert 'UxText.Format("UxCode_Qa_SourceRefLineFormat"' in page
    assert "数据根：" not in page and "问答服务未就绪" not in page and "写操作需先勾选" not in page
    assert "已加载问答集 " not in page and "source_ref（可跳回原块）" not in page
