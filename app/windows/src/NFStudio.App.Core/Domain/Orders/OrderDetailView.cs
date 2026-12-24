namespace NFStudio.App.Core.Domain.Orders;

/// <summary>步骤展示状态（纯展示，不是订单持久状态）。</summary>
public enum OrderStepState
{
    Pending,
    Current,
    Done,
    Skipped,
}

public sealed record OrderStepView(string Id, string Title, OrderStepState Status, string Detail);

public sealed record OrderEvidenceView(string Kind, string Label, string Value);

/// <summary>A-03：详情页的只读视图（state/title/steps/evidence/nextAction），无 XAML 类型。</summary>
public sealed record OrderDetailView(
    OrderId Id,
    OrderState State,
    string Title,
    long Revision,
    string NextAction,
    IReadOnlyList<OrderStepView> Steps,
    IReadOnlyList<OrderEvidenceView> Evidence,
    string Path,
    string CreatedAt,
    string UpdatedAt,
    string? ReleaseDigest,
    OrderErrorView? LastError)
{
    public static OrderDetailView From(OrderView view, string path)
    {
        ArgumentNullException.ThrowIfNull(view);
        var history = view.History ?? Array.Empty<OrderHistoryEventView>();
        var runs = view.Runs ?? Array.Empty<OrderRunRefView>();
        var inputs = view.Inputs ?? Array.Empty<OrderInputView>();
        var steps = BuildSteps(view.State, view.Revision, view.ReleaseDigest, history);
        var evidence = BuildEvidence(view, history, runs, inputs);
        return new OrderDetailView(view.Id, view.State, view.Title, view.Revision, view.NextAction, steps, evidence,
            path ?? "", view.CreatedAt, view.UpdatedAt, view.ReleaseDigest, view.LastError);
    }

    private static IReadOnlyList<OrderStepView> BuildSteps(OrderState state, long revision, string? releaseDigest, IReadOnlyList<OrderHistoryEventView> history)
    {
        var sawReleased = history.Any(item => item.Action == "released");
        var sawClosed = history.Any(item => item.Action == "closed");
        var draftStatus = state == OrderState.Draft ? OrderStepState.Current : OrderStepState.Done;
        var releasedStatus = state switch
        {
            OrderState.Released => OrderStepState.Current,
            OrderState.Closed => OrderStepState.Done,
            OrderState.Archived => sawReleased ? OrderStepState.Done : OrderStepState.Skipped,
            _ => OrderStepState.Pending,
        };
        var closedStatus = state switch
        {
            OrderState.Closed => OrderStepState.Current,
            OrderState.Archived => sawClosed ? OrderStepState.Done : OrderStepState.Skipped,
            _ => OrderStepState.Pending,
        };
        var archivedStatus = state == OrderState.Archived ? OrderStepState.Current : OrderStepState.Pending;
        return new[]
        {
            new OrderStepView("draft", "起草", draftStatus, "revision " + revision),
            new OrderStepView("released", "释放", releasedStatus, releaseDigest is { Length: > 0 } digest ? "release_digest " + ShortDigest(digest) : "尚未释放"),
            new OrderStepView("closed", "关闭", closedStatus, state is OrderState.Closed or OrderState.Archived ? "已进入关闭/归档阶段" : "未关闭"),
            new OrderStepView("archived", "归档", archivedStatus, state == OrderState.Archived ? "归档后不可再迁移" : "未归档"),
        };
    }

    private static IReadOnlyList<OrderEvidenceView> BuildEvidence(OrderView view, IReadOnlyList<OrderHistoryEventView> history, IReadOnlyList<OrderRunRefView> runs, IReadOnlyList<OrderInputView> inputs)
    {
        var items = new List<OrderEvidenceView>();
        foreach (var item in history)
            items.Add(new OrderEvidenceView("history", item.Action + " · " + item.Actor, "r" + item.Revision + " · " + item.At + (item.Detail.Length > 0 ? " · " + item.Detail : "")));
        foreach (var run in runs)
            items.Add(new OrderEvidenceView("run", "run " + run.RunId, "r" + run.Revision + " · " + run.RunDir));
        foreach (var input in inputs)
            items.Add(new OrderEvidenceView("input", input.Slot, (input.Uri is { Length: > 0 } ? input.Uri : "（空）") + " · digest=" + (input.Digest is { Length: > 0 } ? input.Digest : "—")));
        if (view.ReleaseDigest is { Length: > 0 } digest)
            items.Add(new OrderEvidenceView("release", "release_digest", digest));
        if (view.LastError is { } error)
            items.Add(new OrderEvidenceView("error", error.Code, error.Message + (error.Fix.Length > 0 ? " · fix: " + error.Fix : "")));
        return items;
    }

    private static string ShortDigest(string value) => value.Length > 12 ? value[..12] + "…" : value;
}
