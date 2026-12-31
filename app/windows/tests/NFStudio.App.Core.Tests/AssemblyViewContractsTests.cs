using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: AssemblyViewService contract tests over the managed CoreClient seam.</summary>
internal static class AssemblyViewContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.assemblyview.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-assemblyview");
            try
            {
                var svc = new AssemblyViewService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new AssemblyViewService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.Show("  o1 ");
                check(r.Ok && probe.Last.Op == "assembly-view-show" && probe.Last.In["order_id"]?.GetValue<string>() == "o1"
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "show trims");
                r = svc.Show(NullText);
                check(probe.Last.In["order_id"]?.GetValue<string>() == "", p + "show null");

                r = svc.Actions(" o1 ", "   ");
                check(r.Ok && probe.Last.Op == "assembly-view-actions" && probe.Last.In["order_id"]?.GetValue<string>() == "o1"
                    && !probe.Last.In.ContainsKey("node_id"), p + "actions blank node omitted");
                r = svc.Actions("o1", "  n1 ");
                check(probe.Last.In["node_id"]?.GetValue<string>() == "n1", p + "actions trims node");
                r = svc.Actions(NullText, NullText);
                check(probe.Last.In["order_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("node_id"), p + "actions nulls");

                r = svc.Select(" o1 ", " n1 ");
                check(r.Ok && probe.Last.Op == "assembly-view-select" && probe.Last.In["order_id"]?.GetValue<string>() == "o1"
                    && probe.Last.In["node_id"]?.GetValue<string>() == "n1" && !probe.Last.In.ContainsKey("against")
                    && !probe.Last.In.ContainsKey("expected_view_digest"), p + "select defaults");
                r = svc.Select("o1", "n1", "  prev ", "  dg ");
                check(probe.Last.In["against"]?.GetValue<string>() == "prev" && probe.Last.In["expected_view_digest"]?.GetValue<string>() == "dg", p + "select optionals trim");
                r = svc.Select("o1", "n1", "   ", "   ");
                check(!probe.Last.In.ContainsKey("against") && !probe.Last.In.ContainsKey("expected_view_digest"), p + "select blanks omitted");
                r = svc.Select(NullText, NullText);
                check(probe.Last.In["order_id"]?.GetValue<string>() == "" && probe.Last.In["node_id"]?.GetValue<string>() == "", p + "select nulls");

                r = svc.SubmitTask(NullText, NullText, "   ", NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "assembly-view-submit-task" && probe.Last.In["order_id"]?.GetValue<string>() == ""
                    && probe.Last.In["node_id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("kind") && !probe.Last.In.ContainsKey("content"), p + "submit task nulls");
                r = svc.SubmitTask(" o1 ", " n1 ", "  assemble ", "", true, "  why  ", "  me ");
                check(probe.Last.In["order_id"]?.GetValue<string>() == "o1" && probe.Last.In["node_id"]?.GetValue<string>() == "n1"
                    && probe.Last.In["kind"]?.GetValue<string>() == "assemble" && !probe.Last.In.ContainsKey("content")
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "  why  "
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "submit task trims and empty content omitted");
                r = svc.SubmitTask("o1", "n1", "   ", "", false, "r", "   ");
                check(!probe.Last.In.ContainsKey("kind") && !probe.Last.In.ContainsKey("content")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "submit task blanks omitted");
                r = svc.SubmitTask("o1", "n1", "assemble", "  body  ", true, "r");
                check(probe.Last.In["content"]?.GetValue<string>() == "  body  ", p + "submit task content passthrough");
                r = svc.SubmitTask("o1", "n1", NullText, "", true, NullText, NullText);
                check(!probe.Last.In.ContainsKey("content") && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "submit task blank content and null reason");

                r = svc.Execute(" o1 ", " n1 ", true, "  why  ", "  me ");
                check(r.Ok && probe.Last.Op == "assembly-view-execute" && probe.Last.In["order_id"]?.GetValue<string>() == "o1"
                    && probe.Last.In["node_id"]?.GetValue<string>() == "n1" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["by"]?.GetValue<string>() == "me", p + "execute full");
                r = svc.Execute(NullText, NullText, false, NullText, "   ");
                check(probe.Last.In["order_id"]?.GetValue<string>() == "" && probe.Last.In["node_id"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "execute nulls");

                probe.Fail = true;
                var failed = svc.Execute("o1", "n1", true, "r", "human:me");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
