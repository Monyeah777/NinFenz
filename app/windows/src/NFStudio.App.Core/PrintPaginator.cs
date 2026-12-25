namespace NFStudio.App.Core;

/// <summary>打印分页的纯函数：按行与字符上限切页，避免把整篇塞进一页。</summary>
public static class PrintPaginator
{
    public const int DefaultMaxChars = 1800;
    public const int DefaultMaxLines = 45;

    /// <summary>A-04：打印任务标题——原 OnPrint 的 "NF Studio" 空白回退，抽出以便 App.Core.Tests 覆盖。</summary>
    public static string TaskTitle(string? docTitle) => string.IsNullOrWhiteSpace(docTitle) ? "NF Studio" : docTitle;

    public static IReadOnlyList<string> Paginate(string text, int maxChars = DefaultMaxChars, int maxLines = DefaultMaxLines)
    {
        if (string.IsNullOrEmpty(text)) return Array.Empty<string>();
        if (maxChars <= 0) maxChars = DefaultMaxChars;
        if (maxLines <= 0) maxLines = DefaultMaxLines;

        var pages = new List<string>();
        var current = new List<string>();
        var used = 0;
        foreach (var raw in text.Replace("\r\n", "\n").Split('\n'))
        {
            var line = raw;
            while (line.Length > maxChars)
            {
                var take = line[..maxChars];
                if (current.Count > 0 || used > 0) { pages.Add(string.Join("\n", current)); current.Clear(); used = 0; }
                pages.Add(take);
                line = line[maxChars..];
            }
            if (current.Count >= maxLines || used + line.Length + 1 > maxChars)
            {
                if (current.Count > 0) { pages.Add(string.Join("\n", current)); current.Clear(); used = 0; }
            }
            current.Add(line);
            used += line.Length + 1;
        }
        if (current.Count > 0) pages.Add(string.Join("\n", current));
        return pages;
    }
}
