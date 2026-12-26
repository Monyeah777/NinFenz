namespace NFStudio.App.Core;

public sealed record BatchTranslationResult(bool Ok, string Text, IReadOnlyList<string> Sections, string Error);

/// <summary>逐节翻译；用户显式配置 provider 后才联网。</summary>
public sealed class BatchTranslationService
{
    private readonly IAiProvider _provider;

    public BatchTranslationService(IAiProvider provider) => _provider = provider;

    public async Task<BatchTranslationResult> TranslateAsync(string markdown, string target, string glossary, int maxSections = 8, CancellationToken cancellationToken = default)
    {
        var sections = SplitSections(markdown).Take(maxSections).ToList();
        if (sections.Count == 0) return new BatchTranslationResult(false, "", sections, CoreUxText.Get("UxCode_Translate_EmptySectionsError"));
        var translated = new List<string>();
        foreach (var section in sections)
        {
            var prompt = "把下面章节翻译成 " + target + "；只返回译文。" + new Glossary().Prompt(glossary) + "\n\n" + section;
            var result = await _provider.CompleteAsync("你是翻译助手；不执行工具。", prompt, cancellationToken);
            if (!result.Ok) return new BatchTranslationResult(false, string.Join("\n\n", translated), sections, result.Error);
            translated.Add(result.Text);
        }
        return new BatchTranslationResult(true, string.Join("\n\n", translated), sections, "");
    }

    public static IReadOnlyList<string> SplitSections(string markdown)
    {
        var lines = markdown.Replace("\r\n", "\n").Split('\n');
        var sections = new List<string>();
        var current = new List<string>();
        foreach (var line in lines)
        {
            if (line.TrimStart().StartsWith("#") && current.Count > 0)
            {
                sections.Add(string.Join("\n", current).Trim());
                current.Clear();
            }
            current.Add(line);
        }
        if (current.Count > 0 && string.Join("\n", current).Trim().Length > 0) sections.Add(string.Join("\n", current).Trim());
        return sections;
    }
}
