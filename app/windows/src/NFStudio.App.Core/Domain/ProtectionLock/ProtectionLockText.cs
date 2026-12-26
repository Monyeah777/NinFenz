using System.Text;

namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：ProtectionLockPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有字段顺序、分隔符、全角/半角标点、空值空格与旧页面一致。</summary>
public static class ProtectionLockPageText
{
    public static string TargetLocation(ProtectionLockTargetView t)
    {
        var loc = t.Kind + " " + t.Path;
        if (t.Kind == "field") loc += " pointer=" + t.Pointer;
        if (t.Kind == "block") loc += " lines=" + t.LineStart + "-" + t.LineEnd;
        if (t.Kind == "slot") loc += " selector=" + t.SelectorCollection + "/" + t.SelectorId;
        return loc;
    }

    public static string LockItem(ProtectionLockRowView row)
    {
        var rec = row.Record;
        var stale = row.Stale ? CoreUxText.Get("UxCode_ProtectionLock_StaleSuffix") : "";
        var rel = rec.Status == "released"
            ? CoreUxText.Get("UxCode_ProtectionLock_ReleasedByPrefix") + rec.ReleasedBy.Name + CoreUxText.Get("UxCode_ProtectionLock_ReasonInlinePrefix") + rec.ReleaseReason
            : "";
        return rec.Id + " · " + TargetLocation(rec.Target) + " · " + rec.Status + stale + rel +
            CoreUxText.Get("UxCode_ProtectionLock_ReasonDotPrefix") + rec.Reason + CoreUxText.Get("UxCode_ProtectionLock_LockedByPrefix") + rec.LockedBy.Name;
    }

    public static string ListStatus(ProtectionLockListView v)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Get("UxCode_ProtectionLock_ListTotalPrefix")).Append(v.Total)
            .Append(" count=").Append(v.Count)
            .Append(" active=").Append(v.ActiveCount)
            .Append(" released=").Append(v.ReleasedCount)
            .Append(" invalid=").Append(v.InvalidCount);
        foreach (var iv in v.Invalid)
            sb.Append(" · INVALID ").Append(iv.Path).Append(' ').Append(iv.Code).Append(' ').Append(iv.Message);
        return sb.ToString();
    }

    public static string Show(ProtectionLockShowView v)
    {
        var r = v.Record;
        return CoreUxText.Get("UxCode_ProtectionLock_ShowLockPrefix") + r.Id + " status=" + r.Status + " stale=" + v.StaleText +
            " digest=" + r.Digest + " current=" + v.CurrentDigest +
            " reason=" + r.Reason + " locked_by=" + r.LockedBy.Name +
            " released_by=" + r.ReleasedBy.Name + " release_reason=" + r.ReleaseReason +
            " previous_lock_digests=" + r.PreviousLockDigests;
    }

    public static string CreateStatus(ProtectionLockCreateView v) =>
        "create lock_id=" + v.LockId + " already=" + v.Already + " changed=" + v.Changed +
        " record_path=" + v.RecordPath + " lock_digest=" + v.LockDigest;

    public static string ReleaseStatus(ProtectionLockReleaseView v)
    {
        var r = v.Record;
        return "release lock_id=" + v.LockId + " already=" + v.Already + " changed=" + v.Changed +
            " released_by=" + r.ReleasedBy.Name + " released_at=" + r.ReleasedAt +
            " release_reason=" + r.ReleaseReason + " previous_lock_digests=" + r.PreviousLockDigests +
            CoreUxText.Get("UxCode_ProtectionLock_RecordKeptPrefix") + v.RecordPath;
    }

    public static string CheckStatus(ProtectionLockCheckView v)
    {
        var sb = new StringBuilder();
        foreach (var x in v.Violations)
        {
            sb.Append("[BLOCKED ").Append(x.Code).Append(CoreUxText.Get("UxCode_ProtectionLock_BlockedLockInfix")).Append(x.LockId)
                .Append(CoreUxText.Get("UxCode_ProtectionLock_ReasonDotPrefix")).Append(x.Reason)
                .Append(CoreUxText.Get("UxCode_ProtectionLock_PathPrefix")).Append(x.Path)
                .Append(CoreUxText.Get("UxCode_ProtectionLock_FixPrefix")).Append(x.Fix).Append('\n');
        }
        var verdict = (v.Blocked ? "blocked" : "allow") +
            " · decision=" + v.Decision + " · changes_checked=" + v.ChangesChecked +
            " · active_locks=" + v.ActiveLocks;
        return sb.Length == 0 ? verdict : sb.Append(verdict).ToString();
    }
}
