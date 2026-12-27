using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record DeliveryResult(bool Ok, string PackagePath, string ManifestPath, string Message);

/// <summary>可复现交付包：多格式 + manifest + 内容哈希；不联网。</summary>
public sealed partial class DeliveryService
{
    private readonly ProductionService _production;

    public DeliveryService(ProductionService production) => _production = production;

    private bool ExportOne(string title, string markdown, string temp, string format, string destination)
    {
        var staging = Directory.CreateDirectory(Path.Combine(temp, Guid.NewGuid().ToString("N"))).FullName;
        var response = _production.Export(title, markdown, staging, format);
        var file = Path.Combine(staging, "result." + format);
        if (!response.Ok || !File.Exists(file)) return false;
        File.Copy(file, destination);
        return true;
    }

    public DeliveryResult Create(string title, string markdown, string root, IEnumerable<string> formats, string cover = "", string version = "", string? replayOf = null, AssemblySource? source = null)
    {
        var requested = formats.Where(f => !string.IsNullOrWhiteSpace(f))
            .Select(f => f.Trim().ToLowerInvariant()).Distinct(StringComparer.Ordinal).ToArray();
        if (requested.Length == 0 || string.IsNullOrWhiteSpace(markdown) || string.IsNullOrWhiteSpace(root))
            return new DeliveryResult(false, "", "", CoreUxText.Get("UxCode_Studio_DeliveryInputs"));
        var assembly = source is null ? null : JsonSerializer.SerializeToUtf8Bytes(source);
        if (assembly is { Length: > AssemblySource.Limit } || (source is not null && source.Rebuild(_production) != markdown))
            return new(false, "", "", CoreUxText.Get("UxCode_Studio_SourceMismatch"));
        var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N");
        var packageDir = Path.Combine(root, "deliveries", "NF-" + stamp);
        Directory.CreateDirectory(packageDir);
        var temp = Path.Combine(root, ".nf-delivery-tmp-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        var files = new List<(string Path, string Hash)>();
        var delivered = new List<string>();
        var missing = new List<string>();
        try
        {
            foreach (var format in requested)
            {
                var name = "result." + format;
                var target = Path.Combine(packageDir, name);
                if (!ExportOne(title, markdown, temp, format, target)) { missing.Add(format); continue; }
                delivered.Add(format);
                files.Add((name, Sha(target)));
            }
            if (assembly is not null)
                File.WriteAllBytes(Path.Combine(packageDir, AssemblySource.Entry), assembly);
            var manifest = new
            {
                schema = assembly is null ? "nf-delivery/1" : "nf-delivery/2",
                assembly_sha256 = assembly is null ? null : Convert.ToHexString(SHA256.HashData(assembly)),
                id = "NF-" + stamp,
                markdown_sha256 = Convert.ToHexString(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(markdown))),
                core_abi = _production.AbiVersion,
                replay_of = replayOf,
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
            var message = files.Count + CoreUxText.Get("UxCode_CoreB_DeliveryService_001") + (missing.Count == 0 ? "" : CoreUxText.Get("UxCode_CoreB_DeliveryService_002") + string.Join(", ", missing));
            if (missing.Count == 0 && !Verify(zip).Ok)
                return new DeliveryResult(false, zip, manifestPath, CoreUxText.Get("UxCode_Studio_BadZip"));
            return new DeliveryResult(missing.Count == 0, zip, manifestPath, message);
        }
        finally { Cleanup(temp); }
    }

    private static void Cleanup(string temp)
    {
        try { Directory.Delete(temp, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
