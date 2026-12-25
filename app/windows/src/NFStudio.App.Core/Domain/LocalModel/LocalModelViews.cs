namespace NFStudio.App.Core.Domain.LocalModel;

/// <summary>A-02：LocalModelPage 的 typed 读面（local-provider-save/show · local-provider-list ·
/// local-model-check · local-model-run/show · local-model-list · local-model-verify）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 LocalModelViewParser 在边界一次读定，页面不再接触 JSON 节点。
/// </summary>
public sealed record LocalModelProviderView
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Mode { get; init; } = "";
    public string Model { get; init; } = "";
    public string TimeoutMs { get; init; } = "";
    public string EnvAllowlist { get; init; } = "[]";
    public string NetworkPolicy { get; init; } = "";
    public string ProviderCardId { get; init; } = "";
    public string ConfigDigest { get; init; } = "";
}

/// <summary>provider 清单 invalid[] 项：provider_id / code / message / fix。</summary>
public sealed record LocalModelProviderInvalidView
{
    public string ProviderId { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>local-provider-list 的 typed 清单。InvalidCount 复刻旧 `(invalid as 数组)?.Count`：
/// 非数组为 null（旧显示为空），数组取原始长度（含非对象项）；Providers / Invalid 只保留对象元素。</summary>
public sealed record LocalModelListView
{
    public string Count { get; init; } = "";
    public int? InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<LocalModelProviderView> Providers { get; init; } = Array.Empty<LocalModelProviderView>();
    public IReadOnlyList<LocalModelProviderInvalidView> Invalid { get; init; } = Array.Empty<LocalModelProviderInvalidView>();
}

/// <summary>local-model-check 的 typed 结果：ok / status / provider_id / mode / model / transport / version /
/// detail / latency_ms / checked_at / config_digest / provider_card_digest / check_digest。</summary>
public sealed record LocalModelCheckView
{
    public string Ok { get; init; } = "";
    public string Status { get; init; } = "";
    public string ProviderId { get; init; } = "";
    public string Mode { get; init; } = "";
    public string Model { get; init; } = "";
    public string Transport { get; init; } = "";
    public string Version { get; init; } = "";
    public string Detail { get; init; } = "";
    public string LatencyMs { get; init; } = "";
    public string CheckedAt { get; init; } = "";
    public string ConfigDigest { get; init; } = "";
    public string ProviderCardDigest { get; init; } = "";
    public string CheckDigest { get; init; } = "";
}

/// <summary>local-model-run / local-model-show 的 typed 运行记录。
/// Usage / Network 默认 "{}"、Output 默认 "null"，复刻旧 `?.ToJsonString() ?? "{}"/"null"`。
/// At / By / Reason 只在 show 记录里出现；Mode / context_chars / duration_ms / usage / network 只在 run 结果里出现。</summary>
public sealed record LocalModelRunView
{
    public string RunId { get; init; } = "";
    public string Status { get; init; } = "";
    public string ProviderId { get; init; } = "";
    public string Mode { get; init; } = "";
    public string Model { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string ContextCallId { get; init; } = "";
    public string ContextDigest { get; init; } = "";
    public string ContextChars { get; init; } = "";
    public string OutputDigest { get; init; } = "";
    public string DurationMs { get; init; } = "";
    public string RunDigest { get; init; } = "";
    public string Usage { get; init; } = "{}";
    public string Network { get; init; } = "{}";
    public string Output { get; init; } = "null";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public string Reason { get; init; } = "";
}

/// <summary>local-model-list 的 runs[] 摘要项：run_id / provider_id / model / status / run_digest。</summary>
public sealed record LocalModelRunSummaryView
{
    public string RunId { get; init; } = "";
    public string ProviderId { get; init; } = "";
    public string Model { get; init; } = "";
    public string Status { get; init; } = "";
    public string RunDigest { get; init; } = "";
}

/// <summary>运行记录清单 invalid[] 项：run_id / code / message / fix。</summary>
public sealed record LocalModelRunInvalidView
{
    public string RunId { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>local-model-list 的 typed 清单。InvalidCount 复刻旧 `(invalid as 数组)?.Count`：
/// 非数组为 null（旧显示为空），数组取原始长度（含非对象项）；Runs / Invalid 只保留对象元素。</summary>
public sealed record LocalModelRunListView
{
    public string Count { get; init; } = "";
    public int? InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<LocalModelRunSummaryView> Runs { get; init; } = Array.Empty<LocalModelRunSummaryView>();
    public IReadOnlyList<LocalModelRunInvalidView> Invalid { get; init; } = Array.Empty<LocalModelRunInvalidView>();
}

/// <summary>local-model-verify 的 issues[] 项：code / path / message / fix（只保留对象元素）。</summary>
public sealed record LocalModelIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>local-model-verify 的 typed 结果。Ok 按旧 S() 文本展示，OkStrict 复刻旧 `ok` 严格取 bool true
/// 的失败原因分支（只有 JSON bool true 才清空 FailureReasonText）。</summary>
public sealed record LocalModelVerifyView
{
    public string Ok { get; init; } = "";
    public bool OkStrict { get; init; }
    public string Source { get; init; } = "";
    public string RunId { get; init; } = "";
    public string RunDigest { get; init; } = "";
    public string RecomputedRunDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<LocalModelIssueView> Issues { get; init; } = Array.Empty<LocalModelIssueView>();
}
