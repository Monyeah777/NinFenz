"""A-02：IadePage 接入 typed Domain/Iade 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. IadePage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0；旧 GetValue< 与节点下标读取全退场）。
2. documents/open/search/stats 与 import/folder/repair/ccos/sync/catalog/path 读面全部经
   Domain/Iade 的 typed view + parser + IadePageViewModel；28 个 IadeWorkspace.Require() 服务调用与入参原样。
3. Domain/Iade 无 UI 依赖、无旧节点返回读取；IadeReceiptPayload 是唯一允许 JsonObject/JsonNode 的薄 payload 边界
   （只为既有 VerifyReceipt(JsonObject) 签名解析回执文本，不读字段/不保留核心返回）。
4. XAML 控件名、33 个事件处理器、旧文案、读屏锚点保留（XAML 未改），v6 Windows 页静态契约仍在。
5. parser 保留旧页 GetValue 字符串/整数可空语义、as 对象、is 数组 + OfType 对象、Count 原始长度；
   stats 的 documents 回退本地文档数、其余回退 0；sync 的冲突计数取自首次响应（覆盖后仍用首次冲突数）。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Iade"
PAGE = SRC / "NFStudio.App" / "Pages" / "IadePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "IadePage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "IadeWorkspaceService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("IadeText.cs", "IadeViews.cs", "IadeViewParser.cs", "IadePageViewModel.cs")
PAYLOAD = "IadeReceiptPayload.cs"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


_RES_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _zh_copy(page_text: str) -> str:
    """IadePage 引用的 zh-CN 资源文案（旧中文锚点改从 resw 读；不放松断言）。"""
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}
    keys = sorted(set(_RES_REF.findall(page_text)))
    missing = [k for k in keys if k not in zh]
    assert not missing, f"IadePage 引用的 resw key 在 zh-CN 缺失：{missing}"
    assert keys, "IadePage 未接入 UxText/resw"
    return "\n".join(zh[k] for k in keys)


def test_iade_domain_files_exist() -> None:
    for name in DOMAIN_FILES + (PAYLOAD,):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Iade typed 领域文件 {name}"
    assert (TESTS / "IadeViewTests.cs").is_file(), "缺少 IadeViewTests"


def test_iade_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"IadePage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth("):
        assert edge not in page, f"IadePage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "IadePage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    for field in ("id", "name", "text", "kind", "status", "total", "document_id", "block_id", "review_status",
                  "documents", "blocks", "annotations", "hits", "imported", "skipped", "errors", "conflicts",
                  "rebuilt_blocks", "missing_objects", "orphan_annotations", "candidates", "assets", "path"):
        assert f'["{field}"]' not in page, f"IadePage.xaml.cs 仍按 JSON 节点下标读取 {field}"
    for removed in ("_documents", "_blocks", "_annotations", "_hits"):
        assert removed not in page, f"旧 JsonObject 列表字段 {removed} 应已迁入 IadePageViewModel"


def test_iade_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Iade;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly IadePageViewModel _vm = new();",
        "IadeViewParser.Documents(response)", "IadeViewParser.Open(response)", "IadeViewParser.Search(response)",
        "IadeViewParser.Stats(stats)", "IadeViewParser.FolderImport(response)", "IadeViewParser.Repair(response)",
        "IadeViewParser.CcosImport(response)", "IadeViewParser.CatalogVerify(response)",
        "IadeReceiptPayload.Parse(await File.ReadAllTextAsync(file.Path))",
        "_vm.AcceptDocuments(listing.Documents)", "_vm.AcceptOpen(open)", "_vm.AcceptHits(hits)",
        "_vm.ClearHits()", "_vm.FindBlockIndex(id)", "_vm.FindDocumentIndex(id)",
        '_vm.FindDocument(id)?.Name ?? ""',
        "_vm.Documents.Count", "_vm.Blocks.Count", "_vm.Annotations.Count", "_vm.Hits.Count",
        "_vm.Documents[DocList.SelectedIndex].Id", "_vm.Blocks[BlockList.SelectedIndex].Id",
        "_vm.Annotations[AnnotationList.SelectedIndex].Id",
        "_vm.Annotations[AnnotationList.SelectedIndex].Text ?? \"\"",
        "_vm.Blocks[BlockList.SelectedIndex].Text ?? \"\"",
        "_vm.Hits[HitsList.SelectedIndex]",
        "var listing = IadeViewParser.Documents(response) ?? new IadeDocumentListView();",
        "var open = IadeViewParser.Open(response) ?? new IadeOpenView();",
        "var st = IadeViewParser.Stats(stats) ?? new IadeStatsView();",
        "var sync = IadeViewParser.SyncImport(response) ?? new IadeSyncView();",
        "var receipt = IadeReceiptPayload.Parse(await File.ReadAllTextAsync(file.Path));",
        'if (receipt is null) { ReceiptStatusText.Text = UxText.Get("UxCode_Iade_ReceiptNotJson"); return; }',
    ):
        assert needle in page, f"IadePage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    assert page.count("IadeViewParser.Import(response)") == 2, "ImportFile 与 OnSample 两个成功路径都应解析 document.id"
    assert page.count("IadeViewParser.Path(response)") == 2, "CreateCcosTask 与 CreateAsset 两个成功路径都应解析 path"
    assert page.count("IadeViewParser.SyncImport(response)") == 2, "同步冲突 overwrite 后应重新解析最终 imported/skipped/overwritten"
    for parser_call in ("IadeViewParser.Documents(response)", "IadeViewParser.Open(response)",
                        "IadeViewParser.Search(response)", "IadeViewParser.Stats(stats)",
                        "IadeViewParser.FolderImport(response)", "IadeViewParser.Repair(response)",
                        "IadeViewParser.CcosImport(response)", "IadeViewParser.CatalogVerify(response)"):
        assert page.count(parser_call) == 1, f"该成功路径应恰解析一次：{parser_call}"
    assert page.count("_svc.Ensure()") == 18, "18 个 _svc.Ensure() 调用应保留"
    assert page.count("_svc.IadeWorkspace") == 29, "29 个 IadeWorkspace.Require() 调用点应保留"
    for service_call in (
        'var response = _svc.IadeWorkspace.Require().ImportFile(file.Path);',
        'var response = _svc.IadeWorkspace.Require().ImportFolder(folder.Path, RecursiveFolder.IsChecked == true);',
        'var response = _svc.IadeWorkspace.Require().ImportText("iade-sample.md", text);',
        "var response = _svc.IadeWorkspace.Require().Repair();",
        "var response = _svc.IadeWorkspace.Require().List();",
        "var stats = _svc.IadeWorkspace.Require().Stats();",
        "var response = _svc.IadeWorkspace.Require().Open(id);",
        "var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, block, BlockText.Text);",
        "var response = _svc.IadeWorkspace.Require().Annotate(doc, block, AnnotationBox.Text.Trim());",
        "var response = _svc.IadeWorkspace.Require().DeleteDocument(doc);",
        "var response = _svc.IadeWorkspace.Require().ReviewAnnotation(id, decision);",
        "var response = _svc.IadeWorkspace.Require().UpdateAnnotation(id, AnnotationBox.Text.Trim());",
        "var response = _svc.IadeWorkspace.Require().DeleteAnnotation(id);",
        "var response = _svc.IadeWorkspace.Require().Search(_lastSearch, SearchPageSize, _searchOffset);",
        "var response = _svc.IadeWorkspace.Require().Backup(file.Path);",
        "var response = _svc.IadeWorkspace.Require().Restore(file.Path, true);",
        "var response = _svc.IadeWorkspace.Require().ImportCcosResult(file.Path);",
        "var response = _svc.IadeWorkspace.Require().VerifyCatalog(file.Path);",
        "var response = _svc.IadeWorkspace.Require().ExportCatalog(file.Path);",
        "var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, folder.Path, block is null ? null : new[] { block });",
        "var response = _svc.IadeWorkspace.Require().CreateAsset(doc, folder.Path, block is null ? null : new[] { block });",
        "var response = _svc.IadeWorkspace.Require().VerifyAsset(file.Path);",
        "var response = _svc.IadeWorkspace.Require().ExportAnnotations(file.Path, SelectedDocId);",
        "var response = _svc.IadeWorkspace.Require().ExportSync(file.Path);",
        "var response = _svc.IadeWorkspace.Require().ImportSync(file.Path);",
        'var overwrite = _svc.IadeWorkspace.Require().ImportSync(file.Path, "overwrite");',
        "var response = _svc.IadeWorkspace.Require().VerifyReceipt(receipt);",
        "var response = _svc.IadeWorkspace.Require().CreateReceipt(SubjectBox.Text.Trim(), OperationBox.Text.Trim(), ActorBox.Text.Trim());",
        "var response = _svc.IadeWorkspace.Require().RenameDocument(id, name);",
    ):
        assert service_call in page, f"IadePage 未保留同一 IadeWorkspace.Require() 调用：{service_call}"
    for anchor in (
        "if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get(\"UxCode_Iade_CoreNotLoaded\")); return; }",
        "var sync = IadeViewParser.SyncImport(response) ?? new IadeSyncView();",
        "var conflictCount = sync.ConflictCount;",
        "if (conflictCount > 0)",
        "sync = IadeViewParser.SyncImport(response) ?? new IadeSyncView();",
        'SetStatus(UxText.Format("UxCode_Iade_SyncImportSummary", imported, skipped, overwritten, conflictCount));',
        "_searchTotal = search?.Total ?? n;",
        "var hits = search?.Hits ?? Array.Empty<IadeHitView>();",
    ):
        assert anchor in page, f"IadePage 旧控制流/回退口径丢失：{anchor}"


def test_iade_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "IadeWorkspaceService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["IadePageViewModel.cs"].count("Microsoft.UI") == 0
    assert "Json" not in texts["IadePageViewModel.cs"], "ViewModel 不应接触 JSON 类型"

    helper = texts["IadeText.cs"]
    for needle in (
        "public static class IadeText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)",
        "public static string? StringOrNull(JsonElement parent, string name)",
        "value.Value.ValueKind == JsonValueKind.String ? value.Value.GetString() : null",
        "public static int? IntOrNull(JsonElement parent, string name)",
        "value.Value.TryGetInt32(out var number) ? number : null",
        "Object(JsonElement parent, string name)",
        "ObjectItems(JsonElement parent, string name)",
        "ArrayCount(JsonElement parent, string name)",
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.Array", "JsonValueKind.Object", "JsonValueKind.Number",
    ):
        assert needle in helper, f"IadeText 缺 {needle}"

    views = texts["IadeViews.cs"]
    for name in (
        "IadeDocumentView", "IadeDocumentListView", "IadeBlockView", "IadeAnnotationView", "IadeOpenView",
        "IadeHitView", "IadeSearchView", "IadeStatsView", "IadeImportView", "IadeFolderImportView",
        "IadeRepairView", "IadeCcosImportView", "IadeSyncView", "IadeCatalogVerifyView", "IadePathView",
    ):
        assert f"public sealed record {name}" in views, f"IadeViews 缺 typed record {name}"
    for needle in (
        "public string? Id { get; init; }", "public string? Name { get; init; }",
        "public string? Text { get; init; }", "public string? Kind { get; init; }",
        "public string? ReviewStatus { get; init; }", "public string? DocumentName { get; init; }",
        "public IReadOnlyList<IadeBlockView> Blocks { get; init; } = Array.Empty<IadeBlockView>();",
        "public IReadOnlyList<IadeAnnotationView> Annotations { get; init; } = Array.Empty<IadeAnnotationView>();",
        "public string? DocumentId { get; init; }", "public string? BlockId { get; init; }",
        "public int? Total { get; init; }", "public int? Documents { get; init; }",
        "public int? Candidates { get; init; }", "public int? Accepted { get; init; }", "public int? Rejected { get; init; }",
        'public string DocumentId { get; init; } = "";',
        "public int Imported { get; init; }", "public int Skipped { get; init; }", "public int ErrorCount { get; init; }",
        "public int RebuiltBlocks { get; init; }", "public int MissingObjects { get; init; }", "public int OrphanAnnotations { get; init; }",
        "public int Candidates { get; init; }", "public int ConflictCount { get; init; }",
        "public int Overwritten { get; init; }", "public int Assets { get; init; }",
        'public string Path { get; init; } = "";',
    ):
        assert needle in views, f"IadeViews 缺 {needle}"

    parser = texts["IadeViewParser.cs"]
    for needle in (
        "public static class IadeViewParser",
        "public static IadeDocumentListView? Documents(CoreResponse response)",
        "public static IadeOpenView? Open(CoreResponse response)",
        "public static IadeSearchView? Search(CoreResponse response)",
        "public static IadeStatsView? Stats(CoreResponse response)",
        "public static IadeImportView? Import(CoreResponse response)",
        "public static IadeFolderImportView? FolderImport(CoreResponse response)",
        "public static IadeRepairView? Repair(CoreResponse response)",
        "public static IadeCcosImportView? CcosImport(CoreResponse response)",
        "public static IadeSyncView? SyncImport(CoreResponse response)",
        "public static IadeCatalogVerifyView? CatalogVerify(CoreResponse response)",
        "public static IadePathView? Path(CoreResponse response)",
        "IadeText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'Documents = IadeText.ObjectItems(r, "documents").Select(ParseDocument).ToList()',
        'DocumentName = IadeText.Object(r, "document") is { } doc ? IadeText.StringOrNull(doc, "name") : null',
        'Blocks = IadeText.ObjectItems(r, "blocks").Select(ParseBlock).ToList()',
        'Annotations = IadeText.ObjectItems(r, "annotations").Select(ParseAnnotation).ToList()',
        'Hits = IadeText.ObjectItems(r, "hits").Select(ParseHit).ToList()',
        'Total = IadeText.IntOrNull(r, "total")',
        'Documents = IadeText.IntOrNull(r, "documents")',
        'ErrorCount = IadeText.ArrayCount(r, "errors")',
        'MissingObjects = IadeText.ArrayCount(r, "missing_objects")',
        'OrphanAnnotations = IadeText.ArrayCount(r, "orphan_annotations")',
        'ConflictCount = IadeText.ArrayCount(r, "conflicts")',
        'DocumentId = IadeText.Object(r, "document") is { } doc ? (IadeText.StringOrNull(doc, "id") ?? "") : ""',
        'Path = IadeText.StringOrNull(r, "path") ?? ""',
        ".Select(ParseDocument).ToList()", ".Select(ParseBlock).ToList()",
        ".Select(ParseAnnotation).ToList()", ".Select(ParseHit).ToList()",
        "ParseStats",
    ):
        assert needle in parser, f"IadeViewParser 缺 {needle}"

    vm = texts["IadePageViewModel.cs"]
    for needle in (
        "public sealed class IadePageViewModel",
        "private readonly List<IadeDocumentView> _documents = new();",
        "private readonly List<IadeBlockView> _blocks = new();",
        "private readonly List<IadeAnnotationView> _annotations = new();",
        "private readonly List<IadeHitView> _hits = new();",
        "public IReadOnlyList<IadeDocumentView> Documents => _documents;",
        "public IReadOnlyList<IadeBlockView> Blocks => _blocks;",
        "public IReadOnlyList<IadeAnnotationView> Annotations => _annotations;",
        "public IReadOnlyList<IadeHitView> Hits => _hits;",
        "public void AcceptDocuments(IReadOnlyList<IadeDocumentView> documents)",
        "public void AcceptOpen(IadeOpenView open)",
        "public void AcceptHits(IReadOnlyList<IadeHitView> hits)",
        "public void ClearHits() => _hits.Clear();",
        "public IadeDocumentView? FindDocument(string id) => _documents.FirstOrDefault(d => d.Id == id);",
        "public int FindDocumentIndex(string id) => _documents.FindIndex(d => d.Id == id);",
        "public int FindBlockIndex(string id) => _blocks.FindIndex(b => b.Id == id);",
        "ArgumentNullException.ThrowIfNull(documents)",
        "ArgumentNullException.ThrowIfNull(open)",
        "ArgumentNullException.ThrowIfNull(hits)",
        "public void Clear()",
    ):
        assert needle in vm, f"IadePageViewModel 缺 {needle}"

    payload = _read(DOMAIN / PAYLOAD)
    assert "using System.Text.Json.Nodes;" in payload
    assert "public static JsonObject? Parse(string json) => JsonNode.Parse(json) as JsonObject;" in payload
    for forbidden in ("GetValue", "JsonSerializer", '["', "foreach", "DeepClone", "Microsoft.UI", "PageUi"):
        assert forbidden not in payload, f"IadeReceiptPayload 应只是薄 payload 边界，不应含 {forbidden}"
    assert "public static class IadeReceiptPayload" in payload
    assert payload.count("public static JsonObject? Parse") == 1, "payload 边界只应有一个 Parse 入口"


def test_iade_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnAcceptAnnotation", "OnAnnotate", "OnAnnotationSelected", "OnBackup", "OnBlockSelected", "OnCreate",
        "OnCreateAsset", "OnCreateCcosTask", "OnDeleteAnnotation", "OnDeleteDocument", "OnDocSelected",
        "OnExportAnnotations", "OnExportCatalog", "OnExportSync", "OnHitSelected", "OnImport",
        "OnImportCcosResult", "OnImportFolder", "OnImportSync", "OnNextSearchPage", "OnOpenWorkbench",
        "OnRefresh", "OnRejectAnnotation", "OnRenameDocument", "OnRepair", "OnRestoreBackup", "OnSample",
        "OnSaveBlock", "OnSearch", "OnUpdateAnnotation", "OnVerify", "OnVerifyAsset", "OnVerifyCatalog",
    }), f"IadePage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert f"private void {handler}(" in page or f"private async void {handler}(" in page, f"IadePage 缺 XAML 事件处理器 {handler}"
    for control in (
        "RecursiveFolder", "StatusText", "DocList", "BlockList", "DocTitleText", "BlockText", "BlockMetaText",
        "AnnotationBox", "AnnotationList", "SearchBox", "HitsList", "SubjectBox", "OperationBox", "ActorBox",
        "ReceiptStatusText",
    ):
        assert f'x:Name="{control}"' in xaml, f"IadePage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.HeadingLevel=", "IADE", "OnImport", "OnSearch",
                  "OnVerify", "OnBackup", "OnCreateAsset", "OnImportSync"):
        assert token in xaml or token in page, f"IadePage 缺 v6 契约锚点 {token}"
    assert "AutomationProperties.Name" in xaml and "AutomationProperties.Name" not in page
    for anchor in (
        "core 未加载", "已导入：", "导入文件夹：新增 {0}，跳过 {1}，失败 {2}",
        "# IADE 示例\n\nQ3 revenue was 100, growth 10%.\n\nQ1 and Q2 are out of scope.",
        "已导入示例；这是本地 demo，不是真实研究。",
        "修复：重建 {0} 个块缓存，缺失对象 {1}，孤儿标注 {2}",
        "文档 {0} · 块 {1} · 标注 {2}（候选 {3} / 接受 {4} / 拒绝 {5}）",
        "文档 {0} 篇", "已打开：{0} 块 / {1} 标注",
        "块已保存", "标注已保存", "先选择文档", "删除文档？",
        "文档、语义块、标注和相关审阅状态会被删除；源对象在无其他引用时也会清理。",
        "删除", "取消", "文档已删除", "候选已接受", "候选已拒绝", "标注已更新", "标注已删除", "命中 0 个块",
        "显示 {0}-{1}/{2} 个命中（可下一页）",
        "显示 {0}-{1}/{2} 个命中（已到末页）",
        "IADE 备份", "备份已写入：", "恢复 IADE 备份？", "当前 IADE 工作区会被备份内容替换。此操作可逆仅在本机旧目录保留时成立。",
        "恢复", "已恢复：", "CCOS 结果：候选 {0}/{1}，冲突 {2}；均需人审",
        "资产目录校验通过：", " 项", "IADE 资产目录", "资产目录已导出：", "CCOS 任务已导出：", "资产已导出：",
        "资产校验通过", "标注 CSV", "标注已导出：", "IADE 同步包", "同步包已写入：", "同步冲突",
        "有 {0} 篇文档正文摘要不同。默认保留本地；是否改为覆盖本地？",
        "覆盖冲突", "保留本地",
        "同步导入：新增 {0}，跳过 {1}，覆盖 {2}，冲突 {3}",
        "回执不是 JSON object", "验签通过", "读取失败：", "已生成本机回执", "先选文档", "文档名", "重命名文档",
        "保存", "取消", "文档名不能为空", "文档已改名：",
        'doc.Name ?? "document"', 'doc.Id ?? ""', 'block.Kind ?? "?"', 'text[..120] + "…"',
        'annotation.ReviewStatus ?? "candidate"',
    ):
        assert anchor in page or anchor in copy, f"IadePage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnImport", "ImportAsync", "OnImportFolder", "OnSample", "OnRefresh", "OnRepair", "Refresh",
                   "SelectBlockById", "SelectDocById", "OnDocSelected", "OnBlockSelected", "OnSaveBlock",
                   "OnAnnotate", "OnDeleteDocument", "OnAnnotationSelected", "ReviewSelected", "OnAcceptAnnotation",
                   "OnRejectAnnotation", "OnUpdateAnnotation", "OnDeleteAnnotation", "OnSearch", "OnNextSearchPage",
                   "LoadSearchPage", "OnBackup", "OnRestoreBackup", "OnImportCcosResult", "OnVerifyCatalog",
                   "OnExportCatalog", "OnCreateCcosTask", "OnCreateAsset", "OnVerifyAsset", "OnExportAnnotations",
                   "OnExportSync", "OnImportSync", "OnHitSelected", "OnVerify", "OnCreate", "OnOpenWorkbench",
                   "OnRenameDocument"):
        assert method in page, f"IadePage 缺旧方法锚点 {method}"
    for anchor in (
        "SelectedDocId", "SelectedBlockId", "DocList.SelectedIndex",
        "BlockList.SelectedIndex", "AnnotationList.SelectedIndex", "HitsList.SelectedIndex",
        "SearchPageSize = 50", "_lastSearch", "_searchTotal", "_searchOffset",
        "RecursiveFolder.IsChecked == true", "ExportAnnotations(file.Path, SelectedDocId)",
        "block is null ? null : new[] { block }",
        "catch (Exception uiEx) { App.ReportUiException(uiEx,",
        "OnDocSelected(this, null!)",
        "Frame?.Navigate(typeof(WorkbenchPage), ServiceGraph.Current)",
    ):
        assert anchor in page, f"IadePage 缺旧行为锚点 {anchor}"


def test_iade_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.IadeViewTests.Run(Check);" in program, "Program.cs 未接 IadeViewTests"
    tests = _read(TESTS / "IadeViewTests.cs")
    for needle in (
        "IadeViewTests", "LegacyString", "LegacyInt",
        "IadeText.StringOrNull", "IadeText.IntOrNull", "IadeText.Object", "IadeText.ObjectItems",
        "IadeText.ArrayCount", "IadeText.Root",
        "IadeViewParser.Documents", "IadeViewParser.Open", "IadeViewParser.Search", "IadeViewParser.Stats",
        "IadeViewParser.Import", "IadeViewParser.FolderImport", "IadeViewParser.Repair",
        "IadeViewParser.CcosImport", "IadeViewParser.SyncImport", "IadeViewParser.CatalogVerify",
        "IadeViewParser.Path", "IadePageViewModel", "AcceptDocuments", "AcceptOpen", "AcceptHits", "ClearHits",
        "FindDocument", "FindDocumentIndex", "FindBlockIndex", "AcceptDocuments(null!)", "AcceptOpen(null!)",
        "AcceptHits(null!)", "Clear()",
        "iade string matches legacy GetValue", "iade string missing null", "iade string non-string null",
        "iade int matches legacy GetValue", "iade int missing null", "iade int string null",
        "iade int fraction null", "iade object helper", "iade object items skip non-object",
        "iade object items keep objects in order", "iade array count raw", "iade root object element",
        "iade documents parsed", "iade documents skip non-object", "iade document null fields null",
        "iade open parsed", "iade open document name", "iade open blocks count", "iade open annotations count",
        "iade open annotation missing status null", "iade open lists skip non-object",
        "iade search parsed", "iade search total", "iade search null total null", "iade search non-int total null",
        "iade search hits skip non-object", "iade stats parsed", "iade stats defaults null",
        "iade stats non-int null", "iade stats zero kept",
        "iade import document id", "iade import missing document id empty", "iade folder import counts",
        "iade folder import defaults zero", "iade repair counts", "iade repair null zero",
        "iade ccos import counts", "iade sync import counts", "iade sync import non-array conflicts zero",
        "iade catalog verify assets", "iade path view parsed", "iade path null empty",
        "iade vm starts empty", "iade vm accepts documents", "iade vm find document index",
        "iade vm find document", "iade vm accept documents replaces", "iade vm accepts open",
        "iade vm find block index", "iade vm accept open replaces both lists", "iade vm accepts hits",
        "iade vm clear hits", "iade vm accept hits replaces", "iade vm rejects null documents",
        "iade vm rejects null open", "iade vm rejects null hits", "iade vm clear resets state",
        "iade parser documents error envelope null", "iade parser open error envelope null",
        "iade parser search error envelope null", "iade parser stats error envelope null",
        "iade parser import error envelope null", "iade parser folderimport error envelope null",
        "iade parser repair error envelope null", "iade parser ccosimport error envelope null",
        "iade parser syncimport error envelope null", "iade parser catalogverify error envelope null",
        "iade parser path error envelope null",
        "iade parser documents null result null", "iade parser path null result null",
        "iade parser documents non-object result null", "iade parser path non-object result null",
    ):
        assert needle in tests, f"IadeViewTests 未覆盖 {needle}"
