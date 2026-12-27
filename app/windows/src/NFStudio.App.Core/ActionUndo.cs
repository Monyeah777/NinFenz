using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>
/// UX P1-2：从 V6-47 动作 journal 投影出「下一步可撤销 / 可重做」的候选（纯逻辑，无 WinUI 依赖）。
/// 投影规则与核心 project_journal 一致：preview → previewed；apply/redo → applied；undo → undone；reject → rejected。
/// 全局撤销选「最近一次 apply/redo 事件」的 applied 动作；重做选「最近一次 undo 事件」的 undone 动作。
/// 这只是选择建议：写门（confirm=true）、before/after 摘要复核与顺序约束仍由 core 的 action-undo/action-redo 决定。
/// </summary>
public sealed record ActionUndoCandidate(
    string ActionId,
    string SessionId,
    string Kind,
    string TargetPath,
    string Summary,
    string Status,
    long Seq);

/// <summary>一个会话的 journal（action-journal 的 result，已转为 JsonElement）。</summary>
public sealed record ActionJournalInput(string SessionId, JsonElement Journal);

/// <summary>壳层需要的一次撤销/重做快照。</summary>
public sealed class ActionUndoState
{
    public static ActionUndoState Empty { get; } = new(null, null, 0, 0, 0);

    public ActionUndoState(ActionUndoCandidate? undo, ActionUndoCandidate? redo, int appliedCount, int undoneCount, int sessionCount)
    {
        Undo = undo;
        Redo = redo;
        AppliedCount = appliedCount;
        UndoneCount = undoneCount;
        SessionCount = sessionCount;
    }

    public ActionUndoCandidate? Undo { get; }
    public ActionUndoCandidate? Redo { get; }
    public int AppliedCount { get; }
    public int UndoneCount { get; }
    public int SessionCount { get; }
    public bool CanUndo => Undo is not null;
    public bool CanRedo => Redo is not null;

    /// <summary>状态栏一句话（本地化；不含内部编号/digest 术语）。</summary>
    public string StatusText => ActionUndoCopy.Status(this);
}

/// <summary>纯函数：会话列表 → 候选会话 id；journal 集合 → ActionUndoState。</summary>
public static class ActionUndoPlanner
{
    /// <summary>一次刷新最多读多少个会话的 journal（按 updated_at 倒序，新的优先）。</summary>
    public const int DefaultMaxSessions = 12;

    private sealed class Acc
    {
        public string ActionId = "";
        public string SessionId = "";
        public string Kind = "";
        public string TargetPath = "";
        public string Summary = "";
        public string Status = "previewed";
        public long ApplySeq;
        public long UndoSeq;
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

    /// <summary>
    /// 从 action-sessions（nf-action-session-list/1）里选有 applied/undone 的会话：
    /// 先按 updated_at 倒序，再按 session_id 倒序（确定性），最多 maxSessions 个。
    /// 只看 sessions[]；invalid[] 被核心标记的会话不读。
    /// </summary>
    public static IReadOnlyList<string> CandidateSessionIds(JsonElement sessionsResult, int maxSessions = DefaultMaxSessions)
        => CandidateSessionIds(ActionUndoInputFactory.Sessions(sessionsResult), maxSessions);

    /// <summary>A-02：typed 会话表 → 候选 id（与旧 JsonElement 读取同一规则：applied/undone 任一 > 0 才入选）。</summary>
    public static IReadOnlyList<string> CandidateSessionIds(ActionSessionListView? sessions, int maxSessions)
    {
        if (sessions is null) return Array.Empty<string>();
        var rows = new List<(string Id, string Updated)>();
        foreach (var s in sessions.Sessions)
        {
            if (s.SessionId.Length == 0) continue;
            if (s.Applied <= 0 && s.Undone <= 0) continue;
            rows.Add((s.SessionId, s.UpdatedAt));
        }
        return rows
            .OrderByDescending(r => r.Updated, StringComparer.Ordinal)
            .ThenByDescending(r => r.Id, StringComparer.Ordinal)
            .Take(Math.Max(0, maxSessions))
            .Select(r => r.Id)
            .ToList();
    }

