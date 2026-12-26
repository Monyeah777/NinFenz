using System.Globalization;
using System.Text;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Dataset;

/// <summary>A-02：DatasetPage 的展示文案与旧页面逐字一致；输入全部是 typed view，不再读 JSON 节点。</summary>
public static class DatasetText
{
    public static string Bool(bool value) => value ? "true" : "false";

    public static string Num(int? value) => value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "";

    private static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string NodeText(JsonElement? element)
    {
        if (element is null) return "";
        return NodeText(element.Value);
    }

    public static string NodeText(JsonElement element)
    {
        return element.ValueKind switch
        {
            JsonValueKind.String => element.GetString() ?? "",
            JsonValueKind.Number => element.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            JsonValueKind.Null or JsonValueKind.Undefined => "",
            _ => element.GetRawText(),
        };
    }

    private static string? NodeTextOrNull(JsonElement? element)
    {
        if (element is null) return null;
        var kind = element.Value.ValueKind;
        if (kind is JsonValueKind.Null or JsonValueKind.Undefined) return null;
        return NodeText(element.Value);
    }

    public static string? RawOrNull(JsonElement? element)
    {
        if (element is null) return null;
        var kind = element.Value.ValueKind;
        if (kind is JsonValueKind.Null or JsonValueKind.Undefined) return null;
        return element.Value.GetRawText();
    }

    public static string JoinArray(JsonElement? array)
    {
        if (array is null || array.Value.ValueKind != JsonValueKind.Array) return "";
        return string.Join(",", array.Value.EnumerateArray().Select(NodeText));
    }

    public static int ArrayCount(JsonElement? array) =>
        array is { ValueKind: JsonValueKind.Array } a ? a.GetArrayLength() : 0;

    public static string IssueLine(DatasetIssue issue)
    {
        var col = NodeTextOrNull(issue.Column) is { } ct ? " column=" + ct : "";
        var row = NodeTextOrNull(issue.Row) is { } rt ? " row=" + rt : "";
        var line = NodeTextOrNull(issue.Line) is { } lt ? " line=" + lt : "";
        var sev = issue.Severity ?? "";
        return "[" + (issue.Code ?? "") + "]" + (sev.Length > 0 && sev != "error" ? "(" + sev + ")" : "") +
            " " + (issue.Path ?? "") + col + row + line + " : " + (issue.Message ?? "") + CoreUxText.Get("UxCode_Dataset_IssueFixArrow") + (issue.Fix ?? "");
    }

    public static string ContractLine(DatasetContractListItem c) =>
        (c.Id ?? "") + "@" + (c.Version ?? "") + " · " + (c.Title ?? "") + " · columns=" + Num(c.ColumnCount) +
        " · contract_digest=" + Short(c.ContractDigest) + " · schema_digest=" + Short(c.SchemaDigest) + " · " + (c.Path ?? "");

    public static string ColumnDefinitionLine(DatasetContractColumnView c)
    {
        var line = (c.Name ?? "") + ":" + (c.Type ?? "");
        if (c.Required) line += ":required";
        if (c.Unique) line += ":unique";
        if (NodeTextOrNull(c.Minimum) is { } min) line += ":min=" + min;
        if (NodeTextOrNull(c.Maximum) is { } max) line += ":max=" + max;
        if (NodeTextOrNull(c.MinLength) is { } minLen) line += ":minlen=" + minLen;
        if (NodeTextOrNull(c.MaxLength) is { } maxLen) line += ":maxlen=" + maxLen;
        if (c.Enum is { ValueKind: JsonValueKind.Array } ea) line += ":enum=" + string.Join("|", ea.EnumerateArray().Select(NodeText));
        if (NodeTextOrNull(c.Pattern) is { } pattern) line += ":pattern=" + pattern;
        return line;
    }

    public static string ContractColumnsText(DatasetContractDetail detail)
    {
        var sb = new StringBuilder();
        if (detail.Columns is { } cols)
        {
            foreach (var col in cols) sb.AppendLine(ColumnDefinitionLine(col));
        }
        return sb.ToString().TrimEnd();
    }

    public static string PrimaryKeyText(DatasetContractDetail detail) => JoinArray(detail.PrimaryKey);

    public static string ContractShowDigestText(DatasetContractShowView r) =>
        "contract_digest=" + (r.ContractDigest ?? "") + " · schema_digest=" + (r.SchemaDigest ?? "") +
        " · versions=" + JoinArray(r.Versions);

    public static string ContractCheckDigestText(DatasetContractCheckView r) =>
        "valid=" + Bool(r.Valid) + " · contract_digest=" + (r.ContractDigest ?? "") +
        " · schema_digest=" + (r.SchemaDigest ?? "");

