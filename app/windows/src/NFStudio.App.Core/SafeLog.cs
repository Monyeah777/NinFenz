using System.Text;

namespace NFStudio.App.Core;

/// <summary>SR-13：错误/崩溃日志统一入口——先脱敏，再追加；单文件超限轮转 .1（保留最近两份）。</summary>
public static class SafeLog
{
    public const long DefaultMaxBytes = 2L * 1024 * 1024;
    private static readonly object Gate = new();

    public static void Append(string path, string text, long maxBytes = DefaultMaxBytes)
    {
        var line = SecurityService.RedactText(text) + Environment.NewLine;
        lock (Gate)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path)).Require());
            if (File.Exists(path) && new FileInfo(path).Length + Encoding.UTF8.GetByteCount(line) > maxBytes)
                File.Move(path, path + ".1", true);
            File.AppendAllText(path, line, new UTF8Encoding(false));
        }
    }
}
