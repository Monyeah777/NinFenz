using System.IO.Compression;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>I-01：诊断包导出、run/boot 结构化字段、脱敏（secret 不进 zip）。</summary>
internal static class DiagnosticsTests
{
    public static void Run(Action<bool, string> check)
    {
        var dir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "win-audit-2026-12-21", "diagtest-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            StartupDiag.Init(dir);
            StartupDiag.Mark("diag_secret_test", new Dictionary<string, object?> { ["note"] = "Bearer sk-supersecret123456", ["ms"] = 12 });
            var crash = StartupDiag.WriteCrash(new InvalidOperationException("password=hunter2"), "diag_test");
            check(crash is not null && File.Exists(crash), "diag writes crash record");
            check(StartupDiag.RunId == StartupDiag.BootId, "diag RunId == BootId");

            var zipPath = Path.Combine(dir, "diag.zip");
            var exported = StartupDiag.ExportBundle(zipPath);
            check(exported is not null && File.Exists(zipPath), "diag ExportBundle writes zip");
            using var zip = ZipFile.OpenRead(zipPath!);
            var names = zip.Entries.Select(e => e.FullName).ToHashSet();
            check(names.Contains("manifest.json") && names.Any(n => n.StartsWith("logs/")) && names.Any(n => n.StartsWith("crashes/")), "diag zip includes manifest/logs/crashes");
            var all = string.Join("\n", zip.Entries.Select(e => { using var sr = new StreamReader(e.Open()); return sr.ReadToEnd(); }));
            check(all.Contains("diag_secret_test"), "diag zip keeps event name");
            check(all.Contains("\"run\"") && all.Contains("\"ms\":12"), "diag JSONL includes run id + duration(ms)");
            check(!all.Contains("sk-supersecret123456") && !all.Contains("hunter2"), "diag zip redacts secrets");
            check(all.Contains("[redacted]"), "diag redaction marker present");
        }
        catch (Exception ex) { check(false, "diag tests crashed: " + ex.Message); }
        finally { try { Directory.Delete(dir, true); } catch (Exception ex) { check(false, "diag temp cleanup: " + ex.Message); } }
    }
}
