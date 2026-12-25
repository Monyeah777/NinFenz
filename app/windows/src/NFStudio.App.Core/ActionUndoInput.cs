using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>A-02：action-sessions 的一行（只留候选选择需要的 session_id / updated_at / applied / undone）。</summary>
public sealed record ActionSessionRowView(string SessionId, string UpdatedAt, long Applied, long Undone);

/// <summary>A-02：action-sessions 响应的 typed 会话表；空表与“不是对象/没有 sessions 数组”不可区分时一律为空。</summary>
public sealed class ActionSessionListView
{
    public IReadOnlyList<ActionSessionRowView> Sessions { get; init; } = Array.Empty<ActionSessionRowView>();

    public static ActionSessionListView Empty { get; } = new();
}

/// <summary>A-02：CoreClient JSON 信封 → ActionUndo 输入的唯一边界；壳层不再接触 JSON 类型。
/// 读取语义逐条对齐旧 ActionUndoPlanner 内的 JsonElement 读取：非对象键给空串/0，数字给 long（double 截断），其余跳过。</summary>
public static class ActionUndoInputFactory
{
    /// <summary>action-sessions 响应 → typed 会话表；Result 为 null（与成功但空结果区分）返回 null，由调用方走旧空态分支。</summary>
    public static ActionSessionListView? Sessions(CoreResponse response)
    {
        if (response.Result is null) return null;
        return Sessions(JsonSerializer.SerializeToElement(response.Result));
    }

    public static ActionSessionListView Sessions(JsonElement sessionsResult)
    {
        var rows = new List<ActionSessionRowView>();
        if (sessionsResult.ValueKind != JsonValueKind.Object) return ActionSessionListView.Empty;
        if (!sessionsResult.TryGetProperty("sessions", out var arr) || arr.ValueKind != JsonValueKind.Array)
            return ActionSessionListView.Empty;
        foreach (var s in arr.EnumerateArray())
        {
            if (s.ValueKind != JsonValueKind.Object) continue;
            var id = Str(s, "session_id");
            if (id.Length == 0) continue;
            rows.Add(new ActionSessionRowView(id, Str(s, "updated_at"), Num(s, "applied"), Num(s, "undone")));
        }
        return new ActionSessionListView { Sessions = rows };
    }

    /// <summary>journal 响应 → ActionJournalInput；旧语义是 Ok && Result is not null 才入列，否则 null。</summary>
    public static ActionJournalInput? Journal(string sessionId, CoreResponse response)
    {
        if (!response.Ok || response.Result is null) return null;
        return new ActionJournalInput(sessionId, JsonSerializer.SerializeToElement(response.Result));
    }

    private static string Str(JsonElement obj, string name)
        => obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() ?? ""
            : "";

    private static long Num(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var v)) return 0;
        if (v.ValueKind != JsonValueKind.Number) return 0;
        if (v.TryGetInt64(out var l)) return l;
        if (v.TryGetDouble(out var d)) return (long)d;
        return 0;
    }
}
