using System.Text.Json;
using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record StyleProfile(string Name, IReadOnlyList<string> Terms, IReadOnlyList<string> Banned, double AvgSentence, double FirstPersonRate, string Fingerprint);
public sealed record StyleCheck(int Score, IReadOnlyList<string> Issues);

/// <summary>风格档案/术语/禁词/一致性；跨语言迁移只提供可选 AI 入口，不默认联网。</summary>
public sealed class StyleProfileService
{
    public StyleProfile Extract(string text, string name)
    {
        var sentences = Regex.Split(text, @"(?<=[。！？.!?])\s+").Where(s => s.Trim().Length > 0).ToList();
        var avg = sentences.Count == 0 ? 0 : sentences.Average(s => s.Length);
        var first = Regex.Matches(text, "我|我们|本人").Count;
        var firstRate = text.Length == 0 ? 0 : (double)first / text.Length;
        var fingerprint = $"avg={avg:0.0};firstRate={firstRate:0.0000}";
        return new StyleProfile(name, Array.Empty<string>(), Array.Empty<string>(), avg, firstRate, fingerprint);
    }

    public StyleCheck Check(string text, StyleProfile profile)
    {
        var issues = new List<string>();
        if (text.Contains("  ")) issues.Add(CoreUxText.Get("UxCode_Style_IssueDoubleSpace"));
        var sentences = Regex.Split(text, @"(?<=[。！？.!?])\s+").Where(s => s.Trim().Length > 0).ToList();
        var avg = sentences.Count == 0 ? 0 : sentences.Average(s => s.Length);
        if (profile.AvgSentence > 0 && Math.Abs(avg - profile.AvgSentence) / profile.AvgSentence > 0.5)
            issues.Add(CoreUxText.Format("UxCode_Style_IssueSentenceLengthFormat", avg, profile.AvgSentence));
        foreach (var banned in profile.Banned)
            if (text.Contains(banned, StringComparison.Ordinal)) issues.Add(CoreUxText.Format("UxCode_Style_IssueBannedFormat", banned));
        var terms = new StyleFingerprintService().Analyze(text).Terms;
        if (terms.Count > 0) issues.Add(CoreUxText.Format("UxCode_Style_IssueTermVariantFormat", string.Join(CoreUxText.Get("UxCode_Style_TermSeparator"), terms)));
        var score = Math.Clamp(100 - issues.Count * 10, 0, 100);
        return new StyleCheck(score, issues);
    }

    public IReadOnlyList<(string Section, string Fingerprint)> Sections(string markdown)
    {
        var result = new List<(string, string)>();
        foreach (var section in BatchTranslationService.SplitSections(markdown))
        {
            var title = section.Split('\n')[0].Trim();
            result.Add((title, Extract(section, title).Fingerprint));
        }
        return result;
    }

    public Task<AiResult> TransferAsync(IAiProvider provider, string text, string targetLanguage, StyleProfile profile, CancellationToken cancellationToken = default)
    {
        var prompt = $"把文本改写为 {targetLanguage}，保持风格指纹 {profile.Fingerprint}；术语={string.Join("、", profile.Terms)}；禁词={string.Join("、", profile.Banned)}。只返回改写结果。\n\n{text}";
        return provider.CompleteAsync("你是风格迁移助手；不执行工具。", prompt, cancellationToken);
    }

    public void Save(StyleProfile profile, string root)
    {
        Directory.CreateDirectory(root);
        AtomicFile.WriteAllText(Path.Combine(root, "style-profile.json"), JsonSerializer.Serialize(profile, new JsonSerializerOptions { WriteIndented = true }));
    }
}
