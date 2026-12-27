using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record FindOptions(string Pattern, bool UseRegex, int HeadingLevel = 0);

public sealed class FindReplaceService
{
    public sealed record Edit(int Index, int Start, string Before, string After)
    {
        public override string ToString() => $"{Index + 1}   {Before}   →   {After}";
    }

    public sealed record PreviewPlan(string Text, FindOptions Options, string Replacement, IReadOnlyList<Edit> Edits, string? Error)
    {
        public string Apply(string current, FindOptions options, string replacement, int? line = null)
        {
            if (Error is not null || current != Text || options != Options || replacement != Replacement)
                return current;
            var result = new System.Text.StringBuilder(current.Length);
            var start = 0;
            foreach (var edit in Edits)
            {
                if (line.HasValue && edit.Index != line) continue;
                result.Append(current, start, edit.Start - start).Append(edit.After);
                start = edit.Start + edit.Before.Length;
            }
            return result.Append(current, start, current.Length - start).ToString();
        }
    }

    public PreviewPlan Prepare(string text, FindOptions options, string replacement)
    {
        PreviewPlan Failure(string error) => new(text, options, replacement, Array.Empty<Edit>(), error);
        if (string.IsNullOrEmpty(options.Pattern)) return Failure(CoreUxText.Get("UxCode_Studio_EnterQuery"));
        try
        {
            var regex = options.UseRegex ? new Regex(options.Pattern, RegexOptions.None, TimeSpan.FromMilliseconds(150)) : null;
            var edits = new List<Edit>();
            var start = 0;
            var index = 0;
            var heading = new string('#', Math.Clamp(options.HeadingLevel, 0, 6));
            var timer = System.Diagnostics.Stopwatch.StartNew();
            while (start <= text.Length)
            {
                var end = text.AsSpan(start).IndexOfAny('\r', '\n');
                end = end < 0 ? text.Length : start + end;
                var line = text[start..end];
                var trimmed = line.TrimStart();
                if ((heading.Length == 0 || trimmed == heading || trimmed.StartsWith(heading + " ", StringComparison.Ordinal)) &&
                    (regex?.IsMatch(line) ?? line.Contains(options.Pattern, StringComparison.Ordinal)))
                {
                    var after = regex?.Replace(line, replacement) ?? line.Replace(options.Pattern, replacement, StringComparison.Ordinal);
                    edits.Add(new(index, start, line, after));
                }
                if (timer.ElapsedMilliseconds > 500) return Failure(CoreUxText.Get("UxCode_Studio_SearchTime"));
                start = end + (end < text.Length && text[end] == '\r' && end + 1 < text.Length && text[end + 1] == '\n' ? 2 : 1);
                index++;
            }
            return new(text, options, replacement, edits, null);
        }
        catch (RegexMatchTimeoutException) { return Failure(CoreUxText.Get("UxCode_Studio_SearchTime")); }
        catch (ArgumentException) { return Failure(CoreUxText.Get("UxCode_Studio_BadRegex")); }
    }

    public IReadOnlyList<string> Matches(string text, FindOptions options) =>
        Prepare(text, options, "").Edits.Select(e => e.Before).ToArray();

    public IReadOnlyList<(int LineIndex, string Text, string Replaced)> Preview(string text, FindOptions options, string replacement) =>
        Prepare(text, options, replacement).Edits.Select(e => (e.Index, e.Before, e.After)).ToArray();

    public string ReplaceAt(string text, int lineIndex, FindOptions options, string replacement) =>
        Prepare(text, options, replacement).Apply(text, options, replacement, lineIndex);

    public string Replace(string text, FindOptions options, string replacement) =>
        Prepare(text, options, replacement).Apply(text, options, replacement);

    /// <summary>V2 查询 DSL：h1/h2/h3 或 regex:模式。</summary>
    public FindOptions ParseQuery(string query)
    {
        var q = query;
        if (q.StartsWith("regex:", StringComparison.OrdinalIgnoreCase)) return new FindOptions(q[6..], true);
        if (q.Length == 2 && q[0] == 'h' && char.IsDigit(q[1])) return new FindOptions("#", false, q[1] - '0');
        return new FindOptions(q, false);
    }
}
