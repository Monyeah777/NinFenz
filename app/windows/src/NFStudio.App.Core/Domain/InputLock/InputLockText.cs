namespace NFStudio.App.Core.Domain.InputLock;

/// <summary>A-02：InputLockPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有字段顺序、分隔符、全角/半角标点、空值空格与旧页面一致。</summary>
public static class InputLockPageText
{
    public static string LockHeader(InputLockView view)
    {
        var sm = view.Summary;
        return "输入指纹锁 " + view.Id + " · lock_digest=" + view.LockDigest +
            " · order=" + view.OrderRef + "@r" + view.OrderRevision +
            " · inputs=" + sm.Inputs + " with_digest=" + sm.WithDigest + " bytes_total=" + sm.BytesTotal;
    }

    public static string EntryLine(InputLockEntryView entry)
    {
        var line = "[" + entry.Kind + "] slot=" + entry.Slot + " uri=" + entry.Uri +
            " digest=" + entry.Digest + " bytes=" + entry.Bytes + " source=" + entry.Source;
        if (!string.IsNullOrEmpty(entry.DatasetDigest)) line += " dataset_digest=" + entry.DatasetDigest;
        return line;
    }

    public static List<string> EntryLines(InputLockView view)
    {
        var lines = new List<string>(view.Entries.Count);
        foreach (var entry in view.Entries) lines.Add(EntryLine(entry));
        return lines;
    }

    public static string SaveStatus(InputLockSavedView view) =>
        "已保存输入指纹锁：lock_path=" + view.LockPath + " head=" + view.HeadPath +
        " already=" + view.Already + " by=" + view.By + " reason=" + view.Reason;

    public static string VerifyReport(InputLockVerifyView view)
    {
        var lines = new List<string>
        {
            "ok=" + view.OkText + " verdict=" + view.Verdict + " schema_ok=" + view.SchemaOk +
            " normalized=" + view.Normalized + " digest_match=" + view.DigestMatch + " id_match=" + view.IdMatch +
            " content_checked=" + view.ContentChecked + " entries_checked=" + view.EntriesChecked,
            "lock_digest=" + view.LockDigest + " computed_digest=" + view.ComputedDigest,
        };
        foreach (var issue in view.Issues)
            lines.Add("[" + issue.Severity + "] " + issue.Code + " " + issue.Path + " · " + issue.Message + " · 修复：" + issue.Fix);
        return string.Join("\n", lines);
    }

    public static string DiffSummary(InputLockDiffView view)
    {
        var sm = view.Summary;
        return "summary total=" + sm.Total + " added=" + sm.Added + " removed=" + sm.Removed +
            " changed=" + sm.Changed + " equal=" + sm.Equal + " · diff_digest=" + view.DiffDigest;
    }

    public static string DiffChangeLine(InputLockDiffChangeView change)
    {
        var st = change.State.ToUpperInvariant();
        var line = "[" + st + "] slot=" + change.Slot +
            " old_digest=" + change.OldDigest + " (" + change.OldBytes + "B) → new_digest=" + change.NewDigest + " (" + change.NewBytes + "B)";
        if (st == "CHANGED") line += " changed_fields=" + change.ChangedFields;
        return line;
    }

    public static List<string> DiffChangeLines(InputLockDiffView view)
    {
        var lines = new List<string>(view.Changes.Count);
        foreach (var change in view.Changes) lines.Add(DiffChangeLine(change));
        return lines;
    }
}
