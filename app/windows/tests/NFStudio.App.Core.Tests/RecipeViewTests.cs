using System.Text.Json;
using NFStudio.App.Core.Domain.Recipe;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：RecipePage typed view / parser / 文本语义单测（不依赖 core/UI）。</summary>
internal static class RecipeViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            Card(check);
            Draft(check);
            Upgrades(check);
            Diff(check);
            PreviewAndWrite(check);
            ListAndVerify(check);
            Rollback(check);
            Defaults(check);
        }
        catch (Exception ex)
        {
            check(false, "RecipeViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"x\",\"n\":12,\"t\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2]}");
        var r = doc.RootElement;
        check(RecipeText.Read(r, "s") == "x", "recipe S string");
        check(RecipeText.Read(r, "n") == "12", "recipe S number");
        check(RecipeText.Read(r, "t") == "true" && RecipeText.Read(r, "f") == "false", "recipe S bool");
        check(RecipeText.Read(r, "z") == "" && RecipeText.Read(r, "missing") == "", "recipe S null/missing");
        check(RecipeText.Read(r, "o") == "{\"a\":1}", "recipe S object compact json");
        check(RecipeText.Read(r, "a") == "[1,2]", "recipe S array compact json");
        check(RecipeText.RawValue(r, "a") == "[1,2]" && RecipeText.RawValue(r, "s") == "\"x\"", "recipe Raw present");
        check(RecipeText.RawValue(r, "z") == "" && RecipeText.RawValue(r, "missing") == "", "recipe Raw null/missing is empty");
        check(RecipeText.Raw(RecipeText.Object(r, "o")) == "{\"a\":1}", "recipe Raw nested object");
        check(RecipeText.Truth(r, "t") && !RecipeText.Truth(r, "f") && !RecipeText.Truth(r, "s"), "recipe Truth strict bool");
        using var strings = JsonDocument.Parse("{\"u\":\"TRUE\",\"no\":\"yes\"}");
        var s = strings.RootElement;
        check(!RecipeText.Truth(s, "u") && !RecipeText.Truth(s, "no"), "recipe Truth rejects string true");
        check(RecipeText.HasText(r, "o") && RecipeText.HasText(r, "t") && !RecipeText.HasText(r, "z") && !RecipeText.HasText(r, "missing"), "recipe HasText");
        check(RecipeText.ArrayCount(r, "a") == 2 && RecipeText.ArrayCount(r, "missing") == 0, "recipe ArrayCount");
        using var junk = JsonDocument.Parse("{\"items\":[{\"id\":\"a\"},1,null,\"x\",[1],{}]}");
        var j = junk.RootElement;
        check(RecipeText.ObjectItems(j, "items").Count == 2, "recipe ObjectItems skips non-object");
        check(RecipeText.ArrayCount(j, "items") == 6, "recipe ArrayCount includes junk");
        check(RecipeText.Root(Resp("[]")) is null && RecipeText.Root(Resp("null")) is null, "recipe Root non-object null");
    }

    private static void Card(Action<bool, string> check)
    {
        var c = RecipeViewParser.Card(Resp("""
{
  "status":"ready","runnable":true,"title":"T","form":"md","purpose":"P","purpose_from":"purpose",
  "recipe_ref":{"version":"1.2.0"},"card_id":"rc_1","card_digest":"cd","source_digest":"sd",
  "inputs":[
    {"slot":"s1","name":"N1","required":true,"kind":"text","from":"input","example":{"name":"e"}},
    {"slot":"s2","name":"N2","required":false,"kind":"text","from":"input","example":null},
    {"slot":"s3","name":"N3","kind":"text","from":"input"},
    {"slot":"s4","name":"N4","kind":"text","from":"input","example":""},
    {"slot":"s5","name":"N5","kind":"text","from":"input","example":false},
    "junk"
  ],
  "outputs":[{"label":"L","form":"md","from":"slot"},"junk"],
  "constraints":[{"text":"C","source":"recipe"},"junk"],
  "gates":[{"step":"1","block_on":"missing","prompt":"go"},"junk"],
  "example":{"name":"demo","last_result":"ok","expected_output_digest":"ed","run_ref":"rr"},
  "cost_hint":{"basis":"sig","note":"n"},
  "signals":{"window":"7d","runs":3,"latency":{"p50_ms":12.5,"p95_ms":40},"errors":{"rate_ppm":7},"saturation":{"basis":"queue"},"as_of":"t"},
  "gaps":[{"code":"G1","message":"M","fix":"F"},"junk"]
}
"""));
        check(c.Status == "ready" && c.RunnableText == "true", "recipe card status/runnable");
        check(c.Title == "T" && c.RecipeVersion == "1.2.0" && c.Form == "md", "recipe card title/version/form");
        check(c.Purpose == "P" && c.PurposeFrom == "purpose", "recipe card purpose");
        check(c.CardId == "rc_1" && c.CardDigest == "cd" && c.SourceDigest == "sd", "recipe card digests");
        check(c.Inputs.Count == 5, "recipe card inputs count");
        check(c.Inputs[0].HasExample && !c.Inputs[1].HasExample && !c.Inputs[2].HasExample && !c.Inputs[3].HasExample && c.Inputs[4].HasExample, "recipe card input example rule");
        check(c.Inputs[0].RequiredRaw == "true" && c.Inputs[1].RequiredRaw == "false" && c.Inputs[2].RequiredRaw == "", "recipe card required raw");
        check(c.Outputs.Count == 1 && c.Outputs[0].Label == "L" && c.Outputs[0].Form == "md" && c.Outputs[0].From == "slot", "recipe card outputs");
        check(c.Constraints.Count == 1 && c.Constraints[0].Text == "C" && c.Constraints[0].Source == "recipe", "recipe card constraints");
        check(c.Gates.Count == 1 && c.Gates[0].Step == "1" && c.Gates[0].BlockOn == "missing" && c.Gates[0].Prompt == "go", "recipe card gates");
        check(c.Example.Name == "demo" && c.Example.LastResult == "ok" && c.Example.ExpectedOutputDigest == "ed" && c.Example.RunRef == "rr", "recipe card example");
        check(c.Cost.Basis == "sig" && c.Cost.Note == "n", "recipe card cost");
        check(c.Signals.Window == "7d" && c.Signals.RunsRaw == "3" && c.Signals.P50MsRaw == "12.5" && c.Signals.P95MsRaw == "40", "recipe card signals latency");
        check(c.Signals.RatePpmRaw == "7" && c.Signals.SaturationBasisRaw == "\"queue\"" && c.Signals.AsOf == "t", "recipe card signals errors/as_of");
        check(c.Gaps.Count == 1 && c.Gaps[0].Code == "G1" && c.Gaps[0].Message == "M" && c.Gaps[0].Fix == "F", "recipe card gaps");
        var noSnap = RecipeViewParser.Card(Resp("{\"status\":\"blocked\"}"));
        check(noSnap.Status == "blocked" && noSnap.Example.Name == "" && noSnap.Cost.Note == "" && noSnap.Signals.Window == "" && noSnap.Signals.RunsRaw == "", "recipe card missing nested objects default");
        check(!noSnap.Example.GetType().IsValueType && noSnap.Cost is not null && noSnap.Signals is not null, "recipe card nested views non-null");
    }

    private static void Draft(Action<bool, string> check)
    {
        check(RecipeViewParser.StartDraft(Resp("{\"path\":\"orders/o1\"}")).Path == "orders/o1", "recipe draft path");
        check(RecipeViewParser.StartDraft(Resp("{\"path\":null}")).Path == "", "recipe draft null path");
    }

    private static void Upgrades(Action<bool, string> check)
    {
        var r = RecipeViewParser.Upgrades(Resp("""
{"items":[
 {"recipe_id":"r1","from":{"version":"1.0.0","digest":"d1"},"to":{"version":"1.1.0","digest":"d2"},
  "semver_relation":"minor","same_version_diff_digest":false,"breaking":true,"affected_count":2,
  "affected":[{"order_id":"o1","revision":3,"state":"draft","is_current":true},
               {"order_id":"o2","revision":1,"state":"draft","is_current":false},"junk"]},
 {"recipe_id":"r2","from":{"version":"1.0.0","digest":"d3"},"to":{"version":"1.0.0","digest":"d4"},
  "semver_relation":"same","same_version_diff_digest":true,"breaking":false,"affected_count":0,"affected":[]},
 "junk"
]}
"""));
        check(r.Items.Count == 2 && r.ItemsCount == 3, "recipe upgrades counts (junk counted)");
        check(r.Items[0].RecipeId == "r1" && r.Items[0].From.Version == "1.0.0" && r.Items[0].From.Digest == "d1", "recipe upgrade from ref");
        check(r.Items[0].To.Version == "1.1.0" && r.Items[0].To.Digest == "d2", "recipe upgrade to ref");
        check(!r.Items[0].SameVersionDiffDigest && r.Items[1].SameVersionDiffDigest, "recipe upgrade same_version flag");
        check(r.Items[0].SemverRelation == "minor" && r.Items[0].BreakingRaw == "true" && r.Items[0].AffectedCountRaw == "2", "recipe upgrade breaking/affected raw");
        check(r.Items[0].Affected.Count == 2, "recipe upgrade affected count skips junk");
        check(r.Items[0].Affected[0].OrderId == "o1" && r.Items[0].Affected[0].RevisionRaw == "3" && r.Items[0].Affected[0].State == "draft" && r.Items[0].Affected[0].IsCurrentRaw == "true", "recipe affected order fields");
        check(r.Items[0].Affected[1].IsCurrentRaw == "false", "recipe affected is_current raw false");
        check(r.Items[1].Affected.Count == 0, "recipe upgrade empty affected");
        var empty = RecipeViewParser.Upgrades(Resp("{}"));
        check(empty.Items.Count == 0 && empty.ItemsCount == 0, "recipe upgrades missing items");
    }

    private static void Diff(Action<bool, string> check)
    {
        var d = RecipeViewParser.Diff(Resp("""
{"from":{"recipe_id":"r1","version":"1.0.0","digest":"d1"},"to":{"recipe_id":"r1","version":"1.1.0","digest":"d2"},
 "same":false,"same_version_diff_digest":false,
 "severity":{"breaking":true,"compatible":false,"reasons":["removed_input"]},
 "diff_digest":"dd","changes":[
  {"kind":"changed","breaking":true,"path":"$.title","reason":"title_changed","old":"old","new":"new"},
  {"kind":"added","breaking":false,"path":"$.x","reason":"r","old":null,"new":{"a":1}},
  "junk"]}
"""));
        check(d.From.Id == "r1" && d.From.Version == "1.0.0" && d.To.Version == "1.1.0", "recipe diff from/to refs");
        check(d.FromDigest == "d1" && d.ToDigest == "d2" && d.DiffDigest == "dd", "recipe diff digests");
        check(d.SameRaw == "false" && d.SameVersionDiffDigestRaw == "false", "recipe diff same raw");
        check(d.Severity.BreakingRaw == "true" && d.Severity.CompatibleRaw == "false" && d.Severity.ReasonsRaw == "[\"removed_input\"]", "recipe diff severity raw");
        check(d.Changes.Count == 2 && d.ChangesCount == 3, "recipe diff changes counts");
        check(d.Changes[0].Kind == "changed" && d.Changes[0].Breaking && d.Changes[0].Path == "$.title" && d.Changes[0].Reason == "title_changed", "recipe diff breaking change");
        check(d.Changes[0].OldRaw == "\"old\"" && d.Changes[0].NewRaw == "\"new\"", "recipe diff old/new raw quoted");
        check(!d.Changes[1].Breaking && d.Changes[1].OldRaw == "" && d.Changes[1].NewRaw == "{\"a\":1}", "recipe diff null old vs object new");
        var same = RecipeViewParser.Diff(Resp("{\"same\":true,\"changes\":[]}"));
        check(same.SameRaw == "true" && same.Changes.Count == 0 && same.ChangesCount == 0, "recipe diff empty changes");
    }

    private static void PreviewAndWrite(Action<bool, string> check)
    {
        var rec = RecipeViewParser.Preview(Resp("""
{"id":"m1","state":"preview","migration_digest":"md","diff_digest":"dd",
 "order_ref":{"order_id":"o1","revision":5},
 "from":{"recipe_id":"r1","version":"1.0.0","digest":"d1"},
 "to":{"recipe_id":"r1","version":"1.1.0","digest":"d2"},
 "preview":{"impact":"low","can_build":"unknown","dry_run_verdict":null,"parameters_source":"order",
  "parameters":{"a":1},"effective_parameters":{"a":1,"b":2},"defaulted":["b"],
  "param_issues":[{"code":"p1","path":"$.a","message":"m","fix":"f"},"junk"],
  "blockers":[{"code":"b1","path":"$","message":"m2","fix":"f2"}]}}
"""));
        var pv = rec.Preview;
        check(rec.Id == "m1" && rec.MigrationDigest == "md" && rec.DiffDigest == "dd", "recipe preview record ids");
        check(rec.OrderRef.OrderId == "o1" && rec.OrderRef.RevisionRaw == "5", "recipe preview order_ref");
        check(rec.FromVersion == "1.0.0" && rec.ToVersion == "1.1.0", "recipe preview versions");
        check(pv.Impact == "low" && pv.CanBuild == "unknown" && pv.DryRunVerdictRaw == "", "recipe preview impact/can_build/null raw");
        check(pv.ParametersSource == "order" && pv.ParametersRaw == "{\"a\":1}" && pv.EffectiveParametersRaw == "{\"a\":1,\"b\":2}" && pv.DefaultedRaw == "[\"b\"]", "recipe preview parameters raw");
        check(pv.ParamIssues.Count == 1 && pv.ParamIssues[0].Code == "p1" && pv.ParamIssues[0].Path == "$.a" && pv.ParamIssues[0].Message == "m" && pv.ParamIssues[0].Fix == "f", "recipe preview param_issues");
        check(pv.Blockers.Count == 1 && pv.Blockers[0].Code == "b1" && pv.Blockers[0].Fix == "f2", "recipe preview blockers");

        var applied = RecipeViewParser.Apply(Resp("""
{"id":"m2","state":"applied","migration_digest":"md2",
 "applied":{"new_order_ref":{"order_id":"o1","revision":6,"release_digest":"rd"},
  "verification":{"param_ok":true,"can_build":"yes","dry_run_verdict":"pass"}}}
"""));
        check(applied.State == "applied" && applied.Id == "m2" && applied.MigrationDigest == "md2", "recipe apply state/id/digest");
        check(applied.Applied.NewOrderRef.RevisionRaw == "6" && applied.Applied.ReleaseDigest == "rd", "recipe apply new_order_ref/release_digest");
        check(applied.Applied.Verification.ParamOkRaw == "true" && applied.Applied.Verification.CanBuild == "yes" && applied.Applied.Verification.DryRunVerdictRaw == "\"pass\"", "recipe apply verification raw");

        var stay = RecipeViewParser.Stay(Resp("""
{"id":"m3","state":"rejected","decision":{"kind":"stay","reason":"why","by":"user","at":"t"},"migration_digest":"md3"}
"""));
        check(stay.State == "rejected" && stay.Id == "m3" && stay.MigrationDigest == "md3", "recipe stay state/id/digest");
        check(stay.Decision.Kind == "stay" && stay.Decision.Reason == "why" && stay.Decision.By == "user" && stay.Decision.At == "t", "recipe stay decision");

        var bad = RecipeViewParser.Apply(Resp("{\"state\":\"applied\",\"applied\":null}"));
        check(bad.Applied.NewOrderRef.RevisionRaw == "" && bad.Applied.Verification.ParamOkRaw == "", "recipe apply null applied defaults");
    }

    private static void ListAndVerify(Action<bool, string> check)
    {
        var r = RecipeViewParser.List(Resp("""
{"total":2,"items":[
 {"id":"m1","state":"applied","decision":{"kind":"migrate","reason":"why","by":"user","at":"t"},
  "order_ref":{"order_id":"o1","revision":3},
  "applied":{"new_order_ref":{"revision":6,"release_digest":"rd"},"verification":{}},
  "rollback_of":null,"rolled_back_by":"m2","from":{"version":"1.0.0"},"to":{"version":"1.1.0"},
  "diff_digest":"dd","migration_digest":"md"},
 "junk"],
 "invalid":[{"file":"bad.json","error":{"code":"E1","message":"bad"}},"junk"]}
"""));
        check(r.Items.Count == 1 && r.ItemsCount == 2, "recipe list counts (junk counted)");
        check(r.Invalid.Count == 1 && r.InvalidCount == 2 && r.TotalRaw == "2", "recipe list invalid counts/total raw");
        var m = r.Items[0];
        check(m.Id == "m1" && m.State == "applied" && m.MigrationDigest == "md" && m.DiffDigest == "dd", "recipe migration fields");
        check(m.Decision.Kind == "migrate" && m.Decision.Reason == "why" && m.Decision.By == "user" && m.Decision.At == "t", "recipe migration decision");
        check(m.OrderRef.OrderId == "o1" && m.OrderRef.RevisionRaw == "3" && m.Applied.NewOrderRef.RevisionRaw == "6", "recipe migration refs");
        check(m.RollbackOf == "" && m.RolledBackBy == "m2" && m.FromVersion == "1.0.0" && m.ToVersion == "1.1.0", "recipe migration rollback/version");
        check(r.Invalid[0].File == "bad.json" && r.Invalid[0].Code == "E1" && r.Invalid[0].Message == "bad", "recipe invalid migration fields");

        var v = RecipeViewParser.Verify(Resp("""
{"ok":true,"verdict":"verified","state":"applied","digest_match":true,"checks":{"a":1},
 "issues":[{"code":"c","path":"p","message":"m","fix":"f"},"junk"]}
"""));
        check(v.OkRaw == "true" && v.Verdict == "verified" && v.State == "applied" && v.DigestMatchRaw == "true", "recipe verify scalars raw");
        check(v.ChecksRaw == "{\"a\":1}" && v.Issues.Count == 1, "recipe verify checks raw + issues skip junk");
        check(v.Issues[0].Code == "c" && v.Issues[0].Path == "p" && v.Issues[0].Message == "m" && v.Issues[0].Fix == "f", "recipe verify issue fields");
    }

    private static void Rollback(Action<bool, string> check)
    {
        var rv = RecipeViewParser.RollbackPreview(Resp("""
{"rollback_of":"m1","migration_digest":"rmd","diff_digest":"rdd",
 "from":{"version":"1.1.0"},"to":{"version":"1.0.0"},
 "preview":{"impact":"low","can_build":"yes","param_issues":[],"blockers":[{"code":"b","path":"p","message":"m","fix":"f"}]}}
"""));
        check(rv.RollbackOf == "m1" && rv.MigrationDigest == "rmd" && rv.DiffDigest == "rdd", "recipe rollback preview ids");
        check(rv.FromVersion == "1.1.0" && rv.ToVersion == "1.0.0", "recipe rollback preview versions");
        check(rv.Preview.Impact == "low" && rv.Preview.CanBuild == "yes" && rv.Preview.Blockers.Count == 1 && rv.Preview.ParamIssues.Count == 0, "recipe rollback preview blockers");

        var rb = RecipeViewParser.Rollback(Resp("""
{"id":"m4","rollback_of":"m1","migration_digest":"md4","applied":{"new_order_ref":{"revision":7,"release_digest":"rd"}}}
"""));
        check(rb.Id == "m4" && rb.RollbackOf == "m1" && rb.MigrationDigest == "md4", "recipe rollback result ids");
        check(rb.Applied.NewOrderRef.RevisionRaw == "7" && rb.Applied.ReleaseDigest == "rd", "recipe rollback applied ref");
    }

    private static void Defaults(Action<bool, string> check)
    {
        var empty = RecipeViewParser.Card(Resp("null"));
        check(empty.Status == "" && empty.RunnableText == "" && empty.Title == "" && empty.Inputs.Count == 0, "recipe card null result defaults");
        var array = RecipeViewParser.Card(Resp("[1,2]"));
        check(array.Status == "" && array.Gaps.Count == 0, "recipe card array result defaults");
        var missing = RecipeViewParser.Card(CoreResponse.Parse("{\"ok\":false,\"exit\":1}"));
        check(missing.Status == "" && missing.Signals.Window == "", "recipe card no result defaults");
        check(RecipeViewParser.Upgrades(Resp("null")).Items.Count == 0, "recipe upgrades null result defaults");
        check(RecipeViewParser.Diff(Resp("null")).Changes.Count == 0, "recipe diff null result defaults");
        check(RecipeViewParser.Preview(Resp("null")).Id == "", "recipe preview null result defaults");
        check(RecipeViewParser.Apply(Resp("null")).State == "", "recipe apply null result defaults");
        check(RecipeViewParser.Stay(Resp("null")).Id == "", "recipe stay null result defaults");
        check(RecipeViewParser.List(Resp("null")).Items.Count == 0, "recipe list null result defaults");
        check(RecipeViewParser.Verify(Resp("null")).Verdict == "", "recipe verify null result defaults");
        check(RecipeViewParser.RollbackPreview(Resp("null")).RollbackOf == "", "recipe rollback preview null result defaults");
        check(RecipeViewParser.Rollback(Resp("null")).Id == "", "recipe rollback null result defaults");
    }
}
