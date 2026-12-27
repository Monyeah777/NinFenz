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
            ? (row.State == OrderState.Archived ? CoreUxText.Get("UxCode_OrderList_Archived") : CoreUxText.Get("UxCode_OrderList_NextPrefix") + NextActionLabel(row.NextAction))
            : (row.State == OrderState.Archived ? CoreUxText.Get("UxCode_OrderList_ArchivedRevisionPrefix") + row.Revision : CoreUxText.Get("UxCode_OrderList_NextPrefix") + NextActionLabel(row.NextAction) + " · r" + row.Revision);
        var action = status switch
        {
            OrderListStatus.Closed or OrderListStatus.Archived => shareSafe ? CoreUxText.Get("UxCode_OrderList_Open") : CoreUxText.Get("UxCode_OrderList_ViewEvidence"),
            OrderListStatus.Blocked => CoreUxText.Get("UxCode_OrderList_ViewReason"),
            _ => CoreUxText.Get("UxCode_OrderList_ContinueArrow"),
        };
        var address = shareSafe ? "" : "nf://order/" + row.Id.Value;
        var automation = label + CoreUxText.Get("UxCode_OrderList_SepComma") + row.Title + CoreUxText.Get("UxCode_OrderList_SepComma") + subtitle + CoreUxText.Get("UxCode_OrderList_AutomationUpdatedSep") + updated + CoreUxText.Get("UxCode_OrderList_SepComma") + action;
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
        "bind_inputs" => CoreUxText.Get("UxCode_OrderList_ActionBindInputs"),
        "fill_inputs" => CoreUxText.Get("UxCode_OrderList_ActionFillInputs"),
        "bind_recipe" => CoreUxText.Get("UxCode_OrderList_ActionBindRecipe"),
        "add_target" => CoreUxText.Get("UxCode_OrderList_ActionAddTarget"),
        "release" => CoreUxText.Get("UxCode_OrderList_ActionRelease"),
        "run" => CoreUxText.Get("UxCode_OrderList_ActionRun"),
        "inspect_runs" => CoreUxText.Get("UxCode_OrderList_ActionInspectRuns"),
        "archive" => CoreUxText.Get("UxCode_OrderList_ActionArchive"),
        "none" => CoreUxText.Get("UxCode_OrderList_ActionNone"),
        _ => CoreUxText.Get("UxCode_OrderList_ActionInspectOrder"),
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
        if (diff.TotalMinutes < 1) return CoreUxText.Get("UxCode_OrderList_TimeJustNow");
        if (diff.TotalHours < 1) return ((int)diff.TotalMinutes) + CoreUxText.Get("UxCode_OrderList_TimeMinutesAgoSuffix");
        if (diff.TotalHours < 24) return ((int)diff.TotalHours) + CoreUxText.Get("UxCode_OrderList_TimeHoursAgoSuffix");
        if (diff.TotalHours < 48) return CoreUxText.Get("UxCode_OrderList_TimeYesterday");
        return parsed.ToLocalTime().ToString("MM-dd", CultureInfo.InvariantCulture);
    }
}
