using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: RegressionService bridging contract over the managed CoreClient seam.</summary>
internal static class RegressionContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.regression.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-regression");
            try
            {
                var svc = new RegressionService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new RegressionService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var suite = new JsonObject { ["id"] = "s1" };
                var report = new JsonObject { ["id"] = "r1" };

                var r = svc.Validate(suite);
                check(r.Ok && probe.Last.Op == "regression-suite-validate" && probe.Last.In.Count == 1
                    && probe.Last.In["suite"]?["id"]?.GetValue<string>() == "s1", p + "validate suite without root");
                r = svc.ListSuites();
                check(r.Ok && probe.Last.Op == "regression-suite-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list suites");
                r = svc.ShowSuite(NullText);
                check(r.Ok && probe.Last.Op == "regression-suite-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show suite null");
                r = svc.ShowSuite("  s1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "s1", p + "show suite trims");
                r = svc.SaveSuite(suite, true, "  why  ");
                check(r.Ok && probe.Last.Op == "regression-suite-save" && probe.Last.In["suite"]?["id"]?.GetValue<string>() == "s1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save suite");
                r = svc.SaveSuite(suite, false, NullText);
                check(probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == "", p + "save suite null reason");

                r = svc.Run(null, null, null, null, false, false, NullText);
                check(r.Ok && probe.Last.Op == "regression-run" && probe.Last.In.Count == 1, p + "run empty");
                r = svc.Run(" sid ", suite, " path ", " a, ,b ", true, true, "r");
                check(probe.Last.In["suite"]?["id"]?.GetValue<string>() == "s1" && !probe.Last.In.ContainsKey("suite_path")
                    && !probe.Last.In.ContainsKey("suite_id"), p + "run inline suite wins");
                var changed = probe.Last.In["changed"] as JsonArray;
                check(changed is { Count: 2 } && changed[0]?.GetValue<string>() == "a" && changed[1]?.GetValue<string>() == "b", p + "run changed csv trims and drops empties");
                r = svc.Run(" sid ", null, "  path  ", "   ", false, false, "r");
                check(probe.Last.In["suite_path"]?.GetValue<string>() == "path" && !probe.Last.In.ContainsKey("suite_id")
                    && !probe.Last.In.ContainsKey("suite") && !probe.Last.In.ContainsKey("changed"), p + "run suite path wins over id");
                r = svc.Run("  sid  ", null, "   ", " only ", false, false, "r");
                check(probe.Last.In["suite_id"]?.GetValue<string>() == "sid" && probe.Last.In["changed"] is JsonArray { Count: 1 }, p + "run suite id and single changed");
                r = svc.Run("   ", null, "   ", null, false, false, NullText);
                check(probe.Last.In.Count == 1, p + "run blanks omitted");

                r = svc.ListReports();
                check(r.Ok && probe.Last.Op == "regression-report-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list reports");
                r = svc.ShowReport(NullText);
                check(r.Ok && probe.Last.Op == "regression-report-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show report null");
                r = svc.ShowReport("  r1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "r1", p + "show report trims");
                r = svc.VerifyReport(NullText);
                check(r.Ok && probe.Last.Op == "regression-report-verify" && probe.Last.In["id"]?.GetValue<string>() == "", p + "verify report null");
                r = svc.VerifyReport("  r1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "r1", p + "verify report trims");
                r = svc.SaveReport(report, true, "  why  ");
                check(r.Ok && probe.Last.Op == "regression-report-save" && probe.Last.In["report"]?["id"]?.GetValue<string>() == "r1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save report");
                r = svc.SaveReport(report, false, NullText);
                check(probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == "", p + "save report null reason");

                r = svc.Deliverable(null, null, null, null, null);
                check(r.Ok && probe.Last.Op == "regression-deliverable" && probe.Last.In.Count == 1, p + "deliverable defaults");
                r = svc.Deliverable("  p1 ", "  1.0 ", "  rc1 ", "  2.0 ", "  s1 ");
                check(probe.Last.In["pack_id"]?.GetValue<string>() == "p1" && probe.Last.In["pack_version"]?.GetValue<string>() == "1.0"
                    && probe.Last.In["recipe_id"]?.GetValue<string>() == "rc1" && probe.Last.In["recipe_version"]?.GetValue<string>() == "2.0"
                    && probe.Last.In["suite_id"]?.GetValue<string>() == "s1", p + "deliverable trims");
                r = svc.Deliverable("   ", "   ", "   ", "   ", "   ");
                check(probe.Last.In.Count == 1, p + "deliverable blanks omitted");

                probe.Fail = true;
                var failed = svc.SaveSuite(suite, true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
