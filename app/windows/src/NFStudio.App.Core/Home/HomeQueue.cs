using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core;

/// <summary>主页「待我处理」的一条：只读展示，不改生产单。</summary>
public sealed record HomeQueueItem(
    string Title,
    string StatusLabel,
    string ActionText,
    string UpdatedText,
    string Path,
    string AutomationName,
    OrderListStatus Status,
    DateTimeOffset UpdatedAt);

public sealed record HomeQueueResult(IReadOnlyList<HomeQueueItem> Items, int PendingCount, int TotalCount)
{
    public int MoreCount => PendingCount > Items.Count ? PendingCount - Items.Count : 0;
    public bool HasMore => MoreCount > 0;
}

/// <summary>
/// Reuse the card status. Closed and archived records leave the active queue.
/// </summary>
public static class HomeQueue
{
    public const int DefaultTake = 3;

    public static HomeQueueResult Build(IReadOnlyList<OrderRowView> rows, int take = DefaultTake, DateTimeOffset? now = null)
    {
        var at = now ?? DateTimeOffset.Now;
        var pending = new List<HomeQueueItem>();
        foreach (var row in rows)
        {
            if (row is null) continue;
            var card = OrderListPresentation.Card(row, at);
            if (card.Status is OrderListStatus.Closed or OrderListStatus.Archived) continue;
            var item = new HomeQueueItem(
                card.Title,
                card.StatusLabel,
                card.ActionText,
                card.UpdatedText,
                card.Path,
                HomeCopy.QueueItemAutomation(card.Title, card.StatusLabel, card.Subtitle),
                card.Status,
                card.UpdatedAtValue);
            pending.Add(item);
        }
        var ordered = pending
            .OrderBy(i => Priority(i.Status))
            .ThenByDescending(i => i.UpdatedAt)
            .ThenBy(i => i.Path, StringComparer.OrdinalIgnoreCase)
            .ToList();
        var count = take < 1 ? DefaultTake : take;
        return new HomeQueueResult(ordered.Take(count).ToList(), ordered.Count, rows.Count);
    }

    public static int Priority(OrderListStatus status) => status switch
    {
        OrderListStatus.Blocked => 0,
        OrderListStatus.NeedsInput => 1,
        OrderListStatus.Draft => 2,
        OrderListStatus.Ready or OrderListStatus.HasRuns => 3,
        _ => 4,
    };
}
