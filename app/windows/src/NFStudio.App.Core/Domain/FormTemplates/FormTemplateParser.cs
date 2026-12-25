using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.FormTemplates;

/// <summary>A-02：核心响应 -> typed view 的唯一边界；结果不是对象/缺少必需对象时返回 null，由页面沿用旧 Err 文案。</summary>
public static class FormTemplateParser
{
    public static FormTemplateRegistryView? TemplateRegistry(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var templates = new List<FormTemplateCardView>();
        foreach (var t in FormTemplateJson.ObjectItems(r, "templates"))
            templates.Add(ReadTemplateCard(t));
        return new FormTemplateRegistryView
        {
            Templates = templates,
            Conflicts = ReadConflicts(r, "conflicts"),
            Invalid = ReadInvalid(r, "invalid"),
            FormsWithoutTemplate = ReadMissing(r, "forms_without_template"),
            TemplateCount = FormTemplateJson.ArrayCount(r, "templates"),
            RegistryDigest = FormTemplateJson.Text(r, "registry_digest"),
            ConflictsCount = FormTemplateJson.Text(FormTemplateJson.Object(r, "counts"), "conflicts"),
            InvalidCount = FormTemplateJson.Text(FormTemplateJson.Object(r, "counts"), "invalid"),
        };
    }

    public static FormSampleRegistryView? SampleRegistry(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var samples = new List<FormSampleCardView>();
        foreach (var s in FormTemplateJson.ObjectItems(r, "samples"))
            samples.Add(ReadSampleCard(s));
        return new FormSampleRegistryView
        {
            Samples = samples,
            Conflicts = ReadConflicts(r, "conflicts"),
            Invalid = ReadInvalid(r, "invalid"),
            FormsWithoutSample = ReadMissing(r, "forms_without_sample"),
            TemplatesWithoutSample = ReadMissing(r, "templates_without_sample"),
            SampleCount = FormTemplateJson.ArrayCount(r, "samples"),
            RegistryDigest = FormTemplateJson.Text(r, "registry_digest"),
            ConflictsCount = FormTemplateJson.Text(FormTemplateJson.Object(r, "counts"), "conflicts"),
            InvalidCount = FormTemplateJson.Text(FormTemplateJson.Object(r, "counts"), "invalid"),
        };
    }

    public static FormTemplateDetailView? TemplateShow(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var template = FormTemplateJson.Object(r, "template");
        if (template is null) return null;
        var t = template.Value;
        var starter = FormTemplateJson.Object(t, "starter");
        var units = new List<FormTemplateUnitView>();
        foreach (var u in FormTemplateJson.ObjectItems(t, "units"))
            units.Add(new FormTemplateUnitView
            {
                UnitId = FormTemplateJson.Text(u, "unit_id"),
                Required = FormTemplateJson.Text(u, "required"),
                Prompt = FormTemplateJson.Text(u, "prompt"),
            });
        var samples = new List<FormRelatedSampleView>();
        foreach (var s in FormTemplateJson.ObjectItems(r, "samples"))
            samples.Add(new FormRelatedSampleView
            {
                Id = FormTemplateJson.Text(s, "id"),
                SampleDigest = FormTemplateJson.Text(s, "sample_digest"),
            });
        var formCheck = FormTemplateJson.Object(r, "form_check");
        return new FormTemplateDetailView
        {
            Id = FormTemplateJson.Text(t, "id"),
            Version = FormTemplateJson.Text(t, "version"),
            Title = FormTemplateJson.Text(t, "title"),
            FormId = FormTemplateJson.Text(t, "form_id"),
            FormVersion = FormTemplateJson.Text(t, "form_version"),
            FormDigest = FormTemplateJson.Text(t, "form_digest"),
            TemplateDigest = FormTemplateJson.Text(t, "template_digest"),
            Source = ReadSource(t),
            Starter = new FormTemplateStarterView
            {
                Title = FormTemplateJson.Text(starter, "title"),
                TargetFormatsText = FormTemplateJson.Text(starter, "target_formats"),
                RecipeId = FormTemplateJson.Text(starter, "recipe_id"),
                RecipeVersion = FormTemplateJson.Text(starter, "recipe_version"),
            },
            Units = units,
            FormCheckPassed = FormTemplateJson.Text(formCheck, "passed"),
            FormCheckDigest = FormTemplateJson.Text(formCheck, "check_digest"),
            Samples = samples,
            RegistryDigest = FormTemplateJson.Text(r, "registry_digest"),
        };
    }

