namespace NFStudio.App.Core;

public sealed class MarkdownBlocks
{
    public string Insert(string markdown, string kind, string text = "")
    {
        var body = text.Trim();
        var block = kind switch
        {
            "h1" => "# " + (body.Length == 0 ? "标题" : body),
            "h2" => "## " + (body.Length == 0 ? "标题" : body),
            "list" => "- " + (body.Length == 0 ? "条目" : body),
            "quote" => "> " + (body.Length == 0 ? "引用" : body),
            "code" => "```\n" + (body.Length == 0 ? "code" : body) + "\n```",
            _ => body
        };
        return markdown.TrimEnd() + "\n\n" + block + "\n";
    }
}
