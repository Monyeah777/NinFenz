namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>Directed graph inspection only. These edges do not define executable recipe ports.</summary>
public sealed record NodeBoundary(
    IReadOnlyList<WorkbenchGraphEdgeView> Inputs, IReadOnlyList<WorkbenchGraphEdgeView> Outputs,
    IReadOnlyList<string> Shared, IReadOnlyList<string> Missing, bool HasCycle)
{
    public static NodeBoundary Inspect(IEnumerable<AdeGraphNode> nodes, IEnumerable<WorkbenchGraphEdgeView> edges,
        IReadOnlySet<string> selected)
    {
        var inputs = new List<WorkbenchGraphEdgeView>();
        var outputs = new List<WorkbenchGraphEdgeView>();
        var mapping = nodes.DistinctBy(n => n.NodeId).ToDictionary(n => n.NodeId);
        var incoming = selected.ToDictionary(id => id, _ => 0);
        var inner = selected.ToDictionary(id => id, _ => new List<string>());
        var external = new Dictionary<string, HashSet<string>>();
        var missing = selected.Where(id => !mapping.TryGetValue(id, out var n) || string.IsNullOrWhiteSpace(n.Type)).ToHashSet();
        foreach (var edge in edges)
        {
            bool a = selected.Contains(edge.From), b = selected.Contains(edge.To);
            if (!a && !b) continue;
            if (a && b)
            {
                incoming[edge.To]++;
                inner[edge.From].Add(edge.To);
                continue;
            }
            (a ? outputs : inputs).Add(edge);
            var id = a ? edge.To : edge.From;
            if (!mapping.ContainsKey(id)) missing.Add(id);
            if (!external.TryGetValue(id, out var links)) external[id] = links = new HashSet<string>();
            links.Add(a ? edge.From : edge.To);
        }
        var queue = new Queue<string>(selected.Where(id => incoming[id] == 0));
        int count = 0;
        while (queue.TryDequeue(out var source))
        {
            count++;
            foreach (var peer in inner[source]) if (--incoming[peer] == 0) queue.Enqueue(peer);
        }
        var shared = external.Where(p => p.Value.Count > 1).Select(p => p.Key).ToArray();
        return new NodeBoundary(inputs, outputs, shared, missing.ToArray(), count != selected.Count);
    }
}
