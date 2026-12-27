using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>SR-12：PackInstaller 先复制 staging 再对快照 verify，最后原子改名；源目录事后被改不影响已验内容。</summary>
internal static class PackInstallerTests
{
    private static string NewDir(string prefix)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, prefix + "-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return dir;
    }

    private static string MakeSource(string parent, string id, string body)
    {
        var src = Path.Combine(parent, "src-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(src);
        File.WriteAllText(Path.Combine(src, "nf-pack.json"), "{\"schema\":\"nf-pack/1\",\"id\":\"" + id + "\"}");
        File.WriteAllText(Path.Combine(src, "data.txt"), body);
        return src;
    }

    public static void Run(Action<bool, string> check)
    {
        var baseDir = NewDir("nf-packinstaller");
        try
        {
            VerifyStagedSnapshot(baseDir, check);
            RejectsVerifyFailure(baseDir, check);
            RejectsTraversalId(baseDir, check);
            RejectsReparsePoint(baseDir, check);
            ConcurrentInstallHasOneWinner(baseDir, check);
        }
        finally
        {
            try { Directory.Delete(baseDir, true); } catch { }
        }
    }

    private static void VerifyStagedSnapshot(string baseDir, Action<bool, string> check)
    {
        var source = MakeSource(baseDir, "demo-pack", "original-content");
        var root = Path.Combine(baseDir, "root-staged");
        string? verifiedRoot = null;
        string? verifiedBody = null;
        using var client = CoreNative.CreateForTest(request =>
        {
            using var doc = JsonDocument.Parse(request);
            var op = doc.RootElement.GetProperty("op").GetString();
            if (op == "pack-verify")
            {
                verifiedRoot = doc.RootElement.GetProperty("in").GetProperty("root").GetString();
                if (verifiedRoot is not null && File.Exists(Path.Combine(verifiedRoot, "data.txt")))
                    verifiedBody = File.ReadAllText(Path.Combine(verifiedRoot, "data.txt"));
                // 模拟验证之后、落位之前源目录被改：新流程不应再把源复制进目标。
                File.WriteAllText(Path.Combine(source, "data.txt"), "mutated-after-verify");
                return "{\"ok\":true,\"exit\":0,\"result\":{\"schema\":\"nf-pack-report/1\",\"ok\":true}}";
            }
            return "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-E-005\",\"message\":\"unexpected op\"}}";
        });
        var installed = new PackInstaller(client).Install(source, root);
        var target = Path.Combine(Path.GetFullPath(root), "demo-pack");
        check(installed.Ok && installed.Result is not null, "pack install succeeds from staged snapshot");
        check(verifiedRoot is not null && !string.Equals(verifiedRoot, Path.GetFullPath(source), StringComparison.OrdinalIgnoreCase),
            "SR-12: pack-verify runs on the staging copy, not on the mutable source");
        check(verifiedRoot is not null && verifiedRoot.StartsWith(Path.GetFullPath(root), StringComparison.OrdinalIgnoreCase),
            "SR-12: verify root is the private staging directory under the install root");
        check(verifiedBody == "original-content", "SR-12: verify observed the snapshot contents");
        check(File.Exists(Path.Combine(target, "data.txt")) && File.ReadAllText(Path.Combine(target, "data.txt")) == "original-content",
            "SR-12: installed tree is the verified snapshot, not the post-verify source mutation");
        check(File.ReadAllText(Path.Combine(source, "data.txt")) == "mutated-after-verify", "source mutation happened after staging copy");
        var leftovers = Directory.GetDirectories(root).Where(d => Path.GetFileName(d).StartsWith(".nf-pack-install-")).ToArray();
        check(leftovers.Length == 0, "SR-12: no staging directories left after atomic move");
    }

    private static void RejectsVerifyFailure(string baseDir, Action<bool, string> check)
    {
        var source = MakeSource(baseDir, "bad-pack", "tampered");
        var root = Path.Combine(baseDir, "root-fail");
        using var client = CoreNative.CreateForTest(_ =>
            "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-PCK-002\",\"message\":\"sha mismatch\",\"fix\":\"fix\",\"exit\":1}}");
        var installed = new PackInstaller(client).Install(source, root);
        check(!installed.Ok && installed.Error?.Code == "NF-PCK-002", "SR-12: verify failure is returned to caller");
        check(!Directory.Exists(Path.Combine(Path.GetFullPath(root), "bad-pack")), "SR-12: failed verify leaves no installed target");
        var leftovers = Directory.Exists(root) ? Directory.GetDirectories(root).Where(d => Path.GetFileName(d).StartsWith(".nf-pack-install-")).ToArray() : Array.Empty<string>();
        check(leftovers.Length == 0, "SR-12: failed verify cleans its staging copy");
    }

    private static void RejectsTraversalId(string baseDir, Action<bool, string> check)
    {
        var source = MakeSource(baseDir, "../escape", "evil");
        var root = Path.Combine(baseDir, "root-traversal");
        var calls = 0;
        using var client = CoreNative.CreateForTest(_ => { calls++; return "{\"ok\":true,\"exit\":0,\"result\":{}}"; });
        var installed = new PackInstaller(client).Install(source, root);
        check(!installed.Ok, "SR-12: pack id outside the schema shape is rejected before path combine");
        check(calls == 0, "SR-12: invalid id never reaches core verify or copy");
        check(!Directory.Exists(Path.Combine(baseDir, "escape")), "SR-12: traversal id writes nothing outside root");
    }

    private static void RejectsReparsePoint(string baseDir, Action<bool, string> check)
    {
        var source = MakeSource(baseDir, "link-pack", "body");
        var outside = Path.Combine(baseDir, "outside-secret");
        Directory.CreateDirectory(outside);
        File.WriteAllText(Path.Combine(outside, "secret.txt"), "do-not-copy");
        var link = Path.Combine(source, "linked");
        var made = false;
        try
        {
            using var p = Process.Start(new ProcessStartInfo("cmd.exe", "/c mklink /J \"" + link + "\" \"" + outside + "\"") { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true });
            if (p is not null) { p.WaitForExit(10000); made = p.ExitCode == 0 && Directory.Exists(link); }
        }
        catch { made = false; }
        if (!made)
        {
            Console.WriteLine("SR-12 junction test skipped: cannot create junction in this environment");
            return;
        }
        var root = Path.Combine(baseDir, "root-link");
        using var client = CoreNative.CreateForTest(_ => "{\"ok\":true,\"exit\":0,\"result\":{}}");
        var installed = new PackInstaller(client).Install(source, root);
        check(!installed.Ok, "SR-12: reparse point in source is rejected, not followed");
        check(!Directory.Exists(Path.Combine(Path.GetFullPath(root), "link-pack")), "SR-12: rejected reparse pack leaves no target");
        check(!Directory.EnumerateFiles(root, "secret.txt", SearchOption.AllDirectories).Any(), "SR-12: nothing outside source was copied through the junction");
    }

    private static void ConcurrentInstallHasOneWinner(string baseDir, Action<bool, string> check)
    {
        var source = MakeSource(baseDir, "race-pack", "race-body");
        var root = Path.Combine(baseDir, "root-race");
        using var client = CoreNative.CreateForTest(_ => "{\"ok\":true,\"exit\":0,\"result\":{}}");
        var installer = new PackInstaller(client);
        var gate = new ManualResetEventSlim(false);
        var results = new CoreResponse[2];
        var threads = new List<Thread>();
        for (var i = 0; i < 2; i++)
        {
            var slot = i;
            threads.Add(new Thread(() => { gate.Wait(); results[slot] = installer.Install(source, root); }) { IsBackground = true });
        }
        foreach (var t in threads) t.Start();
        gate.Set();
        foreach (var t in threads) t.Join(30000);
        check(results.Count(r => r is { Ok: true }) == 1, "SR-12: concurrent installs of the same id have exactly one winner");
        check(results.Count(r => r is { Ok: false } && r.Error?.Code == "NF-E-003") == 1, "SR-12: the concurrent loser is rejected as already exists");
        var target = Path.Combine(Path.GetFullPath(root), "race-pack");
        check(Directory.Exists(target) && File.ReadAllText(Path.Combine(target, "data.txt")) == "race-body", "SR-12: atomic move leaves one complete target");
        var leftovers = Directory.GetDirectories(root).Where(d => Path.GetFileName(d).StartsWith(".nf-pack-install-")).ToArray();
        check(leftovers.Length == 0, "SR-12: concurrent install cleans the loser staging directory");
    }
}
