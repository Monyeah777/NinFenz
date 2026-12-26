using System.Globalization;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>UX P0-3：列表徽标的展示状态（派生展示，不是新的持久状态）。</summary>
public enum OrderListStatus
{
    NeedsInput,
    Draft,
    HasRuns,
    Blocked,
    Closed,
    Archived,
    Ready,
}

/// <summary>列表行卡片：把 typed <see cref="OrderRowView"/> 转成用户语言的列（标题/徽标/进度/更新/主操作）。</summary>
public sealed record OrderListRow(
    OrderRowView Source,
    OrderListStatus Status,
    string StatusLabel,
    string StatusGlyph,
    string Title,
    string Subtitle,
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
        var (status, glyph) = Classify(row);
        var label = Label(status);
        var updatedAt = ParseUpdatedAt(row.UpdatedAt);
        var updated = RelativeTime(updatedAt, row.UpdatedAt, now);
        var subtitle = shareSafe
            ? (row.State == OrderState.Archived ? "已归档" : "下一步：" + NextActionLabel(row.NextAction))
            : (row.State == OrderState.Archived ? "已归档 · r" + row.Revision : "下一步：" + NextActionLabel(row.NextAction) + " · r" + row.Revision);
        var action = status switch
        {
            OrderListStatus.Closed or OrderListStatus.Archived => shareSafe ? "打开" : "查看证据",
            OrderListStatus.Blocked => "查看原因 →",
            _ => "继续 →",
        };
        var address = shareSafe ? "" : "nf://order/" + row.Id.Value;
        var automation = label + "，" + row.Title + "，" + subtitle + "，更新 " + updated + "，" + action;
        return new OrderListRow(row, status, label, glyph, row.Title, subtitle, updated, action, address, automation, updatedAt);
    }

    private static (OrderListStatus Status, string Glyph) Classify(OrderRowView row) =>
        (row.State, row.NextAction) switch
        {
            (OrderState.Archived, _) => (OrderListStatus.Archived, "▤"),
            (OrderState.Closed, _) => (OrderListStatus.Closed, "■"),
            (OrderState.Released, "run") => (OrderListStatus.Ready, "○"),
            (OrderState.Released, "inspect_runs") => (OrderListStatus.HasRuns, "≡"),
            (OrderState.Draft, "bind_inputs" or "fill_inputs" or "bind_recipe" or "add_target") =>
                (OrderListStatus.NeedsInput, "●"),
            (OrderState.Draft, "release") => (OrderListStatus.Draft, "○"),
            _ => (OrderListStatus.Blocked, "⚠"),
        };

    internal static string Label(OrderListStatus status) =>
        status switch
        {
            OrderListStatus.NeedsInput => CoreUxText.Get("UxCode_Studio_NeedsInput"),
            OrderListStatus.Draft => CoreUxText.Get("UxCode_Studio_Draft"),
            OrderListStatus.HasRuns => CoreUxText.Get("UxCode_Studio_HasRuns"),
            OrderListStatus.Closed => CoreUxText.Get("UxCode_Studio_Closed"),
            OrderListStatus.Archived => CoreUxText.Get("UxCode_Studio_Archived"),
            OrderListStatus.Ready => CoreUxText.Get("UxCode_Studio_Ready"),
            _ => CoreUxText.Get("UxCode_Studio_Blocked"),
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
