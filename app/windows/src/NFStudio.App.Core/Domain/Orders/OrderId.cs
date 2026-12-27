namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：生产单 id 的领域值。合法性对齐 nf-production-order/1 schema（^po_[a-z0-9][a-z0-9-]{1,62}$）。</summary>
public readonly record struct OrderId
{
    public string Value { get; }

    private OrderId(string value) => Value = value;

    public static bool TryParse(string? value, out OrderId id)
    {
        id = default;
        if (string.IsNullOrEmpty(value) || !value.StartsWith("po_", StringComparison.Ordinal)) return false;
        if (value.Length < 5 || value.Length > 66) return false;
        for (var i = 3; i < value.Length; i++)
        {
            var ch = value[i];
            var ok = (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || (i > 3 && ch == '-');
            if (!ok) return false;
        }
        id = new OrderId(value);
        return true;
    }

    public static OrderId Parse(string? value)
    {
        if (TryParse(value, out var id)) return id;
        throw new OrderParseException("$.id", CoreUxText.Get("UxCode_CoreB_OrderId_001") + (value ?? "null"));
    }

    public override string ToString() => Value ?? "";
}