    public static FormSampleDetailView? SampleShow(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var sample = FormTemplateJson.Object(r, "sample");
        if (sample is null) return null;
        var s = sample.Value;
        var order = FormTemplateJson.Object(s, "order");
        var origin = FormTemplateJson.Object(order, "form_origin");
        var document = FormTemplateJson.Object(s, "document");
        var expected = FormTemplateJson.Object(s, "expected");
        var outputs = new List<FormSampleOutputView>();
        foreach (var o in FormTemplateJson.ObjectItems(expected, "outputs"))
            outputs.Add(new FormSampleOutputView
            {
                Format = FormTemplateJson.Text(o, "format"),
                Name = FormTemplateJson.Text(o, "name"),
                Bytes = FormTemplateJson.Text(o, "bytes"),
                Sha256 = FormTemplateJson.Text(o, "sha256"),
            });
        return new FormSampleDetailView
        {
            Id = FormTemplateJson.Text(s, "id"),
            Title = FormTemplateJson.Text(s, "title"),
            FormId = FormTemplateJson.Text(s, "form_id"),
            FormVersion = FormTemplateJson.Text(s, "form_version"),
            TemplateId = FormTemplateJson.Text(s, "template_id"),
            TemplateDigest = FormTemplateJson.Text(s, "template_digest"),
            SampleDigest = FormTemplateJson.Text(s, "sample_digest"),
            Order = new FormSampleOrderView
            {
                Id = FormTemplateJson.Text(order, "id"),
                State = FormTemplateJson.Text(order, "state"),
                Title = FormTemplateJson.Text(order, "title"),
                DeliveryFormId = FormTemplateJson.Text(FormTemplateJson.Object(order, "delivery_form"), "id"),
                InputCount = FormTemplateJson.ArrayCount(order, "inputs"),
                FormOriginKind = FormTemplateJson.Text(origin, "kind"),
                FormOriginTemplateId = FormTemplateJson.Text(origin, "template_id"),
                FormOriginTemplateVersion = FormTemplateJson.Text(origin, "template_version"),
                FormOriginTemplateDigest = FormTemplateJson.Text(origin, "template_digest"),
            },
            Document = new FormSampleDocumentView
            {
                Title = FormTemplateJson.Text(document, "title"),
                Markdown = FormTemplateJson.Text(document, "markdown"),
            },
            Expected = new FormSampleExpectedView
            {
                FormCheck = FormTemplateJson.Text(expected, "form_check"),
                CanBuild = FormTemplateJson.Text(expected, "can_build"),
                ExportFormats = FormTemplateJson.Text(expected, "export_formats"),
                Outputs = outputs,
            },
            RegistryDigest = FormTemplateJson.Text(r, "registry_digest"),
        };
    }

    public static FormTemplateStartView? TemplateStart(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new FormTemplateStartView
        {
            OrderId = FormTemplateJson.Text(r, "order_id"),
            Path = FormTemplateJson.Text(r, "path"),
            FormId = FormTemplateJson.Text(r, "form_id"),
            FormVersion = FormTemplateJson.Text(r, "form_version"),
            TemplateDigest = FormTemplateJson.Text(r, "template_digest"),
            FormDigest = FormTemplateJson.Text(r, "form_digest"),
        };
    }

    public static FormSampleOpenView? SampleOpen(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new FormSampleOpenView
        {
            Already = FormTemplateJson.IsTrue(r, "already"),
            OrderId = FormTemplateJson.Text(r, "order_id"),
            Path = FormTemplateJson.Text(r, "path"),
            SampleDigest = FormTemplateJson.Text(r, "sample_digest"),
        };
    }

