namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：MappingPage 旧展示文案逐字搬运（旧页 S/Truth/Short 语义由 typed view 预解析提供）。
/// 布尔拼接沿用 C# bool.ToString() 的 True/False，与旧页 "..." + Truth(...) 一致。</summary>
public static class MappingText
{
    public static string ShortDigest(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string ListRow(MappingListRowView m) =>
        m.Id + "@" + m.Version + " · " + m.Name + " · contract=" + m.ContractId +
        " · format=" + m.Format + " · extra=" + m.ExtraColumns + " · columns=" + m.ColumnCount +
        " · digest=" + ShortDigest(m.MappingDigest) + " · versions=" + m.VersionCount;

    public static string ListStatus(int count) =>
        CoreUxText.Format("UxCode_Mapping_ListStatusFormat", count);

    public static string IssueLine(MappingIssueView it)
    {
        var src = it.SourceColumn;
        var tgt = it.TargetColumn;
        var map = (src.Length > 0 || tgt.Length > 0) ? " [source=" + src + " → target=" + tgt + "]" : "";
        var sug = it.Suggestion;
        var head = "[" + it.Code + "] " + it.Path + map + " : " + it.Message;
        return sug.Length > 0
            ? CoreUxText.Format("UxCode_Mapping_IssueLineWithSuggestionFormat", head, it.Fix, sug)
            : CoreUxText.Format("UxCode_Mapping_IssueLineFormat", head, it.Fix);
    }

    public static string ColumnLine(MappingColumnView c) =>
        "  " + c.Source + " → " + c.Target + " (" + c.Type + (c.Required ? ", required" : "") + ")";

    public static string ShowDetail(MappingShowView v)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Mapping_ShowPresetLineFormat", v.MappingId, v.MappingVersion, v.MappingName, v.DigestOk),
            "contract=" + v.ContractId + "@" + v.ContractVersion + " · contract_digest=" + v.ContractDigest,
            "format=" + v.Format + " · extra_columns=" + v.ExtraColumns + " · path=" + v.Path,
            CoreUxText.Get("UxCode_Mapping_SourceTargetHeader"),
        };
        if (v.MappingColumns is not null)
            foreach (var c in v.MappingColumns) lines.Add(ColumnLine(c));
        if (v.Versions is not null)
        {
            var vs = new List<string>();
            foreach (var ver in v.Versions) vs.Add("v" + ver.Version + "(" + ShortDigest(ver.MappingDigest) + ")");
            lines.Add("versions: " + string.Join(", ", vs));
        }
        return string.Join("\n", lines);
    }

    public static string ShowDigest(MappingShowView v) =>
        "mapping_digest=" + v.MappingDigest + " · contract_digest=" + v.ContractDigest;

    public static string NotFound(string id, MappingShowView v) =>
        CoreUxText.Format("UxCode_Mapping_NotFoundFormat", id, v.AvailableIds);

    public static string ValidateDigest(MappingValidateView v) =>
        "valid=" + v.Valid + " · mapping_digest=" + v.MappingDigest + " · contract_digest=" + v.ContractDigest;

    public static string ValidateStatus(MappingValidateView v) =>
        CoreUxText.Format("UxCode_Mapping_ValidateStatusFormat",
            v.Valid ? CoreUxText.Get("UxCode_Mapping_ValidatePassed") : CoreUxText.Get("UxCode_Mapping_ValidateFailed"));

    public static string SaveDigest(MappingSaveView v) =>
        "saved=" + v.MappingId + "@" + v.MappingVersion + " · already=" + v.Already + " · mapping_digest=" + v.MappingDigest;

    public static string PreviewDigest(MappingPreviewView v) =>
        "mapping_digest=" + v.MappingDigest + " · mapping_source=" + v.MappingSource +
        " · overridden=" + v.MappingOverridden + " · source_header_digest=" + v.SourceHeaderDigest +
        " · dataset_digest=" + v.DatasetDigest + " · rows_digest=" + v.RowsDigest;

    public static string PreviewOutput(MappingPreviewView v)
    {
        var lines = new List<string>
        {
            "action=" + v.Action + " · ok=" + v.Ok + " · mapping=" + v.MappingId + "@" + v.MappingVersion +
                " (" + v.MappingSource + ") · default=" + v.DefaultMapping,
            "contract=" + v.ContractId + "@" + v.ContractVersion + " · format=" + v.Format + " · extra_columns=" + v.ExtraColumns +
                " · rows=" + v.RowCount + " · dataset_id=" + v.DatasetId,
        };
        if (v.MappingColumns is not null)
            foreach (var c in v.MappingColumns) lines.Add(ColumnLine(c));
        if (v.HasExtrasIgnoredArray) lines.Add("extras_ignored=" + v.ExtrasIgnored);
        return string.Join("\n", lines);
    }

    public static string PreviewStatus(MappingPreviewView v) =>
        v.Valid ? CoreUxText.Get("UxCode_Mapping_PreviewValidStatus") : CoreUxText.Get("UxCode_Mapping_PreviewInvalidStatus");

    public static string ArchiveDigest(MappingArchiveView v) =>
        "archived " + v.MappingId + "@" + v.MappingVersion + " · already=" + v.Already + " · mapping_digest=" + v.MappingDigest;

    public static string ArchiveOrderText(MappingArchiveView v) =>
        "archive: slot=" + v.Slot + " · mapping_digest=" + v.MappingDigest + " · dataset_id=" + v.DatasetId +
        " · source_header_digest=" + v.SourceHeaderDigest;

    public static string OrderViewOutput(MappingOrderView v)
    {
        var lines = new List<string>
        {
            "order=" + v.OrderId + " · revision=" + v.OrderRevision + " · state=" + v.OrderState +
                " · count=" + v.Count + " · legacy_without_mapping=" + v.LegacyWithoutMapping,
        };
        foreach (var e in v.Entries)
        {
            lines.Add("  slot=" + e.Slot + " · " + e.MappingId + "@" + e.MappingVersion + " · state=" + e.State +
                " · mapping_digest=" + e.MappingDigest + " · digest_ok=" + e.DigestOk + " · dataset_id=" + e.DatasetId);
            if (e.HasColumnsArray)
            {
                var pairs = new List<string>();
                foreach (var c in e.Columns) pairs.Add(c.Source + "→" + c.Target);
                lines.Add("    " + string.Join("; ", pairs));
            }
        }
        if (v.HasSlotsWithoutMapping) lines.Add("slots_without_mapping=" + v.SlotsWithoutMapping);
        return string.Join("\n", lines);
    }

    public static string OrderViewStatus(MappingOrderView v) =>
        v.Valid ? CoreUxText.Get("UxCode_Mapping_OrderViewValidStatus") : CoreUxText.Get("UxCode_Mapping_OrderViewInvalidStatus");
}
