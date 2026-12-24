using System.Text.Json;
using NFStudio.App.Core.Domain.Candidates;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：CandidatesPage typed view / parser / 文本语义单测（不依赖 core/UI）。</summary>
internal static class CandidatesViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            Submit(check);
            List(check);
            Show(check);
            Diff(check);
            Verify(check);
            Accept(check);
            RejectReviseDiscard(check);
            Malformed(check);
        }
        catch (Exception ex)
        {
            check(false, "CandidatesViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson)
    {
        var envelope = "{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}";
        return CoreResponse.Parse(envelope);
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"x\",\"n\":12,\"t\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2]}");
        var r = doc.RootElement;
        check(CandidateText.Read(r, "s") == "x", "candidate S string");
        check(CandidateText.Read(r, "n") == "12", "candidate S number");
        check(CandidateText.Read(r, "t") == "true" && CandidateText.Read(r, "f") == "false", "candidate S bool");
        check(CandidateText.Read(r, "z") == "" && CandidateText.Read(r, "missing") == "", "candidate S null/missing");
        check(CandidateText.Read(r, "o") == "{\"a\":1}", "candidate S object compact json");
        check(CandidateText.Read(r, "a") == "[1,2]", "candidate S array compact json");
        check(CandidateText.Truth(r, "t") && !CandidateText.Truth(r, "f") && !CandidateText.Truth(r, "n"), "candidate Truth strict");
        using var strs = JsonDocument.Parse("{\"u\":\"TRUE\",\"l\":\"true\",\"no\":\"yes\",\"nul\":null}");
        var s = strs.RootElement;
        check(CandidateText.Truth(s, "u") && CandidateText.Truth(s, "l"), "candidate Truth string true");
        check(!CandidateText.Truth(s, "no") && !CandidateText.Truth(s, "nul") && !CandidateText.Truth(s, "missing"), "candidate Truth string false");
        check(CandidateText.RawValue(r, "a", "[]") == "[1,2]", "candidate raw array");
        check(CandidateText.RawValue(r, "z", "[]") == "[]" && CandidateText.RawValue(r, "missing", "null") == "null", "candidate raw fallback");
        check(CandidateText.RawValue(r, "s", "x") == "\"x\"", "candidate raw string quoted");
    }

    private static void Submit(Action<bool, string> check)
    {
        var r = CandidatesViewParser.Submit(Resp("""
{"batch_id":"cb_1","batch_digest":"bd","candidate_ids":["cd_1","cd_2"],"already":true,"changed":false,"receipt_digest":"rd",
 "batch":{"batch_id":"cb_1","status":"open","batch_digest":"bd2",
  "target":{"path":"drafts/a.md","baseline_digest":"base","baseline_bytes":12},
  "origin":{"actor":"agent:x","provider":"p","model":{"name":"m"},"context_digest":"ctx","session":"s1","input_refs":[{"kind":"note","ref":"n1"}]},
  "items":[{"candidate_id":"cd_1","label":"L","status":"pending","revision":1,"output_digest":"od","after_digest":"ad","applied_digest":"ap","item_digest":"id",
   "validation":{"valid":true,"task_checked":false,"task_id":"st_1","task_digest":"td","issues":[{"rule_id":"r1","severity":"error","code":"C1","path":"$.x","message":"bad","fix":"do"},"junk"],"checks":[1,2,3]},
   "decision":{"action":"submitted","by":"studio","at":"t","reason":"r"},
   "diff":{"algorithm":"myers","exact":true,"changed":true,"before_digest":"b0","after_digest":"a0","stats":{"added":2,"removed":1,"equal":3},
    "hunks":[{"a_start":1,"a_count":1,"b_start":1,"b_count":2,"lines":[{"op":"-","text":"old\n"},{"op":"+","text":"new\n"},"junk"]},"junk"]}},"junk"]}}
"""));
        check(r is not null, "submit parsed");
        if (r is null) return;
        check(r.BatchId == "cb_1" && r.BatchDigest == "bd" && r.Already == "true" && r.Changed == "false" && r.ReceiptDigest == "rd", "submit root fields");
        check(r.CandidateIdsJson == "[\"cd_1\",\"cd_2\"]", "submit candidate_ids raw json");
        var b = r.Batch;
        check(b is not null && b.BatchId == "cb_1" && b.Status == "open" && b.BatchDigest == "bd2", "submit batch");
        if (b is null) return;
        check(b.FirstItemId == "cd_1" && b.Items.Count == 1, "submit first item id");
        check(b.Target is { Path: "drafts/a.md", BaselineDigest: "base", BaselineBytes: "12" }, "submit target provenance");
        check(b.Origin is { Actor: "agent:x", Provider: "p", ContextDigest: "ctx", Session: "s1" }, "submit origin display fields");
        check(b.Origin?.ModelJson == "{\"name\":\"m\"}", "submit model raw json");
        check(b.Origin?.InputRefsJson == "[{\"kind\":\"note\",\"ref\":\"n1\"}]", "submit input_refs raw json");
        var it = b.Items[0];
        check(it.CandidateId == "cd_1" && it.Label == "L" && it.Status == "pending" && it.Revision == "1", "submit item fields");
        check(it.OutputDigest == "od" && it.AfterDigest == "ad" && it.AppliedDigest == "ap" && it.ItemDigest == "id", "submit item digests");
        check(it.Validation is { Valid: "true", TaskChecked: "false", TaskId: "st_1", TaskDigest: "td", IssuesCount: 2, ChecksCount: 3 }, "submit validation counts/fields");
        check(it.Validation?.Issues.Count == 1 && it.Validation.Issues[0] is { RuleId: "r1", Severity: "error", Code: "C1", Path: "$.x", Message: "bad", Fix: "do" }, "submit validation issues");
        check(it.Decision is { Action: "submitted", By: "studio", At: "t", Reason: "r" }, "submit decision");
        check(it.Diff is { Algorithm: "myers", Exact: "true", Changed: "true", BeforeDigest: "b0", AfterDigest: "a0" }, "submit diff fields");
        check(it.Diff?.Stats is { Added: "2", Removed: "1", Equal: "3" }, "submit diff stats");
        check(it.Diff?.Hunks.Count == 1, "submit diff hunks skip junk");
        var h = it.Diff?.Hunks[0];
        check(h is { AStart: "1", ACount: "1", BStart: "1", BCount: "2" } && h.Lines.Count == 2, "submit diff hunk fields");
        check(h?.Lines[0].Op == "-" && h?.Lines[0].Text == "old\n" && h?.Lines[1].Op == "+" && h?.Lines[1].Text == "new\n", "submit diff lines");

        var sparse = CandidatesViewParser.Submit(Resp("{\"batch\":{\"items\":[1,{\"candidate_id\":\"cd_9\"}]}}"));
        check(sparse?.CandidateIdsJson == "[]" && sparse.Changed == "" && sparse.Batch?.FirstItemId is null, "submit sparse fallbacks/first non-object");
        var noItems = CandidatesViewParser.Submit(Resp("{\"batch\":{\"items\":[{\"label\":\"x\"}]}}"));
        check(noItems?.Batch?.FirstItemId == "", "submit first object missing id sets empty");
        var noBatch = CandidatesViewParser.Submit(Resp("{\"batch_id\":\"cb_2\"}"));
        check(noBatch?.Batch is null, "submit missing batch is null");
    }

    private static void List(Action<bool, string> check)
    {
        var r = CandidatesViewParser.List(Resp("""
{"count":2,"list_digest":"ld","root":"/root",
 "candidates":[{"candidate_id":"cd_1","status":"pending","revision":2,"batch_id":"cb_1","target_path":"a.md","provider":"p","model_name":"m","label":"L"},"junk"],
 "invalid":[{"path":"candidates/batches/x.json","code":"NF-CAND-008","message":"bad"},"junk"]}
"""));
        check(r is not null && r.Count == "2" && r.ListDigest == "ld" && r.Root == "/root", "list root fields");
        check(r?.Candidates.Count == 1, "list candidates skip junk");
        check(r?.Candidates[0] is { CandidateId: "cd_1", Status: "pending", Revision: "2", BatchId: "cb_1", TargetPath: "a.md", Provider: "p", ModelName: "m", Label: "L" }, "list candidate fields");
        check(r?.Invalid.Count == 1 && r.Invalid[0] is { Path: "candidates/batches/x.json", Code: "NF-CAND-008", Message: "bad" }, "list invalid fields");
    }

    private static void Show(Action<bool, string> check)
    {
        var r = CandidatesViewParser.Show(Resp("""
{"kind":"candidate","valid":"true","issues":[{"severity":"warning","code":"C","path":"$","message":"m","fix":"f"}],
 "batch_id":"cb_1","batch_digest":"bd","show_digest":"sd",
 "candidate":{"candidate_id":"cd_1","batch_id":"cb_1","label":"L","status":"accepted","revision":2,"output_digest":"od","after_digest":"ad","applied_digest":"ap","item_digest":"id","acceptance_id":"ac_1","acceptance_digest":"acd","accepted_at":"at","accepted_by":"by",
  "validation":{"valid":true,"task_checked":true,"task_id":"st","task_digest":"td","issues":[],"checks":[]},
  "decision":{"action":"accepted","by":"studio","at":"t","reason":"ok"},
  "history":[{"revision":1,"status":"pending","output_digest":"old","archived_at":"x","archived_by":"y","reason":"z"},"junk",{"revision":2}]},
 "target":{"path":"a.md","baseline_digest":"base","baseline_bytes":3},
 "current_target_digest":"cur",
 "diff":{"algorithm":"myers","exact":true,"changed":false,"before_digest":"b","after_digest":"a","stats":{"added":0,"removed":0,"equal":1},"hunks":[]},
 "history":[{"revision":1,"status":"pending","output_digest":"old","archived_at":"x","archived_by":"y","reason":"z"},"junk"],
 "acceptance":{"acceptance_id":"ac_1","acceptance_digest":"acd","applied_digest":"ap"},"acceptance_valid":"true"}
"""));
        check(r is not null && r.Kind == "candidate" && r.Valid == "true" && r.ValidTruth && r.BatchId == "cb_1" && r.BatchDigest == "bd" && r.ShowDigest == "sd", "show candidate root fields");
        check(r?.Issues.Count == 1 && r.Issues[0] is { RuleId: "", Severity: "warning", Code: "C", Path: "$", Message: "m", Fix: "f" }, "show issues");
        var c = r?.Candidate;
        check(c is not null && c.CandidateId == "cd_1" && c.Revision == "2" && c.AcceptedBy == "by" && c.AcceptanceId == "ac_1", "show candidate item fields");
        check(c?.HistoryCount == 3 && c.History.Count == 2, "show candidate history count vs object lines");
        check(r?.History.Count == 1 && r.History[0] is { Revision: "1", Status: "pending", OutputDigest: "old", ArchivedAt: "x", ArchivedBy: "y", Reason: "z" }, "show root history");
        check(r?.Target is { Path: "a.md", BaselineDigest: "base", BaselineBytes: "3" } && r.CurrentTargetDigest == "cur", "show target/current");
        check(r?.Diff is { Algorithm: "myers", Changed: "false" }, "show diff");
        check(r?.Acceptance is { AcceptanceId: "ac_1", AcceptanceDigest: "acd", AppliedDigest: "ap" } && r.AcceptanceValid == "true", "show acceptance");

        var batch = CandidatesViewParser.Show(Resp("""
{"kind":"batch","valid":true,"issues":[],"batch_id":"cb_1","batch_digest":"bd","show_digest":"sd",
 "batch":{"batch_id":"cb_1","status":"open","batch_digest":"bd2","target":{"path":"a.md","baseline_digest":"base","baseline_bytes":3},
  "origin":{"actor":"a","provider":"p","model":"not-object","input_refs":null},
  "items":[{"candidate_id":"cd_1","status":"pending","revision":1,"output_digest":"od"}]}}
"""));
        check(batch is not null && batch.Kind == "batch" && batch.ValidTruth && batch.Candidate is null, "show batch root");
        check(batch?.Batch is { Status: "open", BatchDigest: "bd2" } b2 && b2.Items.Count == 1, "show batch body");
        check(batch?.Batch?.Origin is { ModelJson: "null", InputRefsJson: "[]" }, "show origin non-object model/null refs fallback");
        var noAccept = CandidatesViewParser.Show(Resp("{\"kind\":\"candidate\",\"valid\":\"TRUE\"}"));
        check(noAccept?.ValidTruth == true && noAccept.Acceptance is null && noAccept.Candidate is null && noAccept.Kind == "candidate", "show sparse candidate");
        var missingKind = CandidatesViewParser.Show(Resp("{\"valid\":false}"));
        check(missingKind is not null && missingKind.Kind == "" && !missingKind.ValidTruth, "show missing kind/valid");
    }

    private static void Diff(Action<bool, string> check)
    {
        var r = CandidatesViewParser.Diff(Resp("""
{"candidate_id":"cd_1","target_path":"a.md","status":"pending","revision":1,"changed":true,"stale":false,
 "baseline_digest":"bd","after_digest":"ad","current_target_digest":"cur","before":"old\n","after":"new\n","diff_digest":"dd",
 "diff":{"algorithm":"myers","exact":true,"changed":true,"before_digest":"b","after_digest":"a","stats":{"added":1,"removed":1,"equal":0},
  "hunks":[{"a_start":1,"a_count":1,"b_start":1,"b_count":1,"lines":[{"op":"-","text":"old\n"},{"op":"+","text":"new\n"}]}]}}
"""));
        check(r is not null && r.CandidateId == "cd_1" && r.TargetPath == "a.md" && r.Status == "pending" && r.Revision == "1", "diff fields");
        check(r is { Changed: "true", Stale: "false", StaleTruth: false, HasAfter: true, After: "new\n", Before: "old\n" }, "diff before/after/stale");
        check(r?.BaselineDigest == "bd" && r.AfterDigest == "ad" && r.CurrentTargetDigest == "cur" && r.DiffDigest == "dd", "diff digests");
        check(r?.Diff?.Hunks.Count == 1 && r.Diff.Hunks[0].Lines.Count == 2 && r.Diff.Hunks[0].Lines[1].Op == "+", "diff hunks lines");
        var noAfter = CandidatesViewParser.Diff(Resp("{\"stale\":\"TRUE\",\"after\":null,\"before\":null}"));
        check(noAfter is not null && !noAfter.HasAfter && noAfter.After == "" && noAfter.Before == "" && noAfter.StaleTruth, "diff null after/before + string truth");
        var missingAfter = CandidatesViewParser.Diff(Resp("{\"stale\":true}"));
        check(missingAfter is not null && !missingAfter.HasAfter && missingAfter.StaleTruth, "diff missing after/stale bool");
        var numberAfter = CandidatesViewParser.Diff(Resp("{\"after\":12,\"stale\":\"yes\"}"));
        check(numberAfter is not null && numberAfter.HasAfter && numberAfter.After == "12" && !numberAfter.StaleTruth, "diff non-string after/truth");
    }

    private static void Verify(Action<bool, string> check)
    {
        var r = CandidatesViewParser.Verify(Resp("""
{"ok":false,"checked":2,"verify_digest":"vd",
 "batches":[{"batch_id":"cb_1","valid":true,"batch_digest_match":true,"path":"candidates/batches/cb_1.json",
  "items":[{"candidate_id":"cd_1","status":"accepted","valid":true,"item_digest_match":true,"target_matches_baseline":true,"target_matches_applied":false,"acceptance_ok":true},"junk"],
  "issues":[]},"junk"],
 "issues":[{"code":"NF-CAND-007","severity":"error","path":"$.x","message":"bad","fix":"restore"}]}
"""));
        check(r is not null && r.Ok == "false" && r.Checked == "2" && r.VerifyDigest == "vd", "verify root");
        check(r?.Batches.Count == 1, "verify skip junk batches");
        check(r?.Batches[0] is { BatchId: "cb_1", Valid: "true", BatchDigestMatch: "true", Path: "candidates/batches/cb_1.json" } b1 && b1.Items.Count == 1, "verify batch");
        check(r?.Batches[0].Items[0] is { CandidateId: "cd_1", Status: "accepted", Valid: "true", ItemDigestMatch: "true", TargetMatchesBaseline: "true", TargetMatchesApplied: "false", AcceptanceOk: "true" }, "verify item");
        check(r?.Issues.Count == 1 && r.Issues[0] is { Code: "NF-CAND-007", Severity: "error", Path: "$.x", Message: "bad", Fix: "restore", RuleId: "" }, "verify issues");
    }

    private static void Accept(Action<bool, string> check)
    {
        var ok = CandidatesViewParser.Accept(Resp("""
{"ok":true,"issues":[],"acceptance_id":"ac_1","acceptance_digest":"acd","acceptance_path":"candidates/acceptances/cd_1.json",
 "applied_digest":"ap","already":false,"changed":true,"receipt_digest":"rd","candidate_id":"cd_1",
 "target":{"path":"a.md","baseline_digest":"bd","applied_digest":"ap"},"status":"accepted","applied":true,"batch_digest":"bd2",
 "candidate":{"candidate_id":"cd_1","status":"accepted"},
 "diff":{"algorithm":"myers","exact":true,"changed":false,"before_digest":"b","after_digest":"a","stats":null,"hunks":[]}}
"""));
        check(ok is not null && ok.Ok == "true" && ok.OkTruth && ok.Issues.Count == 0, "accept success root");
        check(ok?.AcceptanceId == "ac_1" && ok.AcceptanceDigest == "acd" && ok.AcceptancePath == "candidates/acceptances/cd_1.json" && ok.AppliedDigest == "ap", "accept fields");
        check(ok is { Already: "false", Changed: "true", ReceiptDigest: "rd", CandidateId: "cd_1", Status: "accepted", Applied: "true", BatchDigest: "bd2" }, "accept flags");
        check(ok?.Target is { Path: "a.md" } && ok.Candidate?.CandidateId == "cd_1" && ok.Diff is not null, "accept candidate/target/diff");
        var rejected = CandidatesViewParser.Accept(Resp("""
{"ok":"false","issues":[{"severity":"error","code":"C","path":"$","message":"m","fix":"f"}],"status":"rejected","applied":false,"batch_digest":"bd","receipt_digest":"rd","candidate":{"candidate_id":"cd_2"}}
"""));
        check(rejected is not null && rejected.Ok == "false" && !rejected.OkTruth && rejected.Issues.Count == 1, "accept rejected root");
        check(rejected is { Status: "rejected", Applied: "false", BatchDigest: "bd", ReceiptDigest: "rd", Target: null }, "accept rejected fields");
    }

    private static void RejectReviseDiscard(Action<bool, string> check)
    {
        var rej = CandidatesViewParser.Reject(Resp("{\"candidate_id\":\"cd_1\",\"status\":\"rejected\",\"already\":true,\"changed\":false,\"receipt_digest\":\"rd\",\"candidate\":{\"candidate_id\":\"cd_1\",\"status\":\"rejected\"}}"));
        check(rej is not null && rej.CandidateId == "cd_1" && rej.Status == "rejected" && rej.Already == "true" && rej.Changed == "false" && rej.ReceiptDigest == "rd" && rej.Candidate?.Status == "rejected", "reject fields");

        var rev = CandidatesViewParser.Revise(Resp("""
{"candidate_id":"cd_1","status":"pending","revision":2,"history_count":2,"already":false,"changed":true,"receipt_digest":"rd",
 "candidate":{"candidate_id":"cd_1","status":"pending","revision":2,"history":[{"revision":1,"status":"pending","output_digest":"o1","archived_at":"x","archived_by":"y","reason":"z"},"junk",{"revision":9}]},
 "diff":{"algorithm":"myers","exact":true,"changed":true,"before_digest":"b","after_digest":"a","hunks":[]}}
"""));
        check(rev is not null && rev.CandidateId == "cd_1" && rev.Status == "pending" && rev.Revision == "2" && rev.HistoryCount == "2" && rev.Already == "false" && rev.Changed == "true" && rev.ReceiptDigest == "rd", "revise fields");
        check(rev?.Candidate?.HistoryCount == 3 && rev.Candidate.History.Count == 2 && rev.Candidate.History[0].OutputDigest == "o1", "revise candidate history count vs objects");
        check(rev?.Diff is not null && rev.Candidate?.Status == "pending", "revise diff/candidate");
        var nr = CandidatesViewParser.Revise(Resp("{\"status\":\"needs_revision\",\"already\":true}"));
        check(nr is not null && nr.Status == "needs_revision" && nr.Candidate is null && nr.HistoryCount == "", "revise needs_revision missing candidate");

        var disc = CandidatesViewParser.Discard(Resp("{\"batch_id\":\"cb_1\",\"discarded_ids\":[\"cd_1\"],\"kept_ids\":[\"cd_2\"],\"accepted_ids\":[\"cd_2\"],\"already\":false,\"changed\":true,\"batch_digest\":\"bd\"}"));
        check(disc is not null && disc.BatchId == "cb_1" && disc.DiscardedIdsJson == "[\"cd_1\"]" && disc.KeptIdsJson == "[\"cd_2\"]" && disc.AcceptedIdsJson == "[\"cd_2\"]", "discard raw arrays");
        check(disc is { Already: "false", Changed: "true", BatchDigest: "bd" }, "discard flags");
        var sparse = CandidatesViewParser.Discard(Resp("{\"batch_id\":\"cb_1\"}"));
        check(sparse?.DiscardedIdsJson == "[]" && sparse.KeptIdsJson == "[]" && sparse.AcceptedIdsJson == "[]", "discard array fallbacks");
    }

    private static void Malformed(Action<bool, string> check)
    {
        check(CandidatesViewParser.Submit(Resp("[]")) is null, "malformed array result -> null");
        check(CandidatesViewParser.List(Resp("\"x\"")) is null, "malformed string result -> null");
        check(CandidatesViewParser.Show(Resp("null")) is null, "malformed null result -> null");
        check(CandidatesViewParser.Diff(Resp("12")) is null, "malformed number result -> null");
        check(CandidatesViewParser.Verify(Resp("true")) is null, "malformed bool result -> null");
        check(CandidatesViewParser.Accept(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "missing result -> null");
        check(CandidatesViewParser.Reject(CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"result\":null}")) is null, "null result -> null");
    }
}
