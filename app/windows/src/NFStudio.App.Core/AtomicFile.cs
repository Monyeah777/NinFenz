using System.Text;

namespace NFStudio.App.Core;

/// <summary>共享状态文件的原子写：同目录唯一临时文件 → File.Move(overwrite)。</summary>
public static class AtomicFile
{
    private static readonly Encoding Utf8 = new UTF8Encoding(false);

    public static void WriteAllText(string path, string contents) => WriteAllText(path, contents, Utf8);

    public static void WriteAllText(string path, string contents, Encoding encoding)
        => Replace(path, tmp => File.WriteAllText(tmp, contents, encoding));

    /// <summary>SR-22：二进制原子写（同目录唯一临时文件 → File.Move(overwrite)）。</summary>
    public static void WriteAllBytes(string path, byte[] bytes)
        => Replace(path, tmp => File.WriteAllBytes(tmp, bytes));

    internal static void WriteStream(string path, Action<Stream> write)
        => Replace(path, tmp =>
        {
            using var stream = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            write(stream);
        });

    private static bool Replace(string path, Action<string> stage, string? expected = null)
    {
        var full = Path.GetFullPath(path);
        var dir = Path.GetDirectoryName(full).Require();
        if (expected is not null && !File.Exists(full)) return false;
        Directory.CreateDirectory(dir);
        var tmp = Path.Combine(dir, ".nf-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            stage(tmp);
            return WithExclusiveAccess(full, () =>
            {
                if (expected is not null && (!File.Exists(full) ||
                    !string.Equals(File.ReadAllText(full), expected, StringComparison.Ordinal))) return false;
                File.Move(tmp, full, true);
                return true;
            });
        }
        finally
        {
            try { if (File.Exists(tmp)) File.Delete(tmp); }
            catch (Exception ex) { System.Diagnostics.Debug.WriteLine("AtomicFile cleanup: " + ex.Message); }
        }
    }

    /// <summary>
    /// SR-22：乐观并发写（内容 CAS）——只有磁盘内容仍等于读取时的文本才原子覆盖；
    /// 否则不写并返回 false，由调用方报告冲突让用户重读。缩小读-改-写的 lost update 窗口。
    /// </summary>
    public static bool WriteAllTextIfUnchanged(string path, string expectedContents, string contents)
    {
        ArgumentNullException.ThrowIfNull(expectedContents);
        return Replace(path, tmp => File.WriteAllText(tmp, contents, Utf8), expectedContents);
    }

    // Synchronous only. Named mutexes are reentrant on the owning thread, so an entire
    // read-modify-write transaction can include Replace without locking other paths.
    internal static T WithExclusiveAccess<T>(string path, Func<T> action)
    {
        var full = Path.GetFullPath(path);
        var identity = OperatingSystem.IsWindows() ? full.ToUpperInvariant() : full;
        var digest = System.Security.Cryptography.SHA256.HashData(Utf8.GetBytes(identity));
        // Keep the name used by existing jobs.json writers.
        using var mutex = new Mutex(false, "NFStudio.Jobs." + Convert.ToHexString(digest));
        try
        {
            if (!mutex.WaitOne(TimeSpan.FromSeconds(10))) throw new TimeoutException(CoreUxText.Get("UxCode_Polish_Busy"));
        }
        catch (AbandonedMutexException)
        {
            // Ownership was transferred. Read the last complete file before making any changes.
        }
        try { return action(); }
        finally { mutex.ReleaseMutex(); }
    }
}
