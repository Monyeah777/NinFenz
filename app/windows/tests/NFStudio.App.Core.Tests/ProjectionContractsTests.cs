using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: ProjectionService bridging contract over the managed CoreClient seam.</summary>
internal static class ProjectionContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.projection.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-projection");
            try
            {
                var svc = new ProjectionService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ProjectionService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var graph = new JsonObject { ["id"] = "g1" };
                var tweak = new JsonObject { ["prefix"] = "p" };

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "projection-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Show("  g1 ");
                check(r.Ok && probe.Last.Op == "projection-show" && probe.Last.In["id"]?.GetValue<string>() == "g1"
                    && !probe.Last.In.ContainsKey("digest"), p + "show without digest");
                r = svc.Show(NullText, "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("digest"), p + "show blanks");
                r = svc.Show("g1", "  abc ");
                check(probe.Last.In["digest"]?.GetValue<string>() == "abc", p + "show trims digest");
                r = svc.History("  g1 ");
                check(r.Ok && probe.Last.Op == "projection-history" && probe.Last.In["id"]?.GetValue<string>() == "g1", p + "history");
                r = svc.History(NullText);
                check(probe.Last.In["id"]?.GetValue<string>() == "", p + "history null");
                r = svc.Impact("  g1 ");
                check(r.Ok && probe.Last.Op == "projection-impact" && probe.Last.In["id"]?.GetValue<string>() == "g1", p + "impact trims");
                r = svc.Impact(NullText);
                check(probe.Last.In["id"]?.GetValue<string>() == "", p + "impact null");
                r = svc.Validate(graph);
                check(r.Ok && probe.Last.Op == "projection-validate" && probe.Last.In["graph"]?["id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "validate");

                r = svc.Create(graph, false);
                check(r.Ok && probe.Last.Op == "projection-create" && probe.Last.In["graph"]?["id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "create defaults");
                r = svc.Create(graph, true, "at", "me");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>() == "at"
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "create optionals");
                r = svc.Create(graph, false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "create blanks omitted");

                r = svc.Reproject("  g1 ", false);
                check(r.Ok && probe.Last.Op == "projection-reproject" && probe.Last.In["id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("expect_projection_digest")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by")
                    && !probe.Last.In.ContainsKey("expect_impact_digest"), p + "reproject defaults");
                r = svc.Reproject("g1", true, "  pd ", "  at ", "  me ", "  idg ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["expect_projection_digest"]?.GetValue<string>().Trim() == "pd"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "me"
                    && probe.Last.In["expect_impact_digest"]?.GetValue<string>() == "  idg ", p + "reproject full");
                r = svc.Reproject("g1", false, "   ", "   ", "   ", null);
                check(!probe.Last.In.ContainsKey("expect_projection_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by") && !probe.Last.In.ContainsKey("expect_impact_digest"), p + "reproject blanks omitted");
                r = svc.Reproject("g1", false, null, null, null, "");
                check(probe.Last.In["expect_impact_digest"]?.GetValue<string>() == "", p + "reproject empty impact digest kept");

                r = svc.Tweak("  g1 ", "  pl1 ", tweak, false);
                check(r.Ok && probe.Last.Op == "projection-tweak" && probe.Last.In["id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["placement_id"]?.GetValue<string>() == "pl1" && probe.Last.In["tweak"]?["prefix"]?.GetValue<string>() == "p"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("expect_projection_digest")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "tweak defaults");
                r = svc.Tweak("g1", "pl1", tweak, true, "  pd ", "  at ", "  me ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["expect_projection_digest"]?.GetValue<string>().Trim() == "pd"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "me", p + "tweak full");
                r = svc.Tweak("g1", "pl1", tweak, false, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("expect_projection_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "tweak blanks omitted");

                r = svc.Reset("  g1 ", "  pl1 ", true);
                check(r.Ok && probe.Last.Op == "projection-reset" && probe.Last.In["id"]?.GetValue<string>() == "g1"
                    && probe.Last.In["placement_id"]?.GetValue<string>() == "pl1" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && !probe.Last.In.ContainsKey("expect_projection_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "reset defaults");
                r = svc.Reset(NullText, NullText, false, "  pd ", "  at ", "  me ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["placement_id"]?.GetValue<string>() == ""
                    && probe.Last.In["expect_projection_digest"]?.GetValue<string>().Trim() == "pd"
                    && probe.Last.In["at"]?.GetValue<string>().Trim() == "at" && probe.Last.In["by"]?.GetValue<string>().Trim() == "me", p + "reset null ids plus full optionals");
                r = svc.Reset("g1", "pl1", false, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("expect_projection_digest") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "reset blanks omitted");

                probe.Fail = true;
                var failed = svc.Tweak("g1", "pl1", tweak, true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
