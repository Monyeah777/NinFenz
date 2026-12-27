using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record TextValidationReport(int Score, IReadOnlyList<string> Issues, IReadOnlyList<string> Stats);

/// <summary>本机文本可读性/重复/术语/风格/覆盖检查；不调用 LLM。</summary>
public sealed class TextValidationService
{
    public TextValidationReport Analyze(string markdown)
    {
        var text = markdown.Replace("\r\n", "\n");
        var sentences = Regex.Split(text, @"(?<=[。！？.!?])\s+").Where(s => s.Trim().Length > 0).ToList();
        var avg = sentences.Count == 0 ? 0 : sentences.Average(s => s.Length);
        var longSentences = sentences.Count(s => s.Length > 80);
        var headings = text.Split('\n').Count(l => l.TrimStart().StartsWith("#"));
        var words = Regex.Matches(text, @"[\p{L}\p{N}]+").Select(m => m.Value.ToLowerInvariant()).ToList();
        var repeated = words.GroupBy(w => w).Where(g => g.Key.Length > 1 && g.Count() > 3).OrderByDescending(g => g.Count()).Take(5).Select(g => g.Key).ToList();
        var issues = new List<string>();
        if (longSentences > 0) issues.Add(longSentences + CoreUxText.Get("UxCode_CoreB_TextValidation_001"));
        if (repeated.Count > 0) issues.Add(CoreUxText.Get("UxCode_CoreB_TextValidation_002") + string.Join(CoreUxText.Get("UxCode_CoreB_TextValidation_009"), repeated));
        if (headings == 0) issues.Add(CoreUxText.Get("UxCode_CoreB_TextValidation_003"));
        if (text.Contains("  ")) issues.Add(CoreUxText.Get("UxCode_CoreB_TextValidation_004"));
        var score = Math.Clamp(100 - longSentences * 5 - repeated.Count * 3 - (headings == 0 ? 20 : 0), 0, 100);
        return new TextValidationReport(score, issues, new[]
        {
            CoreUxText.Get("UxCode_CoreB_TextValidation_005") + sentences.Count,
            CoreUxText.Get("UxCode_CoreB_TextValidation_006") + avg.ToString("0.0"),
            CoreUxText.Get("UxCode_CoreB_TextValidation_007") + headings,
            CoreUxText.Get("UxCode_CoreB_TextValidation_008") + words.Count
        });
    }

    public string Fix(string markdown)
    {
        var text = markdown.Replace("\r\n", "\n");
        text = Regex.Replace(text, @"[ \t]{2,}", " ");
        text = Regex.Replace(text, @"\n{3,}", "\n\n");
        return text.TrimEnd() + "\n";
    }
}
