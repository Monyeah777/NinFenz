using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.HumanConfirm;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：HumanConfirmPage typed view / parser / payload / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / as 对象 / is 数组 / Count / [0] 的读取语义。
/// </summary>
internal static class HumanConfirmViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            OperationShape(check);
            ConfirmationShape(check);
            VerifyShape(check);
            ListingShape(check);
            GateShape(check);
            GateApplyShape(check);
            ViewModelRules(check);
            PayloadRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "HumanConfirmViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-HC-002\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch (InvalidOperationException) { }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch (InvalidOperationException) { }
        }
        return false;
    }

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[]
        {
            "null", "\"hi\"", "12", "1.5", "true", "false",
            "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\""
        })
        {
            var legacy = LegacyS(JsonNode.Parse(json));
            check(HumanConfirmText.Text(El(json)) == legacy, "humanconfirm text matches legacy S: " + json);
        }
        check(HumanConfirmText.Text((JsonElement?)null) == "", "humanconfirm text missing null empty");
        check(HumanConfirmText.Text(El("null")) == "", "humanconfirm text json null empty");
        check(HumanConfirmText.Text(El("\"hi\"")) == "hi", "humanconfirm text string raw");
        check(HumanConfirmText.Text(El("12")) == "12", "humanconfirm text number");
        check(HumanConfirmText.Text(El("true")) == "true", "humanconfirm text bool");
        check(HumanConfirmText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "humanconfirm text object compact json");
        check(HumanConfirmText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "humanconfirm text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2]}");
        check(HumanConfirmText.Text(obj, "a") == "x", "humanconfirm str string raw");
        check(HumanConfirmText.Text(obj, "n") == "3", "humanconfirm str number text");
        check(HumanConfirmText.Text(obj, "b") == "false", "humanconfirm str bool text");
        check(HumanConfirmText.Text(obj, "o") == "{\"k\":1}", "humanconfirm str object compact");
        check(HumanConfirmText.Text(obj, "arr") == "[1,2]", "humanconfirm str array compact");
        check(HumanConfirmText.Text(obj, "missing") == "", "humanconfirm str missing empty");
        check(HumanConfirmText.Text(El("[]"), "a") == "", "humanconfirm str non-object empty");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(HumanConfirmText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "humanconfirm truth matches legacy: " + json);
        }
        check(HumanConfirmText.Truth(obj, "missing") == false, "humanconfirm truth missing false");
        check(HumanConfirmText.Truth(El("{\"b\":true}"), "b"), "humanconfirm truth obj bool true");
        check(HumanConfirmText.Truth(El("{\"b\":\"true\"}"), "b"), "humanconfirm truth obj string true");
        check(!HumanConfirmText.Truth(El("{\"b\":\"false\"}"), "b"), "humanconfirm truth obj string false");

        check(HumanConfirmText.Object(El("{\"progress\":{\"a\":1}}"), "progress") is not null, "humanconfirm object helper");
        check(HumanConfirmText.Object(El("{\"progress\":[]}"), "progress") is null, "humanconfirm object helper non-object null");
        check(HumanConfirmText.Object(El("{\"progress\":null}"), "progress") is null, "humanconfirm object helper null null");
        check(HumanConfirmText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "humanconfirm array count raw");
        check(HumanConfirmText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "humanconfirm array count non-array zero");
        var items = HumanConfirmText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "humanconfirm array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "humanconfirm array items keeps object");
        check(HumanConfirmText.Text(items[1], "k") == "", "humanconfirm array items scalar reads empty");
        check(HumanConfirmText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "humanconfirm array items non-array empty");

        check(HumanConfirmText.FirstText(El("{\"ids\":[\"a\",\"b\"]}"), "ids") == "a", "humanconfirm first text first item");
        check(HumanConfirmText.FirstText(El("{\"ids\":[7]}"), "ids") == "7", "humanconfirm first text number text");
        check(HumanConfirmText.FirstText(El("{\"ids\":[]}"), "ids") == "", "humanconfirm first text empty array");
        check(HumanConfirmText.FirstText(El("{\"ids\":\"a\"}"), "ids") == "", "humanconfirm first text non-array");
        check(HumanConfirmText.FirstText(El("{}"), "ids") == "", "humanconfirm first text missing");

        check(HumanConfirmText.Root(Resp("{\"a\":1}")) is not null, "humanconfirm root object element");
        check(HumanConfirmText.Root(Resp("[]")) is null, "humanconfirm root array null");
        check(HumanConfirmText.Root(Resp("\"x\"")) is null, "humanconfirm root scalar null");
        check(HumanConfirmText.Root(ErrorResp()) is null, "humanconfirm root error envelope null");
    }

    private static void OperationShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-confirm-operation/1","action":"confirm","ok":true,"already":false,"changed":true,
             "confirm":true,"at":"T1","principal":{"id":"human:alice","kind":"human","name":"Alice","role":"editor"},
             "reason":"reviewed digest","method":"single","subject":{"kind":"candidate","id":"cd_1","digest":"aaa"},
             "subjects":[{"kind":"candidate","id":"cd_1","digest":"aaa"}],"subject_digests":["aaa"],
             "confirmation_ids":["hc_0123456789abcdef"],"confirmation_paths":["human-confirmations/hc_0123456789abcdef.json"],
             "batch_id":null,"batch_path":null,"batch_digest":null,"count":1,"receipt_digest":"rd"}
            """;
        var op = HumanConfirmViewParser.Operation(Resp(json));
        check(op is not null, "humanconfirm operation parsed");
        if (op is null) return;
        check(op.Schema == "nf-human-confirm-operation/1", "humanconfirm operation schema");
        check(op.Action == "confirm", "humanconfirm operation action");
        check(op.Already == "false" && op.Changed == "true" && op.Confirm == "true", "humanconfirm operation already changed confirm text");
        check(op.At == "T1" && op.Reason == "reviewed digest" && op.Method == "single", "humanconfirm operation at reason method");
        check(op.BatchId == "", "humanconfirm operation null batch_id empty");
        check(op.Count == "1" && op.ReceiptDigest == "rd", "humanconfirm operation count receipt_digest");
        check(op.Principal.Id == "human:alice" && op.Principal.Kind == "human" && op.Principal.Name == "Alice" && op.Principal.Role == "editor", "humanconfirm operation principal fields");
        check(op.FirstConfirmationId == "hc_0123456789abcdef", "humanconfirm operation first confirmation id");
        check(op.ConfirmationIds.Count == 1 && op.ConfirmationIds[0] == "hc_0123456789abcdef", "humanconfirm operation confirmation ids list");
        check(op.Subjects.Count == 1 && op.Subjects[0].Kind == "candidate" && op.Subjects[0].Id == "cd_1" && op.Subjects[0].Digest == "aaa", "humanconfirm operation bare subject fields");

        const string batch = """
            {"schema":"nf-human-confirm-operation/1","action":"batch","ok":true,"already":true,"changed":false,"confirm":true,
             "at":"T2","principal":{"id":"human:bob","kind":"human","name":"Bob","role":"reviewer"},
             "reason":"batch ok","method":"batch","batch_id":"hcb_0123456789abcdef","count":2,"receipt_digest":"rd2",
             "confirmation_ids":["hc_a","hc_b"],"subjects":[{"kind":"candidate","id":"cd_a","digest":"da"},
             {"subject":{"kind":"candidate","id":"cd_b","digest":"db","path":"p"}}]}
            """;
        var b = HumanConfirmViewParser.Operation(Resp(batch));
        check(b is not null && b.Action == "batch" && b.Method == "batch", "humanconfirm operation batch parsed");
        if (b is not null)
        {
            check(b.BatchId == "hcb_0123456789abcdef" && b.Count == "2" && b.Already == "true" && b.Changed == "false", "humanconfirm operation batch fields");
            check(b.ConfirmationIds.Count == 2 && b.FirstConfirmationId == "hc_a", "humanconfirm operation batch confirmation ids");
            check(b.Subjects.Count == 2, "humanconfirm operation batch subjects count");
            check(b.Subjects[0].Kind == "candidate" && b.Subjects[0].Id == "cd_a" && b.Subjects[0].Digest == "da", "humanconfirm operation batch bare subject");
            check(b.Subjects[1].Kind == "candidate" && b.Subjects[1].Id == "cd_b" && b.Subjects[1].Digest == "db", "humanconfirm operation batch wrapped subject");
            check(b.Principal.Name == "Bob" && b.Principal.Role == "reviewer", "humanconfirm operation batch principal");
        }

        var empty = HumanConfirmViewParser.Operation(Resp("{}"));
        check(empty is not null, "humanconfirm operation defaults parsed");
        if (empty is not null)
        {
            check(empty.Schema == "" && empty.Action == "" && empty.Already == "" && empty.Changed == "" && empty.Confirm == "", "humanconfirm operation defaults empty");
            check(empty.Principal is not null && empty.Principal.Id == "" && empty.Principal.Name == "" && empty.Principal.Role == "" && empty.Principal.Kind == "", "humanconfirm operation missing principal empty");
            check(empty.FirstConfirmationId == "" && empty.ConfirmationIds.Count == 0 && empty.Subjects.Count == 0, "humanconfirm operation missing arrays empty");
            check(empty.BatchId == "" && empty.Count == "" && empty.ReceiptDigest == "" && empty.Reason == "", "humanconfirm operation missing fields empty");
        }
        var weird = HumanConfirmViewParser.Operation(Resp("{\"confirmation_ids\":[7,null],\"subjects\":[\"junk\",null,{\"subject\":null,\"kind\":\"k\",\"id\":\"i\"}],\"principal\":[]}"));
        check(weird is not null, "humanconfirm operation weird shapes parsed");
        if (weird is not null)
        {
            check(weird.FirstConfirmationId == "7" && weird.ConfirmationIds.Count == 2 && weird.ConfirmationIds[1] == "", "humanconfirm operation confirmation ids text semantics");
            check(weird.Subjects.Count == 3, "humanconfirm operation subjects keep non-object entries");
            check(weird.Subjects[0].Kind == "" && weird.Subjects[1].Id == "", "humanconfirm operation non-object subject empty");
            check(weird.Subjects[2].Kind == "k" && weird.Subjects[2].Id == "i" && weird.Subjects[2].Digest == "", "humanconfirm operation null subject falls back to self");
            check(weird.Principal.Id == "" && weird.Principal.Name == "", "humanconfirm operation non-object principal empty");
        }
        var notArray = HumanConfirmViewParser.Operation(Resp("{\"confirmation_ids\":\"x\",\"subjects\":{},\"principal\":7}"));
        check(notArray is not null && notArray.FirstConfirmationId == "" && notArray.ConfirmationIds.Count == 0 && notArray.Subjects.Count == 0, "humanconfirm operation non-array lists empty");
    }

    private static void ConfirmationShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-confirmation/1","id":"hc_x","subject":{"kind":"candidate","id":"cd_1","digest":"dig"},
             "principal":{"id":"human:alice","kind":"human","name":"Alice","role":"editor"},
             "at":"T1","confirmed_by":"human:alice","reason":"ok","method":"batch","batch_id":"hcb_x",
             "subject_digest":"dig","confirmation_digest":"cd"}
            """;
        var c = HumanConfirmViewParser.Confirmation(Resp(json));
        check(c is not null, "humanconfirm confirmation parsed");
        if (c is null) return;
        check(c.Schema == "nf-human-confirmation/1" && c.Id == "hc_x", "humanconfirm confirmation id");
        check(c.Principal.Id == "human:alice" && c.Principal.Kind == "human" && c.Principal.Name == "Alice" && c.Principal.Role == "editor", "humanconfirm confirmation principal");
        check(c.At == "T1" && c.Reason == "ok" && c.Method == "batch" && c.BatchId == "hcb_x", "humanconfirm confirmation at reason method batch");
        check(c.Subject.Kind == "candidate" && c.Subject.Id == "cd_1" && c.Subject.Digest == "dig", "humanconfirm confirmation subject");
        check(c.ConfirmationDigest == "cd", "humanconfirm confirmation digest");

        var empty = HumanConfirmViewParser.Confirmation(Resp("{}"));
        check(empty is not null, "humanconfirm confirmation defaults parsed");
        if (empty is not null)
        {
            check(empty.Id == "" && empty.At == "" && empty.Reason == "" && empty.Method == "" && empty.BatchId == "" && empty.ConfirmationDigest == "", "humanconfirm confirmation defaults empty");
            check(empty.Principal is not null && empty.Principal.Name == "" && empty.Principal.Role == "" && empty.Principal.Kind == "", "humanconfirm confirmation missing principal empty");
            check(empty.Subject is not null && empty.Subject.Kind == "" && empty.Subject.Id == "" && empty.Subject.Digest == "", "humanconfirm confirmation missing subject empty");
        }
        var weird = HumanConfirmViewParser.Confirmation(Resp("{\"principal\":\"x\",\"subject\":[],\"batch_id\":null,\"id\":7}"));
        check(weird is not null && weird.Id == "7" && weird.Principal.Name == "" && weird.Subject.Kind == "" && weird.BatchId == "", "humanconfirm confirmation non-object nested empty");
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-confirm-verify/1","ok":true,"confirmation_id":"hc_x","confirmation_digest":"cd",
             "recomputed_digest":"cd","subject":{"kind":"candidate","id":"cd_1","digest":"dig"},
             "principal":{"id":"human:alice","kind":"human","name":"Alice"},"at":"T1","reason":"ok","method":"single",
             "batch_id":null,"confirmation_path":"p","issues":[{"code":"NF-HC-040","path":"principal.id","message":"tampered"}],"verify_digest":"vd"}
            """;
        var v = HumanConfirmViewParser.Verify(Resp(json));
        check(v is not null, "humanconfirm verify parsed");
        if (v is null) return;
        check(v.Schema == "nf-human-confirm-verify/1" && v.Ok == "true" && v.OkValue, "humanconfirm verify ok text truth");
        check(v.ConfirmationId == "hc_x" && v.ConfirmationDigest == "cd" && v.RecomputedDigest == "cd", "humanconfirm verify confirmation ids digests");
        check(v.Issues.Count == 1 && v.Issues[0].Code == "NF-HC-040" && v.Issues[0].Path == "principal.id" && v.Issues[0].Message == "tampered", "humanconfirm verify issue fields");

        var bad = HumanConfirmViewParser.Verify(Resp("{\"ok\":false,\"confirmation_id\":\"hc_y\",\"issues\":[{\"code\":\"NF-HC-040\",\"path\":\"p\",\"message\":\"m\"},7,null],\"recomputed_digest\":\"r\"}"));
        check(bad is not null && bad.Ok == "false" && !bad.OkValue, "humanconfirm verify false text truth");
        if (bad is not null)
        {
            check(bad.Issues.Count == 3, "humanconfirm verify issues keep non-object entries");
            check(bad.Issues[0].Code == "NF-HC-040" && bad.Issues[1].Code == "" && bad.Issues[2].Path == "", "humanconfirm verify non-object issue empty");
            check(bad.ConfirmationDigest == "" && bad.RecomputedDigest == "r", "humanconfirm verify missing digest empty");
        }
        var strTrue = HumanConfirmViewParser.Verify(Resp("{\"ok\":\"TRUE\"}"));
        check(strTrue is not null && strTrue.Ok == "TRUE" && strTrue.OkValue, "humanconfirm verify string truth case insensitive");
        var numOk = HumanConfirmViewParser.Verify(Resp("{\"ok\":1,\"issues\":{}}"));
        check(numOk is not null && numOk.Ok == "1" && !numOk.OkValue && numOk.Issues.Count == 0, "humanconfirm verify number ok text not truth");
        check(HumanConfirmViewParser.Verify(Resp("[]")) is null, "humanconfirm verify non-object result null");
    }

    private static void ListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-confirmation-list/1","root":"r","filter":{},"ok":true,"count":2,
             "confirmations":[{"id":"hc_a","confirmation_digest":"cd","path":"p","subject":{"kind":"candidate","id":"cd_a","digest":"da"},
               "principal":{"id":"human:alice","kind":"human","name":"Alice","role":"editor"},"at":"T1","reason":"ok","method":"single","batch_id":null},
              {"id":"hc_b","subject":{"kind":"candidate","id":"cd_b","digest":"db"},"principal":{"id":"human:bob","kind":"human","name":"Bob"},"at":"T2","reason":"ok2","method":"batch","batch_id":"hcb_x"}],
             "batches":[{"batch_id":"hcb_x","batch_digest":"bd","at":"T2","principal":{"id":"human:bob","kind":"human","name":"Bob","role":"reviewer"},"reason":"r","subject_digests":["da","db"],"confirmation_ids":["hc_b"],"path":"p"}],
             "invalid":[{"path":"human-confirmations/hc_bad.json","code":"NF-HC-040","message":"tamper"}],
             "invalid_count":1,"list_digest":"ld"}
            """;
        var l = HumanConfirmViewParser.Listing(Resp(json));
        check(l is not null, "humanconfirm list parsed");
        if (l is null) return;
        check(l.Schema == "nf-human-confirmation-list/1" && l.Count == "2" && l.InvalidCount == "1" && l.ListDigest == "ld", "humanconfirm list summary fields");
        check(l.Ok == "true" && l.OkValue, "humanconfirm list ok text truth");
        check(l.Confirmations.Count == 2, "humanconfirm list confirmations count");
        check(l.Confirmations[0].Id == "hc_a" && l.Confirmations[0].Principal.Name == "Alice" && l.Confirmations[0].Principal.Role == "editor" && l.Confirmations[0].At == "T1" && l.Confirmations[0].Reason == "ok" && l.Confirmations[0].Method == "single", "humanconfirm list confirmation fields");
        check(l.Confirmations[0].BatchId == "" && l.Confirmations[0].Subject.Kind == "candidate" && l.Confirmations[0].Subject.Id == "cd_a" && l.Confirmations[0].Subject.Digest == "da", "humanconfirm list confirmation subject batch");
        check(l.Confirmations[1].BatchId == "hcb_x" && l.Confirmations[1].Principal.Role == "", "humanconfirm list confirmation optional fields");
        check(l.Batches.Count == 1, "humanconfirm list batches count");
        check(l.Batches[0].BatchId == "hcb_x" && l.Batches[0].Principal.Name == "Bob" && l.Batches[0].Principal.Id == "human:bob" && l.Batches[0].At == "T2", "humanconfirm list batch fields");
        check(l.Batches[0].SubjectDigests.Count == 2 && l.Batches[0].SubjectDigests[0] == "da" && l.Batches[0].SubjectDigests[1] == "db", "humanconfirm list batch subject digests");
        check(l.Invalid.Count == 1 && l.Invalid[0].Path == "human-confirmations/hc_bad.json" && l.Invalid[0].Code == "NF-HC-040" && l.Invalid[0].Message == "tamper", "humanconfirm list invalid fields");

        var empty = HumanConfirmViewParser.Listing(Resp("{}"));
        check(empty is not null, "humanconfirm list defaults parsed");
        if (empty is not null)
        {
            check(empty.Count == "" && empty.InvalidCount == "" && empty.ListDigest == "" && empty.Ok == "" && !empty.OkValue, "humanconfirm list defaults empty");
            check(empty.Confirmations.Count == 0 && empty.Batches.Count == 0 && empty.Invalid.Count == 0, "humanconfirm list missing arrays empty");
        }
        var mixed = HumanConfirmViewParser.Listing(Resp("{\"ok\":false,\"confirmations\":[7],\"batches\":[\"x\",{\"batch_id\":\"b\",\"subject_digests\":{}}],\"invalid\":[null,{\"path\":\"p\",\"code\":\"c\",\"message\":\"m\"}]}"));
        check(mixed is not null && mixed.Ok == "false" && !mixed.OkValue, "humanconfirm list false ok");
        if (mixed is not null)
        {
            check(mixed.Confirmations.Count == 1 && mixed.Confirmations[0].Id == "", "humanconfirm list confirmations keep non-object entries");
            check(mixed.Batches.Count == 2 && mixed.Batches[0].BatchId == "" && mixed.Batches[1].BatchId == "b" && mixed.Batches[1].SubjectDigests.Count == 0, "humanconfirm list batches keep non-object entries");
            check(mixed.Invalid.Count == 2 && mixed.Invalid[0].Code == "" && mixed.Invalid[1].Code == "c", "humanconfirm list invalid keep null entries");
        }
    }

    private static void GateShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-gate/1","action":"export","root":"r","decision":"blocked","allowed":false,"blocked":true,
             "subjects":[{"subject":{"kind":"candidate","id":"cd_1","digest":"d1"},"ai_origin":true,"origin_reason":"ai_kind","required":true,"state":"missing","reason":"no matching human confirmation","confirmations":[],"confirmation_id":null,"legacy":null},
               {"subject":{"kind":"document","id":"doc_1","digest":"d2"},"ai_origin":false,"origin_reason":"explicit_non_ai","required":false,"state":"non_ai","reason":"exempt","confirmations":[{"confirmation_id":"hc","principal":{"id":"human:bob","kind":"human","name":"Bob","role":"reviewer"},"at":"T2","reason":"ok","method":"single","batch_id":null,"confirmation_digest":"x","path":"p"}],"confirmation_id":"hc","legacy":null}],
             "missing":[{"subject":{"kind":"candidate","id":"cd_1","digest":"d1"},"reason":"missing_confirmation"}],
             "reasons":["no matching human confirmation"],
             "summary":{"total":2,"ai_origin":1,"confirmed":0,"missing":1,"non_ai":1,"invalid":0,"tampered_records":0},
             "invalid_records":[],"gate_digest":"gd"}
            """;
        var g = HumanConfirmViewParser.Gate(Resp(json));
        check(g is not null, "humanconfirm gate parsed");
        if (g is null) return;
        check(g.Schema == "nf-human-gate/1" && g.Action == "export" && g.Decision == "blocked", "humanconfirm gate summary fields");
        check(g.Allowed == "false" && g.Blocked == "true" && g.GateDigest == "gd", "humanconfirm gate allowed blocked digest");
        check(g.Summary is not null && g.Summary.Missing == "1" && g.Summary.Confirmed == "0" && g.Summary.NonAi == "1", "humanconfirm gate summary parsed");
        check(g.Reasons == "[\"no matching human confirmation\"]", "humanconfirm gate reasons array text");
        check(g.Subjects.Count == 2, "humanconfirm gate subjects count");
        check(g.Subjects[0].State == "missing" && g.Subjects[0].AiOrigin == "true" && g.Subjects[0].Reason == "no matching human confirmation", "humanconfirm gate subject state fields");
        check(g.Subjects[0].Subject.Kind == "candidate" && g.Subjects[0].Subject.Id == "cd_1" && g.Subjects[0].Subject.Digest == "d1", "humanconfirm gate subject parsed");
        check(g.Subjects[0].Confirmations.Count == 0, "humanconfirm gate subject no confirmations");
        check(g.Subjects[1].State == "non_ai" && g.Subjects[1].AiOrigin == "false", "humanconfirm gate subject non_ai fields");
        check(g.Subjects[1].Confirmations.Count == 1, "humanconfirm gate subject confirmations count");
        check(g.Subjects[1].Confirmations[0].Principal.Name == "Bob" && g.Subjects[1].Confirmations[0].Principal.Id == "human:bob" && g.Subjects[1].Confirmations[0].Principal.Role == "reviewer", "humanconfirm gate confirmation principal");
        check(g.Subjects[1].Confirmations[0].At == "T2" && g.Subjects[1].Confirmations[0].Reason == "ok" && g.Subjects[1].Confirmations[0].Method == "single", "humanconfirm gate confirmation fields");

        var empty = HumanConfirmViewParser.Gate(Resp("{}"));
        check(empty is not null, "humanconfirm gate defaults parsed");
        if (empty is not null)
        {
            check(empty.Decision == "" && empty.Allowed == "" && empty.Blocked == "" && empty.Action == "" && empty.GateDigest == "", "humanconfirm gate defaults empty");
            check(empty.Summary is null && empty.Subjects.Count == 0, "humanconfirm gate missing summary subjects");
            check(empty.Reasons == "", "humanconfirm gate missing reasons empty");
        }
        var weird = HumanConfirmViewParser.Gate(Resp("{\"summary\":\"x\",\"reasons\":[],\"subjects\":[null,{\"state\":\"confirmed\",\"subject\":\"y\",\"confirmations\":[7,{\"principal\":null,\"at\":\"T\"}]}],\"allowed\":\"true\"}"));
        check(weird is not null, "humanconfirm gate weird shapes parsed");
        if (weird is not null)
        {
            check(weird.Summary is null, "humanconfirm gate non-object summary null");
            check(weird.Reasons == "[]", "humanconfirm gate empty reasons array text");
            check(weird.Allowed == "true" && weird.AllowedValue, "humanconfirm gate string allowed truth");
            check(weird.Subjects.Count == 2 && weird.Subjects[0].State == "" && weird.Subjects[1].State == "confirmed", "humanconfirm gate subjects keep null entries");
            check(weird.Subjects[1].Subject.Kind == "" && weird.Subjects[1].Confirmations.Count == 2, "humanconfirm gate subject non-object fields empty");
            check(weird.Subjects[1].Confirmations[0].Principal.Name == "" && weird.Subjects[1].Confirmations[1].At == "T", "humanconfirm gate confirmation null principal empty");
        }
    }

    private static void GateApplyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-human-gate-action/1","id":"hga_0123456789abcdef","action":"export","at":"T3","by":"studio","reason":"ok",
             "subjects":[{"kind":"candidate","id":"cd_1","digest":"d1"}],"confirmations":[],
             "gate_digest":"gd","already":false,"action_digest":"ad"}
            """;
        var g = HumanConfirmViewParser.GateApply(Resp(json));
        check(g is not null, "humanconfirm gateapply parsed");
        if (g is null) return;
        check(g.Schema == "nf-human-gate-action/1" && g.Action == "export" && g.Id == "hga_0123456789abcdef", "humanconfirm gateapply id action");
        check(g.Already == "false" && g.By == "studio" && g.Reason == "ok" && g.GateDigest == "gd" && g.ActionDigest == "ad", "humanconfirm gateapply fields");

        var empty = HumanConfirmViewParser.GateApply(Resp("{}"));
        check(empty is not null && empty.Action == "" && empty.Id == "" && empty.Already == "" && empty.ActionDigest == "" && empty.GateDigest == "", "humanconfirm gateapply defaults empty");
        var weird = HumanConfirmViewParser.GateApply(Resp("{\"already\":true,\"action_digest\":7}"));
        check(weird is not null && weird.Already == "true" && weird.ActionDigest == "7", "humanconfirm gateapply text semantics");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new HumanConfirmPageViewModel();
        check(vm.LastOperation is null && vm.LastConfirmation is null && vm.LastVerify is null && vm.LastList is null && vm.LastGate is null && vm.LastGateApply is null, "humanconfirm vm starts empty");
        var op = new HumanConfirmOperationView { Action = "confirm" };
        var cf = new HumanConfirmConfirmationView { Id = "hc_x" };
        var verify = new HumanConfirmVerifyView { Ok = "true" };
        var list = new HumanConfirmListView { Count = "1" };
        var gate = new HumanConfirmGateView { Decision = "blocked" };
        var apply = new HumanConfirmGateApplyView { Id = "hga_x" };
        vm.AcceptOperation(op);
        vm.AcceptConfirmation(cf);
        vm.AcceptVerify(verify);
        vm.AcceptList(list);
        vm.AcceptGate(gate);
        vm.AcceptGateApply(apply);
        check(ReferenceEquals(vm.LastOperation, op) && ReferenceEquals(vm.LastConfirmation, cf), "humanconfirm vm accepts operation confirmation");
        check(ReferenceEquals(vm.LastVerify, verify) && ReferenceEquals(vm.LastList, list), "humanconfirm vm accepts verify list");
        check(ReferenceEquals(vm.LastGate, gate) && ReferenceEquals(vm.LastGateApply, apply), "humanconfirm vm accepts gate gateapply");
        check(Throws<ArgumentNullException>(() => vm.AcceptOperation(null!)), "humanconfirm vm rejects null operation");
        check(Throws<ArgumentNullException>(() => vm.AcceptConfirmation(null!)), "humanconfirm vm rejects null confirmation");
        check(Throws<ArgumentNullException>(() => vm.AcceptVerify(null!)), "humanconfirm vm rejects null verify");
        check(Throws<ArgumentNullException>(() => vm.AcceptList(null!)), "humanconfirm vm rejects null list");
        check(Throws<ArgumentNullException>(() => vm.AcceptGate(null!)), "humanconfirm vm rejects null gate");
        check(Throws<ArgumentNullException>(() => vm.AcceptGateApply(null!)), "humanconfirm vm rejects null gateapply");
        check(ReferenceEquals(vm.LastOperation, op), "humanconfirm vm reject null keeps state");
        vm.Clear();
        check(vm.LastOperation is null && vm.LastConfirmation is null && vm.LastVerify is null && vm.LastList is null && vm.LastGate is null && vm.LastGateApply is null, "humanconfirm vm clear resets state");
    }

    private static void PayloadRules(Action<bool, string> check)
    {
        var s = HumanConfirmPayloads.Subject("  candidate ", " cd_1 ", "  abc ");
        check(s is not null && s.Kind == "candidate" && s.Id == "cd_1" && s.Digest == "abc", "humanconfirm payload subject trims fields");
        check(HumanConfirmPayloads.Subject("", "cd_1", "d") is null, "humanconfirm payload subject empty kind null");
        check(HumanConfirmPayloads.Subject("candidate", "   ", "d") is null, "humanconfirm payload subject blank id null");
        check(HumanConfirmPayloads.Subject(null, "cd_1", "d") is null, "humanconfirm payload subject null kind null");
        var noDigest = HumanConfirmPayloads.Subject("candidate", "cd_1", "   ");
        check(noDigest is not null && noDigest.Digest == "", "humanconfirm payload subject empty digest kept for core rejection");
        check(s is not null && HumanConfirmPayloads.ToJson(s).ToJsonString() == "{\"kind\":\"candidate\",\"id\":\"cd_1\",\"digest\":\"abc\"}", "humanconfirm payload subject json shape");
        check(s is not null && HumanConfirmPayloads.Subjects(s).ToJsonString() == "[{\"kind\":\"candidate\",\"id\":\"cd_1\",\"digest\":\"abc\"}]", "humanconfirm payload subjects array wraps subject");
        check(Throws<ArgumentNullException>(() => HumanConfirmPayloads.ToJson(null!)), "humanconfirm payload tojson rejects null");

        var parsed = HumanConfirmPayloads.ParseSubjects("[{\"kind\":\"candidate\",\"id\":\"cd_1\",\"digest\":\"d\"}]");
        check(parsed is not null && parsed.Count == 1 && parsed.ToJsonString() == "[{\"kind\":\"candidate\",\"id\":\"cd_1\",\"digest\":\"d\"}]", "humanconfirm payload parse subjects array");
        check(HumanConfirmPayloads.ParseSubjects("{\"a\":1}") is null, "humanconfirm payload parse subjects non-array null");
        check(HumanConfirmPayloads.ParseSubjects("{bad") is null, "humanconfirm payload parse subjects malformed null");
        check(HumanConfirmPayloads.ParseSubjects("") is null, "humanconfirm payload parse subjects empty null");
        var empty = HumanConfirmPayloads.ParseSubjects("[]");
        check(empty is not null && empty.Count == 0, "humanconfirm payload parse subjects empty array");

        check(HumanConfirmPayloads.Digests(" d1 ,\r\n d2 ,, d3 \n").ToJsonString() == "[\"d1\",\"d2\",\"d3\"]", "humanconfirm payload digests split trim");
        check(HumanConfirmPayloads.Digests("   ").Count == 0, "humanconfirm payload digests whitespace empty");
        check(HumanConfirmPayloads.Digests(null).Count == 0, "humanconfirm payload digests null empty");
        check(HumanConfirmPayloads.Digests("a,b").ToJsonString() == "[\"a\",\"b\"]", "humanconfirm payload digests comma");
        check(HumanConfirmPayloads.Digests("\ta\t").ToJsonString() == "[\"a\"]", "humanconfirm payload digests tab trim");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(HumanConfirmViewParser.Operation(ErrorResp()) is null, "humanconfirm parser error envelope null");
        check(HumanConfirmViewParser.Operation(Resp("null")) is null, "humanconfirm parser null result null");
        check(HumanConfirmViewParser.Operation(Resp("[]")) is null, "humanconfirm operation non-object result null");
        check(HumanConfirmViewParser.Confirmation(Resp("\"x\"")) is null, "humanconfirm confirmation non-object result null");
        check(HumanConfirmViewParser.Verify(ErrorResp()) is null, "humanconfirm verify error envelope null");
        check(HumanConfirmViewParser.Listing(Resp("[]")) is null, "humanconfirm list non-object result null");
        check(HumanConfirmViewParser.Gate(ErrorResp()) is null, "humanconfirm gate error envelope null");
        check(HumanConfirmViewParser.GateApply(Resp("null")) is null, "humanconfirm gateapply null result null");
    }
}
