using System.Text.Json;
using System.Text.Json.Nodes;
using System.Xml.Linq;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P1-2：动作 journal → 可撤销/可重做快照；壳层保存状态机。纯逻辑单测（不调用 native core）。</summary>
internal static class ActionUndoTests
{
    public static void Run(Action<bool, string> check)
    {
        var previousLanguage = Localization.Language;
        try
        {
            Localization.SetLanguage("zh-CN");
            Projection(check);
            SessionPick(check);
            Copy(check);
            SaveStatus(check);
            Localization.SetLanguage("en-US");
            WithEnglishCatalog(check);
        }
        catch (Exception ex)
        {
            check(false, "ActionUndoTests crashed: " + ex.Message);
        }
        finally
        {
            Localization.SetLanguage(previousLanguage);
            ShellActivity.Save.Reset();
        }
    }

    private static JsonArray ObjArray(params JsonObject[] items)
    {
        var arr = new JsonArray();
        foreach (var item in items) arr.Add(item);
        return arr;
    }

    private static JsonObject Ev(long seq, string ev, string aid)
        => new JsonObject { ["seq"] = seq, ["event"] = ev, ["action_id"] = aid };

    private static JsonObject Preview(long seq, string aid, string kind, string path, string summary, bool journaled = true)
    {
        var action = new JsonObject
        {
            ["action_id"] = aid,
            ["kind"] = kind,
            ["journaled"] = journaled,
            ["target"] = new JsonObject { ["path"] = path },
            ["preview"] = new JsonObject { ["summary"] = summary },
        };
        return new JsonObject
        {
            ["seq"] = seq,
            ["event"] = "preview",
            ["action_id"] = aid,
            ["payload"] = new JsonObject { ["action"] = action },
        };
    }

    private static ActionJournalInput Input(string sid, params JsonObject[] entries)
    {
        var journal = new JsonObject { ["session_id"] = sid, ["entries"] = ObjArray(entries) };
        return new ActionJournalInput(sid, JsonSerializer.SerializeToElement(journal));
    }

    private static ActionUndoState From(params ActionJournalInput[] inputs)
        => ActionUndoPlanner.FromJournals(inputs);

