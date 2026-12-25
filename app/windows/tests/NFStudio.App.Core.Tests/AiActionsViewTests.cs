using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.AiActions;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：AiActionsPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 S / Truth / as 对象 / is 数组 的读取语义与 preview 自动回填规则。</summary>
internal static class AiActionsViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            KindsShape(check);
            ActionFull(check);
            ActionResultShapes(check);
            ActionScalarAndShapeEdge(check);
            SessionsAndJournal(check);
            ReplayAndVerify(check);
            SessionUndoShape(check);
            TextSemantics(check);
            ViewModelRules(check);
        }
        catch (Exception ex)
        {
            check(false, "AiActionsViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void KindsShape(Action<bool, string> check)
    {
        const string json = """
            {"count": 5, "kinds_digest": "sha256:kd",
             "kinds": [
               {"kind": "slot-edit", "mutating": true, "required_args": ["slot", "text"],
                "optional_args": {"note": "x"}, "description": "改槽位文本"},
               {"kind": "query", "mutating": false, "required_args": [], "description": "查询"},
               {"kind": "validate", "mutating": "TRUE"},
               {"kind": "block-rewrite", "mutating": "true", "required_args": null, "optional_args": 5},
               {"kind": "suggestion-insert", "mutating": 1, "required_args": "x", "optional_args": {"a": 1, "b": [true, "y"]}},
               {"kind": "validate", "mutating": " yes "},
               42, "junk"
             ]}
            """;
        var r = AiActionsViewParser.Kinds(Resp(json));
        check(r is not null, "kinds parsed");
        if (r is null) return;
        check(r.Count == "5" && r.KindsDigest == "sha256:kd", "kinds header");
        check(r.Kinds.Count == 6, "kinds skips non-object entries");
        var k0 = r.Kinds[0];
        check(k0.Kind == "slot-edit" && k0.Mutating && k0.Description == "改槽位文本", "kind 0 fields");
        check(k0.RequiredArgsRaw == "[\"slot\",\"text\"]" && k0.OptionalArgsRaw == "{\"note\":\"x\"}", "kind 0 arg raw json");
        var k1 = r.Kinds[1];
        check(k1.Kind == "query" && !k1.Mutating && k1.RequiredArgsRaw == "[]" && k1.OptionalArgsRaw == "[]", "missing/empty args default []");
        check(r.Kinds[2].Mutating && r.Kinds[2].RequiredArgsRaw == "[]" && r.Kinds[2].OptionalArgsRaw == "[]" && r.Kinds[2].Description == "", "string TRUE is truthy; missing required/optional/description");
        check(r.Kinds[3].Mutating && r.Kinds[3].RequiredArgsRaw == "[]" && r.Kinds[3].OptionalArgsRaw == "5", "string true truthy; null required -> []; number optional raw");
        check(!r.Kinds[4].Mutating && r.Kinds[4].RequiredArgsRaw == "\"x\"" && r.Kinds[4].OptionalArgsRaw == "{\"a\":1,\"b\":[true,\"y\"]}", "number mutating false; string/number raw compact");
        check(!r.Kinds[5].Mutating, "string with spaces is not truthy");

        var edge = AiActionsViewParser.Kinds(Resp("{\"count\":false,\"kinds_digest\":{\"b\":2,\"a\":1},\"kinds\":\"not-array\"}"));
        check(edge is not null && edge.Count == "false" && edge.KindsDigest == "{\"b\":2,\"a\":1}" && edge.Kinds.Count == 0, "kinds scalar text + non-array");
        var bare = AiActionsViewParser.Kinds(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.KindsDigest == "" && bare.Kinds.Count == 0, "empty kinds object");
        check(AiActionsViewParser.Kinds(Resp("[]")) is null, "kinds array result -> null");
        check(AiActionsViewParser.Kinds(Resp("\"text\"")) is null, "kinds string result -> null");
        check(AiActionsViewParser.Kinds(Resp("null")) is null, "kinds null result -> null");
        check(AiActionsViewParser.Kinds(CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-ACT-002\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}")) is null,
            "kinds error envelope without result -> null");
    }

    private static void ActionFull(Action<bool, string> check)
    {
        const string json = """
            {"action_id": "aa_0123456789abcdef", "kind": "slot-edit", "status": "previewed",
             "journaled": true, "read_only": false, "session_id": "as_0123456789abcdef", "seq": 1,
             "target": {"path": "drafts/doc.json"},
             "actor": {"agent": "agent:me", "model": "m1", "provider": "p"},
             "by": "studio", "result_digest": "sha256:rd", "redo_count": 0, "already": false,
             "rejection_reason": "",
             "preview": {"before_digest": "sha256:b", "after_digest": "sha256:a", "summary": "改 SLT-01",
               "diff": {"algorithm": "myers", "exact": true, "changed": 1,
                 "before_digest": "sha256:b", "after_digest": "sha256:a",
                 "stats": {"added": 1, "removed": 0, "equal": 5},
                 "hunks": [{"a_start": 1, "a_count": 1, "b_start": 1, "b_count": 2,
                            "lines": [{"op": "-", "text": "旧"}, {"op": "+", "text": "新"}, 7]}, "bad"]},
               "affected": [{"kind": "slot", "id": "SLT-01", "op": "edit", "path": "slots/SLT-01",
                             "before_digest": "sha256:b", "after_digest": "sha256:a"}, 5]},
             "result": {"query": "q", "total": 3, "count": 2, "truncated": false,
                        "hits": [{"kind": "slot", "id": "SLT-01", "path": "p", "excerpt": "e"}, 9],
                        "valid": "true", "summary": {"issues": 1},
                        "issues": [{"code": "NF-ACT-010", "path": "p", "message": "m", "fix": "f"}]},
             "events": [{"seq": 1, "event": "preview", "at": "t0", "by": "studio"}, 7]}
            """;
        var r = AiActionsViewParser.Action(Resp(json));
        check(r is not null, "action parsed");
        if (r is null) return;
        check(r.ActionId == "aa_0123456789abcdef" && r.HasActionId && r.Kind == "slot-edit" && r.Status == "previewed", "action identity fields");
        check(r.Journaled == "true" && r.ReadOnlyText == "false" && !r.ReadOnly, "action journaled/read_only text");
        check(r.SessionId == "as_0123456789abcdef" && r.HasSessionId && r.Seq == "1", "action session/seq");
        check(r.Target?.Path == "drafts/doc.json" && r.Actor?.Agent == "agent:me" && r.Actor?.Model == "m1" && r.By == "studio", "target/actor/by");
        check(r.ResultDigest == "sha256:rd" && r.RedoCount == "0" && r.Already == "false" && r.RejectionReason == "", "digest/redo/already/reason");
        var pv = r.Preview;
        check(pv is not null && pv.BeforeDigest == "sha256:b" && pv.AfterDigest == "sha256:a" && pv.Summary == "改 SLT-01", "preview digests/summary");
        check(pv?.Affected.Count == 1 && pv.Affected[0].Kind == "slot" && pv.Affected[0].Id == "SLT-01" && pv.Affected[0].Op == "edit"
              && pv.Affected[0].Path == "slots/SLT-01" && pv.Affected[0].BeforeDigest == "sha256:b" && pv.Affected[0].AfterDigest == "sha256:a", "affected fields skip non-objects");
        var d = pv?.Diff;
        check(d is not null && d.Algorithm == "myers" && d.Exact == "true" && d.Changed == "1"
              && d.BeforeDigest == "sha256:b" && d.AfterDigest == "sha256:a", "diff header text");
        check(d?.Stats is not null && d.Stats.Added == "1" && d.Stats.Removed == "0" && d.Stats.Equal == "5", "diff stats fields");
        check(d?.Hunks.Count == 1, "diff hunks skip non-objects");
        var h = d?.Hunks[0];
        check(h is not null && h.AStart == "1" && h.ACount == "1" && h.BStart == "1" && h.BCount == "2", "hunk ranges");
        check(h?.Lines.Count == 2 && h.Lines[0].Op == "-" && h.Lines[0].Text == "旧" && h.Lines[1].Op == "+" && h.Lines[1].Text == "新", "hunk lines skip non-objects");
        var res = r.Result;
        check(res is not null && res.Query == "q" && res.Total == "3" && res.Count == "2" && res.Truncated == "false", "result query fields");
        check(res?.Hits.Count == 1 && res.Hits[0].Kind == "slot" && res.Hits[0].Id == "SLT-01" && res.Hits[0].Path == "p" && res.Hits[0].Excerpt == "e", "result hits skip non-objects");
        check(res?.Valid == "true" && res.SummaryRaw == "{\"issues\":1}" && res.Issues.Count == 1
              && res.Issues[0].Code == "NF-ACT-010" && res.Issues[0].Path == "p" && res.Issues[0].Message == "m" && res.Issues[0].Fix == "f", "result validate fields");
        check(r.Events.Count == 1 && r.Events[0].Seq == "1" && r.Events[0].Event == "preview" && r.Events[0].At == "t0" && r.Events[0].By == "studio", "events skip non-objects");
    }

    private static void ActionResultShapes(Action<bool, string> check)
    {
        var validate = AiActionsViewParser.Action(Resp("{\"kind\":\"validate\",\"result\":{\"valid\":false,\"issues\":[{\"code\":\"c1\"},7,{\"message\":\"m2\"}]}}"));
        check(validate?.Kind == "validate" && validate.Result is not null, "validate action parsed");
        check(validate?.Result?.Valid == "false" && validate.Result.SummaryRaw == "{}", "missing summary -> {}");
        check(validate?.Result?.Issues.Count == 2 && validate.Result.Issues[0].Code == "c1" && validate.Result.Issues[0].Fix == ""
              && validate.Result.Issues[1].Message == "m2" && validate.Result.Issues[1].Code == "", "validate issues skip non-objects and default empty");
        var quoted = AiActionsViewParser.Action(Resp("{\"result\":{\"summary\":\"ok\"}}"));
        check(quoted?.Result?.SummaryRaw == "\"ok\"", "string summary is quoted raw json");
        var noIssues = AiActionsViewParser.Action(Resp("{\"result\":{\"valid\":true,\"issues\":\"not-array\"}}"));
        check(noIssues?.Result?.Issues.Count == 0 && noIssues.Result.SummaryRaw == "{}", "non-array issues -> empty; missing summary {}");
        var query = AiActionsViewParser.Action(Resp("{\"kind\":\"query\",\"result\":{\"query\":\"find\",\"total\":0,\"count\":0,\"truncated\":true,\"hits\":\"x\"}}"));
        check(query?.Kind == "query" && query.Result?.Query == "find" && query.Result.Total == "0" && query.Result.Truncated == "true" && query.Result.Hits.Count == 0, "query result edge");
        var resultShape = AiActionsViewParser.Action(Resp("{\"result\":\"not-object\"}"));
        check(resultShape is not null && resultShape.Result is null, "non-object result -> null");
    }

    private static void ActionScalarAndShapeEdge(Action<bool, string> check)
    {
        const string edge = """
            {"action_id": 7, "session_id": null, "kind": {"z": 1, "a": [2, "x"]}, "status": null,
             "journaled": "false", "read_only": "TRUE", "seq": true,
             "target": "not-object", "actor": {"agent": 3}, "by": 0,
             "preview": "not-object", "result": null,
             "events": "not-array", "rejection_reason": {"r": 1}}
            """;
        var r = AiActionsViewParser.Action(Resp(edge));
        check(r is not null, "edge action parsed");
        if (r is null) return;
        check(r.ActionId == "7" && r.HasActionId, "S(number) compact text; present action_id -> HasActionId");
        check(r.SessionId == "" && !r.HasSessionId, "JSON null session_id -> empty, HasSessionId false");
        check(r.Kind == "{\"z\":1,\"a\":[2,\"x\"]}" && r.Status == "", "S(object) compact json; S(null) empty");
        check(r.Journaled == "false" && r.ReadOnlyText == "TRUE" && r.ReadOnly, "Truth(string TRUE) true; text keeps raw");
        check(r.Seq == "true" && r.By == "0", "S(bool)/S(number) text");
        check(r.Target is null && r.Actor?.Agent == "3" && r.Actor.Model == "", "non-object target null; actor fields");
        check(r.Preview is null && r.Result is null && r.Events.Count == 0 && r.RejectionReason == "{\"r\":1}", "non-object preview/result -> null; non-array events empty");

        var readOnlyOne = AiActionsViewParser.Action(Resp("{\"read_only\":1}"));
        check(readOnlyOne is not null && !readOnlyOne.ReadOnly && readOnlyOne.ReadOnlyText == "1", "Truth(number 1) false");
        var blank = AiActionsViewParser.Action(Resp("{}"));
        check(blank is not null && blank.ActionId == "" && !blank.HasActionId && blank.SessionId == "" && !blank.HasSessionId, "{} defaults and Has flags false");
        check(blank is not null && blank.Kind == "" && blank.Status == "" && blank.Journaled == "" && !blank.ReadOnly && blank.ReadOnlyText == ""
              && blank.Seq == "" && blank.Target is null && blank.Actor is null && blank.By == "" && blank.Preview is null && blank.Result is null
              && blank.ResultDigest == "" && blank.RedoCount == "" && blank.Already == "" && blank.RejectionReason == "", "{} all defaults empty");
        var emptyId = AiActionsViewParser.Action(Resp("{\"action_id\":\"\",\"session_id\":\"\"}"));
        check(emptyId is not null && emptyId.HasActionId && emptyId.ActionId == "" && emptyId.HasSessionId && emptyId.SessionId == "", "empty string id present flags");
        var blankShape = AiActionsViewParser.Action(Resp("{\"preview\":{\"diff\":\"x\",\"affected\":\"x\"},\"events\":[1,2]}"));
        check(blankShape?.Preview is not null && blankShape.Preview.Diff is null && blankShape.Preview.Affected.Count == 0 && blankShape.Events.Count == 0, "non-object diff -> null; non-array affected/events -> empty");
        var diffShape = AiActionsViewParser.Action(Resp("{\"preview\":{\"diff\":{\"stats\":\"plain\",\"hunks\":{},\"exact\":false,\"changed\":0}}}"));
        check(diffShape?.Preview?.Diff is not null && diffShape.Preview.Diff.Stats is null && diffShape.Preview.Diff.Hunks.Count == 0, "non-object stats -> null; non-array hunks empty");
        check(diffShape?.Preview?.Diff?.Exact == "false" && diffShape.Preview.Diff.Changed == "0", "diff bool/number text");
        var nullRoot = AiActionsViewParser.Action(Resp("null"));
        check(nullRoot is null, "null action result -> null");
        check(AiActionsViewParser.Action(Resp("[]")) is null, "array action result -> null");
        check(AiActionsViewParser.Action(Resp("\"text\"")) is null, "string action result -> null");
        var err = AiActionsViewParser.Action(CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-ACT-020\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}"));
        check(err is null, "error envelope without result -> null");
    }

    private static void SessionsAndJournal(Action<bool, string> check)
    {
        const string sessions = """
            {"count": 2, "sessions_digest": "sha256:sd",
             "sessions": [
               {"session_id": "as_1", "entry_count": 3, "action_count": 1, "previewed": 1, "applied": 1,
                "undone": 0, "rejected": 0, "updated_at": "t1"},
               {"session_id": "as_2"},
               7
             ],
             "invalid": [{"path": "p", "code": "NF-ACT-040", "message": "m", "fix": "f"}, 5, {"path": "p2"}]
            }
            """;
        var s = AiActionsViewParser.Sessions(Resp(sessions));
        check(s is not null, "sessions parsed");
        if (s is null) return;
        check(s.Count == "2" && s.SessionsDigest == "sha256:sd" && s.InvalidCount == 3, "sessions header + raw invalid count includes non-objects");
        check(s.Sessions.Count == 2 && s.Sessions[0].SessionId == "as_1" && s.Sessions[0].EntryCount == "3" && s.Sessions[0].ActionCount == "1", "session 0 identity/counts");
        check(s.Sessions[0].Previewed == "1" && s.Sessions[0].Applied == "1" && s.Sessions[0].Undone == "0" && s.Sessions[0].Rejected == "0" && s.Sessions[0].UpdatedAt == "t1", "session 0 states");
        check(s.Sessions[1].SessionId == "as_2" && s.Sessions[1].EntryCount == "" && s.Sessions[1].UpdatedAt == "", "session 1 missing fields empty");
        check(s.Invalid.Count == 2 && s.Invalid[0].Path == "p" && s.Invalid[0].Code == "NF-ACT-040" && s.Invalid[0].Message == "m" && s.Invalid[0].Fix == "f", "invalid 0 fields");
        check(s.Invalid[1].Path == "p2" && s.Invalid[1].Code == "" && s.Invalid[1].Message == "" && s.Invalid[1].Fix == "", "invalid 1 missing fields empty");
        var badInvalid = AiActionsViewParser.Sessions(Resp("{\"invalid\":\"x\"}"));
        check(badInvalid is not null && badInvalid.InvalidCount == 0 && badInvalid.Invalid.Count == 0 && badInvalid.Sessions.Count == 0, "non-array invalid -> count 0");
        var junkInvalid = AiActionsViewParser.Sessions(Resp("{\"invalid\":[1,2]}"));
        check(junkInvalid is not null && junkInvalid.InvalidCount == 2 && junkInvalid.Invalid.Count == 0, "all non-object invalid still counts raw");
        var nullInvalid = AiActionsViewParser.Sessions(Resp("{\"invalid\":null}"));
        check(nullInvalid is not null && nullInvalid.InvalidCount == 0, "null invalid -> count 0");
        check(AiActionsViewParser.Sessions(Resp("[]")) is null, "sessions array result -> null");

        const string journal = """
            {"session_id": "as_1", "head_digest": "h", "journal_digest": "j",
             "entries": [{"seq": 1, "event": "preview", "action_id": "aa_1", "at": "t1", "by": "studio",
                          "prev_digest": "p", "entry_digest": "e"}, 9]}
            """;
        var j = AiActionsViewParser.Journal(Resp(journal));
        check(j is not null, "journal parsed");
        if (j is null) return;
        check(j.SessionId == "as_1" && j.HeadDigest == "h" && j.JournalDigest == "j" && j.EntryCount == 2, "journal header + raw entries count includes non-object");
        check(j.Entries.Count == 1 && j.Entries[0].Seq == "1" && j.Entries[0].Event == "preview" && j.Entries[0].ActionId == "aa_1", "journal entry identity");
        check(j.Entries[0].At == "t1" && j.Entries[0].By == "studio" && j.Entries[0].PrevDigest == "p" && j.Entries[0].EntryDigest == "e", "journal entry digests");
        var jBad = AiActionsViewParser.Journal(Resp("{\"entries\":\"not-array\",\"session_id\":3}"));
        check(jBad is not null && jBad.EntryCount == 0 && jBad.Entries.Count == 0 && jBad.SessionId == "3" && jBad.HeadDigest == "", "journal non-array entries / scalar session");
        var jBare = AiActionsViewParser.Journal(Resp("{}"));
        check(jBare is not null && jBare.SessionId == "" && jBare.HeadDigest == "" && jBare.JournalDigest == "" && jBare.EntryCount == 0, "journal {} defaults");
        check(AiActionsViewParser.Journal(Resp("null")) is null, "journal null result -> null");
    }

    private static void ReplayAndVerify(Action<bool, string> check)
    {
        const string replay = """
            {"session_id": "as_1", "to_seq": 2, "total_seq": 4, "ok": true, "replay_digest": "sha256:rd",
             "steps": [{"seq": 1, "event": "preview", "action_id": "aa_1", "target_path": "t", "state_digest": "s"}, 1],
             "states": [{"path": "p", "replayed_digest": "r", "live_digest": "l", "matches_live": true, "matches_journal": false}, 2],
             "issues": [{"code": "c", "path": "p", "message": "m", "fix": "f"}, {"x": 1}]}
            """;
        var r = AiActionsViewParser.Replay(Resp(replay));
        check(r is not null, "replay parsed");
        if (r is null) return;
        check(r.SessionId == "as_1" && r.ToSeq == "2" && r.TotalSeq == "4" && r.Ok == "true" && r.ReplayDigest == "sha256:rd", "replay header");
        check(r.Steps.Count == 1 && r.Steps[0].Seq == "1" && r.Steps[0].Event == "preview" && r.Steps[0].ActionId == "aa_1" && r.Steps[0].TargetPath == "t" && r.Steps[0].StateDigest == "s", "replay step fields skip non-objects");
        check(r.States.Count == 1 && r.States[0].Path == "p" && r.States[0].ReplayedDigest == "r" && r.States[0].LiveDigest == "l"
              && r.States[0].MatchesLive == "true" && r.States[0].MatchesJournal == "false", "replay state fields skip non-objects");
        check(r.Issues.Count == 2 && r.Issues[0].Code == "c" && r.Issues[0].Path == "p" && r.Issues[0].Message == "m" && r.Issues[0].Fix == "f" && r.Issues[1].Code == "", "replay issues skip non-objects");
        var rEdge = AiActionsViewParser.Replay(Resp("{\"steps\":{},\"states\":\"x\",\"issues\":\"y\",\"ok\":false,\"to_seq\":0}"));
        check(rEdge is not null && rEdge.Steps.Count == 0 && rEdge.States.Count == 0 && rEdge.Issues.Count == 0 && rEdge.Ok == "false" && rEdge.ToSeq == "0", "replay non-arrays -> empty; scalar text");
        check(AiActionsViewParser.Replay(Resp("[]")) is null, "replay array result -> null");

        const string verify = """
            {"ok": false, "checked_sessions": 1, "checked_entries": 2, "verify_digest": "sha256:vd",
             "issues": [{"code": "NF-ACT-041", "path": "p", "message": "m", "fix": "f"}, 3]}
            """;
        var v = AiActionsViewParser.Verify(Resp(verify));
        check(v is not null, "verify parsed");
        if (v is null) return;
        check(v.Ok == "false" && v.CheckedSessions == "1" && v.CheckedEntries == "2" && v.VerifyDigest == "sha256:vd", "verify header");
        check(v.Issues.Count == 1 && v.Issues[0].Code == "NF-ACT-041" && v.Issues[0].Path == "p" && v.Issues[0].Message == "m" && v.Issues[0].Fix == "f", "verify issues skip non-objects");
        var vBare = AiActionsViewParser.Verify(Resp("{}"));
        check(vBare is not null && vBare.Ok == "" && vBare.CheckedSessions == "" && vBare.CheckedEntries == "" && vBare.VerifyDigest == "" && vBare.Issues.Count == 0, "verify {} defaults");
        check(AiActionsViewParser.Verify(Resp("true")) is null, "verify bool result -> null");
    }

    private static void SessionUndoShape(Action<bool, string> check)
    {
        const string json = """
            {"session_id": "as_1", "to_seq": 0, "changed": true, "already": false, "entries_appended": 2,
             "receipt_digest": "sha256:rd", "undone_action_ids": ["aa_1", "aa_2"],
             "restored_states": [{"path": "p", "digest": "d"}, 8]}
            """;
        var r = AiActionsViewParser.SessionUndo(Resp(json));
        check(r is not null, "session-undo parsed");
        if (r is null) return;
        check(r.SessionId == "as_1" && r.ToSeq == "0" && r.Changed == "true" && r.Already == "false" && r.EntriesAppended == "2" && r.ReceiptDigest == "sha256:rd", "session-undo header");
        check(r.UndoneActionIdsRaw == "[\"aa_1\",\"aa_2\"]", "undone_action_ids raw json");
        check(r.RestoredStates.Count == 1 && r.RestoredStates[0].Path == "p" && r.RestoredStates[0].Digest == "d", "restored states skip non-objects");
        var missing = AiActionsViewParser.SessionUndo(Resp("{\"undone_action_ids\":null,\"restored_states\":\"x\"}"));
        check(missing is not null && missing.UndoneActionIdsRaw == "[]" && missing.RestoredStates.Count == 0, "null undone_action_ids -> []; non-array restored -> empty");
        var bare = AiActionsViewParser.SessionUndo(Resp("{}"));
        check(bare is not null && bare.SessionId == "" && bare.UndoneActionIdsRaw == "[]" && bare.RestoredStates.Count == 0, "session-undo {} defaults");
        check(AiActionsViewParser.SessionUndo(Resp("[]")) is null, "session-undo array result -> null");
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        const string json = """
            {"s": "text", "n": 7, "b": false, "z": null, "o": {"z": 1, "a": [2, "x"]}, "arr": [1, 2], "t": true}
            """;
        using var doc = System.Text.Json.JsonDocument.Parse(json);
        var root = doc.RootElement;
        check(AiActionsText.Str(root, "s") == "text", "Str string raw");
        check(AiActionsText.NodeText(root.GetProperty("s")) == "text" && AiActionsText.NodeText(root.GetProperty("z")) == "", "NodeText string/null");
        check(AiActionsText.Str(root, "n") == "7" && AiActionsText.Str(root, "b") == "false" && AiActionsText.Str(root, "t") == "true", "Str number/bool compact");
        check(AiActionsText.Str(root, "z") == "" && AiActionsText.Str(root, "missing") == "", "Str null/missing empty");
        check(AiActionsText.Str(root, "o") == "{\"z\":1,\"a\":[2,\"x\"]}" && AiActionsText.Str(root, "arr") == "[1,2]", "Str object/array compact");
        check(AiActionsText.Str(default, "s") == "", "Str non-object parent empty");
        check(AiActionsText.Truth(root.GetProperty("t")) && !AiActionsText.Truth(root.GetProperty("b")), "Truth bool");
        check(AiActionsText.Bool(System.Text.Json.JsonDocument.Parse("{\"x\":\"TrUe\"}").RootElement, "x"), "Bool string case-insensitive");
        check(!AiActionsText.Bool(root, "n") && !AiActionsText.Bool(root, "missing") && !AiActionsText.Bool(root, "z"), "Bool number/missing/null false");
        check(AiActionsText.RawOr(root, "z", "{}") == "{}" && AiActionsText.RawOr(root, "missing", "[]") == "[]", "RawOr null/missing fallback");
        check(AiActionsText.RawOr(root, "o", "{}") == "{\"z\":1,\"a\":[2,\"x\"]}" && AiActionsText.RawOr(root, "s", "{}") == "\"text\"", "RawOr compact raw");
        check(AiActionsText.RawOr(root, "n", "{}") == "7" && AiActionsText.RawOr(root, "b", "{}") == "false", "RawOr number/bool raw");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new AiActionsPageViewModel();
        check(vm.CurrentAction is null && !vm.ShouldFillSession("") && !vm.ShouldFillActionId(""), "new VM empty");

        var a = AiActionsViewParser.Action(Resp("{\"action_id\":\"aa_1\",\"session_id\":\"as_1\",\"read_only\":false}"));
        check(a is not null, "vm action parsed");
        if (a is null) return;
        vm.ApplyAction(a);
        check(vm.CurrentAction == a, "ApplyAction stores current action");
        check(vm.ShouldFillSession("") && vm.ShouldFillSession("   ") && vm.ShouldFillSession(null), "session fills when box empty/whitespace");
        check(!vm.ShouldFillSession("as_existing") && !vm.ShouldFillSession(" x "), "session does not overwrite non-empty box");
        check(vm.SessionFillText == "as_1", "session fill text");
        check(vm.ShouldFillActionId("") && vm.ShouldFillActionId("   ") && vm.ShouldFillActionId(null), "action id fills when box empty/whitespace");
        check(!vm.ShouldFillActionId("aa_existing") && !vm.ShouldFillActionId(" x "), "action id does not overwrite non-empty box");
        check(vm.ActionIdFillText == "aa_1", "action id fill text");

        vm.Reset();
        check(vm.CurrentAction is null && !vm.ShouldFillSession("") && !vm.ShouldFillActionId(""), "Reset clears action and fill rules");

        var emptyId = AiActionsViewParser.Action(Resp("{\"action_id\":\"\",\"session_id\":\"\"}"));
        check(emptyId is not null, "empty id action parsed");
        if (emptyId is null) return;
        vm.ApplyAction(emptyId);
        check(!vm.ShouldFillSession(""), "present empty session_id does not fill (old S length > 0)");
        check(vm.ShouldFillActionId("") && vm.ActionIdFillText == "", "present empty action_id still fills (old is not null + box empty)");

        var nullSession = AiActionsViewParser.Action(Resp("{\"session_id\":null,\"action_id\":null}"));
        check(nullSession is not null, "null id action parsed");
        if (nullSession is null) return;
        vm.ApplyAction(nullSession);
        check(!vm.ShouldFillSession("") && !vm.ShouldFillActionId(""), "JSON null ids do not fill");
        check(vm.SessionFillText == "" && vm.ActionIdFillText == "", "fill text empty when null");

        var spaced = AiActionsViewParser.Action(Resp("{\"session_id\":\"   \"}"));
        check(spaced is not null && spaced.HasSessionId && spaced.SessionId == "   ", "whitespace session_id kept raw");
        if (spaced is not null)
        {
            vm.ApplyAction(spaced);
            check(vm.ShouldFillSession(""), "whitespace-only session_id still fills (length > 0)");
            check(vm.SessionFillText == "   ", "whitespace session fill text raw");
        }

        var missing = AiActionsViewParser.Action(Resp("{\"status\":\"previewed\"}"));
        check(missing is not null, "missing ids action parsed");
        if (missing is not null)
        {
            vm.ApplyAction(missing);
            check(!vm.ShouldFillSession("") && !vm.ShouldFillActionId(""), "missing ids do not fill");
        }

        var threw = false;
        try { vm.ApplyAction(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "ApplyAction null throws ArgumentNullException");
    }
}
