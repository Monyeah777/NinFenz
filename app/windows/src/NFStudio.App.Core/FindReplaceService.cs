using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record FindOptions(string Pattern, bool UseRegex, int HeadingLevel = 0);

public sealed class FindReplaceService
{
    public IReadOnlyList<string> Matches(string text, FindOptions options)
    {
        if (string.IsNullOrEmpty(options.Pattern)) return Array.Empty<string>();
        var lines = text.Replace("\r\n", "\n").Split('\n');
        var result = new List<string>();
        foreach (var line in lines)
        {
            if (options.HeadingLevel > 0)
            {
                var trimmed = line.TrimStart();
                if (!trimmed.StartsWith(new string('#', options.HeadingLevel) + " ") && trimmed != new string('#', options.HeadingLevel))
                    continue;
            }
            bool hit;
            try
            {
                hit = options.UseRegex
                    ? Regex.IsMatch(line, options.Pattern)
                    : line.Contains(options.Pattern, StringComparison.Ordinal);
            }
            catch (ArgumentException) { return Array.Empty<string>(); }
            if (hit) result.Add(line);
        }
        return result;
    }

    public string Replace(string text, FindOptions options, string replacement)
    {
        if (string.IsNullOrEmpty(options.Pattern)) return text;
        if (options.HeadingLevel > 0)
        {
            var lines = text.Replace("\r\n", "\n").Split('\n');
            for (var i = 0; i < lines.Length; i++)
            {
                var trimmed = lines[i].TrimStart();
                if (!trimmed.StartsWith(new string('#', options.HeadingLevel) + " ")) continue;
                try
                {
                    lines[i] = options.UseRegex
                        ? Regex.Replace(lines[i], options.Pattern, replacement)
                        : lines[i].Replace(options.Pattern, replacement, StringComparison.Ordinal);
                }
                catch (ArgumentException) { return text; }
            }
            return string.Join("\n", lines);
        }
        try
        {
            return options.UseRegex
                ? Regex.Replace(text, options.Pattern, replacement)
                : text.Replace(options.Pattern, replacement, StringComparison.Ordinal);
        }
        catch (ArgumentException) { return text; }
    }

    /// <summary>V2 查询 DSL：h1/h2/h3 或 regex:模式。</summary>
    public FindOptions ParseQuery(string query)
    {
        var q = query.Trim();
        if (q.StartsWith("regex:", StringComparison.OrdinalIgnoreCase)) return new FindOptions(q[6..], true);
        if (q.Length == 2 && q[0] == 'h' && char.IsDigit(q[1])) return new FindOptions("#", false, q[1] - '0');
        return new FindOptions(q, false);
    }
}
