namespace NFStudio.App.Core.Domain.MyActions;

/// <summary>A-02：我的动作列表（my-action-list）typed view。文本字段保持旧 PageUi.S 语义：
/// 缺失/null 为空串，字符串取原值，其余取紧凑 JSON 文本。</summary>
public sealed class MyActionsListView
{
    public List<MyActionListItemView> Actions { get; init; } = new();
    public List<MyActionInvalidView> Invalid { get; init; } = new();
    public string Count { get; init; } = "";
    public string Total { get; init; } = "";
    public string InvalidCount { get; init; } = "";
    public string ListDigest { get; init; } = "";
}

public sealed class MyActionListItemView
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Version { get; init; } = "";
    public string StepCount { get; init; } = "";
    public string WriteStepCount { get; init; } = "";
    public string ParamCount { get; init; } = "";
    public string ActionDigest { get; init; } = "";
}

public sealed class MyActionInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class MyActionIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>A-02：my-action-show 的 typed view。HasAction 表示旧的 action 字段是 JSON object；
/// HasParams 表示旧的 params 字段是 JSON object。ActionSpecJson 是旧页面回填 SpecBox 的四字段对象文本。</summary>
public sealed class MyActionsShowView
{
    public bool HasAction { get; set; }
    public string ActionId { get; set; } = "";
    public string ActionName { get; set; } = "";
    public string ActionDescription { get; set; } = "";
    public string ActionBy { get; set; } = "";
    public string ActionCreatedAt { get; set; } = "";
    public string ActionUpdatedAt { get; set; } = "";
    public string ActionSpecJson { get; set; } = "";
    public string Version { get; init; } = "";
    public string Source { get; init; } = "";
    public string AllValid { get; init; } = "";
    public string ShowDigest { get; init; } = "";
    public bool HasParams { get; init; }
    public string ParamsProvidedJson { get; set; } = "{}";
    public string ParamsEffectiveJson { get; set; } = "{}";
    public string ParamsMissingJson { get; set; } = "[]";
    public string ParamsUnknownJson { get; set; } = "[]";
    public List<MyActionIssueView> ParamIssues { get; init; } = new();
    public List<MyActionShowStepView> Steps { get; init; } = new();
}

public sealed class MyActionShowStepView
{
    public string Index { get; init; } = "";
    public string Id { get; init; } = "";
    public string Op { get; init; } = "";
    public string WriteText { get; init; } = "";
    public string Capability { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Label { get; init; } = "";
    public string ArgsJson { get; init; } = "{}";
    public string EffectiveArgsJson { get; init; } = "{}";
    public string EffectiveArgsDigest { get; init; } = "";
    public bool HasUnresolved { get; init; }
    public string UnresolvedJson { get; init; } = "";
    public List<MyActionIssueView> Issues { get; init; } = new();
    /// <summary>旧判读：write 的文本等于 true（忽略大小写）；JSON true 与字符串 true/TRUE 都算写。</summary>
    public bool IsWrite => WriteText.Equals("true", StringComparison.OrdinalIgnoreCase);
}

/// <summary>A-02：my-action-save / my-action-update 的 typed view。</summary>
public sealed class MyActionsOperationView
{
    public string Action { get; init; } = "";
    public string ActionId { get; init; } = "";
    public string Name { get; init; } = "";
    public string Version { get; init; } = "";
    public string PreviousVersion { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string ActionDigest { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public string ActionPath { get; init; } = "";
    public string HistoryJson { get; init; } = "[]";
    public MyActionRecordView? Record { get; init; }
}

public sealed class MyActionRecordView
{
    public string Name { get; init; } = "";
    public string Description { get; init; } = "";
    public string By { get; init; } = "";
    public string CreatedAt { get; init; } = "";
    public string UpdatedAt { get; init; } = "";
    public List<MyActionRecordStepView> Steps { get; init; } = new();
}

public sealed class MyActionRecordStepView
{
    public string Id { get; init; } = "";
    public string Op { get; init; } = "";
    public string ArgsJson { get; init; } = "{}";
}

/// <summary>A-02：my-action-run 的 typed view。</summary>
public sealed class MyActionsRunView
{
    public string Status { get; init; } = "";
    public string RunId { get; init; } = "";
    public string RunDigest { get; init; } = "";
    public string ActionId { get; init; } = "";
    public string ActionVersion { get; init; } = "";
    public string ActionDigest { get; init; } = "";
    public string CompletedStepsJson { get; init; } = "[]";
    public string PendingStepsJson { get; init; } = "[]";
    public string ApproveStepsJson { get; init; } = "[]";
    public MyActionRunErrorView? Error { get; init; }
    public List<MyActionRunStepView> Steps { get; init; } = new();
}

public sealed class MyActionRunErrorView
{
    public string StepId { get; init; } = "";
    public string StepIndex { get; init; } = "";
    public string Op { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class MyActionRunStepView
{
    public string Index { get; init; } = "";
    public string Id { get; init; } = "";
    public string Op { get; init; } = "";
    public string WriteText { get; init; } = "";
    public string Status { get; init; } = "";
    public string EffectiveArgsDigest { get; init; } = "";
    public string ResultDigest { get; init; } = "";
    public MyActionStepErrorView? Error { get; init; }
    /// <summary>旧判读：write 的文本等于 true（忽略大小写）；JSON true 与字符串 true/TRUE 都算写。</summary>
    public bool IsWrite => WriteText.Equals("true", StringComparison.OrdinalIgnoreCase);
}

public sealed class MyActionStepErrorView
{
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}