using System.IO.Compression;
using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>启动时间线/崩溃/启动标记（本地 NDJSON，不联网；v1 启动链）。</summary>
public static class StartupDiag
{
    private static readonly object Gate = new();
    private static readonly List<string> _events = new();
    private static string _root = "";

    public static string BootId { get; } = Guid.NewGuid().ToString("N")[..12];
    public static string RunId => BootId;
    public static string Root => _root;
    public static IReadOnlyList<string> Events => _events;

    public static void Init(string root)
    {
        _root = root;
        try { Directory.CreateDirectory(Path.Combine(root, "logs")); Directory.CreateDirectory(Path.Combine(root, "crashes")); Directory.CreateDirectory(Path.Combine(root, "state")); } catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.Init: " + ex.Message); }
    }

    /// <summary>启动里程碑：内存 + logs/startup-<date>.ndjson（追加，超 5MB 轮转一份）。</summary>
    public static void Mark(string stage, Dictionary<string, object?>? extra = null)
    {
        try
        {
            var doc = new Dictionary<string, object?>
            {
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["boot"] = BootId, ["run"] = BootId, ["stage"] = stage
            };
            if (extra is not null) foreach (var kv in extra) doc[kv.Key] = kv.Value;
            var line = JsonSerializer.Serialize(doc) + "\n";
            lock (Gate)
            {
                _events.Add(line.Trim());
                if (_root.Length == 0) return;
                Directory.CreateDirectory(Path.Combine(_root, "logs"));
                var path = Path.Combine(_root, "logs", "startup-" + DateTime.UtcNow.ToString("yyyyMMdd") + ".ndjson");
                if (File.Exists(path) && new FileInfo(path).Length > 5 * 1024 * 1024)
                    File.Move(path, path + ".1", true);
                File.AppendAllText(path, line);
            }
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.Mark: " + ex.Message); }
    }

    public static string? WriteCrash(Exception ex, string phase = "unknown")
    {
        try
        {
            var dir = Path.Combine(_root.Length > 0 ? _root : Path.GetTempPath(), "crashes");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "crash-" + DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + BootId + ".json");
            var doc = new Dictionary<string, object?>
            {
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["boot"] = BootId, ["phase"] = phase,
                ["type"] = ex.GetType().FullName, ["message"] = SecurityService.RedactText(ex.Message), ["stack"] = SecurityService.RedactText(ex.ToString())
            };
            AtomicFile.WriteAllText(path, JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true }));
            foreach (var old in Directory.EnumerateFiles(dir, "crash-*.json").OrderByDescending(File.GetLastWriteTimeUtc).Skip(20)) { try { File.Delete(old); } catch (Exception e) { System.Diagnostics.Debug.WriteLine("StartupDiag rotate: " + e.Message); } }
            return path;
        }
        catch { return null; }
    }

    /// <summary>I-01：导出脱敏诊断包（zip）：启动 JSONL、崩溃、启动标记 + manifest；不联网，不带走密钥/邮箱/手机。</summary>
    public static string? ExportBundle(string zipPath)
    {
        try
        {
            if (_root.Length == 0) return null;
            var full = Path.GetFullPath(zipPath);
            Directory.CreateDirectory(Path.GetDirectoryName(full).Require());
            var sources = new List<(string Name, string Path)>();
            foreach (var sub in new[] { "logs", "crashes", "state" })
            {
                var d = Path.Combine(_root, sub);
                if (!Directory.Exists(d)) continue;
                foreach (var f in Directory.EnumerateFiles(d).OrderBy(x => x, StringComparer.Ordinal).Take(200))
                    sources.Add((sub + "/" + Path.GetFileName(f), f));
            }
            using var stream = new FileStream(full, FileMode.Create, FileAccess.Write, FileShare.Read);
            using var zip = new ZipArchive(stream, ZipArchiveMode.Create);
            WriteZipText(zip, "manifest.json", JsonSerializer.Serialize(new Dictionary<string, object?>
            {
                ["schema"] = "nf-diagnostics-bundle/1", ["boot"] = BootId, ["run"] = BootId,
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["files"] = sources.Count
            }, new JsonSerializerOptions { WriteIndented = true }));
            foreach (var (name, file) in sources)
                WriteZipText(zip, name, SecurityService.RedactText(File.ReadAllText(file)));
            return full;
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.ExportBundle: " + ex.Message); return null; }
    }

    private static void WriteZipText(ZipArchive zip, string name, string text)
    {
        var entry = zip.CreateEntry(name, CompressionLevel.Optimal);
        using var w = new StreamWriter(entry.Open(), new System.Text.UTF8Encoding(false));
        w.Write(text);
    }

    private sealed class BootMark { public string boot { get; set; } = ""; public string at { get; set; } = ""; public bool completed { get; set; } }

    /// <summary>启动标记：只统计「未完成启动」（上次没走到 ready）在 10 分钟内的次数；≥2 → 本次算 Recovery。</summary>
    public static bool BeginBoot()
    {
        try
        {
            Directory.CreateDirectory(Path.Combine(_root, "state"));
            var path = Path.Combine(_root, "state", "boot-marks.json");
            var now = DateTimeOffset.UtcNow;
            var marks = new List<BootMark>();
            if (File.Exists(path))
            {
                try { marks = JsonSerializer.Deserialize<List<BootMark>>(File.ReadAllText(path)) ?? new(); }
                catch (Exception corrupt) { marks = new(); StartupDiag.Mark("boot_marks_corrupt", new() { ["error"] = corrupt.GetType().Name }); }
            }
            var recent = marks.Where(m => !m.completed && DateTimeOffset.TryParse(m.at, out var t) && now - t <= TimeSpan.FromMinutes(10)).ToList();
            var recovery = recent.Count >= 2;
            marks = marks.Where(m => DateTimeOffset.TryParse(m.at, out var t) && now - t <= TimeSpan.FromDays(1)).ToList();
            marks.Add(new BootMark { boot = BootId, at = now.ToString("O"), completed = false });
            AtomicFile.WriteAllText(path, JsonSerializer.Serialize(marks));
            return recovery;
        }
        catch (Exception ex)
        {
            // SR-24：恢复模式检测失效要留痕，不再静默返回 false。
            try { Mark("boot_mark_failed", new() { ["error"] = ex.GetType().Name }); } catch (Exception nested) { WriteCrash(nested, "boot_mark_failed"); }
            return false;
        }
    }

    /// <summary>走到 ready 才算完成启动（崩溃/核心失败会使它保持 incomplete → 计入下次 Recovery 判定）。</summary>
    public static void CompleteBoot()
    {
        try
        {
            var path = Path.Combine(_root, "state", "boot-marks.json");
            if (!File.Exists(path)) return;
            var marks = JsonSerializer.Deserialize<List<BootMark>>(File.ReadAllText(path)) ?? new();
            foreach (var m in marks) if (m.boot == BootId) m.completed = true;
            AtomicFile.WriteAllText(path, JsonSerializer.Serialize(marks));
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.CompleteBoot: " + ex.Message); }
    }
}
