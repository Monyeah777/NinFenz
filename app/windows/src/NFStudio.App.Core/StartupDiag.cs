using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>启动时间线/崩溃/启动标记（本地 NDJSON，不联网；v1 启动链）。</summary>
public static class StartupDiag
{
    private static readonly object Gate = new();
    private static readonly List<string> _events = new();
    private static string _root = "";

    public static string BootId { get; } = Guid.NewGuid().ToString("N")[..12];
    public static string Root => _root;
    public static IReadOnlyList<string> Events => _events;

    public static void Init(string root)
    {
        _root = root;
        try { Directory.CreateDirectory(Path.Combine(root, "logs")); Directory.CreateDirectory(Path.Combine(root, "crashes")); Directory.CreateDirectory(Path.Combine(root, "state")); } catch { }
    }

    /// <summary>启动里程碑：内存 + logs/startup-<date>.ndjson（追加，超 5MB 轮转一份）。</summary>
    public static void Mark(string stage, Dictionary<string, object?>? extra = null)
    {
        try
        {
            var doc = new Dictionary<string, object?>
            {
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["boot"] = BootId, ["stage"] = stage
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
        catch { }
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
                ["type"] = ex.GetType().FullName, ["message"] = ex.Message, ["stack"] = ex.ToString()
            };
            File.WriteAllText(path, JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true }));
            foreach (var old in Directory.EnumerateFiles(dir, "crash-*.json").OrderByDescending(File.GetLastWriteTimeUtc).Skip(20)) { try { File.Delete(old); } catch { } }
            return path;
        }
        catch { return null; }
    }

    /// <summary>启动标记：10 分钟内本轮之前已有 ≥2 次启动 → 建议进入 Recovery（连续 3 次）。</summary>
    public static bool BeginBoot()
    {
        try
        {
            Directory.CreateDirectory(Path.Combine(_root, "state"));
            var path = Path.Combine(_root, "state", "startup-boots.json");
            var now = DateTimeOffset.UtcNow;
            var stamps = new List<string>();
            if (File.Exists(path))
            {
                try { stamps = JsonSerializer.Deserialize<List<string>>(File.ReadAllText(path)) ?? new(); } catch { stamps = new(); }
            }
            var recent = stamps.Select(s => DateTimeOffset.TryParse(s, out var t) ? t : DateTimeOffset.MinValue)
                .Where(t => now - t <= TimeSpan.FromMinutes(10)).ToList();
            var recovery = recent.Count >= 2;
            recent.Add(now);
            File.WriteAllText(path, JsonSerializer.Serialize(recent.Select(t => t.ToString("O")).ToList()));
            return recovery;
        }
        catch { return false; }
    }
}
