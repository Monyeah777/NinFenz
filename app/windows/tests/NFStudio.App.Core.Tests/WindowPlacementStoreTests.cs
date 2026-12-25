using System.Text.Json;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：WindowPlacementStore（原 App.xaml.cs 内联窗口放置读写）单测。
/// 对照旧字典序列化 / 旧 GetProperty+GetInt32+GetBoolean 容错语义，含失败回退 null。</summary>
internal static class WindowPlacementStoreTests
{
    public static void Run(Action<bool, string> check)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "placement-" + Guid.NewGuid().ToString("N"));
        try
        {
            RunIn(dir, check);
        }
        catch (Exception ex)
        {
            check(false, "WindowPlacementStoreTests crashed: " + ex.Message);
        }
        finally
        {
            try { Directory.Delete(dir, true); } catch (Exception) { }
        }
    }

    private static string LegacyJson(int x, int y, int w, int h, bool max)
        => JsonSerializer.Serialize(new Dictionary<string, object?>
        {
            ["schema"] = "nfstudio-window/1", ["x"] = x, ["y"] = y, ["w"] = w, ["h"] = h, ["maximized"] = max,
        });

    private static void RunIn(string dir, Action<bool, string> check)
    {
        var path = Path.Combine(dir, "state", "window.json");
        var bounds = new WindowBounds(120, 80, 1280, 800, true);
        check(WindowPlacementStore.Serialize(bounds) == LegacyJson(120, 80, 1280, 800, true), "placement serialize matches legacy dictionary json");
        check(WindowPlacementStore.Serialize(new WindowBounds(-5, 10, 960, 640)) == LegacyJson(-5, 10, 960, 640, false), "placement serialize non-maximized matches legacy");

        check(WindowPlacementStore.Load(path) is null, "placement load missing file is null");
        WindowPlacementStore.Save(path, bounds);
        check(File.Exists(path), "placement save creates file");
        check(File.ReadAllText(path) == LegacyJson(120, 80, 1280, 800, true), "placement save writes legacy json bytes");
        var loaded = WindowPlacementStore.Load(path);
        check(loaded == bounds, "placement load roundtrip keeps bounds + maximized");
        check(!Directory.EnumerateFiles(Path.GetDirectoryName(path)!, ".window.json.*.tmp").Any(), "placement save leaves no temp file");

        var plain = new WindowBounds(1, 2, 960, 640);
        WindowPlacementStore.Save(path, plain);
        check(WindowPlacementStore.Load(path) == plain, "placement load roundtrip not maximized");

        // 旧 LoadPlacement 的 GetProperty/GetInt32/GetBoolean 容错语义：坏 JSON / 缺键 / 类型不符 → null。
        foreach (var bad in new[]
        {
            "", "{bad", "null", "[]", "\"x\"", "{}", "{\"x\":1}",
            "{\"x\":\"1\",\"y\":0,\"w\":960,\"h\":640}",
            "{\"x\":1,\"y\":0,\"w\":960,\"h\":640,\"maximized\":\"yes\"}",
            "{\"x\":1.5,\"y\":0,\"w\":960,\"h\":640}",
        })
        {
            File.WriteAllText(path, bad);
            check(WindowPlacementStore.Load(path) is null, "placement load rejects legacy-invalid json: " + bad);
        }

        File.WriteAllText(path, "{\"x\":10,\"y\":20,\"w\":1000,\"h\":700,\"extra\":{\"k\":1}}");
        check(WindowPlacementStore.Load(path) == new WindowBounds(10, 20, 1000, 700, false), "placement load ignores extra fields and defaults maximized false");
        File.WriteAllText(path, "{\"schema\":\"other/9\",\"x\":10,\"y\":20,\"w\":1000,\"h\":700,\"maximized\":true}");
        check(WindowPlacementStore.Load(path) == new WindowBounds(10, 20, 1000, 700, true), "placement load ignores schema value like legacy");
        File.WriteAllText(path, "{\"x\":10,\"y\":20,\"w\":1000,\"h\":700,\"maximized\":null}");
        check(WindowPlacementStore.Load(path) is null, "placement load null maximized rejected like legacy GetBoolean");

        // 旧 App 的 ApplyPlacement 组合：Load → Clamp/Default 仍由 WindowPlacement 管。
        var clamped = WindowPlacement.Clamp(WindowPlacementStore.Parse("{\"x\":-9999,\"y\":-9999,\"w\":5000,\"h\":5000,\"maximized\":false}")!, 0, 0, 1920, 1040);
        check(clamped == new WindowBounds(0, 0, 1920, 1040, false), "placement parsed bounds clamp via WindowPlacement");
        check(WindowPlacementStore.Parse("{\"x\":5,\"y\":6,\"w\":1280,\"h\":800}") == new WindowBounds(5, 6, 1280, 800), "placement parse defaults maximized false");
    }
}
