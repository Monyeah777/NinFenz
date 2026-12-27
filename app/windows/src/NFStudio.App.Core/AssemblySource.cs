using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>Input values, never a filesystem path or an executable plan. Only BuildV2
/// may interpret a snapshot. Its generated plan and spec must match the originals.</summary>
public sealed record AssemblySource(string Recipe, string Title, string Text, string Claims, string Inputs,
    string PlanDigest, string SpecDigest)
{
    internal const string Entry = "assembly.json";
    internal const int Limit = 16 * 1024 * 1024;
    private const string Version = "workbench-assemble-v2/1";

    private static string Digest(JsonObject value) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value.ToJsonString())));

    internal static AssemblySource Capture(string title, string text, JsonObject[]? claims,
        JsonObject? inputs, JsonObject plan, JsonObject spec) =>
        new(Version, title, text, JsonSerializer.Serialize(claims ?? []), inputs?.ToJsonString() ?? "{}",
            Digest(plan), Digest(spec));

    internal static AssemblySource? Read(ZipArchiveEntry entry, string? expected)
    {
        if (entry.Length is <= 0 or > Limit || entry.FullName != Entry) return null;
        using var stream = entry.Open();
        using var buffer = new MemoryStream();
        stream.CopyTo(buffer);
        var bytes = buffer.ToArray();
        if (Convert.ToHexString(SHA256.HashData(bytes)) != expected) return null;
        var source = JsonSerializer.Deserialize<AssemblySource>(bytes);
        return source is { Recipe: Version, Title: not null, Text.Length: > 0, Claims: not null,
            Inputs: not null, PlanDigest.Length: 64, SpecDigest.Length: 64 } ? source : null;
    }

    internal string? Rebuild(ProductionService production)
    {
        try
        {
            var claims = JsonSerializer.Deserialize<JsonObject[]>(Claims);
            var slots = JsonSerializer.Deserialize<JsonObject>(Inputs);
            if (slots is null || claims is null || claims.Any(row => row is null)) return null;
            var response = production.BuildV2(Title, Text, claims, slots);
            if (!response.Ok || response.Result?["plan"] is not JsonObject plan ||
                response.Result?["spec"] is not JsonObject spec ||
                Digest(plan) != PlanDigest || Digest(spec) != SpecDigest) return null;
            return ProductionService.MarkdownOf(response);
        }
        catch (Exception ex) when (ex is JsonException or ArgumentException or InvalidOperationException)
        { return null; }
    }
}
