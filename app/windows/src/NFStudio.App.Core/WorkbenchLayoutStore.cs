using System.Text.Json;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core;

public enum WorkbenchPreset
{
    Simple,
    Studio,
    Ade
}

/// <summary>桌面工作台布局：W1 只保存全局布局；项目/任务作用域在后续阶段接入。</summary>
public sealed class WorkbenchLayout
{
    public string Schema { get; set; } = "nf-workbench-layout/1";
    public WorkbenchPreset Preset { get; set; } = WorkbenchPreset.Studio;
    public double LeftWidth { get; set; } = 260;
    public double RightWidth { get; set; } = 360;
    public bool LeftCollapsed { get; set; }
    public bool RightCollapsed { get; set; }
    public bool DarkTheme { get; set; }
    public bool CompactCards { get; set; }
    public string UpdatedAt { get; set; } = DateTimeOffset.UtcNow.ToString("O");
}

/// <summary>布局落盘：损坏/缺失/越界都回退 Studio，绝不把坏值传进 UI。</summary>
public sealed class WorkbenchLayoutStore
{
    public const double MinLeft = 220;
    public const double MaxLeft = 320;
    public const double MinRight = 300;
    public const double MaxRight = 480;

    private readonly string _root;
    private readonly string _path;

    public WorkbenchLayoutStore(string? home = null)
    {
        _root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(_root);
        _path = System.IO.Path.Combine(_root, "workbench-layout.json");
    }

    public string Path => _path;

    public static WorkbenchLayout Default(WorkbenchPreset preset = WorkbenchPreset.Studio) => preset switch
    {
        WorkbenchPreset.Simple => new WorkbenchLayout
        {
            Preset = WorkbenchPreset.Simple,
            LeftWidth = MinLeft,
            RightWidth = MinRight,
            LeftCollapsed = true,
            RightCollapsed = true
        },
        WorkbenchPreset.Ade => new WorkbenchLayout
        {
            Preset = WorkbenchPreset.Ade,
            LeftWidth = 240,
            RightWidth = 360
        },
        _ => new WorkbenchLayout
        {
            Preset = WorkbenchPreset.Studio,
            LeftWidth = 260,
            RightWidth = 360
        }
    };

    public WorkbenchLayout Load() => LoadAt(_path);

    public WorkbenchLayout LoadScope(string scope)
    {
        if (string.IsNullOrWhiteSpace(scope) || scope == "global") return Load();
        return LoadAt(ScopePath(scope));
    }

    public void Save(WorkbenchLayout layout) => SaveAt(_path, layout);

    public void SaveScope(string scope, WorkbenchLayout layout)
    {
        if (string.IsNullOrWhiteSpace(scope) || scope == "global") { Save(layout); return; }
        SaveAt(ScopePath(scope), layout);
    }

    public string ScopePath(string scope)
    {
        var safe = new string(scope.Where(c => char.IsLetterOrDigit(c) || c is '-' or '_').ToArray());
        if (safe.Length == 0) safe = "scope";
        return System.IO.Path.Combine(_root, "workbench-layout-" + safe + ".json");
    }

    private static WorkbenchLayout LoadAt(string path)
    {
        try
        {
            if (!File.Exists(path)) return Default();
            var json = File.ReadAllText(path);
            var layout = JsonSerializer.Deserialize<WorkbenchLayout>(json, JsonOptions);
            if (layout is null || layout.Schema != "nf-workbench-layout/1") return Default();
            return Normalize(layout);
        }
        catch
        {
            return Default();
        }
    }

    private static void SaveAt(string path, WorkbenchLayout layout)
    {
        var normalized = Normalize(layout);
        normalized.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        AtomicFile.WriteAllText(path, JsonSerializer.Serialize(normalized, JsonOptions));
    }

    public static WorkbenchLayout Normalize(WorkbenchLayout layout)
    {
        layout.LeftWidth = Math.Clamp(layout.LeftWidth, MinLeft, MaxLeft);
        layout.RightWidth = Math.Clamp(layout.RightWidth, MinRight, MaxRight);
        layout.UpdatedAt = string.IsNullOrWhiteSpace(layout.UpdatedAt)
            ? DateTimeOffset.UtcNow.ToString("O")
            : layout.UpdatedAt;
        return layout;
    }

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower) }
    };
}

/// <summary>P17: a manually placed node position (view state only, never business content).</summary>
public readonly record struct NodeCanvasPoint(double X, double Y);

/// <summary>P17: manual ADE node positions, keyed by graph digest so an edited graph does not inherit stale geometry.</summary>
public sealed class NodeCanvasPositionStore
{
    private sealed class Document
    {
        public string Schema { get; set; } = "nf-workbench-node-canvas/1";
        public Dictionary<string, Dictionary<string, NodeCanvasPoint>> ByDigest { get; set; } = new();
    }

    private readonly string _path;

    public NodeCanvasPositionStore(string? home = null)
    {
        var root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(root);
        _path = System.IO.Path.Combine(root, "workbench-node-canvas.json");
    }

    public string Path => _path;

    public IReadOnlyDictionary<string, NodeCanvasPoint> Load(string? digest)
    {
        if (string.IsNullOrWhiteSpace(digest)) return new Dictionary<string, NodeCanvasPoint>();
        var doc = Read();
        if (!doc.ByDigest.TryGetValue(digest, out var positions)) return new Dictionary<string, NodeCanvasPoint>();
        var clean = new Dictionary<string, NodeCanvasPoint>();
        foreach (var pair in positions) clean[pair.Key] = Normalize(pair.Value);
        return clean;
    }

    public bool Save(string? digest, IReadOnlyDictionary<string, NodeCanvasPoint> positions)
    {
        if (string.IsNullOrWhiteSpace(digest)) return false;
        try
        {
            // Never replace unreadable data (or a newer schema) with an empty document.
            var doc = File.Exists(_path) ? JsonSerializer.Deserialize<Document>(File.ReadAllText(_path), JsonOptions) : new Document();
            if (doc is not { Schema: "nf-workbench-node-canvas/1", ByDigest: not null }) return false;
            if (positions.Count == 0) doc.ByDigest.Remove(digest);
            else doc.ByDigest[digest] = positions.ToDictionary(p => p.Key, p => Normalize(p.Value));
            AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(doc, JsonOptions));
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or ArgumentException) { return false; }
    }

    public void ClearAll()
    {
        try { AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(new Document(), JsonOptions)); }
        catch { /* layout is view state: a write failure must not break editing */ }
    }

    private Document Read()
    {
        try
        {
            if (!File.Exists(_path)) return new Document();
            var doc = JsonSerializer.Deserialize<Document>(File.ReadAllText(_path), JsonOptions);
            return doc is { Schema: "nf-workbench-node-canvas/1" } && doc.ByDigest is not null ? doc : new Document();
        }
        catch { return new Document(); }
    }

    public static NodeCanvasPoint Normalize(NodeCanvasPoint point) =>
        new(Math.Clamp(point.X, 0, 4000), Math.Clamp(point.Y, 0, 20000));

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };
}
