namespace NFStudio.App.Core;

public sealed record BilingualPair(int Index, string Source, string Target);
public sealed record BilingualReport(IReadOnlyList<BilingualPair> Pairs, IReadOnlyList<string> GlossaryIssues, double StyleDelta);

/// <summary>段落对齐/术语约束检查/风格偏差；不调用外部服务。</summary>
public sealed class BilingualAligner
{
    public BilingualReport Analyze(string source, string target, string glossary)
    {
        var src = BatchTranslationService.SplitSections(source);
        var tgt = BatchTranslationService.SplitSections(target);
        var pairs = Enumerable.Range(0, Math.Min(src.Count, tgt.Count)).Select(i => new BilingualPair(i, src[i], tgt[i])).ToList();
        var terms = new Glossary().Parse(glossary);
        var issues = new List<string>();
        foreach (var (term, expected) in terms)
            if (source.Contains(term, StringComparison.Ordinal) && !target.Contains(expected, StringComparison.Ordinal))
                issues.Add(CoreUxText.Format("UxCode_Translate_GlossaryTermMissingFormat", term, expected));
        var sourceAvg = AverageSentence(source);
        var targetAvg = AverageSentence(target);
        var delta = sourceAvg == 0 ? 0 : Math.Abs(targetAvg - sourceAvg) / sourceAvg;
        return new BilingualReport(pairs, issues, delta);
    }

    private static double AverageSentence(string text)
    {
        var sentences = text.Split(new[] { '。', '！', '？', '.', '!', '?' }, StringSplitOptions.RemoveEmptyEntries)
            .Where(s => s.Trim().Length > 0).ToList();
        return sentences.Count == 0 ? 0 : sentences.Average(s => s.Length);
    }
}
