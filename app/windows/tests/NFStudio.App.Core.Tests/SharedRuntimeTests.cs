using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

internal static class SharedRuntimeTests
{
    public static void Run(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("shared");
        var previous = StartupDiag.Root;
        try
        {
            StartupDiag.Init("");
            History(check, home);
            CompetingEdits(check, home);
            ExportChecks(check, home);
            Lifetime(check);
            Navigation(check);
            Catalog(check);
            PortRouting(check, home);
            Diagnostics(check, home);
            Recovery(check, home);
        }
        finally
        {
            StartupDiag.Init(previous);
            CoreTestSupport.TryDelete(home);
        }
    }

    private static void Catalog(Action<bool, string> check)
    {
        using var input = JsonDocument.Parse("""
            {"z": [2.50,true,null,{"registry_digest":"keep","a":"\u4e2d\n"}], "registry_digest":"ignore","a":"<title>"}
            """);
        const string expected = """{"a":"<title>","z":[2.50,true,null,{"a":"中\n","registry_digest":"keep"}]}""";
        var bytes = System.Text.Encoding.UTF8.GetBytes(expected);
        var digest = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
        check(CapabilityCatalog.CanonicalDigest(input.RootElement) == digest,
            "UTF-8 catalog canonicalization preserves nested digest fields, numeric spelling and escaped text");
    }

    private static void Navigation(Action<bool, string> check)
    {
        var scope = new PageOperationScope();
        var prior = scope.Begin();
        Task<bool>? reentry = null;
        var completedInCallback = false;
        using var registration = prior.Token.Register(() =>
        {
            reentry = Task.Run(() =>
            {
                if (scope.IsCurrent(prior)) return false;
                scope.EnsureActive();
                return scope.IsCurrent(scope.Begin());
            });
            completedInCallback = reentry.Wait(TimeSpan.FromSeconds(2));
        });
        scope.Cancel();
        check(reentry?.GetAwaiter().GetResult() == true && completedInCallback, "navigation callback may re-enter without holding the scope lock");
        check(!scope.IsCurrent(prior) && prior.Token.IsCancellationRequested && scope.IsCurrent(scope.Begin()),
            "old callback cancellation cannot cancel a re-entered page");
        scope.Cancel();
        scope.Cancel();
        check(scope.Token.IsCancellationRequested && !scope.IsCurrent(scope.Begin()), "leaving twice leaves the scope inactive");
        scope.EnsureActive();
        check(scope.IsCurrent(scope.Begin()), "new navigation after cancellation stays usable");
        var notified = false;
        using var notify = scope.Token.Register(() => notified = true);
        using var failure = scope.Token.Register(() => throw new InvalidOperationException("callback test"));
        scope.Cancel();
        check(notified && scope.Token.IsCancellationRequested, "throwing cancellation listener cannot block navigation or other listeners");
    }

    private static void Recovery(Action<bool, string> check, string home)
    {
        var root = Path.Combine(home, "boot");
        StartupDiag.Init(root);
        var state = Path.Combine(root, "state");
        var marks = Path.Combine(state, "boot-marks.json");
        var now = DateTimeOffset.UtcNow;
        var recent = new { boot = "prior", at = now, completed = false };
        CoreTestSupport.WriteText(marks, JsonSerializer.Serialize(new object?[] { null, recent, recent,
            new { boot = "later", at = now.AddHours(1), completed = false } }));
        var windows = Enumerable.Range(0, 8).AsParallel().Select(_ => StartupDiag.BeginBoot()).ToArray();
        check(windows.All(recovery => !recovery), "duplicate, corrupt, future and concurrent window markers cannot trigger recovery");
        StartupDiag.CompleteBoot();
        StartupDiag.BeginBoot();
        using (var doc = JsonDocument.Parse(File.ReadAllText(marks)))
        {
            var current = doc.RootElement.EnumerateArray().Where(m => m.GetProperty("boot").GetString() == StartupDiag.BootId).ToArray();
            check(current.Length == 1 && current[0].GetProperty("completed").GetBoolean(), "a second window never reopens the completed process boot");
        }
        CoreTestSupport.WriteText(marks, JsonSerializer.Serialize(new[] { recent, new { boot = "second", at = now, completed = false } }));
        check(StartupDiag.BeginBoot(), "distinct incomplete process starts still trigger recovery");
        CoreTestSupport.WriteText(Path.Combine(state, "notes.txt"), "unrelated workspace notes");
        StartupDiag.Mark("bundle-probe");
        var bundle = Path.Combine(root, "diagnostics.zip");
        check(StartupDiag.ExportBundle(bundle) == bundle, "diagnostics export succeeds");
        using (var zip = System.IO.Compression.ZipFile.OpenRead(bundle))
            check(zip.GetEntry("state/boot-marks.json") is not null && zip.GetEntry("state/notes.txt") is null,
                "diagnostics include boot marks and omit unrelated state");
        var saved = File.ReadAllBytes(bundle);
        using var busy = new FileStream(marks, FileMode.Open, FileAccess.Read, FileShare.None);
        check(StartupDiag.ExportBundle(bundle) is null && File.ReadAllBytes(bundle).SequenceEqual(saved),
            "failed bundle assembly preserves the previous complete archive");
    }

