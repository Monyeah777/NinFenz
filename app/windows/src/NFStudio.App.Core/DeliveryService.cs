using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record DeliveryResult(bool Ok, string PackagePath, string ManifestPath, string Message);

/// <summary>可复现交付包：多格式 + manifest + 内容哈希；不联网。</summary>
public sealed class DeliveryService
{
    private readonly ProductionService _production;

    public DeliveryService(ProductionService production) => _production = production;

    public DeliveryResult Create(string title, string markdown, string root, IEnumerable<string> formats, string cover = "", string version = "")
    {
        var requested = formats.Where(f => !string.IsNullOrWhiteSpace(f))
            .Select(f => f.Trim().ToLowerInvariant()).Distinct(StringComparer.Ordinal).ToArray();
        if (requested.Length == 0 || string.IsNullOrWhiteSpace(markdown) || string.IsNullOrWhiteSpace(root))
            return new DeliveryResult(false, "", "", CoreUxText.Get("UxCode_Studio_DeliveryInputs"));
        var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N");
        var packageDir = Path.Combine(root, "deliveries", "NF-" + stamp);
        Directory.CreateDirectory(packageDir);
        var temp = Path.Combine(Path.GetDirectoryName(root).Require(), ".nf-delivery-tmp-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        var files = new List<(string Path, string Hash)>();
        var delivered = new List<string>();
        var missing = new List<string>();
        try
        {
            foreach (var format in requested)
            {
                var staging = Directory.CreateDirectory(Path.Combine(temp, Guid.NewGuid().ToString("N"))).FullName;
                var response = _production.Export(title, markdown, staging, format);
                if (!response.Ok || !File.Exists(Path.Combine(staging, "result." + format))) { missing.Add(format); continue; }
                delivered.Add(format);
                foreach (var file in Directory.EnumerateFiles(staging, "*", SearchOption.AllDirectories))
                {
                    var relative = Path.GetRelativePath(staging, file);
                    var target = Path.Combine(packageDir, relative);
                    Directory.CreateDirectory(Path.GetDirectoryName(target).Require());
                    File.Copy(file, target, true);
                    files.Add((relative.Replace('\\', '/'), Sha(file)));
                    File.Delete(file);
                }
            }
            var manifest = new
            {
                schema = "nf-delivery/1",
                title,
                cover,
                version = string.IsNullOrWhiteSpace(version) ? "unspecified" : version,
                formats = requested,
                delivered = delivered.ToArray(),
                missing = missing.ToArray(),
                files = files.Select(f => new { path = f.Path, sha256 = f.Hash }).ToArray()
            };
            var manifestPath = Path.Combine(packageDir, "manifest.json");
            AtomicFile.WriteAllText(manifestPath, JsonSerializer.Serialize(manifest, new JsonSerializerOptions { WriteIndented = true }));
            var zip = Path.Combine(root, "deliveries", "NF-" + stamp + ".zip");
            ZipFile.CreateFromDirectory(packageDir, zip);
            var message = files.Count + " 个文件" + (missing.Count == 0 ? "" : "；失败格式：" + string.Join(", ", missing));
            return new DeliveryResult(missing.Count == 0, zip, manifestPath, message);
        }
        finally
        {
            try { Directory.Delete(temp, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
    }

    public IReadOnlyList<string> History(string root)
    {
        var dir = Path.Combine(root, "deliveries");
        return Directory.Exists(dir) ? Directory.GetDirectories(dir).OrderByDescending(d => d).ToList() : Array.Empty<string>();
    }

    private static string Sha(string path)
    {
        using var sha = SHA256.Create();
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
    }
}
