using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Number;

/// <summary>A-02：NumberPage 的展示文案；输入全部是 typed view，输出与旧页面逐字一致（含空格/中点/箭头）。</summary>
public static class NumberText
{
    public static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string Bool(bool? value) => value.HasValue ? (value.Value ? "true" : "false") : "";

    /// <summary>C# bool 直接拼进旧文案时（quantity round-trip）的大写 True/False。</summary>
    public static string CapitalBool(bool value) => value ? "True" : "False";

    public static string Int(int? value) => value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "";

    public static string Long(long? value) => value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "";

    /// <summary>与旧 PageUi.S 等价：字符串取原文，其他标量/对象/数组取紧凑 JSON 文本，null 为空。</summary>
    public static string NodeText(JsonElement? element)
    {
        if (element is null) return "";
        return element.Value.ValueKind switch
        {
            JsonValueKind.String => element.Value.GetString() ?? "",
            JsonValueKind.Number => element.Value.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            JsonValueKind.Null or JsonValueKind.Undefined => "",
            _ => element.Value.GetRawText(),
        };
    }

    public static string ListLine(NumberListItemView item) =>
        item.Id + " · " + item.Name + " · slot=" + item.Slot +
        " · display=" + item.Result?.Display + " · value=" + item.Result?.Value +
        " · stale=" + Bool(item.Stale) +
        " · value_digest=" + Short(item.ValueDigest) + " · computed_digest=" + Short(item.ComputedDigest);

    public static string IssueLine(NumberIssueView issue) =>
        CoreUxText.Format("UxCode_Number_IssueLineFormat", issue.Code, issue.Path, issue.Message, issue.Fix);

    public static string DigestLine(NumberNodeView node) =>
        "formula_digest=" + node.FormulaDigest + " · value_digest=" + node.ValueDigest +
        " · computed_digest=" + node.ComputedDigest + " · trace_digest=" + node.TraceDigest +
        " · dataset_digest=" + node.DatasetDigest + " · contract_digest=" + node.ContractDigest;

    public static string ResultLine(NumberNodeView node, bool? stale) =>
        "recomputable=" + Bool(node.Recomputable) + " · display=" + node.Result?.Display +
        " · value=" + node.Result?.Value + " · unit=" + node.Unit +
        " · formula=" + node.FormulaText + " · stale=" + Bool(stale) +
        " · rows_used=" + Long(node.Dependencies?.RowsUsed) + " · null_rows=" + Long(node.Dependencies?.NullRows) +
        " · rows_scanned=" + Long(node.Dependencies?.RowsScanned);

    public static string NodeSummary(NumberNodeView node, bool? stale) =>
        "display=" + node.Result?.Display + " · value=" + node.Result?.Value + " · " + DigestLine(node);

    public static string ValidateDigestText(NumberValidateView view)
    {
        var txt = "valid=" + Bool(view.Valid) + " · evaluated=" + Bool(view.Evaluated) +
            " · formula_digest=" + view.FormulaDigest + " · formula=" + view.FormulaText;
        if (view.Result is not null) txt += " · result=" + view.Result.Display + " (" + view.Result.Value + ")";
        return txt;
    }

    public static string ValidateErrorText(NumberValidateView view) =>
        CoreUxText.Format("UxCode_Number_ValidateErrorFormat", Int(view.ErrorCount));

