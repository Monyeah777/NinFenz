using System.Diagnostics;
using System.Text;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>P-01/SR-23：DiffLines Myers 精确性（LCS oracle / 重建 / 最小编辑数）+ 5000/10000 行性能。</summary>
public static class P01DiffTests
{
    public static void Run(Action<bool, string> check)
    {
        BasicExact(check);
        RandomInputsMatchOracle(check);
        Large5000(check);
        Large10000(check);
        DivergentFallback(check);
    }

    private static string Norm(string s) => s.Replace("\r\n", "\n");

    private static string Text(string[] lines) => string.Join("\n", lines);

    private static (string Before, string After, int Deletions, int Insertions) Apply(string diff)
    {
        var before = new List<string>();
        var after = new List<string>();
        var deletions = 0;
        var insertions = 0;
        var lines = Norm(diff).Split('\n');
        for (var i = 0; i < lines.Length - 1; i++)
        {
            var line = lines[i];
            if (line.Length < 2) throw new InvalidOperationException("malformed diff line: " + line);
            var content = line[2..];
            switch (line[..2])
            {
                case "  ": before.Add(content); after.Add(content); break;
                case "- ": before.Add(content); deletions++; break;
                case "+ ": after.Add(content); insertions++; break;
                default: throw new InvalidOperationException("unknown diff prefix: " + line[..2]);
            }
        }
        return (string.Join("\n", before), string.Join("\n", after), deletions, insertions);
    }

    private static void BasicExact(Action<bool, string> check)
    {
        var diff = Norm(WorkbenchCodeOps.DiffLines("a\nb\nc", "a\nB\nc"));
        check(diff == "  a\n- b\n+ B\n  c\n", "P01 DiffLines replacement exact text");
        check(Norm(WorkbenchCodeOps.DiffLines("a\r\nb\r\nc", "a\nB\nc")) == diff, "P01 DiffLines CRLF normalized");
        var same = Norm(WorkbenchCodeOps.DiffLines("x\ny", "x\ny"));
        check(same == "  x\n  y\n" && !same.Contains("- ") && !same.Contains("+ "), "P01 DiffLines equal is all context");
        check(Norm(WorkbenchCodeOps.DiffLines("", "")) == "  \n", "P01 DiffLines empty pair keeps legacy single empty line");
        var inserted = Norm(WorkbenchCodeOps.DiffLines("a\nc", "a\nb\nc"));
        check(inserted == "  a\n+ b\n  c\n", "P01 DiffLines pure insertion exact text");
        var deleted = Norm(WorkbenchCodeOps.DiffLines("a\nb\nc", "a\nc"));
        check(deleted == "  a\n- b\n  c\n", "P01 DiffLines pure deletion exact text");
        var replaced = Norm(WorkbenchCodeOps.DiffLines("x\ny\nz", "x\nQ\nR\nz"));
        var applied = Apply(replaced);
        check(applied.Before == "x\ny\nz" && applied.After == "x\nQ\nR\nz" && applied.Deletions == 1 && applied.Insertions == 2,
            "P01 DiffLines multi-line replacement roundtrip minimal");
    }

    private static string[] RandomLines(Random rng, string[] alphabet, int count)
    {
        var lines = new string[count];
        for (var i = 0; i < count; i++) lines[i] = alphabet[rng.Next(alphabet.Length)];
        return lines;
    }

    private static int Lcs(string[] a, string[] b)
    {
        var prev = new int[b.Length + 1];
        var cur = new int[b.Length + 1];
        for (var i = 1; i <= a.Length; i++)
        {
            for (var j = 1; j <= b.Length; j++)
                cur[j] = a[i - 1] == b[j - 1] ? prev[j - 1] + 1 : Math.Max(prev[j], cur[j - 1]);
            (prev, cur) = (cur, prev);
            Array.Clear(cur);
        }
        return prev[b.Length];
    }

    private static void RandomInputsMatchOracle(Action<bool, string> check)
    {
        var rng = new Random(20261226);
        var alphabet = new[] { "alpha", "beta", "gamma", "delta", "" };
        var roundtrip = true;
        var minimal = true;
        for (var t = 0; t < 200; t++)
        {
            var a = RandomLines(rng, alphabet, 1 + rng.Next(12));
            var b = RandomLines(rng, alphabet, 1 + rng.Next(12));
            var applied = Apply(WorkbenchCodeOps.DiffLines(Text(a), Text(b)));
            if (applied.Before != Text(a) || applied.After != Text(b)) roundtrip = false;
            var expected = a.Length + b.Length - 2 * Lcs(a, b);
            if (applied.Deletions + applied.Insertions != expected) minimal = false;
        }
        check(roundtrip, "P01 DiffLines roundtrip 200 random pairs");
        check(minimal, "P01 DiffLines minimal edits match LCS oracle (200 random pairs)");
    }

