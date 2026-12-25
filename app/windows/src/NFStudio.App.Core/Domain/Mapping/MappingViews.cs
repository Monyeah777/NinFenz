namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：MappingPage 的 typed 读面（旧页面 S(...) 文本语义：缺失/null 为空，非字符串取紧凑 JSON 文本）。
/// JSON 数组/对象在文本字段里保留旧 ToJsonString() 的紧凑文本，默认值与旧页面的 ?? 回退一致。</summary>
public sealed class MappingIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string SourceColumn { get; init; } = "";
    public string TargetColumn { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
    public string Suggestion { get; init; } = "";
}

public sealed class MappingColumnView
{
    public string Source { get; init; } = "";
    public string Target { get; init; } = "";
    public string Type { get; init; } = "";
    public bool Required { get; init; }
}

public sealed class MappingVersionView
{
    public string Version { get; init; } = "";
    public string MappingDigest { get; init; } = "";
}

public sealed class MappingListRowView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Name { get; init; } = "";
    public string ContractId { get; init; } = "";
    public string Format { get; init; } = "";
    public string ExtraColumns { get; init; } = "";
    public string ColumnCount { get; init; } = "";
    public string MappingDigest { get; init; } = "";
    /// <summary>旧页 versions 为数组时取原始长度，否则 0（含非 object 杂项）。</summary>
    public int VersionCount { get; init; }
}

public sealed class MappingListView
{
    /// <summary>旧页 SetStatus 的 count= 取 mappings 数组原始长度（含非 object 杂项）。</summary>
    public int Count { get; init; }
    public List<MappingListRowView> Rows { get; init; } = new();
}

/// <summary>mapping-list / mapping-show 的 typed 读面。Found=false 时只有 AvailableIds 有意义（旧未找到分支）。</summary>
public sealed class MappingShowView
{
    public bool Found { get; init; }
    public string MappingId { get; init; } = "";
    public string MappingVersion { get; init; } = "";
    public string MappingName { get; init; } = "";
    public bool DigestOk { get; init; }
    public string ContractId { get; init; } = "";
    public string ContractVersion { get; init; } = "";
    public string ContractDigest { get; init; } = "";
    public string Format { get; init; } = "";
    public string ExtraColumns { get; init; } = "";
    public string Path { get; init; } = "";
    public string MappingDigest { get; init; } = "";
    /// <summary>旧页仅当 mapping_columns 是数组时才输出表行；非数组为 null。</summary>
    public List<MappingColumnView>? MappingColumns { get; init; }
    /// <summary>旧页仅当 versions 是数组时才追加 versions 行；非数组为 null。</summary>
    public List<MappingVersionView>? Versions { get; init; }
    /// <summary>旧页 mapping 是 object 时把原文紧凑 JSON 写回草稿框；否则 null（不覆盖输入）。</summary>
    public string? MappingJson { get; init; }
    /// <summary>旧页 available_ids?.ToJsonString() ?? "[]"。</summary>
    public string AvailableIds { get; init; } = "[]";
    public List<MappingIssueView> Issues { get; init; } = new();
}

public sealed class MappingValidateView
{
    public bool Valid { get; init; }
    public string MappingDigest { get; init; } = "";
    public string ContractDigest { get; init; } = "";
    public List<MappingIssueView> Issues { get; init; } = new();
}

public sealed class MappingSaveView
{
    public string MappingId { get; init; } = "";
    public string MappingVersion { get; init; } = "";
    public bool Already { get; init; }
    public string MappingDigest { get; init; } = "";
    public List<MappingIssueView> Issues { get; init; } = new();
}

/// <summary>mapping-preview / mapping-apply 的 typed 读面（旧 RenderPreview 共用）。</summary>
public sealed class MappingPreviewView
{
    public string MappingDigest { get; init; } = "";
    public string MappingSource { get; init; } = "";
    public bool MappingOverridden { get; init; }
    public string SourceHeaderDigest { get; init; } = "";
    public string DatasetDigest { get; init; } = "";
    public string RowsDigest { get; init; } = "";
    public string Action { get; init; } = "";
    public bool Ok { get; init; }
    public string MappingId { get; init; } = "";
    public string MappingVersion { get; init; } = "";
    /// <summary>旧页 default_mapping?.ToJsonString() ?? "null"。</summary>
    public string DefaultMapping { get; init; } = "null";
    public string ContractId { get; init; } = "";
    public string ContractVersion { get; init; } = "";
    public string Format { get; init; } = "";
    public string ExtraColumns { get; init; } = "";
    public string RowCount { get; init; } = "";
    /// <summary>旧页 S(r["id"]) 的 dataset_id。</summary>
    public string DatasetId { get; init; } = "";
    /// <summary>旧页仅当 mapping_columns 是数组时才列出行；非数组为 null。</summary>
    public List<MappingColumnView>? MappingColumns { get; init; }
    /// <summary>旧页仅当 extras_ignored 是数组时才追加该行（空数组也追加）。</summary>
    public bool HasExtrasIgnoredArray { get; init; }
    public string ExtrasIgnored { get; init; } = "";
    public bool Valid { get; init; }
    public List<MappingIssueView> Issues { get; init; } = new();
}

/// <summary>mapping-archive 的 typed 读面；UpdatedOrderJson 是旧页写回用的 WriteIndented 文本。</summary>
public sealed class MappingArchiveView
{
    public string MappingId { get; init; } = "";
    public string MappingVersion { get; init; } = "";
    public bool Already { get; init; }
    public string MappingDigest { get; init; } = "";
    public string Slot { get; init; } = "";
    public string DatasetId { get; init; } = "";
    public string SourceHeaderDigest { get; init; } = "";
    public List<MappingIssueView> Issues { get; init; } = new();
    public string UpdatedOrderJson { get; init; } = "";
}

/// <summary>mapping-order-view 的 typed 读面（旧复核文本/状态）。</summary>
public sealed class MappingOrderView
{
    public string OrderId { get; init; } = "";
    public string OrderRevision { get; init; } = "";
    public string OrderState { get; init; } = "";
    public string Count { get; init; } = "";
    public bool LegacyWithoutMapping { get; init; }
    public List<MappingOrderEntryView> Entries { get; init; } = new();
    /// <summary>旧页仅当 slots_without_mapping 是数组且原始长度大于 0 时才追加该行。</summary>
    public bool HasSlotsWithoutMapping { get; init; }
    public string SlotsWithoutMapping { get; init; } = "";
    public bool Valid { get; init; }
    public List<MappingIssueView> Issues { get; init; } = new();
}

public sealed class MappingOrderEntryView
{
    public string Slot { get; init; } = "";
    public string MappingId { get; init; } = "";
    public string MappingVersion { get; init; } = "";
    public string State { get; init; } = "";
    public string MappingDigest { get; init; } = "";
    public bool DigestOk { get; init; }
    public string DatasetId { get; init; } = "";
    public bool HasColumnsArray { get; init; }
    public List<MappingColumnView> Columns { get; init; } = new();
}
