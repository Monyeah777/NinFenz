using System.IO.Compression;

namespace NFStudio.App.Core;

/// <summary>本机备份：把 ~/NFStudio 除 backups 外打 zip；不含账号/云端。</summary>
public sealed class BackupService
{
    public string Create(string root)
    {
        var outDir = Path.Combine(root, "backups");
        Directory.CreateDirectory(outDir);
        var path = Path.Combine(outDir, "NFStudio-" + DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss") + ".zip");
        using var zip = ZipFile.Open(path, ZipArchiveMode.Create);
        foreach (var file in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(root, file);
            if (relative.StartsWith("backups" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) continue;
            zip.CreateEntryFromFile(file, relative);
        }
        return path;
    }
}
