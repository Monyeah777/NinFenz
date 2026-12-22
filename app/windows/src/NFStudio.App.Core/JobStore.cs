using System.Text.Json;

namespace NFStudio.App.Core;

public sealed class JobEventRecord
{
    public string At { get; set; } = "";
    public string Status { get; set; } = "";
    public string Message { get; set; } = "";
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
    public string CreatedAt { get; set; } = DateTime.UtcNow.ToString("O");
}

/// <summary>本机 job 台账；JSON 持久化，不联网。</summary>
public sealed class JobStore
{
    private readonly string _path;
    private readonly object _lock = new();
    public JobStore(string root)
    {
        Directory.CreateDirectory(root);
        _path = Path.Combine(root, "jobs.json");
    }

    public IReadOnlyList<JobRecord> List()
    {
        lock (_lock)
        {
            if (!File.Exists(_path)) return Array.Empty<JobRecord>();
            try { return JsonSerializer.Deserialize<List<JobRecord>>(File.ReadAllText(_path)) ?? new(); }
            catch { return Array.Empty<JobRecord>(); }
        }
    }

    public void Save(IEnumerable<JobRecord> jobs)
    {
        lock (_lock) AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(jobs.ToList(), new JsonSerializerOptions { WriteIndented = true }));
    }

    public JobRecord Upsert(JobRecord job)
    {
        lock (_lock)
        {
            var jobs = List().ToList();
            var index = jobs.FindIndex(j => j.Id == job.Id);
            if (index >= 0) jobs[index] = job; else jobs.Insert(0, job);
            AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(jobs, new JsonSerializerOptions { WriteIndented = true }));
            return job;
        }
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
    {
        job.Status = "running";
        _store.Upsert(job);
        try
        {
            var result = _batch.Run(job.Files, job.OutDir, controller, maxItems);
            job.Manifest = result.ManifestPath;
            job.Status = result.Results.Count(r => !r.Ok) == 0 ? "done" : "partial";
            foreach (var e in result.Events)
                job.Events.Add(new JobEventRecord { At = e.At, Status = e.Status, Message = Path.GetFileName(e.File) + ": " + e.Message });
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
        return Run(replay, controller);
    }

    public JobRecord Retry(JobRecord job, BatchController? controller = null)
    {
        var failed = job.Events.Where(e => e.Status == "failed").Select(e => e.Message.Split(':')[0]).ToHashSet();
        var files = job.Files.Where(f => failed.Contains(Path.GetFileName(f))).ToList();
        if (files.Count == 0) files = job.Files.ToList();
        var retry = new JobRecord { Title = job.Title + " (retry)", OutDir = job.OutDir, Files = files };
        return Run(retry, controller);
    }
}