    /// <summary>把若干 journal 投影成一个可撤销/可重做快照；坏数据跳过，不抛异常。</summary>
    public static ActionUndoState FromJournals(IEnumerable<ActionJournalInput>? journals)
    {
        var actions = new Dictionary<string, Acc>(StringComparer.Ordinal);
        var sessions = new HashSet<string>(StringComparer.Ordinal);
        if (journals is not null)
        {
            foreach (var input in journals)
            {
                if (input is null || string.IsNullOrWhiteSpace(input.SessionId)) continue;
                if (input.Journal.ValueKind != JsonValueKind.Object) continue;
                if (!input.Journal.TryGetProperty("entries", out var entries) || entries.ValueKind != JsonValueKind.Array) continue;
                sessions.Add(input.SessionId);
                foreach (var entry in entries.EnumerateArray()) ApplyEntry(actions, input.SessionId, entry);
            }
        }

        var applied = actions.Values.Where(a => a.Status == "applied")
            .OrderByDescending(a => a.ApplySeq).ThenByDescending(a => a.SessionId, StringComparer.Ordinal)
            .ThenByDescending(a => a.ActionId, StringComparer.Ordinal).ToList();
        var undone = actions.Values.Where(a => a.Status == "undone")
            .OrderByDescending(a => a.UndoSeq).ThenByDescending(a => a.SessionId, StringComparer.Ordinal)
            .ThenByDescending(a => a.ActionId, StringComparer.Ordinal).ToList();
        return new ActionUndoState(
            applied.Count > 0 ? ToCandidate(applied[0], applied[0].ApplySeq) : null,
            undone.Count > 0 ? ToCandidate(undone[0], undone[0].UndoSeq) : null,
            applied.Count, undone.Count, sessions.Count);
    }

    private static ActionUndoCandidate ToCandidate(Acc a, long seq)
        => new(a.ActionId, a.SessionId, a.Kind, a.TargetPath, a.Summary, a.Status, seq);

    private static void ApplyEntry(Dictionary<string, Acc> actions, string sessionId, JsonElement entry)
    {
        if (entry.ValueKind != JsonValueKind.Object) return;
        var ev = Str(entry, "event");
        var aid = Str(entry, "action_id");
        if (aid.Length == 0) return;
        var seq = Num(entry, "seq");
        if (ev == "preview")
        {
            var payload = Child(entry, "payload");
            if (payload is null) return;
            var action = Child(payload.Value, "action");
            if (action is null) return;
            // 只读 kind（query/validate）不写 journal：journaled=false 的 preview 不进入撤销栈。
            if (IsFalse(action.Value, "journaled")) return;
            var target = Child(action.Value, "target");
            var preview = Child(action.Value, "preview");
            actions[aid] = new Acc
            {
                ActionId = aid,
                SessionId = sessionId,
                Kind = Str(action.Value, "kind"),
                TargetPath = target is null ? "" : Str(target.Value, "path"),
                Summary = preview is null ? "" : Str(preview.Value, "summary"),
                Status = "previewed",
            };
            return;
        }
        if (!actions.TryGetValue(aid, out var known)) return;
        switch (ev)
        {
            case "apply":
            case "redo":
                known.Status = "applied";
                known.ApplySeq = seq;
                break;
            case "undo":
                known.Status = "undone";
                known.UndoSeq = seq;
                break;
            case "reject":
                known.Status = "rejected";
                break;
        }
    }

    private static JsonElement? Child(JsonElement obj, string name)
        => obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var v) ? v : null;

    private static bool IsFalse(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var v)) return false;
        if (v.ValueKind == JsonValueKind.False) return true;
        return v.ValueKind == JsonValueKind.String && string.Equals(v.GetString(), "false", StringComparison.OrdinalIgnoreCase);
    }
}

