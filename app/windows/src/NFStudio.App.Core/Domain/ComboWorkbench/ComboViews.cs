namespace NFStudio.App.Core.Domain.ComboWorkbench;

/// <summary>A-02：ComboWorkbenchPage 的 typed view（只承载核心返回值，不复制求解/相容性规则）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。
/// 数值字段保留旧 I()：只有整数 JSON number 有值，其它为 0；可空计数对应旧 (x as JsonArray)?.Count。</summary>
public sealed record ComboCatalog
{
    public int PackCount { get; init; }
    public int ModuleCount { get; init; }
    public int AssetCount { get; init; }
    public IReadOnlyList<ComboCatalogPack> Packs { get; init; } = Array.Empty<ComboCatalogPack>();
    public IReadOnlyList<ComboCatalogModule> Modules { get; init; } = Array.Empty<ComboCatalogModule>();
    public IReadOnlyList<ComboCatalogAsset> Assets { get; init; } = Array.Empty<ComboCatalogAsset>();
}

public sealed record ComboCatalogPack
{
    public string Name { get; init; } = "";
    public int ModuleCount { get; init; }
    public int? AssetCount { get; init; }
}

public sealed record ComboCatalogModule
{
    public string Id { get; init; } = "";
    public string Pack { get; init; } = "";
    public string Layer { get; init; } = "";
}

public sealed record ComboCatalogAsset
{
    public string Spec { get; init; } = "";
}

