namespace NFStudio.App.Core;

public static class CommandHistory
{
    private static readonly List<string> Items = new();
    public static IReadOnlyList<string> Recent(int take = 5) => Items.Take(take).ToList();
    public static void Record(string id)
    {
        Items.Remove(id);
        Items.Insert(0, id);
        if (Items.Count > 20) Items.RemoveRange(20, Items.Count - 20);
    }
}

public static class CommandNl
{
    private static readonly (string Phrase, string Id)[] Phrases =
    {
        ("导入", "capture.import"), ("import", "capture.import"),
        ("编辑", "author.editor"), ("editor", "author.editor"),
        ("阅读", "author.reader"), ("reader", "author.reader"),
        ("导出", "assemble.export"), ("export", "assemble.export"),
        ("搜索", "library.search"), ("search", "library.search"),
        ("设置", "system.settings"), ("settings", "system.settings"),
        ("批量", "automate.batch"), ("batch", "automate.batch")
    };

    public static string? Resolve(string query)
    {
        var text = query.Trim().ToLowerInvariant();
        if (text.Length == 0) return null;
        foreach (var (phrase, id) in Phrases)
            if (text.Contains(phrase, StringComparison.Ordinal)) return id;
        return null;
    }
}
