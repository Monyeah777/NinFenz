using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>ADE 图视图的纯计算：从 scope 沿 contains 子边做闭包（WorkbenchPage.ApplyAdeFilter 的 allowed 集合）。</summary>
public static class AdeGraphView
{
    public static HashSet<string> ScopeClosure(IReadOnlyDictionary<string, List<string>> children, string scope)
    {
        var allowed = new HashSet<string>(StringComparer.Ordinal) { scope };
        var queue = new Queue<string>();
        queue.Enqueue(scope);
        while (queue.Count > 0)
        {
            if (!children.TryGetValue(queue.Dequeue(), out var kids)) continue;
            foreach (var kid in kids) if (allowed.Add(kid)) queue.Enqueue(kid);
        }
        return allowed;
    }
}
