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
            ? $"现有 {sections.Count} 节，目标 {count} 节：先补 {count - sections.Count} 个章节，再按预算写作。"
            : $"现有 {sections.Count} 节，目标 {count} 节：按 {words} 字均分，末节吸收余数。";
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
        if (lengths.Count == 0) return new RhythmReport(0, 0, 0, 0, new[] { "没有章节" });
        var mean = lengths.Average();
        var variance = lengths.Select(x => Math.Pow(x - mean, 2)).Average();
        var score = (int)Math.Clamp(100 - Math.Sqrt(variance) / Math.Max(1, mean) * 50, 0, 100);
        var reasons = new List<string> { $"均值 {mean:0} 字，标准差 {Math.Sqrt(variance):0}" };
        if (lengths.Any(x => x < mean * 0.5)) reasons.Add("有过短章节");
        if (lengths.Any(x => x > mean * 2)) reasons.Add("有过长章节");
        if (reasons.Count == 1) reasons.Add("章节长度较均衡");
        return new RhythmReport(lengths.Count, mean, variance, score, reasons);
    }
}
