using System.IO.Compression;
using System.Text.Json;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Core.Tests;

internal static class RoundTripTests
{
    public static void Run(Action<bool, string> check)
    {
        var find = new FindReplaceService();
        const string text = "# cost 12\r\ncost 13\rcost 14\n## cost 15";
        var q = new FindOptions(@"cost (\d+)", true);
        var plan = find.Prepare(text, q, "$1 units");
        check(plan.Edits.Count == 4 && plan.Edits[2].Index == 2, "preview handles CR LF and CRLF");
        check(plan.Apply(text, q, "$1 units", 2) == "# cost 12\r\ncost 13\r14 units\n## cost 15", "line-specific capture and unchanged separators");
        check(plan.Apply("new" + text, q, "$1 units") == "new" + text &&
              plan.Apply(text, q, "different") == text, "stale preview cannot apply");
        check(find.Replace(text, q with { HeadingLevel = 2 }, "new") == "# cost 12\r\ncost 13\rcost 14\n## new", "heading filter");
        check(find.Prepare(text, new("[", true), "").Error != null && find.Prepare(text, new("", false), "z").Error != null,
              "distinguish invalid and empty queries from a valid miss");
        var dir = CoreTestSupport.NewHome("roundtrip");
        var client = CoreTestSupport.TryLoad();
        if (client is null) { Console.WriteLine("RoundTrip native tests skipped: core unavailable"); return; }
        TestAgent(new AgentService(client), new ProductionService(client), dir, check);
        TestPackages(new DeliveryService(new ProductionService(client)), dir, check);
        TestRebuild(new ProductionService(client), dir, check);
        TestDocumentRevision(client, dir, check);
        Console.WriteLine("RoundTrip: native agent, journal, editor and package assertions executed");
    }

    private static void TestDocumentRevision(NFStudio.CoreClient.CoreClient client, string dir, Action<bool, string> check)
    {
        var firstWindow = new IadeWorkspaceService(client, Path.Combine(dir, "workspace"));
        var imported = firstWindow.ImportText("Shared document", "original text");
        var id = WorkbenchViewParser.DocumentId(imported);
        if (id is null) { check(false, "shared document imported"); return; }
        var opened = WorkbenchViewParser.Open(firstWindow.Open(id));
        if (opened is null || opened.Blocks.Count == 0) { check(false, "shared document opened"); return; }
        var revision = AgentProgress.DocumentRevision(opened);
        check(AgentProgress.DocumentCurrent(firstWindow, id, revision), "same source can continue");
        var secondWindow = new IadeWorkspaceService(client, Path.Combine(dir, "workspace"));
        check(secondWindow.UpdateBlock(id, opened.Blocks[0].Id!, "new content in another window").Ok, "other window saves");
        check(!AgentProgress.DocumentCurrent(firstWindow, id, revision), "stale window blocked after external source change");
        check(!AgentProgress.DocumentCurrent(firstWindow, "missing", revision), "missing document blocked");
    }

