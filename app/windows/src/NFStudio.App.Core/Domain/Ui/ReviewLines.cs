using System.Text.Json;

namespace NFStudio.App.Core.Domain.Ui;

/// <summary>Read-only projection of the displayed text. Never used to validate or write source data.</summary>
public sealed record ReviewLine(int Index, int Offset, string Path, string Value)
{
    public override string ToString()
    {
        var sample = Value.Length > 144 ? Value[..144] + "…" : Value;
        return (Path.Length > 0 ? Path : (Index + 1).ToString()) + "   " + sample;
    }
}

public sealed record ReviewCounts(int Same, int OldOnly, int NewOnly, int Ambiguous);

public static class ReviewLines
{
    public const int Limit = 2000;

    public static IReadOnlyList<ReviewLine> Read(string text, bool fields = false)
    {
        var rows = new List<ReviewLine>();
        if (fields && text.Length <= 512000 && text.TrimStart().FirstOrDefault() is '{' or '[')
        {
            try
            {
                using var doc = JsonDocument.Parse(text);
                Expand(doc.RootElement, "", rows);
                return rows;
            }
            catch (JsonException) { rows.Clear(); }
        }
        for (var start = 0; start < text.Length && rows.Count < Limit;)
        {
            int end = text.AsSpan(start).IndexOfAny('\n', '\r');
            end = end < 0 ? text.Length : start + end;
            rows.Add(new ReviewLine(rows.Count, start, "", text[start..end]));
            start = end + 1;
            if (start < text.Length && text[end] == '\r' && text[start] == '\n') start++;
        }
        return rows;
    }

    private static void Expand(JsonElement element, string path, List<ReviewLine> rows)
    {
        var before = rows.Count;
        if (element.ValueKind == JsonValueKind.Object)
            foreach (var pair in element.EnumerateObject())
            {
                if (rows.Count >= Limit) break;
                var key = pair.Name.Replace("~", "~0").Replace("/", "~1");
                Expand(pair.Value, path + "/" + key, rows);
            }
        if (element.ValueKind == JsonValueKind.Array)
        {
            int i = 0;
            foreach (var item in element.EnumerateArray())
            {
                if (rows.Count >= Limit) break;
                Expand(item, path + "/" + i++, rows);
            }
        }
        if (rows.Count == before && before < Limit)
            rows.Add(new ReviewLine(before, -1, path, element.GetRawText()));
    }

    public static ReviewCounts Compare(IReadOnlyList<ReviewLine> before, IReadOnlyList<ReviewLine> after)
    {
        var old = before.GroupBy(r => (r.Path, r.Value)).ToDictionary(g => g.Key, g => g.Count());
        var current = after.GroupBy(r => (r.Path, r.Value)).ToDictionary(g => g.Key, g => g.Count());
        int same = 0, removed = 0, added = 0, ambiguous = 0;
        foreach (var key in old.Keys.Union(current.Keys))
        {
            int a = old.GetValueOrDefault(key), b = current.GetValueOrDefault(key);
            if (a > 1 || b > 1) ambiguous++;
            else if (a == b) same++;
            else if (a > b) removed++;
            else added++;
        }
        return new ReviewCounts(same, removed, added, ambiguous);
    }

    public static int Locate(IReadOnlyList<ReviewLine> rows, ReviewLine original)
    {
        int found = -1;
        foreach (var row in rows)
        {
            if (row.Path != original.Path || row.Value != original.Value) continue;
            if (found >= 0) return -1;
            found = row.Index;
        }
        return found;
    }
}
