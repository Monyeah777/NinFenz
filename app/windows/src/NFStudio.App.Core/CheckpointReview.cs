using System.Security.Cryptography;
using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>Read-only binding of a confirmation dialog to one pending gate and plan.</summary>
public sealed record CheckpointReview(string DirectoryPath, string RunId, string Step, string PlanDigest,
    string StateHash, string PlanHash)
{
    public static CheckpointReview? Read(string directory)
    {
        var path = Path.GetFullPath(directory);
        var bytes = File.ReadAllBytes(Path.Combine(path, "run.json"));
        using var doc = JsonDocument.Parse(bytes);
        var state = doc.RootElement;
        if (state.GetProperty("status").GetString() != "awaiting_gate") return null;
        var run = state.GetProperty("run_id").GetString();
        var next = state.GetProperty("next").GetString();
        var digest = state.GetProperty("plan_digest").GetString();
        if (string.IsNullOrWhiteSpace(run) || string.IsNullOrWhiteSpace(next) || string.IsNullOrWhiteSpace(digest)) return null;
        using var plan = File.OpenRead(Path.Combine(path, "plan.json"));
        return new(path, run, next, digest, Convert.ToHexString(SHA256.HashData(bytes)),
            Convert.ToHexString(SHA256.HashData(plan)));
    }

    public bool IsCurrent(string? directory) =>
        directory is not null && DirectoryPath == Path.GetFullPath(directory) && this == Read(directory);
}