    private static void ExportChecks(Action<bool, string> check, string home)
    {
        var history = new ExportHistory(home);
        history.RecordRange(Enumerable.Range(0, 72).Select(i => new ExportRecord(home, "md", "ok", i.ToString(), "now")).ToArray());
        check(history.List().Count == 50 && history.Latest?.Message == "71" && history.List().Last().Message == "22", "bulk history retains latest 50 in order");
        CoreTestSupport.WriteText(Path.Combine(home, "result.md"), "one");
        using var exclusive = new FileStream(Path.Combine(home, "result.pdf"), FileMode.CreateNew, FileAccess.Write, FileShare.None);
        var verifier = new ExportVerifier();
        var formats = new[] { "pdf", "html", "md" };
        var results = verifier.Verify(home, formats);
        check(results[0].ReadFailed && !results[1].Exists && results[2].Sha256.Length == 64, "locked, missing and readable results remain distinct");
        try { verifier.Verify(home, formats, new CancellationToken(true)); check(false, "cancelled verification did not stop"); }
        catch (OperationCanceledException) { check(true, "verification honours cancellation"); }
    }

    private static void Lifetime(Action<bool, string> check)
    {
        using var entered = new ManualResetEventSlim();
        using var finish = new ManualResetEventSlim();
        var parent = new JsonObject { ["payload"] = new JsonObject { ["label"] = "章节🌏", ["values"] = new JsonArray(null, 3, false) } };
        var payload = parent["payload"]!.AsObject();
        using var client = CoreNative.CreateForTest(request =>
        {
            entered.Set();
            if (!finish.Wait(TimeSpan.FromSeconds(10))) throw new TimeoutException();
            return new JsonObject { ["ok"] = true, ["exit"] = 0, ["result"] = JsonNode.Parse(request) }.ToJsonString();
        });
        var pending = Task.Run(() => client.Call("roundtrip", payload));
        check(entered.Wait(TimeSpan.FromSeconds(10)), "caller entered transport");
        client.Dispose();
        try
        {
            try { client.AbiVersion(); check(false, "disposed ABI access"); }
            catch (ObjectDisposedException) { check(true, "disposed ABI rejected"); }
            try { client.Call("late", new()); check(false, "disposed op access"); }
            catch (ObjectDisposedException) { check(true, "disposed op rejected"); }
        }
        finally { finish.Set(); }
        var result = pending.GetAwaiter().GetResult();
        check(result.Ok && result.Result?["op"]?.ToString() == "roundtrip" &&
            JsonNode.DeepEquals(result.Result?["in"], payload) && ReferenceEquals(payload.Parent, parent),
            "pending call returns the original nested JSON after disposal");
    }

