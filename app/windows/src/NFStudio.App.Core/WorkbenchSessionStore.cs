using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>ADE 回滚栈的一层（持久化形态；只存回滚所需的最小字段）。</summary>
public sealed record AdeRollbackEntry(string Kind, string Before, string? BlockId, string? ClaimId, string? ArtifactPath, string Diff)
{
    public string? DocumentId { get; init; }
    public string? AfterDigest { get; init; }

    public AdeRollbackEntry Bind(string? documentId, string appliedText) =>
        this with { DocumentId = documentId, AfterDigest = Digest(appliedText) };

    public bool Matches(string? currentText) => currentText is not null && AfterDigest == Digest(currentText);

    private static string Digest(string text) => Convert.ToHexString(
        System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(text)));
}

/// <summary>工作台跨进程会话：选中文档、检查点目录、回滚栈。</summary>
public sealed class WorkbenchSession
{
    public string Schema { get; set; } = "nf-workbench-session/1";
    public string? DocumentId { get; set; }
    public string? LastRunDir { get; set; }
    public List<AdeRollbackEntry> Rollback { get; set; } = new();
    public string UpdatedAt { get; set; } = DateTimeOffset.UtcNow.ToString("O");
}

/// <summary>会话落盘：坏文件/坏 schema 回退空会话；回滚栈最多 20 层（防无界增长）。</summary>
public sealed class WorkbenchSessionStore
{
    public const int MaxRollback = 20;
    private readonly string _path;

    public WorkbenchSessionStore(string? home = null)
    {
        var root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(root);
        _path = System.IO.Path.Combine(root, "workbench-session.json");
    }

    public string Path => _path;

    public WorkbenchSession Load()
    {
        try
        {
            if (!File.Exists(_path)) return new WorkbenchSession();
            var session = JsonSerializer.Deserialize<WorkbenchSession>(File.ReadAllText(_path), Options);
            if (session is null || session.Schema != "nf-workbench-session/1") return new WorkbenchSession();
            session.Rollback ??= new();
            if (session.Rollback.Count > MaxRollback)
                session.Rollback = session.Rollback.Take(MaxRollback).ToList();
            return session;
        }
        catch
        {
            return new WorkbenchSession();
        }
    }

    public void Save(WorkbenchSession session)
    {
        session.Schema = "nf-workbench-session/1";
        session.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        if (session.Rollback.Count > MaxRollback)
            session.Rollback = session.Rollback.Take(MaxRollback).ToList();
        AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(session, Options));
    }

    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower
    };
}
