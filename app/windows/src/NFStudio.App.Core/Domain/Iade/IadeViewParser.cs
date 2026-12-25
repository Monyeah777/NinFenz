using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Iade;

/// <summary>A-02：IadePage 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面回退到空 view，等价旧 `response.Result?[...]` 的 null 分支）；
/// 字段级读取复刻旧页 GetValue&lt;string&gt;() / GetValue&lt;int&gt;() / as 对象 / as 数组 + OfType / Count 的语义，
/// 不重算任何 digest/状态、不构造请求、不调用服务、不碰 UI。</summary>
public static class IadeViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (IadeText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>iade-list → documents[]。</summary>
    public static IadeDocumentListView? Documents(CoreResponse response) => Read(response, ParseDocuments);

    /// <summary>iade-open → document.name + blocks[] + annotations[]。</summary>
    public static IadeOpenView? Open(CoreResponse response) => Read(response, ParseOpen);

    /// <summary>iade-search → hits[] + total。</summary>
    public static IadeSearchView? Search(CoreResponse response) => Read(response, ParseSearch);

    /// <summary>iade-stats → documents/blocks/annotations/candidates/accepted/rejected。</summary>
    public static IadeStatsView? Stats(CoreResponse response) => Read(response, ParseStats);

    /// <summary>iade-import-file / iade-import-text → document.id。</summary>
    public static IadeImportView? Import(CoreResponse response) => Read(response, ParseImport);

    /// <summary>iade-import-folder → imported / skipped / errors。</summary>
    public static IadeFolderImportView? FolderImport(CoreResponse response) => Read(response, ParseFolderImport);

    /// <summary>iade-repair → rebuilt_blocks / missing_objects / orphan_annotations。</summary>
    public static IadeRepairView? Repair(CoreResponse response) => Read(response, ParseRepair);

    /// <summary>iade-ccos-import-result → imported / candidates / conflicts。</summary>
    public static IadeCcosImportView? CcosImport(CoreResponse response) => Read(response, ParseCcosImport);

    /// <summary>iade-sync-import → imported / skipped / overwritten / conflicts。</summary>
    public static IadeSyncView? SyncImport(CoreResponse response) => Read(response, ParseSyncImport);

    /// <summary>iade-catalog-verify → assets。</summary>
    public static IadeCatalogVerifyView? CatalogVerify(CoreResponse response) => Read(response, ParseCatalogVerify);

    /// <summary>iade-ccos-task / iade-asset-create → path。</summary>
    public static IadePathView? Path(CoreResponse response) => Read(response, ParsePath);

    private static IadeDocumentView ParseDocument(JsonElement d) => new()
    {
        Id = IadeText.StringOrNull(d, "id"),
        Name = IadeText.StringOrNull(d, "name"),
    };

    private static IadeBlockView ParseBlock(JsonElement b) => new()
    {
        Id = IadeText.StringOrNull(b, "id"),
        Text = IadeText.StringOrNull(b, "text"),
        Kind = IadeText.StringOrNull(b, "kind"),
    };

    private static IadeAnnotationView ParseAnnotation(JsonElement a) => new()
    {
        Id = IadeText.StringOrNull(a, "id"),
        Text = IadeText.StringOrNull(a, "text"),
        ReviewStatus = IadeText.StringOrNull(a, "review_status"),
    };

    private static IadeHitView ParseHit(JsonElement h) => new()
    {
        Name = IadeText.StringOrNull(h, "name"),
        Text = IadeText.StringOrNull(h, "text"),
        DocumentId = IadeText.StringOrNull(h, "document_id"),
        BlockId = IadeText.StringOrNull(h, "block_id"),
    };

    private static IadeDocumentListView ParseDocuments(JsonElement r) => new()
    {
        Documents = IadeText.ObjectItems(r, "documents").Select(ParseDocument).ToList(),
    };

    private static IadeOpenView ParseOpen(JsonElement r) => new()
    {
        DocumentName = IadeText.Object(r, "document") is { } doc ? IadeText.StringOrNull(doc, "name") : null,
        Blocks = IadeText.ObjectItems(r, "blocks").Select(ParseBlock).ToList(),
        Annotations = IadeText.ObjectItems(r, "annotations").Select(ParseAnnotation).ToList(),
    };

    private static IadeSearchView ParseSearch(JsonElement r) => new()
    {
        Hits = IadeText.ObjectItems(r, "hits").Select(ParseHit).ToList(),
        Total = IadeText.IntOrNull(r, "total"),
    };

    private static IadeStatsView ParseStats(JsonElement r) => new()
    {
        Documents = IadeText.IntOrNull(r, "documents"),
        Blocks = IadeText.IntOrNull(r, "blocks"),
        Annotations = IadeText.IntOrNull(r, "annotations"),
        Candidates = IadeText.IntOrNull(r, "candidates"),
        Accepted = IadeText.IntOrNull(r, "accepted"),
        Rejected = IadeText.IntOrNull(r, "rejected"),
    };

    private static IadeImportView ParseImport(JsonElement r) => new()
    {
        DocumentId = IadeText.Object(r, "document") is { } doc ? (IadeText.StringOrNull(doc, "id") ?? "") : "",
    };

    private static IadeFolderImportView ParseFolderImport(JsonElement r) => new()
    {
        Imported = IadeText.IntOrNull(r, "imported") ?? 0,
        Skipped = IadeText.IntOrNull(r, "skipped") ?? 0,
        ErrorCount = IadeText.ArrayCount(r, "errors"),
    };

    private static IadeRepairView ParseRepair(JsonElement r) => new()
    {
        RebuiltBlocks = IadeText.IntOrNull(r, "rebuilt_blocks") ?? 0,
        MissingObjects = IadeText.ArrayCount(r, "missing_objects"),
        OrphanAnnotations = IadeText.ArrayCount(r, "orphan_annotations"),
    };

    private static IadeCcosImportView ParseCcosImport(JsonElement r) => new()
    {
        Imported = IadeText.IntOrNull(r, "imported") ?? 0,
        Candidates = IadeText.IntOrNull(r, "candidates") ?? 0,
        ConflictCount = IadeText.ArrayCount(r, "conflicts"),
    };

    private static IadeSyncView ParseSyncImport(JsonElement r) => new()
    {
        Imported = IadeText.IntOrNull(r, "imported") ?? 0,
        Skipped = IadeText.IntOrNull(r, "skipped") ?? 0,
        Overwritten = IadeText.IntOrNull(r, "overwritten") ?? 0,
        ConflictCount = IadeText.ArrayCount(r, "conflicts"),
    };

    private static IadeCatalogVerifyView ParseCatalogVerify(JsonElement r) => new()
    {
        Assets = IadeText.IntOrNull(r, "assets") ?? 0,
    };

    private static IadePathView ParsePath(JsonElement r) => new()
    {
        Path = IadeText.StringOrNull(r, "path") ?? "",
    };
}
