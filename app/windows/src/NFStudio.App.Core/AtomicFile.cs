using System.Text;

namespace NFStudio.App.Core;

/// <summary>共享状态文件的原子写：同目录唯一临时文件 → File.Move(overwrite)。</summary>
public static class AtomicFile
{
    public static void WriteAllText(string path, string contents) => WriteAllText(path, contents, new UTF8Encoding(false));

    public static void WriteAllText(string path, string contents, Encoding encoding)
    {
        var full = Path.GetFullPath(path);
        var dir = Path.GetDirectoryName(full).Require();
        Directory.CreateDirectory(dir);
        var tmp = Path.Combine(dir, "." + Path.GetFileName(full) + "." + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllText(tmp, contents, encoding);
            File.Move(tmp, full, true);
        }
        finally
        {
            try { if (File.Exists(tmp)) File.Delete(tmp); } catch (Exception ex) { System.Diagnostics.Debug.WriteLine("AtomicFile cleanup: " + ex.Message); }
        }
    }

    /// <summary>SR-22：二进制原子写（同目录唯一临时文件 → File.Move(overwrite)）。</summary>
    public static void WriteAllBytes(string path, byte[] bytes)
    {
        var full = Path.GetFullPath(path);
        var dir = Path.GetDirectoryName(full).Require();
        Directory.CreateDirectory(dir);
        var tmp = Path.Combine(dir, "." + Path.GetFileName(full) + "." + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllBytes(tmp, bytes);
            File.Move(tmp, full, true);
        }
        finally
        {
            try { if (File.Exists(tmp)) File.Delete(tmp); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
    }

    /// <summary>
    /// SR-22：乐观并发写（内容 CAS）——只有磁盘内容仍等于读取时的文本才原子覆盖；
    /// 否则不写并返回 false，由调用方报告冲突让用户重读。缩小读-改-写的 lost update 窗口。
    /// </summary>
    public static bool WriteAllTextIfUnchanged(string path, string expectedContents, string contents)
    {
        var full = Path.GetFullPath(path);
        if (!File.Exists(full)) return false;
        if (!string.Equals(File.ReadAllText(full), expectedContents, StringComparison.Ordinal)) return false;
        WriteAllText(full, contents);
        return true;
    }
}
