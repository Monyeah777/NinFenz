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
        " · 来源=" + form.SourceKind + (form.SourcePackId.Length > 0 && form.SourcePackId != "builtin" ? ":" + form.SourcePackId : "") +
        " · digest=" + Short(form.FormDigest) +
        " · required=" + form.RequiredUnitCount +
        " · formats=" + form.TargetFormatsPretty;

    public static string ConflictLine(DeliveryFormConflictView conflict) =>
        "CONFLICT [" + conflict.Kind + "] " + conflict.Id + " · " + conflict.Message + " → 修复：" + conflict.Fix;

    public static string InvalidLine(DeliveryFormInvalidView invalid) =>
        "INVALID " + invalid.Path + " · [" + invalid.Code + "] " + invalid.Message + " → 修复：" + invalid.Fix;

    public static string RegistryDigest(DeliveryFormRegistryView registry) =>
        "registry_digest=" + registry.RegistryDigest +
        " · forms=" + registry.CountsForms + " · conflicts=" + registry.CountsConflicts + " · invalid=" + registry.CountsInvalid;

    public static string Loaded(int formsCount) =>
        "注册表已加载：forms=" + formsCount + "（只读；选择 delivery_form 后填写交付单元再点「校验交付」）";

    public static string Detail(DeliveryFormEntryView form) =>
        "形态 " + form.Id + "@" + form.Version + " · " + form.Title +
        "\nsource=" + form.SourceKind + ":" + form.SourcePackId + " · path=" + form.SourcePath +
        "\nform_digest=" + form.FormDigest +
        "\nrequired_units=" + form.RequiredUnitsText + " · order=" + form.OrderText +
        "\ntarget_formats=" + form.TargetFormatsText + " · checks=" + form.ChecksText;

    public static string Selected(string id, DeliveryFormEntryView form) =>
        "已选 delivery_form=" + id + " · 必备单元=" + form.RequiredUnitsText +
        " · 顺序=" + form.OrderText + " · 允许格式=" + form.TargetFormatsText +
        "（建单时归档 id/version/form_digest/source/snapshot，之后改形态不静默改旧单）";

    public static string IssueLine(DeliveryFormCheckIssueView issue) =>
        "[" + issue.Code + "] path=" + issue.Path + " · unit=" + issue.UnitId +
        " · " + issue.Message + " → 修复：" + issue.Fix;

    public static string CheckStatus(DeliveryFormCheckView check, string id) =>
        check.Passed
            ? "通过：交付单元满足形态 " + id
            : "不通过：issues=" + check.IssueCount + "（按 issues 的 unit/path/fix 修后重新校验）";

    public static string CheckDigest(DeliveryFormCheckView check) =>
        "check_digest=" + check.CheckDigest + " · form_digest=" + check.FormDigest +
        " · form=" + check.FormId + "@" + check.FormVersion;

    public static string CheckIssuesSummary(int issueCount) =>
        "交付形态校验 issues=" + issueCount + "（NF-DF-008 对应；逐条见列表）";
}
