using System.Text;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>工作台 code/ADE 的纯函数，便于无 UI 测试。</summary>
public static class WorkbenchCodeOps
{
    public static string DiffLines(string before, string after)
    {
        var a = before.Replace("\r\n", "\n").Split('\n');
        var b = after.Replace("\r\n", "\n").Split('\n');
        // P-01：剥掉公共前缀/后缀，只对中间差异做 LCS DP（大文件小改动不再 O(n*m) 全量）。
        var start = 0;
        while (start < a.Length && start < b.Length && a[start] == b[start]) start++;
        int endA = a.Length, endB = b.Length;
        while (endA > start && endB > start && a[endA - 1] == b[endB - 1]) { endA--; endB--; }
        var sa = a[start..endA];
        var sb = b[start..endB];
        var dp = new int[sa.Length + 1, sb.Length + 1];
        for (var i = sa.Length - 1; i >= 0; i--)
            for (var j = sb.Length - 1; j >= 0; j--)
                dp[i, j] = sa[i] == sb[j] ? dp[i + 1, j + 1] + 1 : Math.Max(dp[i + 1, j], dp[i, j + 1]);
        var result = new StringBuilder();
        for (var i = 0; i < start; i++) result.AppendLine("  " + a[i]);
        int x = 0, y = 0;
        while (x < sa.Length && y < sb.Length)
        {
            if (sa[x] == sb[y]) { result.AppendLine("  " + sa[x]); x++; y++; }
            else if (dp[x + 1, y] >= dp[x, y + 1]) { result.AppendLine("- " + sa[x]); x++; }
            else { result.AppendLine("+ " + sb[y]); y++; }
        }
        while (x < sa.Length) result.AppendLine("- " + sa[x++]);
        while (y < sb.Length) result.AppendLine("+ " + sb[y++]);
        for (var i = endA; i < a.Length; i++) result.AppendLine("  " + a[i]);
        return result.ToString();
    }

    public static (bool Ok, string Message) Check(string language, string text)
    {
        if (language == "JSON")
        {
            try { JsonNode.Parse(text); return (true, "JSON 合法"); }
            catch (Exception ex) { return (false, "JSON 错误 · " + ex.Message); }
        }
        var balance = 0;
        foreach (var ch in text)
        {
            if (ch is '{' or '[' or '(') balance++;
            else if (ch is '}' or ']' or ')') balance--;
        }
        return (balance == 0, balance == 0 ? $"{language} 括号平衡" : $"{language} 括号不平衡 {balance}");
    }
}