    private static void TestAgent(AgentService agent, ProductionService production, string dir, Action<bool, string> check)
    {
        var steps = WorkbenchJsonBoundary.AutoAgentSteps("review", "doc", "Draft", "review this draft", production);
        var plan = WorkbenchJsonBoundary.CustomAgentPlan("review", "suggest", "doc", steps, "ap_20261226200000");
        check(AgentProgress.Valid(plan, 0) && !AgentProgress.Valid(plan, 3) && !AgentProgress.Valid(plan, -1), "cursor range");
        string Save(int cursor) => WorkbenchJsonBoundary.AgentRunJson(plan, cursor, false, DateTimeOffset.UtcNow.ToString("O"));
        var path = Path.Combine(dir, "last.json");
        var journal = new AgentProgress(path);
        journal.Save(Save(0));
        var stale = new AgentProgress(path);
        stale.Load();
        var grant = AgentPolicyStore.ToGrant(new AgentPolicy());
        var first = agent.ExecutePlanObject(WorkbenchJsonBoundary.SingleAgentStep(plan, 0), grant);
        check(AgentProgress.Accepted(first, steps[0]) && !AgentProgress.Accepted(first, steps[1]), "real trace must identify expected step");
        journal.Save(Save(1));
        var conflict = false;
        try { stale.Save(Save(0)); } catch (InvalidOperationException) { conflict = true; }
        check(conflict, "other window cannot regress the stored cursor");
        var restarted = new AgentProgress(path);
        var loaded = restarted.Load();
        check(loaded is { Cursor: 1, Cancelled: false }, "restart resumes at second action");
        if (loaded is null) return;
        var second = agent.ExecutePlanObject(WorkbenchJsonBoundary.SingleAgentStep(loaded.Plan, loaded.Cursor), grant);
        check(AgentProgress.Accepted(second, steps[1]), "second action accepted by real core");
        restarted.Save(Save(2));
        check(new AgentProgress(path).Load()?.Cursor == 2, "done cursor persists");
        var writePlan = WorkbenchJsonBoundary.ExportAgentPlan("test", Path.Combine(dir, "blocked"));
        var denied = agent.ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(writePlan), grant);
        check(!AgentProgress.Accepted(denied, writePlan.Steps[0]!) && !Directory.Exists(Path.Combine(dir, "blocked")), "no write in safe policy");
        restarted.Save(WorkbenchJsonBoundary.AgentRunJson(writePlan, 0, false, "now"), pendingWrite: true);
        var pending = new AgentProgress(path);
        pending.Load();
        check(pending.Uncertain, "unconfirmed write after restart requires review");
        var context = AgentProgress.Fingerprint("doc", "Draft", "a\r\nb", "review");
        check(context == AgentProgress.Fingerprint("doc", "Draft", "a\nb", "review") &&
            context != AgentProgress.Fingerprint("doc2", "Draft", "a\nb", "review") &&
            context != AgentProgress.Fingerprint("doc", "Draft", "b", "review") &&
            context != AgentProgress.Fingerprint("doc", "Draft", "a\nb", "new goal"), "bind goal and revision");
        var a = AgentProgress.Start(dir, context);
        var b = AgentProgress.Start(dir, context);
        a.Save(Save(1), replacePlan: true);
        b.Save(Save(0), replacePlan: true);
        var history = AgentProgress.History(dir).ToList();
        check(history.Count == 3 && a.FilePath != b.FilePath && history.Contains(path), "independent runs and legacy history");
        var revision = new AgentProgress(a.FilePath);
        check(revision.Load()?.Cursor == 1 && revision.Context == context && revision.Goal == "review" &&
            b.Load()?.Cursor == 0, "restore independently by id");
        var rejected = false;
        try { pending.Save(Save(0), replacePlan: true); } catch (InvalidOperationException) { rejected = true; }
        check(rejected && new AgentProgress(path).Load()?.Plan.Steps[0]?.Tool == "export", "new task cannot replace pending write");
    }

    private static void TestRebuild(ProductionService production, string dir, Action<bool, string> check)
    {
        var service = new DeliveryService(production);
        var bench = new ProductionWorkbench(production) { Title = "Original" };
        bench.SetText("Test 123\r\n\r\nSecond paragraph");
        check(bench.Build(), "assemble before source packaging");
        if (bench.CurrentOutput?.Source is not { } source) { check(false, "missing snapshot"); return; }
        var slot = bench.LastSpec?["slots"]?[0]?["id"]?.GetValue<string>();
        if (slot is null) { check(false, "missing input slot"); return; }
        var inputs = new System.Text.Json.Nodes.JsonObject { [slot] = "New value" };
        check(bench.Build(inputs: inputs) && bench.Markdown.Contains("New value"), "explicit slot");
        inputs[slot] = "later edit";
        source = bench.CurrentOutput!.Source!;
        var result = service.Create("Display", bench.Markdown, dir, ["html", "json"], source: source);
        check(result.Ok && service.Verify(result.PackagePath).Ok, "source package verified");
        check(!service.Create("Display", bench.Markdown + "late", dir, ["html"], source: source).Ok, "cannot mix revisions");
        bench.SetMarkdown("manually edited");
        check(bench.CurrentOutput?.Source is null, "manual output has no assembly recipe");
        if (!result.Ok) return;
        var replay = service.Replay(result.PackagePath, dir, "test");
        check(replay.Ok && replay.NewPackage != null, "slot rebuild without packaged Markdown");
        if (replay.NewPackage is not null)
        {
            using var clean = ZipFile.OpenRead(replay.NewPackage);
            check(clean.GetEntry("assembly.json") is null, "no raw input in derived delivery");
        }
        var bad = Path.Combine(dir, "drift.zip");
        using (var archive = ZipFile.OpenRead(result.PackagePath))
        using (var output = ZipFile.Open(bad, ZipArchiveMode.Create))
        foreach (var item in archive.Entries)
        {
            using var input = item.Open();
            using var target = output.CreateEntry(item.FullName).Open();
            if (item.FullName == "assembly.json") target.WriteByte(32);
            input.CopyTo(target);
        }
        var count = service.History(dir).Count;
        check(!service.Verify(bad).Ok && !service.Replay(bad, dir, "test").Ok && service.History(dir).Count == count,
            "tampered assembly rejected without output");
    }

    private static void TestPackages(DeliveryService service, string dir, Action<bool, string> check)
    {
        var package = service.Create("Report", "# Report\n\n24 units", dir, new[] { "md", "html", "json", "MD" }, version: "0.1-preview");
        check(package.Ok && service.Verify(package.PackagePath).Ok, "real archive with three unique results");
        if (!package.Ok) return;
        var replay = service.Replay(package.PackagePath, dir, "0.1-preview");
        check(replay.Ok && replay.NewPackage != package.PackagePath, "byte-identical replay into distinct archive");
        using var manifest = JsonDocument.Parse(File.ReadAllText(package.ManifestPath));
        check(manifest.RootElement.GetProperty("files").GetArrayLength() == 3, "declared set matches produced files");
        var noMd = service.Create("Report", "24 units", dir, new[] { "html" });
        check(noMd.Ok && !service.Replay(noMd.PackagePath, dir, "test").Ok, "no hidden source when md omitted");
        var partial = service.Create("Report", "24 units", dir, new[] { "md", "unknown" });
        check(!partial.Ok && !service.Verify(partial.PackagePath).Ok, "partial export is not complete");
        foreach (var change in new[] { "missing", "extra", "wrong", "duplicate" })
        {
            var copy = Path.Combine(dir, change + ".zip");
            using (var original = ZipFile.OpenRead(package.PackagePath))
            using (var output = ZipFile.Open(copy, ZipArchiveMode.Create))
            {
                foreach (var item in original.Entries)
                {
                    if (change == "missing" && item.FullName == "result.md") continue;
                    using var source = item.Open();
                    using var target = output.CreateEntry(item.FullName).Open();
                    if (change == "wrong" && item.FullName == "result.md") target.WriteByte(72);
                    source.CopyTo(target);
                }
                if (change is "extra" or "duplicate") output.CreateEntry(change == "extra" ? "extra.txt" : "result.md");
            }
            check(!service.Verify(copy).Ok && !service.Replay(copy, dir, "test").Ok, change + " rejected before replay");
        }
    }
}
