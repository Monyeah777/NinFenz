namespace NFStudio.App.Core;

public sealed class OutlineService
{
    public string AddSection(string markdown, string title)
    {
        var t = title.Trim();
        if (t.Length == 0) t = CoreUxText.Get("UxCode_Outline_DefaultSectionTitle");
        return markdown.TrimEnd() + "\n\n## " + t + "\n\n";
    }

    public string DeleteSection(string markdown, int index)
    {
        var sections = Sections(markdown);
        if (index < 0 || index >= sections.Count) return markdown;
        var (start, end) = sections[index];
        return (markdown[..start] + markdown[end..]).TrimEnd() + "\n";
    }

    public string MoveSection(string markdown, int index, int delta)
    {
        var sections = Sections(markdown);
        var target = index + delta;
        if (index < 0 || index >= sections.Count || target < 0 || target >= sections.Count) return markdown;
        var list = sections.Select(s => markdown[s.Start..s.End]).ToList();
        (list[index], list[target]) = (list[target], list[index]);
        return string.Join("\n", list).TrimEnd() + "\n";
    }

    public string MergeWithNext(string markdown, int index)
    {
        var sections = Sections(markdown);
        if (index < 0 || index + 1 >= sections.Count) return markdown;
        var first = sections[index];
        var second = sections[index + 1];
        var body = markdown[first.Start..first.End].TrimEnd() + "\n" + markdown[second.Start..second.End];
        return (markdown[..first.Start] + body + markdown[second.End..]).TrimEnd() + "\n";
    }

    public string Reorder(string markdown, IReadOnlyList<string> order)
    {
        var sections = Sections(markdown).Select(s => markdown[s.Start..s.End]).ToList();
        var titles = sections.Select(s => s.Split('\n')[0].Trim()).ToList();
        var used = new HashSet<int>();
        var output = new List<string>();
        foreach (var title in order)
        {
            var index = titles.FindIndex(t => t == title.Trim());
            if (index >= 0 && used.Add(index)) output.Add(sections[index]);
        }
        for (var i = 0; i < sections.Count; i++) if (!used.Contains(i)) output.Add(sections[i]);
        return string.Join("\n", output).TrimEnd() + "\n";
    }

    public IReadOnlyList<string> Headings(string markdown) =>
        markdown.Split('\n').Where(l => l.TrimStart().StartsWith("#")).Select(l => l.Trim()).ToList();

    public IReadOnlyList<(int Start, int End)> Sections(string markdown)
    {
        var lines = markdown.Replace("\r\n", "\n").Split('\n');
        var offsets = new List<int> { 0 };
        for (var i = 0; i < lines.Length - 1; i++) offsets.Add(offsets[i] + lines[i].Length + 1);
        var starts = lines.Select((line, i) => (line, i)).Where(x => x.line.TrimStart().StartsWith("#")).Select(x => offsets[x.i]).ToList();
        var result = new List<(int, int)>();
        for (var i = 0; i < starts.Count; i++)
            result.Add((starts[i], i + 1 < starts.Count ? starts[i + 1] : markdown.Length));
        return result;
    }
}
