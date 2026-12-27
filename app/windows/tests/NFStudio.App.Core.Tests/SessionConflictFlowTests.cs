using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>session-conflict-ui 的行为面：Save 冲突后保留本地快照；重新载入采用磁盘，保留本地才显式覆盖。</summary>
internal static class SessionConflictFlowTests
{
    public static void Run(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-session-flow-" + Guid.NewGuid().ToString("N"));
        Variable(home => RunInHome(check, home), baseDir);
    }

    private static void Variable(Action<string> body, string baseDir)
    {
        Directory.CreateDirectory(baseDir);
        try { body(Path.Combine(baseDir, "home")); }
        finally { try { Directory.Delete(baseDir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "session_flow_test_cleanup"); } }
    }

    private static void RunInHome(Action<bool, string> check, string home)
    {
        Directory.CreateDirectory(home);
        var a = new WorkbenchSessionStore(home);
        var b = new WorkbenchSessionStore(home);
        var flowA = new WorkbenchSessionConflictFlow(a);
        var flowB = new WorkbenchSessionConflictFlow(b);
        var sa = new WorkbenchSession { DocumentId = "doc-a", LastRunDir = "runs/a" };
        var sb = new WorkbenchSession { DocumentId = "doc-b", LastRunDir = "runs/b" };

        check(flowA.TrySave(sa), "session flow: first writer saves");
        var afterA = File.ReadAllText(a.Path);
        check(!flowB.TrySave(sb), "session flow: stale second window gets conflict (not silent overwrite)");
        check(flowB.HasConflict && ReferenceEquals(flowB.PendingLocal, sb), "session flow: conflict exposes pending local snapshot");
        check(File.ReadAllText(a.Path) == afterA, "session flow: conflicted save zero write");
        var sb2 = new WorkbenchSession { DocumentId = "doc-b2", LastRunDir = "runs/b2" };
        check(!flowB.TrySave(sb2) && ReferenceEquals(flowB.PendingLocal, sb2), "session flow: further local edits stay pending while conflict unresolved");
        check(File.ReadAllText(a.Path) == afterA, "session flow: still zero write while waiting for user choice");

        var reloaded = flowB.Reload();
        check(reloaded.DocumentId == "doc-a" && !flowB.HasConflict && flowB.PendingLocal is null,
            "session flow: reload adopts disk session and clears pending local snapshot");
        check(flowB.TrySave(sb2), "session flow: after reload the refreshed writer saves");
        check(File.ReadAllText(a.Path).Contains("doc-b2", StringComparison.Ordinal), "session flow: reload then save commits local state");
        check(!flowA.TrySave(sa), "session flow: other window now sees the conflict");
        check(flowA.HasConflict && ReferenceEquals(flowA.PendingLocal, sa), "session flow: conflicted window kept its local snapshot");

        var flowC = new WorkbenchSessionConflictFlow(new WorkbenchSessionStore(home));
        var sc = new WorkbenchSession { DocumentId = "doc-c", LastRunDir = "runs/c" };
        check(flowC.TrySave(sc), "session flow: fresh store saves on current baseline");
        check(flowA.KeepLocal(), "session flow: keep-local explicitly overwrites disk after user choice");
        check(!flowA.HasConflict && flowA.PendingLocal is null, "session flow: keep-local clears conflict");
        check(File.ReadAllText(a.Path).Contains("doc-a", StringComparison.Ordinal), "session flow: keep-local wrote local snapshot");
        var sd = new WorkbenchSession { DocumentId = "doc-d" };
        check(!flowC.TrySave(sd), "session flow: another window cannot silently overwrite kept-local session");
        check(File.ReadAllText(a.Path).Contains("doc-a", StringComparison.Ordinal), "session flow: kept-local session intact after rejected writer");
        var fresh = new WorkbenchSessionConflictFlow(new WorkbenchSessionStore(home));
        check(!fresh.KeepLocal(), "session flow: keep-local without a pending conflict never blind-writes");
        check(File.Exists(b.ConflictLogPath), "session flow: conflict log recorded by store");
    }
}
