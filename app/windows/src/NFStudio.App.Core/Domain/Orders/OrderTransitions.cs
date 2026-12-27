namespace NFStudio.App.Core.Domain.Orders;

/// <summary>对生产单的领域动作（与 core order-* 纯变换一一对应）。</summary>
public enum OrderAction
{
    Edit,
    Release,
    Revise,
    Close,
    Archive,
    RecordRun,
}

public sealed class OrderTransitionException : Exception
{
    public OrderState From { get; }
    public OrderAction Action { get; }

    public OrderTransitionException(OrderState from, OrderAction action)
        : base(CoreUxText.Get("UxCode_CoreB_OrderTransitions_001") + OrderStates.ToWire(from) + CoreUxText.Get("UxCode_CoreB_OrderTransitions_002") + action)
    {
        From = from;
        Action = action;
    }
}

/// <summary>A-02：状态迁移规则，对齐 core production_order：draft→released→closed→archived，released→draft（revise）。</summary>
public static class OrderTransitions
{
    private static readonly OrderAction[] All =
    {
        OrderAction.Edit, OrderAction.Release, OrderAction.Revise,
        OrderAction.Close, OrderAction.Archive, OrderAction.RecordRun,
    };

    public static IReadOnlyList<OrderAction> AllActions => All;

    public static bool IsAllowed(OrderState from, OrderAction action) => action switch
    {
        OrderAction.Edit => from == OrderState.Draft,
        OrderAction.Release => from == OrderState.Draft,
        OrderAction.Revise => from == OrderState.Released,
        OrderAction.Close => from == OrderState.Released,
        OrderAction.Archive => from is OrderState.Draft or OrderState.Closed,
        OrderAction.RecordRun => from == OrderState.Released,
        _ => false,
    };

    public static IReadOnlyList<OrderAction> AllowedActions(OrderState from) =>
        All.Where(action => IsAllowed(from, action)).ToArray();

    /// <summary>close 还需要非空 reason（由调用方/核心校验）；这里只声明该动作需要理由。</summary>
    public static bool RequiresReason(OrderAction action) => action == OrderAction.Close;

    /// <summary>返回迁移后的状态；revise 的 revision+1 与快照由写路径负责，不在此纯函数里隐藏副作用。</summary>
    public static OrderState Apply(OrderState from, OrderAction action)
    {
        if (!IsAllowed(from, action)) throw new OrderTransitionException(from, action);
        return action switch
        {
            OrderAction.Release => OrderState.Released,
            OrderAction.Revise => OrderState.Draft,
            OrderAction.Close => OrderState.Closed,
            OrderAction.Archive => OrderState.Archived,
            _ => from,
        };
    }

    /// <summary>与 core production_order::next_action 同规则；只派生，不写回订单。</summary>
    public static string NextAction(OrderView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        switch (view.State)
        {
            case OrderState.Draft:
                if (view.Inputs is not { Count: > 0 }) return "bind_inputs";
                if (view.Inputs.Any(input => input.Digest is null)) return "fill_inputs";
                if (view.Recipe is null) return "bind_recipe";
                if (view.Targets is null || !view.Targets.Any(target => target.Required)) return "add_target";
                return "release";
            case OrderState.Released:
                return view.Runs is { Count: > 0 } ? "inspect_runs" : "run";
            case OrderState.Closed:
                return "archive";
            case OrderState.Archived:
                return "none";
            default:
                return "invalid";
        }
    }
}
