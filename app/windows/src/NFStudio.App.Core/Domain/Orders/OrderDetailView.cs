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

/// <summary>A-03：详情页的只读视图（state/title/steps/evidence/nextAction + typed 明细 + 展示文案），无 XAML/JSON 类型。</summary>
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
    OrderErrorView? LastError,
    IReadOnlyList<OrderInputView> Inputs,
    OrderRecipeView? Recipe,
    IReadOnlyList<OrderTargetView> Targets,
    IReadOnlyList<OrderGateView> Gates,
    IReadOnlyList<OrderRunRefView> Runs,
    IReadOnlyList<OrderHistoryEventView> History,
    string CanonicalDigest,
    string LatestRunText)
{
    public static OrderDetailView From(OrderView view, string path, string? canonicalDigest = null, string? latestRunText = null)
    {
        ArgumentNullException.ThrowIfNull(view);
        var history = view.History ?? Array.Empty<OrderHistoryEventView>();
        var runs = view.Runs ?? Array.Empty<OrderRunRefView>();
        var inputs = view.Inputs ?? Array.Empty<OrderInputView>();
        var steps = BuildSteps(view.State, view.Revision, view.ReleaseDigest, history);
        var evidence = BuildEvidence(view, history, runs, inputs);
        return new OrderDetailView(view.Id, view.State, view.Title, view.Revision, view.NextAction, steps, evidence,
            path ?? "", view.CreatedAt, view.UpdatedAt, view.ReleaseDigest, view.LastError,
            inputs, view.Recipe, view.Targets ?? Array.Empty<OrderTargetView>(), view.Gates ?? Array.Empty<OrderGateView>(),
            runs, history, canonicalDigest ?? "", latestRunText ?? "");
    }

    /// <summary>wire 状态（draft/released/closed/archived）。</summary>
    public string StateWire => OrderStates.ToWire(State);

    /// <summary>状态中文标签（旧页面 StateLabel 文案不变）。</summary>
    public string StateLabel => State switch
    {
        OrderState.Draft => CoreUxText.Get("UxCode_OrderDetailView_001"),
        OrderState.Released => CoreUxText.Get("UxCode_OrderDetailView_002"),
        OrderState.Closed => CoreUxText.Get("UxCode_OrderDetailView_003"),
        OrderState.Archived => CoreUxText.Get("UxCode_OrderDetailView_004"),
        _ => StateWire,
    };

    public string StatusLine => CoreUxText.Get("UxCode_OrderDetailView_005") + StateLabel + CoreUxText.Get("UxCode_OrderDetailView_006") + StateWire + CoreUxText.Get("UxCode_OrderDetailView_007") + Revision;

    public string MetaLine => "id: " + Id + CoreUxText.Get("UxCode_OrderDetailView_008") + UpdatedAt + CoreUxText.Get("UxCode_OrderDetailView_009") + CreatedAt;

    public string NextActionLine => CoreUxText.Get("UxCode_OrderDetailView_010") + NextAction + " · latest_run: " + OrderText.Short(LatestRunText);

    public string LastErrorLine => LastError is null
        ? CoreUxText.Get("UxCode_OrderDetailView_011")
        : "last_error: " + LastError.Code + " · " + LastError.Message + " · fix: " + LastError.Fix + " · at " + LastError.At;

    public string DigestLine => "release_digest: " + OrderText.Short(ReleaseDigest) + " · canonical_digest: " + OrderText.Short(CanonicalDigest);

    public string AddressLine => CoreUxText.Get("UxCode_OrderDetailView_012") + Id;

    public string RecipeLine => Recipe is null
        ? CoreUxText.Get("UxCode_OrderDetailView_013")
        : "id=" + Recipe.Id + " · version=" + Recipe.Version + " · digest=" + OrderText.Short(Recipe.Digest);

    public IReadOnlyList<string> InputItems()
    {
        var items = new List<string>();
        foreach (var input in Inputs)
        {
            var uri = input.Uri is { Length: > 0 } value ? value : CoreUxText.Get("UxCode_OrderDetailView_014");
            items.Add(input.Slot + " · " + input.Kind + " · " + uri + " · digest=" + OrderText.Short(input.Digest));
        }
        if (Inputs.Count == 0) items.Add(CoreUxText.Get("UxCode_OrderDetailView_015"));
        return items;
    }

    public IReadOnlyList<string> TargetItems()
    {
        var items = new List<string>();
        foreach (var target in Targets)
            items.Add(target.Form + " → " + target.Format + " · " + target.Profile + " · " + (target.Required ? "required" : "optional"));
        if (Targets.Count == 0) items.Add(CoreUxText.Get("UxCode_OrderDetailView_016"));
        return items;
    }

    public IReadOnlyList<string> GateItems()
    {
        var items = new List<string>();
        foreach (var gate in Gates) items.Add(gate.Id + " · " + gate.Mode);
        if (Gates.Count == 0) items.Add(CoreUxText.Get("UxCode_OrderDetailView_017"));
        return items;
    }

    public IReadOnlyList<string> RunItems()
    {
        var items = new List<string>();
        foreach (var run in Runs)
            items.Add(run.RunDir + " · run_id " + run.RunId + " · revision " + run.Revision);
        if (Runs.Count == 0) items.Add(CoreUxText.Get("UxCode_OrderDetailView_018"));
        return items;
    }

    public IReadOnlyList<string> HistoryItems()
    {
        var items = new List<string>();
        foreach (var item in History)
            items.Add(item.At + " · " + item.Actor + " · " + item.Action + " · r" + item.Revision + (item.Detail.Length > 0 ? " · " + item.Detail : ""));
        return items;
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
            new OrderStepView("draft", CoreUxText.Get("UxCode_OrderDetailView_019"), draftStatus, "revision " + revision),
            new OrderStepView("released", CoreUxText.Get("UxCode_OrderDetailView_020"), releasedStatus, releaseDigest is { Length: > 0 } digest ? "release_digest " + ShortDigest(digest) : CoreUxText.Get("UxCode_OrderDetailView_021")),
            new OrderStepView("closed", CoreUxText.Get("UxCode_OrderDetailView_022"), closedStatus, state is OrderState.Closed or OrderState.Archived ? CoreUxText.Get("UxCode_OrderDetailView_023") : CoreUxText.Get("UxCode_OrderDetailView_024")),
            new OrderStepView("archived", CoreUxText.Get("UxCode_OrderDetailView_025"), archivedStatus, state == OrderState.Archived ? CoreUxText.Get("UxCode_OrderDetailView_026") : CoreUxText.Get("UxCode_OrderDetailView_027")),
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
            items.Add(new OrderEvidenceView("input", input.Slot, (input.Uri is { Length: > 0 } ? input.Uri : CoreUxText.Get("UxCode_OrderDetailView_014")) + " · digest=" + (input.Digest is { Length: > 0 } ? input.Digest : "—")));
        if (view.ReleaseDigest is { Length: > 0 } digest)
            items.Add(new OrderEvidenceView("release", "release_digest", digest));
        if (view.LastError is { } error)
            items.Add(new OrderEvidenceView("error", error.Code, error.Message + (error.Fix.Length > 0 ? " · fix: " + error.Fix : "")));
        return items;
    }

    private static string ShortDigest(string value) => value.Length > 12 ? value[..12] + "…" : value;
}