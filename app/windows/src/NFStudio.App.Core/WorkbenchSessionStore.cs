using System.Security.Cryptography;
using System.Text;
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

/// <summary>
/// 会话落盘：坏文件/坏 schema 回退空会话；回滚栈最多 20 层（防无界增长）。
/// 跨窗/跨进程共享同一 Home 时是乐观并发：只有磁盘内容仍等于本实例上次读/写的内容才覆盖；
/// 另一个窗口先写了 → 返回 false + 写冲突记录（logs/workbench-session-conflicts.ndjson），绝不静默丢更新。
/// </summary>
public sealed class WorkbenchSessionStore
{
    public const int MaxRollback = 20;
    private readonly string _path;
    private readonly string _root;
    private readonly object _gate = new();
    private string? _baseline;

    public WorkbenchSessionStore(string? home = null)
    {
        var root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(root);
        _root = root;
        _path = System.IO.Path.Combine(root, "workbench-session.json");
        _baseline = ReadRaw();
    }

    public string Path => _path;
    public string ConflictLogPath => System.IO.Path.Combine(_root, "logs", "workbench-session-conflicts.ndjson");

    public WorkbenchSession Load()
    {
        lock (_gate)
        {
            _baseline = ReadRaw();
        }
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

    /// <summary>保存会话；返回 false 表示另一个窗口/进程先改了会话（未写 + 已记冲突）。</summary>
    public bool Save(WorkbenchSession session)
    {
        session.Schema = "nf-workbench-session/1";
        session.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        if (session.Rollback.Count > MaxRollback)
            session.Rollback = session.Rollback.Take(MaxRollback).ToList();
        var text = JsonSerializer.Serialize(session, Options);
        lock (_gate)
        {
            using var guard = TryAcquireGuard();
            if (guard is null)
            {
                RecordConflict("lock-busy");
                return false;
            }
            var current = File.Exists(_path) ? File.ReadAllText(_path) : null;
            if (!string.Equals(current, _baseline, StringComparison.Ordinal))
            {
                RecordConflict("stale-writer");
                return false;
            }
            AtomicFile.WriteAllText(_path, text);
            _baseline = text;
            return true;
        }
    }

    private string? ReadRaw()
    {
        try
        {
            return File.Exists(_path) ? File.ReadAllText(_path) : null;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>同一 Home 的会话写用旁路文件独占（FileShare.None）串行化：OS 句柄随进程/using 释放，崩溃不留死锁。</summary>
    private FileStream? TryAcquireGuard()
    {
        var lockPath = _path + ".lock";
        var deadline = DateTime.UtcNow.AddSeconds(2);
        while (true)
        {
            try
            {
                return new FileStream(lockPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            }
            catch (IOException)
            {
                if (DateTime.UtcNow >= deadline) return null;
                SpinWait.SpinUntil(() => false, 10);
            }
        }
    }

    private void RecordConflict(string reason)
    {
        try
        {
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(ConflictLogPath) ?? _root);
            var current = ReadRaw();
            var line = JsonSerializer.Serialize(new Dictionary<string, object?>
            {
                ["schema"] = "nf-workbench-session-conflict/1",
                ["at"] = DateTimeOffset.UtcNow.ToString("O"),
                ["reason"] = reason,
                ["path"] = _path,
                ["baseline_sha256"] = HashOf(_baseline),
                ["current_sha256"] = HashOf(current),
                ["kept_current"] = true,
            });
            File.AppendAllText(ConflictLogPath, line + "\n");
        }
        catch
        {
            // 记冲突失败不能改写成写成功；调用方仍得到 false 且磁盘未变。
        }
    }

    private static string HashOf(string? text) => text is null
        ? "missing"
        : Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text))).ToLowerInvariant();

    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower
    };
}
