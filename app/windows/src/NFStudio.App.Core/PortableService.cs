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

    public string Export(string root, string zipPath)
    {
        var temp = TempDir(root, "nf-portable-");
        Directory.CreateDirectory(temp);
        var files = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var file in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(root, file).Replace('\\', '/');
            if (relative.StartsWith("backups/", StringComparison.Ordinal)) continue;
            var target = Path.Combine(temp, relative);
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            File.Copy(file, target, true);
            files[relative] = Sha(file);
        }
        File.WriteAllText(Path.Combine(temp, Manifest), JsonSerializer.Serialize(new { schema = "nf-portable/1", files }));
        if (File.Exists(zipPath)) File.Delete(zipPath);
        ZipFile.CreateFromDirectory(temp, zipPath);
        return zipPath;
    }

    public PortableReport Import(string zipPath, string root, bool overwrite = false)
    {
        var temp = TempDir(root, "nf-portable-in-");
        Directory.CreateDirectory(temp);
        ZipFile.ExtractToDirectory(zipPath, temp);
        var manifest = ReadManifest(temp);
        var conflicts = new List<string>();
        var baseMap = new Dictionary<string, string>(ReadBase(root), StringComparer.Ordinal);
        foreach (var (relative, hash) in manifest)
        {
            var target = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
            if (!IsInside(root, target)) return new PortableReport(false, "拒绝越界路径", conflicts);
            if (!File.Exists(target)) { Copy(temp, relative, target); baseMap[relative] = hash; continue; }
            if (Sha(target) == hash) { baseMap[relative] = hash; continue; }
            conflicts.Add(relative);
            if (overwrite) { Copy(temp, relative, target); baseMap[relative] = hash; }
        }
        WriteBase(root, baseMap);
        return new PortableReport(true, overwrite ? "已导入/覆盖" : "已导入；冲突项跳过", conflicts);
    }

    public PortableReport Merge(string zipPath, string root)
    {
        var temp = TempDir(root, "nf-portable-mg-");
        Directory.CreateDirectory(temp);
        ZipFile.ExtractToDirectory(zipPath, temp);
        var manifest = ReadManifest(temp);
        var conflicts = new List<string>();
        var baseMap = ReadBase(root);
        var nextBase = new Dictionary<string, string>(baseMap, StringComparer.Ordinal);
        foreach (var (relative, remoteHash) in manifest)
        {
            var target = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
            if (!IsInside(root, target)) return new PortableReport(false, "拒绝越界路径", conflicts);
            if (!File.Exists(target)) { Copy(temp, relative, target); nextBase[relative] = remoteHash; continue; }
            var localHash = Sha(target);
            if (localHash == remoteHash) { nextBase[relative] = remoteHash; continue; }
            var baseHash = baseMap.TryGetValue(relative, out var h) ? h : "";
            if (baseHash == remoteHash) { nextBase[relative] = remoteHash; continue; }
            if (baseHash == localHash || baseHash.Length == 0)
            {
                Copy(temp, relative, target);
                nextBase[relative] = remoteHash;
                continue;
            }
            var backup = Path.Combine(root, "backups", "portable", DateTime.UtcNow.ToString("yyyyMMddHHmmss"), relative);
            Directory.CreateDirectory(Path.GetDirectoryName(backup)!);
            File.Copy(target, backup, true);
            Copy(temp, relative, target);
            nextBase[relative] = remoteHash;
            conflicts.Add(relative);
        }
        WriteBase(root, nextBase);
        return new PortableReport(true, "三向本地优先合并；冲突前已备份", conflicts);
    }

    private static string TempDir(string root, string prefix)
    {
        var parent = Path.GetDirectoryName(Path.GetFullPath(root))!;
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
        File.WriteAllText(Path.Combine(root, Base), JsonSerializer.Serialize(map));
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
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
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
