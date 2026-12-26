using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record PortableReport(bool Ok, string Message, IReadOnlyList<string> Conflicts);

/// <summary>本地优先的 portable 导出/导入/合并；不联网。</summary>
public sealed class PortableService
{
    private const string Manifest = ".nf-portable.json";
    private const string Base = ".nf-sync-base.json";

    public string Export(string root, string zipPath, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var temp = TempDir(root, "nf-portable-");
        try
        {
            var files = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (var file in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
            {
                cancellationToken.ThrowIfCancellationRequested();
                var relative = Path.GetRelativePath(root, file).Replace('\\', '/');
                if (IsExcludedFromPortable(relative)) continue;
                var target = Path.Combine(temp, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target).Require());
                File.Copy(file, target, true);
                files[relative] = Sha(file);
            }
            AtomicFile.WriteAllText(Path.Combine(temp, Manifest), JsonSerializer.Serialize(new { schema = "nf-portable/1", files }));
            cancellationToken.ThrowIfCancellationRequested();
            if (File.Exists(zipPath)) File.Delete(zipPath);
            ZipFile.CreateFromDirectory(temp, zipPath);
            return zipPath;
        }
        finally
        {
            TryDelete(temp);
        }
    }

    public PortableReport Import(string zipPath, string root, bool overwrite = false, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var temp = TempDir(root, "nf-portable-in-");
        try
        {
            SafeZip.ExtractTo(zipPath, temp);
            var manifest = ReadManifest(temp);
            var conflicts = new List<string>();
            var baseMap = new Dictionary<string, string>(ReadBase(root), StringComparer.Ordinal);
            var stamp = DateTime.UtcNow.ToString("yyyyMMddHHmmssfff");
            foreach (var (relative, hash) in manifest)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var target = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
                if (!IsInside(root, target)) return new PortableReport(false, CoreUxText.Get("UxCode_Portable_RejectOutsidePath"), conflicts);
                if (!File.Exists(target)) { Copy(temp, relative, target); baseMap[relative] = hash; continue; }
                if (Sha(target) == hash) { baseMap[relative] = hash; continue; }
                conflicts.Add(relative);
                if (overwrite) { BackupLocal(root, relative, stamp); Copy(temp, relative, target); baseMap[relative] = hash; }
            }
            WriteBase(root, baseMap);
            return new PortableReport(true, overwrite ? CoreUxText.Get("UxCode_Portable_ImportOverwritten") : CoreUxText.Get("UxCode_Portable_ImportConflictsSkipped"), conflicts);
        }
        finally
        {
            TryDelete(temp);
        }
    }

    public PortableReport Merge(string zipPath, string root, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var temp = TempDir(root, "nf-portable-mg-");
        try
        {
            SafeZip.ExtractTo(zipPath, temp);
            var manifest = ReadManifest(temp);
            var conflicts = new List<string>();
            var baseMap = ReadBase(root);
            var nextBase = new Dictionary<string, string>(baseMap, StringComparer.Ordinal);
            var stamp = DateTime.UtcNow.ToString("yyyyMMddHHmmssfff");
            foreach (var (relative, remoteHash) in manifest)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var target = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
                if (!IsInside(root, target)) return new PortableReport(false, CoreUxText.Get("UxCode_Portable_RejectOutsidePath"), conflicts);
                if (!File.Exists(target)) { Copy(temp, relative, target); nextBase[relative] = remoteHash; continue; }
                var localHash = Sha(target);
                if (localHash == remoteHash) { nextBase[relative] = remoteHash; continue; }
                var baseHash = baseMap.TryGetValue(relative, out var h) ? h : "";
                if (baseHash == remoteHash) { nextBase[relative] = remoteHash; continue; }
                if (baseHash == localHash)
                {
                    Copy(temp, relative, target);
                    nextBase[relative] = remoteHash;
                    continue;
                }
                // 本地已改，或 base 没有记录（无法判断谁改过）：先备份本地文件再覆盖，并计入冲突。
                BackupLocal(root, relative, stamp);
                Copy(temp, relative, target);
                nextBase[relative] = remoteHash;
                conflicts.Add(relative);
            }
            WriteBase(root, nextBase);
            return new PortableReport(true, CoreUxText.Get("UxCode_Portable_MergeDone"), conflicts);
        }
        finally
        {
            TryDelete(temp);
        }
    }

    private static bool IsExcludedFromPortable(string relative) =>
        relative.StartsWith("backups/", StringComparison.OrdinalIgnoreCase)
        || relative.StartsWith("iade/keys/", StringComparison.OrdinalIgnoreCase);

    private static void BackupLocal(string root, string relative, string stamp)
    {
        var source = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
        var backup = Path.Combine(root, "backups", "portable", stamp, relative);
        Directory.CreateDirectory(Path.GetDirectoryName(backup).Require());
        File.Copy(source, backup, true);
    }

    private static void TryDelete(string dir)
    {
        try { if (Directory.Exists(dir)) Directory.Delete(dir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private static string TempDir(string root, string prefix)
    {
        var parent = Path.GetDirectoryName(Path.GetFullPath(root)).Require();
        var dir = Path.Combine(parent, prefix + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return dir;
    }

    private static Dictionary<string, string> ReadBase(string root)
    {
        var path = Path.Combine(root, Base);
        if (!File.Exists(path)) return new Dictionary<string, string>();
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            return doc.RootElement.EnumerateObject().ToDictionary(p => p.Name, p => p.Value.GetString() ?? "");
        }
        catch { return new Dictionary<string, string>(); }
    }

    private static void WriteBase(string root, Dictionary<string, string> map)
    {
        AtomicFile.WriteAllText(Path.Combine(root, Base), JsonSerializer.Serialize(map));
    }

    private static Dictionary<string, string> ReadManifest(string temp)
    {
        var path = Path.Combine(temp, Manifest);
        if (!File.Exists(path)) return new Dictionary<string, string>();
        using var doc = JsonDocument.Parse(File.ReadAllText(path));
        var result = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var p in doc.RootElement.GetProperty("files").EnumerateObject())
            result[p.Name] = p.Value.GetString() ?? "";
        return result;
    }

    private static void Copy(string temp, string relative, string target)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(target).Require());
        File.Copy(Path.Combine(temp, relative.Replace('/', Path.DirectorySeparatorChar)), target, true);
    }

    private static bool IsInside(string root, string path)
    {
        var fullRoot = Path.GetFullPath(root) + Path.DirectorySeparatorChar;
        return Path.GetFullPath(path).StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase);
    }

    private static string Sha(string path)
    {
        using var sha = SHA256.Create();
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
    }
}
