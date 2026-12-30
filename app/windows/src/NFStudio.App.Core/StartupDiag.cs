using System.IO.Compression;
using System.Text;
using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>启动时间线/崩溃/启动标记（本地 NDJSON，不联网；v1 启动链；I-01 结构化 op/run/session）。</summary>
public static class StartupDiag
{
    public const string PerfSchema = "nf-windows-perf/1";
    private const long DefaultMaxLogBytes = 10L * 1024 * 1024;
    private const int DefaultMaxLogFiles = 50;
    private const int DefaultMaxCrashFiles = 20;

    private static readonly object Gate = new();
    private const int EventLimit = 16_384;
    private const int EventCharLimit = 4 * 1024 * 1024;
    private const int SampleLimit = 4096;
    private static readonly Queue<string> _events = new();
    private static readonly Queue<OpSample> _opSamples = new();
    private static int _eventChars;
    private static long _discardedSamples;
    private static string? _lastLogPath;
    private static volatile string _root = "";

    static StartupDiag()
    {
        // I-01：CoreClient.Call 的统一观测出口 → 本类 JSONL + perf 样本（同一来源）。
        CoreOpTrace.Observer = CoreOpDiagnostics.Instance;
    }

    public static string BootId { get; } = Guid.NewGuid().ToString("N")[..12];
    public static string RunId => BootId;
    /// <summary>进程内会话 id；与 runId/op_id 一起关联一次操作的全部事件。</summary>
    public static string SessionId { get; } = Guid.NewGuid().ToString("N")[..12];
    public static string Root => _root;
    public static IReadOnlyList<string> Events { get { lock (Gate) return _events.ToArray(); } }
    public static long MaxLogBytes { get; private set; } = DefaultMaxLogBytes;
    public static int MaxLogFiles { get; private set; } = DefaultMaxLogFiles;
    public static int MaxCrashFiles { get; private set; } = DefaultMaxCrashFiles;

    /// <summary>I-01：日志轮转可配置。默认 50 个文件 × 10MB（单文件超限前轮转，超出文件数删最旧）；测试可用小尺寸。</summary>
    public static void ConfigureRotation(long maxLogBytes, int maxLogFiles, int maxCrashFiles = DefaultMaxCrashFiles)
    {
        if (maxLogBytes < 1024) throw new ArgumentOutOfRangeException(nameof(maxLogBytes), "maxLogBytes must be >= 1024");
        if (maxLogFiles < 2) throw new ArgumentOutOfRangeException(nameof(maxLogFiles), "maxLogFiles must be >= 2");
        if (maxCrashFiles < 1) throw new ArgumentOutOfRangeException(nameof(maxCrashFiles), "maxCrashFiles must be >= 1");
        lock (Gate) { MaxLogBytes = maxLogBytes; MaxLogFiles = maxLogFiles; MaxCrashFiles = maxCrashFiles; _lastLogPath = null; }
    }

    public static void Init(string root)
    {
        lock (Gate)
        {
            if (!string.Equals(root, _root, StringComparison.Ordinal))
            {
                _events.Clear();
                _opSamples.Clear();
                _eventChars = 0;
                _discardedSamples = 0;
                _lastLogPath = null;
                _root = root;
            }
        }
        CoreOpTrace.Observer = CoreOpDiagnostics.Instance;
        if (root.Length == 0) return;
        try { Directory.CreateDirectory(Path.Combine(root, "logs")); Directory.CreateDirectory(Path.Combine(root, "crashes")); Directory.CreateDirectory(Path.Combine(root, "state")); } catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.Init: " + ex.Message); }
    }

    /// <summary>启动/操作事件：内存 + logs/startup-&lt;date&gt;.ndjson（追加；可配置轮转，默认 50 × 10MB）。</summary>
    public static void Mark(string stage, Dictionary<string, object?>? extra = null)
        => WriteEvent(stage, extra, coreEvent: false);

