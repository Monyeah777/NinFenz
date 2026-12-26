using System.Reflection;

namespace NFStudio.App;

public static class BuildInfo
{
    private static readonly Dictionary<string, string> Properties = Load();

    public static string Version => Properties.GetValueOrDefault("product.version", "0.0.0");
    public static string Preview => Properties.GetValueOrDefault("product.preview", "");
    public static string Display => Properties.GetValueOrDefault("windows.studioDisplay",
        string.IsNullOrWhiteSpace(Preview) ? Version : Version + "-" + Preview);

    private static Dictionary<string, string> Load()
    {
        var result = new Dictionary<string, string>();
        var assembly = Assembly.GetExecutingAssembly();
        using var stream = assembly.GetManifestResourceStream("NFStudio.App.version.properties");
        if (stream is null) return result;
        using var reader = new StreamReader(stream);
        while (reader.ReadLine() is { } line)
        {
            if (string.IsNullOrWhiteSpace(line) || line.StartsWith('#')) continue;
            var index = line.IndexOf('=');
            if (index <= 0) continue;
            result[line[..index].Trim()] = line[(index + 1)..].Trim();
        }
        return result;
    }
}
