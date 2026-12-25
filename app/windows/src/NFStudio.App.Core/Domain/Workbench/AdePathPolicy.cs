using System;
using System.IO;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-04：ADE 可写引用策略——ref 必须落在 NFStudio 数据根内且指向已存在的文件。
/// 真实路径解析/链接逃逸判断复用 DataRootPath（无 UI、无核心服务依赖，可直接单测）。</summary>
public static class AdePathPolicy
{
    /// <summary>可写则返回规范化后的完整路径；数据根外、缺失、空引用或非法路径返回 null。</summary>
    public static string? ResolveWritableRef(string dataHome, string reference)
    {
        if (string.IsNullOrWhiteSpace(dataHome) || string.IsNullOrWhiteSpace(reference)) return null;
        string full;
        string root;
        try
        {
            full = Path.GetFullPath(reference);
            root = Path.GetFullPath(dataHome);
        }
        catch (Exception ex) when (ex is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return null;
        }
        return DataRootPath.IsInside(root, full) && File.Exists(full) ? full : null;
    }

    public static bool IsWritableRef(string dataHome, string reference) => ResolveWritableRef(dataHome, reference) is not null;
}
