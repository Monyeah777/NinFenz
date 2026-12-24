namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：nf-production-order/1 的 typed 读视图（不含 JSON 类型，UI/VM 只依赖它）。</summary>
public sealed record OrderView(
    OrderId Id,
    string Title,
    OrderState State,
    long Revision,
    string CreatedAt,
    string UpdatedAt,
    IReadOnlyList<OrderInputView> Inputs,
    OrderRecipeView? Recipe,
    IReadOnlyList<OrderTargetView> Targets,
    IReadOnlyList<OrderGateView> Gates,
    IReadOnlyList<OrderRunRefView> Runs,
    IReadOnlyList<OrderHistoryEventView> History,
    string? ReleaseDigest,
    OrderErrorView? LastError)
{
    /// <summary>核心派生（core production_order::next_action），不落盘、不成为第二真相。</summary>
    public string NextAction => OrderTransitions.NextAction(this);
}

public sealed record OrderInputView(string Slot, string? Uri, string? Digest, string Kind);

public sealed record OrderRecipeView(string Id, string Version, string Digest);

public sealed record OrderTargetView(string Form, string Format, string Profile, bool Required);

public sealed record OrderGateView(string Id, string Mode);

public sealed record OrderRunRefView(string RunId, long Revision, string RunDir);

public sealed record OrderHistoryEventView(string At, string Actor, string Action, string Detail, long Revision);

public sealed record OrderErrorView(string Code, string Message, string Fix, string At);
