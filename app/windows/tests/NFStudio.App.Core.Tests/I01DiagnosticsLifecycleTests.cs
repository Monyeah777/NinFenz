using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>I-01：core op 全量观测 {op_id, op, name, duration_ms, ok, error_code}、runId/session 关联、perf.json 同源、可配置 50×上限轮转。</summary>
internal static class I01DiagnosticsLifecycleTests
{
    public static void Run(Action<bool, string> check)
    {
        OpTraceAndPerf(check);
        Rotation(check);
    }

    private static void OpTraceAndPerf(Action<bool, string> check)
    {
        var dir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "win-audit-2026-12-21", "i01-op-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var oldRoot = StartupDiag.Root;
        try
        {
            StartupDiag.Init(dir);
            using var client = CoreNative.CreateForTest(request =>
            {
                using var req = JsonDocument.Parse(request);
                var op = req.RootElement.GetProperty("op").GetString() ?? "";
                if (op == "diag-ok-op")
                {
                    // 在 op 执行期间写的事件必须继承同一个 op_id/runId/session。
                    StartupDiag.Mark("i01_inside_op_probe", new Dictionary<string, object?> { ["ms"] = 7, ["note"] = "Bearer sk-i01supersecret" });
                    return "{\"ok\":true,\"exit\":0,\"result\":{\"value\":1}}";
                }
                return "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-E-I01\",\"message\":\"bad\",\"fix\":\"\",\"exit\":1}}";
            });
            var okResponse = client.Call("diag-ok-op", new JsonObject());
            var failResponse = client.Call("diag-fail-op", new JsonObject());
            check(okResponse.Ok && okResponse.Exit == 0, "i01 fake core ok response");
            check(!failResponse.Ok && failResponse.Error?.Code == "NF-E-I01", "i01 fake core error response");

            var events = ParseEvents(StartupDiag.Events);
            var ends = events.Where(e => Str(e, "stage") == "core_op" && (Str(e, "op") == "diag-ok-op" || Str(e, "op") == "diag-fail-op")).ToList();
            var okEnd = ends.FirstOrDefault(e => Str(e, "op") == "diag-ok-op");
            var failEnd = ends.FirstOrDefault(e => Str(e, "op") == "diag-fail-op");
            check(ends.Count == 2 && okEnd.ValueKind == JsonValueKind.Object && failEnd.ValueKind == JsonValueKind.Object, "i01 core op emits one completion event per call");
            if (ends.Count != 2 || okEnd.ValueKind != JsonValueKind.Object || failEnd.ValueKind != JsonValueKind.Object) return;

            CheckCommon(check, okEnd, "i01 ok op");
            CheckCommon(check, failEnd, "i01 failed op");
            check(okEnd.GetProperty("ok").GetBoolean() && Str(okEnd, "error_code") == "", "i01 ok op has ok=true + empty error_code");
            check(!failEnd.GetProperty("ok").GetBoolean() && Str(failEnd, "error_code") == "NF-E-I01", "i01 failed op has ok=false + core error_code");

            foreach (var end in new[] { okEnd, failEnd })
            {
                var opId = Str(end, "op_id");
                var starts = events.Where(e => Str(e, "stage") == "core_op_start" && Str(e, "op_id") == opId).ToList();
                check(starts.Count == 1 && Str(starts[0], "op") == Str(end, "op") && Str(starts[0], "name") == Str(end, "name"), "i01 start/end share op_id + op name");
                check(starts.Count == 1 && Str(starts[0], "runId") == StartupDiag.RunId && Str(starts[0], "sessionId") == StartupDiag.SessionId, "i01 start event carries runId/sessionId");
            }
            check(Str(okEnd, "op_id") != Str(failEnd, "op_id"), "i01 op_id differs per invocation");

            var probe = events.FirstOrDefault(e => Str(e, "stage") == "i01_inside_op_probe");
            check(probe.ValueKind == JsonValueKind.Object && Str(probe, "op_id") == Str(okEnd, "op_id") && Str(probe, "runId") == StartupDiag.RunId && Str(probe, "sessionId") == StartupDiag.SessionId && Str(probe, "ms") == "7", "i01 events written inside one op inherit op_id/runId/sessionId");

            CheckPerf(check, dir, events, okEnd, failEnd);
            CheckBundle(check, dir);
        }
        catch (Exception ex) { check(false, "i01 op trace tests crashed: " + ex.Message); }
        finally
        {
            StartupDiag.Init(oldRoot);
            try { Directory.Delete(dir, true); } catch (Exception cleanupEx) { check(false, "i01 op cleanup: " + cleanupEx.Message); }
        }
    }

