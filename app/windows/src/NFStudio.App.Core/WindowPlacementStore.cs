using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>A-02：窗口放置状态的 typed 持久化（原 App.xaml.cs 内联 JSON 读写搬入 Core）。
/// 旧语义逐条保留：文件缺失/坏 JSON/字段类型不符/根不是对象 → null；额外字段忽略；schema 不校验；
/// 保存为 schema 固定的紧凑 JSON（字段顺序 schema/x/y/w/h/maximized），原子写盘。</summary>
public static class WindowPlacementStore
{
    public const string Schema = "nfstudio-window/1";

    /// <summary>读放置状态；任何失败都返回 null（旧 LoadPlacement 的 try/catch 语义）。</summary>
    public static WindowBounds? Load(string path)
    {
        try
        {
            return File.Exists(path) ? Parse(File.ReadAllText(path)) : null;
        }
        catch (Exception)
        {
            return null;
        }
    }

    /// <summary>旧 JsonDocument 读取语义：x/y/w/h 必须可 GetInt32；maximized 缺省 false，存在则必须可 GetBoolean。</summary>
    public static WindowBounds? Parse(string json)
    {
        try
        {
            using var doc = JsonDocument.Parse(json);
            var r = doc.RootElement;
            return new WindowBounds(r.GetProperty("x").GetInt32(), r.GetProperty("y").GetInt32(),
                r.GetProperty("w").GetInt32(), r.GetProperty("h").GetInt32(),
                r.TryGetProperty("maximized", out var m) && m.GetBoolean());
        }
        catch (Exception)
        {
            return null;
        }
    }

    /// <summary>与旧 SavePlacement 的 Dictionary 序列化逐字一致（同样的字段、顺序与默认转义）。</summary>
    public static string Serialize(WindowBounds bounds)
        => JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["schema"] = Schema,
            ["x"] = bounds.X,
            ["y"] = bounds.Y,
            ["w"] = bounds.Width,
            ["h"] = bounds.Height,
            ["maximized"] = bounds.Maximized,
        });

    /// <summary>保存到 path：建目录 + AtomicFile 原子写（旧 SavePlacement 路径语义）。</summary>
    public static void Save(string path, WindowBounds bounds)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
        AtomicFile.WriteAllText(path, Serialize(bounds));
    }
}
