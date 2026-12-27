namespace NFStudio.App.Core.Tests;

/// <summary>
/// transaction-boundary：两个 WorkbenchSessionStore 实例共享同一 Home（两个窗口/两个 service 实例）。
/// A 先保存 → B 用旧基线保存必须冲突返回 false、磁盘保持 A 的内容、冲突写入 logs 日志；
/// B Load 刷新基线后才能再写。会话锁忙时同样 fail-closed（返回 false 且零写）。
/// </summary>
internal static class TransactionBoundaryTests
{
    public static void Run(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-txn-boundary-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(baseDir);
        try
        {
            var home = Path.Combine(baseDir, "home");
            Directory.CreateDirectory(home);
            var a = new WorkbenchSessionStore(home);
            var b = new WorkbenchSessionStore(home);
            var sa = new WorkbenchSession
            {
                DocumentId = "doc-a",
                LastRunDir = "runs/a",
                Rollback = { new AdeRollbackEntry("block", "before-a", "b1", null, null, "- a") }
            };
            var sb = new WorkbenchSession { DocumentId = "doc-b", LastRunDir = "runs/b" };

            check(a.Save(sa), "txn: first shared-Home session store saves");
            var afterA = File.ReadAllText(a.Path);
            check(!b.Save(sb), "txn: stale second store cannot silently overwrite shared workbench session");
            check(File.ReadAllText(a.Path) == afterA, "txn: rejected stale session writer leaves bytes unchanged");
            check(b.Load().DocumentId == "doc-a", "txn: reload refreshes the second store baseline");
            check(b.Save(sb), "txn: reloaded store saves its own session");
            check(!a.Save(sa), "txn: old reader is stale after another writer's save");
            check(File.ReadAllText(b.Path).Contains("doc-b"), "txn: stale save leaves the committed session intact");
            check(a.Load().DocumentId == "doc-b", "txn: reloaded old reader sees the explicit second save");
            check(File.Exists(b.ConflictLogPath) && File.ReadAllText(b.ConflictLogPath).Contains("stale-writer"),
                "txn: session conflict is recorded (not swallowed)");

            // 会话锁被另一句柄独占 → Save 不得盲写（等 2s 后返回 false + lock-busy 记录）。
            var c = new WorkbenchSessionStore(home);
            using (var held = new FileStream(c.Path + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
            {
                check(!c.Save(new WorkbenchSession { DocumentId = "doc-c" }),
                    "txn: busy session guard fails closed");
            }
            check(File.ReadAllText(c.Path).Contains("doc-b"), "txn: busy guard wrote nothing");
            check(File.ReadAllText(a.ConflictLogPath).Contains("lock-busy"), "txn: busy session conflict is recorded");
            c.Load();
            check(c.Save(new WorkbenchSession { DocumentId = "doc-c" }), "txn: save succeeds once session guard is free");

            // 坏文件回退与回滚栈上限旧语义保持（Program 里已有，但新 CAS 不得改变它们）。
            File.WriteAllText(a.Path, "{bad");
            var recovered = new WorkbenchSessionStore(home).Load();
            check(recovered.DocumentId is null && recovered.Rollback.Count == 0, "txn: corrupt session still falls back empty");
            var capped = new WorkbenchSessionStore(home);
            var many = new WorkbenchSession();
            for (var i = 0; i < 30; i++)
                many.Rollback.Add(new AdeRollbackEntry("block", "b" + i, "b_" + i, null, null, ""));
            check(capped.Save(many) && capped.Load().Rollback.Count == WorkbenchSessionStore.MaxRollback,
                "txn: rollback cap preserved with CAS save");
        }
        finally
        {
            try { Directory.Delete(baseDir, true); } catch { }
        }
    }
}
