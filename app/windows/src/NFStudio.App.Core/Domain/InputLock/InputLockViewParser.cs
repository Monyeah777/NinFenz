using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.InputLock;

/// <summary>A-02：InputLockService 的 CoreResponse -> typed view 的唯一边界。
/// result 不是 JSON 对象时返回 null，由页面沿用旧的 Err/失败分支；
/// 字段级读取与旧页 S / as 对象 / is 数组 的容错语义一致：缺键或非对象字段为空串。</summary>
public static class InputLockViewParser
{
    /// <summary>input-lock-build / input-lock-show：result 是锁对象时返回 typed view + 原始文档句柄。</summary>
    public static InputLockSnapshot? Lock(CoreResponse response)
    {
        var root = InputLockJson.Root(response);
        if (root is not { } r) return null;
        var document = InputLockDocument.From(response);
        if (document is null) return null;
        return new InputLockSnapshot(ParseLock(r), document);
    }

    /// <summary>input-lock-verify：result 是 verify 对象时返回 typed view。</summary>
    public static InputLockVerifyView? Verified(CoreResponse response)
    {
        var root = InputLockJson.Root(response);
        if (root is not { } r) return null;
        var issues = new List<InputLockIssueView>();
        foreach (var item in InputLockJson.ObjectItems(r, "issues")) issues.Add(ParseIssue(item));
        return new InputLockVerifyView
        {
            Ok = InputLockJson.IsTrue(r, "ok"),
            OkText = InputLockJson.Text(r, "ok"),
            Verdict = InputLockJson.Text(r, "verdict"),
            SchemaOk = InputLockJson.Text(r, "schema_ok"),
            Normalized = InputLockJson.Text(r, "normalized"),
            DigestMatch = InputLockJson.Text(r, "digest_match"),
            IdMatch = InputLockJson.Text(r, "id_match"),
            ContentChecked = InputLockJson.Text(r, "content_checked"),
            EntriesChecked = InputLockJson.Text(r, "entries_checked"),
            LockDigest = InputLockJson.Text(r, "lock_digest"),
            ComputedDigest = InputLockJson.Text(r, "computed_digest"),
            Issues = issues,
        };
    }

    /// <summary>input-lock-save：result 是保存回执对象时返回 typed view。</summary>
    public static InputLockSavedView? Saved(CoreResponse response)
    {
        var root = InputLockJson.Root(response);
        if (root is not { } r) return null;
        return new InputLockSavedView
        {
            LockPath = InputLockJson.Text(r, "lock_path"),
            HeadPath = InputLockJson.Text(r, "head_path"),
            Already = InputLockJson.Text(r, "already"),
            By = InputLockJson.Text(r, "by"),
            Reason = InputLockJson.Text(r, "reason"),
        };
    }

    /// <summary>input-lock-diff：result 是 diff 对象时返回 typed view。</summary>
    public static InputLockDiffView? Diff(CoreResponse response)
    {
        var root = InputLockJson.Root(response);
        if (root is not { } r) return null;
        var summary = InputLockJson.Object(r, "summary") is { } sm
            ? new InputLockDiffSummaryView
            {
                Total = InputLockJson.Text(sm, "total"),
                Added = InputLockJson.Text(sm, "added"),
                Removed = InputLockJson.Text(sm, "removed"),
                Changed = InputLockJson.Text(sm, "changed"),
                Equal = InputLockJson.Text(sm, "equal"),
            }
            : new InputLockDiffSummaryView();
        var changes = new List<InputLockDiffChangeView>();
        foreach (var item in InputLockJson.ObjectItems(r, "changes")) changes.Add(ParseChange(item));
        return new InputLockDiffView
        {
            Summary = summary,
            DiffDigest = InputLockJson.Text(r, "diff_digest"),
            Changes = changes,
        };
    }

    private static InputLockView ParseLock(JsonElement root)
    {
        var summary = InputLockJson.Object(root, "summary") is { } sm
            ? new InputLockSummaryView
            {
                Inputs = InputLockJson.Text(sm, "inputs"),
                WithDigest = InputLockJson.Text(sm, "with_digest"),
                BytesTotal = InputLockJson.Text(sm, "bytes_total"),
            }
            : new InputLockSummaryView();
        var entries = new List<InputLockEntryView>();
        foreach (var item in InputLockJson.ObjectItems(root, "entries")) entries.Add(ParseEntry(item));
        return new InputLockView
        {
            Id = InputLockJson.Text(root, "id"),
            LockDigest = InputLockJson.Text(root, "lock_digest"),
            OrderRef = InputLockJson.Text(root, "order_ref"),
            OrderRevision = InputLockJson.Text(root, "order_revision"),
            Summary = summary,
            Entries = entries,
        };
    }

    private static InputLockEntryView ParseEntry(JsonElement item) => new()
    {
        Kind = InputLockJson.Text(item, "kind"),
        Slot = InputLockJson.Text(item, "slot"),
        Uri = InputLockJson.Text(item, "uri"),
        Digest = InputLockJson.Text(item, "digest"),
        Bytes = InputLockJson.Text(item, "bytes"),
        Source = InputLockJson.Text(item, "source"),
        DatasetDigest = InputLockJson.Text(item, "dataset_digest"),
    };

    private static InputLockIssueView ParseIssue(JsonElement item) => new()
    {
        Severity = InputLockJson.Text(item, "severity"),
        Code = InputLockJson.Text(item, "code"),
        Path = InputLockJson.Text(item, "path"),
        Message = InputLockJson.Text(item, "message"),
        Fix = InputLockJson.Text(item, "fix"),
    };

    private static InputLockDiffChangeView ParseChange(JsonElement item) => new()
    {
        State = InputLockJson.Text(item, "state"),
        Slot = InputLockJson.Text(item, "slot"),
        OldDigest = InputLockJson.Text(item, "old_digest"),
        OldBytes = InputLockJson.Text(item, "old_bytes"),
        NewDigest = InputLockJson.Text(item, "new_digest"),
        NewBytes = InputLockJson.Text(item, "new_bytes"),
        ChangedFields = InputLockJson.CompactArray(item, "changed_fields"),
    };
}
