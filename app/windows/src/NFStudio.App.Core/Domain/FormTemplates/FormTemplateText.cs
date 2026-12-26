using System.Text;

namespace NFStudio.App.Core.Domain.FormTemplates;

/// <summary>A-02：FormTemplatePage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。
/// P1-4：展示文案经 CoreUxText 走 zh-CN/en-US Resources.resw（缺键回显 key，不藏中文）。</summary>
public static class FormTemplateText
{
    public static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string ConflictLine(FormRegistryConflictView c) =>
        CoreUxText.Format("UxCode_FormTemplate_ConflictLineFormat", c.Kind, c.Id, c.Message, c.Fix);

    public static string InvalidLine(FormRegistryInvalidView v) =>
        CoreUxText.Format("UxCode_FormTemplate_InvalidLineFormat", v.Path, v.Code, v.Message, v.Fix);

    public static string TemplateLine(FormTemplateCardView t) =>
        t.Id + "@" + t.Version + " · " + t.Title +
        " · form=" + t.FormId + "@" + t.FormVersion +
        " · source=" + t.Source.Kind +
        (t.Source.PackId.Length > 0 && t.Source.PackId != "builtin" ? ":" + t.Source.PackId : "") +
        " · template_digest=" + Short(t.TemplateDigest);

    public static string MissingTemplateLine(FormRegistryMissingView m) =>
        CoreUxText.Format("UxCode_FormTemplate_MissingTemplateLineFormat", m.FormId, m.FormVersion);

    public static string SampleLine(FormSampleCardView s) =>
        s.Id + " · " + s.Title + " · form=" + s.FormId +
        " · template=" + s.TemplateId + " · order=" + s.OrderId +
        " · formats=" + s.FormatsText +
        " · sample_digest=" + Short(s.SampleDigest) + " · source=" + s.SourceKind;

    public static string MissingSampleForFormLine(FormRegistryMissingView m) =>
        CoreUxText.Format("UxCode_FormTemplate_MissingSampleForFormFormat", m.FormId, m.FormVersion);

    public static string MissingSampleForTemplateLine(FormRegistryMissingView m) =>
        CoreUxText.Format("UxCode_FormTemplate_MissingSampleForTemplateFormat", m.TemplateId, m.Version);

    public static string RegistryDigestLine(FormTemplateRegistryView t, FormSampleRegistryView s) =>
        "templates registry_digest=" + t.RegistryDigest +
        " · templates=" + t.TemplateCount + " · conflicts=" + t.ConflictsCount + " · invalid=" + t.InvalidCount +
        " · samples registry_digest=" + s.RegistryDigest +
        " · samples=" + s.SampleCount + " · conflicts=" + s.ConflictsCount + " · invalid=" + s.InvalidCount;

    public static string LoadedStatus(int templateCount, int sampleCount) =>
        CoreUxText.Format("UxCode_FormTemplate_LoadedStatusFormat", templateCount, sampleCount);