    private static void WriteEvent(string stage, Dictionary<string, object?>? extra, bool coreEvent)
    {
        try
        {
            var doc = new Dictionary<string, object?>
            {
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["boot"] = BootId,
                ["run"] = BootId, ["runId"] = BootId,
                ["session"] = SessionId, ["sessionId"] = SessionId,
                ["stage"] = stage
            };
            var opId = CoreOpDiagnostics.CurrentOpId;
            if (opId is not null) doc["op_id"] = opId;
            if (extra is not null)
                foreach (var (key, value) in extra)
                {
                    if (coreEvent) doc[key] = value;
                    else if (key != "op_id" && !doc.ContainsKey(key)) doc[key] = RedactField(key, value);
                }
            lock (Gate)
            {
                var line = JsonSerializer.Serialize(doc);
                if (line.Length > EventCharLimit || Encoding.UTF8.GetByteCount(line) + 1 > MaxLogBytes)
                    line = JsonSerializer.Serialize(new { stage = "event_too_large", runId = RunId, sessionId = SessionId, chars = line.Length });
                _events.Enqueue(line);
                _eventChars += line.Length;
                while (_events.Count > EventLimit || _eventChars > EventCharLimit) _eventChars -= _events.Dequeue().Length;
                if (_root.Length > 0) AppendLog(line);
            }
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.Mark: " + ex.Message); }
    }

    private static object? RedactField(string key, object? value)
    {
        if (value is null) return null;
        if (SecurityService.IsSensitiveField(key)) return "[redacted]";
        if (value is string text) return SecurityService.RedactText(text);
        if (value.GetType().IsPrimitive || value is decimal or DateTime or DateTimeOffset or Guid) return value;
        return RedactNested(JsonSerializer.SerializeToElement(value));
    }

    private static object? RedactNested(JsonElement element) => element.ValueKind switch
    {
        JsonValueKind.Object => element.EnumerateObject().ToDictionary(p => p.Name,
            p => SecurityService.IsSensitiveField(p.Name) ? "[redacted]" : RedactNested(p.Value)),
        JsonValueKind.Array => element.EnumerateArray().Select(RedactNested).ToArray(),
        JsonValueKind.String => SecurityService.RedactText(element.GetString()),
        _ => element
    };

    // The file count changes on rotation or when a new daily file is opened, not on every op.
    private static void AppendLog(string line)
    {
        var dir = Path.Combine(_root, "logs");
        var stem = "startup-" + DateTime.UtcNow.ToString("yyyyMMdd");
        var path = Path.Combine(dir, stem + ".ndjson");
        var file = new FileInfo(path);
        var fresh = _lastLogPath != path || !file.Exists;
        if (fresh) Directory.CreateDirectory(dir);
        var rotate = file.Exists && file.Length > 0 && file.Length + Encoding.UTF8.GetByteCount(line) + 1 > MaxLogBytes;
        if (rotate) RotateLog(dir, path, stem);
        File.AppendAllText(path, line + "\n");
        if (fresh || rotate) TrimOldLogs(dir, path);
        _lastLogPath = path;
    }

    /// <summary>轮转：当前文件 → .1，旧 .i → .i+1；重建前删掉最旧槽位，保证带上当前文件共 MaxLogFiles 个。</summary>
    private static void RotateLog(string dir, string activePath, string stem)
    {
        var oldest = Path.Combine(dir, stem + "." + (MaxLogFiles - 1).ToString() + ".ndjson");
        if (File.Exists(oldest)) File.Delete(oldest);
        for (var i = MaxLogFiles - 2; i >= 1; i--)
        {
            var from = Path.Combine(dir, stem + "." + i.ToString() + ".ndjson");
            var to = Path.Combine(dir, stem + "." + (i + 1).ToString() + ".ndjson");
            if (File.Exists(from)) File.Move(from, to, true);
        }
        if (File.Exists(activePath)) File.Move(activePath, Path.Combine(dir, stem + ".1.ndjson"), true);
    }

    /// <summary>总文件数上限兜底（跨日期也生效）：按 LastWriteTimeUtc 从最旧删到只剩 MaxLogFiles，不删当前活动文件。</summary>
    private static void TrimOldLogs(string dir, string activePath)
    {
        var files = Directory.EnumerateFiles(dir, "startup-*.ndjson")
            .Select(p => new FileInfo(p))
            .OrderBy(f => f.LastWriteTimeUtc).ThenBy(f => f.Name, StringComparer.Ordinal).ToList();
        var excess = files.Count - MaxLogFiles;
        foreach (var file in files)
        {
            if (excess <= 0) break;
            if (string.Equals(file.FullName, activePath, StringComparison.OrdinalIgnoreCase)) continue;
            try { file.Delete(); excess--; } catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag rotate delete: " + ex.Message); }
        }
    }

    internal static void CoreOpStarted(string opId, string op, string name)
    {
        WriteEvent("core_op_start", new Dictionary<string, object?>
        {
            ["event"] = "core_op_start", ["op_id"] = opId, ["op"] = op, ["name"] = name, ["op_name"] = name
        }, coreEvent: true);
    }

    /// <summary>I-01：每次 core op 一条完成事件 {op_id, op, name, duration_ms, ok, error_code} + 同源内存样本。</summary>
    internal static void CoreOpCompleted(string opId, string op, string name, double durationMs, bool ok, string errorCode, int exit)
    {
        var ms = Math.Round(durationMs, 3);
        var code = ok ? "" : (errorCode ?? "");
        lock (Gate)
        {
            if (_opSamples.Count == SampleLimit) { _opSamples.Dequeue(); _discardedSamples++; }
            _opSamples.Enqueue(new OpSample { OpId = opId, Op = op, Name = name, DurationMs = ms, Ok = ok, ErrorCode = code, Exit = exit });
            WriteEvent("core_op", new Dictionary<string, object?>
            {
                ["event"] = "core_op", ["op_id"] = opId, ["op"] = op, ["name"] = name, ["op_name"] = name,
                ["duration_ms"] = ms, ["ms"] = ms, ["ok"] = ok, ["error_code"] = code, ["errorCode"] = code, ["exit"] = exit
            }, coreEvent: true);
        }
    }

    public static string? WriteCrash(Exception ex, string phase = "unknown")
    {
        try
        {
            var dir = Path.Combine(_root.Length > 0 ? _root : Path.GetTempPath(), "crashes");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "crash-" + DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + BootId + "-" + Guid.NewGuid().ToString("N") + ".json");
            var doc = new Dictionary<string, object?>
            {
                ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["boot"] = BootId, ["run"] = BootId, ["runId"] = BootId,
                ["session"] = SessionId, ["sessionId"] = SessionId, ["phase"] = phase,
                ["type"] = ex.GetType().FullName, ["message"] = SecurityService.RedactText(ex.Message), ["stack"] = SecurityService.RedactText(ex.ToString())
            };
            var opId = CoreOpDiagnostics.CurrentOpId;
            if (opId is not null) doc["op_id"] = opId;
            AtomicFile.WriteAllText(path, JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true }));
            foreach (var old in Directory.EnumerateFiles(dir, "crash-*.json").OrderByDescending(File.GetLastWriteTimeUtc).Skip(MaxCrashFiles)) { try { File.Delete(old); } catch (Exception e) { System.Diagnostics.Debug.WriteLine("StartupDiag rotate: " + e.Message); } }
            return path;
        }
        catch (Exception writeEx) { System.Diagnostics.Debug.WriteLine("StartupDiag.WriteCrash: " + writeEx.Message); return null; }
    }

    /// <summary>I-01：导出脱敏诊断包（zip）：启动 JSONL（含 core_op 事件）、崩溃、状态 + manifest + 同源 perf.json。</summary>
    public static string? ExportBundle(string zipPath)
    {
        try
        {
            var root = Root;
            if (root.Length == 0) return null;
            var full = Path.GetFullPath(zipPath);
            if (!string.Equals(Path.GetExtension(full), ".zip", StringComparison.OrdinalIgnoreCase)) return null;
            AtomicFile.WriteStream(full, stream => WriteBundle(stream, root));
            return full;
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.ExportBundle: " + ex.Message); return null; }
    }

    private static void WriteBundle(Stream stream, string root)
    {
        using var zip = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true);
        WriteZipText(zip, "perf.json", BuildPerfJson());
        var count = 1;
        var skipped = 0;
        foreach (var (sub, pattern) in new[] { ("logs", "startup-*.ndjson"), ("crashes", "crash-*.json"), ("state", "boot-marks.json") })
        {
            var dir = new DirectoryInfo(Path.Combine(root, sub));
            if (!dir.Exists || dir.Attributes.HasFlag(FileAttributes.ReparsePoint)) continue;
            foreach (var file in dir.EnumerateFiles(pattern).OrderByDescending(f => f.LastWriteTimeUtc).Take(200))
            {
                if (file.Attributes.HasFlag(FileAttributes.ReparsePoint)) { skipped++; continue; }
                using var input = file.Open(FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
                if (input.Length > DefaultMaxLogBytes) { skipped++; continue; }
                using var reader = new StreamReader(input);
                WriteZipText(zip, sub + "/" + file.Name, SecurityService.RedactText(reader.ReadToEnd()));
                count++;
            }
        }
        if (root != Root) throw new IOException("Diagnostic data root changed during export.");
        WriteZipText(zip, "manifest.json", JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["schema"] = "nf-diagnostics-bundle/1", ["boot"] = BootId, ["run"] = BootId, ["runId"] = BootId,
            ["session"] = SessionId, ["sessionId"] = SessionId,
            ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["files"] = count, ["skipped"] = skipped, ["perf"] = "perf.json",
            ["features"] = new[] { "startup_ndjson", "core_op_trace", "perf_json", "crash", "boot_marks" }
        }, new JsonSerializerOptions { WriteIndented = true }));
    }

    /// <summary>I-01：从与 JSONL 同源的 op 样本生成 perf.json（nearest-rank p50/p95）。</summary>
    public static string? ExportPerf(string path)
    {
        try
        {
            var full = Path.GetFullPath(path);
            Directory.CreateDirectory(Path.GetDirectoryName(full).Require());
            AtomicFile.WriteAllText(full, BuildPerfJson());
            return full;
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.ExportPerf: " + ex.Message); return null; }
    }

    /// <summary>perf.json 文档：schema nf-windows-perf/1；operations 聚合 + samples 原始 op 完成记录。</summary>
    public static string BuildPerfJson()
    {
        OpSample[] snapshot;
        long discarded;
        lock (Gate)
        {
            snapshot = _opSamples.ToArray();
            discarded = _discardedSamples;
        }
        var samples = snapshot.OrderBy(s => s.OpId, StringComparer.Ordinal).ToList();
        var doc = new Dictionary<string, object?>
        {
            ["schema"] = PerfSchema, ["source"] = "startup-diag", ["generated_at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["boot"] = BootId, ["run"] = BootId, ["runId"] = BootId,
            ["session"] = SessionId, ["sessionId"] = SessionId,
            ["sample_count"] = samples.Count, ["percentile_method"] = "nearest-rank",
            ["sample_limit"] = SampleLimit, ["discarded_samples"] = discarded,
            ["operations"] = BuildPerfOperations(samples),
            ["samples"] = samples.Select(PerfSample).ToList()
        };
        return JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true });
    }

    private static Dictionary<string, object?> PerfSample(OpSample s) => new()
    {
        ["op_id"] = s.OpId, ["op"] = s.Op, ["name"] = s.Name, ["duration_ms"] = s.DurationMs, ["ok"] = s.Ok,
        ["error_code"] = s.ErrorCode, ["exit"] = s.Exit, ["run"] = BootId, ["session"] = SessionId
    };

    private static List<Dictionary<string, object?>> BuildPerfOperations(List<OpSample> samples)
    {
        var ops = new List<Dictionary<string, object?>>();
        foreach (var group in samples.GroupBy(s => s.Op, StringComparer.Ordinal).OrderBy(g => g.Key, StringComparer.Ordinal))
        {
            var durations = group.Select(s => s.DurationMs).OrderBy(v => v).ToList();
            ops.Add(new Dictionary<string, object?>
            {
                ["op"] = group.Key, ["name"] = group.Key, ["count"] = durations.Count,
                ["ok"] = group.Count(s => s.Ok), ["failed"] = group.Count(s => !s.Ok),
                ["p50_ms"] = Percentile(durations, 0.50), ["p95_ms"] = Percentile(durations, 0.95),
                ["max_ms"] = durations.Count == 0 ? 0 : Math.Round(durations[^1], 3),
                ["total_ms"] = Math.Round(durations.Sum(), 3),
                ["error_codes"] = group.Where(s => s.ErrorCode.Length > 0).Select(s => s.ErrorCode).Distinct().OrderBy(c => c, StringComparer.Ordinal).ToList()
            });
        }
        return ops;
    }

    private static double Percentile(List<double> sorted, double percentile)
    {
        if (sorted.Count == 0) return 0;
        var rank = (int)Math.Ceiling(percentile * sorted.Count);
        if (rank < 1) rank = 1;
        if (rank > sorted.Count) rank = sorted.Count;
        return Math.Round(sorted[rank - 1], 3);
    }

    private sealed class OpSample
    {
        public string OpId { get; set; } = "";
        public string Op { get; set; } = "";
        public string Name { get; set; } = "";
        public double DurationMs { get; set; }
        public bool Ok { get; set; }
        public string ErrorCode { get; set; } = "";
        public int Exit { get; set; }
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
            var root = Root;
            if (root.Length == 0) return false;
            var path = Path.Combine(root, "state", "boot-marks.json");
            return AtomicFile.WithExclusiveAccess(path, () =>
            {
                var now = DateTimeOffset.UtcNow;
                var marks = LoadBootMarks(path, now);
                // A new window shares BootId with the first window. Never reopen a completed boot.
                if (marks.All(m => m.boot != BootId))
                {
                    marks.Add(new BootMark { boot = BootId, at = now.ToString("O") });
                    AtomicFile.WriteAllText(path, JsonSerializer.Serialize(marks));
                }
                return marks.Where(m => m.boot != BootId && !m.completed && DateTimeOffset.TryParse(m.at, out var t)
                        && now - t <= TimeSpan.FromMinutes(10))
                    .Select(m => m.boot).Distinct(StringComparer.Ordinal).Take(2).Count() == 2;
            });
        }
        catch (Exception ex)
        {
            // SR-24：恢复模式检测失效要留痕，不再静默返回 false。
            try { Mark("boot_mark_failed", new() { ["error"] = ex.GetType().Name }); } catch (Exception nested) { WriteCrash(nested, "boot_mark_failed"); }
            return false;
        }
    }

    private static List<BootMark> LoadBootMarks(string path, DateTimeOffset now)
    {
        if (!File.Exists(path)) return new();
        try
        {
            var marks = JsonSerializer.Deserialize<List<BootMark>>(File.ReadAllText(path)) ?? new();
            return marks.Where(m => m is not null && !string.IsNullOrWhiteSpace(m.boot) &&
                DateTimeOffset.TryParse(m.at, out var t) && t <= now && now - t <= TimeSpan.FromDays(1)).ToList();
        }
        catch (JsonException ex)
        {
            Mark("boot_marks_corrupt", new() { ["error"] = ex.GetType().Name });
            return new();
        }
    }

    /// <summary>走到 ready 才算完成启动（崩溃/核心失败会使它保持 incomplete → 计入下次 Recovery 判定）。</summary>
    public static void CompleteBoot()
    {
        try
        {
            var root = Root;
            if (root.Length == 0) return;
            var path = Path.Combine(root, "state", "boot-marks.json");
            AtomicFile.WithExclusiveAccess(path, () =>
            {
                var marks = LoadBootMarks(path, DateTimeOffset.UtcNow);
                var pending = marks.Where(m => m.boot == BootId && !m.completed).ToList();
                if (pending.Count == 0) return false;
                foreach (var mark in pending) mark.completed = true;
                AtomicFile.WriteAllText(path, JsonSerializer.Serialize(marks));
                return true;
            });
        }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine("StartupDiag.CompleteBoot: " + ex.Message); }
    }
}
