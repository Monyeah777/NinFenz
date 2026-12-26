namespace NFStudio.App.Core;

public sealed record OutlinePlan(int TargetSections, int TargetWords, IReadOnlyList<int> Budgets, string Rationale);
public sealed record ArgumentEdge(string From, string To, string Kind);
public sealed record RhythmReport(int Sections, double Mean, double Variance, int Score, IReadOnlyList<string> Reasons);

/// <summary>可解释的大纲约束/论证/节奏分析；不调用 AI。</summary>
public sealed class OutlineSolver
{
    public OutlinePlan Solve(string markdown, int targetSections, int targetWords)
    {
        var sections = new OutlineService().Sections(markdown);
        var count = Math.Max(1, targetSections);
        var words = Math.Max(count * 100, targetWords);
        var baseBudget = words / count;
        var budgets = Enumerable.Repeat(baseBudget, count).ToList();
        budgets[^1] += words - baseBudget * count;
        var rationale = sections.Count < count
            ? CoreUxText.Format("UxCode_Outline_SolveAddSectionsFormat", sections.Count, count, count - sections.Count)
            : CoreUxText.Format("UxCode_Outline_SolveDistributeFormat", sections.Count, count, words);
        return new OutlinePlan(count, words, budgets, rationale);
    }

    public IReadOnlyList<ArgumentEdge> Graph(string markdown)
    {
        var headings = new OutlineService().Headings(markdown);
        return headings.Skip(1).Select((h, i) => new ArgumentEdge(headings[i], h, "next")).ToList();
    }

    public RhythmReport Rhythm(string markdown)
    {
        var ranges = new OutlineService().Sections(markdown);
        var lengths = ranges.Select(r => markdown[r.Start..r.End].Count(char.IsLetterOrDigit)).Select(x => (double)x).ToList();
        if (lengths.Count == 0) return new RhythmReport(0, 0, 0, 0, new[] { CoreUxText.Get("UxCode_Outline_NoSections") });
        var mean = lengths.Average();
        var variance = lengths.Select(x => Math.Pow(x - mean, 2)).Average();
        var score = (int)Math.Clamp(100 - Math.Sqrt(variance) / Math.Max(1, mean) * 50, 0, 100);
        var reasons = new List<string> { CoreUxText.Format("UxCode_Outline_MeanStdFormat", mean, Math.Sqrt(variance)) };
        if (lengths.Any(x => x < mean * 0.5)) reasons.Add(CoreUxText.Get("UxCode_Outline_TooShort"));
        if (lengths.Any(x => x > mean * 2)) reasons.Add(CoreUxText.Get("UxCode_Outline_TooLong"));
        if (reasons.Count == 1) reasons.Add(CoreUxText.Get("UxCode_Outline_Balanced"));
        return new RhythmReport(lengths.Count, mean, variance, score, reasons);
    }
}
