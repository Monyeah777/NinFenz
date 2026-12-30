using System.Text.Json;

namespace NFStudio.App.Core;

public sealed class JobEventRecord
{
    public string At { get; set; } = "";
    public string Status { get; set; } = "";
    public string Message { get; set; } = "";
    public string File { get; set; } = "";
}

public sealed class JobRecord
{
    public string Id { get; set; } = "job_" + Guid.NewGuid().ToString("N")[..8];
    public string Title { get; set; } = "";
    public string Status { get; set; } = "queued";
    public string OutDir { get; set; } = "";
    public string Manifest { get; set; } = "";
    public List<string> Files { get; set; } = new();
    public List<JobEventRecord> Events { get; set; } = new();
    public List<BatchItemResult>? Results { get; set; }
    public string CreatedAt { get; set; } = DateTime.UtcNow.ToString("O");
}

/// <summary>本机 job 台账；JSON 持久化，不联网。</summary>
public sealed class JobStore
{
    private readonly string _path;
    /// <summary>最近一次 List/Upsert 读盘失败的原因（坏 jobs.json 不再完全静默）。</summary>
    public string? LastLoadError { get; private set; }
    public JobStore(string root)
    {
        Directory.CreateDirectory(root);
        _path = Path.GetFullPath(Path.Combine(root, "jobs.json"));
    }

    public IReadOnlyList<JobRecord> List()
    {
        return AtomicFile.WithExclusiveAccess<IReadOnlyList<JobRecord>>(_path, () =>
        {
            if (!File.Exists(_path)) { LastLoadError = null; return Array.Empty<JobRecord>(); }
            try
            {
                var loaded = ReadJobs();
                LastLoadError = null;
                return loaded;
            }
            catch (Exception ex)
            {
                LastLoadError = CoreUxText.Format("UxCode_Board_JobsCorruptFormat", ex.Message);
                StartupDiag.WriteCrash(ex, "jobs_store_corrupt");
                return Array.Empty<JobRecord>();
            }
        });
    }

    public void Save(IEnumerable<JobRecord> jobs)
    {
        AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(jobs.ToList(), new JsonSerializerOptions { WriteIndented = true }));
    }

    public JobRecord Upsert(JobRecord job)
    {
        ArgumentNullException.ThrowIfNull(job);
        return AtomicFile.WithExclusiveAccess(_path, () =>
        {
            var jobs = new List<JobRecord>();
            // Preserve corrupt bytes before recovery. Ordinary I/O failures propagate without moving valid data.
            if (File.Exists(_path))
            {
                try
                {
                    jobs = ReadJobs();
                    LastLoadError = null;
                }
                catch (JsonException ex)
                {
                    LastLoadError = CoreUxText.Format("UxCode_Board_JobsCorruptQuarantinedFormat", ex.Message);
                    StartupDiag.WriteCrash(ex, "jobs_store_corrupt");
                    var quarantine = Path.Combine(Path.GetDirectoryName(_path).Require(), "jobs.corrupt-" + Guid.NewGuid().ToString("N") + ".json");
                    File.Move(_path, quarantine, false);
                    jobs = new List<JobRecord>();
                }
            }
            var index = jobs.FindIndex(j => j.Id == job.Id);
            if (index >= 0) jobs[index] = job; else jobs.Insert(0, job);
            AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(jobs, new JsonSerializerOptions { WriteIndented = true }));
            return job;
        });
    }

    private List<JobRecord> ReadJobs()
    {
        var jobs = JsonSerializer.Deserialize<List<JobRecord>>(File.ReadAllText(_path));
        if (jobs is null || jobs.Any(job => job is null || string.IsNullOrWhiteSpace(job.Id) || job.Files is null
            || job.Events is null || job.Events.Any(e => e is null) || job.Results?.Any(result => result is null) == true))
            throw new JsonException(CoreUxText.Get("UxCode_Board_JobsTopLevelNotArray"));
        return jobs;
    }

}

/// <summary>Board job 执行：把 BatchJobService 的结果落台账/事件。</summary>
public sealed class BoardJobService
{
    private readonly BatchJobService _batch;
    private readonly JobStore _store;

    public BoardJobService(BatchJobService batch, JobStore store)
    {
        _batch = batch;
        _store = store;
    }

    public JobRecord Run(JobRecord job, BatchController? controller = null, int maxItems = 100)
        => Execute(job, () => _batch.Run(job.Files, job.OutDir, controller, maxItems));

    private JobRecord Execute(JobRecord job, Func<BatchJobResult> execute)
    {
        job.Status = "running";
        job.Results = null;
        job.Manifest = "";
        _store.Upsert(job);
        try
        {
            var result = execute();
            job.Manifest = result.ManifestPath;
            job.Results = result.Results.ToList();
            job.Files = result.Results.Select(item => item.Path).ToList();
            job.Status = result.Cancelled ? "cancelled" : result.Results.All(r => r.Ok) ? "done"
                : result.Results.Any(r => r.Ok) ? "partial" : "failed";
            if (result.Cancelled) job.Events.Add(new JobEventRecord { At = DateTime.UtcNow.ToString("O"), Status = "cancelled", Message = CoreUxText.Get("UxCode_Board_UserCancelledMessage") });
            foreach (var e in result.Events)
                job.Events.Add(new JobEventRecord { At = e.At, Status = e.Status, File = e.File, Message = Path.GetFileName(e.File) + ": " + e.Message });
        }
        catch (Exception ex)
        {
            job.Status = "failed";
            job.Events.Add(new JobEventRecord { At = DateTime.UtcNow.ToString("O"), Status = "failed", Message = ex.Message });
        }
        _store.Upsert(job);
        return job;
    }

    public JobRecord Replay(JobRecord job, BatchController? controller = null)
    {
        var replay = new JobRecord { Title = job.Title + " (replay)", OutDir = job.OutDir, Files = job.Files.ToList() };
        replay.Events.Add(new JobEventRecord { At = DateTime.UtcNow.ToString("O"), Status = "replay", Message = "from " + job.Id });
        return Execute(replay, () => _batch.Replay(job.Manifest, replay.OutDir, controller));
    }

    public JobRecord Retry(JobRecord job, BatchController? controller = null)
    {
        // Old records lacking structured results cannot safely infer inputs from display strings.
        if (job.Results is null) throw new InvalidOperationException(CoreUxText.Get("UxCode_Board_RetryUnclear"));
        var failed = job.Results.Where(result => !result.Ok).ToList();
        if (failed.Count == 0) throw new InvalidOperationException(CoreUxText.Get("UxCode_Board_NoRetryItems"));
        if (job.Events.Any(e => e.Status == "replay") && failed.Any(item => item.ExpectedSha256 is null))
            throw new InvalidOperationException(CoreUxText.Get("UxCode_Board_RetryUnclear"));
        var retry = new JobRecord { Title = job.Title + " (retry)", OutDir = job.OutDir, Files = failed.Select(item => item.Path).ToList() };
        return Execute(retry, () => _batch.Retry(failed, retry.OutDir, controller));
    }
}
