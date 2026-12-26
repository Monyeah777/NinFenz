using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record StyleReport(string Fingerprint, IReadOnlyList<string> Terms, IReadOnlyList<string> Stats);

/// <summary>本机风格指纹/术语一致性；LLM 评审是可选外部调用，不默认。</summary>
public sealed class StyleFingerprintService
{
    public StyleReport Analyze(string markdown)
    {
        var text = markdown.Replace("\r\n", "\n");
        var sentences = Regex.Split(text, @"(?<=[。！？.!?])\s+").Where(s => s.Trim().Length > 0).ToList();
        var avg = sentences.Count == 0 ? 0 : sentences.Average(s => s.Length);
        var firstPerson = Regex.Matches(text, "我|我们|本人").Count;
        var passive = Regex.Matches(text, "被|受到|予以").Count;
        var punctuation = Regex.Matches(text, "[，。！？；：]").Count;
        var fingerprint = $"avg={avg:0.0};first={firstPerson};passive={passive};punct={punctuation}";
        var words = Regex.Matches(text, @"[A-Za-z][A-Za-z0-9-]{1,}").Select(m => m.Value).ToList();
        var variants = words.GroupBy(w => w.ToLowerInvariant()).Where(g => g.Select(x => x).Distinct().Count() > 1).Select(g => g.Key).ToList();
        return new StyleReport(fingerprint, variants, new[]
        {
            CoreUxText.Format("UxCode_Style_FingerprintAvgFormat", avg),
            CoreUxText.Format("UxCode_Style_FingerprintFirstPersonFormat", firstPerson),
            CoreUxText.Format("UxCode_Style_FingerprintPassiveFormat", passive),
            CoreUxText.Format("UxCode_Style_FingerprintPunctuationFormat", punctuation)
        });
    }
}
