"""A-02：WorkspaceBundlePage 接入 typed Domain/WorkspaceBundle + App 层 JSON 退场的静态门（纯静态，不依赖 dotnet/Windows）。

锁几件事：
1. App 项目 .cs（排除 bin/obj）System.Text.Json / JsonNode / JsonArray / JsonValue / JsonObject / JsonElement /
   JsonDocument / JsonSerializer / GetValue< / StructuredContent 全 0；PageUi 只留无 JSON 的 Err/Back。
2. WorkspaceBundlePage.xaml.cs 不再接触 JSON，全部走 Domain/WorkspaceBundle 的 typed parser/view/text；
   五个 WorkspaceBundleService 调用（Export/Import/ShowZip/ShowImported/VerifyZip/VerifyImported/List）入参形态原样。
3. Domain/WorkspaceBundle 无 UI 依赖、无旧节点类型，JsonElement 是唯一读边界；旧文案逐字搬进 WorkspaceBundleText。
4. XAML 控件名、事件处理器、键盘/读屏锚点、v6_59 静态锚点保留（XAML 未改）。
5. Core 测试接线与覆盖存在；WindowPlacementStore / ActionUndoInputFactory 在 Core 且单测覆盖。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
APP = SRC / "NFStudio.App"
CORE = SRC / "NFStudio.App.Core"
PAGES = APP / "Pages"
DOMAIN = CORE / "Domain" / "WorkspaceBundle"
PAGE = PAGES / "WorkspaceBundlePage.xaml.cs"
XAML = PAGES / "WorkspaceBundlePage.xaml"
SERVICE = CORE / "WorkspaceBundleService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')

DOMAIN_FILES = (
    "WorkspaceBundleViews.cs",
    "WorkspaceBundleJson.cs",
    "WorkspaceBundleViewParser.cs",
    "WorkspaceBundleText.cs",
)
APP_FORBIDDEN = (
    "System.Text.Json", "JsonNode", "JsonArray", "JsonValue", "JsonObject",
    "JsonElement", "JsonDocument", "JsonSerializer", "GetValue<", "StructuredContent",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()

def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """I-02 H2：旧中文锚点改从 zh-CN resw 读回（格式模板的转义花括号还原为字面花括号）。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 WorkspaceBundle 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def _app_cs() -> list[Path]:
    return [p for p in APP.rglob("*.cs") if not any(part in ("bin", "obj") for part in p.parts)]


def test_workspacebundle_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 WorkspaceBundle typed 领域文件 {name}"
    assert (TESTS / "WorkspaceBundleViewTests.cs").is_file(), "缺少 WorkspaceBundleViewTests"
    assert (TESTS / "WindowPlacementStoreTests.cs").is_file(), "缺少 WindowPlacementStoreTests"
    assert (TESTS / "ActionUndoInputTests.cs").is_file(), "缺少 ActionUndoInputTests"
    assert (CORE / "WindowPlacementStore.cs").is_file(), "缺少 WindowPlacementStore"
    assert (CORE / "ActionUndoInput.cs").is_file(), "缺少 ActionUndoInputFactory"
    assert (SERVICE).is_file(), "WorkspaceBundleService.cs 不应删除"


def test_app_project_has_no_json_tokens_after_cleanup() -> None:
    files = _app_cs()
    assert len(files) >= 120, f"App 项目 .cs 文件数异常：{len(files)}"
    for p in files:
        text = _read(p)
        for forbidden in APP_FORBIDDEN:
            assert forbidden not in text, f"App/{p.relative_to(APP)} 仍含 {forbidden}"
    # 这 4 个旧残留文件不再带 JSON 取值助手 / StructuredContent 边。
    combo = "\n".join(_read(p) for p in files)
    assert "PageUi.S(" not in combo and "PageUi.Truth(" not in combo
    assert "PageUi.Back(Frame)" in combo, "PageBack.g.cs 仍应经 PageUi.Back 共享返回"
    assert "Err(r)" in combo or "Err(res)" in combo, "页面仍应裸调 PageUi.Err（global using static）"
    assert re.search(r"(?<![A-Za-z0-9_])S\(", _read(PAGES / "PageUi.cs")) is None
    assert "Truth(" not in _read(PAGES / "PageUi.cs")

    pageui = _read(PAGES / "PageUi.cs")
    assert "internal static class PageUi" in pageui
    assert "public static string Err(CoreResponse r)" in pageui
    assert "public static void Back(Microsoft.UI.Xaml.Controls.Frame? frame)" in pageui
    assert (PAGES / "PageUi.cs").is_file(), "PageUi.cs 不得删除"
    # PageBack.g.cs / 各页仍可裸调 Err/Back（global using static 仍在）。
    assert "global using static NFStudio.App.Pages.PageUi;" in _read(APP / "GlobalUsings.cs")


