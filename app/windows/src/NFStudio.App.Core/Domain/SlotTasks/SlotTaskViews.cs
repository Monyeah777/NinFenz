using System;
using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.SlotTasks;

/// <summary>A-02：SlotTasksPage 的 typed 读面。字段均为旧 PageUi.S 文本语义（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
public sealed class SlotResolutionView
{
    public string Mode { get; init; } = "";
    public string FormId { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string TemplateId { get; init; } = "";
    public string TemplateDigest { get; init; } = "";
    public string FormDigest { get; init; } = "";
    public string SlotDigest { get; init; } = "";
    public string GraphId { get; init; } = "";
    public string PlacementId { get; init; } = "";
    public string UnitPrompt { get; init; } = "";
}

public sealed class SlotTaskSlotRefView
{
    public string FormId { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string TemplateId { get; init; } = "";
}

public sealed class SlotTaskRefView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed class SlotTaskSchemaPropertyView
{
    public string Name { get; init; } = "";
    public string ValueJson { get; init; } = "";
}

public sealed class SlotTaskOutputSchemaView
{
    public string Type { get; init; } = "";
    public string AdditionalProperties { get; init; } = "";
    public string RequiredJson { get; init; } = "[]";
    public IReadOnlyList<SlotTaskSchemaPropertyView> Properties { get; init; } = Array.Empty<SlotTaskSchemaPropertyView>();
}

public sealed class SlotTaskConstraintView
{
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string Value { get; init; } = "";
    public string TermsJson { get; init; } = "";
    public string RefsJson { get; init; } = "";
}

public sealed class SlotTaskAcceptanceView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string FieldsJson { get; init; } = "";
    public string Text { get; init; } = "";
}

public sealed class SlotTaskView
{
    public string Id { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string Title { get; init; } = "";
    public SlotTaskSlotRefView? Slot { get; init; }
    public IReadOnlyList<SlotTaskRefView> InputRefs { get; init; } = Array.Empty<SlotTaskRefView>();
    public IReadOnlyList<SlotTaskRefView> ContextRefs { get; init; } = Array.Empty<SlotTaskRefView>();
    public int InputRefsCount { get; init; }
    public int ContextRefsCount { get; init; }
    public SlotTaskOutputSchemaView? OutputSchema { get; init; }
    public IReadOnlyList<SlotTaskConstraintView> Constraints { get; init; } = Array.Empty<SlotTaskConstraintView>();
    public IReadOnlyList<SlotTaskAcceptanceView> Acceptances { get; init; } = Array.Empty<SlotTaskAcceptanceView>();
}

public sealed class SlotTaskIssueView
{
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class SlotTaskGraphView
{
    public string Id { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Placements { get; init; } = "";
    public string Error { get; init; } = "";
}

public sealed class SlotTaskSlotsView
{
    public string Count { get; init; } = "";
    public string SlotsDigest { get; init; } = "";
    public string Root { get; init; } = "";
    public IReadOnlyList<SlotResolutionView> Slots { get; init; } = Array.Empty<SlotResolutionView>();
    public IReadOnlyList<SlotTaskGraphView> Graphs { get; init; } = Array.Empty<SlotTaskGraphView>();
}

public sealed class SlotTaskReportView
{
    public string Valid { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ValidateDigest { get; init; } = "";
    public string Path { get; init; } = "";
    public SlotTaskView? Task { get; init; }
    public SlotResolutionView? Slot { get; init; }
    public IReadOnlyList<SlotTaskIssueView> Issues { get; init; } = Array.Empty<SlotTaskIssueView>();
}

public sealed class SlotTaskCreateView
{
    public string Action { get; init; } = "";
    public bool Ok { get; init; }
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string TaskPath { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public SlotTaskView? Task { get; init; }
    public SlotResolutionView? Slot { get; init; }
    public string Valid { get; init; } = "";
    public IReadOnlyList<SlotTaskIssueView> Issues { get; init; } = Array.Empty<SlotTaskIssueView>();
}

public sealed class SlotSubmissionCheckView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class SlotSubmissionView
{
    public string Status { get; init; } = "";
    public string Id { get; init; } = "";
    public string SubmissionDigest { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ModelJson { get; init; } = "null";
    public IReadOnlyList<SlotSubmissionCheckView> Checks { get; init; } = Array.Empty<SlotSubmissionCheckView>();
    public IReadOnlyList<SlotTaskIssueView> Issues { get; init; } = Array.Empty<SlotTaskIssueView>();
}

public sealed class SlotTaskAcceptView
{
    public string Action { get; init; } = "";
    public string AcceptanceId { get; init; } = "";
    public string AcceptanceDigest { get; init; } = "";
    public string SubmissionId { get; init; } = "";
    public string SubmissionDigest { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string SubmissionPath { get; init; } = "";
    public string AcceptancePath { get; init; } = "";
    public string SlotDigest { get; init; } = "";
    public SlotTaskView? Task { get; init; }
    public SlotResolutionView? Slot { get; init; }
    public SlotSubmissionView? Submission { get; init; }
}

public sealed class SlotTaskListRowView
{
    public string Id { get; init; } = "";
    public bool Accepted { get; init; }
    public string Path { get; init; } = "";
    public string SubmissionsCount { get; init; } = "";
    public string AcceptanceId { get; init; } = "";
    public string Title { get; init; } = "";
}

public sealed class SlotTaskInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class SlotTaskListView
{
    public string Count { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public string Root { get; init; } = "";
    public IReadOnlyList<SlotTaskListRowView> Tasks { get; init; } = Array.Empty<SlotTaskListRowView>();
    public IReadOnlyList<SlotTaskInvalidView> Invalid { get; init; } = Array.Empty<SlotTaskInvalidView>();
}

public sealed class SlotTaskVerifyView
{
    public string Kind { get; init; } = "";
    public string Ok { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string Digest { get; init; } = "";
    public string DeclaredDigest { get; init; } = "";
    public string DigestMatch { get; init; } = "";
    public string SchemaOk { get; init; } = "";
    public string SlotResolves { get; init; } = "";
    public string Stale { get; init; } = "";
    public string Checked { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<SlotTaskIssueView> Issues { get; init; } = Array.Empty<SlotTaskIssueView>();
}

public sealed class SlotChainSubmissionView
{
    public string Id { get; init; } = "";
    public string Status { get; init; } = "";
    public string Valid { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string ModelJson { get; init; } = "null";
    public string SubmittedAt { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class SlotChainAcceptanceView
{
    public string Id { get; init; } = "";
    public string AcceptanceDigest { get; init; } = "";
    public string SubmissionId { get; init; } = "";
    public string By { get; init; } = "";
    public string AcceptedAt { get; init; } = "";
}

public sealed class SlotTaskChainView
{
    public string AcceptedText { get; init; } = "";
    public bool AcceptedBool { get; init; }
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ChainDigest { get; init; } = "";
    public SlotResolutionView? Slot { get; init; }
    public IReadOnlyList<SlotChainSubmissionView> Submissions { get; init; } = Array.Empty<SlotChainSubmissionView>();
    public SlotChainAcceptanceView? Acceptance { get; init; }
    public IReadOnlyList<SlotTaskIssueView> Issues { get; init; } = Array.Empty<SlotTaskIssueView>();
}
