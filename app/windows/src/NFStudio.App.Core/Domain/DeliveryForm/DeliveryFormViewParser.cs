using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormService 的 CoreResponse -> typed view 的唯一边界。
/// result 不是 JSON 对象时返回 null，由页面沿用旧的 Err/失败分支；
/// 字段级读取与旧页 S / as 对象 / is 数组 的容错语义一致：缺键或非对象字段为空串。</summary>
public static class DeliveryFormViewParser
{
    /// <summary>form-list：result 是注册表对象时返回 typed registry（含原始 forms 计数）。</summary>
    public static DeliveryFormRegistryView? Registry(CoreResponse response)
    {
        var root = DeliveryFormJson.Root(response);
        if (root is not { } r) return null;
        var counts = DeliveryFormJson.Object(r, "counts");
        var forms = new List<DeliveryFormEntryView>();
        foreach (var item in DeliveryFormJson.ObjectItems(r, "forms")) forms.Add(ParseEntry(item));
        var conflicts = new List<DeliveryFormConflictView>();
        foreach (var item in DeliveryFormJson.ObjectItems(r, "conflicts"))
        {
            conflicts.Add(new DeliveryFormConflictView
            {
                Kind = DeliveryFormJson.Text(item, "kind"),
                Id = DeliveryFormJson.Text(item, "id"),
                Message = DeliveryFormJson.Text(item, "message"),
                Fix = DeliveryFormJson.Text(item, "fix"),
            });
        }
        var invalids = new List<DeliveryFormInvalidView>();
        foreach (var item in DeliveryFormJson.ObjectItems(r, "invalid"))
        {
            invalids.Add(new DeliveryFormInvalidView
            {
                Path = DeliveryFormJson.Text(item, "path"),
                Code = DeliveryFormJson.Text(item, "code"),
                Message = DeliveryFormJson.Text(item, "message"),
                Fix = DeliveryFormJson.Text(item, "fix"),
            });
        }
        return new DeliveryFormRegistryView
        {
            RegistryDigest = DeliveryFormJson.Text(r, "registry_digest"),
            CountsForms = counts is { } c ? DeliveryFormJson.Text(c, "forms") : "",
            CountsConflicts = counts is { } cc ? DeliveryFormJson.Text(cc, "conflicts") : "",
            CountsInvalid = counts is { } ci ? DeliveryFormJson.Text(ci, "invalid") : "",
            FormsCount = DeliveryFormJson.ArrayCount(r, "forms"),
            Forms = forms,
            Conflicts = conflicts,
            Invalids = invalids,
        };
    }

    /// <summary>form-show：result.form 是对象时返回 typed 形态视图；缺失/非对象返回 null。</summary>
    public static DeliveryFormEntryView? Form(CoreResponse response)
    {
        var root = DeliveryFormJson.Root(response);
        if (root is not { } r) return null;
        return DeliveryFormJson.Object(r, "form") is { } form ? ParseEntry(form) : null;
    }

    /// <summary>form-check：result 是校验报告对象时返回 typed 报告（保留 issues 原始计数）。</summary>
    public static DeliveryFormCheckView? Check(CoreResponse response)
    {
        var root = DeliveryFormJson.Root(response);
        if (root is not { } r) return null;
        var issues = new List<DeliveryFormCheckIssueView>();
        foreach (var item in DeliveryFormJson.ObjectItems(r, "issues")) issues.Add(ParseIssue(item));
        return new DeliveryFormCheckView
        {
            Passed = DeliveryFormJson.IsTrue(r, "passed"),
            CheckDigest = DeliveryFormJson.Text(r, "check_digest"),
            FormDigest = DeliveryFormJson.Text(r, "form_digest"),
            FormId = DeliveryFormJson.Text(r, "form_id"),
            FormVersion = DeliveryFormJson.Text(r, "form_version"),
            IssueCount = DeliveryFormJson.ArrayCount(r, "issues"),
            Issues = issues,
        };
    }

    private static DeliveryFormEntryView ParseEntry(JsonElement item)
    {
        var source = DeliveryFormJson.Object(item, "source");
        return new DeliveryFormEntryView
        {
            Id = DeliveryFormJson.Text(item, "id"),
            Version = DeliveryFormJson.Text(item, "version"),
            Title = DeliveryFormJson.Text(item, "title"),
            SourceKind = source is { } s ? DeliveryFormJson.Text(s, "kind") : "",
            SourcePackId = source is { } sp ? DeliveryFormJson.Text(sp, "pack_id") : "",
            SourcePath = source is { } spp ? DeliveryFormJson.Text(spp, "path") : "",
            FormDigest = DeliveryFormJson.Text(item, "form_digest"),
            RequiredUnitsText = DeliveryFormJson.Text(item, "required_units"),
            OrderText = DeliveryFormJson.Text(item, "order"),
            TargetFormatsText = DeliveryFormJson.Text(item, "target_formats"),
            TargetFormatsPretty = DeliveryFormJson.PrettyArray(item, "target_formats"),
            ChecksText = DeliveryFormJson.Text(item, "checks"),
            RequiredUnitCount = DeliveryFormJson.ArrayCount(item, "required_units"),
        };
    }

    private static DeliveryFormCheckIssueView ParseIssue(JsonElement item) => new()
    {
        Code = DeliveryFormJson.Text(item, "code"),
        Path = DeliveryFormJson.Text(item, "path"),
        UnitId = DeliveryFormJson.Text(item, "unit_id"),
        Message = DeliveryFormJson.Text(item, "message"),
        Fix = DeliveryFormJson.Text(item, "fix"),
    };
}
