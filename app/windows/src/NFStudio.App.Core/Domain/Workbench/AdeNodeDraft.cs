using System.Text;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>Immutable target and base. Native TextBox returns CR line breaks on Windows.</summary>
public sealed record AdeNodeDraft(AdeGraphNode Node, string? Document, string? Graph, string Before, string Text, string? Kind = null)
{
    public bool Matches(AdeGraphNode? node, string? doc, string? graph) =>
        !string.IsNullOrWhiteSpace(Graph) && Graph == graph && Document == doc &&
        Node.NodeId == node?.NodeId && Node.Type == node.Type && Node.Ref == node.Ref && Node.Digest == node.Digest;

    public static string EditedText(string original, string input)
    {
        if (original.ReplaceLineEndings("\n") == input.ReplaceLineEndings("\n")) return original;
        return input.ReplaceLineEndings(original.Contains("\r\n") ? "\r\n" : "\n");
    }

    public static string? ReadText(string home, string reference)
    {
        const int limit = 256 * 1024;
        var path = AdePathPolicy.ResolveWritableRef(home, reference);
        if (path is null) return null;
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length > limit) return null;
        var bytes = new byte[(int)stream.Length];
        stream.ReadExactly(bytes);
        if (bytes.Contains((byte)0)) return null;
        var offset = bytes.AsSpan().StartsWith(Encoding.UTF8.Preamble) ? 3 : 0;
        return new UTF8Encoding(false, true).GetString(bytes, offset, bytes.Length - offset);
    }
}

public sealed record AdeStepResult(AdeNodeDraft Draft, AdeApplyOutcome Outcome);

/// <summary>Ordered non-transactional execution. Do not run a derived item before its queued inputs.</summary>
public static class AdeStepRunner
{
    public static List<AdeStepResult> Run(IReadOnlyList<AdeNodeDraft> steps, IEnumerable<WorkbenchGraphEdgeView> edges,
        Func<AdeNodeDraft, AdeApplyOutcome> apply)
    {
        var waiting = steps.Select(s => s.Node.NodeId).ToHashSet();
        var inputs = edges.Where(e => e.Kind == "derived_from").ToLookup(e => e.From, e => e.To);
        var results = new List<AdeStepResult>();
        foreach (var step in steps)
        {
            AdeApplyOutcome outcome;
            try
            {
                outcome = inputs[step.Node.NodeId].Any(waiting.Contains)
                    ? AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_NodeBlocked"))
                    : apply(step);
            }
            catch (Exception ex)
            {
                outcome = AdeApplyOutcome.Reject(ex.Message);
            }
            if (outcome.Ok) waiting.Remove(step.Node.NodeId);
            results.Add(new(step, outcome));
        }
        return results;
    }
}