    private static void Large5000(Action<bool, string> check)
    {
        var before = Enumerable.Range(0, 5000).Select(i => "line " + i.ToString("d5") + " " + new string('x', 40)).ToArray();
        var after = (string[])before.Clone();
        const int edits = 25;
        for (var e = 0; e < edits; e++)
        {
            var i = 50 + e * 200;
            after[i] = "line " + i.ToString("d5") + " edited " + new string('y', 40);
        }
        var a = Text(before);
        var b = Text(after);
        var sw = Stopwatch.StartNew();
        var diff = WorkbenchCodeOps.DiffLines(a, b);
        sw.Stop();
        var applied = Apply(diff);
        var normalized = Norm(diff);
        check(applied.Before == a && applied.After == b, "P01 DiffLines 5000 lines reconstructs exactly");
        check(applied.Deletions == edits && applied.Insertions == edits, "P01 DiffLines 5000 lines minimal edits 25-/25+");
        check(normalized.Contains("- " + before[50] + "\n") && normalized.Contains("+ " + after[50] + "\n"), "P01 DiffLines 5000 lines keeps changed lines");
        check(sw.ElapsedMilliseconds < 1500, "P01 DiffLines 5000 scattered edits < 1500ms (actual " + sw.ElapsedMilliseconds + "ms)");
        Console.WriteLine("P01 DiffLines 5000 lines/25 edits: " + sw.ElapsedMilliseconds + "ms");
    }

    private static void Large10000(Action<bool, string> check)
    {
        var before = Enumerable.Range(0, 10000)
            .Select(i => "line " + i.ToString("d5") + " " + new string((char)('a' + i % 26), 89)).ToArray();
        var after = (string[])before.Clone();
        const int edits = 50;
        for (var e = 0; e < edits; e++)
        {
            var i = 50 + e * 200;
            after[i] = before[i] + " EDITED";
        }
        var a = Text(before);
        var b = Text(after);
        check(Encoding.UTF8.GetByteCount(a) >= 1_000_000, "P01 DiffLines 10000-line fixture is >= 1MB");
        var sw = Stopwatch.StartNew();
        var diff = WorkbenchCodeOps.DiffLines(a, b);
        sw.Stop();
        var applied = Apply(diff);
        check(applied.Before == a && applied.After == b, "P01 DiffLines 10000 lines/1MB reconstructs exactly");
        check(applied.Deletions == edits && applied.Insertions == edits, "P01 DiffLines 10000 lines minimal edits 50-/50+");
        check(sw.ElapsedMilliseconds < 1500, "P01 DiffLines 10000 scattered edits < 1500ms (actual " + sw.ElapsedMilliseconds + "ms)");
        Console.WriteLine("P01 DiffLines 10000 lines/~1MB/50 edits: " + sw.ElapsedMilliseconds + "ms");
    }

    private static void DivergentFallback(Action<bool, string> check)
    {
        var before = Enumerable.Range(0, 4000).Select(i => "old-" + i.ToString("d5")).ToArray();
        var after = Enumerable.Range(0, 4000).Select(i => "new-" + i.ToString("d5")).ToArray();
        var a = Text(before);
        var b = Text(after);
        var sw = Stopwatch.StartNew();
        var diff = WorkbenchCodeOps.DiffLines(a, b);
        sw.Stop();
        var applied = Apply(diff);
        check(applied.Before == a && applied.After == b, "P01 DiffLines divergent 4000 lines reconstructs exactly");
        check(applied.Deletions == 4000 && applied.Insertions == 4000, "P01 DiffLines divergent input uses whole-block fallback");
        check(sw.ElapsedMilliseconds < 5000, "P01 DiffLines divergent fallback is bounded < 5000ms (actual " + sw.ElapsedMilliseconds + "ms)");
        Console.WriteLine("P01 DiffLines divergent 4000x4000 fallback: " + sw.ElapsedMilliseconds + "ms");
    }
}
