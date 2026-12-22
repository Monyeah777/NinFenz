using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>
/// 本机偏好（JSON，随数据目录走）。当前只有一项：验收/审计面是否显示。
/// 默认关闭：门禁与校验在后台静默运行（fail-closed），界面上不摆审计面板——
/// 底座的卖点是产线，审计是保险丝，不是发动机。
/// </summary>
public static class AppSettings
{
    private static bool _loaded;
    private static bool _showAuditSurface;
    private static string? _path;

    /// <summary>设置变化时触发（界面据此重排导航）。</summary>
    public static event Action? Changed;

    public static bool ShowAuditSurface
    {
        get { EnsureLoaded(); return _showAuditSurface; }
    }

    private static string FilePath => _path ??= Path.Combine(HomePaths.DataHome(), "settings.json");

    public static void SetShowAuditSurface(bool value)
    {
        EnsureLoaded();
        if (_showAuditSurface == value) return;
        _showAuditSurface = value;
        Save();
        Changed?.Invoke();
    }

    private static void EnsureLoaded()
    {
        if (_loaded) return;
        _loaded = true;
        try
        {
            if (!File.Exists(FilePath)) return;
            var doc = JsonSerializer.Deserialize<Model>(File.ReadAllText(FilePath));
            if (doc is not null) _showAuditSurface = doc.ShowAuditSurface;
        }
        catch
        {
            // 坏文件按默认值处理；不因为偏好读不出来挡住启动。
            _showAuditSurface = false;
        }
    }

    private static void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath)!);
            var tmp = FilePath + ".tmp";
            AtomicFile.WriteAllText(tmp, JsonSerializer.Serialize(new Model { ShowAuditSurface = _showAuditSurface },
                new JsonSerializerOptions { WriteIndented = true }));
            File.Move(tmp, FilePath, overwrite: true);
        }
        catch
        {
            // 偏好写不进去不阻断使用（下次启动回到默认关闭）。
        }
    }

    private sealed class Model
    {
        public bool ShowAuditSurface { get; set; }
    }
}
