using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Consistency;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ConsistencyPage typed view / parser / 文本语义单测（不依赖 core/UI）。</summary>
internal static class ConsistencyViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            PolicyParsing(check);
            ReportListParsing(check);
            CheckAndReportShow(check);
            SaveVerifyAndOperation(check);
            FallbackShapes(check);
        }
        catch (Exception ex)
        {
            check(false, "ConsistencyViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse Failed() => new(false, 1, null, null);

    private static JsonObject? DocumentOf(ConsistencyReportSnapshot? snapshot)
    {
        if (snapshot is null) return null;
        var prop = typeof(ConsistencyReportSnapshot).GetProperty(
            "Document", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
        return prop?.GetValue(snapshot) as JsonObject;
    }

    private static readonly string ReportJson = """
    {
      "schema": "nf-consistency-report/1",
      "id": "cr_0123456789abcdef",
      "policy_id": "shared_core",
      "policy_version": "1.0.0",
      "policy_digest": "policy-digest",
      "source_graph": {"id": "proj_abc", "declared_digest": "declared", "current_digest": "0123456789abcdef0123"},
      "inputs": [
        {"form": "longform", "kind": "projection_graph", "id": "proj_abc", "digest": "graph-digest", "path": "projections/proj_abc.json"},
        {"form": "cards", "kind": "card_deck", "id": "deck_1", "digest": "deck-digest", "path": "card-decks/deck_1.json"},
        {"form": "qa", "kind": "qa_set", "id": "set_1", "digest": "qa-digest", "path": "qa-sets/set_1.json"}
      ],
      "units": [
        {"unit_id": "u_num", "kind": "number", "field": "statement", "match": "number", "normalize": "trim", "source_id": "src_0",
         "forms": ["longform", "cards", "qa"], "state": "mismatch", "expected": "32%", "expected_text": "采用批处理后，单件处理成本下降 32%。",
         "observations": [
           {"form": "longform", "path": "body.paragraph[0]", "field": "rendered", "state": "match", "expected": "32%", "found": "32%", "found_text": "32%", "source_id": "src_0", "artifact_id": "proj_abc", "artifact_digest": "graph-digest", "occurrence_id": "pl_0", "occurrence_digest": "pl-digest", "digest": "longform-digest", "reason": null},
           {"form": "cards", "path": "cards[1].body", "field": "body", "state": "mismatch", "expected": "32%", "found": "22%", "found_text": "22%", "source_id": "src_0", "artifact_id": "deck_1", "artifact_digest": "deck-digest", "occurrence_id": "card_1", "occurrence_digest": "card-digest", "digest": "mismatch-digest", "reason": null},
           {"form": "qa", "path": "qa[0].answer", "field": "answer", "state": "unknown", "expected": "32%", "found": null, "found_text": null, "source_id": "src_0", "artifact_id": "set_1", "artifact_digest": "qa-digest", "occurrence_id": "item_0", "occurrence_digest": "item-digest", "digest": null, "reason": "qa 文本为空"}
         ]},
        {"unit_id": "u_conclusion", "kind": "conclusion", "field": "statement", "match": "exact", "normalize": "none", "source_id": "src_1",
         "forms": ["qa"], "state": "unknown", "expected": null, "expected_text": null, "observations": []}
      ],
      "mismatches": [
        {"unit_id": "u_num", "kind": "number", "form": "cards", "path": "cards[1].body", "field": "body", "expected": "32%", "found": "22%", "found_text": "22%", "source_id": "src_0", "artifact_id": "deck_1", "artifact_digest": "deck-digest", "occurrence_id": "card_1", "occurrence_digest": "card-digest", "digest": "mismatch-digest",
         "repair": {"action": "card-reset", "op": "card-reset", "artifact_kind": "card_deck", "artifact_id": "deck_1", "occurrence_id": "card_1", "path": "cards[1].body", "command": "nf card reset deck_1 --card-id card_1 --root /r --confirm", "payload": {"root": "/r", "id": "deck_1", "card_id": "card_1"}, "requires_confirm": true, "why": "该卡带本地 tweak"}}
      ],
      "repairs": [
        {"action": "card-reset", "op": "card-reset", "artifact_kind": "card_deck", "artifact_id": "deck_1", "occurrence_id": "card_1", "path": "cards[1].body", "command": "nf card reset deck_1 --card-id card_1 --root /r --confirm", "payload": {"root": "/r", "id": "deck_1", "card_id": "card_1"}, "requires_confirm": true, "why": "该卡带本地 tweak"}
      ],
      "issues": [{"code": "NF-CONS-033", "path": "qa[source_id=src_1]", "message": "缺 occurrence", "fix": "重新投影", "unit_id": "u_conclusion"}],
      "warnings": [{"code": "NF-CONS-035", "path": "source_graph", "message": "digest 漂移", "fix": "更新声明", "unit_id": null}],
      "summary": {"units": 2, "consistent": 0, "mismatch": 1, "missing": 0, "unknown": 1, "observations": 3, "matched": 1, "mismatched": 1, "missing_observations": 0, "unknown_observations": 1, "passed": false},
      "created_at": "2026-12-25T00:00:00+08:00",
      "by": "tester",
      "report_digest": "0123456789abcdef0123"
    }
    """;

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"hi\",\"n\":12.5,\"b\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2],\"e\":\"\"}");
        var r = doc.RootElement;
        check(ConsistencyText.NodeText(r.GetProperty("s")) == "hi", "consistency text string raw");
        check(ConsistencyText.NodeText(r.GetProperty("n")) == "12.5", "consistency text number compact");
        check(ConsistencyText.NodeText(r.GetProperty("b")) == "true" && ConsistencyText.NodeText(r.GetProperty("f")) == "false", "consistency text bool lowercase");
        check(ConsistencyText.NodeText(r.GetProperty("z")) == "" && ConsistencyText.NodeText(null) == "", "consistency text null/missing empty");
        check(ConsistencyText.NodeText(r.GetProperty("e")) == "", "consistency text empty string");
        check(ConsistencyText.NodeText(r.GetProperty("o")) == "{\"a\":1}", "consistency text object compact json");
        check(ConsistencyText.NodeText(r.GetProperty("a")) == "[1,2]", "consistency text array compact json");

        using var bools = JsonDocument.Parse("{\"t\":true,\"f\":false,\"st\":\"true\",\"su\":\"TRUE\",\"st3\":\"TrUe\",\"sf\":\"false\",\"n\":1,\"z\":null,\"o\":{}}");
        var b = bools.RootElement;
        check(ConsistencyText.Truth(b.GetProperty("t")) && !ConsistencyText.Truth(b.GetProperty("f")), "consistency truth bool");
        check(ConsistencyText.Truth(b.GetProperty("st")) && ConsistencyText.Truth(b.GetProperty("su")) && ConsistencyText.Truth(b.GetProperty("st3")) && !ConsistencyText.Truth(b.GetProperty("sf")), "consistency truth string case-insensitive");
        check(!ConsistencyText.Truth(b.GetProperty("n")) && !ConsistencyText.Truth(b.GetProperty("z")) && !ConsistencyText.Truth(b.GetProperty("o")), "consistency truth number/null/object false");
        check(!ConsistencyText.Truth(null), "consistency truth null false");

        check(ConsistencyText.Short(null) == "" && ConsistencyText.Short("short") == "short", "consistency short: null empty, short unchanged");
        check(ConsistencyText.Short("0123456789abcdef") == "0123456789abcdef", "consistency short: exactly 16 unchanged");
        check(ConsistencyText.Short("0123456789abcdefX") == "0123456789abcdef…", "consistency short: over 16 truncated with ellipsis");
        check(ConsistencyText.Short12(null) == "" && ConsistencyText.Short12("0123456789ab") == "0123456789ab", "consistency short12: null empty, exactly 12 unchanged");
        check(ConsistencyText.Short12("0123456789abc") == "0123456789ab", "consistency short12: over 12 truncated");
        check(ConsistencyText.Long(null) == "" && ConsistencyText.Long(0) == "0" && ConsistencyText.Long(12) == "12", "consistency long text");

        check(ConsistencyText.StateTag("consistent") == "[CONSISTENT]" && ConsistencyText.StateTag("mismatch") == "[MISMATCH]", "consistency state tags consistent/mismatch");
        check(ConsistencyText.StateTag("missing") == "[MISSING]" && ConsistencyText.StateTag("unknown") == "[UNKNOWN]", "consistency state tags missing/unknown");
        check(ConsistencyText.StateTag(null) == "[UNKNOWN]" && ConsistencyText.StateTag("match") == "[UNKNOWN]" && ConsistencyText.StateTag("CONSISTENT") == "[UNKNOWN]", "consistency state tag unknown fallback");

        using var payloads = JsonDocument.Parse("{\"str\":{\"answer\":\"恢复文本\"},\"num\":{\"answer\":42},\"bool\":{\"answer\":true},\"nul\":{\"answer\":null},\"obj\":{\"answer\":{\"k\":1}},\"arr\":{\"answer\":[1]},\"noanswer\":{\"k\":1},\"notobj\":\"x\"}");
        var p = payloads.RootElement;
        check(ConsistencyText.PayloadAnswer(p.GetProperty("str")) == "恢复文本", "consistency payload answer string");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("num")) == "42", "consistency payload answer number");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("bool")) == "true", "consistency payload answer bool");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("nul")) == "", "consistency payload answer null");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("obj")) == "{\"k\":1}", "consistency payload answer object compact json");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("arr")) == "[1]", "consistency payload answer array compact json");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("noanswer")) == "", "consistency payload answer missing key empty");
        check(ConsistencyText.PayloadAnswer(p.GetProperty("notobj")) == "", "consistency payload answer non-object payload empty");
        check(ConsistencyText.PayloadAnswer(null) == "", "consistency payload answer null payload empty");
    }

    private static void PolicyParsing(Action<bool, string> check)
    {
        var list = ConsistencyViewParser.PolicyList(Resp("""
        {"schema":"nf-consistency-policy-list/1","root":"/r","count":2,"policies":[
          {"id":"shared_core","version":"1.0.0","title":"成本结论","policy_digest":"0123456789abcdef0123","source_graph":{"id":"proj_abc"},"units_count":4,"valid":true,"issues_count":0},
          {"id":"other","version":"2.0.0","title":"T2","policy_digest":"fedcba9876543210fedc","units_count":0,"valid":"false"}
        ],"invalid":[]}
        """));
        check(list is { Count: 2 } && list.Policies is { Count: 2 }, "consistency policy list parsed count");
        check(list?.Policies?[0] is { Id: "shared_core", Version: "1.0.0", Title: "成本结论", PolicyDigest: "0123456789abcdef0123", UnitsCount: 4 }, "consistency policy list row identity");
        check(ConsistencyText.NodeText(list?.Policies?[0]?.Valid) == "true" && ConsistencyText.Truth(list?.Policies?[0]?.Valid), "consistency policy list row valid true");
        check(ConsistencyText.NodeText(list?.Policies?[1]?.Valid) == "false" && list?.Policies?[1]?.UnitsCount == 0, "consistency policy list row valid false string");
        check(ConsistencyViewParser.PolicyList(Resp("{\"count\":0}")) is { Policies: null, Count: 0 }, "consistency policy list missing policies stays null");
        check(ConsistencyViewParser.PolicyList(Resp("{\"policies\":null}")) is { Policies: null }, "consistency policy list null policies stays null");

        var show = ConsistencyViewParser.PolicyShow(Resp("""
        {"schema":"nf-consistency-policy-show/1","valid":true,"issues":[],"policy_digest":"policy-digest",
         "policy":{"schema":"nf-consistency-policy/1","id":"shared_core","version":"1.0.0","title":"成本结论",
           "source_graph":{"id":"proj_abc","digest":"graph-digest"},
           "artifacts":{"cards":{"id":"deck_1","digest":"deck-digest"}},
           "units":[
             {"id":"u_num","kind":"number","source_id":"src_0","field":"statement","forms":["longform","cards","qa"],"match":"number","normalize":"trim"},
             {"id":"u_name","kind":"name","source_id":"src_0","field":"title","forms":["cards"]}
           ]}}
        """));
        check(show is not null, "consistency policy show parsed");
        if (show is null) return;
        check(ConsistencyText.Truth(show.Valid) && show.PolicyDigest == "policy-digest" && show.Issues is { Count: 0 }, "consistency policy show valid/digest/issues");
        check(show.Policy is { } pol && pol.SourceGraph is { Id: "proj_abc", Digest: "graph-digest" }, "consistency policy show source graph");
        check(ConsistencyText.NodeText(show.Policy?.Artifacts) == "{\"cards\":{\"id\":\"deck_1\",\"digest\":\"deck-digest\"}}", "consistency policy show artifacts compact json");
        check(show.Policy?.Units is { Count: 2 }, "consistency policy show units count");
        var u0 = show.Policy?.Units?[0];
        check(u0 is { Id: "u_num", Kind: "number", SourceId: "src_0", Field: "statement", Match: "number", Normalize: "trim" }, "consistency policy unit fields");
        check(ConsistencyText.NodeText(u0?.Forms) == "[\"longform\",\"cards\",\"qa\"]", "consistency policy unit forms compact json");
        var u1 = show.Policy?.Units?[1];
        check(u1 is { Id: "u_name", Match: null, Normalize: null } && ConsistencyText.NodeText(u1.Forms) == "[\"cards\"]", "consistency policy unit missing optional fields are empty");

        var missingPolicy = ConsistencyViewParser.PolicyShow(Resp("{\"valid\":false}"));
        check(missingPolicy is { Policy: null, Issues: null }, "consistency policy show missing policy tolerated");
        check(missingPolicy is not null && ConsistencyText.NodeText(missingPolicy.Valid) == "false" && !ConsistencyText.Truth(missingPolicy.Valid), "consistency policy show missing policy valid false");
        var nullPolicy = ConsistencyViewParser.PolicyShow(Resp("{\"valid\":\"TRUE\",\"policy\":null}"));
        check(nullPolicy is { Policy: null } && nullPolicy.Valid is not null && ConsistencyText.Truth(nullPolicy.Valid), "consistency policy show null policy / string truth");

        var withIssues = ConsistencyViewParser.PolicyShow(Resp("""
        {"valid":false,"policy":null,"issues":[{"code":"NF-CONS-020","path":"$.units","message":"空 units","fix":"补 unit","unit_id":null}]}
        """));
        check(withIssues?.Issues is { Count: 1 } && withIssues.Issues[0] is { Code: "NF-CONS-020", Path: "$.units", Message: "空 units", Fix: "补 unit" }, "consistency policy show issues fields");
    }

    private static void ReportListParsing(Action<bool, string> check)
    {
        var rl = ConsistencyViewParser.ReportList(Resp("""
        {"schema":"nf-consistency-report-list/1","root":"/r","count":2,"reports":[
          {"id":"cr_0123456789abcdef","policy_id":"shared_core","policy_version":"1.0.0","policy_digest":"policy-digest","report_digest":"0123456789abcdef0123","summary":{"units":4,"consistent":2,"mismatch":1,"missing":1,"unknown":0,"observations":12,"matched":10,"mismatched":1,"missing_observations":1,"unknown_observations":0,"passed":false},"created_at":"2026-12-25T00:00:00+08:00","by":"tester","valid":true,"issues_count":0},
          {"id":"cr_fedcba9876543210","policy_id":"shared_core","policy_version":"1.1.0","policy_digest":"policy-digest-2","report_digest":"fedcba9876543210fedc","summary":null,"created_at":"2026-12-25T00:01:00+08:00","valid":false}
        ],"invalid":[]}
        """));
        check(rl is { Count: 2 } && rl.Reports is { Count: 2 }, "consistency report list parsed count");
        check(ConsistencyText.NodeText(rl?.Reports?[0]?.Valid) == "true" && ConsistencyText.NodeText(rl?.Reports?[1]?.Valid) == "false", "consistency report list valid text");
        check(rl?.Reports?[0] is { Id: "cr_0123456789abcdef", PolicyId: "shared_core", PolicyVersion: "1.0.0", ReportDigest: "0123456789abcdef0123", CreatedAt: "2026-12-25T00:00:00+08:00" }, "consistency report list row identity");
        var sm = rl?.Reports?[0]?.Summary;
        check(sm is { Units: 4, Consistent: 2, Mismatch: 1, Missing: 1, Unknown: 0, Observations: 12, Matched: 10, Mismatched: 1, MissingObservations: 1, UnknownObservations: 0 }, "consistency report list summary counts");
        check(ConsistencyText.NodeText(sm?.Passed) == "false" && !ConsistencyText.Truth(sm?.Passed), "consistency report list summary passed false");
        check(rl?.Reports?[1]?.Summary is null, "consistency report list null summary stays null");
        check(ConsistencyViewParser.ReportList(Resp("{\"count\":1}")) is { Reports: null, Count: 1 }, "consistency report list missing reports stays null");
        check(ConsistencyViewParser.ReportList(Resp("{\"reports\":null}")) is { Reports: null }, "consistency report list null reports stays null");
    }

    private static void CheckAndReportShow(Action<bool, string> check)
    {
        var shot = ConsistencyViewParser.Check(Resp(ReportJson));
        check(shot is not null, "consistency check parsed");
        if (shot is not null)
        {
            var v = shot.View;
            check(v is { Id: "cr_0123456789abcdef", PolicyId: "shared_core", PolicyVersion: "1.0.0", PolicyDigest: "policy-digest", ReportDigest: "0123456789abcdef0123", CreatedAt: "2026-12-25T00:00:00+08:00", By: "tester" }, "consistency check report root fields");
            check(v.SourceGraph is { Id: "proj_abc", DeclaredDigest: "declared", CurrentDigest: "0123456789abcdef0123" }, "consistency check source graph");
            check(ConsistencyText.Short12(v.SourceGraph?.CurrentDigest) == "0123456789ab", "consistency check source digest short12");
            check(v.Inputs is { Count: 3 } && v.Inputs[0] is { Form: "longform", Kind: "projection_graph", Id: "proj_abc", Digest: "graph-digest", Path: "projections/proj_abc.json" }, "consistency check inputs");
            check(v.Inputs?[1] is { Form: "cards", Id: "deck_1" } && v.Inputs?[2] is { Form: "qa", Id: "set_1" }, "consistency check inputs cards/qa");

            check(v.Units is { Count: 2 }, "consistency check units count");
            var u0 = v.Units?[0];
            check(u0 is { UnitId: "u_num", Kind: "number", Field: "statement", Match: "number", Normalize: "trim", SourceId: "src_0", State: "mismatch", Expected: "32%", ExpectedText: "采用批处理后，单件处理成本下降 32%。" }, "consistency check unit fields");
            check(ConsistencyText.NodeText(u0?.Forms) == "[\"longform\",\"cards\",\"qa\"]" && ConsistencyText.StateTag(u0?.State) == "[MISMATCH]", "consistency check unit forms/state tag");
            check(u0?.Observations is { Count: 3 }, "consistency check unit observations count");
            var obs0 = u0?.Observations?[0];
            check(obs0 is { Form: "longform", Path: "body.paragraph[0]", Field: "rendered", State: "match", Expected: "32%", Found: "32%", FoundText: "32%", SourceId: "src_0", ArtifactId: "proj_abc", ArtifactDigest: "graph-digest", OccurrenceId: "pl_0", OccurrenceDigest: "pl-digest", Digest: "longform-digest" }, "consistency check observation fields");
            var obs1 = u0?.Observations?[1];
            check(obs1 is { Form: "cards", State: "mismatch", Found: "22%", FoundText: "22%", ArtifactId: "deck_1", OccurrenceId: "card_1", Reason: null }, "consistency check mismatch observation");
            var obs2 = u0?.Observations?[2];
            check(obs2 is { Form: "qa", State: "unknown", Found: null, FoundText: null, Digest: null, OccurrenceId: "item_0", Reason: "qa 文本为空" }, "consistency check unknown observation nulls");
            check((obs2?.Found ?? "") == "" && ConsistencyText.Short(obs2?.Digest) == "", "consistency check unknown observation text empty");
            var u1 = v.Units?[1];
            check(u1 is { UnitId: "u_conclusion", State: "unknown", Expected: null, ExpectedText: null } && (u1.Expected ?? "") == "" && ConsistencyText.StateTag(u1.State) == "[UNKNOWN]", "consistency check unknown unit null expected");
            check(u1?.Observations is { Count: 0 }, "consistency check empty observations list");

            check(v.Mismatches is { Count: 1 }, "consistency check mismatches count");
            var m = v.Mismatches?[0];
            check(m is { UnitId: "u_num", Kind: "number", Form: "cards", Field: "body", Path: "cards[1].body", Expected: "32%", Found: "22%", FoundText: "22%", SourceId: "src_0", ArtifactId: "deck_1", OccurrenceId: "card_1", Digest: "mismatch-digest" }, "consistency check mismatch fields");
            var rep = m?.Repair;
            check(rep is { Action: "card-reset", Op: "card-reset", ArtifactKind: "card_deck", ArtifactId: "deck_1", OccurrenceId: "card_1", Path: "cards[1].body", Command: "nf card reset deck_1 --card-id card_1 --root /r --confirm", Why: "该卡带本地 tweak" }, "consistency check mismatch repair fields");
            check(ConsistencyText.Truth(rep?.RequiresConfirm) && ConsistencyText.NodeText(rep?.RequiresConfirm) == "true", "consistency check repair requires_confirm true");
            check(ConsistencyText.NodeText(rep?.Payload) == "{\"root\":\"/r\",\"id\":\"deck_1\",\"card_id\":\"card_1\"}", "consistency check repair payload compact json");
            check(ConsistencyText.PayloadAnswer(rep?.Payload) == "", "consistency check repair payload without answer empty");
            check(v.Repairs is { Count: 1 } && v.Repairs[0]?.Action == "card-reset", "consistency check repairs list");
            check(v.Issues is { Count: 1 } && v.Issues[0] is { Code: "NF-CONS-033", Path: "qa[source_id=src_1]", Message: "缺 occurrence", Fix: "重新投影", UnitId: "u_conclusion" }, "consistency check issues list");
            check(v.Warnings is { Count: 1 } && v.Warnings[0] is { Code: "NF-CONS-035", Path: "source_graph", Message: "digest 漂移", Fix: "更新声明", UnitId: null }, "consistency check warnings list");
            check(v.Summary is { Units: 2, Consistent: 0, Mismatch: 1, Missing: 0, Unknown: 1, Observations: 3, Matched: 1, Mismatched: 1, MissingObservations: 0, UnknownObservations: 1 }, "consistency check summary counts");
            check(ConsistencyText.NodeText(v.Summary?.Passed) == "false" && !ConsistencyText.Truth(v.Summary?.Passed), "consistency check summary passed false");
            var raw = DocumentOf(shot);
            check(raw is not null && raw["schema"]?.GetValue<string>() == "nf-consistency-report/1" && raw["id"]?.GetValue<string>() == "cr_0123456789abcdef", "consistency check snapshot keeps raw report document for save");
            check(raw?["report_digest"]?.GetValue<string>() == "0123456789abcdef0123", "consistency check snapshot raw document not dropped");
        }

        var showResp = Resp("{\"schema\":\"nf-consistency-report-show/1\",\"found\":true,\"id\":\"cr_0123456789abcdef\",\"report\":" + ReportJson +
            ",\"valid\":true,\"error_count\":0,\"issues\":[],\"current\":true,\"stale\":false,\"stale_reasons\":[],\"path\":\"consistency-reports/cr_0123456789abcdef.json\"}");
        var sh = ConsistencyViewParser.ReportShow(showResp);
        check(sh is not null, "consistency report show parsed");
        if (sh is not null)
        {
            check(ConsistencyText.Truth(sh.Valid) && ConsistencyText.Truth(sh.Current) && !ConsistencyText.Truth(sh.Stale), "consistency report show valid/current/stale truth");
            check(ConsistencyText.NodeText(sh.Current) == "true" && ConsistencyText.NodeText(sh.Stale) == "false", "consistency report show current/stale text");
            check(sh.StaleReasons is { Count: 0 } && sh.Issues is { Count: 0 }, "consistency report show empty reason lists");
            check(sh.Report is not null && sh.Report.View is { Id: "cr_0123456789abcdef", PolicyId: "shared_core" }, "consistency report show embeds typed report");
            check(sh.Report?.View.Mismatches?[0]?.Repair?.Action == "card-reset", "consistency report show embedded nested repair");
            var raw = DocumentOf(sh.Report);
            check(raw is not null && raw["schema"]?.GetValue<string>() == "nf-consistency-report/1" && raw["report_digest"]?.GetValue<string>() == "0123456789abcdef0123", "consistency report show snapshot keeps embedded report document");
            check(raw is not null && !raw.ContainsKey("report") && !raw.ContainsKey("stale_reasons"), "consistency report show snapshot raw document is report node not envelope");
        }

        var stale = ConsistencyViewParser.ReportShow(Resp("{\"valid\":true,\"current\":false,\"stale\":true,\"stale_reasons\":[{\"code\":\"NF-CONS-036\",\"path\":\"$.report_digest\",\"message\":\"旧报告不冒充当前\",\"fix\":\"重跑 check\",\"unit_id\":null}],\"issues\":[],\"report\":" + ReportJson + "}"));
        check(stale is not null && ConsistencyText.Truth(stale.Stale) && !ConsistencyText.Truth(stale.Current), "consistency report show stale truth");
        check(stale?.StaleReasons is { Count: 1 } && stale.StaleReasons[0] is { Message: "旧报告不冒充当前", Fix: "重跑 check" }, "consistency report show stale reason fields");
        check(ConsistencyViewParser.ReportShow(Resp("{\"valid\":false,\"report\":null}")) is null, "consistency report show null report null");
        check(ConsistencyViewParser.ReportShow(Resp("{\"valid\":false}")) is null, "consistency report show missing report null");
        check(ConsistencyViewParser.ReportShow(Resp("{\"valid\":false,\"report\":[]}")) is null, "consistency report show non-object report null");
    }

    private static void SaveVerifyAndOperation(Action<bool, string> check)
    {
        var okv = ConsistencyViewParser.ReportVerify(Resp("""
        {"schema":"nf-consistency-report-verify/1","valid":true,"error_count":0,"issues":[],"report_id":"cr_0123456789abcdef","report_digest":"0123456789abcdef0123","recomputed_digest":"0123456789abcdef0123","current":true,"stale":false,"stale_reasons":[]}
        """));
        check(okv is not null && okv.Valid is not null && ConsistencyText.Truth(okv.Valid) && ConsistencyText.Truth(okv.Current) && !ConsistencyText.Truth(okv.Stale), "consistency verify ok truth");
        check(okv is { ReportDigest: "0123456789abcdef0123", RecomputedDigest: "0123456789abcdef0123" } && okv.Issues is { Count: 0 }, "consistency verify digests/issues");
        check(okv is not null && ConsistencyText.Short(okv.ReportDigest) == "0123456789abcdef…", "consistency verify digest short keeps ellipsis");

        var badv = ConsistencyViewParser.ReportVerify(Resp("""
        {"schema":"nf-consistency-report-verify/1","valid":false,"error_count":1,"issues":[{"code":"NF-CONS-007","path":"$","message":"digest 不可复算","fix":"重跑","unit_id":null}],"report_id":"cr_0123456789abcdef","report_digest":null,"recomputed_digest":null,"current":false,"stale":true,"stale_reasons":[]}
        """));
        check(badv is not null && !ConsistencyText.Truth(badv.Valid) && !ConsistencyText.Truth(badv.Current) && ConsistencyText.Truth(badv.Stale), "consistency verify bad truth");
        check(badv?.ReportDigest is null && badv?.RecomputedDigest is null && ConsistencyText.Short(badv?.ReportDigest) == "", "consistency verify null digests empty");
        check(badv?.Issues is { Count: 1 } && badv.Issues[0] is { Code: "NF-CONS-007", Path: "$", Message: "digest 不可复算", Fix: "重跑" }, "consistency verify issues fields");
        var stringTruth = ConsistencyViewParser.ReportVerify(Resp("{\"valid\":\"TrUe\",\"current\":\"false\",\"stale\":null}"));
        check(stringTruth is not null && ConsistencyText.Truth(stringTruth.Valid) && !ConsistencyText.Truth(stringTruth.Current) && !ConsistencyText.Truth(stringTruth.Stale), "consistency verify string truth tolerated");

        var saved = ConsistencyViewParser.ReportSave(Resp("""
        {"schema":"nf-consistency-report-save/1","ok":true,"already":true,"report_id":"cr_0123456789abcdef","report_digest":"0123456789abcdef0123","path":"consistency-reports/cr_0123456789abcdef.json","report":{}}
        """));
        check(saved is { ReportId: "cr_0123456789abcdef", Path: "consistency-reports/cr_0123456789abcdef.json", ReportDigest: "0123456789abcdef0123" } && ConsistencyText.Truth(saved.Already), "consistency save parsed already true");
        var savedNew = ConsistencyViewParser.ReportSave(Resp("{\"report_id\":\"cr_x\",\"already\":false,\"path\":\"p\"}"));
        check(savedNew is not null && !ConsistencyText.Truth(savedNew.Already) && savedNew.ReportId == "cr_x" && savedNew.Path == "p", "consistency save parsed already false");

        var op = ConsistencyViewParser.Operation(Resp("{\"already\":true,\"deck_id\":\"deck_1\"}"));
        check(op is not null && ConsistencyText.Truth(op.Already), "consistency repair operation already true");
        var emptyOp = ConsistencyViewParser.Operation(Resp("{}"));
        check(emptyOp is not null && !ConsistencyText.Truth(emptyOp.Already), "consistency repair operation empty object ok");
        var stringOp = ConsistencyViewParser.Operation(Resp("{\"already\":\"TRUE\"}"));
        check(stringOp is not null && ConsistencyText.Truth(stringOp.Already), "consistency repair operation string truth");
        check(ConsistencyViewParser.Operation(Resp("{\"already\":false}")) is { } falseOp && !ConsistencyText.Truth(falseOp.Already), "consistency repair operation already false");
    }

    private static void FallbackShapes(Action<bool, string> check)
    {
        var failed = Failed();
        check(ConsistencyViewParser.PolicyList(failed) is null && ConsistencyViewParser.PolicyShow(failed) is null && ConsistencyViewParser.ReportList(failed) is null, "consistency list/show null result null");
        check(ConsistencyViewParser.Check(failed) is null && ConsistencyViewParser.ReportShow(failed) is null && ConsistencyViewParser.ReportVerify(failed) is null, "consistency check/show/verify null result null");
        check(ConsistencyViewParser.ReportSave(failed) is null && ConsistencyViewParser.Operation(failed) is null, "consistency save/operation null result null");

        foreach (var bad in new[] { "[]", "null", "\"text\"", "42", "true" })
        {
            var resp = Resp(bad);
            check(ConsistencyViewParser.PolicyList(resp) is null, "consistency policy list non-object null: " + bad);
            check(ConsistencyViewParser.PolicyShow(resp) is null, "consistency policy show non-object null: " + bad);
            check(ConsistencyViewParser.ReportList(resp) is null, "consistency report list non-object null: " + bad);
            check(ConsistencyViewParser.Check(resp) is null, "consistency check non-object null: " + bad);
            check(ConsistencyViewParser.ReportShow(resp) is null, "consistency report show non-object null: " + bad);
            check(ConsistencyViewParser.ReportVerify(resp) is null, "consistency report verify non-object null: " + bad);
            check(ConsistencyViewParser.ReportSave(resp) is null, "consistency report save non-object null: " + bad);
            check(ConsistencyViewParser.Operation(resp) is null, "consistency repair operation non-object null: " + bad);
        }

        var emptyList = ConsistencyViewParser.PolicyList(Resp("{}"));
        check(emptyList is { Count: null, Policies: null }, "consistency policy list empty object defaults");
        var emptyShow = ConsistencyViewParser.PolicyShow(Resp("{}"));
        check(emptyShow is not null && emptyShow.Policy is null && emptyShow.Issues is null && emptyShow.Valid is null, "consistency policy show empty object defaults");
        var emptyReports = ConsistencyViewParser.ReportList(Resp("{}"));
        check(emptyReports is { Count: null, Reports: null }, "consistency report list empty object defaults");
        var emptyCheck = ConsistencyViewParser.Check(Resp("{}"));
        check(emptyCheck is not null && emptyCheck.View.Id is null && emptyCheck.View.Summary is null && emptyCheck.View.Units is null, "consistency check empty object defaults");
        check(DocumentOf(emptyCheck) is not null, "consistency check empty object keeps raw document");
        var emptyVerify = ConsistencyViewParser.ReportVerify(Resp("{}"));
        check(emptyVerify is not null && emptyVerify.Valid is null && emptyVerify.ReportDigest is null && emptyVerify.Issues is null, "consistency verify empty object defaults");
        var emptySave = ConsistencyViewParser.ReportSave(Resp("{}"));
        check(emptySave is not null && emptySave.ReportId is null && emptySave.Already is null, "consistency save empty object defaults");
    }
}
