using System.Text;

namespace NFStudio.App.Core;

/// <summary>共享状态文件的原子写：同目录唯一临时文件 → File.Move(overwrite)。</summary>
public static class AtomicFile
{
    public static void WriteAllText(string path, string contents) => WriteAllText(path, contents, new UTF8Encoding(false));

    public static void WriteAllText(string path, string contents, Encoding encoding)
    {
        var full = Path.GetFullPath(path);
        var dir = Path.GetDirectoryName(full)!;
        Directory.CreateDirectory(dir);
        var tmp = Path.Combine(dir, "." + Path.GetFileName(full) + "." + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllText(tmp, contents, encoding);
            File.Move(tmp, full, true);
        }
        finally
        {
            try { if (File.Exists(tmp)) File.Delete(tmp); } catch { }
        }
    }
}
