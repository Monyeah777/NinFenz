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
        var dp = new int[a.Length + 1, b.Length + 1];
        for (var i = a.Length - 1; i >= 0; i--)
            for (var j = b.Length - 1; j >= 0; j--)
                dp[i, j] = a[i] == b[j] ? dp[i + 1, j + 1] + 1 : Math.Max(dp[i + 1, j], dp[i, j + 1]);
        var sb = new StringBuilder();
        int x = 0, y = 0;
        while (x < a.Length && y < b.Length)
        {
            if (a[x] == b[y]) { sb.AppendLine("  " + a[x]); x++; y++; }
            else if (dp[x + 1, y] >= dp[x, y + 1]) { sb.AppendLine("- " + a[x]); x++; }
            else { sb.AppendLine("+ " + b[y]); y++; }
        }
        while (x < a.Length) sb.AppendLine("- " + a[x++]);
        while (y < b.Length) sb.AppendLine("+ " + b[y++]);
        return sb.ToString();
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
