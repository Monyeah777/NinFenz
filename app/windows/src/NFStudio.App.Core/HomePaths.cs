namespace NFStudio.App.Core;

/// <summary>可写数据目录：优先用户目录，受限环境下退到程序目录旁。</summary>
public static class HomePaths
{
    public static string DataHome()
    {
        var overrideHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        if (!string.IsNullOrWhiteSpace(overrideHome))
        {
            Directory.CreateDirectory(overrideHome);
            return overrideHome;
        }
        var candidates = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "NFStudio"),
            Path.Combine(AppContext.BaseDirectory, "NFStudioData"),
        };
        foreach (var dir in candidates)
        {
            try
            {
                Directory.CreateDirectory(dir);
                var probe = Path.Combine(dir, ".write-probe");
                File.WriteAllText(probe, "ok");
                File.Delete(probe);
                return dir;
            }
            catch
            {
                // try next
            }
        }
        return Path.Combine(AppContext.BaseDirectory, "NFStudioData");
    }
}
