using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: VariablesService and ReadingSetService contract tests over the managed CoreClient seam.</summary>
internal static class VariablesReadingContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        Variables(check);
        ReadingSet(check);
    }

    private static void Variables(Action<bool, string> check)
    {
        const string p = "branch80.variables.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-variables");
            try
            {
                var svc = new VariablesService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new VariablesService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var oldManifest = new JsonObject { ["name"] = "m1" };
                var newManifest = new JsonObject { ["name"] = "m2" };

                var r = svc.Resolve();
                check(r.Ok && probe.Last.Op == "var-resolve" && probe.Last.In["root"]?.GetValue<string>() == home
                    && !probe.Last.In.ContainsKey("variables") && !probe.Last.In.ContainsKey("at"), p + "resolve defaults root");
                r = svc.Resolve("{\"variables\":[{\"name\":\"today\"}]}", "  2026-12-27  ");
                check(!probe.Last.In.ContainsKey("root") && probe.Last.In["variables"] is JsonArray { Count: 1 } varArr
                    && varArr[0]?["name"]?.GetValue<string>() == "today" && probe.Last.In["at"]?.GetValue<string>() == "2026-12-27", p + "resolve declaration variables array removes root");
                r = svc.Resolve("{\"name\":\"plain\"}");
                check(!probe.Last.In.ContainsKey("root") && probe.Last.In["variables"] is JsonObject plainVars
                    && plainVars["name"]?.GetValue<string>() == "plain" && !probe.Last.In.ContainsKey("at"), p + "resolve plain object");
                r = svc.Resolve("[{\"name\":\"a\"}]", "   ");
                check(probe.Last.In["variables"] is JsonArray { Count: 1 } && !probe.Last.In.ContainsKey("root")
                    && !probe.Last.In.ContainsKey("at"), p + "resolve bare array and blank at omitted");
                r = svc.Resolve("42");
                check(probe.Last.In["variables"] is not null && probe.Last.In["variables"]!.GetValue<int>() == 42, p + "resolve scalar");
                r = svc.Resolve("   ", "   ");
                check(probe.Last.In["root"]?.GetValue<string>() == home && !probe.Last.In.ContainsKey("variables")
                    && !probe.Last.In.ContainsKey("at"), p + "resolve blank declaration keeps root");
                var before = probe.Count;
                var threw = false;
                try { svc.Resolve("{bad"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "resolve invalid json throws without calling core");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "var-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  rv1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "rv1", p + "show trims");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "var-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");

                r = svc.Usage(NullText);
                check(r.Ok && probe.Last.Op == "var-usage" && probe.Last.In["id"]?.GetValue<string>() == "active"
                    && !probe.Last.In.ContainsKey("run_dir"), p + "usage null id defaults active");
                r = svc.Usage("  rv1 ", "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "rv1" && !probe.Last.In.ContainsKey("run_dir"), p + "usage blank run dir omitted");
                r = svc.Usage("rv1", "  runs/x ");
                check(probe.Last.In["run_dir"]?.GetValue<string>() == "runs/x", p + "usage trims run dir");
                r = svc.Audit(NullText);
                check(r.Ok && probe.Last.Op == "var-audit" && probe.Last.In["id"]?.GetValue<string>() == "active"
                    && !probe.Last.In.ContainsKey("run_dir"), p + "audit null id defaults active");
                r = svc.Audit("  rv1 ", "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "rv1" && !probe.Last.In.ContainsKey("run_dir"), p + "audit blank run dir omitted");
                r = svc.Audit("rv1", "  runs/y ");
                check(probe.Last.In["run_dir"]?.GetValue<string>() == "runs/y", p + "audit trims run dir");
                r = svc.Diff(oldManifest, newManifest);
                check(r.Ok && probe.Last.Op == "var-diff" && probe.Last.In["old"]?["name"]?.GetValue<string>() == "m1"
                    && probe.Last.In["new"]?["name"]?.GetValue<string>() == "m2" && !probe.Last.In.ContainsKey("root"), p + "diff manifests");

                r = svc.Freeze(null, null, false, NullText);
                check(r.Ok && probe.Last.Op == "var-freeze" && probe.Last.In["root"]?.GetValue<string>() == home
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && !probe.Last.In.ContainsKey("variables")
                    && !probe.Last.In.ContainsKey("at"), p + "freeze nulls");
                r = svc.Freeze("{\"variables\":[{\"name\":\"a\"}]}", "  2026-12-27  ", true, "  why  ");
                check(probe.Last.In["variables"] is JsonArray { Count: 1 } && probe.Last.In["at"]?.GetValue<string>() == "2026-12-27"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why", p + "freeze full");
                r = svc.Freeze("   ", "   ", false, NullText);
                check(!probe.Last.In.ContainsKey("variables") && !probe.Last.In.ContainsKey("at"), p + "freeze blanks omitted");
                before = probe.Count;
                threw = false;
                try { svc.Freeze("{bad", null, true, "r"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "freeze invalid json throws without calling core");

                r = svc.Refresh(null, null, false, NullText);
                check(r.Ok && probe.Last.Op == "var-refresh" && probe.Last.In["root"]?.GetValue<string>() == home
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && !probe.Last.In.ContainsKey("variables")
                    && !probe.Last.In.ContainsKey("at"), p + "refresh nulls");
                r = svc.Refresh("[{\"name\":\"b\"}]", "  2026-12-28  ", true, "  reason  ");
                check(probe.Last.In["variables"] is JsonArray { Count: 1 } && probe.Last.In["at"]?.GetValue<string>() == "2026-12-28"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "reason", p + "refresh full");
                r = svc.Refresh("   ", "   ", false, NullText);
                check(!probe.Last.In.ContainsKey("variables") && !probe.Last.In.ContainsKey("at"), p + "refresh blanks omitted");
                before = probe.Count;
                threw = false;
                try { svc.Refresh("{bad", null, true, "r"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "refresh invalid json throws without calling core");

                probe.Fail = true;
                var failed = svc.Freeze(null, null, true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void ReadingSet(Action<bool, string> check)
    {
        const string p = "branch80.readingset.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-readingset");
            try
            {
                var svc = new ReadingSetService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ReadingSetService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var goodPath = Path.Combine(home, "set-good.json");
                var badPath = Path.Combine(home, "set-bad.json");
                CoreTestSupport.WriteText(goodPath, "{\"id\":\"rs-good\",\"items\":[1]}");
                CoreTestSupport.WriteText(badPath, "{bad");
                var missingPath = Path.Combine(home, "no-such.json");

                var r = svc.Build("  t1 ", "{\"needs\":true}", "  /index.json ");
                check(r.Ok && probe.Last.Op == "reading-set-build" && probe.Last.In["task_id"]?.GetValue<string>() == "t1"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && probe.Last.In["needs"]?["needs"]?.GetValue<bool>() == true
                    && probe.Last.In["index_path"]?.GetValue<string>() == "/index.json" && probe.Last.In["root"]?.GetValue<string>() == home, p + "build full");
                r = svc.Build(NullText, "   ", "   ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("needs")
                    && !probe.Last.In.ContainsKey("index_path"), p + "build blanks omitted");
                var before = probe.Count;
                var threw = false;
                try { svc.Build("t1", "{bad", ""); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "build invalid needs json throws without calling core");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "reading-set-show" && probe.Last.In["reading_set_id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  rs1 ");
                check(probe.Last.In["reading_set_id"]?.GetValue<string>() == "rs1", p + "show trims");
                r = svc.Verify(NullText);
                check(r.Ok && probe.Last.Op == "reading-set-verify" && probe.Last.In["reading_set_id"]?.GetValue<string>() == "", p + "verify null");
                r = svc.Verify("  rs1 ");
                check(probe.Last.In["reading_set_id"]?.GetValue<string>() == "rs1", p + "verify trims");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "reading-set-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");

                r = svc.Gate("  t1 ", "rs1");
                check(r.Ok && probe.Last.Op == "reading-set-gate" && probe.Last.In["task_id"]?.GetValue<string>() == "t1"
                    && !probe.Last.In.ContainsKey("reading_set_id"), p + "gate by task");
                r = svc.Gate(NullText, "  rs1 ");
                check(!probe.Last.In.ContainsKey("task_id") && probe.Last.In["reading_set_id"]?.GetValue<string>() == "rs1", p + "gate by set trims");
                r = svc.Gate("   ", NullText);
                check(!probe.Last.In.ContainsKey("task_id") && probe.Last.In["reading_set_id"]?.GetValue<string>() == "", p + "gate blank task falls to set");

                r = svc.Cites("  rs1 ", goodPath, "[\"item1\"]");
                check(r.Ok && probe.Last.Op == "reading-set-cites" && probe.Last.In["reading_set_id"]?.GetValue<string>() == "rs1"
                    && probe.Last.In["output"]?["id"]?.GetValue<string>() == "rs-good" && !probe.Last.In.ContainsKey("citations"), p + "cites from output file wins");
                r = svc.Cites("rs1", missingPath, "[\"item1\"]");
                check(!probe.Last.In.ContainsKey("output") && !probe.Last.In.ContainsKey("citations"), p + "cites unreadable output omits both");
                r = svc.Cites("rs1", badPath, "[\"item1\"]");
                check(!probe.Last.In.ContainsKey("output") && !probe.Last.In.ContainsKey("citations"), p + "cites malformed output omits both");
                r = svc.Cites("rs1", "   ", "  [\"item1\"]  ");
                check(!probe.Last.In.ContainsKey("output") && probe.Last.In["citations"] is JsonArray { Count: 1 } cites
                    && cites[0]?.GetValue<string>() == "item1", p + "cites inline citations");
                r = svc.Cites(NullText, NullText, NullText);
                check(probe.Last.In["reading_set_id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("output")
                    && !probe.Last.In.ContainsKey("citations"), p + "cites nulls");
                before = probe.Count;
                threw = false;
                try { svc.Cites("rs1", "", "{bad"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "cites invalid inline json throws without calling core");

                r = svc.Save(goodPath, true, "  why  ");
                check(r.Ok && probe.Last.Op == "reading-set-save" && probe.Last.In["reading_set"]?["id"]?.GetValue<string>() == "rs-good"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "  why  "
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save parsed file");
                r = svc.Save(badPath, false, NullText, "   ");
                check(probe.Last.In.ContainsKey("reading_set") && probe.Last.In["reading_set"] is null
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save malformed file sends null set and default by");
                r = svc.Save("   ", false, NullText, "  me ");
                check(probe.Last.In["reading_set"] is null && probe.Last.In["by"]?.GetValue<string>() == "me", p + "save blank path");
                r = svc.Save(missingPath, false, NullText, "  me ");
                check(probe.Last.In["reading_set"] is null && probe.Last.In["by"]?.GetValue<string>() == "me", p + "save missing file");

                r = svc.Attach("  t1 ", "  rs1 ", true, "  why  ", "  me ");
                check(r.Ok && probe.Last.Op == "reading-set-attach" && probe.Last.In["task_id"]?.GetValue<string>() == "t1"
                    && probe.Last.In["reading_set_id"]?.GetValue<string>() == "rs1" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["by"]?.GetValue<string>() == "me", p + "attach full");
                r = svc.Attach(NullText, NullText, false, NullText, "   ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "" && probe.Last.In["reading_set_id"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "attach nulls");

                probe.Fail = true;
                var failed = svc.Attach("t1", "rs1", true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
