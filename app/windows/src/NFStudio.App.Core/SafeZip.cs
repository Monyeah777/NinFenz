using System.IO.Compression;

namespace NFStudio.App.Core;

/// <summary>SR-03：zip 解压统一入口——有界（条目数/总字节）+ 解压前逐条做目录边界校验。</summary>
public static class SafeZip
{
    public const int DefaultMaxEntries = 20000;
    public const long DefaultMaxBytes = 2L * 1024 * 1024 * 1024;

    public static void ExtractTo(string zipPath, string dest, int maxEntries = DefaultMaxEntries, long maxBytes = DefaultMaxBytes)
    {
        var destFull = Path.GetFullPath(dest);
        var boundary = Path.TrimEndingDirectorySeparator(destFull) + Path.DirectorySeparatorChar;
        Directory.CreateDirectory(destFull);
        using var zip = ZipFile.OpenRead(zipPath);
        if (zip.Entries.Count > maxEntries)
            throw new InvalidOperationException("zip 条目过多：" + zip.Entries.Count + " > " + maxEntries);
        long total = 0;
        foreach (var entry in zip.Entries)
        {
            var target = Path.GetFullPath(Path.Combine(destFull, entry.FullName));
            if (!target.StartsWith(boundary, StringComparison.OrdinalIgnoreCase) && !string.Equals(target, destFull, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("zip 含越界路径：" + entry.FullName);
            if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
            {
                Directory.CreateDirectory(target);
                continue;
            }
            total += entry.Length;
            if (total > maxBytes)
                throw new InvalidOperationException("zip 解压总大小超限：" + total + " > " + maxBytes);
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            entry.ExtractToFile(target, true);
        }
    }
}
