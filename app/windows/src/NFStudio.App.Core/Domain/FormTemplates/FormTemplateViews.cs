using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.FormTemplates;

/// <summary>A-02：FormTemplatePage 的 typed 读面。字段均为旧 PageUi.S 文本语义（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
public sealed class FormTemplateSourceView
{
    public string Kind { get; init; } = "";
    public string PackId { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class FormTemplateCardView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string TemplateDigest { get; init; } = "";
    public FormTemplateSourceView Source { get; init; } = new();
}

public sealed class FormRegistryConflictView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class FormRegistryInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class FormRegistryMissingView
{
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string TemplateId { get; init; } = "";
    public string Version { get; init; } = "";
}

public sealed class FormTemplateRegistryView
{
    public IReadOnlyList<FormTemplateCardView> Templates { get; init; } = Array.Empty<FormTemplateCardView>();
    public IReadOnlyList<FormRegistryConflictView> Conflicts { get; init; } = Array.Empty<FormRegistryConflictView>();
    public IReadOnlyList<FormRegistryInvalidView> Invalid { get; init; } = Array.Empty<FormRegistryInvalidView>();
    public IReadOnlyList<FormRegistryMissingView> FormsWithoutTemplate { get; init; } = Array.Empty<FormRegistryMissingView>();
    public int TemplateCount { get; init; }
    public string RegistryDigest { get; init; } = "";
    public string ConflictsCount { get; init; } = "";
    public string InvalidCount { get; init; } = "";
}

public sealed class FormSampleCardView
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string FormId { get; init; } = "";
    public string TemplateId { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string FormatsText { get; init; } = "";
    public IReadOnlyList<string> ExportFormats { get; init; } = Array.Empty<string>();
    public string SampleDigest { get; init; } = "";
    public string SourceKind { get; init; } = "";
}

public sealed class FormSampleRegistryView
{
    public IReadOnlyList<FormSampleCardView> Samples { get; init; } = Array.Empty<FormSampleCardView>();
    public IReadOnlyList<FormRegistryConflictView> Conflicts { get; init; } = Array.Empty<FormRegistryConflictView>();
    public IReadOnlyList<FormRegistryInvalidView> Invalid { get; init; } = Array.Empty<FormRegistryInvalidView>();
    public IReadOnlyList<FormRegistryMissingView> FormsWithoutSample { get; init; } = Array.Empty<FormRegistryMissingView>();
    public IReadOnlyList<FormRegistryMissingView> TemplatesWithoutSample { get; init; } = Array.Empty<FormRegistryMissingView>();
    public int SampleCount { get; init; }
    public string RegistryDigest { get; init; } = "";
    public string ConflictsCount { get; init; } = "";
    public string InvalidCount { get; init; } = "";
}

public sealed class FormTemplateUnitView
{
    public string UnitId { get; init; } = "";
    public string Required { get; init; } = "";
    public string Prompt { get; init; } = "";
}

public sealed class FormTemplateStarterView
{
    public string Title { get; init; } = "";
    public string TargetFormatsText { get; init; } = "";
    public string RecipeId { get; init; } = "";
    public string RecipeVersion { get; init; } = "";
}

public sealed class FormRelatedSampleView
{
    public string Id { get; init; } = "";
    public string SampleDigest { get; init; } = "";
}

public sealed class FormTemplateDetailView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Title { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string FormDigest { get; init; } = "";
    public string TemplateDigest { get; init; } = "";
    public FormTemplateSourceView Source { get; init; } = new();
    public FormTemplateStarterView Starter { get; init; } = new();
    public IReadOnlyList<FormTemplateUnitView> Units { get; init; } = Array.Empty<FormTemplateUnitView>();
    public string FormCheckPassed { get; init; } = "";
    public string FormCheckDigest { get; init; } = "";
    public IReadOnlyList<FormRelatedSampleView> Samples { get; init; } = Array.Empty<FormRelatedSampleView>();
    public string RegistryDigest { get; init; } = "";
}

public sealed class FormSampleOrderView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string Title { get; init; } = "";
    public string DeliveryFormId { get; init; } = "";
    public int InputCount { get; init; }
    public string FormOriginKind { get; init; } = "";
    public string FormOriginTemplateId { get; init; } = "";
    public string FormOriginTemplateVersion { get; init; } = "";
    public string FormOriginTemplateDigest { get; init; } = "";
}

