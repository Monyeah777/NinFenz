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

    public static string ListStatus(int count) => "映射预设列表：count=" + count + "（只读）";

    public static string IssueLine(MappingIssueView it)
    {
        var src = it.SourceColumn;
        var tgt = it.TargetColumn;
        var map = (src.Length > 0 || tgt.Length > 0) ? " [source=" + src + " → target=" + tgt + "]" : "";
        var sug = it.Suggestion;
        return "[" + it.Code + "] " + it.Path + map + " : " + it.Message + " → 修复：" + it.Fix +
            (sug.Length > 0 ? " · 建议：" + sug : "");
    }

    public static string ColumnLine(MappingColumnView c) =>
        "  " + c.Source + " → " + c.Target + " (" + c.Type + (c.Required ? ", required" : "") + ")";

    public static string ShowDetail(MappingShowView v)
    {
        var lines = new List<string>
        {
            "预设 " + v.MappingId + "@" + v.MappingVersion + " · " + v.MappingName + " · digest_ok=" + v.DigestOk,
            "contract=" + v.ContractId + "@" + v.ContractVersion + " · contract_digest=" + v.ContractDigest,
            "format=" + v.Format + " · extra_columns=" + v.ExtraColumns + " · path=" + v.Path,
            "source→target 表：",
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
        "未找到预设 " + id + "；已有=" + v.AvailableIds;

    public static string ValidateDigest(MappingValidateView v) =>
        "valid=" + v.Valid + " · mapping_digest=" + v.MappingDigest + " · contract_digest=" + v.ContractDigest;

    public static string ValidateStatus(MappingValidateView v) =>
        "校验映射：" + (v.Valid ? "通过（target 属于契约/required 全映射/唯一）" : "未通过，见问题列表");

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
        v.Valid ? "映射结果有效（V6-22 校验通过）" : "映射结果无效/错列，见问题列表（不落盘）";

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
        v.Valid ? "订单档案映射快照复核通过（旧单旧 digest 可复算）" : "订单档案复核失败，见问题列表";
}