def test_window_placement_and_action_undo_input_moved_to_typed_core() -> None:
    app = _read(APP / "App.xaml.cs")
    assert "private static WindowBounds? LoadPlacement() => WindowPlacementStore.Load(PlacementPath);" in app
    assert "WindowPlacementStore.Save(PlacementPath, new WindowBounds(pos.X, pos.Y, size.Width, size.Height, max));" in app
    assert 'PlacementPath => Path.Combine(HomePaths.DataHome(), "state", "window.json");' in app
    for anchor in (
        "private static void ApplyPlacement(Window window)",
        "WindowPlacement.Default(wa.X, wa.Y, wa.Width, wa.Height)",
        "WindowPlacement.Clamp(saved, wa.X, wa.Y, wa.Width, wa.Height)",
        "aw.MoveAndResize(new global::Windows.Graphics.RectInt32(b.X, b.Y, b.Width, b.Height));",
        "if (saved?.Maximized == true && aw.Presenter is OverlappedPresenter p) p.Maximize();",
        "StartupDiag.Mark(\"window_restore_placement\", new() { [\"restored\"] = saved is not null, [\"clamped_x\"] = b.X, [\"clamped_y\"] = b.Y });",
        "private static void HookPlacement(Window window)",
        "private static void SavePlacement(Window window)",
        "catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, \"swallowed\"); }",
    ):
        assert anchor in app, f"App.xaml.cs 丢失窗口放置行为锚点：{anchor}"
    for forbidden in ("JsonDocument", "JsonSerializer", "JsonSerializerOptions"):
        assert forbidden not in app, f"App.xaml.cs 仍含 {forbidden}"

    wp = _read(CORE / "WindowPlacementStore.cs")
    for anchor in (
        "public static class WindowPlacementStore",
        'public const string Schema = "nfstudio-window/1";',
        "public static WindowBounds? Load(string path)",
        "public static WindowBounds? Parse(string json)",
        "public static string Serialize(WindowBounds bounds)",
        "public static void Save(string path, WindowBounds bounds)",
        "JsonDocument.Parse(json)",
        "r.GetProperty(\"x\").GetInt32()",
        "r.TryGetProperty(\"maximized\", out var m) && m.GetBoolean()",
        "[\"schema\"] = Schema,",
        "[\"maximized\"] = bounds.Maximized,",
        "AtomicFile.WriteAllText(path, Serialize(bounds));",
    ):
        assert anchor in wp, f"WindowPlacementStore 缺旧语义锚点：{anchor}"

    au = _read(CORE / "ActionUndo.cs")
    for anchor in (
        "public static IReadOnlyList<string> CandidateSessionIds(JsonElement sessionsResult, int maxSessions = DefaultMaxSessions)",
        "public static IReadOnlyList<string> CandidateSessionIds(ActionSessionListView? sessions, int maxSessions)",
        "public static ActionUndoState FromJournals(IEnumerable<ActionJournalInput>? journals)",
        "=> CandidateSessionIds(ActionUndoInputFactory.Sessions(sessionsResult), maxSessions);",
        "OrderByDescending(r => r.Updated, StringComparer.Ordinal)",
        "ThenByDescending(r => r.Id, StringComparer.Ordinal)",
        "public static class ActionUndoCopy",
    ):
        assert anchor in au, f"ActionUndo.cs 缺旧投影/写门锚点：{anchor}"
    assert "Microsoft.UI" not in au and "Windows." not in au

    inp = _read(CORE / "ActionUndoInput.cs")
    for anchor in (
        "public sealed record ActionSessionRowView(string SessionId, string UpdatedAt, long Applied, long Undone);",
        "public sealed class ActionSessionListView",
        "public static class ActionUndoInputFactory",
        "public static ActionSessionListView? Sessions(CoreResponse response)",
        "public static ActionSessionListView Sessions(JsonElement sessionsResult)",
        "public static ActionJournalInput? Journal(string sessionId, CoreResponse response)",
        "if (response.Result is null) return null;",
        "if (!response.Ok || response.Result is null) return null;",
        "JsonSerializer.SerializeToElement(response.Result)",
        'v.ValueKind == JsonValueKind.String',
        "v.TryGetInt64(out var l)",
        "v.TryGetDouble(out var d)",
    ):
        assert anchor in inp, f"ActionUndoInputFactory 缺读取语义锚点：{anchor}"
    for forbidden in ("Microsoft.UI", "Windows.", "PageUi"):
        assert forbidden not in inp, f"ActionUndoInputFactory 应 UI-free：{forbidden}"

    ah = _read(APP / "MainWindow.ActionHistory.cs")
    for anchor in (
        "ActionUndoInputFactory.Sessions(sessions)",
        "if (sessionList is null) { _undoState = ActionUndoState.Empty; return true; }",
        "ActionUndoPlanner.CandidateSessionIds(sessionList, ActionUndoPlanner.DefaultMaxSessions)",
        "var journal = svc.Journal(sid);",
        "var input = ActionUndoInputFactory.Journal(sid, journal);",
        "if (input is not null) inputs.Add(input);",
        "ActionUndoPlanner.FromJournals(inputs)",
        "svc.Sessions()",
        "if (!sessions.Ok)",
        "_svc.AiActions.Undo(cand.ActionId, cand.SessionId, true)",
        "_svc.AiActions.Redo(cand.ActionId, cand.SessionId, true)",
    ):
        assert anchor in ah, f"MainWindow.ActionHistory.cs 丢旧撤销行为锚点：{anchor}"
    for forbidden in ("sessions.Result", "journal.Result", "JsonSerializer", "SerializeToElement"):
        assert forbidden not in ah, f"MainWindow.ActionHistory.cs 仍含旧 JSON 边：{forbidden}"


