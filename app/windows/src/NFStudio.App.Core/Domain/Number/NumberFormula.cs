using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Number;

/// <summary>page 的精度控件原始值（decimals 文本 + 下拉选中项）。</summary>
public sealed record NumberPrecisionForm(string? Decimals, string? Scale, string? Rounding, bool Grouping);

/// <summary>page 的公式 builder 控件原始值；解析/校验/报错文案在 NumberFormulaBuilder 内（与旧页面逐字一致）。</summary>
public sealed record NumberFormulaForm(
    string? Op, string? Column, string? Where,
    string? SecondOp, string? SecondColumn, string? SecondWhere,
    string? TimeColumn, string? Grain, string? Offset, bool UniquePeriod,
    NumberPrecisionForm Precision, string? RoundDecimals, string? RoundMode);

/// <summary>A-02：typed 公式句柄。JsonObject 只在这里（App.Core）构造并交给既有 NumberService。</summary>
public sealed class NumberFormula
{
    private readonly JsonObject _document;
    internal NumberFormula(JsonObject document) { _document = document; }
    internal JsonObject Document => _document;
}

/// <summary>A-02：结构化 builder（op 白名单 + 列 + where + 第二子表达式/期间 + 精度）→ 受限 AST。</summary>
public static class NumberFormulaBuilder
{
    private static readonly JsonSerializerOptions Options = new()
    {
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public static NumberFormula Build(NumberFormulaForm form)
    {
        var op = form.Op ?? "";
        var col = (form.Column ?? "").Trim();
        var where = ParseWhere(form.Where, "where");
        var secondWhere = ParseWhere(form.SecondWhere, CoreUxText.Get("UxCode_Number_FormulaWhereSecondLabel"));
        var precision = BuildPrecision(form.Precision);
        return op switch
        {
            "sum" or "avg" or "min" or "max" => BuildAggregate(op, col, where, precision),
            "count" => BuildCount(col, where, precision),
            "ratio" => BuildRatio(form, col, where, secondWhere, precision),
            "percent" or "round" => BuildScaled(op, form, col, where, precision),
            "growth" => BuildGrowth(form, col, where, secondWhere, precision),
            "yoy" => BuildYoy(form, col, where, precision),
            _ => throw new FormatException(CoreUxText.Format("UxCode_Number_FormulaUnknownOpFormat", op)),
        };
    }

    private static NumberFormula BuildAggregate(string op, string col, JsonElement? where, PrecisionDocument precision)
    {
        if (col.Length == 0) throw new FormatException(CoreUxText.Format("UxCode_Number_FormulaNeedsColumnFormat", op));
        return Formula(new FormulaDocument { Op = op, Column = col, Where = WhereOf(where), Precision = precision });
    }

    private static NumberFormula BuildCount(string col, JsonElement? where, PrecisionDocument precision) =>
        Formula(new FormulaDocument { Op = "count", Column = col.Length == 0 ? null : col, Where = WhereOf(where), Precision = precision });

    private static NumberFormula BuildRatio(NumberFormulaForm form, string col, JsonElement? where, JsonElement? secondWhere, PrecisionDocument precision)
    {
        var subOp = form.SecondOp ?? "";
        var denCol = (form.SecondColumn ?? "").Trim();
        if (col.Length == 0 || denCol.Length == 0) throw new FormatException(CoreUxText.Get("UxCode_Number_FormulaRatioNeedsColumns"));
        return Formula(new FormulaDocument
        {
            Op = "ratio",
            Numerator = Agg(subOp, col, where),
            Denominator = Agg(subOp, denCol, secondWhere),
            Precision = precision,
        });
    }

    private static NumberFormula BuildScaled(string op, NumberFormulaForm form, string col, JsonElement? where, PrecisionDocument precision)
    {
        if (col.Length == 0) throw new FormatException(CoreUxText.Format("UxCode_Number_FormulaScaledNeedsColumnFormat", op));
        var doc = new FormulaDocument { Op = op, Value = Agg(form.SecondOp ?? "", col, where), Precision = precision };
        if (op == "round")
        {
            doc.Decimals = IntOf(form.RoundDecimals, 2);
            doc.Mode = form.RoundMode ?? "";
        }
        return Formula(doc);
    }

    private static NumberFormula BuildGrowth(NumberFormulaForm form, string col, JsonElement? where, JsonElement? secondWhere, PrecisionDocument precision)
    {
        var subOp = form.SecondOp ?? "";
        var prevCol = (form.SecondColumn ?? "").Trim();
        if (col.Length == 0 || prevCol.Length == 0) throw new FormatException(CoreUxText.Get("UxCode_Number_FormulaGrowthNeedsColumns"));
        return Formula(new FormulaDocument
        {
            Op = "growth",
            Value = Agg(subOp, col, where),
            Previous = Agg(subOp, prevCol, secondWhere),
            Precision = precision,
        });
    }

    private static NumberFormula BuildYoy(NumberFormulaForm form, string col, JsonElement? where, PrecisionDocument precision)
    {
        if (col.Length == 0) throw new FormatException(CoreUxText.Get("UxCode_Number_FormulaYoyNeedsColumn"));
        var tc = (form.TimeColumn ?? "").Trim();
        if (tc.Length == 0) throw new FormatException(CoreUxText.Get("UxCode_Number_FormulaYoyNeedsTimeColumn"));
        return Formula(new FormulaDocument
        {
            Op = "yoy",
            Metric = Agg(form.SecondOp ?? "", col, null),
            TimeColumn = tc,
            Grain = form.Grain ?? "",
            Offset = Math.Max(1, IntOf(form.Offset, 1)),
            Precision = precision,
            Where = WhereOf(where),
            RequireUniquePeriod = form.UniquePeriod ? true : null,
        });
    }

    private static NumberFormula Formula(FormulaDocument doc) =>
        new((JsonSerializer.SerializeToNode(doc, Options) as JsonObject) ?? new JsonObject());

    private static PrecisionDocument BuildPrecision(NumberPrecisionForm form) => new()
    {
        Decimals = IntOf(form.Decimals, 1),
        Scale = form.Scale ?? "",
        Rounding = form.Rounding ?? "",
        Grouping = form.Grouping,
    };

    private static int IntOf(string? s, int fallback) =>
        int.TryParse((s ?? "").Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) ? v : fallback;

    private static AggregateDocument Agg(string op, string? column, JsonElement? where) => new()
    {
        Op = op,
        Column = string.IsNullOrWhiteSpace(column) ? null : (column ?? "").Trim(),
        Where = WhereOf(where),
    };

    private static JsonElement? WhereOf(JsonElement? where) =>
        where is { ValueKind: JsonValueKind.Object } w && w.EnumerateObject().Any() ? w : null;

    private static JsonElement? ParseWhere(string? text, string label)
    {
        var t = (text ?? "").Trim();
        if (t.Length == 0) return null;
        try
        {
            using var doc = JsonDocument.Parse(t);
            if (doc.RootElement.ValueKind == JsonValueKind.Object) return doc.RootElement.Clone();
        }
        catch (JsonException ex)
        {
            System.Diagnostics.Debug.WriteLine("NumberPage.ParseWhere: " + ex.Message);
        }
        throw new FormatException(CoreUxText.Format("UxCode_Number_FormulaWhereInvalidFormat", label));
    }

    private sealed class PrecisionDocument
    {
        [JsonPropertyName("decimals")] public int Decimals { get; init; }
        [JsonPropertyName("scale")] public string Scale { get; init; } = "";
        [JsonPropertyName("rounding")] public string Rounding { get; init; } = "";
        [JsonPropertyName("grouping")] public bool Grouping { get; init; }
    }

    private sealed class AggregateDocument
    {
        [JsonPropertyName("op")] public string Op { get; init; } = "";
        [JsonPropertyName("column")] public string? Column { get; init; }
        [JsonPropertyName("where")] public JsonElement? Where { get; init; }
    }

    /// <summary>AST 的序列化形状：字段名与核心 nf-computed-number/1 formula 契约一致，空字段不写出。</summary>
    private sealed class FormulaDocument
    {
        [JsonPropertyName("op")] public string Op { get; init; } = "";
        [JsonPropertyName("column")] public string? Column { get; init; }
        [JsonPropertyName("where")] public JsonElement? Where { get; init; }
        [JsonPropertyName("precision")] public PrecisionDocument Precision { get; init; } = new();
        [JsonPropertyName("numerator")] public AggregateDocument? Numerator { get; init; }
        [JsonPropertyName("denominator")] public AggregateDocument? Denominator { get; init; }
        [JsonPropertyName("value")] public AggregateDocument? Value { get; init; }
        [JsonPropertyName("previous")] public AggregateDocument? Previous { get; init; }
        [JsonPropertyName("metric")] public AggregateDocument? Metric { get; init; }
        [JsonPropertyName("time_column")] public string? TimeColumn { get; init; }
        [JsonPropertyName("grain")] public string? Grain { get; init; }
        [JsonPropertyName("offset")] public int? Offset { get; init; }
        [JsonPropertyName("require_unique_period")] public bool? RequireUniquePeriod { get; init; }
        [JsonPropertyName("decimals")] public int? Decimals { get; set; }
        [JsonPropertyName("mode")] public string? Mode { get; set; }
    }
}
