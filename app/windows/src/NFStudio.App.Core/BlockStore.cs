namespace NFStudio.App.Core;

public sealed record BlockCounts(int Headings, int Lists, int Paragraphs);

/// <summary>Markdown 块的只读分类；不是富块编辑器。</summary>
public sealed class BlockStore
{
    public BlockCounts Count(string markdown)
    {
        var headings = 0;
        var lists = 0;
        var paragraphs = 0;
        var inParagraph = false;
        foreach (var line in markdown.Split('\n'))
        {
            var text = line.Trim();
            if (text.Length == 0) { inParagraph = false; continue; }
            if (text.StartsWith("#")) headings++;
            else if (text.StartsWith("- ") || text.StartsWith("* ")) lists++;
            else if (!inParagraph) { paragraphs++; inParagraph = true; }
        }
        return new BlockCounts(headings, lists, paragraphs);
    }
}
