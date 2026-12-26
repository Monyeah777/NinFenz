using System.IO.Compression;

namespace NFStudio.App.Core;

/// <summary>SR-03：zip 解压统一入口——有界（条目数/总字节）+ 解压前逐条做目录边界校验。</summary>
public static class SafeZip
{
    public const int DefaultMaxEntries = 20000;
    public const long DefaultMaxBytes = 2L * 1024 * 1024 * 1024;

    public static void ExtractTo(string zipPath, string dest, int maxEntries = DefaultMaxEntries, long maxBytes = DefaultMaxBytes, long maxRatio = 500)
    {
        var destFull = Path.GetFullPath(dest);
        var boundary = Path.TrimEndingDirectorySeparator(destFull) + Path.DirectorySeparatorChar;
        var existedBefore = Directory.Exists(destFull);
        Directory.CreateDirectory(destFull);
        var created = new List<string>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        try
        {
        using var zip = ZipFile.OpenRead(zipPath);
        if (zip.Entries.Count > maxEntries)
            throw new InvalidOperationException(CoreUxText.Format("UxCode_Portable_ZipTooManyEntriesFormat", zip.Entries.Count, maxEntries));
        long total = 0;
        foreach (var entry in zip.Entries)
        {
            var target = Path.GetFullPath(Path.Combine(destFull, entry.FullName));
            if (!target.StartsWith(boundary, StringComparison.OrdinalIgnoreCase) && !string.Equals(target, destFull, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException(CoreUxText.Format("UxCode_Portable_ZipPathEscapeFormat", entry.FullName));
            if (!seen.Add(target)) throw new InvalidOperationException(CoreUxText.Format("UxCode_Portable_ZipDuplicateEntryFormat", entry.FullName));
            if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
            {
                Directory.CreateDirectory(target);
                continue;
            }
            total += entry.Length;
            if (total > maxBytes)
                throw new InvalidOperationException(CoreUxText.Format("UxCode_Portable_ZipTotalSizeExceededFormat", total, maxBytes));
            if (entry.CompressedLength > 0 && entry.Length / entry.CompressedLength > maxRatio)
                throw new InvalidOperationException(CoreUxText.Format("UxCode_Portable_ZipCompressionRatioExceededFormat", entry.FullName));
            Directory.CreateDirectory(Path.GetDirectoryName(target).Require());
            entry.ExtractToFile(target, true);
            created.Add(target);
        }
        }
        catch
        {
            // SR-03：失败回滚本次已解出的文件，避免半解压状态被当成恢复成功。
            foreach (var f in created)
                try { if (File.Exists(f)) File.Delete(f); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            if (!existedBefore)
                try { if (Directory.Exists(destFull)) Directory.Delete(destFull, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            throw;
        }
    }
}