    public static string DataCheckDigestText(DatasetDataCheckView r) =>
        "valid=" + Bool(r.Valid) + " · format=" + (r.Format ?? "") + " · rows=" + Num(r.RowCount) +
        " · source_digest=" + (r.SourceDigest ?? "") +
        (r.DatasetDigest is null ? "" : " · dataset_digest=" + r.DatasetDigest + " · rows_digest=" + (r.RowsDigest ?? ""));

    public static string DatasetLine(DatasetListItem d) =>
        (d.Id ?? "") + " · slot=" + (d.Slot ?? "") + " · contract=" + (d.ContractId ?? "") + "@" + (d.ContractVersion ?? "") +
        " · rows=" + Num(d.RowCount) + " · state=" + (d.State ?? "") + " · dataset_digest=" + Short(d.DatasetDigest) +
        " · rows_digest=" + Short(d.RowsDigest) + " · schema_digest=" + Short(d.SchemaDigest);

    public static string DatasetShowDigestText(DatasetShowView r, DatasetRecordView ds) =>
        "dataset=" + (ds.Id ?? "") + " · dataset_digest=" + (ds.DatasetDigest ?? "") + " · rows_digest=" + (ds.RowsDigest ?? "") +
        " · schema_digest=" + (ds.SchemaDigest ?? "") + " · source_digest=" + (ds.SourceDigest ?? "") +
        " · verify=" + (r.Verify is null ? "?" : (r.Verify.Verdict ?? ""));

    public static string VerifyDigestText(DatasetVerifyView r)
    {
        var checks = r.Checks is { ValueKind: not JsonValueKind.Null and not JsonValueKind.Undefined } c ? c.GetRawText() : "";
        return "verify " + (r.Id ?? "") + " · ok=" + Bool(r.Ok) + " · verdict=" + (r.Verdict ?? "") + " · checks=" + checks;
    }

    public static string ImportDigestText(DatasetImportView r) =>
        "dataset_id=" + (r.Id ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? "") + " · rows_digest=" + (r.RowsDigest ?? "") +
        " · schema_digest=" + (r.SchemaDigest ?? "") + " · source_digest=" + (r.SourceDigest ?? "") +
        " · rows=" + Num(r.RowCount) + " · already=" + Bool(r.Already);

    public static string SlotLine(DatasetSlotListItem s) =>
        (s.Id ?? "") + " · contract=" + (s.ContractId ?? "") + "@" + (s.ContractVersion ?? "") +
        " · dataset_id=" + (s.DatasetId ?? "") + " · bindings=" + Num(s.BindingCount) + " · stale=" + Bool(s.Stale) +
        " · dataset_digest=" + Short(s.DatasetDigest);

    public static string SlotShowText(DatasetSlotShowView view)
    {
        var s = view.Slot;
        if (s is null) return "";
        var sb = new StringBuilder();
        sb.AppendLine(CoreUxText.Get("UxCode_Dataset_SlotPrefix") + (s.Id ?? "") + " · title=" + (s.Title ?? "") + " · contract=" + (s.ContractId ?? "") + "@" + (s.ContractVersion ?? "") +
            " · contract_digest=" + (s.ContractDigest ?? "") + " · schema_digest=" + (s.SchemaDigest ?? ""));
        sb.AppendLine("dataset_id=" + (s.DatasetId ?? "") + " · dataset_digest=" + (s.DatasetDigest ?? "") + " · rows_digest=" + (s.RowsDigest ?? ""));
        if (view.Bindings is { } bindings)
        {
            foreach (var b in bindings)
                sb.AppendLine("  binding " + (b.Id ?? "") + " → " + (RawOrNull(b.Target) ?? "") + " · digest=" + Short(b.BindingDigest));
        }
        return sb.ToString();
    }

    public static string BindingLine(DatasetBindingListItem b) =>
        (b.Id ?? "") + " · slot=" + (b.Slot ?? "") + " · target=" + (b.TargetDisplay ?? "") + " · binding_digest=" + Short(b.BindingDigest);

