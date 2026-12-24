using System.Text.RegularExpressions;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P2-2：帮助内容模型 / 更新日志解析 / 重看导览一次性请求（纯逻辑，无 WinUI）。</summary>
internal static class HelpUxTests
{
    private static readonly Regex Cjk = new(@"[\u4e00-\u9fff]", RegexOptions.Compiled);

    public static void Run(Action<bool, string> check)
    {
        var previousLanguage = Localization.Language;
        try
        {
            Localization.SetLanguage("zh-CN");
            Replay(check);
            Content(check);
            Changelog(check);
            Localization.SetLanguage("en-US");
            English(check);
        }
        catch (Exception ex)
        {
            check(false, "HelpUxTests crashed: " + ex.Message);
        }
        finally
        {
            Localization.SetLanguage(previousLanguage);
            HomeTourReplay.ResetForTests();
        }
    }

    private static bool HasInternalTerm(string value) =>
        value.Contains("V6-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("nf-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("digest", StringComparison.OrdinalIgnoreCase)
        || value.Contains("schema", StringComparison.OrdinalIgnoreCase);

    private static void Replay(Action<bool, string> check)
    {
        HomeTourReplay.ResetForTests();
        check(!HomeTourReplay.Pending, "help replay: starts empty");
        check(!HomeTourReplay.Consume(), "help replay: nothing to consume initially");
        HomeTourReplay.Request();
        check(HomeTourReplay.Pending, "help replay: request is pending");
        HomeTourReplay.Request();
        check(HomeTourReplay.Pending && HomeTourReplay.Consume(), "help replay: repeated request stays one shot");
        check(!HomeTourReplay.Pending && !HomeTourReplay.Consume(), "help replay: consumed exactly once");
    }

    private static void Content(Action<bool, string> check)
    {
        var topics = HelpCenter.Topics();
        check(topics.Count == HelpCenter.TopicCount && HelpCenter.TopicCount >= 4, "help topics: 4 quick topics");
        check(topics.All(t => t.Title.Length > 0 && t.Body.Length > 0), "help topics: title and body present");
        check(HelpCenter.Shortcuts().Count == HelpCenter.ShortcutCount && HelpCenter.ShortcutCount >= 6, "help shortcuts: 6 rows");
        var keys = HelpCenter.Shortcuts().Select(s => s.Keys).ToList();
        foreach (var needed in new[] { "Ctrl+K", "Ctrl+B", "Ctrl+Z", "F1", "Esc" })
            check(keys.Any(k => k.Contains(needed, StringComparison.Ordinal)), "help shortcuts: " + needed);
        check(HelpCenter.InlineTips().Count == HelpCenter.InlineTipCount, "help inline: 3 tips on Home");
        check(HelpCenter.TourReplayText().Contains("3 步导览", StringComparison.Ordinal), "help copy: replay reuses the 3-step tour label");
        check(HelpCenter.ChangelogHeading().Length > 0 && HelpCenter.ChangelogLinkText().Length > 0, "help copy: changelog labels");
        check(HelpCenter.InlineTitle() == "快速说明" && HelpCenter.ShellLinkText() == "帮助", "help copy: inline/shell labels");
        var all = new List<string> { HelpCenter.Title(), HelpCenter.Intro(), HelpCenter.QuickHeading(), HelpCenter.ShortcutsHeading(),
            HelpCenter.ChangelogHeading(), HelpCenter.ChangelogSource(), HelpCenter.ChangelogMissing(), HelpCenter.ChangelogLinkText(),
            HelpCenter.ChangelogOpened(), HelpCenter.ChangelogLinkFailed(), HelpCenter.TourReplayText(), HelpCenter.TourHint(),
            HelpCenter.CloseText(), HelpCenter.ShellLinkText(), HelpCenter.ShellLinkTip(), HelpCenter.InlineTitle(),
            HelpCenter.InlineIntro(), HelpCenter.InlineFooter() };
        all.AddRange(topics.SelectMany(t => new[] { t.Title, t.Body }));
        all.AddRange(HelpCenter.Shortcuts().Select(s => s.Action));
        all.AddRange(HelpCenter.InlineTips());
        check(all.All(s => s.Length > 0), "help copy: no empty string");
        check(all.All(s => !HasInternalTerm(s)), "help copy: no internal protocol terms");
    }

    private static void Changelog(Action<bool, string> check)
    {
        const string sample = "# Changelog\n\n## [0.2.0] - 2026-01-02 · **大** 版本\n\n- **加粗** 与 `code` 的说明\n- 第二条 [链接](https://example.com/x)\n  - 嵌套项\n- 第三条\n\n## [0.1.0] - 2026-01-01\n- 旧条目\n";
        var release = HelpChangelog.Latest(sample, 2);
        if (release is null) { check(false, "help changelog: sample parses"); return; }
        check(release.Heading == "[0.2.0] - 2026-01-02 · 大 版本", "help changelog: first H2 heading, markdown bold stripped");
        check(release.Highlights.Count == 2, "help changelog: respects maxHighlights");
        check(release.Highlights[0] == "加粗 与 code 的说明", "help changelog: strips bold/backticks");
        check(release.Highlights[1] == "第二条 链接", "help changelog: strips link syntax");
        var all = HelpChangelog.Latest(sample, 10);
        check(all is not null && all.Highlights.Count == 3, "help changelog: only top-level bullets in first section");
        check(all is not null && all.Highlights.All(h => !h.Contains("旧条目", StringComparison.Ordinal)), "help changelog: stops at next H2");
        check(HelpChangelog.Latest("# only heading", 5) is null, "help changelog: no H2 returns null");
        check(HelpChangelog.Latest("", 5) is null && HelpChangelog.Latest(null, 5) is null, "help changelog: empty returns null");
        check(HelpChangelog.Latest(sample, 0) is null, "help changelog: zero max returns null");
        var crlf = HelpChangelog.Latest(sample.Replace("\n", "\r\n"), 5);
        check(crlf is not null && crlf.Heading == release.Heading && crlf.Highlights.Count == 3, "help changelog: CRLF tolerated");
        var longLine = "## v9\n- " + new string('x', 300);
        var cut = HelpChangelog.Latest(longLine, 1);
        check(cut is not null && cut.Highlights.Count == 1 && cut.Highlights[0].Length <= HelpChangelog.MaxHighlightChars
            && cut.Highlights[0].EndsWith("…", StringComparison.Ordinal), "help changelog: long bullet truncated");
        check(HelpChangelog.StripMarkdown("**a** `b` [c](http://d)   e\nf") == "a b c e f", "help changelog: markdown to plain text");
        check(HelpChangelog.RepositoryUrl.StartsWith("https://", StringComparison.Ordinal)
            && HelpChangelog.RepositoryUrl.EndsWith("/CHANGELOG.md", StringComparison.Ordinal), "help changelog: repo link");
        var dir = Path.Combine(AppContext.BaseDirectory, "nf-help-test-" + Guid.NewGuid().ToString("N"));
        try
        {
            var nested = Path.Combine(dir, "a", "b");
            Directory.CreateDirectory(nested);
            var path = Path.Combine(dir, HelpChangelog.FileName);
            File.WriteAllText(path, sample);
            check(HelpChangelog.Locate(nested) == path, "help changelog: Locate walks up from the app directory");
            check(HelpChangelog.ReadBundled(nested) == sample, "help changelog: ReadBundled reads the located file");
            check(HelpChangelog.Latest(HelpChangelog.ReadBundled(nested), 10)?.Highlights.Count == 3, "help changelog: bundled read parses");
        }
        finally { try { Directory.Delete(dir, true); } catch { } }
    }

    private static bool HasCjk(string value) => Cjk.IsMatch(value);

    private static void English(Action<bool, string> check)
    {
        check(HelpCenter.Title() == "Help & quick start", "help en: title translated");
        check(HelpCenter.Topics().All(t => !HasCjk(t.Title) && !HasCjk(t.Body)), "help en: all topics translated");
        check(HelpCenter.Shortcuts().All(s => !HasCjk(s.Action)), "help en: all shortcut actions translated");
        check(HelpCenter.InlineTips().All(t => !HasCjk(t)), "help en: all inline tips translated");
        check(Cjk.IsMatch(HelpChangelog.Latest("## 版本\n- 条目")?.Heading ?? ""), "help en: changelog data keeps source language");
    }
}
