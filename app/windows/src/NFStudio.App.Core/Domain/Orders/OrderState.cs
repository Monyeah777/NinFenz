namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：生产单状态（与 nf-production-order/1 的 state 一一对应）。</summary>
public enum OrderState
{
    Draft,
    Released,
    Closed,
    Archived,
}

public static class OrderStates
{
    public static bool TryParse(string? text, out OrderState state)
    {
        switch (text)
        {
            case "draft": state = OrderState.Draft; return true;
            case "released": state = OrderState.Released; return true;
            case "closed": state = OrderState.Closed; return true;
            case "archived": state = OrderState.Archived; return true;
            default: state = default; return false;
        }
    }

    public static string ToWire(OrderState state) => state switch
    {
        OrderState.Draft => "draft",
        OrderState.Released => "released",
        OrderState.Closed => "closed",
        OrderState.Archived => "archived",
        _ => throw new ArgumentOutOfRangeException(nameof(state), state, CoreUxText.Get("UxCode_CoreB_OrderState_001")),
    };
}
