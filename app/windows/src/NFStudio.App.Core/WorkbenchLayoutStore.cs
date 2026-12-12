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
    public string UpdatedAt { get; set; } = DateTimeOffset.UtcNow.ToString("O");
}

/// <summary>布局落盘：损坏/缺失/越界都回退 Studio，绝不把坏值传进 UI。</summary>
public sealed class WorkbenchLayoutStore
{
    public const double MinLeft = 220;
    public const double MaxLeft = 320;
    public const double MinRight = 300;
    public const double MaxRight = 480;

    private readonly string _path;

    public WorkbenchLayoutStore(string? home = null)
    {
        var root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(root);
        _path = System.IO.Path.Combine(root, "workbench-layout.json");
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

    public WorkbenchLayout Load()
    {
        try
        {
            if (!File.Exists(_path)) return Default();
            var json = File.ReadAllText(_path);
            var layout = JsonSerializer.Deserialize<WorkbenchLayout>(json, JsonOptions);
            if (layout is null || layout.Schema != "nf-workbench-layout/1") return Default();
            return Normalize(layout);
        }
        catch
        {
            return Default();
        }
    }

    public void Save(WorkbenchLayout layout)
    {
        var normalized = Normalize(layout);
        normalized.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        var tmp = _path + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(normalized, JsonOptions));
        File.Move(tmp, _path, overwrite: true);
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
