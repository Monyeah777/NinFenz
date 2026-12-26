namespace NFStudio.App.Core;

/// <summary>P-01/SR-23：行级 Myers O(ND) 最短编辑脚本（forward 对角搜索 + trace 回溯），取代整表 LCS DP。</summary>
internal static class MyersLineDiff
{
    /// <summary>trace 上限 (MaxTraceEdits+1)^2 个 int；超过后对中间段退化为整段替换（仍逐行精确覆盖，只是不再最短）。</summary>
    internal const int MaxTraceEdits = 3000;

    internal readonly struct Edit
    {
        public Edit(char kind, string line) { Kind = kind; Line = line; }
        public char Kind { get; }
        public string Line { get; }
    }

    /// <summary>返回把 a 变成 b 的逐行编辑脚本：' ' 相等 / '-' 删除 a 行 / '+' 插入 b 行。公共前后缀先剥离。</summary>
    internal static List<Edit> Compute(string[] a, string[] b)
    {
        var edits = new List<Edit>(a.Length + b.Length);
        var prefix = 0;
        while (prefix < a.Length && prefix < b.Length && a[prefix] == b[prefix]) prefix++;
        var suffix = 0;
        while (suffix < a.Length - prefix && suffix < b.Length - prefix && a[a.Length - 1 - suffix] == b[b.Length - 1 - suffix]) suffix++;
        for (var i = 0; i < prefix; i++) edits.Add(new Edit(' ', a[i]));
        AppendMiddle(edits, a, prefix, a.Length - prefix - suffix, b, prefix, b.Length - prefix - suffix);
        for (var i = a.Length - suffix; i < a.Length; i++) edits.Add(new Edit(' ', a[i]));
        return edits;
    }

    /// <summary>对 a[aOff..aOff+n) 与 b[bOff..bOff+m) 求 Myers 最短编辑脚本并追加到 edits。</summary>
    private static void AppendMiddle(List<Edit> edits, string[] a, int aOff, int n, string[] b, int bOff, int m)
    {
        if (n == 0) { for (var j = 0; j < m; j++) edits.Add(new Edit('+', b[bOff + j])); return; }
        if (m == 0) { for (var i = 0; i < n; i++) edits.Add(new Edit('-', a[aOff + i])); return; }
        var max = n + m;
        var offset = max;
        var v = new int[2 * max + 1];
        var trace = new List<int[]>();
        var found = -1;
        for (var d = 0; d <= max && d <= MaxTraceEdits && found < 0; d++)
        {
            trace.Add(v.AsSpan(offset - d, 2 * d + 1).ToArray());
            for (var k = -d; k <= d; k += 2)
            {
                var x = k == -d || (k != d && v[offset + k - 1] < v[offset + k + 1]) ? v[offset + k + 1] : v[offset + k - 1] + 1;
                var y = x - k;
                while (x < n && y < m && a[aOff + x] == b[bOff + y]) { x++; y++; }
                v[offset + k] = x;
                if (x >= n && y >= m) { found = d; break; }
            }
        }
        if (found < 0) { AppendReplace(edits, a, aOff, n, b, bOff, m); return; }
        Backtrack(edits, a, aOff, b, bOff, trace, found, n, m);
    }

    /// <summary>从 (n, m) 沿 trace 回溯 found 步，得到反向编辑序列后翻转追加。</summary>
    private static void Backtrack(List<Edit> edits, string[] a, int aOff, string[] b, int bOff, List<int[]> trace, int found, int n, int m)
    {
        var reverse = new List<Edit>(n + m);
        var x = n;
        var y = m;
        for (var d = found; d > 0; d--)
        {
            var prev = trace[d];
            var k = x - y;
            var prevK = k == -d || (k != d && prev[k - 1 + d] < prev[k + 1 + d]) ? k + 1 : k - 1;
            var prevX = prev[prevK + d];
            var prevY = prevX - prevK;
            while (x > prevX && y > prevY) { x--; y--; reverse.Add(new Edit(' ', a[aOff + x])); }
            if (x == prevX) { y--; reverse.Add(new Edit('+', b[bOff + y])); }
            else { x--; reverse.Add(new Edit('-', a[aOff + x])); }
        }
        while (x > 0 && y > 0) { x--; y--; reverse.Add(new Edit(' ', a[aOff + x])); }
        reverse.Reverse();
        edits.AddRange(reverse);
    }

    /// <summary>trace 预算用尽且最短路径更长的兜底：整段删除 + 整段插入。内容精确，但不再声称最短。</summary>
    private static void AppendReplace(List<Edit> edits, string[] a, int aOff, int n, string[] b, int bOff, int m)
    {
        for (var i = 0; i < n; i++) edits.Add(new Edit('-', a[aOff + i]));
        for (var j = 0; j < m; j++) edits.Add(new Edit('+', b[bOff + j]));
    }
}
