using System.Globalization;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>UX P0-3：列表徽标的展示状态（派生展示，不是新的持久状态）。</summary>
public enum OrderListStatus
{
    NeedsInput,
    Draft,
    Running,
    Blocked,
    Delivered,
}

/// <summary>列表行卡片：把 typed <see cref="OrderRowView"/> 转成用户语言的列（标题/徽标/进度/更新/主操作）。</summary>
public sealed record OrderListRow(
    OrderRowView Source,
    OrderListStatus Status,
    string StatusLabel,
    string StatusGlyph,
    string Title,
    string Subtitle,
    string ProgressText,
    double ProgressPercent,
    string UpdatedText,
    string ActionText,
    string AddressText,
    string AutomationName,
    DateTimeOffset UpdatedAtValue)
{
    public string Id => Source.Id.Value;
    public string Path => Source.Path;
}

/// <summary>UX P0-3：列表展示派生（next_action/状态 → 徽标、进度、下一步人话、相对时间、搜索匹配）。只读、无副作用。</summary>
public static class OrderListPresentation
{
    public static bool Matches(OrderRowView row, string query)
    {
        if (query.Length == 0) return true;
        var id = row.Id.Value;
        return row.Title.Contains(query, StringComparison.OrdinalIgnoreCase)
            || id.Contains(query, StringComparison.OrdinalIgnoreCase)
            || ("nf://order/" + id).Contains(query, StringComparison.OrdinalIgnoreCase)
            || row.Path.Contains(query, StringComparison.OrdinalIgnoreCase);
    }

    /// <param name="shareSafe">UX P2-4：截图模式下不复述修订号、证据入口与本机对象地址，只保留标题/状态/进度/下一步人话。</param>
    public static OrderListRow Card(OrderRowView row, DateTimeOffset now, bool shareSafe = false)
    {
        var (status, progress, glyph) = Classify(row);
        var label = Label(status);
        var updatedAt = ParseUpdatedAt(row.UpdatedAt);
        var updated = RelativeTime(updatedAt, row.UpdatedAt, now);
        var subtitle = shareSafe
            ? (row.State == OrderState.Archived ? "已归档" : "下一步：" + NextActionLabel(row.NextAction))
            : (row.State == OrderState.Archived ? "已归档 · r" + row.Revision : "下一步：" + NextActionLabel(row.NextAction) + " · r" + row.Revision);
        var action = status switch
        {
            OrderListStatus.Delivered => shareSafe ? "打开" : "查看证据",
            OrderListStatus.Blocked => "查看原因 →",
            _ => "继续 →",
        };
        var address = shareSafe ? "" : "nf://order/" + row.Id.Value;
        var automation = label + "，" + row.Title + "，进度 " + progress + "/5，" + subtitle + "，更新 " + updated + "，" + action;
        return new OrderListRow(row, status, label, glyph, row.Title, subtitle, progress + "/5", progress * 20.0, updated, action, address, automation, updatedAt);
    }

    private static (OrderListStatus Status, int Progress, string Glyph) Classify(OrderRowView row)
    {
        if (row.State is OrderState.Archived or OrderState.Closed) return (OrderListStatus.Delivered, 5, "✔");
        if (row.State == OrderState.Released)
        {
            return row.NextAction is "run" or "inspect_runs"
                ? (OrderListStatus.Running, 4, "▶")
                : (OrderListStatus.Blocked, 0, "⚠");
        }
        if (row.State != OrderState.Draft) return (OrderListStatus.Blocked, 0, "⚠");
        return row.NextAction switch
        {
            "bind_inputs" => (OrderListStatus.NeedsInput, 1, "●"),
            "fill_inputs" or "bind_recipe" => (OrderListStatus.NeedsInput, 2, "●"),
            "add_target" => (OrderListStatus.NeedsInput, 3, "●"),
            "release" => (OrderListStatus.Draft, 4, "○"),
            _ => (OrderListStatus.Blocked, 0, "⚠"),
        };
    }

    private static string Label(OrderListStatus status) => status switch
    {
        OrderListStatus.NeedsInput => "需要输入",
        OrderListStatus.Draft => "草稿",
        OrderListStatus.Running => "运行中",
        OrderListStatus.Blocked => "阻断",
        OrderListStatus.Delivered => "已交付",
        _ => "阻断",
    };

    internal static string NextActionLabel(string nextAction) => nextAction switch
    {
        "bind_inputs" => "绑定输入",
        "fill_inputs" => "补全输入",
        "bind_recipe" => "绑定做法",
        "add_target" => "添加目标",
        "release" => "释放",
        "run" => "运行",
        "inspect_runs" => "检查运行",
        "archive" => "归档",
        "none" => "无后续动作",
        _ => "检查生产单",
    };

    private static DateTimeOffset ParseUpdatedAt(string? text)
    {
        return DateTimeOffset.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out var parsed)
            ? parsed
            : DateTimeOffset.MinValue;
    }

    private static string RelativeTime(DateTimeOffset parsed, string raw, DateTimeOffset now)
    {
        if (parsed == DateTimeOffset.MinValue) return string.IsNullOrEmpty(raw) ? "—" : raw;
        var diff = now.ToUniversalTime() - parsed.ToUniversalTime();
        if (diff < TimeSpan.Zero) return parsed.ToLocalTime().ToString("MM-dd", CultureInfo.InvariantCulture);
        if (diff.TotalMinutes < 1) return "刚刚";
        if (diff.TotalHours < 1) return ((int)diff.TotalMinutes) + " 分钟前";
        if (diff.TotalHours < 24) return ((int)diff.TotalHours) + " 小时前";
        if (diff.TotalHours < 48) return "昨天";
        return parsed.ToLocalTime().ToString("MM-dd", CultureInfo.InvariantCulture);
    }
}