    private static bool HasInternalTerm(string value) =>
        value.Contains("V6-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("nf-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("digest", StringComparison.OrdinalIgnoreCase)
        || value.Contains("schema", StringComparison.OrdinalIgnoreCase);

    private static void Projection(Action<bool, string> check)
    {
        const string S1 = "as_0000000000000001";
        const string A1 = "aa_0000000000000001";
        const string A2 = "aa_0000000000000002";
        const string A3 = "aa_0000000000000003";

        var empty = From();
        check(!empty.CanUndo && !empty.CanRedo, "undo: no journals -> nothing to undo/redo");
        check(empty.StatusText.Contains("没有可撤销", StringComparison.Ordinal), "undo: empty status copy");
        check(ReferenceEquals(ActionUndoState.Empty, ActionUndoState.Empty), "undo: Empty is a singleton");

        var previewOnly = From(Input(S1, Preview(1, A1, "slot-edit", "drafts/doc.json", "slot-edit SLT-01")));
        check(!previewOnly.CanUndo && !previewOnly.CanRedo, "undo: previewed is not undoable");
        check(previewOnly.AppliedCount == 0, "undo: previewed not counted as applied");

        var applied = From(Input(S1,
            Preview(1, A1, "slot-edit", "drafts/doc.json", "slot-edit SLT-01"),
            Ev(2, "apply", A1)));
        check(applied.CanUndo && !applied.CanRedo, "undo: applied action is undoable");
        check(applied.Undo is not null && applied.Undo.ActionId == A1 && applied.Undo.SessionId == S1, "undo: candidate action/session id");
        check(applied.Undo is not null && applied.Undo.Kind == "slot-edit" && applied.Undo.TargetPath == "drafts/doc.json" && applied.Undo.Seq == 2, "undo: candidate kind/target/seq");
        check(applied.Undo is not null && applied.Undo.Status == "applied", "undo: candidate status applied");
        check(applied.StatusText.Contains("可撤销", StringComparison.Ordinal) && applied.StatusText.Contains("编辑槽位", StringComparison.Ordinal), "undo: status copy names kind");
        check(applied.StatusText.Contains("drafts/doc.json", StringComparison.Ordinal), "undo: status copy names target");
        check(!HasInternalTerm(applied.StatusText), "undo: status copy has no internal term");
        check(!HasInternalTerm(ActionUndoCopy.Label(applied.Undo!)), "undo: label has no internal term");

        // 两个 applied：取最近一次 apply 事件（seq 大者）。
        var two = From(Input(S1,
            Preview(1, A1, "slot-edit", "drafts/a.json", "a"),
            Ev(2, "apply", A1),
            Preview(3, A2, "block-rewrite", "drafts/b.json", "b"),
            Ev(4, "apply", A2)));
        check(two.Undo is not null && two.Undo.ActionId == A2 && two.Undo.Seq == 4, "undo: latest apply wins");
        check(two.AppliedCount == 2 && two.UndoneCount == 0, "undo: counts over applied actions");

        // undo 最近一个 → 下一个 applied 成为可撤销，刚撤销的可重做。
        var undone = From(Input(S1,
            Preview(1, A1, "slot-edit", "drafts/a.json", "a"),
            Ev(2, "apply", A1),
            Preview(3, A2, "block-rewrite", "drafts/b.json", "b"),
            Ev(4, "apply", A2),
            Ev(5, "undo", A2)));
        check(undone.Undo is not null && undone.Undo.ActionId == A1, "undo: after undo the earlier applied action is next");
        check(undone.Redo is not null && undone.Redo.ActionId == A2 && undone.Redo.Status == "undone" && undone.Redo.Seq == 5, "redo: undone action is redoable");
        check(undone.AppliedCount == 1 && undone.UndoneCount == 1, "undo: counts after undo");
        check(undone.StatusText.Contains("可撤销", StringComparison.Ordinal), "undo: status still prefers the undo hint");

        // redo 后回到 applied，重新成为可撤销（apply 事件 seq 更新）。
        var redone = From(Input(S1,
            Preview(1, A1, "slot-edit", "drafts/a.json", "a"),
            Ev(2, "apply", A1),
            Preview(3, A2, "block-rewrite", "drafts/b.json", "b"),
            Ev(4, "apply", A2),
            Ev(5, "undo", A2),
            Ev(6, "redo", A2)));
        check(redone.Undo is not null && redone.Undo.ActionId == A2 && redone.Undo.Seq == 6, "redo: redo makes the action undoable again with the later seq");
        check(redone.Redo is null, "redo: nothing left to redo");
        check(redone.UndoneCount == 0 && redone.AppliedCount == 2, "redo: counts after redo");

        // previewed / rejected 不进入撤销栈；rejected 的 apply 事件不应被当成 applied。
        var mixed = From(Input(S1,
            Preview(1, A1, "slot-edit", "drafts/a.json", "a"),
            Ev(2, "apply", A1),
            Preview(3, A2, "slot-edit", "drafts/a.json", "b"),
            Ev(4, "reject", A2),
            Preview(5, A3, "slot-edit", "drafts/a.json", "c")));
        check(mixed.Undo is not null && mixed.Undo.ActionId == A1, "undo: rejected/previewed excluded");
        check(mixed.AppliedCount == 1 && mixed.UndoneCount == 0, "undo: rejected/previewed not counted");

        // 只读 kind（journaled=false）不进撤销栈。
        var readOnly = From(Input(S1,
            Preview(1, A1, "validate", "drafts/a.json", "ro", journaled: false),
            Ev(2, "apply", A1)));
        check(!readOnly.CanUndo, "undo: non-journaled read-only preview is excluded");

        // 坏 journal：null / 缺 entries / 缺 payload.action / 缺 action_id 都不抛异常且被跳过。
        var malformedEntries = new JsonObject
        {
            ["seq"] = 1,
            ["event"] = "preview",
            ["action_id"] = A1,
            ["payload"] = new JsonObject { ["action"] = new JsonObject { ["kind"] = "slot-edit" } },
        };
        var malformed = From(
            new ActionJournalInput("as_0000000000000009", default),
            new ActionJournalInput("", default),
            new ActionJournalInput(S1, JsonSerializer.SerializeToElement(new JsonObject { ["entries"] = "not-an-array" })),
            new ActionJournalInput(S1, JsonSerializer.SerializeToElement(new JsonObject { ["entries"] = new JsonArray(malformedEntries) })));
        check(!malformed.CanUndo && !malformed.CanRedo, "undo: malformed journals are skipped without throwing");
        check(ActionUndoPlanner.FromJournals(null).CanUndo == false, "undo: null journal list is empty");

        // 多会话：全局取 apply/redo 事件 seq 最大者，并带上它自己的 session_id。
        const string S2 = "as_0000000000000002";
        var multi = From(
            Input(S1, Preview(1, A1, "slot-edit", "drafts/a.json", "a"), Ev(2, "apply", A1)),
            Input(S2, Preview(1, A2, "block-rewrite", "drafts/b.json", "b"), Ev(4, "apply", A2)));
        check(multi.Undo is not null && multi.Undo.ActionId == A2 && multi.Undo.SessionId == S2, "undo: latest apply across sessions wins");
        check(multi.SessionCount == 2 && multi.AppliedCount == 2, "undo: sessions/actions counted");
    }

    private static JsonObject SessionRow(string id, string updated, int applied, int undone)
        => new JsonObject { ["session_id"] = id, ["updated_at"] = updated, ["applied"] = applied, ["undone"] = undone };

    private static void SessionPick(Action<bool, string> check)
    {
        var sessions = new JsonObject
        {
            ["sessions"] = ObjArray(
                SessionRow("as_0000000000000001", "2026-12-18T01:00:00+08:00", 1, 0),
                SessionRow("as_0000000000000002", "2026-12-18T02:00:00+08:00", 0, 0),
                SessionRow("as_0000000000000003", "2026-12-18T03:00:00+08:00", 2, 1),
                SessionRow("as_0000000000000004", "2026-12-18T04:00:00+08:00", 0, 1)),
        };
        var sessionsElement = JsonSerializer.SerializeToElement(sessions);
        var picked = ActionUndoPlanner.CandidateSessionIds(sessionsElement);
        check(picked.Count == 3, "undo pick: only sessions with applied/undone, got " + picked.Count);
        check(picked[0] == "as_0000000000000004" && picked[1] == "as_0000000000000003" && picked[2] == "as_0000000000000001", "undo pick: newest updated_at first");
        check(ActionUndoPlanner.CandidateSessionIds(sessionsElement, 2).Count == 2, "undo pick: maxSessions cap");
        check(ActionUndoPlanner.CandidateSessionIds(sessionsElement, 0).Count == 0, "undo pick: zero cap -> empty");
        check(ActionUndoPlanner.CandidateSessionIds(default).Count == 0, "undo pick: undefined result -> empty");
        check(ActionUndoPlanner.CandidateSessionIds(JsonSerializer.SerializeToElement(new JsonObject())).Count == 0, "undo pick: no sessions array -> empty");
        check(ActionUndoPlanner.CandidateSessionIds(JsonSerializer.SerializeToElement(new JsonObject { ["sessions"] = new JsonArray() })).Count == 0, "undo pick: empty sessions -> empty");
    }

    private static void Copy(Action<bool, string> check)
    {
        // 全局文案里不出现内部术语（V6-xx / nf-* / digest / schema）。
        var copy = new[]
        {
            ActionUndoCopy.UndoButton(), ActionUndoCopy.RedoButton(), ActionUndoCopy.HistoryLink(),
            ActionUndoCopy.NothingToUndo(), ActionUndoCopy.NothingToRedo(), ActionUndoCopy.CoreNotReady(),
            ActionUndoCopy.Busy(), ActionUndoCopy.HistoryTooltip(), ActionUndoCopy.RefreshTooltip(),
            ActionUndoCopy.SaveDirty(), ActionUndoCopy.SaveSaving(), ActionUndoCopy.SaveSaved(),
            ActionUndoCopy.SaveFailed(""), ActionUndoCopy.Failed("", ""),
        };
        foreach (var text in copy) check(text.Length > 0 && !HasInternalTerm(text), "undo copy: non-empty, no internal term: " + text);
        check(ActionUndoCopy.SaveFailed("NF-MA-004").Contains("NF-MA-004", StringComparison.Ordinal), "undo copy: failure detail carries the core code");
        check(ActionUndoCopy.Failed("NF-ACT-020", "stale").Contains("NF-ACT-020", StringComparison.Ordinal), "undo copy: undo failure carries the core code");
        check(ActionUndoCopy.KindLabel("slot-edit") == "编辑槽位" && ActionUndoCopy.KindLabel("block-rewrite") == "改写块"
            && ActionUndoCopy.KindLabel("suggestion-insert") == "插入建议", "undo copy: kind labels");
        check(ActionUndoCopy.KindLabel("weird-kind") == "动作", "undo copy: unknown kind falls back to a plain label");

        var cand = new ActionUndoCandidate("aa_0000000000000001", "as_0000000000000001", "slot-edit", "drafts/doc.json", "s", "applied", 2);
        var state = new ActionUndoState(cand, null, 1, 0, 1);
        check(ActionUndoCopy.Status(state).Contains("slot-edit", StringComparison.Ordinal) == false, "undo copy: status does not show raw op names");
        check(ActionUndoCopy.Undone(cand).Contains("已撤销", StringComparison.Ordinal), "undo copy: undone text");
        check(ActionUndoCopy.Redone(cand).Contains("已重做", StringComparison.Ordinal), "undo copy: redone text");
        check(ActionUndoCopy.UndoTooltip(state).Contains("Ctrl+Z", StringComparison.Ordinal), "undo copy: tooltip mentions Ctrl+Z");
        check(ActionUndoCopy.RedoTooltip(state).Contains("Ctrl+Y", StringComparison.Ordinal), "undo copy: redo tooltip mentions Ctrl+Y");
    }

    /// <summary>App 在 en-US 资源语言下由 ResourceLoader 解析 CoreUxText；Core 测试默认只装 zh-CN，这里按同一份 en-US resw 模拟。</summary>
    private static void WithEnglishCatalog(Action<bool, string> check)
    {
        var previous = CoreUxText.Lookup;
        try
        {
            var path = FindResw("en-US") ?? throw new FileNotFoundException("en-US Resources.resw not found for Core tests");
            var map = XDocument.Load(path).Root?.Elements("data")
                .ToDictionary(d => d.Attribute("name")?.Value ?? "", d => d.Element("value")?.Value ?? "")
                ?? new Dictionary<string, string>();
            CoreUxText.Lookup = key => map.TryGetValue(key, out var value) ? value : key;
            EnglishCopy(check);
        }
        finally
        {
            CoreUxText.Lookup = previous;
        }
    }

    private static string? FindResw(string lang)
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
        {
            var dir = new DirectoryInfo(start);
            while (dir is not null)
            {
                var candidate = Path.Combine(dir.FullName, "app", "windows", "src", "NFStudio.App", "Strings", lang, "Resources.resw");
                if (File.Exists(candidate)) return candidate;
                dir = dir.Parent;
            }
        }
        return null;
    }

