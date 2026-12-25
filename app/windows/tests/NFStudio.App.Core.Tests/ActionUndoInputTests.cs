using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ActionUndoInputFactory（ActionHistory 的 JSON 读取边界）单测。
/// 与旧 CandidateSessionIds(JsonElement) / SerializeToElement(journal) 逐项对照：排序、截断、坏数据容错、Ok/Result null 语义。</summary>
internal static class ActionUndoInputTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            Sessions(check);
            Journals(check);
            EndToEnd(check);
        }
        catch (Exception ex)
        {
            check(false, "ActionUndoInputTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Ok(JsonNode? result) => new(true, 0, result, null);

    private static JsonObject Row(string id, string updated, int applied, int undone) => new()
    {
        ["session_id"] = id, ["updated_at"] = updated, ["applied"] = applied, ["undone"] = undone,
    };

    private static JsonObject SessionsDoc() => new()
    {
        ["sessions"] = new JsonArray(
            Row("as_0000000000000001", "2026-12-18T01:00:00+08:00", 1, 0),
            Row("as_0000000000000002", "2026-12-18T02:00:00+08:00", 0, 0),
            Row("as_0000000000000003", "2026-12-18T03:00:00+08:00", 2, 1),
            Row("as_0000000000000004", "2026-12-18T04:00:00+08:00", 0, 1)),
    };

    private static void Sessions(Action<bool, string> check)
    {
        var doc = SessionsDoc();
        var element = JsonSerializer.SerializeToElement(doc);
        var view = ActionUndoInputFactory.Sessions(Ok(doc))!;
        check(view.Sessions.Count == 4, "undo input sessions parsed all rows");
        check(view.Sessions[0].SessionId == "as_0000000000000001" && view.Sessions[0].UpdatedAt == "2026-12-18T01:00:00+08:00" && view.Sessions[0].Applied == 1 && view.Sessions[0].Undone == 0, "undo input session row fields");
        for (var cap = 0; cap <= 5; cap++)
        {
            var legacy = ActionUndoPlanner.CandidateSessionIds(element, cap);
            var typed = ActionUndoPlanner.CandidateSessionIds(view, cap);
            check(legacy.SequenceEqual(typed), "undo input typed candidate ids match legacy cap=" + cap);
        }
        check(ActionUndoPlanner.CandidateSessionIds(view, ActionUndoPlanner.DefaultMaxSessions).SequenceEqual(new[] { "as_0000000000000004", "as_0000000000000003", "as_0000000000000001" }), "undo input candidate ordering newest updated_at then id");
        check(ActionUndoPlanner.CandidateSessionIds((ActionSessionListView?)null, 12).Count == 0, "undo input null typed sessions empty");

        check(ActionUndoInputFactory.Sessions(new CoreResponse(true, 0, null, null)) is null, "undo input null result is null to keep old empty-state branch");
        check(ActionUndoInputFactory.Sessions(Ok(JsonValue.Create(5)!))!.Sessions.Count == 0, "undo input non-object result is empty sessions");
        check(ActionUndoInputFactory.Sessions(Ok(JsonNode.Parse("[1,2]")))!.Sessions.Count == 0, "undo input array result is empty sessions");
        check(ActionUndoInputFactory.Sessions(Ok(new JsonObject()))!.Sessions.Count == 0, "undo input missing sessions array is empty");
        check(ActionUndoInputFactory.Sessions(Ok(new JsonObject { ["sessions"] = "no" }))!.Sessions.Count == 0, "undo input non-array sessions is empty");

        // 旧 Str/Num 语义：非字符串 id/updated_at → 空；非数字 applied/undone → 0；double 截断；负值/零不进候选；缺 id 跳过。
        var weird = new JsonObject
        {
            ["sessions"] = new JsonArray(
                new JsonObject { ["session_id"] = 5, ["updated_at"] = "2099", ["applied"] = 9 },
                new JsonObject { ["session_id"] = "as_neg", ["updated_at"] = "2099", ["applied"] = -1, ["undone"] = 0 },
                new JsonObject { ["session_id"] = "as_double", ["updated_at"] = "2020", ["applied"] = 2.9 },
                new JsonObject { ["session_id"] = "as_strnum", ["updated_at"] = "2020", ["applied"] = "3" },
                new JsonObject { ["session_id"] = "as_nullnum", ["updated_at"] = null, ["applied"] = null, ["undone"] = 1 },
                "not-an-object", null),
        };
        var we = JsonSerializer.SerializeToElement(weird);
        var wv = ActionUndoInputFactory.Sessions(Ok(weird))!;
        check(ActionUndoPlanner.CandidateSessionIds(we, 12).SequenceEqual(ActionUndoPlanner.CandidateSessionIds(wv, 12)), "undo input weird sessions candidate ids match legacy");
        check(ActionUndoPlanner.CandidateSessionIds(wv, 12).SequenceEqual(new[] { "as_double", "as_nullnum" }), "undo input numeric/cast/string/filter semantics");
        check(wv.Sessions.Count == 4, "undo input rows keep only objects with non-empty string id");
        check(wv.Sessions[1].Applied == 2 && wv.Sessions[2].Applied == 0 && wv.Sessions[3].Undone == 1 && wv.Sessions[3].UpdatedAt == "", "undo input number truncation and non-number zero semantics");
    }

    private static JsonObject JournalDoc(string sid, string aid = "aa_0000000000000001") => new()
    {
        ["session_id"] = sid,
        ["entries"] = new JsonArray(new JsonObject
        {
            ["seq"] = 1, ["event"] = "preview", ["action_id"] = aid,
            ["payload"] = new JsonObject
            {
                ["action"] = new JsonObject
                {
                    ["kind"] = "slot-edit", ["journaled"] = true,
                    ["target"] = new JsonObject { ["path"] = "drafts/doc.json" },
                    ["preview"] = new JsonObject { ["summary"] = "slot-edit SLT-01" },
                },
            },
        }, new JsonObject { ["seq"] = 2, ["event"] = "apply", ["action_id"] = aid }),
    };

    private static void Journals(Action<bool, string> check)
    {
        var doc = JournalDoc("as_0000000000000001");
        var input = ActionUndoInputFactory.Journal("as_0000000000000001", Ok(doc));
        check(input is not null && input.SessionId == "as_0000000000000001", "undo input journal keeps session id");
        check(input is not null && JsonSerializer.Serialize(input.Journal) == JsonSerializer.Serialize(JsonSerializer.SerializeToElement(doc)), "undo input journal element matches legacy SerializeToElement");
        check(input is not null && input.Journal.ValueKind == JsonValueKind.Object, "undo input journal element is object");
        check(ActionUndoInputFactory.Journal("s", new CoreResponse(false, 1, doc, new CoreError("NF-ACT-020", "stale", "", 1))) is null, "undo input failed journal response is skipped");
        check(ActionUndoInputFactory.Journal("s", new CoreResponse(true, 0, null, null)) is null, "undo input journal null result is skipped");
        check(ActionUndoInputFactory.Journal("s", new CoreResponse(false, 1, null, null)) is null, "undo input failed null journal is skipped");
    }

    private static void EndToEnd(Action<bool, string> check)
    {
        var sessionsDoc = SessionsDoc();
        var sessionsView = ActionUndoInputFactory.Sessions(Ok(sessionsDoc))!;
        var ids = ActionUndoPlanner.CandidateSessionIds(sessionsView, ActionUndoPlanner.DefaultMaxSessions);
        check(ids.Count == 3, "undo input end-to-end picks 3 candidate sessions");

        var journals = new List<ActionJournalInput>();
        foreach (var sid in ids)
        {
            var journalDoc = JournalDoc(sid, sid.Replace("as_", "aa_"));
            if (sid == "as_0000000000000004") journalDoc = new JsonObject { ["entries"] = new JsonArray() };
            var input = ActionUndoInputFactory.Journal(sid, Ok(journalDoc));
            if (input is not null) journals.Add(input);
        }
        var state = ActionUndoPlanner.FromJournals(journals);
        check(state.SessionCount == 3, "undo input end-to-end session count");
        check(state.CanUndo && state.Undo is not null && state.Undo.SessionId == "as_0000000000000003" && state.Undo.ActionId == "aa_0000000000000003", "undo input end-to-end projection picks newest session");
        check(state.AppliedCount == 2 && state.UndoneCount == 0, "undo input end-to-end applied journals counted");
        check(state.StatusText.Contains("可撤销", StringComparison.Ordinal), "undo input end-to-end status copy");
    }
}
