using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.SlotTasks;

/// <summary>A-02：核心响应 -> typed view 的唯一边界；结果不是对象/缺少必需对象时返回 null，由页面沿用旧 Err 文案。</summary>
public static class SlotTaskParser
{
    public static SlotTaskSlotsView? Slots(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var slots = new List<SlotResolutionView>();
        foreach (var s in SlotTaskJson.ObjectItems(r, "slots")) slots.Add(ReadSlot(s));
        var graphs = new List<SlotTaskGraphView>();
        foreach (var g in SlotTaskJson.ObjectItems(r, "graphs"))
            graphs.Add(new SlotTaskGraphView
            {
                Id = SlotTaskJson.Text(g, "id"),
                Valid = SlotTaskJson.Text(g, "valid"),
                Placements = SlotTaskJson.Text(g, "placements"),
                Error = SlotTaskJson.Text(g, "error"),
            });
        return new SlotTaskSlotsView
        {
            Count = SlotTaskJson.Text(r, "count"),
            SlotsDigest = SlotTaskJson.Text(r, "slots_digest"),
            Root = SlotTaskJson.Text(r, "root"),
            Slots = slots,
            Graphs = graphs,
        };
    }

    public static SlotTaskReportView? Validate(CoreResponse response) => Report(response);

    public static SlotTaskReportView? Show(CoreResponse response) => Report(response);

    private static SlotTaskReportView? Report(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new SlotTaskReportView
        {
            Valid = SlotTaskJson.Text(r, "valid"),
            TaskId = SlotTaskJson.Text(r, "task_id"),
            TaskDigest = SlotTaskJson.Text(r, "task_digest"),
            ValidateDigest = SlotTaskJson.Text(r, "validate_digest"),
            Path = SlotTaskJson.Text(r, "path"),
            Task = SlotTaskJson.Object(r, "task") is { } task ? ReadTask(task) : null,
            Slot = SlotTaskJson.Object(r, "slot") is { } slot ? ReadSlot(slot) : null,
            Issues = ReadIssues(r),
        };
    }

    public static SlotTaskCreateView? Create(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new SlotTaskCreateView
        {
            Action = SlotTaskJson.Text(r, "action"),
            Ok = SlotTaskJson.Truth(r, "ok"),
            TaskId = SlotTaskJson.Text(r, "task_id"),
            TaskDigest = SlotTaskJson.Text(r, "task_digest"),
            TaskPath = SlotTaskJson.Text(r, "task_path"),
            Already = SlotTaskJson.Text(r, "already"),
            Changed = SlotTaskJson.Text(r, "changed"),
            Task = SlotTaskJson.Object(r, "task") is { } task ? ReadTask(task) : null,
            Slot = SlotTaskJson.Object(r, "slot") is { } slot ? ReadSlot(slot) : null,
            Valid = SlotTaskJson.Text(r, "valid"),
            Issues = ReadIssues(r),
        };
    }

    public static SlotTaskListView? List(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var tasks = new List<SlotTaskListRowView>();
        foreach (var t in SlotTaskJson.ObjectItems(r, "tasks"))
            tasks.Add(new SlotTaskListRowView
            {
                Id = SlotTaskJson.Text(t, "id"),
                Accepted = SlotTaskJson.Truth(t, "accepted"),
                Path = SlotTaskJson.Text(t, "path"),
                SubmissionsCount = SlotTaskJson.Text(t, "submissions_count"),
                AcceptanceId = SlotTaskJson.Text(t, "acceptance_id"),
                Title = SlotTaskJson.Text(t, "title"),
            });
        var invalid = new List<SlotTaskInvalidView>();
        foreach (var i in SlotTaskJson.ObjectItems(r, "invalid"))
            invalid.Add(new SlotTaskInvalidView
            {
                Path = SlotTaskJson.Text(i, "path"),
                Code = SlotTaskJson.Text(i, "code"),
                Message = SlotTaskJson.Text(i, "message"),
            });
        return new SlotTaskListView
        {
            Count = SlotTaskJson.Text(r, "count"),
            ListDigest = SlotTaskJson.Text(r, "list_digest"),
            Root = SlotTaskJson.Text(r, "root"),
            Tasks = tasks,
            Invalid = invalid,
        };
    }

    public static SlotSubmissionView? Submit(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        return root is null ? null : ReadSubmission(root.Value);
    }

    private static SlotSubmissionView? ReadSubmission(JsonElement r)
    {
        if (!SlotTaskJson.HasValue(r, "status")) return null;
        var checks = new List<SlotSubmissionCheckView>();
        foreach (var c in SlotTaskJson.ObjectItems(r, "checks"))
            checks.Add(new SlotSubmissionCheckView
            {
                Id = SlotTaskJson.Text(c, "id"),
                Kind = SlotTaskJson.Text(c, "kind"),
                Verdict = SlotTaskJson.Text(c, "verdict"),
                Path = SlotTaskJson.Text(c, "path"),
                Message = SlotTaskJson.Text(c, "message"),
            });
        return new SlotSubmissionView
        {
            Status = SlotTaskJson.Text(r, "status"),
            Id = SlotTaskJson.Text(r, "id"),
            SubmissionDigest = SlotTaskJson.Text(r, "submission_digest"),
            OutputDigest = SlotTaskJson.Text(r, "output_digest"),
            TaskId = SlotTaskJson.Text(r, "task_id"),
            TaskDigest = SlotTaskJson.Text(r, "task_digest"),
            ModelJson = SlotTaskJson.TextOr(r, "model", "null"),
            Checks = checks,
            Issues = ReadIssues(r),
        };
    }