    private static void EnglishCopy(Action<bool, string> check)
    {
        check(ActionUndoCopy.KindLabel("slot-edit") == "Edit slot", "undo copy en: kind label");
        var cand = new ActionUndoCandidate("aa_0000000000000001", "as_0000000000000001", "block-rewrite", "drafts/doc.json", "s", "applied", 2);
        var state = new ActionUndoState(cand, null, 1, 0, 1);
        check(ActionUndoCopy.Status(state).Contains("Can undo", StringComparison.Ordinal), "undo copy en: status");
        check(ActionUndoCopy.SaveSaved() == "Saved" && ActionUndoCopy.SaveDirty() == "Unsaved changes", "undo copy en: save state");
        check(ActionUndoCopy.SaveSavedDetail("demo") == "Saved: demo", "undo copy en: saved detail");
        check(actionCopyAllEnglish(), "undo copy en: no CJK in main copy");
    }

    private static bool actionCopyAllEnglish()
    {
        static bool HasCjk(string s) => s.Any(ch => ch >= '\u4e00' && ch <= '\u9fff');
        return !HasCjk(ActionUndoCopy.UndoButton()) && !HasCjk(ActionUndoCopy.RedoButton())
            && !HasCjk(ActionUndoCopy.HistoryLink()) && !HasCjk(ActionUndoCopy.NothingToUndo())
            && !HasCjk(ActionUndoCopy.Undone(new ActionUndoCandidate("a", "s", "slot-edit", "t", "x", "applied", 1)))
            && !HasCjk(ActionUndoCopy.SaveDirty()) && !HasCjk(ActionUndoCopy.SaveSaving())
            && !HasCjk(ActionUndoCopy.SaveFailed("code")) && !HasCjk(ActionUndoCopy.Failed("code", "msg"));
    }

