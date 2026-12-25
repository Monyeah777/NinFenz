using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.ReadingSet;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ReadingSetPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / Arr(.ToJsonString) / as 对象 / is 数组 / Count 的读取语义。
/// </summary>
internal static class ReadingSetViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            SetShape(check);
            VerifyShape(check);
            ListingShape(check);
            GateShape(check);
            CitesShape(check);
            OperationShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "ReadingSetViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-RDS-004\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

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

    private static string LegacyArr(JsonNode? node)
    {
        if (node is null) return "[]";
        try { return node.ToJsonString(); } catch (InvalidOperationException) { return "[]"; }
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
            check(ReadingSetText.Text(El(json)) == LegacyS(JsonNode.Parse(json)), "readingset text matches legacy S: " + json);
            check(ReadingSetText.Compact(El(json)) == LegacyArr(JsonNode.Parse(json)), "readingset compact matches legacy Arr: " + json);
        }
        check(ReadingSetText.Text((JsonElement?)null) == "", "readingset text missing null empty");
        check(ReadingSetText.Text(El("null")) == "", "readingset text json null empty");
        check(ReadingSetText.Text(El("\"hi\"")) == "hi", "readingset text string raw");
        check(ReadingSetText.Text(El("12")) == "12", "readingset text number");
        check(ReadingSetText.Text(El("true")) == "true", "readingset text bool");
        check(ReadingSetText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "readingset text object compact json");
        check(ReadingSetText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "readingset text array compact json");
        check(ReadingSetText.Compact((JsonElement?)null) == "[]", "readingset compact missing returns []");
        check(ReadingSetText.Compact(El("null")) == "[]", "readingset compact json null returns []");
        check(ReadingSetText.Compact(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "readingset compact array text");
        check(ReadingSetText.Compact(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "readingset compact object preserves order");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2]}");
        check(ReadingSetText.Text(obj, "a") == "x", "readingset str string raw");
        check(ReadingSetText.Text(obj, "n") == "3", "readingset str number text");
        check(ReadingSetText.Text(obj, "b") == "false", "readingset str bool text");
        check(ReadingSetText.Text(obj, "o") == "{\"k\":1}", "readingset str object compact");
        check(ReadingSetText.Text(obj, "arr") == "[1,2]", "readingset str array compact");
        check(ReadingSetText.Text(obj, "missing") == "", "readingset str missing empty");
        check(ReadingSetText.Text(El("[]"), "a") == "", "readingset str non-object empty");
        check(ReadingSetText.Compact(obj, "arr") == "[1,2]", "readingset compact field array");
        check(ReadingSetText.Compact(obj, "missing") == "[]", "readingset compact field missing");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(ReadingSetText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "readingset truth matches legacy: " + json);
        }
        check(ReadingSetText.Truth(obj, "missing") == false, "readingset truth missing false");
        check(ReadingSetText.Truth(El("{\"b\":true}"), "b"), "readingset truth obj bool true");
        check(ReadingSetText.Truth(El("{\"b\":\"true\"}"), "b"), "readingset truth obj string true");
        check(!ReadingSetText.Truth(El("{\"b\":\"false\"}"), "b"), "readingset truth obj string false");

        check(ReadingSetText.Object(El("{\"progress\":{\"a\":1}}"), "progress") is not null, "readingset object helper");
        check(ReadingSetText.Object(El("{\"progress\":[]}"), "progress") is null, "readingset object helper non-object null");
        check(ReadingSetText.Object(El("{\"progress\":null}"), "progress") is null, "readingset object helper null null");
        check(ReadingSetText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "readingset array count raw");
        check(ReadingSetText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "readingset array count non-array zero");
        var items = ReadingSetText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "readingset array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "readingset array items keeps object");
        check(ReadingSetText.Text(items[1], "k") == "", "readingset array items scalar reads empty");
        check(ReadingSetText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "readingset array items non-array empty");

        check(ReadingSetText.Root(Resp("{\"a\":1}")) is not null, "readingset root object element");
        check(ReadingSetText.Root(Resp("[]")) is null, "readingset root array null");
        check(ReadingSetText.Root(Resp("\"x\"")) is null, "readingset root scalar null");
        check(ReadingSetText.Root(ErrorResp()) is null, "readingset root error envelope null");
    }

    private static void SetShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-reading-set/1","id":"rd_0123456789abcdef","task_id":"st_0123456789abcdef","task_digest":"td",
             "slot":{"form_id":"cards","unit_id":"cards","path":"units.cards","template_id":"tmpl_cards_start"},
             "needs":{"task_kind":"slot_task","capabilities":["citations"],"route_ids":["slot_cards_base"],"include_optional":true},
             "route_index":{"id":"default","digest":"rid"},
             "matched_routes":["slot_cards_base","slot_cards_citations"],
             "items":[{"id":"rd_input_0","kind":"document","path":"inputs/metrics.md","digest":"d1","why":"need:task.input_refs[0] → inputs/metrics.md","required":true,"role":"input","source":"task.input_refs[0]","tokens":12}],
             "optional":[{"id":"rd_brief_template","kind":"document","path":"templates/brief.md","digest":"d2","why":"optional","required":false,"role":"template","source":"route","tokens":8}],
             "skipped":[{"field":"input_refs[1]","id":"x","kind":"asset","path":"p","reason":"non_file_ref_kind","message":"m"}],
             "token_estimate":{"method":"nf-char-ceil-div4","version":"1","required":12,"optional":8,"total":20},
             "reading_set_digest":"rsd"}
            """;
        var s = ReadingSetViewParser.Set(Resp(json));
        check(s is not null, "readingset set parsed");
        if (s is null) return;
        check(s.Schema == "nf-reading-set/1" && s.Id == "rd_0123456789abcdef" && s.TaskId == "st_0123456789abcdef" && s.TaskDigest == "td", "readingset set id task fields");
        check(s.ReadingSetDigest == "rsd", "readingset set digest");
        check(s.MatchedRoutes == "[\"slot_cards_base\",\"slot_cards_citations\"]", "readingset set matched_routes text");
        check(s.RouteIndex is not null && s.RouteIndex.Id == "default" && s.RouteIndex.Digest == "rid", "readingset set route index");
        check(s.TokenEstimate is not null && s.TokenEstimate.Method == "nf-char-ceil-div4" && s.TokenEstimate.Version == "1", "readingset set token estimate method version");
        check(s.TokenEstimate is not null && s.TokenEstimate.Required == "12" && s.TokenEstimate.Optional == "8" && s.TokenEstimate.Total == "20", "readingset set token estimate numbers");
        check(s.Items.Count == 1, "readingset set items count");
        check(s.Items[0].Id == "rd_input_0" && s.Items[0].Kind == "document" && s.Items[0].Path == "inputs/metrics.md" && s.Items[0].Digest == "d1", "readingset set item identity fields");
        check(s.Items[0].Why == "need:task.input_refs[0] → inputs/metrics.md" && s.Items[0].Role == "input" && s.Items[0].Source == "task.input_refs[0]" && s.Items[0].Tokens == "12" && s.Items[0].Required == "true", "readingset set item display fields");
        check(s.Optional.Count == 1 && s.Optional[0].Id == "rd_brief_template" && s.Optional[0].Required == "false" && s.Optional[0].Tokens == "8", "readingset set optional item");
        check(s.Skipped.Count == 1 && s.Skipped[0].Field == "input_refs[1]" && s.Skipped[0].Id == "x" && s.Skipped[0].Kind == "asset" && s.Skipped[0].Path == "p" && s.Skipped[0].Reason == "non_file_ref_kind", "readingset set skipped fields");

        var empty = ReadingSetViewParser.Set(Resp("{}"));
        check(empty is not null, "readingset set defaults parsed");
        if (empty is not null)
        {
            check(empty.Id == "" && empty.TaskId == "" && empty.TaskDigest == "" && empty.ReadingSetDigest == "", "readingset set defaults empty");
            check(empty.RouteIndex is null && empty.TokenEstimate is null, "readingset set missing objects null");
            check(empty.MatchedRoutes == "[]", "readingset set missing matched_routes []");
            check(empty.Items.Count == 0 && empty.Optional.Count == 0 && empty.Skipped.Count == 0, "readingset set missing arrays empty");
        }
        var nulls = ReadingSetViewParser.Set(Resp("{\"route_index\":null,\"token_estimate\":null,\"matched_routes\":null}"));
        check(nulls is not null && nulls.RouteIndex is null && nulls.TokenEstimate is null && nulls.MatchedRoutes == "[]", "readingset set null objects and routes");
        var weird = ReadingSetViewParser.Set(Resp("{\"route_index\":[],\"token_estimate\":\"x\",\"items\":[{\"id\":\"a\",\"required\":true},7,null],\"optional\":{},\"skipped\":[null,{\"reason\":\"optional_missing\"}],\"matched_routes\":\"solo\"}"));
        check(weird is not null, "readingset set weird shapes parsed");
        if (weird is not null)
        {
            check(weird.RouteIndex is null && weird.TokenEstimate is null, "readingset set non-object nested null");
            check(weird.MatchedRoutes == "\"solo\"", "readingset set matched_routes non-array compact");
            check(weird.Items.Count == 3 && weird.Items[1].Id == "" && weird.Items[2].Tokens == "", "readingset set items keep non-object entries");
            check(weird.Items[0].Required == "true" && weird.Items[0].Why == "", "readingset set item bool text missing empty");
            check(weird.Optional.Count == 0, "readingset set non-array optional empty");
            check(weird.Skipped.Count == 2 && weird.Skipped[0].Reason == "" && weird.Skipped[1].Reason == "optional_missing", "readingset set skipped keep null entries");
        }
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-reading-set-verify/1","ok":false,"source":"stored","reading_set_id":"rd_x","reading_set_digest":"rsd",
             "recomputed_digest":"rd2","issues":[{"code":"NF-RDS-002","path":"items[0].digest","message":"m","fix":"f","item_id":null}],
             "verify_digest":"vd"}
            """;
        var v = ReadingSetViewParser.Verify(Resp(json));
        check(v is not null, "readingset verify parsed");
        if (v is null) return;
        check(v.Schema == "nf-reading-set-verify/1" && v.Ok == "false" && !v.OkValue, "readingset verify ok text truth");
        check(v.ReadingSetId == "rd_x" && v.ReadingSetDigest == "rsd" && v.RecomputedDigest == "rd2" && v.VerifyDigest == "vd", "readingset verify id digest fields");
        check(v.Issues.Count == 1 && v.Issues[0].Code == "NF-RDS-002" && v.Issues[0].Path == "items[0].digest" && v.Issues[0].Message == "m" && v.Issues[0].Fix == "f", "readingset verify issue fields");

        var okTrue = ReadingSetViewParser.Verify(Resp("{\"ok\":true,\"issues\":[7,null,{\"code\":\"c\"}]}"));
        check(okTrue is not null && okTrue.Ok == "true" && okTrue.OkValue, "readingset verify ok true");
        if (okTrue is not null)
        {
            check(okTrue.Issues.Count == 3, "readingset verify issues keep non-object entries");
            check(okTrue.Issues[0].Code == "" && okTrue.Issues[1].Fix == "" && okTrue.Issues[2].Code == "c", "readingset verify non-object issue empty");
        }
        var strTrue = ReadingSetViewParser.Verify(Resp("{\"ok\":\"TRUE\"}"));
        check(strTrue is not null && strTrue.Ok == "TRUE" && strTrue.OkValue, "readingset verify string truth case insensitive");
        var numOk = ReadingSetViewParser.Verify(Resp("{\"ok\":1,\"issues\":{}}"));
        check(numOk is not null && numOk.Ok == "1" && !numOk.OkValue && numOk.Issues.Count == 0, "readingset verify number ok text not truth");
        var empty = ReadingSetViewParser.Verify(Resp("{}"));
        check(empty is not null && empty.Ok == "" && !empty.OkValue && empty.ReadingSetId == "" && empty.Issues.Count == 0, "readingset verify defaults empty");
    }

    private static void ListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-reading-set-list/1","root":"r","count":2,
             "sets":[{"id":"rd_a","task_id":"st_a","task_digest":"tda","reading_set_digest":"rsda","item_count":2,"optional_count":1,"required_tokens":10,"optional_tokens":5,"total_tokens":15,"at":"T1","by":"studio","path":"reading-sets/rd_a.json"},
               {"id":"rd_b","task_id":"st_b","task_digest":"tdb","reading_set_digest":"rsdb","item_count":0,"optional_count":0,"required_tokens":0,"optional_tokens":0,"total_tokens":0,"at":null,"by":null,"path":"reading-sets/rd_b.json"}],
             "invalid":[{"path":"reading-sets/bad.json","id":null,"code":"NF-RDS-025","message":"tamper","fix":"regen"}],
             "list_digest":"ld"}
            """;
        var l = ReadingSetViewParser.Listing(Resp(json));
        check(l is not null, "readingset list parsed");
        if (l is null) return;
        check(l.Schema == "nf-reading-set-list/1" && l.Count == "2" && l.ListDigest == "ld", "readingset list summary fields");
        check(l.InvalidCount == 1, "readingset list invalid count");
        check(l.Sets.Count == 2, "readingset list sets count");
        check(l.Sets[0].Id == "rd_a" && l.Sets[0].TaskId == "st_a" && l.Sets[0].ReadingSetDigest == "rsda", "readingset list set identity fields");
        check(l.Sets[0].ItemCount == "2" && l.Sets[0].OptionalCount == "1" && l.Sets[0].TotalTokens == "15" && l.Sets[0].Path == "reading-sets/rd_a.json", "readingset list set counts path");
        check(l.Sets[0].RequiredTokens == "10" && l.Sets[0].OptionalTokens == "5" && l.Sets[0].TaskDigest == "tda" && l.Sets[0].At == "T1" && l.Sets[0].By == "studio", "readingset list set extra fields");
        check(l.Sets[1].At == "" && l.Sets[1].By == "", "readingset list set null at by empty");
        check(l.Invalid.Count == 1 && l.Invalid[0].Path == "reading-sets/bad.json" && l.Invalid[0].Id == "" && l.Invalid[0].Code == "NF-RDS-025" && l.Invalid[0].Message == "tamper" && l.Invalid[0].Fix == "regen", "readingset list invalid fields");

        var empty = ReadingSetViewParser.Listing(Resp("{}"));
        check(empty is not null, "readingset list defaults parsed");
        if (empty is not null)
        {
            check(empty.Count == "" && empty.ListDigest == "" && empty.InvalidCount == 0, "readingset list defaults empty");
            check(empty.Sets.Count == 0 && empty.Invalid.Count == 0, "readingset list missing arrays empty");
        }
        var mixed = ReadingSetViewParser.Listing(Resp("{\"sets\":[7,null],\"invalid\":[null,\"x\",{\"path\":\"p\",\"code\":\"c\"}],\"count\":3}"));
        check(mixed is not null && mixed.InvalidCount == 3, "readingset list invalid count includes non-object entries");
        if (mixed is not null)
        {
            check(mixed.Sets.Count == 2 && mixed.Sets[0].Id == "" && mixed.Sets[1].Path == "", "readingset list sets keep non-object entries");
            check(mixed.Invalid.Count == 3 && mixed.Invalid[0].Code == "" && mixed.Invalid[2].Code == "c", "readingset list invalid keeps non-object entries");
        }
    }

    private static void GateShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-reading-set-gate/1","allowed":false,"status":"blocked","reason":"required_missing","source":"task",
             "task_id":"st_x","task_digest":"td","reading_set_id":"rd_x","reading_set_digest":"rsd",
             "missing":[{"id":"rd_input_0","path":"inputs/metrics.md","reason":"missing","message":"文件不存在","fix":"恢复文件","expected_digest":"d1","actual_digest":null}],
             "items":[],"optional":[],"issues":[{"code":"NF-RDS-004","path":"p","message":"m","fix":"f","item_id":null}],
             "counts":{"required":1,"required_ok":0,"required_bad":1,"optional":1,"optional_ok":1,"optional_bad":0},
             "fix":"恢复文件后重试","gate_digest":"gd"}
            """;
        var g = ReadingSetViewParser.Gate(Resp(json));
        check(g is not null, "readingset gate parsed");
        if (g is null) return;
        check(g.Schema == "nf-reading-set-gate/1" && g.Allowed == "false" && !g.AllowedValue && g.Status == "blocked", "readingset gate allowed status");
        check(g.Reason == "required_missing" && g.Source == "task" && g.ReadingSetId == "rd_x" && g.ReadingSetDigest == "rsd", "readingset gate reason source set ids");
        check(g.TaskId == "st_x" && g.TaskDigest == "td" && g.Fix == "恢复文件后重试" && g.GateDigest == "gd", "readingset gate task fields fix digest");
        check(g.Counts is not null && g.Counts.Required == "1" && g.Counts.RequiredOk == "0" && g.Counts.RequiredBad == "1" && g.Counts.Optional == "1" && g.Counts.OptionalOk == "1" && g.Counts.OptionalBad == "0", "readingset gate counts fields");
        check(g.Missing.Count == 1 && g.Missing[0].Id == "rd_input_0" && g.Missing[0].Path == "inputs/metrics.md" && g.Missing[0].Reason == "missing" && g.Missing[0].Message == "文件不存在" && g.Missing[0].Fix == "恢复文件", "readingset gate missing fields");
        check(g.Missing[0].ExpectedDigest == "d1" && g.Missing[0].ActualDigest == "", "readingset gate missing digests");
        check(g.Issues.Count == 1 && g.Issues[0].Code == "NF-RDS-004" && g.Issues[0].Path == "p" && g.Issues[0].Message == "m" && g.Issues[0].Fix == "f", "readingset gate issues fields");

        var empty = ReadingSetViewParser.Gate(Resp("{}"));
        check(empty is not null, "readingset gate defaults parsed");
        if (empty is not null)
        {
            check(empty.Allowed == "" && !empty.AllowedValue && empty.Status == "" && empty.Reason == "" && empty.Counts is null, "readingset gate defaults empty");
            check(empty.Missing.Count == 0 && empty.Issues.Count == 0 && empty.GateDigest == "", "readingset gate missing arrays empty");
        }
        var weird = ReadingSetViewParser.Gate(Resp("{\"allowed\":\"true\",\"counts\":[],\"missing\":[7,null],\"issues\":{}}"));
        check(weird is not null && weird.Allowed == "true" && weird.AllowedValue, "readingset gate string allowed truth");
        if (weird is not null)
        {
            check(weird.Counts is null && weird.Issues.Count == 0, "readingset gate non-object counts issues empty");
            check(weird.Missing.Count == 2 && weird.Missing[0].Id == "" && weird.Missing[1].Fix == "", "readingset gate missing keep non-object entries");
        }
    }

    private static void CitesShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-reading-set-cites/1","ok":false,"reading_set_id":"rd_x","reading_set_digest":"rsd","output_digest":"od",
             "citations":[{"item_id":"rd_input_0","status":"valid","path":"inputs/metrics.md","kind":"document","required":true},
               {"item_id":"rd_unknown","status":"unknown","path":"","kind":"","required":null}],
             "cited":["rd_input_0","rd_unknown"],"unused":["rd_brief_template"],"by_item":[],
             "issues":[{"code":"NF-RDS-045","path":"citations[1]","message":"m","fix":"f","item_id":null}],
             "counts":{"citations":2,"distinct_cited":2,"valid":1,"invalid":1,"unknown":1,"not_included":0,"items":1,"optional":1,"unused":1},
             "cites_digest":"ced"}
            """;
        var c = ReadingSetViewParser.Cites(Resp(json));
        check(c is not null, "readingset cites parsed");
        if (c is null) return;
        check(c.Schema == "nf-reading-set-cites/1" && c.Ok == "false" && !c.OkValue, "readingset cites ok text truth");
        check(c.ReadingSetId == "rd_x" && c.ReadingSetDigest == "rsd" && c.CitesDigest == "ced", "readingset cites ids digest");
        check(c.Cited == "[\"rd_input_0\",\"rd_unknown\"]", "readingset cites cited text");
        check(c.Unused == "[\"rd_brief_template\"]", "readingset cites unused text");
        check(c.Counts == "{\"citations\":2,\"distinct_cited\":2,\"valid\":1,\"invalid\":1,\"unknown\":1,\"not_included\":0,\"items\":1,\"optional\":1,\"unused\":1}", "readingset cites counts text");
        check(c.Citations.Count == 2, "readingset cites citations count");
        check(c.Citations[0].ItemId == "rd_input_0" && c.Citations[0].Status == "valid" && c.Citations[0].Path == "inputs/metrics.md" && c.Citations[0].Kind == "document" && c.Citations[0].Required == "true", "readingset cites citation fields");
        check(c.Citations[1].Status == "unknown" && c.Citations[1].Required == "", "readingset cites citation null required empty");
        check(c.Issues.Count == 1 && c.Issues[0].Code == "NF-RDS-045" && c.Issues[0].Path == "citations[1]" && c.Issues[0].Message == "m" && c.Issues[0].Fix == "f", "readingset cites issue fields");

        var okTrue = ReadingSetViewParser.Cites(Resp("{\"ok\":true,\"cited\":[],\"unused\":[],\"counts\":{},\"citations\":6,\"issues\":null}"));
        check(okTrue is not null && okTrue.Ok == "true" && okTrue.OkValue && okTrue.Cited == "[]" && okTrue.Unused == "[]" && okTrue.Counts == "{}", "readingset cites empty reports");
        if (okTrue is not null) check(okTrue.Citations.Count == 0 && okTrue.Issues.Count == 0, "readingset cites non-array lists empty");
        var empty = ReadingSetViewParser.Cites(Resp("{}"));
        check(empty is not null && empty.Ok == "" && !empty.OkValue && empty.Cited == "[]" && empty.Unused == "[]" && empty.Counts == "[]", "readingset cites defaults empty");
        var weird = ReadingSetViewParser.Cites(Resp("{\"ok\":\"TRUE\",\"citations\":[7,null],\"cited\":\"x\"}"));
        check(weird is not null && weird.OkValue && weird.Citations.Count == 2 && weird.Citations[0].ItemId == "" && weird.Citations[1].Status == "", "readingset cites mixed citations and string truth");
        if (weird is not null) check(weird.Cited == "\"x\"", "readingset cites non-array cited compact");
    }

    private static void OperationShape(Action<bool, string> check)
    {
        const string save = """
            {"schema":"nf-reading-set-operation/1","action":"save","ok":true,"already":false,"changed":true,"confirm":true,"by":"studio",
             "reason":"ok","at":"T1","reading_set_id":"rd_x","reading_set_digest":"rsd","path":"reading-sets/rd_x.json","receipt_digest":"rd"}
            """;
        var s = ReadingSetViewParser.Operation(Resp(save));
        check(s is not null, "readingset operation save parsed");
        if (s is null) return;
        check(s.Schema == "nf-reading-set-operation/1" && s.Action == "save" && s.Ok == "true" && s.OkValue, "readingset operation save fields");
        check(s.Already == "false" && s.Changed == "true" && s.Confirm == "true", "readingset operation already changed confirm");
        check(s.ReadingSetId == "rd_x" && s.ReadingSetDigest == "rsd" && s.Path == "reading-sets/rd_x.json" && s.ReceiptDigest == "rd", "readingset operation save receipt fields");
        check(s.TaskId == "" && s.AttachmentPath == "" && s.AttachmentDigest == "" && s.PreviousReadingSetId == "" && s.TaskDigest == "", "readingset operation save missing attach fields empty");

        const string attach = """
            {"schema":"nf-reading-set-operation/1","action":"attach","ok":true,"already":true,"changed":false,"confirm":true,"by":"studio",
             "reason":"ok","at":"T2","reading_set_id":"rd_x","reading_set_digest":"rsd","path":"p","task_id":"st_x","task_digest":"td",
             "attachment_path":"reading-set-attachments/st_x.json","attachment_digest":"ad","previous_reading_set_id":null,"receipt_digest":"rd2"}
            """;
        var a = ReadingSetViewParser.Operation(Resp(attach));
        check(a is not null && a.Action == "attach" && a.Already == "true" && a.Changed == "false", "readingset operation attach fields");
        if (a is not null)
        {
            check(a.TaskId == "st_x" && a.TaskDigest == "td" && a.AttachmentPath == "reading-set-attachments/st_x.json" && a.AttachmentDigest == "ad", "readingset operation attach target fields");
            check(a.PreviousReadingSetId == "" && a.ReceiptDigest == "rd2", "readingset operation null previous empty");
        }
        var empty = ReadingSetViewParser.Operation(Resp("{}"));
        check(empty is not null, "readingset operation defaults parsed");
        if (empty is not null)
        {
            check(empty.ReadingSetId == "" && empty.Path == "" && empty.AttachmentPath == "" && empty.PreviousReadingSetId == "" && empty.ReceiptDigest == "", "readingset operation defaults empty");
            check(empty.Ok == "" && !empty.OkValue && empty.Already == "" && empty.Changed == "", "readingset operation defaults flags empty");
        }
        var weird = ReadingSetViewParser.Operation(Resp("{\"already\":true,\"previous_reading_set_id\":7,\"ok\":\"TRUE\"}"));
        check(weird is not null && weird.Already == "true" && weird.PreviousReadingSetId == "7" && weird.OkValue, "readingset operation text semantics");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new ReadingSetPageViewModel();
        check(vm.LastSet is null && vm.LastVerify is null && vm.LastList is null && vm.LastGate is null && vm.LastCites is null && vm.LastOperation is null, "readingset vm starts empty");
        var set = new ReadingSetView { Id = "rd_x" };
        var verify = new ReadingSetVerifyView { Ok = "true" };
        var list = new ReadingSetListView { Count = "1" };
        var gate = new ReadingSetGateView { Allowed = "false" };
        var cites = new ReadingSetCitesView { Ok = "true" };
        var op = new ReadingSetOperationView { ReadingSetId = "rd_x" };
        vm.AcceptSet(set);
        vm.AcceptVerify(verify);
        vm.AcceptList(list);
        vm.AcceptGate(gate);
        vm.AcceptCites(cites);
        vm.AcceptOperation(op);
        check(ReferenceEquals(vm.LastSet, set) && ReferenceEquals(vm.LastVerify, verify), "readingset vm accepts set verify");
        check(ReferenceEquals(vm.LastList, list) && ReferenceEquals(vm.LastGate, gate), "readingset vm accepts list gate");
        check(ReferenceEquals(vm.LastCites, cites) && ReferenceEquals(vm.LastOperation, op), "readingset vm accepts cites operation");
        check(Throws<ArgumentNullException>(() => vm.AcceptSet(null!)), "readingset vm rejects null set");
        check(Throws<ArgumentNullException>(() => vm.AcceptVerify(null!)), "readingset vm rejects null verify");
        check(Throws<ArgumentNullException>(() => vm.AcceptList(null!)), "readingset vm rejects null list");
        check(Throws<ArgumentNullException>(() => vm.AcceptGate(null!)), "readingset vm rejects null gate");
        check(Throws<ArgumentNullException>(() => vm.AcceptCites(null!)), "readingset vm rejects null cites");
        check(Throws<ArgumentNullException>(() => vm.AcceptOperation(null!)), "readingset vm rejects null operation");
        check(ReferenceEquals(vm.LastSet, set), "readingset vm reject null keeps state");
        vm.Clear();
        check(vm.LastSet is null && vm.LastVerify is null && vm.LastList is null && vm.LastGate is null && vm.LastCites is null && vm.LastOperation is null, "readingset vm clear resets state");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(ReadingSetViewParser.Set(ErrorResp()) is null, "readingset parser error envelope null");
        check(ReadingSetViewParser.Set(Resp("null")) is null, "readingset parser null result null");
        check(ReadingSetViewParser.Set(Resp("[]")) is null, "readingset set non-object result null");
        check(ReadingSetViewParser.Verify(ErrorResp()) is null, "readingset verify error envelope null");
        check(ReadingSetViewParser.Verify(Resp("\"x\"")) is null, "readingset verify non-object result null");
        check(ReadingSetViewParser.Listing(ErrorResp()) is null, "readingset list error envelope null");
        check(ReadingSetViewParser.Listing(Resp("[]")) is null, "readingset list non-object result null");
        check(ReadingSetViewParser.Gate(ErrorResp()) is null, "readingset gate error envelope null");
        check(ReadingSetViewParser.Gate(Resp("null")) is null, "readingset gate null result null");
        check(ReadingSetViewParser.Cites(ErrorResp()) is null, "readingset cites error envelope null");
        check(ReadingSetViewParser.Cites(Resp("[]")) is null, "readingset cites non-object result null");
        check(ReadingSetViewParser.Operation(ErrorResp()) is null, "readingset operation error envelope null");
        check(ReadingSetViewParser.Operation(Resp("null")) is null, "readingset operation null result null");
    }
}
