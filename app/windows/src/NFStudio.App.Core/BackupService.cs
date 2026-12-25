using System.IO.Compression;

namespace NFStudio.App.Core;

/// <summary>本机备份：把 ~/NFStudio 除 backups 外打 zip；不含账号/云端。</summary>
public sealed class BackupService
{
    public string Restore(string zipPath, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        // SR-03：恢复目录不可预测且不撞名（同秒多次恢复各得独立目录）；失败回滚半解压。
        var dest = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(zipPath)).Require(), "restore-" + DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N")[..8]);
        try
        {
            SafeZip.ExtractTo(zipPath, dest);
            cancellationToken.ThrowIfCancellationRequested();
            return dest;
        }
        catch
        {
            try { if (Directory.Exists(dest)) Directory.Delete(dest, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            throw;
        }
    }

    public string Create(string root, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var outDir = Path.Combine(root, "backups");
        Directory.CreateDirectory(outDir);
        var path = Path.Combine(outDir, "NFStudio-" + DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N")[..8] + ".zip");
        try
        {
            using var zip = ZipFile.Open(path, ZipArchiveMode.Create);
            foreach (var file in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
            {
                cancellationToken.ThrowIfCancellationRequested();
                var relative = Path.GetRelativePath(root, file);
                if (relative.StartsWith("backups" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) continue;
                if (relative.StartsWith("iade" + Path.DirectorySeparatorChar + "keys" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) continue;
                zip.CreateEntryFromFile(file, relative);
            }
            return path;
        }
        catch
        {
            try { if (File.Exists(path)) File.Delete(path); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            throw;
        }
    }
}