public sealed record ComboGap
{
    public string Kind { get; init; } = "";
    public string Target { get; init; } = "";
    public string Detail { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record ComboUnion
{
    public int ModuleCount { get; init; }
    public int AssetCount { get; init; }
    public IReadOnlyList<string> Modules { get; init; } = Array.Empty<string>();
}

public sealed record ComboDedupe
{
    public int RawModuleMentions { get; init; }
    public int UniqueModules { get; init; }
    public int? DuplicatesCount { get; init; }
    public int UnknownModuleMentions { get; init; }
    public int RawAssets { get; init; }
    public int UniqueAssets { get; init; }
    public int UnresolvedAssetMentions { get; init; }
    public int BorrowedModules { get; init; }
}

public sealed record ComboBorrowedModule
{
    public string Module { get; init; } = "";
    public string From { get; init; } = "";
    public string Mode { get; init; } = "";
    public string Why { get; init; } = "";
}

public sealed record ComboUsage
{
    public int Modules { get; init; }
    public int Assets { get; init; }
    public string ByOrigin { get; init; } = "";
    public string Borrowed { get; init; } = "";
    public int References { get; init; }
    public IReadOnlyList<KeyValuePair<string, string>> ByPack { get; init; } = Array.Empty<KeyValuePair<string, string>>();
    public IReadOnlyList<KeyValuePair<string, string>> ByLayer { get; init; } = Array.Empty<KeyValuePair<string, string>>();
    public IReadOnlyList<ComboBorrowedModule> ModulesBorrowed { get; init; } = Array.Empty<ComboBorrowedModule>();
}

public sealed record ComboResult
{
    public string ComboDigest { get; init; } = "";
    public string EngineCertificateDigest { get; init; } = "";
    public ComboUnion? Union { get; init; }
    public ComboDedupe? Dedupe { get; init; }
    public ComboUsage? Usage { get; init; }
    public int GapCount { get; init; }
    public IReadOnlyList<ComboGap> Gaps { get; init; } = Array.Empty<ComboGap>();
}

public sealed record ComboSelection
{
    public IReadOnlyList<string> Packs { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string> Modules { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string> Assets { get; init; } = Array.Empty<string>();
}

public sealed record ComboFreshness
{
    public string Fresh { get; init; } = "";
    public bool FreshIsTrue { get; init; }
    public string Reason { get; init; } = "";
    public string StoredComboDigest { get; init; } = "";
    public string CurrentComboDigest { get; init; } = "";
}

public sealed record ComboMaterialized
{
    public string Package { get; init; } = "";
    public string Path { get; init; } = "";
    public string Pipeline { get; init; } = "";
    public string Digest { get; init; } = "";
    public string ComboDigest { get; init; } = "";
}

public sealed record ComboOrderRef
{
    public string OrderId { get; init; } = "";
    public int Revision { get; init; }
    public string Address { get; init; } = "";
    public string SelectionDigest { get; init; } = "";
    public string ComboDigest { get; init; } = "";
}

/// <summary>nf-combo-workbench/1 工作台文档（show/new/edit/materialize/order 的 workbench）。</summary>
public sealed record ComboWorkbenchDoc
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public int Revision { get; init; }
    public string State { get; init; } = "";
    public string SelectionDigest { get; init; } = "";
    public ComboSelection Selection { get; init; } = new();
    public ComboResult? Result { get; init; }
    public ComboFreshness? Freshness { get; init; }
    public ComboMaterialized? Materialized { get; init; }
    public ComboOrderRef? OrderRef { get; init; }
}

public sealed record ComboSolveView
{
    public string Legal { get; init; } = "";
    public string State { get; init; } = "";
    public string SelectionDigest { get; init; } = "";
    public ComboResult? Result { get; init; }
}

public sealed record ComboWorkbenchRow
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public int Revision { get; init; }
    public string State { get; init; } = "";
    public bool Legal { get; init; }
    public string SelectionDigest { get; init; } = "";
}

public sealed record ComboWorkbenchListView
{
    public IReadOnlyList<ComboWorkbenchRow> Workbenches { get; init; } = Array.Empty<ComboWorkbenchRow>();
    public int InvalidCount { get; init; }
}

public sealed record ComboMaterializePreview
{
    public string Package { get; init; } = "";
    public string Pipeline { get; init; } = "";
    public int Files { get; init; }
    public int WillWrite { get; init; }
    public int References { get; init; }
    public string ComboDigest { get; init; } = "";
    public IReadOnlyList<string> Paths { get; init; } = Array.Empty<string>();
}

public sealed record ComboMaterializeResult
{
    public string Package { get; init; } = "";
    public string Path { get; init; } = "";
    public string Pipeline { get; init; } = "";
    public int Written { get; init; }
    public string PackageDigest { get; init; } = "";
    public string Registered { get; init; } = "";
    public IReadOnlyList<string> Paths { get; init; } = Array.Empty<string>();
    public ComboWorkbenchDoc? Workbench { get; init; }
}

public sealed record ComboOrderResult
{
    public string OrderId { get; init; } = "";
    public string OrderState { get; init; } = "";
    public string OrderLink { get; init; } = "";
    public string RecipeId { get; init; } = "";
    public string ComboDigest { get; init; } = "";
    public string SelectionDigest { get; init; } = "";
    public ComboWorkbenchDoc? Workbench { get; init; }
}

public sealed record ComboCompatSummary
{
    public int Hard { get; init; }
    public int Soft { get; init; }
    public int Info { get; init; }
    public int Acked { get; init; }
    public int SoftUnacked { get; init; }
    public string CanMaterialize { get; init; } = "";
    public string CanCreateOrder { get; init; } = "";
    public bool CanMaterializeIsTrue { get; init; }
    public bool CanCreateOrderIsTrue { get; init; }
}

public sealed record ComboCompatEvidence
{
    public string Kind { get; init; } = "";
    public string PathOrPack { get; init; } = "";
    public string Digest { get; init; } = "";

    /// <summary>旧 EvSummary 的单个片段：kind:path#digest8。</summary>
    public string Brief
    {
        get
        {
            var d = Digest.Length >= 8 ? Digest[..8] : Digest;
            return Kind + ":" + PathOrPack + "#" + d;
        }
    }
}

public sealed record ComboCompatFinding
{
    public string Id { get; init; } = "";
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string Category { get; init; } = "";
    public string Target { get; init; } = "";
    public string Message { get; init; } = "";
    public string Path { get; init; } = "";
    public string Fix { get; init; } = "";
    public IReadOnlyList<ComboCompatEvidence> Evidence { get; init; } = Array.Empty<ComboCompatEvidence>();
    public string GapsJson { get; init; } = "[]";

    /// <summary>等价旧 EvSummary：evidence 数组中对象条目按 "kind:path#digest8" 用 "; " 连接。</summary>
    public string EvidenceBrief => string.Join("; ", Evidence.Select(e => e.Brief));
}

public sealed record ComboCompatWorkbenchRef
{
    public string WorkbenchId { get; init; } = "";
    public int WorkbenchRevision { get; init; }
    public string ComboDigest { get; init; } = "";
}

public sealed record ComboCompatCoverage
{
    public string Form { get; init; } = "";
    public string Status { get; init; } = "";
    public string SourcesJson { get; init; } = "[]";
    public string GapsJson { get; init; } = "[]";
}

/// <summary>nf-combo-compat/1 报告（含 _finish 派生 summary/state/fresh/stale_reason）。</summary>
public sealed record ComboCompatReport
{
    public string Id { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string State { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string StaleReason { get; init; } = "";
    public ComboCompatSummary? Summary { get; init; }
    public ComboCompatWorkbenchRef? WorkbenchRef { get; init; }
    public int FindingsCount { get; init; }
    public IReadOnlyList<ComboCompatFinding> Findings { get; init; } = Array.Empty<ComboCompatFinding>();
    public IReadOnlyList<ComboCompatCoverage> DeliveryCoverage { get; init; } = Array.Empty<ComboCompatCoverage>();
}

public sealed record ComboCompatReportRow
{
    public string Id { get; init; } = "";
    public int WorkbenchRevision { get; init; }
    public string State { get; init; } = "";
    public string Fresh { get; init; } = "";
}

public sealed record ComboCompatListView
{
    public IReadOnlyList<ComboCompatReportRow> Reports { get; init; } = Array.Empty<ComboCompatReportRow>();
}
