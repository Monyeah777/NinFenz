using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record DeliveryCheck(bool Ok, string Message, string? NewPackage = null);

public sealed partial class DeliveryService
{
    private sealed record Snapshot(string Title, string Cover, string? Markdown, string[] Formats,
        Dictionary<string, string> Hashes, string ManifestDigest, AssemblySource? Source, string? MarkdownDigest, string? Abi);

    public DeliveryCheck Verify(string package)
    {
        var snapshot = ReadPackage(package);
        return snapshot is null ? Invalid() :
            new(true, CoreUxText.Format("UxCode_Studio_ValidZip", snapshot.Hashes.Count) +
                (snapshot.Source is null ? "" : CoreUxText.Get("UxCode_Studio_SourceIncluded")));
    }

    public DeliveryCheck Replay(string package, string root, string version)
    {
        var prior = ReadPackage(package);
        if (prior is null) return Invalid();
        var markdown = prior.Markdown;
        if (prior.Source is { } source)
        {
            markdown = prior.Abi == _production.AbiVersion ? source.Rebuild(_production) : null;
            if (string.IsNullOrWhiteSpace(markdown) ||
                Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(markdown))) != prior.MarkdownDigest)
                return new(false, CoreUxText.Get("UxCode_Studio_SourceMismatch"));
        }
        if (markdown is null) return new(false, CoreUxText.Get("UxCode_Studio_NoReplay"));
        // Derived exports intentionally omit private inputs. Keep their manifest lineage only.
        var result = Create(prior.Title, markdown, root, prior.Formats, prior.Cover, version, prior.ManifestDigest);
        if (!result.Ok) return new(false, result.Message, result.PackagePath);
        var next = ReadPackage(result.PackagePath);
        if (next is null) return Invalid();
        var changed = prior.Hashes.Where(pair => next.Hashes.GetValueOrDefault(pair.Key) != pair.Value)
            .Select(pair => pair.Key).ToArray();
        return changed.Length == 0
            ? new(true, (prior.Source is null ? "" : CoreUxText.Get("UxCode_Studio_Rebuilt")) +
                CoreUxText.Format("UxCode_Studio_SameReplay", next.Hashes.Count, result.PackagePath), result.PackagePath)
            : new(false, CoreUxText.Format("UxCode_Studio_DiffReplay", string.Join(", ", changed), result.PackagePath), result.PackagePath);
    }

    private static DeliveryCheck Invalid() => new(false, CoreUxText.Get("UxCode_Studio_BadZip"));

    // No extraction. Only known result files explicitly listed by this format are consumed.
    private static Snapshot? ReadPackage(string path)
    {
        try
        {
            using var archive = ZipFile.OpenRead(path);
            var entries = archive.Entries.ToDictionary(e => e.FullName, StringComparer.OrdinalIgnoreCase);
            if (!entries.TryGetValue("manifest.json", out var manifest) || manifest.Length > 1024 * 1024) return null;
            using var input = manifest.Open();
            using var doc = JsonDocument.Parse(input);
            var data = doc.RootElement;
            var schema = data.GetProperty("schema").GetString();
            if (schema is not ("nf-delivery/1" or "nf-delivery/2") ||
                data.GetProperty("missing").GetArrayLength() != 0) return null;
            AssemblySource? assembly = null;
            var mdHash = data.TryGetProperty("markdown_sha256", out var sha) ? sha.GetString() : null;
            var abi = data.TryGetProperty("core_abi", out var core) ? core.GetString() : null;
            if (schema == "nf-delivery/2")
            {
                if (!entries.Remove(AssemblySource.Entry, out var entry) || mdHash?.Length != 64 ||
                    string.IsNullOrWhiteSpace(abi)) return null;
                assembly = AssemblySource.Read(entry, data.GetProperty("assembly_sha256").GetString());
                if (assembly is null) return null;
            }
            var formats = data.GetProperty("formats").EnumerateArray().Select(e => e.GetString() ?? "").ToArray();
            var delivered = data.GetProperty("delivered").EnumerateArray().Select(e => e.GetString()).ToArray();
            if (formats.Length == 0 || formats.Distinct().Count() != formats.Length || !formats.SequenceEqual(delivered) ||
                formats.Any(f => f is not ("md" or "docx" or "zip" or "json" or "html" or "epub" or "pdf"))) return null;
            var hashes = ReadFiles(entries, data, formats);
            if (hashes is null) return null;
            string? markdown = null;
            if (hashes.TryGetValue("result.md", out var digest) && data.TryGetProperty("markdown_sha256", out var source))
            {
                if (source.GetString() != digest) return null;
                using var md = entries["result.md"].Open();
                using var buffer = new MemoryStream();
                md.CopyTo(buffer);
                markdown = new UTF8Encoding(false, true).GetString(buffer.ToArray());
            }
            using var original = manifest.Open();
            return new(data.GetProperty("title").GetString() ?? "", data.GetProperty("cover").GetString() ?? "",
                markdown, formats, hashes, Convert.ToHexString(SHA256.HashData(original)), assembly, mdHash, abi);
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or JsonException or ArgumentException
            or KeyNotFoundException or InvalidOperationException or UnauthorizedAccessException or NotSupportedException)
        { return null; }
    }

    private static Dictionary<string, string>? ReadFiles(Dictionary<string, ZipArchiveEntry> entries,
        JsonElement data, string[] formats)
    {
        if (entries.Count != formats.Length + 1) return null;
        var hashes = new Dictionary<string, string>(StringComparer.Ordinal);
        var expected = formats.Select(format => "result." + format).ToHashSet(StringComparer.Ordinal);
        foreach (var file in data.GetProperty("files").EnumerateArray())
        {
            var name = file.GetProperty("path").GetString() ?? "";
            if (!expected.Remove(name) || !entries.TryGetValue(name, out var entry) || entry.FullName != name ||
                entry.Length <= 0 || entry.Length > 512L * 1024 * 1024) return null;
            using var stream = entry.Open();
            var hash = Convert.ToHexString(SHA256.HashData(stream));
            if (!hash.Equals(file.GetProperty("sha256").GetString(), StringComparison.OrdinalIgnoreCase)) return null;
            hashes.Add(name, hash);
        }
        return expected.Count == 0 ? hashes : null;
    }
}
