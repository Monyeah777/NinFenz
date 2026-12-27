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
        // P-01/SR-23：行级 Myers O(ND) 最短编辑脚本（MyersLineDiff），不再分配整表 O(n*m) LCS DP。
        // 输出格式不变："  " 相等 / "- " 删除 / "+ " 插入；超长分歧超过 trace 预算时退化为整段替换。
        var edits = MyersLineDiff.Compute(a, b);
        var result = new StringBuilder();
        foreach (var edit in edits)
            result.Append(edit.Kind).Append(' ').Append(edit.Line).AppendLine();
        return result.ToString();
    }

    public static (bool Ok, string Message) Check(string language, string text)
    {
        if (language == "JSON")
        {
            try { JsonNode.Parse(text); return (true, CoreUxText.Get("UxCode_CoreB_WorkbenchCodeOps_001")); }
            catch (Exception ex) { return (false, CoreUxText.Get("UxCode_CoreB_WorkbenchCodeOps_002") + ex.Message); }
        }
        var balance = 0;
        foreach (var ch in text)
        {
            if (ch is '{' or '[' or '(') balance++;
            else if (ch is '}' or ']' or ')') balance--;
        }
        return (balance == 0, balance == 0 ? CoreUxText.Format("UxCode_CoreB_WorkbenchCodeOps_003", language) : CoreUxText.Format("UxCode_CoreB_WorkbenchCodeOps_004", language, balance));
    }
}
