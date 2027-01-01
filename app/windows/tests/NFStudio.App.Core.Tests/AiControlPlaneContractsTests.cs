using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>
/// branch-80: thin AI control-plane wrappers (AiActions, Card, Candidates, AiLedger, Point).
/// Each public bridge is exercised over the managed CoreClient seam so the exact core op name,
/// argument trimming/omission rules, requested write gate (confirm/reason), success and error
/// propagation are asserted. No native core state is required for these bridging contracts.
/// </summary>
internal static class AiControlPlaneContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        AiActions(check);
        Card(check);
        Candidates(check);
        AiLedger(check);
        Point(check);
        PortGraph(check);
        PortGraphView(check);
        PortGraphWrites(check);
        PortGraphWriteWrappers(check);
        PortGraphUiActionsTests(check);
    }

    private static void AiActions(Action<bool, string> check)
    {
        const string p = "branch80.aiactions.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-aiactions");
            try
            {
                var svc = new AiActionsService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new AiActionsService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.Kinds();
                check(r.Ok && probe.Last.Op == "action-kinds" && probe.Last.In.Count == 0, p + "kinds");

                r = svc.Show("   ", "   ", null);
                check(r.Ok && probe.Last.Op == "action-show"
                    && !probe.Last.In.ContainsKey("action_id") && !probe.Last.In.ContainsKey("session_id")
                    && !probe.Last.In.ContainsKey("seq"), p + "show omits blanks");
                r = svc.Show("  act_1 ", " sess_1 ", 7);
                check(probe.Last.In["action_id"]?.GetValue<string>() == "act_1"
                    && probe.Last.In["session_id"]?.GetValue<string>() == "sess_1"
                    && probe.Last.In["seq"]?.GetValue<int>() == 7, p + "show trims and includes seq");
                r = svc.Show(null, null, 0);
                check(probe.Last.In["seq"]?.GetValue<int>() == 0 && probe.Last.In["action_id"] is null, p + "show null id / seq zero");

                r = svc.Journal(NullText);
                check(r.Ok && probe.Last.Op == "action-journal" && probe.Last.In["session_id"]?.GetValue<string>() == "", p + "journal null session");
                r = svc.Journal("  s1  ");
                check(probe.Last.In["session_id"]?.GetValue<string>() == "s1", p + "journal trims session");

                r = svc.Sessions();
                check(r.Ok && probe.Last.Op == "action-sessions" && probe.Last.In["root"]?.GetValue<string>() == home, p + "sessions");

                r = svc.Replay("s1");
                check(r.Ok && probe.Last.Op == "action-replay" && probe.Last.In["session_id"]?.GetValue<string>() == "s1"
                    && !probe.Last.In.ContainsKey("to_seq"), p + "replay without to_seq");
                r = svc.Replay(" s1 ", 2);
                check(probe.Last.In["session_id"]?.GetValue<string>() == "s1" && probe.Last.In["to_seq"]?.GetValue<int>() == 2, p + "replay with to_seq");
                r = svc.Replay(NullText, 0);
                check(probe.Last.In["session_id"]?.GetValue<string>() == "" && probe.Last.In["to_seq"]?.GetValue<int>() == 0, p + "replay null session to_seq zero");

                r = svc.Verify();
                check(r.Ok && probe.Last.Op == "action-verify" && !probe.Last.In.ContainsKey("session_id"), p + "verify all sessions");
                r = svc.Verify("   ");
                check(!probe.Last.In.ContainsKey("session_id"), p + "verify whitespace session omitted");
                r = svc.Verify("  sess_2 ");
                check(probe.Last.In["session_id"]?.GetValue<string>() == "sess_2", p + "verify trims session");

                r = svc.Preview(NullText, NullText, NullText, NullText);
                var actor = probe.Last.In["actor"] as JsonObject;
                check(r.Ok && probe.Last.Op == "action-preview"
                    && probe.Last.In["kind"]?.GetValue<string>() == ""
                    && probe.Last.In["target"]?.GetValue<string>() == ""
                    && probe.Last.In["args"] is JsonObject && probe.Last.In["args"]!.AsObject().Count == 0
                    && actor?["agent"]?.GetValue<string>() == "agent:studio"
                    && !actor!.ContainsKey("model") && !actor.ContainsKey("provider")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("session_id") && !probe.Last.In.ContainsKey("goal"),
                    p + "preview minimal defaults");
                r = svc.Preview("  block-rewrite ", "  target_a ", "{\"x\":1}", "  ", "  m1 ", "  p1 ", "  sess 9 ", "  goal 1 ");
                actor = probe.Last.In["actor"]!.AsObject();
                check(probe.Last.In["kind"]?.GetValue<string>() == "block-rewrite"
                    && probe.Last.In["target"]?.GetValue<string>() == "target_a"
                    && probe.Last.In["args"]?["x"]?.GetValue<int>() == 1
                    && actor["agent"]?.GetValue<string>() == "agent:studio"
                    && actor["model"]?.GetValue<string>() == "m1"
                    && actor["provider"]?.GetValue<string>() == "p1"
                    && probe.Last.In["session_id"]?.GetValue<string>() == "sess 9"
                    && probe.Last.In["goal"]?.GetValue<string>() == "goal 1", p + "preview full payload trims");
                r = svc.Preview("k", "t", "  ", " alice ", "   ", " onlyProvider ", "   ", "   ");
                actor = probe.Last.In["actor"]!.AsObject();
                check(actor["agent"]?.GetValue<string>() == "alice" && actor["provider"]?.GetValue<string>() == "onlyProvider"
                    && !actor.ContainsKey("model")
                    && !probe.Last.In.ContainsKey("session_id") && !probe.Last.In.ContainsKey("goal")
                    && probe.Last.In["args"] is JsonObject, p + "preview blank optionals omitted");
                r = svc.Preview("k", "t", "[1,2]", "a", null, "p");
                check(probe.Last.In["args"] is JsonArray { Count: 2 } && actor is not null
                    && probe.Last.In["actor"]!["provider"]?.GetValue<string>() == "p", p + "preview array args kept");
                var before = probe.Count;
                var threw = false;
                try { svc.Preview("k", "t", "{bad", "a"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "preview invalid args json throws without calling core");

                r = svc.Apply("  act_2 ", true);
                check(r.Ok && probe.Last.Op == "action-apply" && probe.Last.In["action_id"]?.GetValue<string>() == "act_2"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "apply confirmed trims");
                r = svc.Apply(NullText, false);
                check(probe.Last.In["action_id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "apply null declines");

                r = svc.Undo(null, null, false);
                check(r.Ok && probe.Last.Op == "action-undo" && !probe.Last.In.ContainsKey("action_id")
                    && !probe.Last.In.ContainsKey("session_id") && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "undo without ids");
                r = svc.Undo(" a1 ", " s1 ", true);
                check(probe.Last.In["action_id"]?.GetValue<string>() == "a1" && probe.Last.In["session_id"]?.GetValue<string>() == "s1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "undo trims ids");

                r = svc.Redo(null, null, false);
                check(r.Ok && probe.Last.Op == "action-redo" && !probe.Last.In.ContainsKey("action_id")
                    && !probe.Last.In.ContainsKey("session_id"), p + "redo without ids");
                r = svc.Redo(" a1 ", " s1 ", true);
                check(probe.Last.In["action_id"]?.GetValue<string>() == "a1" && probe.Last.In["session_id"]?.GetValue<string>() == "s1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "redo trims ids");

                r = svc.Reject("  act_3 ", "   unsafe   ");
                check(r.Ok && probe.Last.Op == "action-reject" && probe.Last.In["action_id"]?.GetValue<string>() == "act_3"
                    && probe.Last.In["reason"]?.GetValue<string>() == "unsafe", p + "reject trims");
                r = svc.Reject(NullText, NullText);
                check(probe.Last.In["action_id"]?.GetValue<string>() == "" && probe.Last.In["reason"]?.GetValue<string>() == "", p + "reject nulls");

                r = svc.SessionUndo("  s9  ", 0, true);
                check(r.Ok && probe.Last.Op == "action-session-undo" && probe.Last.In["session_id"]?.GetValue<string>() == "s9"
                    && probe.Last.In["to_seq"]?.GetValue<int>() == 0 && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "session undo");
                r = svc.SessionUndo(NullText, -1, false);
                check(probe.Last.In["session_id"]?.GetValue<string>() == "" && probe.Last.In["to_seq"]?.GetValue<int>() == -1
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "session undo boundary");

                probe.Fail = true;
                var failed = svc.Apply("a", true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001"
                    && failed.Error?.Message == "probe denied" && failed.Error?.Retryable == false, p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Card(Action<bool, string> check)
    {
        const string p = "branch80.card.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-card");
            try
            {
                var svc = new CardService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new CardService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var rule = new JsonObject { ["id"] = "r1" };
                var deck = new JsonObject { ["id"] = "d1" };
                var tweak = new JsonObject { ["label"] = "x" };

                var r = svc.RuleList();
                check(r.Ok && probe.Last.Op == "card-rule-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "rule list");
                r = svc.RuleShow(NullText);
                check(r.Ok && probe.Last.Op == "card-rule-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "rule show null");
                r = svc.RuleShow("  cover ");
                check(probe.Last.In["id"]?.GetValue<string>() == "cover", p + "rule show trims");
                r = svc.RuleValidate(rule);
                check(r.Ok && probe.Last.Op == "card-rule-validate" && probe.Last.In["rule"]?["id"]?.GetValue<string>() == "r1", p + "rule validate");

                r = svc.RuleSave(rule, false);
                check(r.Ok && probe.Last.Op == "card-rule-save" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "rule save defaults");
                r = svc.RuleSave(rule, true, " 2026-12-27T00:00:00Z ", "  me ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>().Trim() == "2026-12-27T00:00:00Z"
                    && probe.Last.In["by"]?.GetValue<string>().Trim() == "me", p + "rule save optional fields");
                r = svc.RuleSave(rule, false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "rule save blank fields omitted");

                r = svc.Validate(deck);
                check(r.Ok && probe.Last.Op == "card-validate" && probe.Last.In["deck"]?["id"]?.GetValue<string>() == "d1", p + "deck validate");
                r = svc.Project("  g1 ", null, false);
                check(r.Ok && probe.Last.Op == "card-project" && probe.Last.In["graph_id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("rule_id")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "project defaults");
                r = svc.Project(" g1 ", " r2 ", true, " at ", " by ");
                check(probe.Last.In["graph_id"]?.GetValue<string>() == "g1" && probe.Last.In["rule_id"]?.GetValue<string>() == "r2"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>().Trim() == "at"
                    && probe.Last.In["by"]?.GetValue<string>().Trim() == "by", p + "project full");
                r = svc.Project("g1", "   ", false, "  ", "  ");
                check(!probe.Last.In.ContainsKey("rule_id") && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "project blank omitted");

                r = svc.List();
                check(r.Ok && probe.Last.Op == "card-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Show("  d1 ");
                check(r.Ok && probe.Last.Op == "card-show" && probe.Last.In["id"]?.GetValue<string>() == "d1" && !probe.Last.In.ContainsKey("digest"), p + "show no digest");
                r = svc.Show(NullText, "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("digest"), p + "show blanks");
                r = svc.Show("d1", "  abc ");
                check(probe.Last.In["digest"]?.GetValue<string>() == "abc", p + "show trims digest");
                r = svc.History(NullText);
                check(r.Ok && probe.Last.Op == "card-history" && probe.Last.In["id"]?.GetValue<string>() == "", p + "history null");
                r = svc.History("  d1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "d1", p + "history trims");

                r = svc.Diff(NullText, null, NullText, null);
                check(r.Ok && probe.Last.Op == "card-diff" && probe.Last.In["from_id"]?.GetValue<string>() == ""
                    && probe.Last.In["to_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("from_digest")
                    && !probe.Last.In.ContainsKey("to_digest"), p + "diff nulls");
                r = svc.Diff(" d1 ", "  fd ", " d2 ", "  td ");
                check(probe.Last.In["from_id"]?.GetValue<string>() == "d1" && probe.Last.In["to_id"]?.GetValue<string>() == "d2"
                    && probe.Last.In["from_digest"]?.GetValue<string>() == "fd" && probe.Last.In["to_digest"]?.GetValue<string>() == "td", p + "diff trims");
                r = svc.Diff("d1", "   ", "d2", "   ");
                check(!probe.Last.In.ContainsKey("from_digest") && !probe.Last.In.ContainsKey("to_digest"), p + "diff blank digest omitted");

                r = svc.Reproject("  d1 ", false);
                check(r.Ok && probe.Last.Op == "card-reproject" && probe.Last.In["id"]?.GetValue<string>() == "d1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("expect_deck_digest")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by")
                    && !probe.Last.In.ContainsKey("rule_id"), p + "reproject defaults");
                r = svc.Reproject("d1", true, " exp ", " at ", " by ", "r9");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["expect_deck_digest"]?.GetValue<string>().Trim() == "exp"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "by"
                    && probe.Last.In["rule_id"]?.GetValue<string>() == "r9", p + "reproject full");
                r = svc.Reproject("d1", false, "   ", "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("expect_deck_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("rule_id"), p + "reproject blanks omitted");

                r = svc.Tweak(" d1 ", " c1 ", tweak, false);
                check(r.Ok && probe.Last.Op == "card-tweak" && probe.Last.In["id"]?.GetValue<string>() == "d1"
                    && probe.Last.In["card_id"]?.GetValue<string>() == "c1" && probe.Last.In["tweak"]?["label"]?.GetValue<string>() == "x"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("expect_deck_digest")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "tweak defaults");
                r = svc.Tweak("d1", "c1", tweak, true, " exp ", " at ", " by ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["expect_deck_digest"]?.GetValue<string>().Trim() == "exp"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "by", p + "tweak full");
                r = svc.Tweak("d1", "c1", tweak, false, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("expect_deck_digest") && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "tweak blanks omitted");

                r = svc.Reset(" d1 ", " c1 ", true);
                check(r.Ok && probe.Last.Op == "card-reset" && probe.Last.In["id"]?.GetValue<string>() == "d1"
                    && probe.Last.In["card_id"]?.GetValue<string>() == "c1" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && !probe.Last.In.ContainsKey("expect_deck_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "reset defaults");
                r = svc.Reset(NullText, NullText, false, " exp ", " at ", " by ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["card_id"]?.GetValue<string>() == ""
                    && probe.Last.In["expect_deck_digest"]?.GetValue<string>().Trim() == "exp"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "by", p + "reset null ids plus full optionals");
                r = svc.Reset("d1", "c1", false, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("expect_deck_digest") && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "reset blanks omitted");

                probe.Fail = true;
                var failed = svc.Project("g1", null, true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Candidates(Action<bool, string> check)
    {
        const string p = "branch80.candidates.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-candidates");
            try
            {
                var svc = new CandidatesService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new CandidatesService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "candidate-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Show("cb_1");
                check(r.Ok && probe.Last.Op == "candidate-show" && probe.Last.In["batch_id"]?.GetValue<string>() == "cb_1"
                    && !probe.Last.In.ContainsKey("candidate_id"), p + "show batch");
                r = svc.Show("  cd_1 ");
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_1" && !probe.Last.In.ContainsKey("batch_id"), p + "show candidate trims");
                r = svc.Show(NullText);
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("batch_id"), p + "show null");
                r = svc.Show("   ");
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "", p + "show blank");

                r = svc.Diff(NullText);
                check(r.Ok && probe.Last.Op == "candidate-diff" && probe.Last.In["candidate_id"]?.GetValue<string>() == "", p + "diff null");
                r = svc.Diff("  cd_2 ");
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_2", p + "diff trims");

                r = svc.Verify();
                check(r.Ok && probe.Last.Op == "candidate-verify" && !probe.Last.In.ContainsKey("batch_id")
                    && !probe.Last.In.ContainsKey("candidate_id"), p + "verify all");
                r = svc.Verify("   ");
                check(!probe.Last.In.ContainsKey("batch_id") && !probe.Last.In.ContainsKey("candidate_id"), p + "verify blank");
                r = svc.Verify("cb_x");
                check(probe.Last.In["batch_id"]?.GetValue<string>() == "cb_x" && !probe.Last.In.ContainsKey("candidate_id"), p + "verify batch");
                r = svc.Verify("  cd_y ");
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_y" && !probe.Last.In.ContainsKey("batch_id"), p + "verify candidate trims");

                r = svc.Submit("  doc.md ", "[{\"text\":\"a\"},{\"text\":\"b\"}]", null, null, null, null);
                check(r.Ok && probe.Last.Op == "candidate-submit" && probe.Last.In["target"]?.GetValue<string>() == "doc.md"
                    && probe.Last.In["outputs"] is JsonArray { Count: 2 }
                    && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("task_id"), p + "submit array outputs defaults");
                check(probe.Last.In["origin"]?["actor"]?.GetValue<string>() == "agent:studio"
                    && probe.Last.In["origin"]?["context_digest"]?.GetValue<string>() == ""
                    && probe.Last.In["origin"]?["model"] is null, p + "submit origin defaults");
                r = svc.Submit("doc.md", "{\"text\":\"one\"}", "  writer  ", "  prov  ", "  model-x  ", "  ctxdig  ", "  task_1  ");
                check(probe.Last.In["outputs"] is JsonArray { Count: 1 } one && one[0]?["text"]?.GetValue<string>() == "one", p + "submit wraps single object");
                check(probe.Last.In["origin"]?["actor"]?.GetValue<string>() == "writer"
                    && probe.Last.In["origin"]?["context_digest"]?.GetValue<string>() == "ctxdig"
                    && probe.Last.In["origin"]?["model"]?["provider"]?.GetValue<string>() == "prov"
                    && probe.Last.In["origin"]?["model"]?["name"]?.GetValue<string>() == "model-x"
                    && probe.Last.In["task_id"]?.GetValue<string>() == "task_1", p + "submit full origin trims");
                r = svc.Submit(NullText, "   ", "   ", null, "  only-name ", "   ", "   ");
                check(probe.Last.In["target"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("outputs")
                    && probe.Last.In["origin"]?["actor"]?.GetValue<string>() == "agent:studio"
                    && probe.Last.In["origin"]?["context_digest"]?.GetValue<string>() == ""
                    && probe.Last.In["origin"]?["model"]?.AsObject().Count == 1
                    && probe.Last.In["origin"]?["model"]?["name"]?.GetValue<string>() == "only-name"
                    && !probe.Last.In.ContainsKey("task_id"), p + "submit blanks omit outputs/task and keep name-only model");
                r = svc.Submit("t", "42", null, "  only-prov ", null, null, null);
                check(probe.Last.In["outputs"] is JsonArray { Count: 1 } prim && prim[0]!.GetValue<int>() == 42, p + "submit wraps scalar");
                check(probe.Last.In["origin"]?["model"] is JsonObject onlyProv && onlyProv.Count == 1
                    && onlyProv["provider"]?.GetValue<string>() == "only-prov", p + "submit keeps provider-only model");

                r = svc.Accept("  cd_3 ", true, "  looks good  ");
                check(r.Ok && probe.Last.Op == "candidate-accept" && probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_3"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "looks good"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "accept trims");
                r = svc.Accept(NullText, false, NullText);
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "", p + "accept nulls");
                r = svc.Reject("  cd_4 ", "  off scope  ");
                check(r.Ok && probe.Last.Op == "candidate-reject" && probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_4"
                    && probe.Last.In["reason"]?.GetValue<string>() == "off scope", p + "reject trims");
                r = svc.Reject(NullText, NullText);
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "" && probe.Last.In["reason"]?.GetValue<string>() == "", p + "reject nulls");
                r = svc.Revise("  cd_5 ", "{\"text\":\"rev\"}", "  fix  ");
                check(r.Ok && probe.Last.Op == "candidate-revise" && probe.Last.In["candidate_id"]?.GetValue<string>() == "cd_5"
                    && probe.Last.In["output"]?["text"]?.GetValue<string>() == "rev" && probe.Last.In["reason"]?.GetValue<string>() == "fix", p + "revise with output");
                r = svc.Revise("cd_5", "   ", "   ");
                check(!probe.Last.In.ContainsKey("output") && probe.Last.In["reason"]?.GetValue<string>() == "", p + "revise blank output omitted");
                r = svc.Revise(NullText, null, NullText);
                check(probe.Last.In["candidate_id"]?.GetValue<string>() == "" && probe.Last.In["reason"]?.GetValue<string>() == "", p + "revise nulls");
                r = svc.Discard("  cb_9 ", "  stale  ");
                check(r.Ok && probe.Last.Op == "candidate-discard" && probe.Last.In["batch_id"]?.GetValue<string>() == "cb_9"
                    && probe.Last.In["reason"]?.GetValue<string>() == "stale", p + "discard trims");
                r = svc.Discard(NullText, NullText);
                check(probe.Last.In["batch_id"]?.GetValue<string>() == "" && probe.Last.In["reason"]?.GetValue<string>() == "", p + "discard nulls");

                probe.Fail = true;
                var failed = svc.Verify("cd_1");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void AiLedger(Action<bool, string> check)
    {
        const string p = "branch80.aicledger.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-ailedger");
            try
            {
                var svc = new AiLedgerService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new AiLedgerService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.History();
                check(r.Ok && probe.Last.Op == "ai-ledger-history" && probe.Last.In.Count == 1
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "history defaults");
                r = svc.History("provider:pr_1");
                check(probe.Last.In["kind"]?.GetValue<string>() == "provider" && probe.Last.In["id"]?.GetValue<string>() == "pr_1", p + "history parses objectRef");
                r = svc.History("  provider : pr_2  ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "provider" && probe.Last.In["id"]?.GetValue<string>() == "pr_2", p + "history trims split objectRef");
                r = svc.History("no_colon");
                check(!probe.Last.In.ContainsKey("kind") && !probe.Last.In.ContainsKey("id"), p + "history objectRef without colon ignored");
                r = svc.History(":leading");
                check(!probe.Last.In.ContainsKey("kind") && !probe.Last.In.ContainsKey("id"), p + "history leading colon ignored");
                r = svc.History("trailing:");
                check(!probe.Last.In.ContainsKey("kind") && !probe.Last.In.ContainsKey("id"), p + "history trailing colon ignored");
                r = svc.History("provider:pr_1", kind: "  candidate ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "candidate" && !probe.Last.In.ContainsKey("id"), p + "history explicit kind wins over objectRef");
                r = svc.History("provider:pr_1", id: "  cd_1 ");
                check(!probe.Last.In.ContainsKey("kind") && probe.Last.In["id"]?.GetValue<string>() == "cd_1", p + "history explicit id wins over objectRef");
                r = svc.History("provider:pr_1", kind: "   ", id: "   ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "provider" && probe.Last.In["id"]?.GetValue<string>() == "pr_1", p + "history blank explicit filters still split objectRef");
                r = svc.History(path: " /a ", pathPrefix: " /b ", digest: " dg ", taskId: " tk ", candidateId: " cd ", actionId: " ac ");
                check(probe.Last.In["path"]?.GetValue<string>() == "/a" && probe.Last.In["path_prefix"]?.GetValue<string>() == "/b"
                    && probe.Last.In["digest"]?.GetValue<string>() == "dg" && probe.Last.In["task_id"]?.GetValue<string>() == "tk"
                    && probe.Last.In["candidate_id"]?.GetValue<string>() == "cd" && probe.Last.In["action_id"]?.GetValue<string>() == "ac", p + "history all filters trim");
                r = svc.History(path: "   ", pathPrefix: "   ", digest: "   ", taskId: "   ", candidateId: "   ", actionId: "   ");
                check(probe.Last.In.Count == 1, p + "history blank filters omitted");

                r = svc.Trace();
                check(r.Ok && probe.Last.Op == "ai-ledger-trace" && probe.Last.In.Count == 1, p + "trace defaults");
                r = svc.Trace("  rec_1 ", "provider:pr_1", path: " /p ");
                check(probe.Last.In["record_id"]?.GetValue<string>() == "rec_1" && probe.Last.In["kind"]?.GetValue<string>() == "provider"
                    && probe.Last.In["id"]?.GetValue<string>() == "pr_1" && probe.Last.In["path"]?.GetValue<string>() == "/p", p + "trace record and filter");
                r = svc.Trace("   ", actionId: "  ac ");
                check(!probe.Last.In.ContainsKey("record_id") && probe.Last.In["action_id"]?.GetValue<string>() == "ac", p + "trace blank record omitted");

                r = svc.Verify();
                check(r.Ok && probe.Last.Op == "ai-ledger-verify" && probe.Last.In.Count == 1, p + "verify");

                r = svc.Append("  candidate ", "  cd_1 ", true, "  why  ");
                check(r.Ok && probe.Last.Op == "ai-ledger-append" && probe.Last.In["source_kind"]?.GetValue<string>() == "candidate"
                    && probe.Last.In["source_id"]?.GetValue<string>() == "cd_1" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "append payload");
                r = svc.Append(NullText, NullText, false, NullText);
                check(probe.Last.In["source_kind"]?.GetValue<string>() == "" && probe.Last.In["source_id"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == "", p + "append nulls");

                r = svc.Export("json", " out/a.json ", false, NullText);
                check(r.Ok && probe.Last.Op == "ai-ledger-export" && probe.Last.In["format"]?.GetValue<string>() == "json"
                    && probe.Last.In["out"]?.GetValue<string>() == "out/a.json" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In.Count == 6, p + "export defaults");
                r = svc.Export(NullText, NullText, true, "  r  ", "provider:pr_1");
                check(probe.Last.In["format"]?.GetValue<string>() == "" && probe.Last.In["out"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "  r  "
                    && probe.Last.In["kind"]?.GetValue<string>() == "provider" && probe.Last.In["id"]?.GetValue<string>() == "pr_1", p + "export objectRef splits");
                r = svc.Export("csv", "x", false, "r", "provider:pr_1", "  kind ", "  id ", " /p ", " /pp ", " dg ", " tk ", " cd ", " ac ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "kind" && probe.Last.In["id"]?.GetValue<string>() == "id"
                    && probe.Last.In["path"]?.GetValue<string>() == "/p" && probe.Last.In["path_prefix"]?.GetValue<string>() == "/pp"
                    && probe.Last.In["digest"]?.GetValue<string>() == "dg" && probe.Last.In["task_id"]?.GetValue<string>() == "tk"
                    && probe.Last.In["candidate_id"]?.GetValue<string>() == "cd" && probe.Last.In["action_id"]?.GetValue<string>() == "ac", p + "export filter payload");
                r = svc.Export("csv", "x", false, "r", path: "   ", digest: "   ", taskId: "   ");
                check(!probe.Last.In.ContainsKey("path") && !probe.Last.In.ContainsKey("digest") && !probe.Last.In.ContainsKey("task_id"), p + "export blank filters omitted");

                probe.Fail = true;
                var failed = svc.Append("candidate", "cd_1", true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Point(Action<bool, string> check)
    {
        const string p = "branch80.point.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-point");
            try
            {
                var svc = new PointService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new PointService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var source = new JsonObject { ["kind"] = "input", ["ref"] = "in_1" };

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "point-list" && probe.Last.In.Count == 1, p + "list defaults");
                r = svc.List("  q ", "  label ");
                check(probe.Last.In["query"]?.GetValue<string>() == "q" && probe.Last.In["label"]?.GetValue<string>() == "label", p + "list filters trimmed");
                r = svc.List("   ", "   ");
                check(probe.Last.In.Count == 1, p + "list blank filters omitted");

                r = svc.Show("p1");
                check(r.Ok && probe.Last.Op == "point-show" && probe.Last.In["id"]?.GetValue<string>() == "p1"
                    && !probe.Last.In.ContainsKey("version"), p + "show without version");
                r = svc.Show("p1", 0);
                check(probe.Last.In["version"]?.GetValue<int>() == 0, p + "show zero version kept");
                r = svc.Show("p1", 3);
                check(probe.Last.In["version"]?.GetValue<int>() == 3, p + "show version");
                r = svc.Usage("p1");
                check(r.Ok && probe.Last.Op == "point-usage" && probe.Last.In["id"]?.GetValue<string>() == "p1", p + "usage");
                r = svc.Views("p1");
                check(r.Ok && probe.Last.Op == "point-view-show" && probe.Last.In["point_id"]?.GetValue<string>() == "p1"
                    && !probe.Last.In.ContainsKey("id"), p + "views by point");
                r = svc.ViewShow("v1");
                check(probe.Last.In["id"]?.GetValue<string>() == "v1" && !probe.Last.In.ContainsKey("point_id"), p + "view show by id");

                r = svc.Create("  title ", "statement", source, null, false);
                check(r.Ok && probe.Last.Op == "point-create" && probe.Last.In["title"]?.GetValue<string>() == "  title "
                    && probe.Last.In["statement"]?.GetValue<string>() == "statement"
                    && probe.Last.In["source"]?["kind"]?.GetValue<string>() == "input"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("labels") && !probe.Last.In.ContainsKey("note")
                    && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "create minimal");
                r = svc.Create("t", "s", source, "  a, ,b ,  ", true, "", "  me  ", "  2026-12-27T00:00:00Z  ");
                var labels = probe.Last.In["labels"] as JsonArray;
                check(labels is { Count: 2 } && labels[0]?.GetValue<string>() == "a" && labels[1]?.GetValue<string>() == "b", p + "create splits and trims labels");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["note"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "me" && probe.Last.In["at"]?.GetValue<string>() == "2026-12-27T00:00:00Z", p + "create empty note kept and stamps trimmed");
                r = svc.Create("t", "s", source, "   ", false, "note", "   ", "   ");
                check(!probe.Last.In.ContainsKey("labels") && probe.Last.In["note"]?.GetValue<string>() == "note"
                    && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "create blank labels/by/at omitted");

                r = svc.Edit("p1", "dg");
                check(r.Ok && probe.Last.Op == "point-edit" && probe.Last.In["id"]?.GetValue<string>() == "p1"
                    && probe.Last.In["if_match_digest"]?.GetValue<string>() == "dg"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["rerender"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("statement") && !probe.Last.In.ContainsKey("title")
                    && !probe.Last.In.ContainsKey("source") && !probe.Last.In.ContainsKey("note")
                    && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "edit defaults");
                r = svc.Edit(" p1 ", " dg ", " stmt ", " title ", source, true, true, "note", "  me ", "  at ");
                check(probe.Last.In["statement"]?.GetValue<string>() == " stmt " && probe.Last.In["title"]?.GetValue<string>() == " title "
                    && probe.Last.In["source"]?["kind"]?.GetValue<string>() == "input" && probe.Last.In["rerender"]?.GetValue<bool>() == true
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["note"]?.GetValue<string>() == "note"
                    && probe.Last.In["by"]?.GetValue<string>() == "me" && probe.Last.In["at"]?.GetValue<string>() == "at", p + "edit full");
                r = svc.Edit("p1", "dg", null, null, null, false, false, null, "   ", "   ");
                check(!probe.Last.In.ContainsKey("statement") && !probe.Last.In.ContainsKey("title") && !probe.Last.In.ContainsKey("source")
                    && !probe.Last.In.ContainsKey("note") && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "edit nulls and blank stamps");

                r = svc.ViewCreate("card", "p1", "doc", "path", true);
                check(r.Ok && probe.Last.Op == "point-view-create" && probe.Last.In["form"]?.GetValue<string>() == "card"
                    && probe.Last.In["point_id"]?.GetValue<string>() == "p1" && probe.Last.In["bind"]?["doc"]?.GetValue<string>() == "doc"
                    && probe.Last.In["bind"]?["path"]?.GetValue<string>() == "path" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && !probe.Last.In.ContainsKey("question") && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "view create minimal");
                r = svc.ViewCreate("qa", "p1", "d", "p", false, " why? ", "  me ", "  at ");
                check(probe.Last.In["question"]?.GetValue<string>() == " why? " && probe.Last.In["by"]?.GetValue<string>() == "me"
                    && probe.Last.In["at"]?.GetValue<string>() == "at" && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "view create optionals");
                r = svc.ViewCreate("qa", "p1", "d", "p", true, "", "   ", "   ");
                check(probe.Last.In["question"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "view create empty question kept");

                r = svc.Render("p1", true);
                check(r.Ok && probe.Last.Op == "point-render" && probe.Last.In["point_id"]?.GetValue<string>() == "p1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && !probe.Last.In.ContainsKey("form")
                    && !probe.Last.In.ContainsKey("view_id") && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("at"), p + "render point minimal");
                r = svc.Render(null, false, "card", "v1", "  me ", "  at ");
                check(!probe.Last.In.ContainsKey("point_id") && probe.Last.In["form"]?.GetValue<string>() == "card"
                    && probe.Last.In["view_id"]?.GetValue<string>() == "v1" && probe.Last.In["by"]?.GetValue<string>() == "me"
                    && probe.Last.In["at"]?.GetValue<string>() == "at" && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "render view");
                r = svc.Render("   ", true, "   ", "   ", "   ", "   ");
                check(probe.Last.In.Count == 2, p + "render blank ids omitted");

                probe.Fail = true;
                var failed = svc.Create("t", "s", source, null, true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
    private static void PortGraph(Action<bool, string> check)
    {
        const string p = "portgraph.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b93-port-graph");
            try
            {
                var svc = new PortGraphService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new PortGraphService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var routeReq = new JsonObject { ["requirements"] = new JsonArray() };
                var r = svc.Route(routeReq);
                check(r.Ok && probe.Last.Op == "port-route" && probe.Last.In["requirements"] is JsonArray, p + "route");
                r = svc.Plan(new JsonObject()); check(r.Ok && probe.Last.Op == "port-plan", p + "plan");
                r = svc.GraphCheck(new JsonObject()); check(r.Ok && probe.Last.Op == "port-graph-check", p + "graph-check");
                r = svc.StaleDiff(new JsonObject()); check(r.Ok && probe.Last.Op == "port-stale-diff", p + "stale-diff");
                r = svc.TemplatePlan(new JsonObject()); check(r.Ok && probe.Last.Op == "template-port-plan", p + "template-plan");
                r = svc.OrderPlan(new JsonObject()); check(r.Ok && probe.Last.Op == "order-port-plan", p + "order-plan");
                r = svc.OrderBatchPlan(new JsonObject()); check(r.Ok && probe.Last.Op == "order-batch-port-plan", p + "order-batch-plan");
                r = svc.PlanStale(new JsonObject()); check(r.Ok && probe.Last.Op == "port-plan-stale", p + "plan-stale");
                r = svc.Call(new JsonObject()); check(r.Ok && probe.Last.Op == "port-call", p + "call");
                r = svc.PlanCall(new JsonObject()); check(r.Ok && probe.Last.Op == "port-plan-call", p + "plan-call");
                var template = new JsonObject { ["id"] = "t1" };
                r = svc.TemplateRequirements(template);
                check(r.Ok && probe.Last.Op == "template-port-requirements" && (probe.Last.In["template"] as JsonObject)?["id"]?.GetValue<string>() == "t1", p + "template-requirements");
                r = svc.LedgerList();
                check(r.Ok && probe.Last.Op == "asset-ledger-list" && probe.Last.In["root"]?.GetValue<string>() == home
                    && probe.Last.In["status"]?.GetValue<string>() == "candidate"
                    && !probe.Last.In.ContainsKey("contract") && !probe.Last.In.ContainsKey("route_eligible"), p + "ledger-list defaults");
                r = svc.LedgerList("accepted", " nf.asset.text@1 ", true);
                check(r.Ok && probe.Last.In["status"]?.GetValue<string>() == "accepted"
                    && probe.Last.In["contract"]?.GetValue<string>() == "nf.asset.text@1"
                    && probe.Last.In["route_eligible"]?.GetValue<bool>() == true, p + "ledger-list filters");
                r = svc.LedgerVerify();
                check(r.Ok && probe.Last.Op == "asset-ledger-verify" && probe.Last.In["root"]?.GetValue<string>() == home, p + "ledger-verify");
                probe.Fail = true;
                r = svc.LedgerVerify();
                check(!r.Ok && r.Error?.Code == "NF-PROBE-001", p + "error propagation");
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void PortGraphView(Action<bool, string> check)
    {
        const string p = "portgraph.view.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var vm = new PortGraphPageViewModel(new PortGraphService(probe.Client, "root-port-view"));
            check(vm.Root == "root-port-view", p + "root");
            probe.Result = new JsonObject
            {
                ["routable"] = true,
                ["requirements"] = new JsonArray(new JsonObject(), new JsonObject()),
                ["plan_digest"] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                ["plans"] = new JsonArray(new JsonObject()),
                ["legacy"] = false,
            };
            var route = vm.Route(new JsonObject());
            check(route.Value is { Routable: true, Requirements: 2 } && route.Response.Ok, p + "route summary");
            var plan = vm.TemplatePlan(new JsonObject());
            check(plan.Value is { Routable: true, Plans: 1 } && plan.Response.Ok, p + "template plan summary");
            probe.Result = new JsonObject
            {
                ["routable"] = false,
                ["legacy"] = true,
                ["plans"] = new JsonArray(),
                ["plan_digest"] = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            };
            var order = vm.OrderPlan(new JsonObject());
            check(order.Value is { Routable: false, Legacy: true, Plans: 0 }, p + "legacy order plan summary");
            var batch = vm.OrderBatchPlan(new JsonObject());
            check(batch.Value is { Routable: false, Legacy: true, Plans: 0 }, p + "legacy batch plan summary");
            probe.Result = new JsonObject
            {
                ["count"] = 1,
                ["records"] = new JsonArray(new JsonObject
                {
                    ["id"] = "a_test-1",
                    ["status"] = "accepted",
                    ["digest"] = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                }),
            };
            var list = vm.LedgerList();
            check(list.Value is { Count: 1 } && list.Value.Records.Count == 1
                && list.Value.Records[0].Id == "a_test-1" && list.Value.Records[0].Status == "accepted", p + "ledger list view");
            probe.Result = new JsonObject
            {
                ["ok"] = false,
                ["counts"] = new JsonObject { ["total"] = 2 },
                ["issues"] = new JsonArray(new JsonObject { ["code"] = "invalid_json", ["path"] = "p", ["message"] = "m" }),
                ["records_digest"] = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
            };
            var verify = vm.LedgerVerify();
            check(verify.Value is { Ok: false, Total: 2 } && verify.Value.IssueCodes.Count == 1
                && verify.Value.IssueCodes[0] == "invalid_json", p + "ledger verify view");
            probe.Result = new JsonObject
            {
                ["reachable"] = true,
                ["steps"] = new JsonArray(new JsonObject { ["step"] = "S1" }, new JsonObject { ["step"] = "S2" }),
                ["missing"] = new JsonArray("nf.x@1"),
                ["plan_digest"] = new string('e', 64),
            };
            var closurePlan = vm.Plan(new JsonObject());
            check(closurePlan.Value is { Reachable: true, Steps: 2, Missing: 1 } && closurePlan.Response.Ok, p + "closure plan view");
            probe.Result = new JsonObject
            {
                ["typed"] = true,
                ["routable"] = false,
                ["bindings"] = new JsonArray(new JsonObject()),
                ["edges"] = new JsonArray(new JsonObject(), new JsonObject()),
                ["issues"] = new JsonArray(new JsonObject { ["code"] = "contract_mismatch" }),
                ["plan_digest"] = new string('f', 64),
            };
            var graphCheck = vm.GraphCheck(new JsonObject());
            check(graphCheck.Value is { Typed: true, Routable: false, Bindings: 1, Edges: 2, Issues: 1 } && graphCheck.Response.Ok, p + "graph check view");
            probe.Result = new JsonObject
            {
                ["stale"] = new JsonArray("N1", "N2"),
                ["current_plan_digest"] = new string('a', 64),
            };
            var staleDiff = vm.StaleDiff(new JsonObject());
            check(staleDiff.Value is { } dv && dv.Stale.Count == 2 && dv.Stale[1] == "N2" && dv.CurrentPlanDigest == new string('a', 64), p + "stale diff view");
            probe.Fail = true;
            var failed = vm.LedgerVerify();
            check(failed.Value is null && !failed.Response.Ok && failed.Response.Error?.Code == "NF-PROBE-001", p + "error has no typed value");
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void PortGraphWrites(Action<bool, string> check)
    {
        const string p = "portgraph.write.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b97-port-write");
            try
            {
                var svc = new PortGraphService(probe.Client, home);
                const string at = "2026-01-01T00:00:00Z";
                var r = svc.LedgerPropose(new JsonObject { ["id"] = "a_1" }, true);
                check(r.Ok && probe.Last.Op == "asset-ledger-propose" && probe.Last.In["root"]?.GetValue<string>() == home, p + "propose");
                r = svc.LedgerImport("iade", "/tmp/src", at, true);
                check(r.Ok && probe.Last.Op == "asset-ledger-import" && probe.Last.In["source"]?.GetValue<string>() == "iade"
                    && probe.Last.In["source_root"]?.GetValue<string>() == "/tmp/src", p + "import");
                r = svc.LedgerReenter(new JsonObject { ["schema"] = "nf-provenance/1" }, 3, "nf.asset.text@1", at, true);
                check(r.Ok && probe.Last.Op == "asset-ledger-reenter" && probe.Last.In["content_len"]?.GetValue<int>() == 3
                    && probe.Last.In["contract"]?.GetValue<string>() == "nf.asset.text@1", p + "reenter");
                r = svc.LedgerReview("a_1", "accept", "tester", at, "ok", true);
                check(r.Ok && probe.Last.Op == "asset-ledger-review" && probe.Last.In["decision"]?.GetValue<string>() == "accept"
                    && probe.Last.In["reviewer"]?.GetValue<string>() == "tester" && probe.Last.In["note"]?.GetValue<string>() == "ok", p + "review");
                r = svc.LedgerPromote("a_1", "curator", at, "note", true);
                check(r.Ok && probe.Last.Op == "asset-ledger-promote" && probe.Last.In["id"]?.GetValue<string>() == "a_1", p + "promote");
                r = svc.LedgerDeprecate("a_1", "curator", at, "note", new JsonObject { ["id"] = "a_2" }, true);
                check(r.Ok && probe.Last.Op == "asset-ledger-deprecate" && (probe.Last.In["replaced_by"] as JsonObject)?["id"]?.GetValue<string>() == "a_2", p + "deprecate with replacement");
                r = svc.LedgerMarkStale("a_1", "curator", at, "source changed", true);
                check(r.Ok && probe.Last.Op == "asset-ledger-mark-stale" && probe.Last.In["reason"]?.GetValue<string>() == "source changed", p + "mark stale");
                r = svc.LedgerRefresh("a_1", "curator", at, "reconciled", true);
                check(r.Ok && probe.Last.Op == "asset-ledger-refresh" && probe.Last.In["note"]?.GetValue<string>() == "reconciled", p + "refresh");
                probe.Clear();
                r = svc.LedgerMarkStale("a_1", "curator", at, "x");
                check(!r.Ok && probe.Count == 0 && r.Error?.Code == "NF-E-003", p + "unconfirmed write never calls core");
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void PortGraphWriteWrappers(Action<bool, string> check)
    {
        const string p = "portgraph.wrapper.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b106-port-wrapper");
            try
            {
                var svc = new PortGraphService(probe.Client, home);
                (string Op, Func<JsonObject, bool, CoreResponse> Call, string Name)[] wrappers =
                {
                    ("port-invoke", (r, c) => svc.PortInvoke(r, c), "invoke"),
                    ("port-run", (r, c) => svc.PortRun(r, c), "run"),
                    ("port-export", (r, c) => svc.PortExport(r, c), "export"),
                    ("port-audit", (r, c) => svc.PortAudit(r, c), "audit"),
                    ("port-pack", (r, c) => svc.PortPack(r, c), "pack"),
                    ("port-import", (r, c) => svc.PortImport(r, c), "import"),
                    ("port-evidence", (r, c) => svc.PortEvidence(r, c), "evidence"),
                    ("port-ccos", (r, c) => svc.PortCcos(r, c), "ccos"),
                    ("port-trust", (r, c) => svc.PortTrust(r, c), "trust"),
                };
                foreach (var w in wrappers)
                {
                    probe.Clear();
                    var req = new JsonObject { ["plan"] = new JsonObject { ["schema"] = "nf-port-closure-plan/1" }, ["requests"] = new JsonObject(), ["root"] = "/elsewhere" };
                    var r = w.Call(req, true);
                    check(r.Ok && probe.Last.Op == w.Op && probe.Last.In["root"]?.GetValue<string>() == home
                        && probe.Last.In["plan"] is JsonObject && probe.Last.In["requests"] is JsonObject, p + w.Name);
                    probe.Clear();
                    var r2 = w.Call(new JsonObject(), false);
                    check(!r2.Ok && probe.Count == 0 && r2.Error?.Code == "NF-E-003", p + w.Name + ".unconfirmed");
                }
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void PortGraphUiActionsTests(Action<bool, string> check)
    {
        const string p = "portgraph.actions.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b125-port-actions");
            try
            {
                var svc = new PortGraphService(probe.Client, home);
                var actions = new PortGraphUiActions(svc);
                var plan = Path.Combine(home, "plan.json");
                var req = Path.Combine(home, "requests.json");
                File.WriteAllText(plan, "{}");
                File.WriteAllText(req, "{}");
                check(actions.WritePlan("edit", plan, req, false).Contains("confirm") && probe.Count == 0, p + "write.confirm");
                probe.Result = new JsonObject { ["ok"] = true, ["executed"] = 1, ["stopped_at"] = null };
                check(actions.WritePlan("edit", plan, req, true) == "write plan: ok=true executed=1 stopped_at=-" && probe.Last.Op == "port-invoke", p + "write.exec");
                probe.Clear(); probe.Result = new JsonObject { ["ok"] = true, ["executed"] = 2, ["stopped_at"] = "S1" };
                check(actions.ReadPlan(plan, req) == "read plan: ok=true executed=2 stopped_at=S1" && probe.Last.Op == "port-plan-call", p + "read.exec");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = true, ["requirements"] = new JsonArray(new JsonObject { ["chosen"] = new JsonObject { ["provider_id"] = "core_op:canonical" } }), ["plan_digest"] = new string('a', 64) };
                var route = actions.Route("nf.op.canonical.out@1", "nf.op.canonical.in@1", false);
                check(route.Contains("contract route: routable=true") && route.Contains("chosen=core_op:canonical"), p + "route");
                probe.Clear(); probe.Fail = true;
                var failed = actions.Route("nf.op.canonical.out@1", "", false);
                check(failed.Contains("contract route failed") && failed.Contains("probe denied"), p + "route.fail");
                probe.Fail = false; probe.Clear();
                check(actions.OrderPlan("bad/id") == "invalid order id" && probe.Count == 0, p + "order.invalid");
                check(actions.Review(null, "accept", "rev", true) == "select a candidate asset first", p + "review.select");
                check(actions.Reenter(plan, "3", "nf.asset.text@1", false).Contains("confirm"), p + "reenter.confirm");
                check(actions.Lifecycle("promote", "a_1", "rev", "note", false).Contains("confirm"), p + "lifecycle.confirm");
                probe.Result = new JsonObject { ["ok"] = true, ["counts"] = new JsonObject { ["total"] = 1 }, ["issues"] = new JsonArray(), ["records_digest"] = new string('d', 64), ["count"] = 2, ["records"] = new JsonArray(new JsonObject { ["id"] = "a_1", ["status"] = "accepted", ["digest"] = new string('c', 64) }) };
                var status = actions.RefreshStatus();
                check(status.Contains("ledger: ok=true total=1 issues=0") && status.Contains("routeable accepted assets: 2"), p + "status");
                var assets = actions.Assets("accepted");
                check(assets.Header == "assets (accepted): 2" && assets.Ids.Count == 1 && assets.Ids[0] == "a_1", p + "assets");
                probe.Result = new JsonObject { ["imported"] = new JsonArray("a"), ["skipped"] = new JsonArray(), ["invalid"] = new JsonArray() };
                check(actions.ImportLegacy("iade", home, true) == "import done: source=iade imported=1 skipped=0 invalid=0" && probe.Last.Op == "asset-ledger-import", p + "import");
                var ordersDir = Path.Combine(home, "orders");
                Directory.CreateDirectory(ordersDir);
                File.WriteAllText(Path.Combine(ordersDir, "o1.json"), "{}");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = true, ["legacy"] = false, ["plans"] = new JsonArray(), ["plan_digest"] = new string('b', 64) };
                check(actions.OrderPlan("o1") == "order route: routable=true legacy=false plans=0 digest=" + new string('b', 64) && probe.Last.Op == "order-port-plan", p + "order");
                var tpl = Path.Combine(home, "template.json");
                File.WriteAllText(tpl, "{}");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = true, ["legacy"] = false, ["plans"] = new JsonArray(), ["plan_digest"] = new string('c', 64) };
                check(actions.TemplatePlan(tpl) == "template route: routable=true legacy=false plans=0 digest=" + new string('c', 64) && probe.Last.Op == "template-port-plan", p + "template");
                var batch = Path.Combine(home, "batch.json");
                File.WriteAllText(batch, "{}");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = true, ["legacy"] = false, ["plans"] = new JsonArray(), ["plan_digest"] = new string('d', 64), ["summary"] = new JsonObject { ["planned"] = 1 }, ["legacy_orders"] = 0 };
                check(actions.BatchPlan(batch, ordersDir) == "batch route: routable=true planned=1 legacy_orders=0 orders=1 digest=" + new string('d', 64) && probe.Last.Op == "order-batch-port-plan", p + "batch");
                probe.Clear(); probe.Result = new JsonObject { ["stale"] = true, ["stale_branches"] = new JsonArray("goal"), ["current_plan_digest"] = new string('e', 64) };
                check(actions.StalePlan(plan) == "plan stale check: stale=true stale_branches=1 current_digest=" + new string('e', 64) && probe.Last.Op == "port-plan-stale", p + "stale");
                probe.Clear(); probe.Result = new JsonObject { ["schema"] = "nf-asset-ledger-entry/1", ["id"] = "a_1", ["status"] = "deprecated" };
                check(actions.Lifecycle("promote", "a_1", "rev", "note", true) == "lifecycle done: promote a_1" && probe.Last.Op == "asset-ledger-promote", p + "lifecycle");
                probe.Clear();
                check(actions.Review("a_1", "accept", "rev", true) == "review done: accept a_1" && probe.Last.Op == "asset-ledger-review", p + "review");
                var prov = Path.Combine(home, "prov.json");
                File.WriteAllText(prov, "{}");
                probe.Clear(); probe.Result = new JsonObject { ["id"] = "a_art-1", ["status"] = "candidate" };
                check(actions.Reenter(prov, "3", "nf.asset.text@1", true) == "reenter done: id=a_art-1 status=candidate" && probe.Last.Op == "asset-ledger-reenter", p + "reenter");
                probe.Clear(); probe.Result = new JsonObject { ["reachable"] = true, ["steps"] = new JsonArray(new JsonObject { ["step"] = "S1" }), ["missing"] = new JsonArray(), ["plan_digest"] = new string('f', 64) };
                check(actions.ClosurePlan("nf.op.canonical.out@1", "nf.op.canonical.in@1, nf.op.canonical.extra@1", false) == "closure plan: reachable=true steps=1 missing=0 digest=" + new string('f', 64) && probe.Last.Op == "port-plan", p + "closure");
                check(probe.Last.In["seeds"] is JsonArray seeds && seeds.Count == 2 && probe.Last.In["allow_write"] is null, p + "closure.request");
                check(actions.ClosurePlan("", "", false) == "goal contract is required" && probe.Count == 1, p + "closure.goal");
                var graph = Path.Combine(home, "graph.json");
                File.WriteAllText(graph, "{}");
                var prevCheck = Path.Combine(home, "prev-check.json");
                File.WriteAllText(prevCheck, "{}");
                var curCheck = Path.Combine(home, "cur-check.json");
                File.WriteAllText(curCheck, "{}");
                probe.Clear(); probe.Result = new JsonObject { ["typed"] = true, ["routable"] = true, ["bindings"] = new JsonArray(new JsonObject(), new JsonObject()), ["edges"] = new JsonArray(new JsonObject()), ["issues"] = new JsonArray(), ["plan_digest"] = new string('a', 64) };
                check(actions.GraphCheck(graph) == "graph check: typed=true routable=true bindings=2 edges=1 issues=0 digest=" + new string('a', 64) && probe.Last.Op == "port-graph-check", p + "graph");
                check(actions.GraphCheck(Path.Combine(home, "nope.json")) == "graph file missing" && probe.Count == 1, p + "graph.missing");
                probe.Clear(); probe.Result = new JsonObject { ["stale"] = new JsonArray("N1", "N2"), ["current_plan_digest"] = new string('b', 64) };
                check(actions.StaleDiff(prevCheck, curCheck) == "stale diff: stale=true count=2 nodes=N1,N2 current_digest=" + new string('b', 64) && probe.Last.Op == "port-stale-diff", p + "diff");
                probe.Clear(); probe.Result = new JsonObject { ["stale"] = new JsonArray(), ["current_plan_digest"] = new string('b', 64) };
                check(actions.StaleDiff(prevCheck, curCheck) == "stale diff: stale=false count=0 nodes=- current_digest=" + new string('b', 64), p + "diff.fresh");
                check(actions.StaleDiff("", curCheck) == "previous and current graph-check paths are required" && probe.Count == 1, p + "diff.guard");
                probe.Fail = true; probe.Clear();
                check(actions.ClosurePlan("nf.op.canonical.out@1", "", false).Contains("closure plan failed") && actions.GraphCheck(graph).Contains("graph check failed") && actions.StaleDiff(prevCheck, curCheck).Contains("stale diff failed"), p + "failures");
                probe.Fail = false;
                var watchDir = Path.Combine(home, "watch");
                Directory.CreateDirectory(watchDir);
                var watchState = Path.Combine(watchDir, "state.json");
                File.WriteAllText(watchState, "{\"schema\":\"nf-port-plan-watch/1\",\"status\":\"running\",\"pid\":2147483000,\"cycles\":2,\"cycles_completed\":1,\"last\":{\"stale\":1,\"fresh\":0,\"exec\":{\"ok\":0,\"failed\":1}},\"error\":null}");
                check(actions.WatchStatus(watchDir) == "watch: status=running pid=2147483000 alive=false effective=dead cycles=1/2 stale=1 fresh=0 exec_ok=0 exec_failed=1", p + "watch");
                var livePid = Environment.ProcessId;
                File.WriteAllText(watchState, "{\"schema\":\"nf-port-plan-watch/1\",\"status\":\"running\",\"pid\":" + livePid + ",\"cycles\":0,\"cycles_completed\":2}");
                check(actions.WatchStatus(watchDir) == "watch: status=running pid=" + livePid + " alive=true effective=running cycles=2/until-stopped", p + "watch.alive");
                File.WriteAllText(watchState, "{\"schema\":\"nf-port-plan-watch/1\",\"status\":\"finished\",\"pid\":null,\"cycles\":0,\"cycles_completed\":3}");
                check(actions.WatchStatus(watchDir) == "watch: status=finished pid=- alive=false effective=finished cycles=3/until-stopped", p + "watch.finished");
                check(actions.WatchStatus(Path.Combine(home, "watch-missing")) == "watch state file missing", p + "watch.missing");
                check(actions.WatchStatus("") == "watch state directory is required", p + "watch.guard");
                var watchBad = Path.Combine(home, "watch-bad");
                Directory.CreateDirectory(watchBad);
                File.WriteAllText(Path.Combine(watchBad, "state.json"), "{\"schema\":\"other/1\"}");
                check(actions.WatchStatus(watchBad) == "watch state schema is not nf-port-plan-watch/1", p + "watch.schema");
                var watchBroken = Path.Combine(home, "watch-broken");
                Directory.CreateDirectory(watchBroken);
                File.WriteAllText(Path.Combine(watchBroken, "state.json"), "{nope");
                check(actions.WatchStatus(watchBroken).StartsWith("watch state parse failed"), p + "watch.parse");
                // W0 branch coverage: PortGraphUiActions 参数校验/解析/IO 失败分支与全部 switch 臂
                probe.Fail = false; probe.Clear();
                probe.Result = new JsonObject { ["records"] = new JsonArray(), ["count"] = 0 };
                check(actions.Candidates().Header == "candidates (candidate): 0", p + "cov.cand.empty");
                check(actions.Assets("").Header == "assets (accepted): 0", p + "cov.assets.default");
                probe.Fail = true; probe.Clear();
                var failStatus2 = actions.RefreshStatus();
                check(failStatus2.Contains("ledger verify failed: probe denied") && failStatus2.Contains("asset list failed: probe denied"), p + "cov.status.fail");
                check(actions.Candidates().Header.Contains("failed: probe denied"), p + "cov.cand.fail");
                check(actions.Assets("candidate").Header.Contains("failed: probe denied"), p + "cov.assets.fail");
                probe.Fail = false; probe.Clear();
                check(actions.OrderPlan("") == "invalid order id", p + "cov.order.empty");
                check(actions.OrderPlan("..") == "invalid order id", p + "cov.order.dotdot");
                check(actions.OrderPlan("nope").StartsWith("order file missing"), p + "cov.order.missing");
                Directory.CreateDirectory(ordersDir);
                var o1 = Path.Combine(ordersDir, "o1.json"); File.WriteAllText(o1, "{}");
                var noObjOrder = Path.Combine(ordersDir, "noobj.json"); File.WriteAllText(noObjOrder, "[]");
                check(actions.OrderPlan("noobj") == "order file is not a JSON object", p + "cov.order.notobj");
                var brOrder = Path.Combine(ordersDir, "br.json"); File.WriteAllText(brOrder, "{nope");
                check(actions.OrderPlan("br").StartsWith("order parse failed"), p + "cov.order.parse");
                probe.Fail = true; probe.Clear();
                check(actions.OrderPlan("o1").Contains("order route failed: probe denied"), p + "cov.order.fail");
                probe.Fail = false; probe.Clear();
                check(actions.TemplatePlan("") == "template path is required", p + "cov.tpl.empty");
                check(actions.TemplatePlan(Path.Combine(home, "no-tpl.json")) == "template file missing", p + "cov.tpl.missing");
                var badTpl = Path.Combine(home, "bad-tpl.json"); File.WriteAllText(badTpl, "[]");
                check(actions.TemplatePlan(badTpl) == "template file is not a JSON object", p + "cov.tpl.notobj");
                File.WriteAllText(badTpl, "{nope");
                check(actions.TemplatePlan(badTpl).StartsWith("template parse failed"), p + "cov.tpl.parse");
                probe.Fail = true; probe.Clear();
                check(actions.TemplatePlan(tpl).Contains("template route failed: probe denied"), p + "cov.tpl.fail");
                probe.Fail = false; probe.Clear();
                check(actions.Route("", "", false) == "contract is required", p + "cov.route.empty");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = false, ["requirements"] = new JsonArray(), ["plan_digest"] = null };
                check(actions.Route("nf.x@1", " , ", true).Contains("chosen=-"), p + "cov.route.noavail");
                check(actions.WritePlan("edit", "", req, true) == "plan and requests paths are required", p + "cov.write.empty1");
                check(actions.WritePlan("edit", plan, "", true) == "plan and requests paths are required", p + "cov.write.empty2");
                check(actions.WritePlan("edit", Path.Combine(home, "no-plan.json"), req, true) == "plan or requests file missing", p + "cov.write.missing1");
                check(actions.WritePlan("edit", plan, Path.Combine(home, "no-req.json"), true) == "plan or requests file missing", p + "cov.write.missing2");
                var nonObj = Path.Combine(home, "nonobj.json"); File.WriteAllText(nonObj, "[]");
                var brokenJson = Path.Combine(home, "broken.json"); File.WriteAllText(brokenJson, "{nope");
                check(actions.WritePlan("edit", nonObj, req, true) == "plan/requests must be JSON objects", p + "cov.write.notobj1");
                check(actions.WritePlan("edit", plan, nonObj, true) == "plan/requests must be JSON objects", p + "cov.write.notobj2");
                check(actions.WritePlan("edit", brokenJson, req, true).StartsWith("plan/requests parse failed"), p + "cov.write.parse");
                check(!actions.WritePlan("bogus", plan, req, true).StartsWith("write plan:"), p + "cov.write.bucket");
                foreach (var bucket in new[] { "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust", "edit" })
                {
                    probe.Clear(); probe.Result = new JsonObject { ["ok"] = true, ["executed"] = 0 };
                    check(actions.WritePlan(bucket, plan, req, true).StartsWith("write plan: ok=true executed=0 stopped_at=-"), p + "cov.write." + bucket);
                }
                probe.Fail = true; probe.Clear();
                check(actions.WritePlan("edit", plan, req, true).Contains("write plan failed: probe denied"), p + "cov.write.fail");
                probe.Fail = false; probe.Clear();
                check(actions.ReadPlan("", req) == "plan and requests paths are required", p + "cov.read.empty1");
                check(actions.ReadPlan(plan, "") == "plan and requests paths are required", p + "cov.read.empty2");
                check(actions.ReadPlan(Path.Combine(home, "no-plan.json"), req) == "plan or requests file missing", p + "cov.read.missing1");
                check(actions.ReadPlan(plan, Path.Combine(home, "no-req.json")) == "plan or requests file missing", p + "cov.read.missing2");
                check(actions.ReadPlan(nonObj, req) == "plan/requests must be JSON objects", p + "cov.read.notobj");
                check(actions.ReadPlan(plan, brokenJson).StartsWith("plan/requests parse failed"), p + "cov.read.parse");
                probe.Fail = true; probe.Clear();
                check(actions.ReadPlan(plan, req).Contains("read plan failed: probe denied"), p + "cov.read.fail");
                probe.Fail = false; probe.Clear();
                check(actions.StalePlan("") == "plan path is required", p + "cov.stale.empty");
                check(actions.StalePlan(Path.Combine(home, "no-plan.json")) == "plan file missing", p + "cov.stale.missing");
                check(actions.StalePlan(nonObj) == "plan file is not a JSON object", p + "cov.stale.notobj");
                check(actions.StalePlan(brokenJson).StartsWith("plan parse failed"), p + "cov.stale.parse");
                probe.Fail = true; probe.Clear();
                check(actions.StalePlan(plan).Contains("plan stale check failed: probe denied"), p + "cov.stale.fail");
                probe.Fail = false; probe.Clear();
                check(actions.Lifecycle("promote", "", "rev", "", true) == "asset id is required", p + "cov.life.id");
                check(actions.Lifecycle("promote", "a_1", "", "", true) == "reviewer is required", p + "cov.life.reviewer");
                check(actions.Lifecycle("", "a_1", "rev", "", true) == "lifecycle action is required", p + "cov.life.action");
                check(!actions.Lifecycle("bogus", "a_1", "rev", "", true).StartsWith("lifecycle done"), p + "cov.life.bogus");
                foreach (var act in new[] { "promote", "deprecate", "mark-stale", "refresh" })
                {
                    probe.Clear(); probe.Result = new JsonObject { ["schema"] = "nf-asset-ledger-entry/1", ["id"] = "a_1", ["status"] = "candidate" };
                    check(actions.Lifecycle(act, "a_1", "rev", "note", true) == "lifecycle done: " + act + " a_1", p + "cov.life." + act);
                }
                probe.Fail = true; probe.Clear();
                check(actions.Lifecycle("promote", "a_1", "rev", "note", true).Contains("lifecycle failed: probe denied"), p + "cov.life.fail");
                probe.Fail = false; probe.Clear();
                check(actions.ImportLegacy("iade", home, false).Contains("confirm"), p + "cov.import.confirm");
                check(actions.ImportLegacy("", home, true) == "legacy source is required", p + "cov.import.source");
                check(actions.ImportLegacy("iade", "", true) == "legacy root directory is required", p + "cov.import.root");
                check(actions.ImportLegacy("iade", Path.Combine(home, "no-dir"), true).StartsWith("legacy directory missing"), p + "cov.import.missing");
                probe.Fail = true; probe.Clear();
                check(actions.ImportLegacy("iade", home, true).Contains("import failed: probe denied"), p + "cov.import.fail");
                probe.Fail = false; probe.Clear();
                check(actions.Reenter(prov, "3", "", true) == "provenance path and contract are required", p + "cov.reenter.contract");
                check(actions.Reenter("", "3", "nf.asset.text@1", true) == "provenance path and contract are required", p + "cov.reenter.path");
                check(actions.Reenter(Path.Combine(home, "no-prov.json"), "3", "nf.asset.text@1", true) == "provenance file missing", p + "cov.reenter.missing");
                check(actions.Reenter(prov, "-1", "nf.asset.text@1", true) == "content bytes must be a non-negative integer", p + "cov.reenter.neg");
                check(actions.Reenter(prov, "abc", "nf.asset.text@1", true) == "content bytes must be a non-negative integer", p + "cov.reenter.nan");
                check(actions.Reenter(nonObj, "3", "nf.asset.text@1", true) == "provenance file is not a JSON object", p + "cov.reenter.notobj");
                check(actions.Reenter(brokenJson, "3", "nf.asset.text@1", true).StartsWith("provenance parse failed"), p + "cov.reenter.parse");
                probe.Fail = true; probe.Clear();
                check(actions.Reenter(prov, "3", "nf.asset.text@1", true).Contains("reenter failed: probe denied"), p + "cov.reenter.fail");
                probe.Fail = false; probe.Clear();
                check(actions.BatchPlan("", ordersDir) == "batch file and orders directory are required", p + "cov.batch.empty1");
                check(actions.BatchPlan(batch, "") == "batch file and orders directory are required", p + "cov.batch.empty2");
                check(actions.BatchPlan(Path.Combine(home, "no-batch.json"), ordersDir) == "batch file missing", p + "cov.batch.missing");
                check(actions.BatchPlan(batch, Path.Combine(home, "no-orders")) == "orders directory missing", p + "cov.batch.dir");
                check(actions.BatchPlan(nonObj, ordersDir) == "batch file is not a JSON object", p + "cov.batch.notobj");
                check(actions.BatchPlan(brokenJson, ordersDir).StartsWith("batch parse failed"), p + "cov.batch.parse");
                var badOrders = Path.Combine(home, "orders-bad"); Directory.CreateDirectory(badOrders);
                File.WriteAllText(Path.Combine(badOrders, "bad.json"), "{nope");
                check(actions.BatchPlan(batch, badOrders).StartsWith("batch parse failed"), p + "cov.batch.orderparse");
                var cleanOrders = Path.Combine(home, "orders-clean"); Directory.CreateDirectory(cleanOrders);
                File.WriteAllText(Path.Combine(cleanOrders, "o1.json"), "{}");
                probe.Fail = true; probe.Clear();
                check(actions.BatchPlan(batch, cleanOrders).Contains("batch route failed: probe denied"), p + "cov.batch.fail");
                probe.Fail = false; probe.Clear();
                probe.Clear(); probe.Result = new JsonObject { ["reachable"] = true, ["steps"] = new JsonArray(new JsonObject { ["step"] = "S1" }), ["missing"] = new JsonArray(), ["plan_digest"] = new string('f', 64) };
                check(actions.ClosurePlan("nf.op.canonical.out@1", " , ", true).StartsWith("closure plan: reachable=true"), p + "cov.closure.write");
                check(probe.Last.In["allow_write"] is JsonValue aw && aw.GetValue<bool>(), p + "cov.closure.allowwrite");
                probe.Clear(); probe.Result = new JsonObject { ["routable"] = true, ["legacy"] = false, ["plans"] = new JsonArray(), ["plan_digest"] = new string('d', 64), ["summary"] = new JsonObject { ["planned"] = 2 }, ["legacy_orders"] = 1 };
                check(actions.BatchPlan(batch, cleanOrders).Contains("batch route: routable=true planned=2 legacy_orders=1"), p + "cov.batch.success");
                check(actions.GraphCheck("") == "graph path is required", p + "cov.graph.empty");
                check(actions.GraphCheck(nonObj) == "graph file is not a JSON object", p + "cov.graph.notobj");
                check(actions.GraphCheck(brokenJson).StartsWith("graph parse failed"), p + "cov.graph.parse");
                check(actions.StaleDiff(prevCheck, "") == "previous and current graph-check paths are required", p + "cov.diff.empty");
                check(actions.StaleDiff(prevCheck, Path.Combine(home, "no-cur.json")) == "graph-check file missing", p + "cov.diff.missing1");
                check(actions.StaleDiff(Path.Combine(home, "no-prev.json"), curCheck) == "graph-check file missing", p + "cov.diff.missing2");
                check(actions.StaleDiff(nonObj, curCheck) == "previous graph-check is not a JSON object", p + "cov.diff.notobj1");
                check(actions.StaleDiff(prevCheck, nonObj) == "current graph-check is not a JSON object", p + "cov.diff.notobj2");
                check(actions.StaleDiff(brokenJson, curCheck).StartsWith("graph-check parse failed"), p + "cov.diff.parse1");
                check(actions.StaleDiff(prevCheck, brokenJson).StartsWith("graph-check parse failed"), p + "cov.diff.parse2");
                File.WriteAllText(Path.Combine(watchDir, "state.json"), "[]");
                check(actions.WatchStatus(watchDir) == "watch state is not a JSON object", p + "cov.watch.notobj");
                File.WriteAllText(Path.Combine(watchDir, "state.json"), "{\"schema\":\"nf-port-plan-watch/1\",\"status\":\"starting\",\"pid\":2147483000}");
                var deadWatch = actions.WatchStatus(watchDir);
                check(deadWatch.Contains("effective=dead") && deadWatch.Contains("cycles=0/until-stopped"), p + "cov.watch.dead");
                File.WriteAllText(Path.Combine(watchDir, "state.json"), "{\"schema\":\"nf-port-plan-watch/1\",\"status\":\"idle\",\"pid\":null,\"cycles\":5,\"cycles_completed\":2,\"error\":\"boom\"}");
                check(actions.WatchStatus(watchDir).Contains("error=boom"), p + "cov.watch.error");
                check(actions.Review("a_1", "accept", "rev", false) == "write requires the confirm checkbox", p + "cov.review.confirm");
                check(!actions.Review("a_1", "bogus", "rev", true).StartsWith("review done"), p + "cov.review.decision");
                check(actions.Review("a_1", "accept", "", true) == "reviewer is required", p + "cov.review.reviewer");
                probe.Fail = true; probe.Clear();
                check(actions.Review("a_1", "accept", "rev", true).Contains("review failed: probe denied"), p + "cov.review.fail");
                probe.Fail = false; probe.Clear();
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

}