public sealed class FormSampleDocumentView
{
    public string Title { get; init; } = "";
    public string Markdown { get; init; } = "";
}

public sealed class FormSampleOutputView
{
    public string Format { get; init; } = "";
    public string Name { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Sha256 { get; init; } = "";
}

public sealed class FormSampleExpectedView
{
    public string FormCheck { get; init; } = "";
    public string CanBuild { get; init; } = "";
    public string ExportFormats { get; init; } = "";
    public IReadOnlyList<FormSampleOutputView> Outputs { get; init; } = Array.Empty<FormSampleOutputView>();
}

public sealed class FormSampleDetailView
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string TemplateId { get; init; } = "";
    public string TemplateDigest { get; init; } = "";
    public string SampleDigest { get; init; } = "";
    public FormSampleOrderView Order { get; init; } = new();
    public FormSampleDocumentView Document { get; init; } = new();
    public FormSampleExpectedView Expected { get; init; } = new();
    public string RegistryDigest { get; init; } = "";
}

public sealed class FormTemplateStartView
{
    public string OrderId { get; init; } = "";
    public string Path { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string TemplateDigest { get; init; } = "";
    public string FormDigest { get; init; } = "";
}

public sealed class FormSampleOpenView
{
    public bool Already { get; init; }
    public string OrderId { get; init; } = "";
    public string Path { get; init; } = "";
    public string SampleDigest { get; init; } = "";
}

public sealed class FormVerifyIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class FormVerifyOpenView
{
    public string Valid { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string Title { get; init; } = "";
    public string State { get; init; } = "";
    public string DeliveryFormId { get; init; } = "";
}

public sealed class FormVerifyFormCheckView
{
    public string Passed { get; init; } = "";
    public string CheckDigest { get; init; } = "";
}

public sealed class FormVerifyCanBuildView
{
    public string Verdict { get; init; } = "";
    public string Passed { get; init; } = "";
    public string WitnessPresent { get; init; } = "";
    public string CanBuildDigest { get; init; } = "";
}

public sealed class FormVerifyFormatView
{
    public string Format { get; init; } = "";
    public string Ok { get; init; } = "";
    public string ActualSha256 { get; init; } = "";
    public string ActualBytes { get; init; } = "";
    public string ManifestSha256 { get; init; } = "";
    public string ExpectedMatches { get; init; } = "";
}

public sealed class FormVerifyExportView
{
    public string Passed { get; init; } = "";
    public IReadOnlyList<FormVerifyFormatView> Formats { get; init; } = Array.Empty<FormVerifyFormatView>();
}

public sealed class FormSampleVerifyView
{
    public bool Passed { get; init; }
    public string SampleId { get; init; } = "";
    public string SampleDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public int IssueCount { get; init; }
    public IReadOnlyList<FormVerifyIssueView> Issues { get; init; } = Array.Empty<FormVerifyIssueView>();
    public FormVerifyOpenView Open { get; init; } = new();
    public FormVerifyFormCheckView FormCheck { get; init; } = new();
    public FormVerifyCanBuildView CanBuild { get; init; } = new();
    public FormVerifyExportView Export { get; init; } = new();
}

public sealed class FormSampleExportFileView
{
    public string Name { get; init; } = "";
    public string Sha256 { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class FormSampleExportView
{
    public string SampleId { get; init; } = "";
    public string OutDir { get; init; } = "";
    public string Format { get; init; } = "";
    public string ExpectedMatches { get; init; } = "";
    public string ManifestPath { get; init; } = "";
    public string ManifestSha256 { get; init; } = "";
    public string ExportDigest { get; init; } = "";
    public string SampleDigest { get; init; } = "";
    public IReadOnlyList<FormSampleExportFileView> Files { get; init; } = Array.Empty<FormSampleExportFileView>();
}