    private static void CheckPerf(Action<bool, string> check, string dir, List<JsonElement> events, JsonElement okEnd, JsonElement failEnd)
    {
        var perfPath = Path.Combine(dir, "perf.json");
        var written = StartupDiag.ExportPerf(perfPath);
        check(written is not null && File.Exists(perfPath), "i01 ExportPerf writes perf.json");
        if (!File.Exists(perfPath)) return;
        using var perfDoc = JsonDocument.Parse(File.ReadAllText(perfPath));
        var perf = perfDoc.RootElement;
        check(Str(perf, "schema") == StartupDiag.PerfSchema && Str(perf, "schema") == "nf-windows-perf/1", "i01 perf schema nf-windows-perf/1");
        check(Str(perf, "source") == "startup-diag" && Str(perf, "run") == StartupDiag.RunId && Str(perf, "runId") == StartupDiag.RunId && Str(perf, "session") == StartupDiag.SessionId && Str(perf, "sessionId") == StartupDiag.SessionId && Str(perf, "percentile_method") == "nearest-rank", "i01 perf carries same-source runId/sessionId");
        var samples = perf.GetProperty("samples").EnumerateArray().Select(x => x.Clone()).ToList();
        check(samples.Count == perf.GetProperty("sample_count").GetInt32() && samples.Count >= 2, "i01 perf sample_count matches samples");

        var endById = events.Where(e => Str(e, "stage") == "core_op").GroupBy(e => Str(e, "op_id")).ToDictionary(g => g.Key, g => g.Last());
        var allSameSource = true;
        foreach (var sample in samples)
        {
            if (!endById.TryGetValue(Str(sample, "op_id"), out var end)) { allSameSource = false; continue; }
            if (Str(sample, "op") != Str(end, "op") || Str(sample, "name") != Str(end, "name") || Str(sample, "error_code") != Str(end, "error_code")) allSameSource = false;
            if (Math.Abs(Num(sample, "duration_ms") - Num(end, "duration_ms")) > 0.0005 || Bool(sample, "ok") != Bool(end, "ok")) allSameSource = false;
            if (Str(sample, "run") != StartupDiag.RunId || Str(sample, "session") != StartupDiag.SessionId) allSameSource = false;
        }
        check(allSameSource && samples.Any(s => Str(s, "op") == "diag-ok-op") && samples.Any(s => Str(s, "op") == "diag-fail-op"), "i01 perf samples are same-source as core_op JSONL records");

        var ops = perf.GetProperty("operations").EnumerateArray().Select(x => x.Clone()).ToList();
        var okOp = ops.FirstOrDefault(o => Str(o, "op") == "diag-ok-op");
        var failOp = ops.FirstOrDefault(o => Str(o, "op") == "diag-fail-op");
        check(okOp.ValueKind == JsonValueKind.Object && okOp.GetProperty("count").GetInt32() == 1 && okOp.GetProperty("ok").GetInt32() == 1 && okOp.GetProperty("failed").GetInt32() == 0, "i01 perf aggregates ok op counts");
        check(okOp.ValueKind == JsonValueKind.Object && Math.Abs(Num(okOp, "p50_ms") - Num(okEnd, "duration_ms")) <= 0.0005 && Math.Abs(Num(okOp, "p95_ms") - Num(okEnd, "duration_ms")) <= 0.0005, "i01 perf ok op p50/p95 match op duration");
        check(failOp.ValueKind == JsonValueKind.Object && failOp.GetProperty("failed").GetInt32() == 1 && failOp.GetProperty("error_codes").EnumerateArray().Any(c => c.GetString() == "NF-E-I01"), "i01 perf aggregates failed op + error_code");
        check(failOp.ValueKind == JsonValueKind.Object && Math.Abs(Num(failOp, "p50_ms") - Num(failEnd, "duration_ms")) <= 0.0005 && Math.Abs(Num(failOp, "p95_ms") - Num(failEnd, "duration_ms")) <= 0.0005, "i01 perf failed op p50/p95 match op duration");
    }