/// <summary>壳层撤销/重做/保存状态的本地化文案（CoreUxText → zh-CN/en-US Resources.resw）。</summary>
public static class ActionUndoCopy
{
    public static string KindLabel(string kind) => kind switch
    {
        "slot-edit" => CoreUxText.Get("UxCode_CoreA_ActionUndo_001"),
        "block-rewrite" => CoreUxText.Get("UxCode_CoreA_ActionUndo_002"),
        "suggestion-insert" => CoreUxText.Get("UxCode_CoreA_ActionUndo_003"),
        _ => CoreUxText.Get("UxCode_CoreA_ActionUndo_004"),
    };

    public static string Label(ActionUndoCandidate c)
        => string.IsNullOrWhiteSpace(c.TargetPath) ? KindLabel(c.Kind) : KindLabel(c.Kind) + " · " + c.TargetPath;

    public static string UndoButton() => CoreUxText.Get("UxCode_CoreA_ActionUndo_005");
    public static string RedoButton() => CoreUxText.Get("UxCode_CoreA_ActionUndo_006");
    public static string HistoryLink() => CoreUxText.Get("UxCode_CoreA_ActionUndo_007");
    public static string RefreshLink() => "↻";

    public static string UndoTooltip(ActionUndoState s)
        => s.CanUndo
            ? CoreUxText.Get("UxCode_CoreA_ActionUndo_008") + Label(s.Undo!)
            : CoreUxText.Get("UxCode_CoreA_ActionUndo_009");

    public static string RedoTooltip(ActionUndoState s)
        => s.CanRedo
            ? CoreUxText.Get("UxCode_CoreA_ActionUndo_010") + Label(s.Redo!)
            : CoreUxText.Get("UxCode_CoreA_ActionUndo_011");

    public static string Status(ActionUndoState s)
    {
        if (s.CanUndo) return CoreUxText.Get("UxCode_CoreA_ActionUndo_012") + Label(s.Undo!);
        if (s.CanRedo) return CoreUxText.Get("UxCode_CoreA_ActionUndo_013") + Label(s.Redo!);
        return CoreUxText.Get("UxCode_CoreA_ActionUndo_014");
    }

    public static string Undone(ActionUndoCandidate c)
        => CoreUxText.Get("UxCode_CoreA_ActionUndo_015") + Label(c) + CoreUxText.Get("UxCode_CoreA_ActionUndo_016");

    public static string Redone(ActionUndoCandidate c)
        => CoreUxText.Get("UxCode_CoreA_ActionUndo_017") + Label(c);

    public static string NothingToUndo() => CoreUxText.Get("UxCode_CoreA_ActionUndo_014");
    public static string NothingToRedo() => CoreUxText.Get("UxCode_CoreA_ActionUndo_018");
    public static string CoreNotReady() => CoreUxText.Get("UxCode_CoreA_ActionUndo_019");
    public static string Busy() => CoreUxText.Get("UxCode_CoreA_ActionUndo_020");

    public static string Failed(string code, string message)
    {
        var text = string.IsNullOrWhiteSpace(message) ? (code ?? "") : (code ?? "") + " · " + message;
        return CoreUxText.Get("UxCode_CoreA_ActionUndo_021") + text;
    }

    public static string HistoryTooltip() => CoreUxText.Get("UxCode_CoreA_ActionUndo_022");
    public static string RefreshTooltip() => CoreUxText.Get("UxCode_CoreA_ActionUndo_023");

    // ----- 保存状态（我的动作编辑器）：Idle / Dirty / Saving / Saved / Failed -----
    public static string SaveDirty() => CoreUxText.Get("UxCode_CoreA_ActionUndo_024");
    public static string SaveSaving() => CoreUxText.Get("UxCode_CoreA_ActionUndo_025");
    public static string SaveSaved() => CoreUxText.Get("UxCode_CoreA_ActionUndo_026");

    public static string SaveSavedDetail(string detail)
        => string.IsNullOrWhiteSpace(detail) ? SaveSaved() : CoreUxText.Format("UxCode_CoreA_ActionUndo_SaveSavedDetailFormat", detail);

    public static string SaveFailed(string detail)
        => string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_CoreA_ActionUndo_027") : CoreUxText.Get("UxCode_CoreA_ActionUndo_028") + detail;
}