def test_workspacebundle_page_has_no_json_types_or_legacy_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"WorkspaceBundlePage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "StructuredContent", " as JsonArray", "new JsonArray", "new JsonObject", "?.ToString()",
                 "c?[\"", "man?[\"", "sb.AppendLine"):
        assert edge not in page, f"WorkspaceBundlePage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "WorkspaceBundlePage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert re.search(r"(?<![A-Za-z0-9_])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"


def test_workspacebundle_page_uses_typed_parser_view_and_text() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.WorkspaceBundle;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private void FillMissing(WorkspaceBundleMissingSet missing)",
        "if (!missing.Present) return;",
        "MissingList.Items.Add(WorkspaceBundleText.MissingLine(m));",
        "AutomationProperties.SetName(MissingList, WorkspaceBundleText.MissingListLabel(MissingList.Items.Count));",
        "var v = WorkspaceBundleViewParser.Export(r) ?? new WorkspaceBundleExportView();",
        "ExportResultText.Text = WorkspaceBundleText.ExportSummary(v);",
        "ContinueText.Text = WorkspaceBundleText.ExportContinue(v);",
        "var v = WorkspaceBundleViewParser.Show(r) ?? new WorkspaceBundleShowView();",
        "VerifyResultText.Text = WorkspaceBundleText.Show(v);",
        "AutomationProperties.SetName(VerifyResultText, WorkspaceBundleText.ShowLabel(MissingList.Items.Count));",
        "var v = WorkspaceBundleViewParser.Verify(r) ?? new WorkspaceBundleVerifyView();",
        "var text = WorkspaceBundleText.Verify(v);",
        "if (!v.OkTruth) { ErrorText.Text = WorkspaceBundleText.VerifyFailureNote; }",
        "AutomationProperties.SetName(VerifyResultText, WorkspaceBundleText.VerifyLabel(text));",
        "var v = WorkspaceBundleViewParser.List(r) ?? new WorkspaceBundleListView();",
        "BundleList.Items.Add(WorkspaceBundleText.ListBundleLine(b));",
        "BundleList.Items.Add(WorkspaceBundleText.ListInvalidLine(i));",
        "VerifyResultText.Text = WorkspaceBundleText.ListSummary(v);",
        "AutomationProperties.SetName(BundleList, WorkspaceBundleText.ListLabel(BundleList.Items.Count));",
        "var v = WorkspaceBundleViewParser.Import(r) ?? new WorkspaceBundleImportView();",
        "ImportResultText.Text = WorkspaceBundleText.ImportSummary(v);",
        "ContinueText.Text = WorkspaceBundleText.ImportContinue(v);",
        "FillMissing(v.Missing);",
        "FillMissing(v.Manifest.Missing);",
    ):
        assert needle in page, f"WorkspaceBundlePage 未接 typed parser/view/text：{needle}"
    assert page.count("WorkspaceBundleViewParser.Export(r)") == 1
    assert page.count("WorkspaceBundleViewParser.Show(r)") == 1
    assert page.count("WorkspaceBundleViewParser.Verify(r)") == 1
    assert page.count("WorkspaceBundleViewParser.List(r)") == 1
    assert page.count("WorkspaceBundleViewParser.Import(r)") == 1
    assert page.count("FillMissing(v.Missing);") == 3, "export/verify/import 各传顶层 missing"
    assert page.count("FillMissing(v.Manifest.Missing);") == 1

    # 同一 WorkspaceBundleService 的调用与旧入参形态仍在页面。
    for service_call in (
        'var r = _svc.WorkspaceBundles.Export(OrderIdBox.Text ?? "", ExportOutBox.Text ?? "",',
        'ProjectIdBox.Text ?? "", ProjectNameBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "");',
        "var r = zip.Length > 0 ? _svc.WorkspaceBundles.ShowZip(zip) : _svc.WorkspaceBundles.ShowImported(bid);",
        "var r = zip.Length > 0 ? _svc.WorkspaceBundles.VerifyZip(zip) : _svc.WorkspaceBundles.VerifyImported(bid);",
        "var r = _svc.WorkspaceBundles.List();",
        'var r = _svc.WorkspaceBundles.Import(ImportZipBox.Text ?? "", ImportConfirmCheck.IsChecked == true, ImportReasonBox.Text ?? "");',
    ):
        assert service_call in page, f"WorkspaceBundlePage 未保留同一 WorkspaceBundleService 调用：{service_call}"

    unavailable = 'if (_svc.WorkspaceBundles is null) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady"); return; }'
    assert page.count(unavailable) == 5, "5 个操作入口都应保留 WorkspaceBundle 服务未就绪分支"
    for gate in (
        'if (!r.Ok) { ExportResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ExportFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ShowFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_VerifyFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { VerifyResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ListFailedFormat", Err(r)); ShowError(r); return; }',
        'if (!r.Ok) { ImportResultText.Text = UxText.Format("UxCode_WorkspaceBundle_ImportFailedFormat", Err(r)); ShowError(r); return; }',
    ):
        assert gate in page, f"WorkspaceBundlePage 旧失败分支口径丢失：{gate}"
    need_zip = 'if (zip.Length == 0 && bid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_WorkspaceBundle_ZipOrBundleIdRequired"); return; }'
    assert page.count(need_zip) == 2, "show/verify 的 zip/bundle_id 空输入分支应保留"
    assert "var zip = (ZipPathBox.Text ?? \"\").Trim();" in page and "var bid = (BundleIdBox.Text ?? \"\").Trim();" in page


