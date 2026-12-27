using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>数据根解析（v1 契约）：默认 %LOCALAPPDATA%\NFStudio；--data-root / NFSTUDIO_HOME / portable 可覆盖。</summary>
public static class HomePaths
{
    public const string LayoutSchema = "nfstudio-data-root/1";

    public sealed record DataRoot(string Root, string Source);

    /// <summary>SR-19：DataHome 发生静默回退时记录原因，由 App 显示在启动横幅（不再无声换根）。</summary>
    public static string? FallbackNotice { get; private set; }

    /// <summary>纯解析：不建目录、不写探针。</summary>
    public static DataRoot Resolve()
    {
        var args = Environment.GetCommandLineArgs();
        for (var i = 0; i < args.Length - 1; i++)
            if (args[i] == "--data-root" && !string.IsNullOrWhiteSpace(args[i + 1]))
                return new(Path.GetFullPath(args[i + 1]), "arg");
        var env = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        if (!string.IsNullOrWhiteSpace(env)) return new(Path.GetFullPath(env), "env");
        if (File.Exists(Path.Combine(AppContext.BaseDirectory, "NFSTUDIO.portable")))
            return new(Path.Combine(AppContext.BaseDirectory, "NFStudioData"), "portable");
        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrWhiteSpace(local)) return new(Path.Combine(local, "NFStudio"), "localappdata");
        return new(Path.Combine(AppContext.BaseDirectory, "NFStudioData"), "appdir");
    }

    public static string DataHome()
    {
        var r = Resolve();
        try
        {
            Directory.CreateDirectory(r.Root);
            EnsureLayout(r.Root);
            return r.Root;
        }
        catch (Exception) when (r.Source is "localappdata" or "portable" or "appdir")
        {
            // 受限环境（ACL/沙箱/只读盘）：退回程序旁的 portable 数据根（计划 §6 兜底）。
            var fallback = Path.Combine(AppContext.BaseDirectory, "NFStudioData");
            if (Path.GetFullPath(fallback) != Path.GetFullPath(r.Root))
            {
                Directory.CreateDirectory(fallback);
                EnsureLayout(fallback);
                FallbackNotice = CoreUxText.Get("UxCode_CoreB_HomePaths_001") + r.Root + CoreUxText.Get("UxCode_CoreB_HomePaths_002") + fallback + CoreUxText.Get("UxCode_CoreB_HomePaths_003");
                try { StartupDiag.Mark("data_home_fallback", new() { ["from"] = r.Root, ["to"] = fallback }); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
                return fallback;
            }
            throw;
        }
    }

    public static string LegacyDataHome()
    {
        var profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        return string.IsNullOrWhiteSpace(profile) ? "" : Path.Combine(profile, "NFStudio");
    }

    /// <summary>幂等建立目录布局 + layout.json。layout.json 是数据根 schema/迁移信息。</summary>
    public static void EnsureLayout(string root, string? migratedFrom = null)
    {
        foreach (var sub in new[] { "state", "data", "cache", "logs", "crashes", "backups", "tmp", "diagnostics" })
            Directory.CreateDirectory(Path.Combine(root, sub));
        var layout = Path.Combine(root, "layout.json");
        if (File.Exists(layout) && migratedFrom is null) return;
        var doc = new Dictionary<string, object?>
        {
            ["schema"] = LayoutSchema,
            ["created_by"] = "NFStudio.App",
            ["created_at"] = DateTimeOffset.UtcNow.ToString("O")
        };
        var legacy = migratedFrom ?? (File.Exists(layout) ? null : LegacyDataHome());
        if (!string.IsNullOrWhiteSpace(legacy) && Directory.Exists(legacy) && Path.GetFullPath(legacy) != Path.GetFullPath(root))
            doc["migrated_from"] = legacy;
        AtomicFile.WriteAllText(layout, JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true }));
    }

    /// <summary>一次性旧根迁移：%USERPROFILE%\NFStudio → 新根，复制不删除旧根；幂等（marker）。</summary>
    public static string? MigrateLegacyIfNeeded(string root)
    {
        var legacy = LegacyDataHome();
        if (string.IsNullOrWhiteSpace(legacy) || !Directory.Exists(legacy)) return null;
        if (string.Equals(Path.GetFullPath(legacy), Path.GetFullPath(root), StringComparison.OrdinalIgnoreCase)) return null;
        var marker = Path.Combine(root, "state", "legacy-migrated.txt");
        if (File.Exists(marker)) return null;
        Directory.CreateDirectory(Path.Combine(root, "state"));
        try
        {
            var n = 0;
            foreach (var src in Directory.EnumerateFiles(legacy, "*", SearchOption.AllDirectories))
            {
                var rel = Path.GetRelativePath(legacy, src);
                if (IsMigrateExcluded(rel)) continue;
                var dst = Path.Combine(root, "legacy-migrated", rel);
                if (File.Exists(dst)) continue;
                Directory.CreateDirectory(Path.GetDirectoryName(dst).Require());
                // SR-19：先复制到唯一 .part 再改名——中途失败不留下被下次跳过的不完整文件。
                var part = dst + ".part-" + Guid.NewGuid().ToString("N");
                try
                {
                    File.Copy(src, part, false);
                    File.Move(part, dst, false);
                }
                finally
                {
                    try { if (File.Exists(part)) File.Delete(part); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
                }
                n++;
            }
            AtomicFile.WriteAllText(marker, DateTimeOffset.UtcNow.ToString("O") + "\n" + legacy + "\n" + n + "\n");
            EnsureLayout(root, legacy);
            File.AppendAllText(Path.Combine(root, "logs", "migration.ndjson"),
                JsonSerializer.Serialize(new { at = DateTimeOffset.UtcNow.ToString("O"), from = legacy, files = n }) + "\n");
            return n > 0 ? CoreUxText.Format("UxCode_CoreB_HomePaths_004", legacy, root, n) : null;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "legacy_migrate_failed");
            return CoreUxText.Get("UxCode_CoreB_HomePaths_005") + ex.Message;
        }
    }

    private static bool IsMigrateExcluded(string rel)
    {
        var sep = Path.DirectorySeparatorChar;
        return rel.StartsWith("logs" + sep) || rel.StartsWith("cache" + sep) || rel.StartsWith("tmp" + sep)
            || rel.StartsWith("backups" + sep) || rel.StartsWith("crashes" + sep)
            || rel.StartsWith("iade" + sep + "keys" + sep)
            || string.Equals(rel, ".instance.lock", StringComparison.OrdinalIgnoreCase)
            || rel.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase);
    }

    // ---------------- v1 数据根锁 / 保留期清理 ----------------
    public static bool AcquireLock(string root)
    {
        var path = Path.Combine(root, ".instance.lock");
        try
        {
            Directory.CreateDirectory(root);
            // SR-18：CreateNew 是原子的“不存在才创建”——两个同时启动只有一个能拿到锁。
            for (var attempt = 0; attempt < 3; attempt++)
            {
                var lockDoc = new Dictionary<string, object?>
                {
                    ["pid"] = Environment.ProcessId, ["boot"] = StartupDiag.BootId,
                    ["process_started_at"] = ProcessStartStamp(Environment.ProcessId),
                    ["started_at"] = DateTimeOffset.UtcNow.ToString("O"), ["heartbeat"] = DateTimeOffset.UtcNow.ToString("O")
                };
                try
                {
                    using (var fs = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        var bytes = System.Text.Encoding.UTF8.GetBytes(JsonSerializer.Serialize(lockDoc));
                        fs.Write(bytes, 0, bytes.Length);
                        fs.Flush(true);
                    }
                    return true;
                }
                catch (IOException) when (File.Exists(path))
                {
                    if (LockHeldByOtherProcess(path)) return false;
                    // 锁持有者已退出 / PID 被复用（start time 不符）/ 锁损坏且已过宽限期：清理后重试。
                    try { File.Delete(path); }
                    catch (Exception ex) { StartupDiag.WriteCrash(ex, "root_lock_stale_delete_failed"); return false; }
                }
            }
            return false;
        }
        catch (Exception ex)
        {
            // SR-18：不再 fail-open；调用方据此拒绝在无锁状态下写同一个数据根。
            StartupDiag.WriteCrash(ex, "root_lock_acquire_failed");
            return false;
        }
    }

    private static string ProcessStartStamp(int pid)
    {
        try { using var p = System.Diagnostics.Process.GetProcessById(pid); return p.StartTime.ToUniversalTime().ToString("O"); }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); return ""; }
    }

    private static bool LockHeldByOtherProcess(string path)
    {
        try
        {
            var info = new FileInfo(path);
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            if (!doc.RootElement.TryGetProperty("pid", out var pe) || !pe.TryGetInt32(out var pid) || pid == Environment.ProcessId) return false;
            try
            {
                using var p = System.Diagnostics.Process.GetProcessById(pid);
                if (p.HasExited) return false;
                // SR-18：PID 复用防护——PID 存活但启动时间与锁记录不符 → 是无关进程，旧锁过期。
                if (doc.RootElement.TryGetProperty("process_started_at", out var st) && DateTimeOffset.TryParse(st.GetString(), out var recorded))
                {
                    var actual = p.StartTime.ToUniversalTime();
                    if (Math.Abs((actual - recorded.UtcDateTime).TotalSeconds) > 2) return false;
                }
                return true;
            }
            catch (Exception ex)
            {
                // 进程刚退出/无法打开：按未持有处理；其它错误交由上层 fail-closed。
                StartupDiag.WriteCrash(ex, "root_lock_owner_check");
                return false;
            }
        }
        catch (Exception ex)
        {
            // 锁文件写到一半/损坏：心跳 30s，2 分钟内的坏锁按仍持有处理（fail-closed 防双开）。
            StartupDiag.WriteCrash(ex, "root_lock_corrupt");
            try { return DateTime.UtcNow - File.GetLastWriteTimeUtc(path) < TimeSpan.FromMinutes(2); } catch { return true; }
        }
    }

    public static void HeartbeatLock(string root)
    {
        try
        {
            var path = Path.Combine(root, ".instance.lock");
            if (!File.Exists(path)) return;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var pid = doc.RootElement.TryGetProperty("pid", out var pe) && pe.TryGetInt32(out var v) ? v : -1;
            if (pid != Environment.ProcessId) return;
            var lockDoc = new Dictionary<string, object?>
            {
                ["pid"] = pid, ["boot"] = StartupDiag.BootId,
                ["started_at"] = doc.RootElement.TryGetProperty("started_at", out var st) ? st.GetString() : null,
                ["heartbeat"] = DateTimeOffset.UtcNow.ToString("O")
            };
            AtomicFile.WriteAllText(path, JsonSerializer.Serialize(lockDoc));
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    public static void ReleaseLock(string root)
    {
        try
        {
            var path = Path.Combine(root, ".instance.lock");
            if (!File.Exists(path)) return;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            if (doc.RootElement.TryGetProperty("pid", out var pe) && pe.TryGetInt32(out var pid) && pid == Environment.ProcessId)
                File.Delete(path);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    /// <summary>保留期：tmp >7d；crashes 最近 20；backups >30d；logs >30d。返回删除文件数。</summary>
    public static int RunMaintenance(string root)
    {
        var n = 0;
        var now = DateTime.UtcNow;
        void Clean(string dir, Func<FileInfo, bool> pred)
        {
            try
            {
                if (!Directory.Exists(dir)) return;
                foreach (var fi in new DirectoryInfo(dir).EnumerateFiles("*", SearchOption.AllDirectories))
                    if (pred(fi)) { try { fi.Delete(); n++; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "maintenance_delete_failed"); } }
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        Clean(Path.Combine(root, "tmp"), fi => (now - fi.LastWriteTimeUtc).TotalDays > 7);
        // SR-19：用户自己生成的备份 zip 不再被静默清理；只清理 portable 自动备份副本与 restore-* 目录。
        Clean(Path.Combine(root, "backups", "portable"), fi => (now - fi.LastWriteTimeUtc).TotalDays > 30);
        Clean(Path.Combine(root, "logs"), fi => fi.Name.StartsWith("startup-") && (now - fi.LastWriteTimeUtc).TotalDays > 30);
        try
        {
            var crashes = Path.Combine(root, "crashes");
            if (Directory.Exists(crashes))
                foreach (var fi in new DirectoryInfo(crashes).EnumerateFiles("crash-*.json")
                    .OrderByDescending(f => f.LastWriteTimeUtc).Skip(20))
                    { try { fi.Delete(); n++; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "maintenance_delete_failed"); } }
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        // SR-19：备份恢复目录 restore-* 也属于临时产物（zip 旁 / backups 下），超过 30 天清理。
        foreach (var dir in new[] { root, Path.Combine(root, "backups") })
        {
            try
            {
                if (!Directory.Exists(dir)) continue;
                foreach (var di in new DirectoryInfo(dir).EnumerateDirectories("restore-*"))
                    if ((now - di.LastWriteTimeUtc).TotalDays > 30)
                        try { di.Delete(true); n++; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "maintenance_delete_failed"); }
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        return n;
    }
}
