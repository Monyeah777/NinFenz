using System;
using System.IO;

namespace NFStudio.App.Core;

/// <summary>SR-07：数据根路径包含性必须按目录边界判断，不能只做 StartsWith(root)（同前缀兄弟目录可绕过）。</summary>
public static class DataRootPath
{
    public static bool IsInside(string root, string candidate)
    {
        var rootFull = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)) + Path.DirectorySeparatorChar;
        var pathFull = Path.GetFullPath(candidate);
        return pathFull.Length > rootFull.Length && pathFull.StartsWith(rootFull, StringComparison.OrdinalIgnoreCase);
    }
}