def test_workspacebundle_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "workspace-bundles" not in text.lower(), f"{name} 不应发服务调用"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用旧节点命名空间"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 仍含旧 JSON 节点类型：{forbidden}"

    helper = texts["WorkspaceBundleJson.cs"]
    for needle in (
        "internal static class WorkspaceBundleJson",
        "public static JsonElement? Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)",
        "public static string NodeText(JsonElement? node)",
        "public static string Text(JsonElement parent, string name)",
        "public static JsonElement? Object(JsonElement parent, string name)",
        "public static List<JsonElement> ArrayItems(JsonElement parent, string name)",
        "public static int ArrayCount(JsonElement parent, string name)",
        "public static bool Truth(JsonElement? node)",
        "public static string Compact(JsonElement parent, string name)",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.False", "JsonValueKind.Array", "JsonValueKind.Object",
        'string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase)',
        "item.Clone()", "EnumerateArray()",
        "return JsonSerializer.Serialize(value.Value);",
    ):
        assert needle in helper, f"WorkspaceBundleJson 缺 {needle}"

    views = texts["WorkspaceBundleViews.cs"]
    for name in (
        "WorkspaceBundleMissingView", "WorkspaceBundleMissingSet", "WorkspaceBundleFileView",
        "WorkspaceBundleDependencyView", "WorkspaceBundleManifestView", "WorkspaceBundleExportView",
        "WorkspaceBundleVerifyIssueView", "WorkspaceBundleVerifyView", "WorkspaceBundleShowView",
        "WorkspaceBundleListEntryView", "WorkspaceBundleInvalidView", "WorkspaceBundleListView",
        "WorkspaceBundleImportView",
    ):
        assert f"public sealed record {name}" in views, f"WorkspaceBundleViews 缺 typed record {name}"
    for needle in (
        "public bool Present { get; init; }",
        "public int RawCount { get; init; }",
        "public WorkspaceBundleMissingSet Missing { get; init; } = new();",
        "public bool CompleteTruth { get; init; }",
        "public bool OkTruth { get; init; }",
        "public int InvalidCount { get; init; }",
        "public IReadOnlyList<string> NextSteps { get; init; } = Array.Empty<string>();",
        "public WorkspaceBundleManifestView Manifest { get; init; } = new();",
    ):
        assert needle in views, f"WorkspaceBundleViews 缺 {needle}"

    parser = texts["WorkspaceBundleViewParser.cs"]
    for needle in (
        "public static class WorkspaceBundleViewParser",
        "public static WorkspaceBundleExportView? Export(CoreResponse response)",
        "public static WorkspaceBundleShowView? Show(CoreResponse response)",
        "public static WorkspaceBundleVerifyView? Verify(CoreResponse response)",
        "public static WorkspaceBundleListView? List(CoreResponse response)",
        "public static WorkspaceBundleImportView? Import(CoreResponse response)",
        "WorkspaceBundleJson.Root(response)",
        'IncludedRolesJson = WorkspaceBundleJson.Compact(r, "included_roles"),',
        'CompleteTruth = WorkspaceBundleJson.Truth(r, "complete"),',
        'OkTruth = WorkspaceBundleJson.Truth(r, "ok"),',
        'Missing = ParseMissing(r),',
        'Missing = ParseMissing(m),',
        'Bundles = WorkspaceBundleJson.ArrayItems(r, "bundles").Select(ParseBundle).ToList(),',
        'Invalid = WorkspaceBundleJson.ArrayItems(r, "invalid").Select(ParseInvalid).ToList(),',
        'InvalidCount = WorkspaceBundleJson.ArrayCount(r, "invalid"),',
        'NextSteps = WorkspaceBundleJson.ArrayItems(r, "next_steps").Select(x => WorkspaceBundleJson.NodeText(x)).ToList(),',
        "private static WorkspaceBundleMissingSet ParseMissing(JsonElement parent)",
        "RawCount = value.Value.GetArrayLength(),",
        "private static WorkspaceBundleManifestView ParseManifest(JsonElement m)",
        "private static WorkspaceBundleVerifyIssueView ParseIssue(JsonElement i)",
        "private static WorkspaceBundleListEntryView ParseBundle(JsonElement b)",
        "private static WorkspaceBundleFileView ParseFile(JsonElement f)",
        "private static WorkspaceBundleDependencyView ParseDependency(JsonElement d)",
        "private static WorkspaceBundleInvalidView ParseInvalid(JsonElement i)",
        'ProjectId = project is { } p ? WorkspaceBundleJson.Text(p, "id") : "",',
        'OrderId = order is { } o ? WorkspaceBundleJson.Text(o, "id") : "",',
        "Manifest = WorkspaceBundleJson.Object(r, \"manifest\") is { } m ? ParseManifest(m) : new WorkspaceBundleManifestView(),",
    ):
        assert needle in parser, f"WorkspaceBundleViewParser 缺 {needle}"

    text = texts["WorkspaceBundleText.cs"]
    for needle in (
        "public static class WorkspaceBundleText",
        "using System.Text;",
        "new StringBuilder()",
        "sb.AppendLine(",
        "public static string MissingLine(WorkspaceBundleMissingView m)",
        "public static string MissingListLabel(int count)",
        "public static string ExportSummary(WorkspaceBundleExportView v)",
        "public static string ExportContinue(WorkspaceBundleExportView v)",
        "public static string Show(WorkspaceBundleShowView v)",
        "public static string ShowLabel(int missingItems)",
        "public static string Verify(WorkspaceBundleVerifyView v)",
        "public static string VerifyFailureNote",
        "public static string VerifyLabel(string text)",
        "public static string ListBundleLine(WorkspaceBundleListEntryView b)",
        "public static string ListInvalidLine(WorkspaceBundleInvalidView i)",
        "public static string ListSummary(WorkspaceBundleListView v)",
        "public static string ListLabel(int rows)",
        "public static string ImportSummary(WorkspaceBundleImportView v)",
        "public static string ImportContinue(WorkspaceBundleImportView v)",
        "v.CompleteTruth", "v.Status == \"ready\"", "man.Missing.RawCount", "v.InvalidCount",
    ):
        assert needle in text, f"WorkspaceBundleText 缺 {needle}"