    public static string ResolvedText(DatasetResolvedView? resolved)
    {
        if (resolved is null) return "";
        var sb = new StringBuilder();
        if (resolved.Kind is not null)
            sb.AppendLine("kind=" + NodeText(resolved.Kind) + " · rows=" + NodeText(resolved.RowCount));
        if (PrimitiveText(resolved.Text) is { Length: > 0 } text)
            sb.AppendLine("rendered text:\n" + text);
        if (resolved.Table is { } t)
        {
            sb.AppendLine("table columns=" + JoinArray(t.Columns));
            if (t.DisplayRows is { ValueKind: JsonValueKind.Array } dr)
            {
                foreach (var r in dr.EnumerateArray())
                {
                    if (r.ValueKind != JsonValueKind.Array) continue;
                    sb.AppendLine("  | " + string.Join(" | ", r.EnumerateArray().Select(NodeText)));
                }
            }
        }
        if (resolved.Chart is { ValueKind: JsonValueKind.Object } chart) sb.AppendLine("chart=" + chart.GetRawText());
        if (resolved.RowIdentities is { } ids)
        {
            foreach (var o in ids)
            {
                if (o is null) continue;
                sb.AppendLine("  row_number=" + NodeText(o.RowNumber) + " row_digest=" + Short(o.RowDigest) + " pk=" + (RawOrNull(o.Pk) ?? "null"));
            }
        }
        return sb.ToString();
    }

    private static string? PrimitiveText(JsonElement? element)
    {
        if (element is null) return null;
        return element.Value.ValueKind switch
        {
            JsonValueKind.String => element.Value.GetString() ?? "",
            JsonValueKind.Number => element.Value.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            _ => null,
        };
    }

    public static string RowsValueText(DatasetBindingRowsView? rows)
    {
        if (rows is null) return "";
        var mode = rows.Mode ?? "";
        return mode switch
        {
            "where" => RawOrNull(rows.Where) ?? "[]",
            "pk" => RawOrNull(rows.Values) ?? "[]",
            "range" => NodeText(rows.Start) + "," + NodeText(rows.End),
            "index" => JoinArray(rows.Indexes),
            "digest" => JoinArray(rows.Digests),
            _ => "",
        };
    }

    public static string BindingCheckDigestText(DatasetBindingCheckView r) =>
        "valid=" + Bool(r.Valid) + " · binding_digest=" + (r.BindingDigest ?? "") + " · rows=" + NodeText(r.RowCount);

    public static string SwapPreviewText(DatasetSwapPreviewView r)
    {
        var sb = new StringBuilder();
        sb.AppendLine("can_swap=" + Bool(r.CanSwap) + " · contract_same=" + Bool(r.ContractSame) + " · swap_digest=" + (r.SwapDigest ?? ""));
        sb.AppendLine(CoreUxText.Get("UxCode_Dataset_SwapOldPrefix") + (r.Old?.DatasetDigest ?? "") + " · rows_digest=" + (r.Old?.RowsDigest ?? ""));
        sb.AppendLine(CoreUxText.Get("UxCode_Dataset_SwapNewPrefix") + (r.NewRef?.DatasetDigest ?? "") + " · rows_digest=" + (r.NewRef?.RowsDigest ?? "") + " · schema_digest=" + (r.NewRef?.SchemaDigest ?? ""));
        if (r.Bindings is { ValueKind: JsonValueKind.Array } bs)
        {
            foreach (var b in bs.EnumerateArray())
            {
                if (b.ValueKind != JsonValueKind.Object) continue;
                sb.AppendLine("  binding " + PropertyText(b, "id") + " · valid=" + Bool(PropertyTruth(b, "valid")) + " · " + PropertyRaw(b, "target"));
            }
        }
        return sb.ToString();
    }

    private static string PropertyText(JsonElement obj, string name) =>
        obj.TryGetProperty(name, out var value) ? NodeText(value) : "";

    private static string PropertyRaw(JsonElement obj, string name) =>
        obj.TryGetProperty(name, out var value) && value.ValueKind is not JsonValueKind.Null ? value.GetRawText() : "";

    private static bool PropertyTruth(JsonElement obj, string name)
    {
        if (!obj.TryGetProperty(name, out var value)) return false;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String) return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    public static string ReassembleText(DatasetReassembleView r)
    {
        var sb = new StringBuilder();
        var ds = r.Dataset;
        sb.AppendLine("ok=" + Bool(r.Ok) + " · output_digest=" + (r.OutputDigest ?? ""));
        sb.AppendLine("dataset_id=" + (ds?.DatasetId ?? "") + " · dataset_digest=" + (ds?.DatasetDigest ?? "") + " · rows_digest=" + (ds?.RowsDigest ?? "") + " · schema_digest=" + (ds?.SchemaDigest ?? ""));
        if (r.Previous is { } p)
            sb.AppendLine("previous dataset=" + (p.DatasetId ?? "") + " · dataset_digest=" + (p.DatasetDigest ?? "") + " · output_digest=" + (p.OutputDigest ?? "") + " · same_as_previous=" + Bool(r.SameAsPrevious));
        foreach (var e in ReadRendered(r.Rendered))
        {
            if (e.Kind == DatasetRenderedKind.Text) sb.AppendLine("rendered[" + e.Key + "] text:\n" + e.Text);
            else if (e.Kind == DatasetRenderedKind.Table)
            {
                sb.AppendLine("rendered[" + e.Key + "] table columns=" + string.Join(",", e.Columns));
                foreach (var row in e.DisplayRows) sb.AppendLine("  | " + string.Join(" | ", row));
            }
            else sb.AppendLine("rendered[" + e.Key + "]=" + e.RawJson);
        }
        return sb.ToString();
    }

