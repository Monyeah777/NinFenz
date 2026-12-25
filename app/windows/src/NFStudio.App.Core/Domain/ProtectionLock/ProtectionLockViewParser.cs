using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：ProtectionLockService 的 CoreResponse -> typed view 的唯一边界。
/// result 不是 JSON 对象时返回 null，由页面沿用旧的 ShowError；
/// 字段级读取与旧页 S / as 对象 / is 数组 的容错语义一致：缺键或非对象字段为空串。
/// locks 只收对象条目（旧页如此）；invalid / violations 保持旧数组遍历（含杂项，字段退为空串）。</summary>
public static class ProtectionLockViewParser
{
    public static ProtectionLockListView? Listing(CoreResponse response)
    {
        var root = ProtectionLockJson.Root(response);
        if (root is not { } r) return null;
        var locks = new List<ProtectionLockRowView>();
        foreach (var item in ProtectionLockJson.ObjectItems(r, "locks")) locks.Add(ParseRow(item));
        var invalid = new List<ProtectionLockInvalidView>();
        foreach (var item in ProtectionLockJson.ArrayItems(r, "invalid")) invalid.Add(ParseInvalid(item));
        return new ProtectionLockListView
        {
            Total = ProtectionLockJson.Text(r, "total"),
            Count = ProtectionLockJson.Text(r, "count"),
            ActiveCount = ProtectionLockJson.Text(r, "active_count"),
            ReleasedCount = ProtectionLockJson.Text(r, "released_count"),
            InvalidCount = ProtectionLockJson.Text(r, "invalid_count"),
            Locks = locks,
            Invalid = invalid,
        };
    }

    public static ProtectionLockShowView? Show(CoreResponse response)
    {
        var root = ProtectionLockJson.Root(response);
        if (root is not { } r) return null;
        return new ProtectionLockShowView
        {
            Record = RecordOf(r, "lock"),
            StaleText = ProtectionLockJson.Text(r, "stale"),
            CurrentDigest = ProtectionLockJson.Text(r, "current_digest"),
        };
    }

    public static ProtectionLockCreateView? Created(CoreResponse response)
    {
        var root = ProtectionLockJson.Root(response);
        if (root is not { } r) return null;
        return new ProtectionLockCreateView
        {
            LockId = ProtectionLockJson.Text(r, "lock_id"),
            Already = ProtectionLockJson.Text(r, "already"),
            Changed = ProtectionLockJson.Text(r, "changed"),
            RecordPath = ProtectionLockJson.Text(r, "record_path"),
            LockDigest = ProtectionLockJson.Text(r, "lock_digest"),
            Record = RecordOf(r, "record"),
        };
    }

    public static ProtectionLockReleaseView? Released(CoreResponse response)
    {
        var root = ProtectionLockJson.Root(response);
        if (root is not { } r) return null;
        return new ProtectionLockReleaseView
        {
            LockId = ProtectionLockJson.Text(r, "lock_id"),
            Already = ProtectionLockJson.Text(r, "already"),
            Changed = ProtectionLockJson.Text(r, "changed"),
            RecordPath = ProtectionLockJson.Text(r, "record_path"),
            Record = RecordOf(r, "record"),
        };
    }

    public static ProtectionLockCheckView? Checked(CoreResponse response)
    {
        var root = ProtectionLockJson.Root(response);
        if (root is not { } r) return null;
        var violations = new List<ProtectionLockViolationView>();
        foreach (var item in ProtectionLockJson.ArrayItems(r, "violations")) violations.Add(ParseViolation(item));
        return new ProtectionLockCheckView
        {
            Blocked = ProtectionLockJson.IsTrue(r, "blocked"),
            Decision = ProtectionLockJson.Text(r, "decision"),
            ChangesChecked = ProtectionLockJson.Text(r, "changes_checked"),
            ActiveLocks = ProtectionLockJson.Text(r, "active_locks"),
            Violations = violations,
        };
    }

    private static ProtectionLockRowView ParseRow(JsonElement row) => new()
    {
        Record = ParseRecord(row),
        Stale = ProtectionLockJson.IsTrue(row, "stale"),
        CurrentDigest = ProtectionLockJson.Text(row, "current_digest"),
        RecordPath = ProtectionLockJson.Text(row, "record_path"),
    };

    private static ProtectionLockRecordView RecordOf(JsonElement parent, string name) =>
        ProtectionLockJson.Object(parent, name) is { } rec ? ParseRecord(rec) : new ProtectionLockRecordView();

    private static ProtectionLockRecordView ParseRecord(JsonElement rec) => new()
    {
        Id = ProtectionLockJson.Text(rec, "id"),
        Target = ProtectionLockJson.Object(rec, "target") is { } t ? ParseTarget(t) : new ProtectionLockTargetView(),
        Digest = ProtectionLockJson.Text(rec, "digest"),
        Reason = ProtectionLockJson.Text(rec, "reason"),
        LockedBy = PrincipalOf(rec, "locked_by"),
        LockedAt = ProtectionLockJson.Text(rec, "locked_at"),
        Status = ProtectionLockJson.Text(rec, "status"),
        ReleasedBy = PrincipalOf(rec, "released_by"),
        ReleasedAt = ProtectionLockJson.Text(rec, "released_at"),
        ReleaseReason = ProtectionLockJson.Text(rec, "release_reason"),
        PreviousLockDigests = ProtectionLockJson.CompactJson(rec, "previous_lock_digests"),
        LockDigest = ProtectionLockJson.Text(rec, "lock_digest"),
    };

    private static ProtectionLockPrincipalView PrincipalOf(JsonElement rec, string name) =>
        ProtectionLockJson.Object(rec, name) is { } p ? ParsePrincipal(p) : new ProtectionLockPrincipalView();

    private static ProtectionLockPrincipalView ParsePrincipal(JsonElement p) => new()
    {
        Id = ProtectionLockJson.Text(p, "id"),
        Kind = ProtectionLockJson.Text(p, "kind"),
        Name = ProtectionLockJson.Text(p, "name"),
    };

    private static ProtectionLockTargetView ParseTarget(JsonElement t)
    {
        var collection = "";
        var id = "";
        if (ProtectionLockJson.Object(t, "selector") is { } selector)
        {
            collection = ProtectionLockJson.Text(selector, "collection");
            id = ProtectionLockJson.Text(selector, "id");
        }
        return new ProtectionLockTargetView
        {
            Kind = ProtectionLockJson.Text(t, "kind"),
            Path = ProtectionLockJson.Text(t, "path"),
            Pointer = ProtectionLockJson.Text(t, "pointer"),
            LineStart = ProtectionLockJson.Text(t, "line_start"),
            LineEnd = ProtectionLockJson.Text(t, "line_end"),
            SelectorCollection = collection,
            SelectorId = id,
        };
    }

    private static ProtectionLockInvalidView ParseInvalid(JsonElement item) => new()
    {
        Path = ProtectionLockJson.Text(item, "path"),
        Code = ProtectionLockJson.Text(item, "code"),
        Message = ProtectionLockJson.Text(item, "message"),
    };

    private static ProtectionLockViolationView ParseViolation(JsonElement item) => new()
    {
        Code = ProtectionLockJson.Text(item, "code"),
        LockId = ProtectionLockJson.Text(item, "lock_id"),
        Reason = ProtectionLockJson.Text(item, "reason"),
        Path = ProtectionLockJson.Text(item, "path"),
        Fix = ProtectionLockJson.Text(item, "fix"),
    };
}