    private static void CheckBundle(Action<bool, string> check, string dir)
    {
        var zipPath = Path.Combine(dir, "diag.zip");
        var exported = StartupDiag.ExportBundle(zipPath);
        check(exported is not null && File.Exists(zipPath), "i01 ExportBundle writes diagnostics zip");
        if (!File.Exists(zipPath)) return;
        using var zip = ZipFile.OpenRead(zipPath);
        var names = zip.Entries.Select(e => e.FullName).ToHashSet();
        check(names.Contains("perf.json") && names.Contains("manifest.json") && names.Any(n => n.StartsWith("logs/")), "i01 bundle ships manifest + logs + perf.json");
        var manifest = EntryText(zip, "manifest.json");
        var perfText = EntryText(zip, "perf.json");
        var logText = string.Join("\n", zip.Entries.Where(e => e.FullName.StartsWith("logs/")).Select(EntryText));
        check(manifest.Contains("\"runId\"") && manifest.Contains("\"sessionId\"") && manifest.Contains("\"perf\": \"perf.json\"") && manifest.Contains("core_op_trace"), "i01 bundle manifest carries runId/sessionId + perf feature");
        check(perfText.Contains("\"op_id\"") && perfText.Contains("\"duration_ms\"") && perfText.Contains("\"ok\"") && perfText.Contains("\"error_code\"") && perfText.Contains("NF-E-I01"), "i01 bundle perf.json keeps op fields/error_code");
        check(logText.Contains("\"stage\":\"core_op\"") && logText.Contains("\"op_id\"") && logText.Contains("\"name\":\"diag-ok-op\"") && logText.Contains("\"duration_ms\"") && logText.Contains("\"ok\":false") && logText.Contains("\"error_code\":\"NF-E-I01\""), "i01 bundle logs keep op_id/duration/ok/error_code");
        check(!manifest.Contains("sk-i01supersecret") && !perfText.Contains("sk-i01supersecret") && !logText.Contains("sk-i01supersecret") && logText.Contains("[redacted]"), "i01 bundle redacts secrets in op-scoped events");
    }

