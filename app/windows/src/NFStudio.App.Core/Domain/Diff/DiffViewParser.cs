using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Diff;

/// <summary>A-02：DiffService 的 CoreResponse → typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧的通用 Err 文案；
/// 字段级读取与旧页面的 S / as 对象 / is 数组 容错语义一致。</summary>
public static partial class DiffViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        var raw = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(raw)) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return null;
            return parse(doc.RootElement);
        }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    public static DiffReport? Report(CoreResponse response) => Read(response, ParseReport);

    private static DiffReport ParseReport(JsonElement rep)
    {
        DiffSummary? summary = DiffRead.Object(rep, "summary") is { } sm ? ParseSummary(sm) : null;
        DiffInputs? inputs = DiffRead.Object(rep, "inputs") is { } inp ? ParseInputs(inp) : null;
        DiffAlign? align = DiffRead.Object(rep, "align") is { } al ? ParseAlign(al) : null;
        var changeArray = DiffRead.Array(rep, "changes");
        var changes = new List<DiffChange>();
        foreach (var c in changeArray)
            if (c.ValueKind == JsonValueKind.Object) changes.Add(ParseChange(c));
        var firstId = "";
        if (changeArray.Count > 0 && changeArray[0].ValueKind == JsonValueKind.Object)
            firstId = DiffText.Str(changeArray[0], "id");
        return new DiffReport
        {
            Id = DiffText.Str(rep, "id"),
            ReportDigest = DiffText.Str(rep, "report_digest"),
            CreatedAt = DiffText.Str(rep, "created_at"),
            Summary = summary,
            Inputs = inputs,
            Align = align,
            Changes = changes,
            HasChangeEntries = changeArray.Count > 0,
            FirstChangeId = firstId,
            RawJson = rep.GetRawText(),
        };
    }

    private static DiffSummary ParseSummary(JsonElement sm)
    {
        var ls = DiffRead.Object(sm, "line_stats");
        return new DiffSummary
        {
            Changed = DiffText.Str(sm, "changed"),
            Added = DiffText.Str(sm, "added"),
            Removed = DiffText.Str(sm, "removed"),
            Identical = DiffText.Str(sm, "identical"),
            TotalChanges = DiffText.Str(sm, "total_changes"),
            LineStatsAdded = ls is { } l ? DiffText.Str(l, "added") : "",
            LineStatsRemoved = ls is { } l2 ? DiffText.Str(l2, "removed") : "",
            LineStatsEqual = ls is { } l3 ? DiffText.Str(l3, "equal") : "",
            UnitsFrom = DiffText.Str(sm, "units_from"),
            UnitsTo = DiffText.Str(sm, "units_to"),
            FirstChange = DiffText.Str(sm, "first_change"),
        };
    }

    private static DiffInputs ParseInputs(JsonElement inp) => new()
    {
        From = DiffRead.Object(inp, "from") is { } f ? ParseInputSide(f) : null,
        To = DiffRead.Object(inp, "to") is { } t ? ParseInputSide(t) : null,
    };

    private static DiffInputSide ParseInputSide(JsonElement side) => new()
    {
        Kind = DiffText.Str(side, "kind"),
        Ref = DiffText.Str(side, "ref"),
        Form = DiffText.Str(side, "form"),
        Units = DiffText.Str(side, "units"),
        Digest = DiffText.Str(side, "digest"),
    };

    private static DiffAlign ParseAlign(JsonElement al) => new()
    {
        Strategy = DiffText.Str(al, "strategy"),
        Key = DiffText.Str(al, "key"),
        Note = DiffText.Str(al, "note"),
    };

    private static DiffChange ParseChange(JsonElement c) => new()
    {
        Id = DiffText.Str(c, "id"),
        Kind = DiffText.Str(c, "kind"),
        Path = DiffText.Str(c, "path"),
        State = DiffText.Str(c, "state"),
        Before = DiffRead.Object(c, "before") is { } b ? ParseSide(b) : null,
        After = DiffRead.Object(c, "after") is { } a ? ParseSide(a) : null,
        LineDiff = DiffRead.Object(c, "line_diff") is { } ld ? ParseLineDiff(ld) : null,
    };

    private static DiffSide ParseSide(JsonElement s)
    {
        var refs = new List<DiffSourceRef>();
        foreach (var r in DiffRead.Array(s, "source_refs"))
        {
            if (r.ValueKind != JsonValueKind.Object) continue;
            refs.Add(new DiffSourceRef
            {
                Kind = DiffText.Str(r, "kind"),
                Ref = DiffText.Str(r, "ref"),
                Path = DiffText.Str(r, "path"),
                Locator = DiffText.Str(r, "locator"),
            });
        }
        return new DiffSide
        {
            Digest = DiffText.Str(s, "digest"),
            Key = DiffText.Str(s, "key"),
            Ordinal = DiffText.Str(s, "ordinal"),
            Text = DiffText.Str(s, "text"),
            SourceRefs = refs,
        };
    }

    private static DiffLineDiff ParseLineDiff(JsonElement ld)
    {
        DiffLineStats? stats = DiffRead.Object(ld, "stats") is { } st
            ? new DiffLineStats { Added = DiffText.Str(st, "added"), Removed = DiffText.Str(st, "removed") }
            : null;
        var hunks = new List<DiffHunk>();
        foreach (var h in DiffRead.Array(ld, "hunks"))
        {
            if (h.ValueKind != JsonValueKind.Object) continue;
            hunks.Add(ParseHunk(h));
        }
        return new DiffLineDiff
        {
            Algorithm = DiffText.Str(ld, "algorithm"),
            Exact = DiffText.Str(ld, "exact"),
            Context = DiffText.Str(ld, "context"),
            StatsText = DiffText.Str(ld, "stats"),
            Stats = stats,
            Hunks = hunks,
        };
    }

    private static DiffHunk ParseHunk(JsonElement h)
    {
        var lines = new List<DiffLine>();
        foreach (var ln in DiffRead.Array(h, "lines"))
        {
            if (ln.ValueKind != JsonValueKind.Object) continue;
            lines.Add(new DiffLine { Op = DiffText.Str(ln, "op"), Text = DiffText.Str(ln, "text") });
        }
        return new DiffHunk
        {
            AStart = DiffText.Str(h, "a_start"),
            ACount = DiffText.Str(h, "a_count"),
            BStart = DiffText.Str(h, "b_start"),
            BCount = DiffText.Str(h, "b_count"),
            Lines = lines,
        };
    }
}
