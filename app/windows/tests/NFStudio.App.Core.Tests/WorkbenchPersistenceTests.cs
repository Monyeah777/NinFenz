using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Core.Tests;

/// <summary>SR-24：Workbench 持久化写失败必须返回 false+error，不能吞异常后让调用方报成功。</summary>
internal static class WorkbenchPersistenceTests
{
    public static void Run(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-workbench-persist-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(baseDir);
        try
        {
            var home = Path.Combine(baseDir, "home");
            Directory.CreateDirectory(home);
            var plan = WorkbenchJsonBoundary.BuiltinAgentPlan("goal", "standard", "doc-1", "Title", "body", "plan-1");
            var blocks = new[] { new WorkbenchBlockView("b1", "hello", "paragraph") };

            var saved = WorkbenchPersistence.TrySaveModuleRun(home, "mod-brief", "doc-1", "2026-12-27T00:00:00Z", plan, blocks, out var saveError);
            var snapshotPath = Path.Combine(home, "iade", "module-runs", "mod-brief.json");
            check(saved && saveError.Length == 0 && File.Exists(snapshotPath), "SR-24: successful module-run snapshot write returns true");
            check(File.Exists(snapshotPath) && File.ReadAllText(snapshotPath).Contains("blocks_before"), "SR-24: saved module-run snapshot contains the rollback blocks");

            var blocker = Path.Combine(baseDir, "blocker");
            File.WriteAllText(blocker, "not a directory");
            var failedRun = WorkbenchPersistence.TrySaveModuleRun(blocker, "mod-brief", "doc-1", "2026-12-27T00:00:00Z", plan, blocks, out var runError);
            check(!failedRun && runError.Length > 0, "SR-24: failed module-run snapshot write returns false with an explicit error");

            var assetOk = WorkbenchPersistence.TryWriteLastAsset(home, "manifest-path", out var assetError);
            check(assetOk && assetError.Length == 0 && File.ReadAllText(Path.Combine(home, "last-asset.txt")) == "manifest-path", "SR-24: successful last-asset write returns true");
            var assetFailed = WorkbenchPersistence.TryWriteLastAsset(blocker, "manifest-path", out var assetFailError);
            check(!assetFailed && assetFailError.Length > 0, "SR-24: failed last-asset write returns false with an explicit error");

            var historyOk = WorkbenchPersistence.TryWriteSearchHistory(home, new[] { "alpha", "beta" }, out var historyError);
            check(historyOk && historyError.Length == 0 && File.Exists(Path.Combine(home, "search-history.json")), "SR-24: successful search-history write returns true");
            var historyFailed = WorkbenchPersistence.TryWriteSearchHistory(blocker, new[] { "alpha" }, out var historyFailError);
            check(!historyFailed && historyFailError.Length > 0, "SR-24: failed search-history write returns false with an explicit error");
            var historyDelete = WorkbenchPersistence.TryDeleteSearchHistory(home, out var deleteError);
            check(historyDelete && deleteError.Length == 0 && !File.Exists(Path.Combine(home, "search-history.json")), "SR-24: successful search-history delete returns true and removes the file");
        }
        finally
        {
            try { Directory.Delete(baseDir, true); } catch { }
        }
    }
}