    private static void Rotation(Action<bool, string> check)
    {
        var dir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "win-audit-2026-12-21", "i01-rot-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var oldRoot = StartupDiag.Root;
        var oldBytes = StartupDiag.MaxLogBytes;
        var oldFiles = StartupDiag.MaxLogFiles;
        var oldCrash = StartupDiag.MaxCrashFiles;
        try
        {
            StartupDiag.ConfigureRotation(2048, 50, 3);
            StartupDiag.Init(dir);
            check(StartupDiag.MaxLogBytes == 2048 && StartupDiag.MaxLogFiles == 50 && StartupDiag.MaxCrashFiles == 3, "i01 rotation config is applied (2048B x 50 files, 3 crashes)");
            var payload = new string('x', 700);
            for (var i = 0; i < 400; i++)
                StartupDiag.Mark("i01_rot", new Dictionary<string, object?> { ["seq"] = i, ["payload"] = payload });
            var logs = Directory.GetFiles(Path.Combine(dir, "logs"), "startup-*.ndjson");
            check(logs.Length == 50, "i01 rotation keeps exactly MaxLogFiles (50) files after exceeding");
            check(logs.All(f => new FileInfo(f).Length <= 2048), "i01 every rotated file stays <= configured max bytes");
            var all = string.Join("\n", logs.OrderBy(f => f, StringComparer.Ordinal).Select(File.ReadAllText));
            check(all.Contains("\"seq\":399"), "i01 rotation keeps newest event");
            check(!all.Contains("\"seq\":0,"), "i01 rotation deletes oldest events/files beyond the 50-file cap");
            check(StartupDiag.Events.Any(e => e.Contains("\"seq\":399")), "i01 in-memory event history still complete");
            var valid = true;
            foreach (var file in logs)
            {
                foreach (var line in File.ReadAllLines(file))
                {
                    if (line.Length == 0) continue;
                    try { using var parsed = JsonDocument.Parse(line); }
                    catch (JsonException) { valid = false; }
                }
            }
            check(valid, "i01 rotated files remain valid JSONL (no torn lines)");
            for (var i = 0; i < 5; i++)
            {
                StartupDiag.WriteCrash(new InvalidOperationException("i01 crash " + i), "i01_rot");
                Thread.Sleep(3);
            }
            check(Directory.GetFiles(Path.Combine(dir, "crashes"), "crash-*.json").Length == 3, "i01 crash rotation honors configured MaxCrashFiles");
        }
        catch (Exception ex) { check(false, "i01 rotation tests crashed: " + ex.Message); }
        finally
        {
            try { StartupDiag.ConfigureRotation(oldBytes, oldFiles, oldCrash); } catch (Exception configEx) { check(false, "i01 rotation config restore: " + configEx.Message); }
            StartupDiag.Init(oldRoot);
            try { Directory.Delete(dir, true); } catch (Exception cleanupEx) { check(false, "i01 rotation cleanup: " + cleanupEx.Message); }
        }
    }

    private static List<JsonElement> ParseEvents(IReadOnlyList<string> lines)
    {
        var list = new List<JsonElement>();
        foreach (var line in lines)
        {
            using var doc = JsonDocument.Parse(line);
            list.Add(doc.RootElement.Clone());
        }
        return list;
    }

    private static void CheckCommon(Action<bool, string> check, JsonElement e, string label)
    {
        check(Str(e, "boot") == StartupDiag.BootId, label + " boot");
        check(Str(e, "run") == StartupDiag.RunId && Str(e, "runId") == StartupDiag.RunId, label + " run/runId");
        check(Str(e, "session") == StartupDiag.SessionId && Str(e, "sessionId") == StartupDiag.SessionId, label + " session/sessionId");
        check(Str(e, "op_id").Length > 0 && Str(e, "op").Length > 0 && Str(e, "name") == Str(e, "op") && Str(e, "op_name") == Str(e, "op"), label + " op_id/op/name");
        check(!double.IsNaN(Num(e, "duration_ms")) && Num(e, "duration_ms") >= 0, label + " duration_ms numeric >= 0");
        check(e.TryGetProperty("ok", out var okValue) && okValue.ValueKind is JsonValueKind.True or JsonValueKind.False, label + " ok bool");
        check(e.TryGetProperty("error_code", out var errorCode) && errorCode.ValueKind == JsonValueKind.String && e.TryGetProperty("errorCode", out var errorCodeAlias) && Str(e, "errorCode") == Str(e, "error_code") && Str(e, "error_code") == Str(e, "errorCode"), label + " error_code/errorCode string");
    }

    private static string Str(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    private static bool Bool(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;

    private static double Num(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetDouble() : double.NaN;

    private static string EntryText(ZipArchiveEntry entry)
    {
        using var reader = new StreamReader(entry.Open());
        return reader.ReadToEnd();
    }

    private static string EntryText(ZipArchive zip, string name)
    {
        var entry = zip.GetEntry(name);
        return entry is null ? "" : EntryText(entry);
    }
}
