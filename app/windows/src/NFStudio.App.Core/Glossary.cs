namespace NFStudio.App.Core;

public sealed class Glossary
{
    public IReadOnlyList<(string Term, string Target)> Parse(string text) =>
        text.Split('\n', StringSplitOptions.RemoveEmptyEntries)
            .Select(line => line.Split('=', 2))
            .Where(parts => parts.Length == 2 && parts[0].Trim().Length > 0)
            .Select(parts => (parts[0].Trim(), parts[1].Trim()))
            .ToList();

    public string Prompt(string glossaryText)
    {
        var entries = Parse(glossaryText);
        return entries.Count == 0 ? "" : "\n术语表（必须遵守）：\n" + string.Join("\n", entries.Select(e => e.Item1 + " = " + e.Item2));
    }
}