    private static void History(Action<bool, string> check, string home)
    {
        var history = new ExportHistory(home);
        int errors = 0;
        Parallel.For(0, 32, i =>
        {
            try { new ExportHistory(home).Record(new(home, "md", "ok", i.ToString(), "now")); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { Interlocked.Increment(ref errors); }
        });
        check(errors == 0, $"parallel history has no sharing violations (errors={errors})");
        check(history.List().Select(item => item.Message).Distinct().Count() == 32, "parallel exports retain all 32 records");
        var file = Path.Combine(home, "export-history.json");
        CoreTestSupport.WriteText(file, "[null]");
        check(history.List().Count == 0, "invalid history cannot reach the UI as a null record");
        CoreTestSupport.WriteText(file, "{invalid");
        history.Record(new(home, "pdf", "ok", "next", "now"));
        check(Directory.GetFiles(home, "export-history.corrupt-*.json").Any(p => File.ReadAllText(p) == "{invalid"),
            "malformed history is preserved before recovery");
    }

    private static void CompetingEdits(Action<bool, string> check, string home)
    {
        var path = Path.Combine(home, "edit.txt");
        string previous = new('x', 256 * 1024);
        CoreTestSupport.WriteText(path, previous);
        int success = 0, errors = 0;
        Parallel.For(0, 16, i =>
        {
            try
            {
                if (AtomicFile.WriteAllTextIfUnchanged(path, previous, i.ToString())) Interlocked.Increment(ref success);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { Interlocked.Increment(ref errors); }
        });
        check(success == 1 && errors == 0, $"one successful edit, remaining calls report conflict (writes={success}, errors={errors})");
    }

    private static void PortRouting(Action<bool, string> check, string home)
    {
        int calls = 0;
        using var client = CoreNative.CreateForTest(_ =>
        {
            calls++;
            return """{"ok":true,"exit":0,"result":{"ok":true,"executed":1}}""";
        });
        var actions = new PortGraphUiActions(new PortGraphService(client, home));
        var path = Path.Combine(home, "plan.json");
        CoreTestSupport.WriteText(path, "{}");
        actions.WritePlan("unknown", path, path, true);
        check(calls == 0, "unknown write capability cannot dispatch edit");
        actions.Lifecycle("unknown", "asset", "reviewer", "", true);
        check(calls == 0, "unknown lifecycle action cannot refresh a stale asset");
        actions.Review("candidate", "unknown", "reviewer", true);
        check(calls == 0, "unknown review cannot write");
        actions.WritePlan("edit", path, path, true);
        check(calls == 1, "explicit edit still routes to core");
    }

    private static void Diagnostics(Action<bool, string> check, string home)
    {
        StartupDiag.Init(home);
        var snapshot = StartupDiag.Events;
        var n = snapshot.Count;
        StartupDiag.Mark("probe", new() { ["note"] = "sample@example.org", ["runId"] = "unrelated" });
        check(snapshot.Count == n, "diagnostic snapshot remains stable after append");
        var raw = File.ReadAllText(Directory.GetFiles(Path.Combine(home, "logs"), "*.ndjson").Single());
        check(!raw.Contains("sample@example.org") && !StartupDiag.Events.Last().Contains("sample@example.org"),
            "diagnostic free text is redacted before persistence");
        using var record = JsonDocument.Parse(raw);
        check(record.RootElement.GetProperty("runId").GetString() == StartupDiag.RunId, "event extras cannot replace run identity");
        StartupDiag.Init("");
        for (var i = 0; i < 17000; i++) StartupDiag.Mark("bounded");
        check(StartupDiag.Events.Count <= 16384, "in-memory event count stays bounded");
        using var client = CoreNative.CreateForTest(_ => """{"ok":true,"exit":0,"result":{}}""");
        for (int i = 0; i < 4200; i++) client.Call("repeat", new());
        using var perf = JsonDocument.Parse(StartupDiag.BuildPerfJson());
        check(perf.RootElement.GetProperty("sample_count").GetInt32() == 4096 &&
              perf.RootElement.GetProperty("discarded_samples").GetInt64() == 104, "rolling performance data discloses discarded samples");
        StartupDiag.Init(Path.Combine(home, "other-root"));
        check(StartupDiag.Events.Count == 0 && !StartupDiag.BuildPerfJson().Contains("repeat"), "data root switch cannot mix diagnostic histories");
    }
}