    public static string TemplateDetail(FormTemplateDetailView v)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_TemplateDetailHeaderFormat", v.Id, v.Version, v.Title) + "\n");
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_TemplateDetailFormLineFormat", v.FormId, v.FormVersion, v.FormDigest, v.TemplateDigest) + "\n");
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_TemplateDetailSourceLineFormat", v.Source.Kind, v.Source.PackId, v.Source.Path) + "\n");
        sb.Append("starter.title=" + v.Starter.Title + " · target_formats=" + v.Starter.TargetFormatsText + " · recipe=" + v.Starter.RecipeId + "@" + v.Starter.RecipeVersion + "\n");
        sb.Append(CoreUxText.Get("UxCode_FormTemplate_TemplateDetailUnitsHeader") + "\n");
        foreach (var u in v.Units)
            sb.Append(CoreUxText.Format("UxCode_FormTemplate_TemplateDetailUnitLineFormat", u.UnitId, u.Required, u.Prompt) + "\n");
        sb.Append("form_check: passed=" + v.FormCheckPassed + " · check_digest=" + v.FormCheckDigest + "\n");
        sb.Append(CoreUxText.Get("UxCode_FormTemplate_TemplateDetailRelatedSamples"));
        if (v.Samples.Count == 0)
            sb.Append(CoreUxText.Get("UxCode_FormTemplate_TemplateDetailNoSamples"));
        else
            sb.Append(string.Join(", ", v.Samples.Select(s => s.Id + "(" + Short(s.SampleDigest) + ")")));
        return sb.ToString();
    }

    public static string TemplateDetailDigest(FormTemplateDetailView v) =>
        "template_digest=" + v.TemplateDigest + " · registry_digest=" + v.RegistryDigest;

    public static string SampleDetail(FormSampleDetailView v)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_SampleDetailHeaderFormat", v.Id, v.Title) + "\n");
        sb.Append("form=" + v.FormId + "@" + v.FormVersion + " · template=" + v.TemplateId + " · template_digest=" + v.TemplateDigest + " · sample_digest=" + v.SampleDigest + "\n");
        sb.Append("order=" + v.Order.Id + " · state=" + v.Order.State + " · title=" + v.Order.Title +
            " · delivery_form=" + v.Order.DeliveryFormId + " · inputs=" + v.Order.InputCount + "\n");
        sb.Append("form_origin: kind=" + v.Order.FormOriginKind + " · template=" + v.Order.FormOriginTemplateId + "@" + v.Order.FormOriginTemplateVersion + " · template_digest=" + v.Order.FormOriginTemplateDigest + "\n");
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_SampleDetailDocumentLineFormat", v.Document.Title, v.Document.Markdown.Length) + "\n");
        sb.Append("expected: form_check=" + v.Expected.FormCheck + " · can_build=" + v.Expected.CanBuild + " · export_formats=" + v.Expected.ExportFormats + "\n");
        foreach (var o in v.Expected.Outputs)
            sb.Append("  output " + o.Format + " name=" + o.Name + " bytes=" + o.Bytes + " sha256=" + o.Sha256 + "\n");
        return sb.ToString();
    }

    public static string SampleDetailDigest(FormSampleDetailView v) =>
        "sample_digest=" + v.SampleDigest + " · registry_digest=" + v.RegistryDigest;

    public static string TemplateStartStatus(FormTemplateStartView v) =>
        CoreUxText.Format("UxCode_FormTemplate_TemplateStartStatusFormat", v.OrderId, v.Path, v.FormId, v.FormVersion);

    public static string TemplateStartDigest(FormTemplateStartView v) =>
        "order_id=" + v.OrderId + " · template_digest=" + v.TemplateDigest +
        " · form_digest=" + v.FormDigest + " · path=" + v.Path;

    public static string SampleOpenStatus(FormSampleOpenView v) =>
        v.Already ? CoreUxText.Format("UxCode_FormTemplate_SampleOpenAlreadyFormat", v.OrderId, v.Path)
                  : CoreUxText.Format("UxCode_FormTemplate_SampleOpenFormat", v.OrderId, v.Path);

    public static string SampleOpenDigest(FormSampleOpenView v) =>
        "sample_digest=" + v.SampleDigest + " · order_id=" + v.OrderId + " · path=" + v.Path;

    public static string VerifyIssueLine(FormVerifyIssueView it) =>
        CoreUxText.Format("UxCode_FormTemplate_VerifyIssueLineFormat", it.Code, it.Path, it.Message, it.Fix);

    public static string VerifyDetail(FormSampleVerifyView v)
    {
        var sb = new StringBuilder();
        var verdict = v.Passed ? CoreUxText.Get("UxCode_FormTemplate_VerifyPassedWord") : CoreUxText.Get("UxCode_FormTemplate_VerifyFailedWord");
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_VerifyDetailHeaderFormat", v.SampleId, verdict) + "\n");
        sb.Append("open: valid=" + v.Open.Valid + " · order=" + v.Open.OrderId + " · title=" + v.Open.Title + " · state=" + v.Open.State + " · form=" + v.Open.DeliveryFormId + "\n");
        sb.Append("form_check: passed=" + v.FormCheck.Passed + " · check_digest=" + v.FormCheck.CheckDigest + "\n");
        sb.Append("can_build: verdict=" + v.CanBuild.Verdict + " · passed=" + v.CanBuild.Passed + " · witness=" + v.CanBuild.WitnessPresent + " · can_build_digest=" + v.CanBuild.CanBuildDigest + "\n");
        sb.Append("export: passed=" + v.Export.Passed + "\n");
        foreach (var f in v.Export.Formats)
            sb.Append("  " + f.Format + " ok=" + f.Ok + " · actual_sha256=" + f.ActualSha256 + " · bytes=" + f.ActualBytes + " · manifest_sha256=" + f.ManifestSha256 + " · expected_matches=" + f.ExpectedMatches + "\n");
        return sb.ToString();
    }

    public static string VerifyStatus(FormSampleVerifyView v) =>
        v.Passed
            ? CoreUxText.Get("UxCode_FormTemplate_VerifyPassedStatus")
            : CoreUxText.Format("UxCode_FormTemplate_VerifyFailedStatusFormat", v.IssueCount);

    public static string VerifyDigest(FormSampleVerifyView v) =>
        "verify_digest=" + v.VerifyDigest + " · sample_digest=" + v.SampleDigest + " · can_build_digest=" + v.CanBuild.CanBuildDigest;

    public static string ExportDetail(FormSampleExportView v)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Format("UxCode_FormTemplate_ExportDetailHeaderFormat", v.SampleId, v.OutDir, v.Format, v.ExpectedMatches) + "\n");
        sb.Append("manifest: " + v.ManifestPath + " · manifest_sha256=" + v.ManifestSha256 + "\n");
        foreach (var f in v.Files)
            sb.Append("  " + f.Name + " · sha256=" + f.Sha256 + " · bytes=" + f.Bytes + " · path=" + f.Path + "\n");
        return sb.ToString();
    }

    public static string ExportStatus(FormSampleExportView v) =>
        CoreUxText.Format("UxCode_FormTemplate_ExportStatusFormat", v.ExpectedMatches);

    public static string ExportDigest(FormSampleExportView v) =>
        "export_digest=" + v.ExportDigest + " · manifest_sha256=" + v.ManifestSha256 +
        " · sample_digest=" + v.SampleDigest + " · out_dir=" + v.OutDir;

    public static string SelectExportFormat(FormSampleCardView? sample) =>
        sample is not null && sample.ExportFormats.Count > 0 ? sample.ExportFormats[0] : "md";
}