    public static FormSampleVerifyView? SampleVerify(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var export = FormTemplateJson.Object(r, "export");
        return new FormSampleVerifyView
        {
            Passed = FormTemplateJson.IsTrue(r, "passed"),
            SampleId = FormTemplateJson.Text(r, "sample_id"),
            SampleDigest = FormTemplateJson.Text(r, "sample_digest"),
            VerifyDigest = FormTemplateJson.Text(r, "verify_digest"),
            IssueCount = FormTemplateJson.ArrayCount(r, "issues"),
            Issues = ReadVerifyIssues(r),
            Open = ReadVerifyOpen(FormTemplateJson.Object(r, "open")),
            FormCheck = ReadVerifyFormCheck(FormTemplateJson.Object(r, "form_check")),
            CanBuild = ReadVerifyCanBuild(FormTemplateJson.Object(r, "can_build")),
            Export = ReadVerifyExport(export),
        };
    }

    private static List<FormVerifyIssueView> ReadVerifyIssues(JsonElement r)
    {
        var issues = new List<FormVerifyIssueView>();
        foreach (var it in FormTemplateJson.ObjectItems(r, "issues"))
            issues.Add(new FormVerifyIssueView
            {
                Code = FormTemplateJson.Text(it, "code"),
                Path = FormTemplateJson.Text(it, "path"),
                Message = FormTemplateJson.Text(it, "message"),
                Fix = FormTemplateJson.Text(it, "fix"),
            });
        return issues;
    }

    private static FormVerifyOpenView ReadVerifyOpen(JsonElement? open) => new()
    {
        Valid = FormTemplateJson.Text(open, "valid"),
        OrderId = FormTemplateJson.Text(open, "order_id"),
        Title = FormTemplateJson.Text(open, "title"),
        State = FormTemplateJson.Text(open, "state"),
        DeliveryFormId = FormTemplateJson.Text(FormTemplateJson.Object(open, "delivery_form"), "id"),
    };

    private static FormVerifyFormCheckView ReadVerifyFormCheck(JsonElement? formCheck) => new()
    {
        Passed = FormTemplateJson.Text(formCheck, "passed"),
        CheckDigest = FormTemplateJson.Text(formCheck, "check_digest"),
    };

    private static FormVerifyCanBuildView ReadVerifyCanBuild(JsonElement? canBuild) => new()
    {
        Verdict = FormTemplateJson.Text(canBuild, "verdict"),
        Passed = FormTemplateJson.Text(canBuild, "passed"),
        WitnessPresent = FormTemplateJson.Text(canBuild, "witness_present"),
        CanBuildDigest = FormTemplateJson.Text(canBuild, "can_build_digest"),
    };

    private static FormVerifyExportView ReadVerifyExport(JsonElement? export) => new()
    {
        Passed = FormTemplateJson.Text(export, "passed"),
        Formats = ReadVerifyFormats(export),
    };

    private static List<FormVerifyFormatView> ReadVerifyFormats(JsonElement? export)
    {
        var formats = new List<FormVerifyFormatView>();
        foreach (var f in FormTemplateJson.ObjectItems(export, "formats"))
            formats.Add(new FormVerifyFormatView
            {
                Format = FormTemplateJson.Text(f, "format"),
                Ok = FormTemplateJson.Text(f, "ok"),
                ActualSha256 = FormTemplateJson.Text(f, "actual_sha256"),
                ActualBytes = FormTemplateJson.Text(f, "actual_bytes"),
                ManifestSha256 = FormTemplateJson.Text(f, "manifest_sha256"),
                ExpectedMatches = FormTemplateJson.Text(f, "expected_matches"),
            });
        return formats;
    }

    public static FormSampleExportView? SampleExport(CoreResponse response)
    {
        var root = FormTemplateJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var files = new List<FormSampleExportFileView>();
        foreach (var f in FormTemplateJson.ObjectItems(r, "files"))
            files.Add(new FormSampleExportFileView
            {
                Name = FormTemplateJson.Text(f, "name"),
                Sha256 = FormTemplateJson.Text(f, "sha256"),
                Bytes = FormTemplateJson.Text(f, "bytes"),
                Path = FormTemplateJson.Text(f, "path"),
            });
        return new FormSampleExportView
        {
            SampleId = FormTemplateJson.Text(r, "sample_id"),
            OutDir = FormTemplateJson.Text(r, "out_dir"),
            Format = FormTemplateJson.Text(r, "format"),
            ExpectedMatches = FormTemplateJson.Text(r, "expected_matches"),
            ManifestPath = FormTemplateJson.Text(r, "manifest_path"),
            ManifestSha256 = FormTemplateJson.Text(r, "manifest_sha256"),
            ExportDigest = FormTemplateJson.Text(r, "export_digest"),
            SampleDigest = FormTemplateJson.Text(r, "sample_digest"),
            Files = files,
        };
    }

