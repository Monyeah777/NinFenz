using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: ContextService bridging contract over the managed CoreClient seam.</summary>
internal static class ContextContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.context.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-context");
            try
            {
                var svc = new ContextService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ContextService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.Assemble("  c1 ", null, null, 100, null);
                check(r.Ok && probe.Last.Op == "context-assemble" && probe.Last.In["call_id"]?.GetValue<string>() == "c1"
                    && probe.Last.In["token_budget"]?.GetValue<long>() == 100 && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("task_id") && !probe.Last.In.ContainsKey("task")
                    && !probe.Last.In.ContainsKey("refs") && !probe.Last.In.ContainsKey("at"), p + "assemble minimal");
                r = svc.Assemble(" c1 ", "  tk ", "{\"id\":\"t\"}", 50, "[1,2]", "  2026-12-27  ", "  me ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "tk" && probe.Last.In["task"]?["id"]?.GetValue<string>() == "t"
                    && probe.Last.In["refs"] is JsonArray { Count: 2 } && probe.Last.In["by"]?.GetValue<string>() == "me"
                    && probe.Last.In["at"]?.GetValue<string>() == "2026-12-27" && probe.Last.In["token_budget"]?.GetValue<long>() == 50, p + "assemble full");
                r = svc.Assemble(NullText, "   ", "  not-json  ", 0, "{bad", "   ", "   ");
                check(probe.Last.In["call_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("task_id")
                    && probe.Last.In["task"]?.GetValue<string>() == "not-json" && probe.Last.In["refs"]?.GetValue<string>() == "{bad"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && !probe.Last.In.ContainsKey("at")
                    && probe.Last.In["token_budget"]?.GetValue<long>() == 0, p + "assemble invalid json strings fall back raw");
                r = svc.Assemble("c1", null, "   ", -5, "   ", null, null);
                check(!probe.Last.In.ContainsKey("task") && !probe.Last.In.ContainsKey("refs") && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "assemble blank json omitted");

                r = svc.Show("  c1 ");
                check(r.Ok && probe.Last.Op == "context-show" && probe.Last.In["call_id"]?.GetValue<string>() == "c1", p + "show trims");
                r = svc.Show(NullText);
                check(probe.Last.In["call_id"]?.GetValue<string>() == "", p + "show null");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "context-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Verify();
                check(r.Ok && probe.Last.Op == "context-verify" && probe.Last.In.Count == 1, p + "verify all");
                r = svc.Verify("   ");
                check(!probe.Last.In.ContainsKey("call_id"), p + "verify blank");
                r = svc.Verify("  c1 ");
                check(probe.Last.In["call_id"]?.GetValue<string>() == "c1", p + "verify trims");

                probe.Fail = true;
                var failed = svc.Assemble("c1", null, null, 1, null);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
