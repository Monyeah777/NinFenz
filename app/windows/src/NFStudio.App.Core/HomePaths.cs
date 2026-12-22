using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>数据根解析（v1 契约）：默认 %LOCALAPPDATA%\NFStudio；--data-root / NFSTUDIO_HOME / portable 可覆盖。</summary>
public static class HomePaths
{
    public const string LayoutSchema = "nfstudio-data-root/1";

    public sealed record DataRoot(string Root, string Source);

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
        var tmp = layout + ".tmp";
        AtomicFile.WriteAllText(tmp, JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true }));
        File.Move(tmp, layout, true);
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
                if (rel.StartsWith("logs" + Path.DirectorySeparatorChar) || rel.StartsWith("cache" + Path.DirectorySeparatorChar)) continue;
                var dst = Path.Combine(root, "legacy-migrated", rel);
                if (File.Exists(dst)) continue;
                Directory.CreateDirectory(Path.GetDirectoryName(dst)!);
                File.Copy(src, dst);
                n++;
            }
            AtomicFile.WriteAllText(marker, DateTimeOffset.UtcNow.ToString("O") + "\n" + legacy + "\n" + n + "\n");
            EnsureLayout(root, legacy);
            File.AppendAllText(Path.Combine(root, "logs", "migration.ndjson"),
                JsonSerializer.Serialize(new { at = DateTimeOffset.UtcNow.ToString("O"), from = legacy, files = n }) + "\n");
            return n > 0 ? $"已把旧数据根\n{legacy}\n迁移到\n{root}\n（{n} 个文件；旧目录保留未删）" : null;
        }
        catch (Exception ex)
        {
            return "旧数据根迁移失败（原目录未改）：" + ex.Message;
        }
    }

    // ---------------- v1 数据根锁 / 保留期清理 ----------------
    public static bool AcquireLock(string root)
    {
        try
        {
            Directory.CreateDirectory(root);
            var path = Path.Combine(root, ".instance.lock");
            if (File.Exists(path))
            {
                try
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(path));
                    if (doc.RootElement.TryGetProperty("pid", out var pe) && pe.TryGetInt32(out var pid) && pid != Environment.ProcessId)
                    {
                        try { using var p = System.Diagnostics.Process.GetProcessById(pid); if (!p.HasExited) return false; }
                        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
                    }
                }
                catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            }
            var lockDoc = new Dictionary<string, object?>
            {
                ["pid"] = Environment.ProcessId, ["boot"] = StartupDiag.BootId,
                ["started_at"] = DateTimeOffset.UtcNow.ToString("O"), ["heartbeat"] = DateTimeOffset.UtcNow.ToString("O")
            };
            var tmp = path + ".tmp";
            AtomicFile.WriteAllText(tmp, JsonSerializer.Serialize(lockDoc));
            File.Move(tmp, path, true);
            return true;
        }
        catch { return true; }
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
                    if (pred(fi)) { try { fi.Delete(); n++; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        Clean(Path.Combine(root, "tmp"), fi => (now - fi.LastWriteTimeUtc).TotalDays > 7);
        Clean(Path.Combine(root, "backups"), fi => (now - fi.LastWriteTimeUtc).TotalDays > 30);
        Clean(Path.Combine(root, "logs"), fi => fi.Name.StartsWith("startup-") && (now - fi.LastWriteTimeUtc).TotalDays > 30);
        try
        {
            var crashes = Path.Combine(root, "crashes");
            if (Directory.Exists(crashes))
                foreach (var fi in new DirectoryInfo(crashes).EnumerateFiles("crash-*.json")
                    .OrderByDescending(f => f.LastWriteTimeUtc).Skip(20))
                    { try { fi.Delete(); n++; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        return n;
    }
}
