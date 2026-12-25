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

/// <summary>壳层撤销/重做/保存状态的本地化文案（中文基线，英文直接内联；不进 Localization 大词典以避开成员块棘轮）。</summary>
public static class ActionUndoCopy
{
    private static string L(string zh, string en) => Localization.IsEnglish ? en : zh;

    public static string KindLabel(string kind) => kind switch
    {
        "slot-edit" => L("编辑槽位", "Edit slot"),
        "block-rewrite" => L("改写块", "Rewrite block"),
        "suggestion-insert" => L("插入建议", "Insert suggestion"),
        _ => L("动作", "Action"),
    };

    public static string Label(ActionUndoCandidate c)
        => string.IsNullOrWhiteSpace(c.TargetPath) ? KindLabel(c.Kind) : KindLabel(c.Kind) + " · " + c.TargetPath;

    public static string UndoButton() => L("↶ 撤销", "↶ Undo");
    public static string RedoButton() => L("↷ 重做", "↷ Redo");
    public static string HistoryLink() => L("我的动作", "My Actions");
    public static string RefreshLink() => L("↻", "↻");

    public static string UndoTooltip(ActionUndoState s)
        => s.CanUndo
            ? L("撤销（Ctrl+Z）：", "Undo (Ctrl+Z): ") + Label(s.Undo!)
            : L("撤销（Ctrl+Z）· 没有可撤销的动作", "Undo (Ctrl+Z) · nothing to undo");

    public static string RedoTooltip(ActionUndoState s)
        => s.CanRedo
            ? L("重做（Ctrl+Y）：", "Redo (Ctrl+Y): ") + Label(s.Redo!)
            : L("重做（Ctrl+Y）· 没有可重做的动作", "Redo (Ctrl+Y) · nothing to redo");

    public static string Status(ActionUndoState s)
    {
        if (s.CanUndo) return L("可撤销：", "Can undo: ") + Label(s.Undo!);
        if (s.CanRedo) return L("可重做：", "Can redo: ") + Label(s.Redo!);
        return L("没有可撤销的动作", "Nothing to undo");
    }

    public static string Undone(ActionUndoCandidate c)
        => L("已撤销：", "Undone: ") + Label(c) + (Localization.IsEnglish ? " (Ctrl+Y redo)" : "（Ctrl+Y 可重做）");

    public static string Redone(ActionUndoCandidate c)
        => L("已重做：", "Redone: ") + Label(c);

    public static string NothingToUndo() => L("没有可撤销的动作", "Nothing to undo");
    public static string NothingToRedo() => L("没有可重做的动作", "Nothing to redo");
    public static string CoreNotReady() => L("核心尚未就绪，暂时不能撤销/重做", "Core not ready; undo/redo is unavailable");
    public static string Busy() => L("正在处理上一个撤销/重做请求…", "Previous undo/redo is still running…");

    public static string Failed(string code, string message)
    {
        var text = string.IsNullOrWhiteSpace(message) ? (code ?? "") : (code ?? "") + " · " + message;
        return L("撤销/重做失败：", "Undo/redo failed: ") + text;
    }

    public static string HistoryTooltip() => L("打开我的动作（保存的命名动作组合）", "Open My Actions (saved named action sets)");
    public static string RefreshTooltip() => L("刷新可撤销动作（读 action journal）", "Refresh undoable actions (read the action journal)");

    // ----- 保存状态（我的动作编辑器）：Idle / Dirty / Saving / Saved / Failed -----
    public static string SaveDirty() => L("未保存的修改", "Unsaved changes");
    public static string SaveSaving() => L("保存中…", "Saving…");
    public static string SaveSaved() => L("已保存", "Saved");

    public static string SaveSavedDetail(string detail)
        => string.IsNullOrWhiteSpace(detail) ? SaveSaved() : SaveSaved() + (Localization.IsEnglish ? ": " : "：") + detail;

    public static string SaveFailed(string detail)
        => string.IsNullOrWhiteSpace(detail) ? L("保存失败", "Save failed") : L("保存失败：", "Save failed: ") + detail;
}
