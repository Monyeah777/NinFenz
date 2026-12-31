using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: OfflineTaskPackageService and DiffService contract tests over the managed CoreClient seam.</summary>
internal static class OfflineDiffContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        OfflineTaskPackage(check);
        Diff(check);
    }

    private static void OfflineTaskPackage(Action<bool, string> check)
    {
        const string p = "branch80.offlinetaskpackage.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-offlinetaskpackage");
            try
            {
                var svc = new OfflineTaskPackageService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new OfflineTaskPackageService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.Export(NullText, NullText, NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "task-package-export" && probe.Last.In["task_id"]?.GetValue<string>() == ""
                    && probe.Last.In["call_id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("out") && probe.Last.In["root"]?.GetValue<string>() == home, p + "export nulls");
                r = svc.Export("  t1 ", "  call1 ", "  out/pkg.zip ", true, "  why  ", "  me ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "t1" && probe.Last.In["call_id"]?.GetValue<string>() == "call1"
                    && probe.Last.In["out"]?.GetValue<string>() == "out/pkg.zip" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["by"]?.GetValue<string>() == "me", p + "export full");
                r = svc.Export("t1", "call1", "   ", false, "r", "   ");
                check(!probe.Last.In.ContainsKey("out") && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "export blank out and by");

                r = svc.Inspect("  pkg.zip ");
                check(r.Ok && probe.Last.Op == "task-package-inspect" && probe.Last.In["zip"]?.GetValue<string>() == "pkg.zip", p + "inspect trims");
                r = svc.Inspect(NullText);
                check(probe.Last.In["zip"]?.GetValue<string>() == "", p + "inspect null");
                r = svc.Verify("  pkg.zip ");
                check(r.Ok && probe.Last.Op == "task-package-verify" && probe.Last.In["zip"]?.GetValue<string>() == "pkg.zip", p + "verify trims");
                r = svc.Verify(NullText);
                check(probe.Last.In["zip"]?.GetValue<string>() == "", p + "verify null");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "task-package-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");

                r = svc.RunResult("   ", "  run1 ");
                check(r.Ok && probe.Last.Op == "task-package-run-result" && probe.Last.In["run_id"]?.GetValue<string>() == "run1"
                    && !probe.Last.In.ContainsKey("zip") && probe.Last.In["root"]?.GetValue<string>() == home, p + "run result blank zip omitted");
                r = svc.RunResult("  pkg.zip ", NullText);
                check(probe.Last.In["zip"]?.GetValue<string>() == "pkg.zip" && probe.Last.In["run_id"]?.GetValue<string>() == "", p + "run result trims zip");

                r = svc.ImportResult(NullText, NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "task-package-import-result" && probe.Last.In["zip"]?.GetValue<string>() == ""
                    && probe.Last.In["result_file"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "import result nulls");
                r = svc.ImportResult("  pkg.zip ", "  result.json ", true, "  why  ", "  me ");
                check(probe.Last.In["zip"]?.GetValue<string>() == "pkg.zip" && probe.Last.In["result_file"]?.GetValue<string>() == "result.json"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "  why  "
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "import result full");

                r = svc.Confirm(NullText, NullText, NullText, false);
                check(r.Ok && probe.Last.Op == "task-package-confirm" && probe.Last.In["result_id"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "" && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "confirm nulls");
                r = svc.Confirm("  res1 ", "  human:me ", "  why  ", true);
                check(probe.Last.In["result_id"]?.GetValue<string>() == "res1" && probe.Last.In["by"]?.GetValue<string>() == "human:me"
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "confirm full");

                r = svc.ResultShow("  res1 ");
                check(r.Ok && probe.Last.Op == "task-package-result-show" && probe.Last.In["result_id"]?.GetValue<string>() == "res1", p + "result show trims");
                r = svc.ResultShow(NullText);
                check(probe.Last.In["result_id"]?.GetValue<string>() == "", p + "result show null");
                r = svc.ResultVerify("  res1 ");
                check(r.Ok && probe.Last.Op == "task-package-result-verify" && probe.Last.In["result_id"]?.GetValue<string>() == "res1", p + "result verify trims");
                r = svc.ResultVerify(NullText);
                check(probe.Last.In["result_id"]?.GetValue<string>() == "", p + "result verify null");
                r = svc.ResultList();
                check(r.Ok && probe.Last.Op == "task-package-result-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "result list");

                probe.Fail = true;
                var failed = svc.Confirm("res1", "human:me", "r", true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Diff(Action<bool, string> check)
    {
        const string p = "branch80.diff.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-diff");
            try
            {
                var svc = new DiffService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new DiffService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                void Kind(string? spec, string kind, string reference, string label)
                {
                    var parsed = DiffService.ParseInput(spec!);
                    check(parsed["kind"]?.GetValue<string>() == kind && parsed["ref"]?.GetValue<string>() == reference,
                        p + "parse " + label);
                }
                Kind(null, "assembly", "", "null is assembly");
                Kind("   ", "assembly", "", "blank is assembly");
                Kind("run:abc", "run", "abc", "run prefix");
                Kind("  run: abc  ", "run", "abc", "run prefix trims ref");
                Kind("run:   ", "run", "", "run prefix empty ref");
                Kind("output: out/a.md ", "output", "out/a.md", "output prefix trims ref");
                Kind("assembly: asm1 ", "assembly", "asm1", "assembly prefix");
                Kind("unknown: x", "assembly", "unknown: x", "unknown prefix falls back assembly");
                Kind("RUN:x", "assembly", "RUN:x", "prefix is case sensitive");
                Kind("runs/a", "run", "runs/a", "runs prefix is run");
                Kind("a/runs/b", "run", "a/runs/b", "contains /runs/ is run");
                Kind("a\\runs\\b", "run", "a\\runs\\b", "windows separators normalized for run detection");
                Kind("x/runs/y.md", "run", "x/runs/y.md", "run path wins over md extension");
                Kind("note.md", "output", "note.md", "md extension is output");
                Kind("  note.md  ", "output", "note.md", "md extension trims spec");
                Kind("NOTE.MD", "output", "NOTE.MD", "md extension is case insensitive");
                Kind("note.txt", "output", "note.txt", "txt extension is output");
                Kind("note.TXT", "output", "note.TXT", "txt extension is case insensitive");
                Kind("report.json", "assembly", "report.json", "other extension is assembly");

                var r = svc.Build("run:r1", "note.md");
                check(r.Ok && probe.Last.Op == "diff-build" && probe.Last.In["root"]?.GetValue<string>() == home
                    && probe.Last.In["from"]?["kind"]?.GetValue<string>() == "run" && probe.Last.In["from"]?["ref"]?.GetValue<string>() == "r1"
                    && probe.Last.In["to"]?["kind"]?.GetValue<string>() == "output" && probe.Last.In["to"]?["ref"]?.GetValue<string>() == "note.md"
                    && !probe.Last.In.ContainsKey("context"), p + "build no context");
                r = svc.Build("runs/a", "  assembly:g1  ", 0);
                check(probe.Last.In["from"]?["kind"]?.GetValue<string>() == "run" && probe.Last.In["to"]?["kind"]?.GetValue<string>() == "assembly"
                    && probe.Last.In["to"]?["ref"]?.GetValue<string>() == "g1" && probe.Last.In["context"]?.GetValue<int>() == 0, p + "build zero context");
                r = svc.Build("x", "y", 5);
                check(probe.Last.In["context"]?.GetValue<int>() == 5 && probe.Last.In["from"]?["kind"]?.GetValue<string>() == "assembly", p + "build context");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "diff-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  ad1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "ad1", p + "show trims");
                r = svc.Verify(NullText);
                check(r.Ok && probe.Last.Op == "diff-verify" && probe.Last.In["id"]?.GetValue<string>() == "", p + "verify null");
                r = svc.Verify("  ad1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "ad1", p + "verify trims");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "diff-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");

                var report = new JsonObject { ["id"] = "ad1" };
                r = svc.Save(report, true, "  why  ");
                check(r.Ok && probe.Last.Op == "diff-save" && probe.Last.In["report"]?["id"]?.GetValue<string>() == "ad1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save full");
                r = svc.Save(report, false, NullText);
                check(probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == "", p + "save null reason");

                r = svc.Accept("  ad1 ", "  from ", true, "  why  ");
                check(r.Ok && probe.Last.Op == "diff-accept" && probe.Last.In["id"]?.GetValue<string>() == "ad1"
                    && probe.Last.In["side"]?.GetValue<string>() == "from" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "why" && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "accept full");
                r = svc.Accept(NullText, NullText, false, NullText);
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["side"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == "", p + "accept nulls");
                r = svc.ListAcceptances();
                check(r.Ok && probe.Last.Op == "diff-acceptance-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list acceptances");
                r = svc.ShowAcceptance();
                check(r.Ok && probe.Last.Op == "diff-acceptance-show" && probe.Last.In.Count == 1, p + "show current acceptance");
                r = svc.ShowAcceptance("   ");
                check(!probe.Last.In.ContainsKey("id"), p + "show acceptance blank omitted");
                r = svc.ShowAcceptance("  ac1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "ac1", p + "show acceptance trims");
                r = svc.Source("  ad1 ", "  change1 ");
                check(r.Ok && probe.Last.Op == "diff-source" && probe.Last.In["id"]?.GetValue<string>() == "ad1"
                    && probe.Last.In["change_id"]?.GetValue<string>() == "change1", p + "source trims");
                r = svc.Source(NullText, NullText);
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["change_id"]?.GetValue<string>() == "", p + "source nulls");

                probe.Fail = true;
                var failed = svc.Accept("ad1", "from", true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
