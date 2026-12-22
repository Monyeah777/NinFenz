using System.IO.Compression;

namespace NFStudio.App.Core;

/// <summary>本机备份：把 ~/NFStudio 除 backups 外打 zip；不含账号/云端。</summary>
public sealed class BackupService
{
    public string Restore(string zipPath)
    {
        var dest = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(zipPath))!, "restore-" + DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(dest);
        using var zip = ZipFile.OpenRead(zipPath);
        foreach (var entry in zip.Entries)
        {
            if (entry.FullName.EndsWith("/")) continue;
            var target = Path.GetFullPath(Path.Combine(dest, entry.FullName));
            if (!target.StartsWith(Path.GetFullPath(dest) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("备份含越界路径：" + entry.FullName);
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            entry.ExtractToFile(target, true);
        }
        return dest;
    }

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
            if (relative.StartsWith("iade" + Path.DirectorySeparatorChar + "keys" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) continue;
            zip.CreateEntryFromFile(file, relative);
        }
        return path;
    }
}