    public static IReadOnlyList<DatasetRenderedEntry> ReadRendered(JsonElement? rendered)
    {
        var list = new List<DatasetRenderedEntry>();
        if (rendered is null || rendered.Value.ValueKind != JsonValueKind.Object) return list;
        foreach (var kv in rendered.Value.EnumerateObject())
        {
            var v = kv.Value;
            if (v.ValueKind is JsonValueKind.String or JsonValueKind.Number or JsonValueKind.True or JsonValueKind.False)
            {
                list.Add(new DatasetRenderedEntry(kv.Name, DatasetRenderedKind.Text, NodeText(v), Array.Empty<string>(), Array.Empty<IReadOnlyList<string>>(), ""));
            }
            else if (v.ValueKind == JsonValueKind.Object && v.TryGetProperty("columns", out var colsEl) && colsEl.ValueKind != JsonValueKind.Null)
            {
                var cols = colsEl.ValueKind == JsonValueKind.Array ? colsEl.EnumerateArray().Select(NodeText).ToList() : new List<string>();
                var rows = new List<IReadOnlyList<string>>();
                if (v.TryGetProperty("display_rows", out var dr) && dr.ValueKind == JsonValueKind.Array)
                {
                    foreach (var row in dr.EnumerateArray())
                        if (row.ValueKind == JsonValueKind.Array) rows.Add(row.EnumerateArray().Select(NodeText).ToList());
                }
                list.Add(new DatasetRenderedEntry(kv.Name, DatasetRenderedKind.Table, "", cols, rows, ""));
            }
            else
            {
                list.Add(new DatasetRenderedEntry(kv.Name, DatasetRenderedKind.Raw, "", Array.Empty<string>(), Array.Empty<IReadOnlyList<string>>(),
                    v.ValueKind == JsonValueKind.Null ? "" : v.GetRawText()));
            }
        }
        return list;
    }

    public static string ManifestText(DatasetManifestView r)
    {
        var datasets = r.Datasets ?? new List<DatasetManifestDatasetView>();
        var slots = r.Slots ?? new List<DatasetManifestSlotView>();
        var outputs = r.Outputs ?? new List<DatasetManifestOutputView>();
        var invalid = r.Invalid ?? new List<DatasetManifestInvalidView>();
        var sb = new StringBuilder();
        sb.AppendLine("manifest_digest=" + (r.ManifestDigest ?? "") + " · count=" + Num(r.Count) + " · invalid=" + invalid.Count);
        sb.AppendLine("contracts=" + ArrayCount(r.Contracts) + " · datasets=" + datasets.Count + " · slots=" + slots.Count +
            " · bindings=" + ArrayCount(r.Bindings) + " · outputs=" + outputs.Count);
        foreach (var d in datasets)
            sb.AppendLine("dataset " + (d.Id ?? "") + " · slot=" + (d.Slot ?? "") + " · state=" + (d.State ?? "") + " · dataset_digest=" + (d.DatasetDigest ?? "") +
                " · schema_digest=" + (d.SchemaDigest ?? "") + " · rows_digest=" + (d.RowsDigest ?? "") + " · source_digest=" + (d.SourceDigest ?? ""));
        foreach (var s in slots)
            sb.AppendLine("slot " + (s.Id ?? "") + " · dataset_state=" + (s.DatasetState ?? "") + " · bindings=" + Num(s.Bindings) + "(" + (s.BindingState ?? "") +
                ") · stale=" + Bool(s.Stale) + " · dataset_digest=" + (s.DatasetDigest ?? ""));
        foreach (var o in outputs)
            sb.AppendLine("output " + (o.OutputDigest ?? "") + " · slot=" + (o.Slot ?? "") + " · dataset_digest=" + (o.DatasetDigest ?? "") + " · rows_digest=" + (o.RowsDigest ?? ""));
        foreach (var x in invalid)
            sb.AppendLine("invalid " + (x.Kind ?? "") + " · " + (x.Code ?? "") + " · " + (x.Path ?? "") + " : " + (x.Message ?? ""));
        return sb.ToString();
    }
}