    public static SlotTaskAcceptView? Accept(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var slot = SlotTaskJson.Object(r, "slot") is { } s ? ReadSlot(s) : (SlotResolutionView?)null;
        return new SlotTaskAcceptView
        {
            Action = SlotTaskJson.Text(r, "action"),
            AcceptanceId = SlotTaskJson.Text(r, "acceptance_id"),
            AcceptanceDigest = SlotTaskJson.Text(r, "acceptance_digest"),
            SubmissionId = SlotTaskJson.Text(r, "submission_id"),
            SubmissionDigest = SlotTaskJson.Text(r, "submission_digest"),
            TaskId = SlotTaskJson.Text(r, "task_id"),
            TaskDigest = SlotTaskJson.Text(r, "task_digest"),
            Already = SlotTaskJson.Text(r, "already"),
            Changed = SlotTaskJson.Text(r, "changed"),
            SubmissionPath = SlotTaskJson.Text(r, "submission_path"),
            AcceptancePath = SlotTaskJson.Text(r, "acceptance_path"),
            SlotDigest = slot?.SlotDigest ?? "",
            Task = SlotTaskJson.Object(r, "task") is { } task ? ReadTask(task) : null,
            Slot = slot,
            Submission = ReadSubmission(r),
        };
    }

    public static SlotTaskVerifyView? Verify(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new SlotTaskVerifyView
        {
            Kind = SlotTaskJson.Text(r, "kind"),
            Ok = SlotTaskJson.Text(r, "ok"),
            Verdict = SlotTaskJson.Text(r, "verdict"),
            Digest = SlotTaskJson.Text(r, "digest"),
            DeclaredDigest = SlotTaskJson.Text(r, "declared_digest"),
            DigestMatch = SlotTaskJson.Text(r, "digest_match"),
            SchemaOk = SlotTaskJson.Text(r, "schema_ok"),
            SlotResolves = SlotTaskJson.Text(r, "slot_resolves"),
            Stale = SlotTaskJson.Text(r, "stale"),
            Checked = SlotTaskJson.Text(r, "checked"),
            VerifyDigest = SlotTaskJson.Text(r, "verify_digest"),
            Issues = ReadIssues(r),
        };
    }

    public static SlotTaskChainView? Chain(CoreResponse response)
    {
        var root = SlotTaskJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var submissions = new List<SlotChainSubmissionView>();
        foreach (var s in SlotTaskJson.ObjectItems(r, "submissions"))
            submissions.Add(new SlotChainSubmissionView
            {
                Id = SlotTaskJson.Text(s, "id"),
                Status = SlotTaskJson.Text(s, "status"),
                Valid = SlotTaskJson.Text(s, "valid"),
                OutputDigest = SlotTaskJson.Text(s, "output_digest"),
                ModelJson = SlotTaskJson.TextOr(s, "model", "null"),
                SubmittedAt = SlotTaskJson.Text(s, "submitted_at"),
                Path = SlotTaskJson.Text(s, "path"),
            });
        SlotChainAcceptanceView? acceptance = null;
        if (SlotTaskJson.Object(r, "acceptance") is { } ao)
            acceptance = new SlotChainAcceptanceView
            {
                Id = SlotTaskJson.Text(ao, "id"),
                AcceptanceDigest = SlotTaskJson.Text(ao, "acceptance_digest"),
                SubmissionId = SlotTaskJson.Text(ao, "submission_id"),
                By = SlotTaskJson.Text(ao, "by"),
                AcceptedAt = SlotTaskJson.Text(ao, "accepted_at"),
            };
        return new SlotTaskChainView
        {
            AcceptedText = SlotTaskJson.Text(r, "accepted"),
            AcceptedBool = SlotTaskJson.Truth(r, "accepted"),
            TaskId = SlotTaskJson.Text(r, "task_id"),
            TaskDigest = SlotTaskJson.Text(r, "task_digest"),
            ChainDigest = SlotTaskJson.Text(r, "chain_digest"),
            Slot = SlotTaskJson.Object(r, "slot") is { } sl ? ReadSlot(sl) : null,
            Submissions = submissions,
            Acceptance = acceptance,
            Issues = ReadIssues(r),
        };
    }

    private static SlotResolutionView ReadSlot(JsonElement s) =>
        new()
        {
            Mode = SlotTaskJson.Text(s, "mode"),
            FormId = SlotTaskJson.Text(s, "form_id"),
            UnitId = SlotTaskJson.Text(s, "unit_id"),
            Path = SlotTaskJson.Text(s, "path"),
            TemplateId = SlotTaskJson.Text(s, "template_id"),
            TemplateDigest = SlotTaskJson.Text(s, "template_digest"),
            FormDigest = SlotTaskJson.Text(s, "form_digest"),
            SlotDigest = SlotTaskJson.Text(s, "slot_digest"),
            GraphId = SlotTaskJson.Text(s, "graph_id"),
            PlacementId = SlotTaskJson.Text(s, "placement_id"),
            UnitPrompt = SlotTaskJson.Text(s, "unit_prompt"),
        };

