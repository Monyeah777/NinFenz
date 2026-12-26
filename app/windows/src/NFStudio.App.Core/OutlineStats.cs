namespace NFStudio.App.Core;

public sealed record OutlineStats(int Sections, int Words, int Shortest, int Longest)
{
    public double Balance => Longest == 0 ? 0 : (double)Shortest / Longest;
}

public sealed class OutlineAnalyzer
{
    public OutlineStats Analyze(string markdown, OutlineService? service = null)
    {
        service ??= new OutlineService();
        var ranges = service.Sections(markdown);
        var lengths = ranges.Select(r => markdown[r.Start..r.End].Count(char.IsLetterOrDigit)).ToList();
        return new OutlineStats(lengths.Count, lengths.Sum(), lengths.Count == 0 ? 0 : lengths.Min(), lengths.Count == 0 ? 0 : lengths.Max());
    }

    public string Generate(string title, string material, string template)
    {
        var t = string.IsNullOrWhiteSpace(title) ? CoreUxText.Get("UxCode_Outline_DefaultSectionTitle") : title.Trim();
        var body = material.Trim();
        var text = template switch
        {
            "argument" => CoreUxText.Format("UxCode_Outline_ArgumentTemplate", t, body),
            "steps" => $"## {t}\n\n1. {body}\n2. \n3. \n",
            _ => $"## {t}\n\n{body}\n"
        };
        return text;
    }

    public string AddGenerated(string markdown, string title, string material, string template) =>
        markdown.TrimEnd() + "\n\n" + Generate(title, material, template);
}
