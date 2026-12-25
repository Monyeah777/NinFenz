using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：为需要真实 nf-app-core 的 App.Core 服务测试提供原生核心装载与临时目录隔离。</summary>
internal static class CoreTestSupport
{
    private static bool _attempted;
    private static CoreNative? _client;
    private static string? _loadError;

    public static string? LoadError => _loadError;

    /// <summary>按 NF_CORE_DLL → 仓库 app/core/target/release 逐级向上查找；找不到或装载失败返回 null（调用方决定跳过核心用例）。</summary>
    public static CoreNative? TryLoad()
    {
        if (_attempted) return _client;
        _attempted = true;
        var candidates = new List<string>();
        var env = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        if (!string.IsNullOrWhiteSpace(env)) candidates.Add(env.Trim());
        foreach (var start in new[] { AppContext.BaseDirectory, Environment.CurrentDirectory })
        {
            DirectoryInfo? d;
            try { d = new DirectoryInfo(Path.GetFullPath(start)); } catch { continue; }
            while (d is not null)
            {
                candidates.Add(Path.Combine(d.FullName, "app", "core", "target", "release", "nf_app_core.dll"));
                candidates.Add(Path.Combine(d.FullName, "app", "core", "target", "release", "libnf_app_core.dylib"));
                candidates.Add(Path.Combine(d.FullName, "app", "core", "target", "release", "libnf_app_core.so"));
                candidates.Add(Path.Combine(d.FullName, "core", "target", "release", "nf_app_core.dll"));
                d = d.Parent;
            }
        }
        foreach (var c in candidates.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            if (!File.Exists(c)) continue;
            try { _client = CoreNative.Load(c); _loadError = null; return _client; }
            catch (Exception ex) { _loadError = c + ": " + ex.Message; }
        }
        return _client;
    }

    public static string NewHome(string tag)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "g04-" + tag + "-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return dir;
    }

    public static void TryDelete(string dir)
    {
        try { if (Directory.Exists(dir)) Directory.Delete(dir, true); } catch { }
    }

    public static void WriteText(string path, string text)
    {
        var parent = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
        File.WriteAllText(path, text, new System.Text.UTF8Encoding(false));
    }

    public static void WriteJson(string path, JsonNode node) => WriteText(path, node.ToJsonString());

    public static JsonObject ReadObject(string path) => JsonNode.Parse(File.ReadAllText(path))!.AsObject();

    /// <summary>真实 core canonical-digest（canonical op 的 digest 字段）。</summary>
    public static string CanonicalDigest(CoreNative client, JsonNode value)
    {
        var res = client.Call("canonical", new JsonObject { ["value"] = value.DeepClone() });
        if (!res.Ok) throw new InvalidOperationException("canonical failed: " + res.Error?.Code + " " + res.Error?.Message);
        return res.Result?["digest"]?.GetValue<string>() ?? "";
    }

    public static string Hex(char c, int n = 64) => new string(c, n);
}
