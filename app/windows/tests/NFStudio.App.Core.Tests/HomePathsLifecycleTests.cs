using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>coverage-gaps：HomePaths v1 数据根生命周期——迁移标记写入、实例锁持有所/心跳/释放、保留期维护的真实文件边界。</summary>
internal static class HomePathsLifecycleTests
{
    public static void Run(Action<bool, string> check)
    {
        try { EnsureLayoutMigration(check); } catch (Exception ex) { check(false, "home.lifecycle EnsureLayout crashed: " + ex.Message); }
        try { InstanceLockLifecycle(check); } catch (Exception ex) { check(false, "home.lifecycle instance lock crashed: " + ex.Message); }
        try { MaintenanceRetention(check); } catch (Exception ex) { check(false, "home.lifecycle maintenance crashed: " + ex.Message); }
    }

    private static void EnsureLayoutMigration(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("home-lifecycle-layout");
        try
        {
            var legacy = Path.Combine(home, "legacy-root");
            var root = Path.Combine(home, "fresh-root");
            Directory.CreateDirectory(legacy);
            HomePaths.EnsureLayout(root, legacy);
            var layout = Path.Combine(root, "layout.json");
            check(File.Exists(layout), "home.lifecycle EnsureLayout writes layout.json");
            if (File.Exists(layout))
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(layout));
                var r = doc.RootElement;
                check(r.GetProperty("schema").GetString() == HomePaths.LayoutSchema && r.GetProperty("created_by").GetString() == "NFStudio.App", "home.lifecycle layout schema/created_by");
                check(r.GetProperty("migrated_from").GetString() == legacy, "home.lifecycle EnsureLayout records migrated_from when legacy root differs");
            }
            foreach (var sub in new[] { "state", "data", "cache", "logs", "crashes", "backups", "tmp", "diagnostics" })
                check(Directory.Exists(Path.Combine(root, sub)), "home.lifecycle EnsureLayout creates " + sub);
            var first = File.ReadAllText(layout);
            HomePaths.EnsureLayout(root);
            check(File.ReadAllText(layout) == first, "home.lifecycle EnsureLayout is idempotent when layout already exists");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void InstanceLockLifecycle(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("home-lifecycle-lock");
        try
        {
            var emptyRoot = Path.Combine(home, "no-lock");
            Directory.CreateDirectory(emptyRoot);
            HomePaths.HeartbeatLock(emptyRoot);
            HomePaths.ReleaseLock(emptyRoot);
            check(!File.Exists(Path.Combine(emptyRoot, ".instance.lock")), "home.lifecycle missing lock heartbeat/release are no-ops");

            var root = Path.Combine(home, "lockroot");
            var lockPath = Path.Combine(root, ".instance.lock");
            Process? holder = null;
            try
            {
                var ping = Path.Combine(Environment.SystemDirectory, "ping.exe");
                holder = Process.Start(new ProcessStartInfo(ping, "-n 30 127.0.0.1")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                }) ?? throw new InvalidOperationException("cannot start ping holder");
                Directory.CreateDirectory(root);
                var heldDoc = new JsonObject
                {
                    ["pid"] = holder.Id,
                    ["boot"] = "other-boot",
                    ["process_started_at"] = holder.StartTime.ToUniversalTime().ToString("O"),
                    ["started_at"] = DateTimeOffset.UtcNow.AddMinutes(-1).ToString("O"),
                    ["heartbeat"] = DateTimeOffset.UtcNow.AddMinutes(-1).ToString("O"),
                };
                var heldText = heldDoc.ToJsonString();
                File.WriteAllText(lockPath, heldText);
                check(!HomePaths.AcquireLock(root), "home.lifecycle live other pid holds the instance lock");
                check(File.Exists(lockPath) && File.ReadAllText(lockPath) == heldText, "home.lifecycle failed acquire leaves the live owner's lock bytes untouched");
                try { holder.Kill(entireProcessTree: true); } catch { }
                holder.WaitForExit(5000);
                holder = null;
                check(HomePaths.AcquireLock(root), "home.lifecycle dead pid lock is reclaimed");
            }
            finally
            {
                if (holder is not null)
                {
                    try { if (!holder.HasExited) holder.Kill(entireProcessTree: true); } catch { }
                    try { holder.WaitForExit(3000); } catch { }
                    holder.Dispose();
                }
            }
            check(File.Exists(lockPath), "home.lifecycle AcquireLock creates instance lock file");
            string boot = "", startedAt = "", processStarted = "";
            using (var doc = JsonDocument.Parse(File.ReadAllText(lockPath)))
            {
                var r = doc.RootElement;
                check(r.GetProperty("pid").GetInt32() == Environment.ProcessId, "home.lifecycle reacquired lock records current pid");
                boot = r.GetProperty("boot").GetString() ?? "";
                startedAt = r.GetProperty("started_at").GetString() ?? "";
                processStarted = r.GetProperty("process_started_at").GetString() ?? "";
                check(boot.Length > 0 && startedAt.Length > 0 && processStarted.Length > 0, "home.lifecycle lock records boot/start/heartbeat stamps");
            }
            var beforeHeartbeat = File.ReadAllText(lockPath);
            Thread.Sleep(40);
            HomePaths.HeartbeatLock(root);
            using (var doc = JsonDocument.Parse(File.ReadAllText(lockPath)))
            {
                var r = doc.RootElement;
                check(r.GetProperty("pid").GetInt32() == Environment.ProcessId && r.GetProperty("boot").GetString() == boot, "home.lifecycle HeartbeatLock keeps pid/boot");
                check(r.GetProperty("started_at").GetString() == startedAt, "home.lifecycle HeartbeatLock preserves original started_at");
                var heartbeat = r.GetProperty("heartbeat").GetString() ?? "";
                using var oldDoc = JsonDocument.Parse(beforeHeartbeat);
                var oldHeartbeat = oldDoc.RootElement.GetProperty("heartbeat").GetString() ?? "";
                check(heartbeat != oldHeartbeat && DateTimeOffset.Parse(heartbeat) >= DateTimeOffset.Parse(oldHeartbeat), "home.lifecycle HeartbeatLock advances heartbeat");
            }
            HomePaths.ReleaseLock(root);
            check(!File.Exists(lockPath), "home.lifecycle ReleaseLock removes own lock");

            // 别的 pid 的锁：心跳与释放都不能改写/删除。
            var foreign = "{\"pid\":2147483647,\"started_at\":\"keep\",\"heartbeat\":\"old\"}";
            File.WriteAllText(lockPath, foreign);
            HomePaths.HeartbeatLock(root);
            check(File.ReadAllText(lockPath) == foreign, "home.lifecycle HeartbeatLock ignores another pid's lock");
            HomePaths.ReleaseLock(root);
            check(File.Exists(lockPath) && File.ReadAllText(lockPath) == foreign, "home.lifecycle ReleaseLock ignores another pid's lock");

            // 损坏锁：写出窗口内（mtime < 2min）按仍持有 fail-closed；超过宽限期才回收。
            File.WriteAllText(lockPath, "{bad");
            File.SetLastWriteTimeUtc(lockPath, DateTime.UtcNow);
            check(!HomePaths.AcquireLock(root) && File.Exists(lockPath), "home.lifecycle fresh corrupt lock fails closed and is preserved");
            File.SetLastWriteTimeUtc(lockPath, DateTime.UtcNow.AddMinutes(-3));
            check(HomePaths.AcquireLock(root), "home.lifecycle old corrupt lock is reclaimed after grace period");
            HomePaths.ReleaseLock(root);
            check(!File.Exists(lockPath), "home.lifecycle reclaimed lock can be released");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void MaintenanceRetention(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("home-lifecycle-maint");
        try
        {
            var root = Path.Combine(home, "root");
            Directory.CreateDirectory(root);
            var now = DateTime.UtcNow;
            string MakeFile(string relative, DateTime mtime, string body = "x")
            {
                var path = Path.Combine(root, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(path) ?? root);
                File.WriteAllText(path, body);
                File.SetLastWriteTimeUtc(path, mtime);
                return path;
            }

            var tmpOld = MakeFile(Path.Combine("tmp", "old.tmp"), now.AddDays(-8));
            var tmpDeep = MakeFile(Path.Combine("tmp", "nested", "deep.tmp"), now.AddDays(-9));
            var tmpFresh = MakeFile(Path.Combine("tmp", "fresh.tmp"), now.AddDays(-6));
            var portableOld = MakeFile(Path.Combine("backups", "portable", "auto-old.zip"), now.AddDays(-31));
            var portableFresh = MakeFile(Path.Combine("backups", "portable", "auto-fresh.zip"), now.AddDays(-29));
            var userBackup = MakeFile(Path.Combine("backups", "user-manual.zip"), now.AddDays(-100));
            var logOld = MakeFile(Path.Combine("logs", "startup-old.log"), now.AddDays(-31));
            var logDeep = MakeFile(Path.Combine("logs", "nested", "startup-deep.log"), now.AddDays(-40));
            var logFresh = MakeFile(Path.Combine("logs", "startup-fresh.log"), now.AddDays(-29));
            var otherLog = MakeFile(Path.Combine("logs", "other.log"), now.AddDays(-40));
            for (var i = 0; i < 25; i++)
                MakeFile(Path.Combine("crashes", $"crash-{i:00}.json"), now.AddMinutes(-i));
            var nonCrash = MakeFile(Path.Combine("crashes", "notes.json"), now.AddDays(-100));
            MakeFile(Path.Combine("restore-old", "leftover.txt"), now.AddDays(-40));
            Directory.SetLastWriteTimeUtc(Path.Combine(root, "restore-old"), now.AddDays(-40));
            MakeFile(Path.Combine("restore-new", "kept.txt"), now.AddDays(-40));
            Directory.SetLastWriteTimeUtc(Path.Combine(root, "restore-new"), now.AddDays(-10));
            MakeFile(Path.Combine("backups", "restore-old2", "leftover.txt"), now.AddDays(-40));
            Directory.SetLastWriteTimeUtc(Path.Combine(root, "backups", "restore-old2"), now.AddDays(-40));

            var removed = HomePaths.RunMaintenance(root);
            check(removed == 12, "home.lifecycle RunMaintenance removes exactly the retained-age set (got " + removed + ")");
            check(!File.Exists(tmpOld) && !File.Exists(tmpDeep) && File.Exists(tmpFresh), "home.lifecycle tmp recursively >7d removed, newer kept");
            check(!File.Exists(portableOld) && File.Exists(portableFresh), "home.lifecycle portable backups >30d removed");
            check(File.Exists(userBackup), "home.lifecycle user backups are never auto-deleted");
            check(!File.Exists(logOld) && !File.Exists(logDeep) && File.Exists(logFresh) && File.Exists(otherLog), "home.lifecycle only old startup-* logs removed recursively");
            check(File.Exists(nonCrash), "home.lifecycle non crash-*.json files are not counted");
            for (var i = 0; i < 25; i++)
            {
                var kept = i < 20;
                check(File.Exists(Path.Combine(root, "crashes", $"crash-{i:00}.json")) == kept, "home.lifecycle crashes keep newest 20 (index " + i + ")");
            }
            check(!Directory.Exists(Path.Combine(root, "restore-old")) && Directory.Exists(Path.Combine(root, "restore-new")), "home.lifecycle root restore-* dirs >30d removed, newer kept");
            check(!Directory.Exists(Path.Combine(root, "backups", "restore-old2")), "home.lifecycle backups/restore-* dirs >30d removed");
            check(HomePaths.RunMaintenance(root) == 0, "home.lifecycle RunMaintenance is idempotent on second pass");
            check(HomePaths.RunMaintenance(Path.Combine(home, "missing-root")) == 0, "home.lifecycle RunMaintenance missing root is a no-op");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}