def test_workspacebundle_text_keeps_old_copy_anchors() -> None:
    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)
    text_src = _read(DOMAIN / "WorkspaceBundleText.cs")
    text = text_src + "\n" + _zh_copy(text_src)
    for anchor in (
        "工作区包：", " · manifest_digest=", " · order=", " · zip=", " · zip_sha256=", " · bytes=",
        " · files=", " · already=", " · complete=", " · ready_for_continue=", " · missing=",
        " · external_refs=", " · included_roles=", " · at=", " · by=",
        "完整包：可携带此 zip 到另一 root 导入；导入 ready 后可用既有 nf rebuild verify / nf impact analyze 继续。",
        "包不完整（missing=", "）：导入后 status=incomplete、ready_for_continue=false——不可声称可续跑；按缺件列表补件后重新导出。",
        "[MISSING] kind=", " ref=", " slot=", " reason=", " needed_by=",
        "缺件列表，共 ", " 项；缺件时不声称 ready 或可续跑",
        " · source=", " · import_status=", '"null"',
        " · project=", " ← ", " sha256=", "[EXTERNAL] ",
        "complete=", "True", "False", " · missing=",
        "复核 ok=", " · bundle_id=", " recomputed=", " · files_checked=", " · restored_files_checked=",
        " · restored_ok=", " · verify_digest=", "\\n[ISSUE] ", " @ ", ": ", " · fix: ",
        "复核 ok=false：包/恢复文件被改或缺件，见 issues（NF-WSB-014/019）", "复核结果：",
        "已显示工作区包 manifest 与文件摘要；missing=",
        " · digest=", " · ready=", " · imported=", " · zip=", "[INVALID] ", " · ", ": ", " · fix: ",
        "已存工作区包 ", " 个 · invalid=", " · list_digest=", "已存工作区包列表，共 ", " 行（含 invalid）",
        "已导入 ", " · accepted=", " · already=", " · status=", " · continuable=", " · files_total=",
        " · written=", " · already_files=", " · receipt=", " · import_digest=",
        "已就绪（status=ready，可续跑/重建）。在目标 root 运行既有命令：\n",
        "未就绪（status=incomplete，ready_for_continue=false，不可续跑）：missing=",
        " 项，见缺件列表；按 kind/ref/reason/needed_by 补件后重新导出完整包再导入。",
    ):
        assert anchor in text, f"WorkspaceBundleText 缺旧文案锚点 {anchor!r}"
    for anchor in (
        "V6-59 工作区可携带包 Studio 页（静态面）：经 WorkspaceBundleService 调同一核心 op：",
        "workspace-bundle-export / workspace-bundle-import / workspace-bundle-verify /",
        "workspace-bundle-show / workspace-bundle-list。",
        "数据根：", "(未就绪)",
        " · show/verify/list 只读零写；export/import 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）",
        " · 只带锚定生产单的依赖闭包（生产单/做法/输入/run/锁/绑定历史报告），不带无关项目数据",
        " · missing 非空 → status=incomplete、ready_for_continue=false，不声称可续跑；完整包导入 ready 后可用既有 rebuild verify / impact analyze 继续。",
        "核心服务未就绪",
        "帮助已切换；可携带范围与缺件不 ready 规则：域包 external 不复制；全投影闭包未做；URL 不抓取列 missing；缺件 incomplete 不可续跑",
        "失败原因与修复：", "需要 zip 路径或已存 bundle_id（wsb_…）",
        "（本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }",
        "MissingList.Items.Clear(); BundleList.Items.Clear();",
    ):
        assert anchor in page, f"WorkspaceBundlePage 缺旧文案/行为锚点 {anchor}"


