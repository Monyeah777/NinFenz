using System;
using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.Provider;

/// <summary>A-02：ProviderPage 的 typed 读面。字段均为旧 PageUi.S 文本语义（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
public sealed class ProviderCostView
{
    public string Amount { get; init; } = "";
    public string Unit { get; init; } = "";
}

public sealed class ProviderStatsView
{
    public string LatencyMsP50 { get; init; } = "";
    public string ThroughputTokensPerSecond { get; init; } = "";
    public string MaxOutputTokens { get; init; } = "";
}

public sealed class ProviderCardView
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Version { get; init; } = "";
    public string ProviderDigest { get; init; } = "";
    public IReadOnlyList<string> Capabilities { get; init; } = Array.Empty<string>();
    public string ContextLimit { get; init; } = "";
    public ProviderCostView? Cost { get; init; }
    public string PrivacyLevel { get; init; } = "";
    public string Offline { get; init; } = "";
    public string Availability { get; init; } = "";
    public IReadOnlyList<string> Limits { get; init; } = Array.Empty<string>();
    public ProviderStatsView? Stats { get; init; }
}

public sealed class ProviderInvalidView
{
    public string ProviderId { get; init; } = "";
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class ProviderListView
{
    public string Count { get; init; } = "";
    public string LocalCount { get; init; } = "";
    public string OnlineCount { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public int InvalidCount { get; init; }
    public IReadOnlyList<ProviderCardView> Providers { get; init; } = Array.Empty<ProviderCardView>();
    public IReadOnlyList<ProviderInvalidView> Invalid { get; init; } = Array.Empty<ProviderInvalidView>();
}

public sealed class ProviderIssueView
{
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class ProviderValidateView
{
    public string Ok { get; init; } = "";
    public string Source { get; init; } = "";
    public string ProviderDigest { get; init; } = "";
    public string ValidateDigest { get; init; } = "";
    public ProviderCardView? Card { get; init; }
    public IReadOnlyList<ProviderIssueView> Issues { get; init; } = Array.Empty<ProviderIssueView>();
}

public sealed class ProviderRequirementView
{
    public string Need { get; init; } = "";
    public string Value { get; init; } = "";
    public string Required { get; init; } = "";
    public string Actual { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class ProviderCandidateView
{
    public string ProviderId { get; init; } = "";
    public string Name { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Eligible { get; init; } = "";
    public string Chosen { get; init; } = "";
    public string Score { get; init; } = "";
    public IReadOnlyList<string> Capabilities { get; init; } = Array.Empty<string>();
    public string ContextLimit { get; init; } = "";
    public ProviderCostView? Cost { get; init; }
    public string PrivacyLevel { get; init; } = "";
    public string Offline { get; init; } = "";
    public string Availability { get; init; } = "";
    public string ProviderDigest { get; init; } = "";
    public string Why { get; init; } = "";
    public IReadOnlyList<string> Limits { get; init; } = Array.Empty<string>();
    public IReadOnlyList<ProviderRequirementView> Met { get; init; } = Array.Empty<ProviderRequirementView>();
    public IReadOnlyList<ProviderRequirementView> Missing { get; init; } = Array.Empty<ProviderRequirementView>();
}

public sealed class ProviderChosenView
{
    public string ProviderId { get; init; } = "";
    public string Name { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Score { get; init; } = "";
    public string ProviderDigest { get; init; } = "";
}

public sealed class ProviderPlanView
{
    public string CandidateCount { get; init; } = "";
    public string LocalCount { get; init; } = "";
    public string OnlineCount { get; init; } = "";
    public string EligibleCount { get; init; } = "";
    public string Routable { get; init; } = "";
    public string Blocked { get; init; } = "";
    public ProviderChosenView? Chosen { get; init; }
    public string Summary { get; init; } = "";
    public string Id { get; init; } = "";
    public string PlanDigest { get; init; } = "";
    public string Scoring { get; init; } = "";
    public string CatalogDigest { get; init; } = "";
    public string NeedsDigest { get; init; } = "";
    public string SourceJson { get; init; } = "{}";
    public string NeedsJson { get; init; } = "{}";
    public IReadOnlyList<ProviderCandidateView> Candidates { get; init; } = Array.Empty<ProviderCandidateView>();
    public IReadOnlyList<ProviderInvalidView> InvalidProviders { get; init; } = Array.Empty<ProviderInvalidView>();
}

public sealed class ProviderPlanRowView
{
    public string Id { get; init; } = "";
    public string PlanDigest { get; init; } = "";
    public string ChosenProviderId { get; init; } = "";
    public bool ChosenProviderIdPresent { get; init; }
    public string CandidateCount { get; init; } = "";
    public string EligibleCount { get; init; } = "";
    public string Routable { get; init; } = "";
    public string Blocked { get; init; } = "";
    public string NeedsDigest { get; init; } = "";
}

public sealed class ProviderPlanListView
{
    public string Count { get; init; } = "";
    public string ListDigest { get; init; } = "";
    public int InvalidCount { get; init; }
    public IReadOnlyList<ProviderPlanRowView> Plans { get; init; } = Array.Empty<ProviderPlanRowView>();
    public IReadOnlyList<ProviderInvalidView> Invalid { get; init; } = Array.Empty<ProviderInvalidView>();
}

public sealed class ProviderVerifyView
{
    public string Ok { get; init; } = "";
    public string Source { get; init; } = "";
    public string PlanId { get; init; } = "";
    public string PlanDigest { get; init; } = "";
    public string RecomputedPlanDigest { get; init; } = "";
    public string CurrentCatalogDigest { get; init; } = "";
    public string Stale { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<ProviderIssueView> Issues { get; init; } = Array.Empty<ProviderIssueView>();
}

public sealed class ProviderAttachView
{
    public string TargetKind { get; init; } = "";
    public string PreviousTargetId { get; init; } = "";
    public string TargetId { get; init; } = "";
    public string Already { get; init; } = "";
    public string Changed { get; init; } = "";
    public string ProviderNeedsJson { get; init; } = "{}";
    public string NeedsDigest { get; init; } = "";
    public string TargetPath { get; init; } = "";
    public string TargetDigest { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public string By { get; init; } = "";
    public string At { get; init; } = "";
    public string Reason { get; init; } = "";
}
