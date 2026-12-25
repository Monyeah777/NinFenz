namespace NFStudio.App.Core.Domain.HumanConfirm;

/// <summary>A-02：HumanConfirmPage 的 typed 读面（nf-human-confirm-operation/1 · nf-human-confirmation/1 ·
/// nf-human-confirm-verify/1 · nf-human-confirmation-list/1 · nf-human-gate/1 · nf-human-gate-action/1）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 HumanConfirmViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record HumanConfirmPrincipalView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Name { get; init; } = "";
    public string Role { get; init; } = "";
}

/// <summary>subject{kind,id,digest}（单条/批量/gate/确认记录共用）。</summary>
public sealed record HumanConfirmSubjectView
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Digest { get; init; } = "";
}

/// <summary>human-confirm / human-confirm-batch 回执 nf-human-confirm-operation/1。
/// FirstConfirmationId 复刻旧页 `confirmation_ids[0]` 的 S 文本读取；
/// Subjects 同时兼容 batch 回执的裸 subject 项与带 subject 包裹的项（旧页 `s["subject"] ?? s`）。</summary>
public sealed record HumanConfirmOperationView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string Confirm { get; init; } = "";
    public string At { get; init; } = "";
    public HumanConfirmPrincipalView Principal { get; init; } = new();
    public string Reason { get; init; } = "";
    public string Method { get; init; } = "";
    public string BatchId { get; init; } = "";
    public string Count { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public string FirstConfirmationId { get; init; } = "";
    public IReadOnlyList<string> ConfirmationIds { get; init; } = Array.Empty<string>();
    public IReadOnlyList<HumanConfirmSubjectView> Subjects { get; init; } = Array.Empty<HumanConfirmSubjectView>();
}

/// <summary>nf-human-confirmation/1（show 的 Result，也是 list.confirmations[] 项）。</summary>
public sealed record HumanConfirmConfirmationView
{
    public string Schema { get; init; } = "";
    public string Id { get; init; } = "";
    public HumanConfirmPrincipalView Principal { get; init; } = new();
    public string At { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Method { get; init; } = "";
    public string BatchId { get; init; } = "";
    public HumanConfirmSubjectView Subject { get; init; } = new();
    public string ConfirmationDigest { get; init; } = "";
}

/// <summary>list.batches[] 摘要项（旧列表行读 batch_id/principal{name,id}/subject_digests 数/at）。</summary>
public sealed record HumanConfirmBatchView
{
    public string BatchId { get; init; } = "";
    public HumanConfirmPrincipalView Principal { get; init; } = new();
    public string At { get; init; } = "";
    public string Reason { get; init; } = "";
    public IReadOnlyList<string> SubjectDigests { get; init; } = Array.Empty<string>();
}

/// <summary>list.invalid[] 项（被改/损坏记录，不静默跳过）。</summary>
public sealed record HumanConfirmInvalidView
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>verify.issues[] 项（code/path/message）。</summary>
public sealed record HumanConfirmVerifyIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>nf-human-confirm-verify/1。Ok 按旧 S() 文本展示；OkValue 是旧 Truth() 分支语义。</summary>
public sealed record HumanConfirmVerifyView
{
    public string Schema { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string ConfirmationId { get; init; } = "";
    public string ConfirmationDigest { get; init; } = "";
    public string RecomputedDigest { get; init; } = "";
    public IReadOnlyList<HumanConfirmVerifyIssueView> Issues { get; init; } = Array.Empty<HumanConfirmVerifyIssueView>();
}

/// <summary>nf-human-confirmation-list/1。Ok 文本/Truth 双语义；Batches 原始数组长度即旧 Count。</summary>
public sealed record HumanConfirmListView
{
    public string Schema { get; init; } = "";
    public string Count { get; init; } = "";
    public string InvalidCount { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<HumanConfirmConfirmationView> Confirmations { get; init; } = Array.Empty<HumanConfirmConfirmationView>();
    public IReadOnlyList<HumanConfirmBatchView> Batches { get; init; } = Array.Empty<HumanConfirmBatchView>();
    public IReadOnlyList<HumanConfirmInvalidView> Invalid { get; init; } = Array.Empty<HumanConfirmInvalidView>();
}

/// <summary>gate.subjects[].confirmations[] 项。</summary>
public sealed record HumanConfirmGateConfirmationView
{
    public HumanConfirmPrincipalView Principal { get; init; } = new();
    public string At { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Method { get; init; } = "";
}

/// <summary>gate.subjects[] 项；State 原样保留（confirmed/missing/non_ai/invalid_confirmation）。</summary>
public sealed record HumanConfirmGateSubjectView
{
    public string State { get; init; } = "";
    public HumanConfirmSubjectView Subject { get; init; } = new();
    public string AiOrigin { get; init; } = "";
    public string Reason { get; init; } = "";
    public IReadOnlyList<HumanConfirmGateConfirmationView> Confirmations { get; init; } = Array.Empty<HumanConfirmGateConfirmationView>();
}

/// <summary>gate.summary{missing,confirmed,non_ai}（仅当 summary 是对象时存在）。</summary>
public sealed record HumanConfirmGateSummaryView
{
    public string Missing { get; init; } = "";
    public string Confirmed { get; init; } = "";
    public string NonAi { get; init; } = "";
}

/// <summary>nf-human-gate/1。Reasons 保留旧 S() 文本：reasons 数组的紧凑 JSON；Summary 非对象时为 null。</summary>
public sealed record HumanConfirmGateView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public string Decision { get; init; } = "";
    public string Allowed { get; init; } = "";
    public bool AllowedValue { get; init; }
    public string Blocked { get; init; } = "";
    public HumanConfirmGateSummaryView? Summary { get; init; }
    public string Reasons { get; init; } = "";
    public string GateDigest { get; init; } = "";
    public IReadOnlyList<HumanConfirmGateSubjectView> Subjects { get; init; } = Array.Empty<HumanConfirmGateSubjectView>();
}

/// <summary>nf-human-gate-action/1（gate-apply 回执；仅 allow 才写）。</summary>
public sealed record HumanConfirmGateApplyView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public string Id { get; init; } = "";
    public string Already { get; init; } = "";
    public string By { get; init; } = "";
    public string Reason { get; init; } = "";
    public string GateDigest { get; init; } = "";
    public string ActionDigest { get; init; } = "";
}