def test_workspacebundle_page_keeps_handlers_xaml_controls_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction","OnBack", "OnPageKeyDown", "OnZipKeyDown", "OnExport", "OnShow", "OnVerify",
                               "OnList", "OnImport", "OnHelp", "OnClear"}), f"WorkspaceBundlePage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            assert "WorkspaceBundlePage { private void OnBack(object sender, RoutedEventArgs e) => PageUi.Back(Frame); }" in _read(PAGES / "PageBack.g.cs")
            continue
        assert f"private void {handler}(" in page_code, f"WorkspaceBundlePage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "OrderIdBox", "ProjectIdBox", "ProjectNameBox", "ExportOutBox", "ExportReasonBox",
        "ExportConfirmCheck", "ExportButton", "ExportResultText", "MissingList", "ZipPathBox", "BundleIdBox",
        "ShowButton", "VerifyButton", "ListButton", "VerifyResultText", "BundleList", "ImportZipBox",
        "ImportReasonBox", "ImportConfirmCheck", "ImportButton", "ImportResultText", "ContinueText",
        "HelpButton", "ClearButton", "HelpText", "ErrorText", "FailureReasonText",
    ):
        assert f'x:Name="{control}"' in xaml, f"WorkspaceBundlePage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "AutomationProperties.HeadingLevel="):
        assert token in xaml, f"WorkspaceBundlePage XAML 缺无障碍锚点 {token}"
    assert "AutomationProperties.SetName" in page
    assert "AutomationProperties.SetName(ExportResultText, ExportResultText.Text);" in page
    assert "AutomationProperties.SetName(ImportResultText, ImportResultText.Text);" in page
    assert "AutomationProperties.SetName(ContinueText, ContinueText.Text);" in page
    for method in ("OnNavigatedTo", "OnPageKeyDown", "OnZipKeyDown", "ShowError", "ClearErrors", "OnHelp",
                   "OnClear", "FillMissing", "OnExport", "OnShow", "OnVerify", "OnList", "OnImport"):
        assert method in page, f"WorkspaceBundlePage 缺旧方法锚点 {method}"
    # v6_59 静态 op 锚点仍在 page 或服务。
    svc = _read(SERVICE)
    for token in ("workspace-bundle-export", "workspace-bundle-import", "workspace-bundle-verify",
                  "workspace-bundle-show", "workspace-bundle-list", "WorkspaceBundleService"):
        assert token in svc, f"WorkspaceBundleService 缺 v6_59 op 锚点 {token}"
    for tok in ("工作区可携带包", "AutomationProperties.LiveSetting", "AccessKey=", "MissingList", "BundleList",
                "ContinueText", "OnExport", "OnImport", "OnVerify", "OnList"):
        assert tok in xaml or tok in page, tok
    for tok in ("ready_for_continue", "缺件", "incomplete", "workspace-bundle-export"):
        assert tok in page or tok in xaml, tok