    private static FormTemplateCardView ReadTemplateCard(JsonElement t)
    {
        var src = FormTemplateJson.Object(t, "source");
        return new FormTemplateCardView
        {
            Id = FormTemplateJson.Text(t, "id"),
            Version = FormTemplateJson.Text(t, "version"),
            Title = FormTemplateJson.Text(t, "title"),
            FormId = FormTemplateJson.Text(t, "form_id"),
            FormVersion = FormTemplateJson.Text(t, "form_version"),
            TemplateDigest = FormTemplateJson.Text(t, "template_digest"),
            Source = new FormTemplateSourceView
            {
                Kind = FormTemplateJson.Text(src, "kind"),
                PackId = FormTemplateJson.Text(src, "pack_id"),
                Path = FormTemplateJson.Text(src, "path"),
            },
        };
    }

    private static FormSampleCardView ReadSampleCard(JsonElement s)
    {
        var expected = FormTemplateJson.Object(s, "expected");
        var src = FormTemplateJson.Object(s, "source");
        return new FormSampleCardView
        {
            Id = FormTemplateJson.Text(s, "id"),
            Title = FormTemplateJson.Text(s, "title"),
            FormId = FormTemplateJson.Text(s, "form_id"),
            TemplateId = FormTemplateJson.Text(s, "template_id"),
            OrderId = FormTemplateJson.Text(s, "order_id"),
            FormatsText = FormTemplateJson.Text(expected, "export_formats"),
            ExportFormats = FormTemplateJson.TextItems(expected, "export_formats"),
            SampleDigest = FormTemplateJson.Text(s, "sample_digest"),
            SourceKind = FormTemplateJson.Text(src, "kind"),
        };
    }

    private static FormTemplateSourceView ReadSource(JsonElement t)
    {
        var src = FormTemplateJson.Object(t, "source");
        return new FormTemplateSourceView
        {
            Kind = FormTemplateJson.Text(src, "kind"),
            PackId = FormTemplateJson.Text(src, "pack_id"),
            Path = FormTemplateJson.Text(src, "path"),
        };
    }

    private static List<FormRegistryConflictView> ReadConflicts(JsonElement r, string name)
    {
        var list = new List<FormRegistryConflictView>();
        foreach (var c in FormTemplateJson.ObjectItems(r, name))
            list.Add(new FormRegistryConflictView
            {
                Id = FormTemplateJson.Text(c, "id"),
                Kind = FormTemplateJson.Text(c, "kind"),
                Message = FormTemplateJson.Text(c, "message"),
                Fix = FormTemplateJson.Text(c, "fix"),
            });
        return list;
    }

    private static List<FormRegistryInvalidView> ReadInvalid(JsonElement r, string name)
    {
        var list = new List<FormRegistryInvalidView>();
        foreach (var v in FormTemplateJson.ObjectItems(r, name))
            list.Add(new FormRegistryInvalidView
            {
                Path = FormTemplateJson.Text(v, "path"),
                Code = FormTemplateJson.Text(v, "code"),
                Message = FormTemplateJson.Text(v, "message"),
                Fix = FormTemplateJson.Text(v, "fix"),
            });
        return list;
    }

    private static List<FormRegistryMissingView> ReadMissing(JsonElement r, string name)
    {
        var list = new List<FormRegistryMissingView>();
        foreach (var m in FormTemplateJson.ObjectItems(r, name))
            list.Add(new FormRegistryMissingView
            {
                FormId = FormTemplateJson.Text(m, "form_id"),
                FormVersion = FormTemplateJson.Text(m, "form_version"),
                TemplateId = FormTemplateJson.Text(m, "template_id"),
                Version = FormTemplateJson.Text(m, "version"),
            });
        return list;
    }
}