    private static SlotTaskView ReadTask(JsonElement t)
    {
        var inputRefs = new List<SlotTaskRefView>();
        foreach (var r in SlotTaskJson.ObjectItems(t, "input_refs")) inputRefs.Add(ReadRef(r));
        var contextRefs = new List<SlotTaskRefView>();
        foreach (var r in SlotTaskJson.ObjectItems(t, "context_refs")) contextRefs.Add(ReadRef(r));
        return new SlotTaskView
        {
            Id = SlotTaskJson.Text(t, "id"),
            TaskDigest = SlotTaskJson.Text(t, "task_digest"),
            Title = SlotTaskJson.Text(t, "title"),
            Slot = ReadTaskSlot(t),
            InputRefs = inputRefs,
            ContextRefs = contextRefs,
            InputRefsCount = SlotTaskJson.ArrayCount(t, "input_refs"),
            ContextRefsCount = SlotTaskJson.ArrayCount(t, "context_refs"),
            OutputSchema = ReadOutputSchema(t),
            Constraints = ReadConstraints(t),
            Acceptances = ReadAcceptances(t),
        };
    }

    private static SlotTaskSlotRefView? ReadTaskSlot(JsonElement t)
    {
        if (SlotTaskJson.Object(t, "slot") is not { } sl) return null;
        return new SlotTaskSlotRefView
        {
            FormId = SlotTaskJson.Text(sl, "form_id"),
            UnitId = SlotTaskJson.Text(sl, "unit_id"),
            Path = SlotTaskJson.Text(sl, "path"),
            TemplateId = SlotTaskJson.Text(sl, "template_id"),
        };
    }

    private static SlotTaskOutputSchemaView? ReadOutputSchema(JsonElement t)
    {
        if (SlotTaskJson.Object(t, "output_schema") is not { } os) return null;
        var properties = new List<SlotTaskSchemaPropertyView>();
        if (SlotTaskJson.Object(os, "properties") is { } po)
            foreach (var p in po.EnumerateObject())
                properties.Add(new SlotTaskSchemaPropertyView
                {
                    Name = p.Name,
                    ValueJson = SlotTaskJson.NodeText(p.Value),
                });
        return new SlotTaskOutputSchemaView
        {
            Type = SlotTaskJson.Text(os, "type"),
            AdditionalProperties = SlotTaskJson.Text(os, "additionalProperties"),
            RequiredJson = SlotTaskJson.TextOr(os, "required", "[]"),
            Properties = properties,
        };
    }

    private static List<SlotTaskConstraintView> ReadConstraints(JsonElement t)
    {
        var constraints = new List<SlotTaskConstraintView>();
        foreach (var c in SlotTaskJson.ObjectItems(t, "constraints"))
            constraints.Add(new SlotTaskConstraintView
            {
                Kind = SlotTaskJson.Text(c, "kind"),
                Path = SlotTaskJson.Text(c, "path"),
                Value = SlotTaskJson.Text(c, "value"),
                TermsJson = SlotTaskJson.TextOr(c, "terms", ""),
                RefsJson = SlotTaskJson.TextOr(c, "refs", ""),
            });
        return constraints;
    }

    private static List<SlotTaskAcceptanceView> ReadAcceptances(JsonElement t)
    {
        var acceptances = new List<SlotTaskAcceptanceView>();
        foreach (var a in SlotTaskJson.ObjectItems(t, "acceptance"))
            acceptances.Add(new SlotTaskAcceptanceView
            {
                Id = SlotTaskJson.Text(a, "id"),
                Kind = SlotTaskJson.Text(a, "kind"),
                Path = SlotTaskJson.Text(a, "path"),
                FieldsJson = SlotTaskJson.TextOr(a, "fields", ""),
                Text = SlotTaskJson.Text(a, "text"),
            });
        return acceptances;
    }

    private static SlotTaskRefView ReadRef(JsonElement r) =>
        new()
        {
            Kind = SlotTaskJson.Text(r, "kind"),
            Id = SlotTaskJson.Text(r, "id"),
            Digest = SlotTaskJson.Text(r, "digest"),
        };

    private static List<SlotTaskIssueView> ReadIssues(JsonElement r)
    {
        var issues = new List<SlotTaskIssueView>();
        foreach (var i in SlotTaskJson.ObjectItems(r, "issues"))
            issues.Add(new SlotTaskIssueView
            {
                Severity = SlotTaskJson.Text(i, "severity"),
                Code = SlotTaskJson.Text(i, "code"),
                Path = SlotTaskJson.Text(i, "path"),
                RuleId = SlotTaskJson.Text(i, "rule_id"),
                Message = SlotTaskJson.Text(i, "message"),
                Fix = SlotTaskJson.Text(i, "fix"),
            });
        return issues;
    }
}