    private static void SaveStatus(Action<bool, string> check)
    {
        var tracker = new ShellSaveTracker();
        check(tracker.State.Phase == ShellSavePhase.Idle && tracker.State.Text.Length == 0, "save: starts idle with no text");
        check(!tracker.State.HasStatus, "save: idle has no status");
        var dirty = tracker.MarkDirty();
        check(dirty.Phase == ShellSavePhase.Dirty && dirty.Text == "未保存的修改" && dirty.HasStatus, "save: dirty text");
        var saving = tracker.BeginSave();
        check(saving.Phase == ShellSavePhase.Saving && saving.Text == "保存中…", "save: saving text");
        var saved = tracker.Succeed("demo");
        check(saved.Phase == ShellSavePhase.Saved && saved.Text == "已保存：demo", "save: saved text with detail");
        check(tracker.Succeed().Text == "已保存", "save: saved without detail");
        var failed = tracker.Fail("NF-MA-004");
        check(failed.Phase == ShellSavePhase.Failed && failed.Text.Contains("NF-MA-004", StringComparison.Ordinal), "save: failed text carries the code");
        check(tracker.Reset().Phase == ShellSavePhase.Idle && tracker.State.Text.Length == 0, "save: reset -> idle");

        // 静态总线：订阅者收到每次状态；Reset 也通知。
        var seen = new List<ShellSavePhase>();
        var journal = 0;
        void OnSave(ShellSaveState s) => seen.Add(s.Phase);
        Action onJournal = () => journal++;
        ShellActivity.SaveStateChanged += OnSave;
        ShellActivity.ActionJournalChanged += onJournal;
        try
        {
            ShellActivity.ResetSave();
            ShellActivity.ReportDirty();
            ShellActivity.ReportSaving();
            ShellActivity.ReportSaved("demo");
            ShellActivity.ReportSaveFailed("NF-MA-004");
            ShellActivity.ResetSave();
            check(seen.SequenceEqual(new[] { ShellSavePhase.Idle, ShellSavePhase.Dirty, ShellSavePhase.Saving, ShellSavePhase.Saved, ShellSavePhase.Failed, ShellSavePhase.Idle }),
                "save bus: phases published in order (" + string.Join(",", seen) + ")");
            check(ShellActivity.Save.State.Phase == ShellSavePhase.Idle, "save bus: shared tracker reset to idle");
            ShellActivity.NotifyActionJournalChanged();
            ShellActivity.NotifyActionJournalChanged();
            check(journal == 2, "undo bus: journal changed notification fires");
        }
        finally
        {
            ShellActivity.SaveStateChanged -= OnSave;
            ShellActivity.ActionJournalChanged -= onJournal;
        }
    }
}
