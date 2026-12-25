using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.SlotTasks;

/// <summary>A-02：SlotTasksPage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。</summary>
public static class SlotTaskText
{
    public static string IssueLine(SlotTaskIssueView i)
    {
        var rule = string.IsNullOrEmpty(i.RuleId) ? "" : " · rule=" + i.RuleId;
        return "[" + i.Severity + "] " + i.Code + " @ " + i.Path + rule + " — " + i.Message + " · fix: " + i.Fix;
    }

    public static string TaskCard(SlotTaskView task, SlotResolutionView? slot)
    {
        var lines = new List<string>
        {
            "任务卡 " + task.Id + " · task_digest=" + task.TaskDigest + " · title=" + task.Title,
        };
        if (task.Slot is { } sl)
            lines.Add("  slot: form=" + sl.FormId + " · unit=" + sl.UnitId + " · path=" + sl.Path + " · template=" + sl.TemplateId);
        if (slot is not null)
            lines.Add("  解析: mode=" + slot.Mode + " · graph=" + slot.GraphId + " · placement=" + slot.PlacementId +
                      " · template_digest=" + slot.TemplateDigest + " · form_digest=" + slot.FormDigest +
                      " · slot_digest=" + slot.SlotDigest + " · prompt=" + slot.UnitPrompt);
        lines.Add("  input_refs=" + task.InputRefsCount + " · context_refs=" + task.ContextRefsCount);
        foreach (var r in task.InputRefs) lines.Add("    in:  " + r.Kind + ":" + r.Id + " digest=" + r.Digest);
        foreach (var r in task.ContextRefs) lines.Add("    ctx: " + r.Kind + ":" + r.Id + " digest=" + r.Digest);
        if (task.OutputSchema is { } os)
        {
            lines.Add("  output_schema（closed 子集）: type=" + os.Type + " · additionalProperties=" + os.AdditionalProperties +
                      " · required=" + os.RequiredJson);
            foreach (var p in os.Properties) lines.Add("    prop " + p.Name + ": " + p.ValueJson);
        }
        foreach (var c in task.Constraints)
            lines.Add("  constraint " + c.Kind + " path=" + c.Path + " value=" + c.Value + " terms=" + c.TermsJson + " refs=" + c.RefsJson);
        foreach (var a in task.Acceptances)
            lines.Add("  acceptance " + a.Id + " · kind=" + a.Kind + " · path=" + a.Path + " fields=" + a.FieldsJson + " text=" + a.Text);
        return string.Join("\n", lines);
    }

    public static string SlotsList(SlotTaskSlotsView r)
    {
        var lines = new List<string>
        {
            "可声明槽位 " + r.Count + " 个 · slots_digest=" + r.SlotsDigest + " · root=" + r.Root,
        };
        foreach (var so in r.Slots)
            lines.Add("  [" + so.Mode + "] " + so.FormId + "/" + so.UnitId + " path=" + so.Path +
                      " template=" + so.TemplateId + " slot_digest=" + so.SlotDigest);
        foreach (var go in r.Graphs)
            lines.Add("  projection graph " + go.Id + " valid=" + go.Valid + " placements=" + go.Placements +
                      (string.IsNullOrEmpty(go.Error) ? "" : " · " + go.Error));
        return string.Join("\n", lines);
    }

    public static string ValidateStatus(SlotTaskReportView r) =>
        "validate: valid=" + r.Valid + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest +
        " · validate_digest=" + r.ValidateDigest;

    public static string StoredStatus(SlotTaskReportView r) =>
        "stored: valid=" + r.Valid + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest +
        " · path=" + r.Path + " · validate_digest=" + r.ValidateDigest;

    public static string CreateSavedDigest(SlotTaskCreateView r) =>
        "已保存任务：task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest + " · path=" + r.TaskPath +
        " · already=" + r.Already + " · changed=" + r.Changed;

    public static string CreateRejectedDigest(SlotTaskCreateView r) =>
        "validate: valid=" + r.Valid + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest;

    public static string AcceptDigest(SlotTaskAcceptView r) =>
        "入稿成功：acceptance_id=" + r.AcceptanceId + " · acceptance_digest=" + r.AcceptanceDigest +
        " · submission_id=" + r.SubmissionId + " · submission_digest=" + r.SubmissionDigest +
        " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest +
        " · already=" + r.Already + " · changed=" + r.Changed;

    public static string TaskList(SlotTaskListView r)
    {
        var lines = new List<string> { "槽位任务清单 " + r.Count + " 个 · list_digest=" + r.ListDigest + " · root=" + r.Root };
        foreach (var to in r.Tasks)
            lines.Add("  " + to.Id + " [" + (to.Accepted ? "ACCEPTED 已入稿" : "NOT ACCEPTED 未入稿") + "] path=" + to.Path +
                      " submissions=" + to.SubmissionsCount + " acceptance=" + to.AcceptanceId + " title=" + to.Title);
        foreach (var io in r.Invalid)
            lines.Add("  [INVALID] " + io.Path + " " + io.Code + ": " + io.Message);
        return string.Join("\n", lines);
    }

    public static string VerifyDigest(SlotTaskVerifyView r) =>
        "verify: kind=" + r.Kind + " · ok=" + r.Ok + " · verdict=" + r.Verdict + " · digest=" + r.Digest +
        " · declared=" + r.DeclaredDigest + " · digest_match=" + r.DigestMatch + " · schema_ok=" + r.SchemaOk +
        " · slot_resolves=" + r.SlotResolves + " · stale=" + r.Stale + " · checked=" + r.Checked + " · verify_digest=" + r.VerifyDigest;

    public static string ChainList(SlotTaskChainView r)
    {
        var lines = new List<string>
        {
            "追溯链 task→slot→submission→acceptance: accepted=" + r.AcceptedText + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest + " · chain_digest=" + r.ChainDigest,
        };
        if (r.Slot is { } sl)
            lines.Add("  slot: mode=" + sl.Mode + " · " + sl.FormId + "/" + sl.UnitId + " path=" + sl.Path +
                      " template=" + sl.TemplateId + " · slot_digest=" + sl.SlotDigest);
        foreach (var so in r.Submissions)
            lines.Add("  submission " + so.Id + " status=" + so.Status + " valid=" + so.Valid + " output_digest=" + so.OutputDigest +
                      " model=" + so.ModelJson + " submitted_at=" + so.SubmittedAt + " (" + so.Path + ")");
        if (r.Acceptance is { } ao)
            lines.Add("  acceptance " + ao.Id + " · acceptance_digest=" + ao.AcceptanceDigest + " · submission=" + ao.SubmissionId +
                      " · by=" + ao.By + " · accepted_at=" + ao.AcceptedAt);
        else
            lines.Add("  acceptance: (无 —— 尚未 accepted/入稿)");
        return string.Join("\n", lines);
    }
}