def test_workspacebundle_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    for wire in (
        "NFStudio.App.Core.Tests.WorkspaceBundleViewTests.Run(Check);",
        "NFStudio.App.Core.Tests.WindowPlacementStoreTests.Run(Check);",
        "NFStudio.App.Core.Tests.ActionUndoInputTests.Run(Check);",
    ):
        assert wire in program, f"Program.cs 未接测试：{wire}"
    tests = _read(TESTS / "WorkspaceBundleViewTests.cs")
    for needle in (
        "internal static class WorkspaceBundleViewTests",
        "LegacyS", "LegacyTruth", "LegacyExportSummary", "LegacyShow", "LegacyVerifyText",
        "LegacyImportContinue", "LegacyListSummary",
        "WorkspaceBundleJson.NodeText", "WorkspaceBundleJson.Truth", "WorkspaceBundleJson.Compact",
        "WorkspaceBundleJson.Root", "WorkspaceBundleJson.ArrayCount", "WorkspaceBundleJson.ArrayItems",
        "WorkspaceBundleViewParser.Export", "WorkspaceBundleViewParser.Show", "WorkspaceBundleViewParser.Verify",
        "WorkspaceBundleViewParser.List", "WorkspaceBundleViewParser.Import",
        "WorkspaceBundleText.ExportSummary", "WorkspaceBundleText.ExportContinue", "WorkspaceBundleText.Show",
        "WorkspaceBundleText.Verify", "WorkspaceBundleText.ListSummary", "WorkspaceBundleText.ListBundleLine",
        "WorkspaceBundleText.ListInvalidLine", "WorkspaceBundleText.ImportSummary", "WorkspaceBundleText.ImportContinue",
        "WorkspaceBundleText.MissingLine", "WorkspaceBundleText.MissingListLabel",
        "workspacebundle text matches legacy S", "workspacebundle truth matches legacy",
        "workspacebundle export summary matches legacy", "workspacebundle export included_roles preserves order",
        "workspacebundle show text matches legacy", "workspacebundle show keeps trailing AppendLine newline",
        "workspacebundle verify text matches legacy", "workspacebundle verify number ok is text but not truth",
        "workspacebundle list summary matches legacy", "workspacebundle list invalid raw count includes non-object entries",
        "workspacebundle import continue incomplete matches legacy", "workspacebundle import next steps legacy S text",
        "workspacebundle show missing raw count includes non-object entries", "workspacebundle parser null export result null",
        "workspacebundle export empty view matches legacy null root",
    ):
        assert needle in tests, f"WorkspaceBundleViewTests 未覆盖 {needle}"

    wp_tests = _read(TESTS / "WindowPlacementStoreTests.cs")
    for needle in (
        "internal static class WindowPlacementStoreTests",
        "placement serialize matches legacy dictionary json",
        "placement save writes legacy json bytes",
        "placement load roundtrip keeps bounds + maximized",
        "placement load missing file is null",
        "placement load rejects legacy-invalid json",
        "placement load ignores extra fields and defaults maximized false",
        "placement load null maximized rejected like legacy GetBoolean",
        "placement parsed bounds clamp via WindowPlacement",
        "JsonSerializer.Serialize(new Dictionary<string, object?>",
    ):
        assert needle in wp_tests, f"WindowPlacementStoreTests 未覆盖 {needle}"

    au_tests = _read(TESTS / "ActionUndoInputTests.cs")
    for needle in (
        "internal static class ActionUndoInputTests",
        "ActionUndoInputFactory.Sessions",
        "ActionUndoInputFactory.Journal",
        "ActionUndoPlanner.CandidateSessionIds(view, cap)",
        "undo input typed candidate ids match legacy cap=",
        "undo input journal element matches legacy SerializeToElement",
        "undo input weird sessions candidate ids match legacy",
        "undo input failed journal response is skipped",
        "undo input end-to-end projection picks newest session",
        "undo input null result is null to keep old empty-state branch",
        "undo input number truncation and non-number zero semantics",
    ):
        assert needle in au_tests, f"ActionUndoInputTests 未覆盖 {needle}"