    public static string TraceText(NumberTraceView trace)
    {
        var ds = trace.Dataset;
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Number_TraceHeadingFormat", trace.NodeId, trace.Name, trace.Slot),
            "formula: " + trace.FormulaText,
            "formula_digest=" + trace.FormulaDigest + " · value_digest=" + trace.ValueDigest +
                " · computed_digest=" + trace.ComputedDigest + " · trace_digest=" + trace.TraceDigest,
            "dataset_id=" + ds?.DatasetId + " · dataset_digest=" + ds?.DatasetDigest +
                " · contract_digest=" + ds?.ContractDigest + " · rows_digest=" + ds?.RowsDigest +
                " · row_count=" + Long(ds?.RowCount),
            "rows_scanned=" + Long(trace.RowsScanned) + " · rows_used=" + Long(trace.RowsUsed) + " · null_rows=" + Long(trace.NullRows),
            "result: display=" + trace.Result?.Display + " · value=" + trace.Result?.Value + " · unit=" + trace.Unit,
        };
        if (trace.Columns is not null)
        {
            foreach (var c in trace.Columns)
                lines.Add("  column " + c.Name + ":" + c.Type + " roles=" + NodeText(c.Roles));
        }
        if (trace.Aggregates is not null)
        {
            foreach (var a in trace.Aggregates)
            {
                lines.Add("  agg " + a.Path + " · " + a.Op + " column=" + a.Column +
                    " where=" + NodeText(a.Where) + " rows_matched=" + Long(a.RowsMatched) + " rows_used=" + Long(a.RowsUsed) +
                    " null_rows=" + Long(a.NullRows) + (a.Period is null ? "" : " period=" + NodeText(a.Period)));
            }
        }
        if (trace.Time is { ValueKind: JsonValueKind.Object } time)
            lines.Add("time: " + JsonSerializer.Serialize(time));
        return string.Join("\n", lines);
    }

    public static string RecomputeText(NumberNodeView saved, NumberNodeView fresh, bool same) =>
        CoreUxText.Format("UxCode_Number_RecomputePreviewFormat", fresh.Result?.Display, fresh.Result?.Value,
            same ? "true" : "false", fresh.ComputedDigest, saved.ComputedDigest);

    public static string SaveDigestText(NumberSaveView view) =>
        "id=" + view.Id + " · already=" + Bool(view.Already) + " · value_digest=" + view.ValueDigest +
        " · formula_digest=" + view.FormulaDigest + " · computed_digest=" + view.ComputedDigest +
        " · dataset_digest=" + view.DatasetDigest + " · path=" + view.Path;

    public static string SaveResultText(NumberSaveView view) =>
        "recomputable=true · display=" + view.Result?.Display + " · value=" + view.Result?.Value +
        " · fresh_or_updated=" + Bool(view.Already);

    public static string RenderText(NumberRenderView view)
    {
        var lines = new List<string> { CoreUxText.Format("UxCode_Number_RenderedFormatsFormat", NodeText(view.Formats), view.AstDigest) };
        if (view.Files is not null)
        {
            foreach (var f in view.Files)
                lines.Add("  " + f.Format + " → " + f.Name + " · bytes=" + Long(f.Bytes) + " · sha256=" + f.Sha256);
        }
        if (view.Computed is not null)
        {
            foreach (var c in view.Computed)
                lines.Add("  " + c.Id + " " + c.Name + " → display=" + c.Display + " · value=" + c.Value + " · value_digest=" + c.ValueDigest);
        }
        lines.Add(CoreUxText.Get("UxCode_Number_RenderSameDisplayNote"));
        return string.Join("\n", lines);
    }

    public static string QuantityResultText(NumberQuantityView q) =>
        "display=" + q.Display + " · value=" + q.Value + " · unit=" + q.Unit +
        " · dimension=" + q.Dimension + " · locale=" + q.Locale;

    public static string QuantityDigestText(NumberQuantityView q) =>
        "id=" + q.Id + " · value_digest=" + q.ValueDigest + " · display_digest=" + q.DisplayDigest +
        " · precision=" + NodeText(q.Precision);

    public static string QuantityParseText(NumberQuantityView q, bool displayEqual, bool sameId) =>
        "round-trip display_equal=" + CapitalBool(displayEqual) + " · value=" + q.Value + " · unit=" + q.Unit +
        " · precision=" + NodeText(q.Precision) + " · id=" + q.Id +
        CoreUxText.Get("UxCode_Number_QuantitySameSummaryLabel") + CapitalBool(sameId) + " · value_digest=" + q.ValueDigest +
        " · display_digest=" + q.DisplayDigest;
}
