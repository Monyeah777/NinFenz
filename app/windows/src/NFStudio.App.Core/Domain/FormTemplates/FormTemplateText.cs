using System.Text;

namespace NFStudio.App.Core.Domain.FormTemplates;

/// <summary>A-02：FormTemplatePage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。</summary>
public static class FormTemplateText
{
    public static string Short(string? value)
    {
        var s = value ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string ConflictLine(FormRegistryConflictView c) =>
        "CONFLICT [" + c.Kind + "] " + c.Id + " · " + c.Message + " → 修复：" + c.Fix;

    public static string InvalidLine(FormRegistryInvalidView v) =>
        "INVALID " + v.Path + " · [" + v.Code + "] " + v.Message + " → 修复：" + v.Fix;

    public static string TemplateLine(FormTemplateCardView t) =>
        t.Id + "@" + t.Version + " · " + t.Title +
        " · form=" + t.FormId + "@" + t.FormVersion +
        " · source=" + t.Source.Kind +
        (t.Source.PackId.Length > 0 && t.Source.PackId != "builtin" ? ":" + t.Source.PackId : "") +
        " · template_digest=" + Short(t.TemplateDigest);

    public static string MissingTemplateLine(FormRegistryMissingView m) =>
        "缺模板：形态 " + m.FormId + "@" + m.FormVersion +
        "（可放 <root>/domain_packs/installed/<pack>/templates/*.json）";

    public static string SampleLine(FormSampleCardView s) =>
        s.Id + " · " + s.Title + " · form=" + s.FormId +
        " · template=" + s.TemplateId + " · order=" + s.OrderId +
        " · formats=" + s.FormatsText +
        " · sample_digest=" + Short(s.SampleDigest) + " · source=" + s.SourceKind;

    public static string MissingSampleForFormLine(FormRegistryMissingView m) =>
        "缺样例：形态 " + m.FormId + "@" + m.FormVersion;

    public static string MissingSampleForTemplateLine(FormRegistryMissingView m) =>
        "缺样例：模板 " + m.TemplateId + "@" + m.Version;

    public static string RegistryDigestLine(FormTemplateRegistryView t, FormSampleRegistryView s) =>
        "templates registry_digest=" + t.RegistryDigest +
        " · templates=" + t.TemplateCount + " · conflicts=" + t.ConflictsCount + " · invalid=" + t.InvalidCount +
        " · samples registry_digest=" + s.RegistryDigest +
        " · samples=" + s.SampleCount + " · conflicts=" + s.ConflictsCount + " · invalid=" + s.InvalidCount;

    public static string LoadedStatus(int templateCount, int sampleCount) =>
        "已加载：templates=" + templateCount + " · samples=" + sampleCount +
        "（只读；选模板可看 units/starter，勾选确认后可「以此形态开一单」；样例可打开/验证/导出）";

    public static string TemplateDetail(FormTemplateDetailView v)
    {
        var sb = new StringBuilder();
        sb.Append("模板 " + v.Id + "@" + v.Version + " · " + v.Title + "\n");
        sb.Append("所属形态=" + v.FormId + "@" + v.FormVersion + " · form_digest=" + v.FormDigest + " · template_digest=" + v.TemplateDigest + "\n");
        sb.Append("来源=" + v.Source.Kind + ":" + v.Source.PackId + " · path=" + v.Source.Path + "\n");
        sb.Append("starter.title=" + v.Starter.Title + " · target_formats=" + v.Starter.TargetFormatsText + " · recipe=" + v.Starter.RecipeId + "@" + v.Starter.RecipeVersion + "\n");
        sb.Append("填写单元（按形态顺序）：\n");
        foreach (var u in v.Units)
            sb.Append("  - " + u.UnitId + "（required=" + u.Required + "）：" + u.Prompt + "\n");
        sb.Append("form_check: passed=" + v.FormCheckPassed + " · check_digest=" + v.FormCheckDigest + "\n");
        sb.Append("关联样例：");
        if (v.Samples.Count == 0)
            sb.Append("（无：缺样例显式提示）");
        else
            sb.Append(string.Join(", ", v.Samples.Select(s => s.Id + "(" + Short(s.SampleDigest) + ")")));
        return sb.ToString();
    }

    public static string TemplateDetailDigest(FormTemplateDetailView v) =>
        "template_digest=" + v.TemplateDigest + " · registry_digest=" + v.RegistryDigest;

    public static string SampleDetail(FormSampleDetailView v)
    {
        var sb = new StringBuilder();
        sb.Append("样例 " + v.Id + " · " + v.Title + "\n");
        sb.Append("form=" + v.FormId + "@" + v.FormVersion + " · template=" + v.TemplateId + " · template_digest=" + v.TemplateDigest + " · sample_digest=" + v.SampleDigest + "\n");
        sb.Append("order=" + v.Order.Id + " · state=" + v.Order.State + " · title=" + v.Order.Title +
            " · delivery_form=" + v.Order.DeliveryFormId + " · inputs=" + v.Order.InputCount + "\n");
        sb.Append("form_origin: kind=" + v.Order.FormOriginKind + " · template=" + v.Order.FormOriginTemplateId + "@" + v.Order.FormOriginTemplateVersion + " · template_digest=" + v.Order.FormOriginTemplateDigest + "\n");
        sb.Append("document: " + v.Document.Title + " · markdown 字数=" + v.Document.Markdown.Length + "\n");
        sb.Append("expected: form_check=" + v.Expected.FormCheck + " · can_build=" + v.Expected.CanBuild + " · export_formats=" + v.Expected.ExportFormats + "\n");
        foreach (var o in v.Expected.Outputs)
            sb.Append("  output " + o.Format + " name=" + o.Name + " bytes=" + o.Bytes + " sha256=" + o.Sha256 + "\n");
        return sb.ToString();
    }

    public static string SampleDetailDigest(FormSampleDetailView v) =>
        "sample_digest=" + v.SampleDigest + " · registry_digest=" + v.RegistryDigest;

    public static string TemplateStartStatus(FormTemplateStartView v) =>
        "已以此形态开一单：order_id=" + v.OrderId + " · path=" + v.Path +
        " · delivery_form=" + v.FormId + "@" + v.FormVersion +
        " · 模板只读未改（可点「打开订单列表」查看/继续）";

    public static string TemplateStartDigest(FormTemplateStartView v) =>
        "order_id=" + v.OrderId + " · template_digest=" + v.TemplateDigest +
        " · form_digest=" + v.FormDigest + " · path=" + v.Path;

    public static string SampleOpenStatus(FormSampleOpenView v) =>
        (v.Already ? "样例订单已存在（already，幂等，未覆盖）：" : "已打开样例订单：") +
        v.OrderId + " → " + v.Path + "（可点「打开订单列表」或 nf order show）";

    public static string SampleOpenDigest(FormSampleOpenView v) =>
        "sample_digest=" + v.SampleDigest + " · order_id=" + v.OrderId + " · path=" + v.Path;

    public static string VerifyIssueLine(FormVerifyIssueView it) =>
        "[" + it.Code + "] path=" + it.Path + " · " + it.Message + " → 修复：" + it.Fix;

    public static string VerifyDetail(FormSampleVerifyView v)
    {
        var sb = new StringBuilder();
        sb.Append("样例验证 " + v.SampleId + "：" + (v.Passed ? "通过" : "不通过") + "\n");
        sb.Append("open: valid=" + v.Open.Valid + " · order=" + v.Open.OrderId + " · title=" + v.Open.Title + " · state=" + v.Open.State + " · form=" + v.Open.DeliveryFormId + "\n");
        sb.Append("form_check: passed=" + v.FormCheck.Passed + " · check_digest=" + v.FormCheck.CheckDigest + "\n");
        sb.Append("can_build: verdict=" + v.CanBuild.Verdict + " · passed=" + v.CanBuild.Passed + " · witness=" + v.CanBuild.WitnessPresent + " · can_build_digest=" + v.CanBuild.CanBuildDigest + "\n");
        sb.Append("export: passed=" + v.Export.Passed + "\n");
        foreach (var f in v.Export.Formats)
            sb.Append("  " + f.Format + " ok=" + f.Ok + " · actual_sha256=" + f.ActualSha256 + " · bytes=" + f.ActualBytes + " · manifest_sha256=" + f.ManifestSha256 + " · expected_matches=" + f.ExpectedMatches + "\n");
        return sb.ToString();
    }

    public static string VerifyStatus(FormSampleVerifyView v) =>
        v.Passed ? "样例验证通过：可打开 + form-check + 真实 can-build + 真实导出与 expected 一致"
                 : "样例验证不通过（issues=" + v.IssueCount + "；见列表与修复）";

    public static string VerifyDigest(FormSampleVerifyView v) =>
        "verify_digest=" + v.VerifyDigest + " · sample_digest=" + v.SampleDigest + " · can_build_digest=" + v.CanBuild.CanBuildDigest;

    public static string ExportDetail(FormSampleExportView v)
    {
        var sb = new StringBuilder();
        sb.Append("样例导出成功：" + v.SampleId + " → " + v.OutDir + " · format=" + v.Format + " · expected_matches=" + v.ExpectedMatches + "\n");
        sb.Append("manifest: " + v.ManifestPath + " · manifest_sha256=" + v.ManifestSha256 + "\n");
        foreach (var f in v.Files)
            sb.Append("  " + f.Name + " · sha256=" + f.Sha256 + " · bytes=" + f.Bytes + " · path=" + f.Path + "\n");
        return sb.ToString();
    }

    public static string ExportStatus(FormSampleExportView v) =>
        "样例导出成功：文件+manifest 已落盘（expected_matches=" + v.ExpectedMatches + "）";

    public static string ExportDigest(FormSampleExportView v) =>
        "export_digest=" + v.ExportDigest + " · manifest_sha256=" + v.ManifestSha256 +
        " · sample_digest=" + v.SampleDigest + " · out_dir=" + v.OutDir;

    public static string SelectExportFormat(FormSampleCardView? sample) =>
        sample is not null && sample.ExportFormats.Count > 0 ? sample.ExportFormats[0] : "md";
}
