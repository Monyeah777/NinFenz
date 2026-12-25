using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Context;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ContextPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / as 对象 / is 数组 / Count 的读取语义。</summary>
internal static class ContextViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ManifestShape(check);
            ListShape(check);
            VerifyShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "ContextViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-CTX-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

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

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[]
        {
            "null", "\"hi\"", "12", "1.5", "true", "false",
            "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\""
        })
        {
            var legacy = LegacyS(JsonNode.Parse(json));
            check(ContextText.Text(El(json)) == legacy, "context text matches legacy S: " + json);
        }
        check(ContextText.Text((JsonElement?)null) == "", "context text missing null empty");
        check(ContextText.Text(El("null")) == "", "context text json null empty");
        check(ContextText.Text(El("\"hi\"")) == "hi", "context text string raw");
        check(ContextText.Text(El("12")) == "12", "context text number");
        check(ContextText.Text(El("true")) == "true", "context text bool");
        check(ContextText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "context text object compact json");
        check(ContextText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "context text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1}}");
        check(ContextText.Text(obj, "a") == "x", "context str string raw");
        check(ContextText.Text(obj, "n") == "3", "context str number text");
        check(ContextText.Text(obj, "b") == "false", "context str bool text");
        check(ContextText.Text(obj, "o") == "{\"k\":1}", "context str object compact");
        check(ContextText.Text(obj, "missing") == "", "context str missing empty");
        check(ContextText.Text(El("[]"), "a") == "", "context str non-object empty");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(ContextText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "context truth matches legacy: " + json);
        }
        check(ContextText.Truth(obj, "missing") == false, "context truth missing false");
        check(ContextText.Truth(El("{\"b\":true}"), "b"), "context truth obj bool true");
        check(ContextText.Truth(El("{\"b\":\"true\"}"), "b"), "context truth obj string true");
        check(!ContextText.Truth(El("{\"b\":\"false\"}"), "b"), "context truth obj string false");

        check(ContextText.Object(El("{\"token_estimate\":{\"a\":1}}"), "token_estimate") is not null, "context object helper");
        check(ContextText.Object(El("{\"token_estimate\":[]}"), "token_estimate") is null, "context object helper non-object null");
        check(ContextText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "context array count raw");
        check(ContextText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "context array count non-array zero");
        check(ContextText.ObjectItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a").Count == 1, "context object items skips non-objects");
        check(ContextText.ObjectItems(El("{\"a\":[{\"k\":1}]}"), "a")[0].GetProperty("k").GetInt32() == 1, "context object items keeps object");
        check(ContextText.ObjectItems(El("{\"a\":{}}"), "a").Count == 0, "context object items non-array empty");

        check(ContextText.Root(Resp("{\"a\":1}")) is not null, "context root object element");
        check(ContextText.Root(Resp("[]")) is null, "context root array null");
        check(ContextText.Root(Resp("\"x\"")) is null, "context root scalar null");
        check(ContextText.Root(ErrorResp()) is null, "context root error envelope null");
    }

    private static void ManifestShape(Action<bool, string> check)
    {
        const string json = """
            {"id": "ctx_demo", "call_id": "call-1", "task_id": "st_demo",
             "token_budget": 120, "tokens_used": 9, "strategy": "priority-v1",
             "token_estimate": {"method": "nf-char-ceil-div4", "version": "1"},
             "at": "2026-12-25T00:00:00Z", "by": "studio",
             "context_digest": "cd", "task_digest": "td", "context_text": "hello\nworld",
             "items": [
               {"order": 0, "kind": "constraint", "ref": "cp_1", "included": true, "truncated": false,
                "tokens": 3, "full_tokens": 3, "reason": "within_budget", "source": "task",
                "path": "p/a", "digest": "d1", "text_digest": "td1"},
               "noise", null, 5,
               {"order": 1, "kind": "document", "ref": "d1", "included": "true", "truncated": "false",
                "tokens": "4", "full_tokens": 4, "reason": "within_budget", "source": "refs",
                "path": "p/b", "digest": "d2", "text_digest": "td2"},
               {"order": 2, "kind": "block", "ref": "b1", "included": false, "truncated": true,
                "tokens": 0, "full_tokens": 8, "reason": "budget_exhausted", "source": "task",
                "path": "p/c", "digest": "d3", "text_digest": "td3"}
             ],
             "decisions": [
               {"item_ref": "cp_1", "action": "included", "before_tokens": 3, "after_tokens": 3, "reason": "within_budget"},
               "noise"
             ],
             "skipped": [
               {"field": "template", "kind": "template", "id": "t1", "reason": "non_text", "path": "p/d", "digest": "d4"},
               42
             ]}
            """;
        var m = ContextViewParser.Manifest(Resp(json));
        check(m is not null, "context manifest parsed");
        if (m is null) return;
        check(m.Id == "ctx_demo" && m.CallId == "call-1" && m.TaskId == "st_demo", "context manifest identity fields");
        check(m.TokenBudget == "120" && m.TokensUsed == "9" && m.Strategy == "priority-v1", "context manifest budget fields");
        check(m.At == "2026-12-25T00:00:00Z" && m.By == "studio" && m.ContextDigest == "cd" && m.TaskDigest == "td", "context manifest digest and time fields");
        check(m.ContextText == "hello\nworld", "context manifest context text");
        check(m.TokenEstimate is not null && m.TokenEstimate.Method == "nf-char-ceil-div4" && m.TokenEstimate.Version == "1", "context manifest token estimate parsed");
        check(m.ItemCount == 6, "context manifest item count includes non-object entries");
        check(m.Items.Count == 3, "context manifest items skip non-object entries");
        var it0 = m.Items[0];
        check(it0.Order == "0" && it0.Kind == "constraint" && it0.Ref == "cp_1" && it0.Tokens == "3" && it0.FullTokens == "3" && it0.Reason == "within_budget" && it0.Source == "task" && it0.Path == "p/a" && it0.Digest == "d1" && it0.TextDigest == "td1", "context manifest item fields");
        check(it0.Included && !it0.Truncated, "context manifest item included bool");
        check(m.Items[1].Included && !m.Items[1].Truncated && m.Items[1].Tokens == "4", "context manifest string-true included");
        check(!m.Items[2].Included && m.Items[2].Truncated, "context manifest truncated flag");
        check(m.Decisions.Count == 1, "context manifest decisions skip non-object entries");
        var d0 = m.Decisions[0];
        check(d0.ItemRef == "cp_1" && d0.Action == "included" && d0.BeforeTokens == "3" && d0.AfterTokens == "3" && d0.Reason == "within_budget", "context manifest decision fields");
        check(m.SkippedCount == 2, "context manifest skipped count includes non-object entries");
        check(m.Skipped.Count == 1, "context manifest skipped skip non-object entries");
        var s0 = m.Skipped[0];
        check(s0.Field == "template" && s0.Kind == "template" && s0.Id == "t1" && s0.Reason == "non_text" && s0.Path == "p/d" && s0.Digest == "d4", "context manifest skipped fields");

        var bare = ContextViewParser.Manifest(Resp("{}"));
        check(bare is not null && bare.Id == "" && bare.CallId == "" && bare.TaskId == "" && bare.TokenBudget == "" && bare.TokensUsed == "" && bare.Strategy == "" && bare.At == "" && bare.By == "" && bare.ContextDigest == "" && bare.TaskDigest == "" && bare.ContextText == "", "context manifest defaults empty");
        check(bare is not null && bare.TokenEstimate is null && bare.ItemCount == 0 && bare.SkippedCount == 0 && bare.Items.Count == 0 && bare.Decisions.Count == 0 && bare.Skipped.Count == 0, "context manifest missing token estimate null");
        var nonObjectEstimate = ContextViewParser.Manifest(Resp("{\"token_estimate\":[]}"));
        check(nonObjectEstimate is not null && nonObjectEstimate.TokenEstimate is null, "context manifest non-object token estimate null");
        var partialEstimate = ContextViewParser.Manifest(Resp("{\"token_estimate\":{\"version\":2}}"));
        check(partialEstimate is not null && partialEstimate.TokenEstimate is not null && partialEstimate.TokenEstimate.Method == "" && partialEstimate.TokenEstimate.Version == "2", "context manifest partial token estimate");
        var nonArrays = ContextViewParser.Manifest(Resp("{\"items\":{},\"skipped\":false,\"decisions\":\"x\"}"));
        check(nonArrays is not null && nonArrays.ItemCount == 0 && nonArrays.SkippedCount == 0 && nonArrays.Items.Count == 0 && nonArrays.Skipped.Count == 0 && nonArrays.Decisions.Count == 0, "context manifest non-array items count zero");
    }

    private static void ListShape(Action<bool, string> check)
    {
        const string json = """
            {"count": 3, "list_digest": "ld",
             "manifests": [
               {"call_id": "call-1", "id": "ctx_1", "task_id": "st_1", "tokens_used": 9, "token_budget": 120,
                "item_count": 3, "included_count": 1, "truncated_count": 1, "dropped_count": 1,
                "context_digest": "cd1", "at": "t", "by": "studio"},
               "noise", null
             ],
             "invalid": [
               {"path": "context-manifests/bad.json", "code": "NF-CTX-040", "message": "changed", "fix": "fix it"},
               false
             ]}
            """;
        var r = ContextViewParser.Listing(Resp(json));
        check(r is not null, "context list parsed");
        if (r is null) return;
        check(r.Count == "3" && r.ListDigest == "ld", "context list counts and digest");
        check(r.InvalidCount == 2, "context list invalid count includes non-object entries");
        check(r.Manifests.Count == 1 && r.Invalid.Count == 1, "context list skips non-object entries");
        var e = r.Manifests[0];
        check(e.CallId == "call-1" && e.Id == "ctx_1" && e.TaskId == "st_1" && e.TokensUsed == "9" && e.TokenBudget == "120" && e.ItemCount == "3" && e.IncludedCount == "1" && e.TruncatedCount == "1" && e.DroppedCount == "1" && e.ContextDigest == "cd1" && e.At == "t" && e.By == "studio", "context list entry fields");
        var inv = r.Invalid[0];
        check(inv.Path == "context-manifests/bad.json" && inv.Code == "NF-CTX-040" && inv.Message == "changed" && inv.Fix == "fix it", "context list invalid fields");

        var bare = ContextViewParser.Listing(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.ListDigest == "" && bare.InvalidCount == 0 && bare.Manifests.Count == 0 && bare.Invalid.Count == 0, "context list defaults empty");
        var nonArrays = ContextViewParser.Listing(Resp("{\"manifests\":{},\"invalid\":\"x\"}"));
        check(nonArrays is not null && nonArrays.Manifests.Count == 0 && nonArrays.Invalid.Count == 0 && nonArrays.InvalidCount == 0, "context list non-array invalid zero");
        var wrongCase = ContextViewParser.Listing(Resp("{\"Count\": 9, \"MANIFESTS\": [{\"id\": \"x\"}]}"));
        check(wrongCase is not null && wrongCase.Count == "" && wrongCase.Manifests.Count == 0, "context list property names case sensitive");
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"ok": true, "checked": 2, "verify_digest": "vd",
             "manifests": [
               {"ok": true, "path": "context-manifests/call-1.json", "call_id": "call-1", "context_digest": "cd1"},
               "noise",
               {"ok": "true", "path": "p2", "call_id": "call-2", "context_digest": "cd2"},
               {"ok": "false", "path": "p3", "call_id": "call-3", "context_digest": "cd3"}
             ],
             "issues": [
               {"code": "NF-CTX-040", "path": "p", "message": "m", "fix": "f"},
               null,
               "noise"
             ]}
            """;
        var v = ContextViewParser.Verify(Resp(json));
        check(v is not null, "context verify parsed");
        if (v is null) return;
        check(v.Ok == "true" && v.Checked == "2" && v.VerifyDigest == "vd", "context verify counts and digest");
        check(v.Manifests.Count == 3, "context verify manifests skip non-object entries");
        var m0 = v.Manifests[0];
        check(m0.Ok && m0.Path == "context-manifests/call-1.json" && m0.CallId == "call-1" && m0.ContextDigest == "cd1", "context verify manifest fields");
        check(v.Manifests[1].Ok, "context verify string-true manifest ok");
        check(!v.Manifests[2].Ok && v.Manifests[2].Path == "p3", "context verify string-false manifest ok false");
        check(v.Issues.Count == 1, "context verify issues skip non-object entries");
        var i0 = v.Issues[0];
        check(i0.Code == "NF-CTX-040" && i0.Path == "p" && i0.Message == "m" && i0.Fix == "f", "context verify issue fields");

        var bare = ContextViewParser.Verify(Resp("{}"));
        check(bare is not null && bare.Ok == "" && bare.Checked == "" && bare.VerifyDigest == "" && bare.Manifests.Count == 0 && bare.Issues.Count == 0, "context verify defaults empty");
        var nonArrays = ContextViewParser.Verify(Resp("{\"manifests\":{},\"issues\":\"x\"}"));
        check(nonArrays is not null && nonArrays.Manifests.Count == 0 && nonArrays.Issues.Count == 0, "context verify non-array fields empty");
        var failed = ContextViewParser.Verify(Resp("{\"ok\":false,\"Manifests\":[{\"ok\":true}],\"Issues\":[{\"code\":\"x\"}]}"));
        check(failed is not null && failed.Ok == "false" && failed.Manifests.Count == 0 && failed.Issues.Count == 0, "context verify bool ok text and case sensitive fields");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new ContextPageViewModel();
        check(vm.Manifest is null && vm.Listing is null && vm.Verification is null && vm.Issues.Count == 0, "context vm starts empty");

        var manifest = ContextViewParser.Manifest(Resp("{\"id\":\"ctx_m\",\"call_id\":\"call-m\"}"))!;
        vm.AcceptManifest(manifest);
        check(vm.Manifest is not null && vm.Manifest.Id == "ctx_m" && vm.Manifest.CallId == "call-m", "context vm accepts manifest");

        var issue = new ContextIssueView { Code = "NF-CTX-040", Path = "p", Message = "m", Fix = "f" };
        var verify = new ContextVerifyView { Ok = "false", Checked = "1", VerifyDigest = "vd", Issues = new[] { issue } };
        vm.AcceptVerify(verify);
        check(vm.Verification is not null && vm.Verification.VerifyDigest == "vd" && vm.Issues.Count == 1 && vm.Issues[0].Code == "NF-CTX-040", "context vm accepts verify and issues");
        check(vm.Manifest is not null && vm.Manifest.Id == "ctx_m", "context vm accept verify keeps manifest");

        vm.AcceptManifest(manifest);
        check(vm.Issues.Count == 0, "context vm accept manifest clears issues");

        vm.AcceptVerify(verify);
        var listing = ContextViewParser.Listing(Resp("{\"count\":1,\"manifests\":[{\"call_id\":\"call-m\"}]}"))!;
        vm.AcceptList(listing);
        check(vm.Listing is not null && vm.Listing.Count == "1" && vm.Listing.Manifests.Count == 1 && vm.Listing.Manifests[0].CallId == "call-m", "context vm accepts list");
        check(vm.Issues.Count == 0, "context vm accept list clears issues");

        vm.Clear();
        check(vm.Manifest is null && vm.Listing is null && vm.Verification is null && vm.Issues.Count == 0, "context vm clear resets all");

        var rejected = false;
        try { vm.AcceptManifest(null!); } catch (ArgumentNullException) { rejected = true; }
        check(rejected, "context vm rejects null manifest");
        rejected = false;
        try { vm.AcceptList(null!); } catch (ArgumentNullException) { rejected = true; }
        check(rejected, "context vm rejects null list");
        rejected = false;
        try { vm.AcceptVerify(null!); } catch (ArgumentNullException) { rejected = true; }
        check(rejected, "context vm rejects null verify");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(ContextViewParser.Manifest(Resp("[]")) is null, "context manifest non-object result null");
        check(ContextViewParser.Manifest(Resp("\"x\"")) is null, "context manifest scalar result null");
        check(ContextViewParser.Listing(Resp("[]")) is null, "context list non-object result null");
        check(ContextViewParser.Verify(Resp("null")) is null, "context verify non-object result null");
        check(ContextViewParser.Manifest(ErrorResp()) is null, "context parser error envelope null");
        check(ContextViewParser.Listing(ErrorResp()) is null, "context list parser error envelope null");
        check(ContextViewParser.Verify(ErrorResp()) is null, "context verify parser error envelope null");
        var nullResult = CoreResponse.Parse("{\"ok\":true,\"exit\":0}");
        check(nullResult.Result is null && ContextViewParser.Manifest(nullResult) is null, "context parser null result null");

        var empty = ContextViewParser.Manifest(Resp("{}"));
        check(empty is not null, "context parser empty object non-null");
        var textOnly = ContextViewParser.Manifest(Resp("{\"context_text\":null}"));
        check(textOnly is not null && textOnly.ContextText == "", "context manifest json null text empty");
    }
}
