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
        var tmp = path + ".tmp";
        AtomicFile.WriteAllText(tmp, JsonSerializer.Serialize(normalized, JsonOptions));
        File.Move(tmp, path, overwrite: true);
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
