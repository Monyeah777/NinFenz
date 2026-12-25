namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-04：ADE 依赖图节点（原 WorkbenchPage 私有 AdeNode；等值字段不变）。</summary>
public sealed record AdeGraphNode(string NodeId, string Type, string Label, string Ref, string Digest, int Depth);

/// <summary>A-04：一次图投影的结果——已排序节点 + contains 子索引（页面直接换持）。</summary>
public sealed class AdeGraphProjection
{
    public IReadOnlyList<AdeGraphNode> Nodes { get; init; } = Array.Empty<AdeGraphNode>();
    public IReadOnlyDictionary<string, List<string>> Children { get; init; } = new Dictionary<string, List<string>>();
}

/// <summary>A-04：FillAdeNodes 的纯算法（原页内本地函数 RootOf/DepthOf 与排序比较器）搬到 Core。
/// contains 建子索引与 docOf；annotates / derived_from 建 parentOf；环上沿用 visited 保护。
/// 排序规则逐字保留：根 id → 深度 → 类型 → label 的 ordinal 比较。</summary>
public static class AdeGraphProjector
{
    public static AdeGraphProjection Project(WorkbenchGraphView graph)
    {
        if (!graph.HasNodesArray) return new AdeGraphProjection();

        var types = new Dictionary<string, string>();
        var labels = new Dictionary<string, string>();
        var parentOf = new Dictionary<string, string>();
        var docOf = new Dictionary<string, string>();
        var children = new Dictionary<string, List<string>>();
        var raw = new List<(string Id, string Type, string Label, string Ref, string Digest)>();
        foreach (var node in graph.Nodes)
        {
            var id = node.Id;
            if (id.Length == 0) continue;
            raw.Add((id, node.Type, node.Label, node.Ref, node.Digest));
            types[id] = node.Type;
            labels[id] = node.Label;
        }
        foreach (var edge in graph.Edges)
        {
            var from = edge.From;
            var to = edge.To;
            if (from.Length == 0 || to.Length == 0) continue;
            if (edge.Kind == "contains")
            {
                docOf[to] = from;
                if (!children.TryGetValue(from, out var kids)) children[from] = kids = new List<string>();
                if (!kids.Contains(to)) kids.Add(to);
            }
            else if (edge.Kind is "annotates" or "derived_from") parentOf[from] = to;
        }

        var nodes = new List<AdeGraphNode>();
        foreach (var item in raw)
            nodes.Add(new AdeGraphNode(item.Id, item.Type, item.Label, item.Ref, item.Digest,
                DepthOf(item.Id, new HashSet<string>(), types, parentOf, docOf)));
        nodes.Sort((a, b) => Compare(a, b, labels, types, parentOf, docOf));
        return new AdeGraphProjection { Nodes = nodes, Children = children };
    }

    private static bool IsRootType(string type) =>
        type is "document" or "module" or "artifact" or "code" or "dataset";

    private static string RootOf(string id, HashSet<string> seen, IReadOnlyDictionary<string, string> types,
        IReadOnlyDictionary<string, string> parentOf, IReadOnlyDictionary<string, string> docOf)
    {
        if (!seen.Add(id)) return id;
        if (types.TryGetValue(id, out var type) && IsRootType(type)) return id;
        if (parentOf.TryGetValue(id, out var target)) return RootOf(target, seen, types, parentOf, docOf);
        if (docOf.TryGetValue(id, out var doc)) return doc;
        return id;
    }

    private static int DepthOf(string id, HashSet<string> seen, IReadOnlyDictionary<string, string> types,
        IReadOnlyDictionary<string, string> parentOf, IReadOnlyDictionary<string, string> docOf)
    {
        if (!seen.Add(id)) return 0;
        if (types.TryGetValue(id, out var type) && IsRootType(type)) return 0;
        if (parentOf.TryGetValue(id, out var target)) return DepthOf(target, seen, types, parentOf, docOf) + 1;
        if (docOf.ContainsKey(id)) return 1;
        return 0;
    }

    private static int Compare(AdeGraphNode a, AdeGraphNode b, IReadOnlyDictionary<string, string> labels,
        IReadOnlyDictionary<string, string> types, IReadOnlyDictionary<string, string> parentOf,
        IReadOnlyDictionary<string, string> docOf)
    {
        var rootA = RootOf(a.NodeId, new HashSet<string>(), types, parentOf, docOf);
        var rootB = RootOf(b.NodeId, new HashSet<string>(), types, parentOf, docOf);
        var cmp = string.CompareOrdinal(rootA, rootB);
        if (cmp != 0) return cmp;
        cmp = a.Depth.CompareTo(b.Depth);
        if (cmp != 0) return cmp;
        cmp = string.CompareOrdinal(a.Type, b.Type);
        return cmp != 0 ? cmp : string.CompareOrdinal(labels.GetValueOrDefault(a.NodeId, ""), labels.GetValueOrDefault(b.NodeId, ""));
    }
}
