using System.Collections.Generic;
using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.DomainPackWizard;

/// <summary>A-02：核心响应 -> typed view 的唯一边界。顶层不是 JSON object（或不可序列化）时返回 null，
/// 由页面沿用旧通用 Err 文案；字段缺失/类型不符按旧 S()/Truth()/as JsonObject 语义降级，不改写业务 JSON。</summary>
public static class DomainPackViewParser
{
    /// <summary>list：drafts 缺失/非数组 -> 空清单（旧代码 as JsonArray ?? new JsonArray）。</summary>
    public static DomainPackListView? List(CoreResponse response)
    {
        if (DomainPackText.Root(response) is not { } r) return null;
        var drafts = new List<DomainPackDraftRowView>();
        foreach (var d in DomainPackText.ObjectItems(r, "drafts"))
            drafts.Add(new DomainPackDraftRowView(DomainPackText.Read(d, "id"),
                DomainPackText.Read(d, "state"), DomainPackText.Read(d, "pack_id"),
                DomainPackText.Read(d, "draft_digest"), DomainPackText.Read(d, "installed")));
        return new DomainPackListView(drafts);
    }

    /// <summary>show/new/copy/edit/validate/install 共用：顶层 object 即一份草案。validation 等可空节点按旧 as JsonObject 判空。</summary>
    public static DomainPackDraftView? Draft(CoreResponse response)
    {
        if (DomainPackText.Root(response) is not { } r) return null;
        var files = new List<DomainPackFileView>();
        foreach (var f in DomainPackText.ObjectItems(r, "files"))
            files.Add(new DomainPackFileView(DomainPackText.Read(f, "kind"),
                DomainPackText.Read(f, "path"), DomainPackText.Read(f, "digest"),
                DomainPackText.Read(f, "content")));
        return new DomainPackDraftView(
            DomainPackText.Read(r, "id"), DomainPackText.Read(r, "state"),
            DomainPackText.Read(r, "draft_digest"),
            ParseParams(DomainPackText.Object(r, "params")),
            ParseBasis(DomainPackText.Object(r, "basis")),
            ParseAllocation(DomainPackText.Object(r, "allocation")),
            DomainPackText.Object(r, "derived_from") is { } derived
                ? new DomainPackDerivedFromView(DomainPackText.Read(derived, "params_digest"))
                : null,
            ParseValidation(r),
            ParseInstall(r),
            files);
    }

    public static DomainPackCheckView? Check(CoreResponse response)
    {
        if (DomainPackText.Root(response) is not { } r) return null;
        var conflicts = new List<DomainPackConflictView>();
        foreach (var c in DomainPackText.ObjectItems(r, "conflicts"))
            conflicts.Add(new DomainPackConflictView(DomainPackText.Read(c, "namespace"),
                DomainPackText.Read(c, "value"), DomainPackText.Read(c, "owner"),
                DomainPackText.Read(c, "fix")));
        var suggestions = DomainPackText.Object(r, "suggestions") is { } s
            ? new DomainPackSuggestionsView(DomainPackText.Read(s, "pipeline_ids"),
                DomainPackText.Read(s, "pack_ids"), DomainPackText.Read(s, "categories"))
            : null;
        return new DomainPackCheckView(DomainPackText.Truth(r, "ok"),
            ParseAllocation(DomainPackText.Object(r, "allocation")), suggestions,
            DomainPackText.Read(r, "message"), DomainPackText.Read(r, "fix"), conflicts);
    }

    /// <summary>templates：files 的旧展示只取原始数组长度（含非 object 元素）。</summary>
    public static DomainPackTemplateView? Templates(CoreResponse response)
    {
        if (DomainPackText.Root(response) is not { } r) return null;
        return new DomainPackTemplateView(DomainPackText.Read(r, "id"), DomainPackText.Read(r, "version"),
            DomainPackText.Read(r, "digest"), DomainPackText.Read(r, "renderer"),
            DomainPackText.Read(r, "placeholders"), DomainPackText.ArrayCount(r, "files"));
    }

    public static DomainPackRepoView? Repo(CoreResponse response)
    {
        if (DomainPackText.Root(response) is not { } r) return null;
        return new DomainPackRepoView(DomainPackText.Read(r, "path"), DomainPackText.Read(r, "packs"),
            DomainPackText.Read(r, "workbench_hint"));
    }

    private static DomainPackParamsView? ParseParams(JsonElement? p)
    {
        if (p is not { } v) return null;
        return new DomainPackParamsView(DomainPackText.Read(v, "domain"), DomainPackText.Read(v, "category"),
            DomainPackText.Read(v, "pack_id"), DomainPackText.Read(v, "title"),
            DomainPackText.Read(v, "module_prefix"), DomainPackText.Read(v, "version"),
            DomainPackText.Read(v, "license"), DomainPackText.Read(v, "language"),
            DomainPackText.Read(v, "description"));
    }

    private static DomainPackBasisView? ParseBasis(JsonElement? basis)
    {
        if (basis is not { } b) return null;
        DomainPackTemplateRefView? template = null;
        if (DomainPackText.Object(b, "template") is { } t)
            template = new DomainPackTemplateRefView(DomainPackText.Read(t, "id"),
                DomainPackText.Read(t, "version"), DomainPackText.Read(t, "digest"));
        var copied = DomainPackText.Property(b, "copied_from");
        var treeDigest = copied is not null && copied.Value.ValueKind == JsonValueKind.Object
            ? DomainPackText.Read(copied.Value, "tree_digest")
            : "";
        return new DomainPackBasisView(template, DomainPackText.NodeText(copied), treeDigest);
    }

    private static DomainPackAllocationView? ParseAllocation(JsonElement? allocation)
    {
        if (allocation is not { } a) return null;
        return new DomainPackAllocationView(DomainPackText.Read(a, "pack_id"),
            DomainPackText.Read(a, "category"), DomainPackText.Read(a, "module_ids"),
            DomainPackText.Read(a, "pipeline_ids"), DomainPackText.Read(a, "asset_keys"),
            DomainPackText.Read(a, "sample_ids"));
    }

    private static DomainPackValidationView? ParseValidation(JsonElement r)
    {
        if (DomainPackText.Object(r, "validation") is not { } v) return null;
        var checks = new List<DomainPackCheckItemView>();
        foreach (var c in DomainPackText.ObjectItems(v, "checks"))
            checks.Add(new DomainPackCheckItemView(DomainPackText.Read(c, "name"), DomainPackText.Truth(c, "ok")));
        var issues = new List<DomainPackIssueView>();
        foreach (var i in DomainPackText.ObjectItems(v, "issues"))
            issues.Add(new DomainPackIssueView(DomainPackText.Read(i, "code"),
                DomainPackText.Read(i, "source"), DomainPackText.Read(i, "path"),
                DomainPackText.Read(i, "message"), DomainPackText.Read(i, "fix")));
        return new DomainPackValidationView(DomainPackText.Truth(v, "ok"),
            DomainPackText.Read(v, "validated_digest"), DomainPackText.ArrayCount(v, "issues"),
            checks, issues);
    }

    private static DomainPackInstallView? ParseInstall(JsonElement r)
    {
        if (DomainPackText.Object(r, "install") is not { } i) return null;
        return new DomainPackInstallView(DomainPackText.Read(i, "status"),
            DomainPackText.Read(i, "path"), DomainPackText.Read(i, "installed_at"),
            DomainPackText.Read(i, "tree_digest"), DomainPackText.Read(i, "local_repo"));
    }
}
