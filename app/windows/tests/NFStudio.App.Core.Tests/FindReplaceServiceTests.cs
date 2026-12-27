using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth: FindReplaceService 真实纯 C# 行为补测（成功/失败/边界；错误文案按资源键断言）。</summary>
internal static class FindReplaceServiceTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            var svc = new FindReplaceService();
            // 失败：空/空白/缺 pattern；错误文案来自 CoreUxText 资源键（不是硬编码中文）。
            var blank = svc.Prepare("abc", new FindOptions("", false), "x");
            check(blank.Error == CoreUxText.Get("UxCode_Studio_EnterQuery") && blank.Edits.Count == 0, "depth.findreplace empty pattern reads resource-key error");
            var nul = svc.Prepare("abc", new FindOptions(null!, false), "x");
            check(nul.Error == CoreUxText.Get("UxCode_Studio_EnterQuery") && nul.Edits.Count == 0, "depth.findreplace null pattern reads resource-key error");
            var badRegex = svc.Prepare("abc", new FindOptions("(", true), "x");
            check(badRegex.Error == CoreUxText.Get("UxCode_Studio_BadRegex") && badRegex.Edits.Count == 0, "depth.findreplace invalid regex returns BadRegex resource error");
            var slow = svc.Prepare(new string('a', 40) + "!", new FindOptions("(a+)+$", true), "x");
            check(slow.Error == CoreUxText.Get("UxCode_Studio_SearchTime") && slow.Edits.Count == 0, "depth.findreplace regex timeout returns SearchTime resource error");
            check(svc.Replace(new string('a', 40) + "!", new FindOptions("(a+)+$", true), "x") == new string('a', 40) + "!", "depth.findreplace timed-out plan leaves text unchanged");

            // 成功：CRLF / 单独 CR / LF 混排只改命中的行，保留换行。
            var text = "a one\r\nb two\rc three\nno";
            var opt = new FindOptions("o", false);
            var plan = svc.Prepare(text, opt, "O");
            check(plan.Error is null && plan.Edits.Count == 3, "depth.findreplace literal Prepare finds 3 mixed-newline lines");
            check(plan.Edits[0].Index == 0 && plan.Edits[1].Index == 1 && plan.Edits[2].Index == 3, "depth.findreplace edits carry zero-based line indexes");
            check(plan.Edits[0].Before == "a one" && plan.Edits[0].After == "a One", "depth.findreplace edit before/after");
            check(svc.Replace(text, opt, "O") == "a One\r\nb twO\rc three\nnO", "depth.findreplace Replace preserves CRLF/CR/LF and only changes matched lines");
            check(plan.Apply(text, opt, "O") == svc.Replace(text, opt, "O"), "depth.findreplace Apply matches Replace");
            check(plan.Apply(text, opt, "X") == text, "depth.findreplace stale replacement leaves text untouched");
            check(plan.Apply(text + "!", opt, "O") == text + "!", "depth.findreplace stale current leaves text untouched");
            check(plan.Apply(text, new FindOptions("o", true), "O") == text, "depth.findreplace changed options leaves text untouched");
            check(blank.Apply("abc", new FindOptions("", false), "x") == "abc", "depth.findreplace failed plan leaves text untouched");

            // 边界：无命中、空文本、末尾换行、只替换单行、行号越界。
            check(svc.Prepare("abc", new FindOptions("z", false), "q").Edits.Count == 0 && svc.Replace("abc", new FindOptions("z", false), "q") == "abc", "depth.findreplace no match is a no-op");
            check(svc.Prepare("", new FindOptions("a", false), "b").Edits.Count == 0 && svc.Prepare("a\n", new FindOptions("a", false), "b").Edits.Count == 1, "depth.findreplace empty and trailing-newline boundaries");
            var lines3 = "one\ntwo\none";
            check(svc.ReplaceAt(lines3, 2, new FindOptions("one", false), "1") == "one\ntwo\n1", "depth.findreplace ReplaceAt only edits selected line");
            check(svc.ReplaceAt(lines3, 0, new FindOptions("one", false), "1") == "1\ntwo\none", "depth.findreplace ReplaceAt line 0");
            check(svc.ReplaceAt(lines3, 9, new FindOptions("one", false), "1") == lines3, "depth.findreplace ReplaceAt out-of-range line is a no-op");
            check(svc.Replace("\n", new FindOptions("\n", false), "x") == "\n", "depth.findreplace newline pattern does not cross line boundary");

            // 正则：$1 回填、大小写/空白、Preview/Matches 投影。
            var regex = new FindOptions(@"(\d+)", true);
            check(svc.Replace("foo123bar", regex, "<$1>") == "foo<123>bar", "depth.findreplace regex replacement supports capture group");
            var preview = svc.Preview("x1\nx2", regex, "[$1]");
            check(preview.Count == 2 && preview[0].LineIndex == 0 && preview[0].Text == "x1" && preview[0].Replaced == "x[1]", "depth.findreplace Preview returns line projections");
            var matches = svc.Matches("x1\nx2\ny", regex);
            check(matches.Count == 2 && matches[0] == "x1" && matches[1] == "x2", "depth.findreplace Matches returns matched line text");
            check(new FindReplaceService.Edit(0, 0, "one", "1").ToString() == "1   one   →   1", "depth.findreplace Edit.ToString");

            // 标题级筛选：h1/h2、越界 h7 被 clamp 到 6、非规则查询当字面量。
            var doc = "# top\n## second\n### third\n ## fourth\nplain";
            var h2 = svc.ParseQuery("h2");
            check(h2.HeadingLevel == 2 && h2.Pattern == "#" && !h2.UseRegex, "depth.findreplace ParseQuery h2");
            check(svc.Replace(doc, h2, "X") == "# top\nXX second\n### third\n XX fourth\nplain", "depth.findreplace heading filter matches only the requested level");
            var h1 = svc.ParseQuery("h1");
            check(h1.HeadingLevel == 1 && svc.Replace(doc, h1, "X") == "X top\n## second\n### third\n ## fourth\nplain", "depth.findreplace h1 matches only top heading");
            var h7 = svc.ParseQuery("h7");
            check(h7.HeadingLevel == 7 && svc.Replace("###### six\n####### seven\n# one", h7, "X") == "XXXXXX six\n####### seven\n# one", "depth.findreplace h7 clamps heading level to 6 (7-hash line not matched)");
            var h10 = svc.ParseQuery("h10");
            check(h10.HeadingLevel == 0 && !h10.UseRegex && h10.Pattern == "h10", "depth.findreplace h10 is a literal query");
            var rx = svc.ParseQuery("regex:a+");
            check(rx.UseRegex && rx.Pattern == "a+" && rx.HeadingLevel == 0, "depth.findreplace ParseQuery regex prefix");
            var rxu = svc.ParseQuery("REGEX:b?");
            check(rxu.UseRegex && rxu.Pattern == "b?", "depth.findreplace ParseQuery regex prefix is case-insensitive");
            check(svc.ParseQuery("").Pattern == "" && !svc.ParseQuery("h").UseRegex, "depth.findreplace ParseQuery empty/h literals");
        }
        catch (Exception ex)
        {
            check(false, "depth.findreplace crashed: " + ex.Message);
        }
    }
}