namespace NFStudio.App.Core.Domain.Iade;

/// <summary>A-02：IadePage 的 typed 读面（iade-list / iade-open / iade-search / iade-stats / 各 iade-* 操作结果）。
/// 旧页读字符串用 `node["x"]`（缺失/JSON null → null），读整数用 `node["x"] ?? 0`；
/// 因此这里的可空字符串/可空整数保留 null，由页面沿用原来的 `?? fallback` 文案拼装，不由 parser 改语义。
/// 数组只保留旧页 `OfType<对象>()` 遍历得到的对象项；计数用原始数组长度。</summary>
public sealed record IadeDocumentView
{
    public string? Id { get; init; }
    public string? Name { get; init; }
}

/// <summary>iade-list 的 documents[]（旧 `response.Result?["documents"] is 数组 docs`）。</summary>
public sealed record IadeDocumentListView
{
    public IReadOnlyList<IadeDocumentView> Documents { get; init; } = Array.Empty<IadeDocumentView>();
}

/// <summary>iade-open 的 blocks[] 项。</summary>
public sealed record IadeBlockView
{
    public string? Id { get; init; }
    public string? Text { get; init; }
    public string? Kind { get; init; }
}

/// <summary>iade-open 的 annotations[] 项。</summary>
public sealed record IadeAnnotationView
{
    public string? Id { get; init; }
    public string? Text { get; init; }
    public string? ReviewStatus { get; init; }
}

/// <summary>iade-open 的 typed 结果：document.name（可空）+ blocks + annotations。</summary>
public sealed record IadeOpenView
{
    public string? DocumentName { get; init; }
    public IReadOnlyList<IadeBlockView> Blocks { get; init; } = Array.Empty<IadeBlockView>();
    public IReadOnlyList<IadeAnnotationView> Annotations { get; init; } = Array.Empty<IadeAnnotationView>();
}

/// <summary>iade-search 的 hits[] 项。</summary>
public sealed record IadeHitView
{
    public string? Name { get; init; }
    public string? Text { get; init; }
    public string? DocumentId { get; init; }
    public string? BlockId { get; init; }
}

/// <summary>iade-search 的 typed 结果：hits（对象项）+ total（缺失/null 时为 null，页面回退 hits.Count）。</summary>
public sealed record IadeSearchView
{
    public IReadOnlyList<IadeHitView> Hits { get; init; } = Array.Empty<IadeHitView>();
    public int? Total { get; init; }
}

/// <summary>iade-stats 的 typed 计数；各字段可为 null，页面沿用旧 `?? fallback`（documents 回退本地文档数，其余回退 0）。</summary>
public sealed record IadeStatsView
{
    public int? Documents { get; init; }
    public int? Blocks { get; init; }
    public int? Annotations { get; init; }
    public int? Candidates { get; init; }
    public int? Accepted { get; init; }
    public int? Rejected { get; init; }
}

/// <summary>iade-import-file / iade-import-text 的 document.id（旧 `?? ""`）。</summary>
public sealed record IadeImportView
{
    public string DocumentId { get; init; } = "";
}

/// <summary>iade-import-folder 的 imported / skipped / errors（数组原始长度）。</summary>
public sealed record IadeFolderImportView
{
    public int Imported { get; init; }
    public int Skipped { get; init; }
    public int ErrorCount { get; init; }
}

/// <summary>iade-repair 的 rebuilt_blocks / missing_objects / orphan_annotations。</summary>
public sealed record IadeRepairView
{
    public int RebuiltBlocks { get; init; }
    public int MissingObjects { get; init; }
    public int OrphanAnnotations { get; init; }
}

/// <summary>iade-ccos-import-result 的 imported / candidates / conflicts。</summary>
public sealed record IadeCcosImportView
{
    public int Imported { get; init; }
    public int Candidates { get; init; }
    public int ConflictCount { get; init; }
}

/// <summary>iade-sync-import 的 imported / skipped / overwritten / conflicts。</summary>
public sealed record IadeSyncView
{
    public int Imported { get; init; }
    public int Skipped { get; init; }
    public int Overwritten { get; init; }
    public int ConflictCount { get; init; }
}

/// <summary>iade-catalog-verify 的 assets。</summary>
public sealed record IadeCatalogVerifyView
{
    public int Assets { get; init; }
}

/// <summary>iade-ccos-task / iade-asset-create 的 path（旧 `?? ""`）。</summary>
public sealed record IadePathView
{
    public string Path { get; init; } = "";
}
