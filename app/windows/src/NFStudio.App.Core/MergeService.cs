using System.Text;

namespace NFStudio.App.Core;

/// <summary>本机 Markdown 行级合并；冲突写标准冲突标记，不自动裁决。</summary>
public sealed class MergeService
{
    public string Merge(string left, string right)
    {
        var a = left.Replace("\r\n", "\n").Split('\n');
        var b = right.Replace("\r\n", "\n").Split('\n');
        var sb = new StringBuilder();
        var i = 0;
        var j = 0;
        while (i < a.Length && j < b.Length)
        {
            if (a[i] == b[j]) { sb.AppendLine(a[i]); i++; j++; continue; }
            var ai = i;
            var bj = j;
            while (i < a.Length && j < b.Length && a[i] != b[j]) { i++; j++; }
            sb.AppendLine("<<<<<<< left");
            for (var k = ai; k < i; k++) sb.AppendLine(a[k]);
            sb.AppendLine("=======");
            for (var k = bj; k < j; k++) sb.AppendLine(b[k]);
            sb.AppendLine(">>>>>>> right");
        }
        for (; i < a.Length; i++) sb.AppendLine(a[i]);
        for (; j < b.Length; j++) sb.AppendLine(b[j]);
        return sb.ToString();
    }
}
