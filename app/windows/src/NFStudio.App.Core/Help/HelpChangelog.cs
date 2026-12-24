using System;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

/// <summary>UX P2-2：更新日志的一段（H2 标题 + 前几条摘要，已去 Markdown 标记）。</summary>
public sealed record HelpRelease(string Heading, IReadOnlyList<string> Highlights);

/// <summary>
/// UX P2-2：仓库根 CHANGELOG.md 的只读定位 + 纯文本解析（无 WinUI 依赖）。
/// 应用构建把它作为 Content 复制到输出目录；开发时也从输出目录向上找仓库根。
/// 真源仍是仓库根的 CHANGELOG.md（只读，不生成、不修改）。
/// </summary>
public static class HelpChangelog
{
    public const string FileName = "CHANGELOG.md";
    public const string RepositoryUrl = "https://github.com/Monyeah777/NinFenz/blob/main/CHANGELOG.md";
    public const int DefaultMaxHighlights = 5;
    public const int MaxHighlightChars = 180;
    public const int LookupParentDepth = 12;

    /// <summary>在 baseDirectory 及其上级目录里找 CHANGELOG.md；找不到返回 null。</summary>
    public static string? Locate(string? baseDirectory = null)
    {
        var dir = new DirectoryInfo(string.IsNullOrWhiteSpace(baseDirectory) ? AppContext.BaseDirectory : baseDirectory);
        for (var depth = 0; depth < LookupParentDepth && dir is not null; depth++, dir = dir.Parent)
        {
            var candidate = Path.Combine(dir.FullName, FileName);
            if (File.Exists(candidate)) return candidate;
        }
        return null;
    }

    /// <summary>读取随应用的 CHANGELOG.md；缺失或不可读时返回 null（帮助面板会显示诚实提示）。</summary>
    public static string? ReadBundled(string? baseDirectory = null)
    {
        var path = Locate(baseDirectory);
        if (path is null) return null;
        try { return File.ReadAllText(path); }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    /// <summary>取第一个 H2 版本节：标题 + 前 maxHighlights 条一级 bullet（去掉 ** 和 ` 标记，超长截断）。</summary>
    public static HelpRelease? Latest(string? markdown, int maxHighlights = DefaultMaxHighlights)
    {
        if (string.IsNullOrWhiteSpace(markdown) || maxHighlights <= 0) return null;
        var lines = markdown.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n');
        var start = Array.FindIndex(lines, line => line.StartsWith("## ", StringComparison.Ordinal));
        if (start < 0) return null;
        var heading = StripMarkdown(lines[start][3..]);
        var highlights = new List<string>();
        for (var i = start + 1; i < lines.Length && highlights.Count < maxHighlights; i++)
        {
            var line = lines[i];
            if (line.StartsWith("## ", StringComparison.Ordinal)) break;
            if (!line.StartsWith("- ", StringComparison.Ordinal)) continue;
            var text = Truncate(StripMarkdown(line[2..]), MaxHighlightChars);
            if (text.Length > 0) highlights.Add(text);
        }
        return new HelpRelease(heading, highlights);
    }

    /// <summary>展示用纯文本：去粗体/行内代码/链接语法，压空白；不改文件本身。</summary>
    public static string StripMarkdown(string value)
    {
        var text = value.Replace("**", "").Replace("`", "");
        text = Regex.Replace(text, @"\[([^\]]+)\]\([^)]*\)", "$1");
        return Regex.Replace(text, @"\s+", " ").Trim();
    }

    private static string Truncate(string value, int max)
    {
        if (value.Length <= max) return value;
        return value[..(max - 1)].TrimEnd() + "…";
    }
}
