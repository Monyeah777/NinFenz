namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 字段顺序、分隔符、全角/半角标点、空值空格与旧页面一致。</summary>
public static class DeliveryFormPageText
{
    public static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string FormLabel(DeliveryFormEntryView form) =>
        form.Id + "@" + form.Version + " · " + form.Title +
        CoreUxText.Get("UxCode_DeliveryForm_FormLabelSourceInfix") + form.SourceKind + (form.SourcePackId.Length > 0 && form.SourcePackId != "builtin" ? ":" + form.SourcePackId : "") +
        " · digest=" + Short(form.FormDigest) +
        " · required=" + form.RequiredUnitCount +
        " · formats=" + form.TargetFormatsPretty;

    public static string ConflictLine(DeliveryFormConflictView conflict) =>
        "CONFLICT [" + conflict.Kind + "] " + conflict.Id + " · " + conflict.Message + CoreUxText.Get("UxCode_DeliveryForm_FixInfix") + conflict.Fix;

    public static string InvalidLine(DeliveryFormInvalidView invalid) =>
        "INVALID " + invalid.Path + " · [" + invalid.Code + "] " + invalid.Message + CoreUxText.Get("UxCode_DeliveryForm_FixInfix") + invalid.Fix;

    public static string RegistryDigest(DeliveryFormRegistryView registry) =>
        "registry_digest=" + registry.RegistryDigest +
        " · forms=" + registry.CountsForms + " · conflicts=" + registry.CountsConflicts + " · invalid=" + registry.CountsInvalid;

    public static string Loaded(int formsCount) =>
        CoreUxText.Get("UxCode_DeliveryForm_LoadedPrefix") + formsCount + CoreUxText.Get("UxCode_DeliveryForm_LoadedNote");

    public static string Detail(DeliveryFormEntryView form) =>
        CoreUxText.Get("UxCode_DeliveryForm_DetailPrefix") + form.Id + "@" + form.Version + " · " + form.Title +
        "\nsource=" + form.SourceKind + ":" + form.SourcePackId + " · path=" + form.SourcePath +
        "\nform_digest=" + form.FormDigest +
        "\nrequired_units=" + form.RequiredUnitsText + " · order=" + form.OrderText +
        "\ntarget_formats=" + form.TargetFormatsText + " · checks=" + form.ChecksText;

    public static string Selected(string id, DeliveryFormEntryView form) =>
        CoreUxText.Get("UxCode_DeliveryForm_SelectedPrefix") + id + CoreUxText.Get("UxCode_DeliveryForm_RequiredInfix") + form.RequiredUnitsText +
        CoreUxText.Get("UxCode_DeliveryForm_OrderInfix") + form.OrderText + CoreUxText.Get("UxCode_DeliveryForm_FormatsInfix") + form.TargetFormatsText +
        CoreUxText.Get("UxCode_DeliveryForm_ArchiveNote");

    public static string IssueLine(DeliveryFormCheckIssueView issue) =>
        "[" + issue.Code + "] path=" + issue.Path + " · unit=" + issue.UnitId +
        " · " + issue.Message + CoreUxText.Get("UxCode_DeliveryForm_FixInfix") + issue.Fix;

    public static string CheckStatus(DeliveryFormCheckView check, string id) =>
        check.Passed
            ? CoreUxText.Get("UxCode_DeliveryForm_CheckPassedPrefix") + id
            : CoreUxText.Get("UxCode_DeliveryForm_CheckFailedPrefix") + check.IssueCount
              + CoreUxText.Get("UxCode_DeliveryForm_CheckFailedSuffix");

    public static string CheckDigest(DeliveryFormCheckView check) =>
        "check_digest=" + check.CheckDigest + " · form_digest=" + check.FormDigest +
        " · form=" + check.FormId + "@" + check.FormVersion;

    public static string CheckIssuesSummary(int issueCount) =>
        CoreUxText.Get("UxCode_DeliveryForm_CheckIssuesSummaryPrefix") + issueCount
        + CoreUxText.Get("UxCode_DeliveryForm_CheckIssuesSummarySuffix");
}
