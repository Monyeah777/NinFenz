using System.Text.Json;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

internal static class BatchExecutionTests
{
    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null) { check(false, "batch regression requires native core: " + CoreTestSupport.LoadError); return; }
        var root = CoreTestSupport.NewHome("batch-execution");
        try
        {
            var service = new BatchJobService(new ProductionService(client));
            Outputs(check, root, service);
            Replay(check, root, service);
            Budget(check, root, service);
            Controllers(check);
            BoardJobs(check, root, service);
            StoreConcurrency(check, root);
        }
        catch (Exception ex) { check(false, "batch regression crashed: " + ex); }
        finally { CoreTestSupport.TryDelete(root); }
    }

    private static void Outputs(Action<bool, string> check, string root, BatchJobService service)
    {
        var first = Path.Combine(root, "first", "same.md");
        var second = Path.Combine(root, "second", "same.md");
        CoreTestSupport.WriteText(first, "# Alpha\n\nalpha material");
        CoreTestSupport.WriteText(second, "# Beta\n\nbeta material");
        var output = Path.Combine(root, "outputs");
        var run = service.Run(new[] { first, second, first }, output);
        check(run.Results.Count == 3 && run.Results.All(r => r.Ok), "batch three inputs succeed");
        var files = Directory.GetFiles(output, "result.md", SearchOption.AllDirectories);
        check(files.Length == 3, "batch retains one output per input including duplicates");
        check(files.Count(f => File.ReadAllText(f).Contains("beta material")) == 1, "batch keeps distinct same-name source content");
        var priorManifest = File.ReadAllText(run.ManifestPath);
        var secondRun = service.Run(new[] { second }, output);
        check(secondRun.ManifestPath != run.ManifestPath && File.ReadAllText(run.ManifestPath) == priorManifest,
            "batch new run preserves the previous manifest");
        check(Directory.GetFiles(output, "result.md", SearchOption.AllDirectories).Length == 4, "batch new run preserves previous artifacts");
        using var manifest = JsonDocument.Parse(priorManifest);
        var entries = manifest.RootElement.GetProperty("items").EnumerateArray().ToArray();
        check(entries.All(item => File.Exists(item.GetProperty("output_path").GetString())), "manifest locates each artifact");
        check(entries[0].GetProperty("sha256").GetString() == Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(first))).ToLowerInvariant(),
            "manifest binds the imported source digest");
    }

    private static void Replay(Action<bool, string> check, string root, BatchJobService service)
    {
        var source = Path.Combine(root, "replay-source.md");
        CoreTestSupport.WriteText(source, "# Original\n\noriginal data");
        var run = service.Run(new[] { source }, Path.Combine(root, "original"));
        var same = service.Replay(run.ManifestPath, Path.Combine(root, "same-source"));
        check(same.Results.Single().Ok && File.ReadAllText(same.Results[0].OutputPath) == File.ReadAllText(run.Results[0].OutputPath),
            "unchanged replay produces the same artifact");
        File.Move(source, source + ".moved");
        var missing = service.Replay(run.ManifestPath, Path.Combine(root, "missing"));
        check(missing.Results.Count == 1 && !missing.Results[0].Ok, "replay reports missing input instead of silently dropping it");
        CoreTestSupport.WriteText(source, "# Changed\n\ndifferent data");
        var changed = service.Replay(run.ManifestPath, Path.Combine(root, "changed"));
        check(changed.Results.Count == 1 && !changed.Results[0].Ok, "replay refuses changed input rather than claiming reproduction");
        var again = service.Replay(changed.ManifestPath, Path.Combine(root, "repeat-rejected"));
        check(!again.Results.Single().Ok, "replaying a rejected replay must never adopt the changed digest");
        var cancelled = new BatchController();
        cancelled.Cancel();
        var stopped = service.Replay(run.ManifestPath, Path.Combine(root, "stopped"), cancelled);
        CoreTestSupport.WriteText(source, "# Original\n\noriginal data");
        foreach (var interrupted in new[] { missing, changed, stopped })
            check(service.Replay(interrupted.ManifestPath, Path.Combine(root, "restored")).Results.Single().Ok,
                "restored original remains replayable after missing, changed or cancelled inputs");
        var withoutDigest = CoreTestSupport.ReadObject(run.ManifestPath);
        withoutDigest["items"]![0]!["sha256"] = "";
        var unknownManifest = Path.Combine(root, "unknown-source-manifest.json");
        CoreTestSupport.WriteJson(unknownManifest, withoutDigest);
        var unknown = service.Replay(unknownManifest, Path.Combine(root, "unknown-source"));
        check(unknown.Results.Count == 1 && !unknown.Results[0].Ok && unknown.Results[0].OutputPath == "", "replay refuses an unverifiable source identity");
    }

    private static void Budget(Action<bool, string> check, string root, BatchJobService service)
    {
        var output = Path.Combine(root, "over-budget");
        var rejected = false;
        try { service.Run(new[] { "one.md", "two.md" }, output, maxItems: 1); }
        catch (ArgumentException) { rejected = true; }
        check(rejected && !Directory.Exists(output), "batch rejects an exceeded budget before writes instead of truncating inputs");
    }

    private static void Controllers(Action<bool, string> check)
    {
        var controller = new BatchController();
        controller.Cancel();
        controller.Pause();
        var waiting = Task.Run(controller.Wait);
        var settled = waiting.Wait(500);
        controller.Cancel();
        check(settled && !waiting.GetAwaiter().GetResult(), "pause after cancel cannot strand a batch worker");
    }

    private static void BoardJobs(Action<bool, string> check, string root, BatchJobService service)
    {
        var source = Path.Combine(root, "first", "same.md");
        var missing = Path.Combine(root, "missing-input", "same.md");
        var store = new JobStore(Path.Combine(root, "board"));
        var board = new BoardJobService(service, store);
        var job = board.Run(new JobRecord { OutDir = Path.Combine(root, "board-out"), Files = new() { source, missing } });
        check(job.Status == "partial" && job.Results?.Count == 2, "board records structured partial results");
        CoreTestSupport.WriteText(missing, "# Repaired\n\nrepaired material");
        var persisted = store.List().Single();
        var retry = board.Retry(persisted);
        check(retry.Status == "done" && retry.Files.SequenceEqual(new[] { missing }), "retry uses full input identity across a store reload");
        var rejected = false;
        try { board.Retry(retry); }
        catch (InvalidOperationException) { rejected = true; }
        check(rejected, "retry of a successful job never reexecutes successful files");
        var failed = board.Run(new JobRecord { OutDir = Path.Combine(root, "board-failed"), Files = new() { missing + ".missing" } });
        check(failed.Status == "failed", "all failed inputs cannot be reported as partial success");
        CoreTestSupport.WriteText(source, "# Revised\n\nnew material");
        var replay = board.Replay(job);
        check(replay.Results?.First().Ok == false, "board replay uses the manifest's source identity");
        var repeated = board.Retry(store.List().Single(item => item.Id == replay.Id));
        check(repeated.Status == "failed" && repeated.Results?.All(item => !item.Ok) == true,
            "retry after reopening a failed replay must retain source restrictions, including absent digests");
        CoreTestSupport.WriteText(source, "# Alpha\n\nalpha material");
        var restored = board.Retry(store.List().Single(item => item.Id == repeated.Id));
        check(restored.Status == "partial" && restored.Results?[0].Ok == true && restored.Results[1].Ok == false,
            "only restored verified inputs may succeed after repeated retries");
    }

    private static void StoreConcurrency(Action<bool, string> check, string root)
    {
        var home = Path.Combine(root, "concurrent-jobs");
        Parallel.For(0, 24, i => new JobStore(home).Upsert(new JobRecord { Id = "job_" + i }));
        var store = new JobStore(home);
        check(store.List().Count == 24, "independent stores cannot lose concurrent job updates");
        var malformed = Path.Combine(root, "malformed-jobs");
        CoreTestSupport.WriteText(Path.Combine(malformed, "jobs.json"), "[null]");
        var bad = new JobStore(malformed);
        check(bad.List().Count == 0 && bad.LastLoadError is not null, "null records are recognized as corrupt before UI consumes them");
        bad.Upsert(new JobRecord { Id = "recovered" });
        check(bad.List().Single().Id == "recovered" && File.ReadAllText(Directory.GetFiles(malformed, "jobs.corrupt-*.json").Single()) == "[null]",
            "invalid job records are preserved before recovery");
    }
}
