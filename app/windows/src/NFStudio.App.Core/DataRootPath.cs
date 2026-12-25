using System;
using System.IO;

namespace NFStudio.App.Core;

/// <summary>SR-07/R-01：数据根包含性按真实目录边界判断；先解析联接点/符号链接再比较，
/// 防止同前缀兄弟目录、.. 或数据根内指向外部的链接绕过。</summary>
public static class DataRootPath
{
    public static bool IsInside(string root, string candidate)
    {
        var rootFull = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
        var pathFull = Path.TrimEndingDirectorySeparator(Path.GetFullPath(candidate));
        var realRoot = ResolveLinks(rootFull);
        var realPath = ResolveLinks(pathFull);
        var boundary = Path.EndsInDirectorySeparator(realRoot) ? realRoot : realRoot + Path.DirectorySeparatorChar;
        return realPath.Length > boundary.Length && realPath.StartsWith(boundary, StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>沿路径逐段解析链接（取最终目标）；只读文件系统元数据，不创建/不打开文件。</summary>
    private static string ResolveLinks(string fullPath)
    {
        var root = Path.GetPathRoot(fullPath) ?? "";
        var current = root;
        foreach (var part in fullPath.Substring(root.Length).Split(new[] { Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar }, StringSplitOptions.RemoveEmptyEntries))
        {
            current = Path.Combine(current, part);
            FileSystemInfo? info = Directory.Exists(current) ? new DirectoryInfo(current) : File.Exists(current) ? new FileInfo(current) : null;
            if (info is null || (info.Attributes & FileAttributes.ReparsePoint) == 0) continue;
            try
            {
                var target = info.ResolveLinkTarget(returnFinalTarget: true);
                if (target is not null) current = Path.TrimEndingDirectorySeparator(Path.GetFullPath(target.FullName));
            }
            catch (IOException ex) { StartupDiag.WriteCrash(ex, "data_root_link_resolve"); }
            catch (UnauthorizedAccessException ex) { StartupDiag.WriteCrash(ex, "data_root_link_resolve"); }
        }
        return current;
    }
}
